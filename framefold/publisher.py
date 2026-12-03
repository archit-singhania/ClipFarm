"""One dispatcher for CLI/cron/daemon use; never runs inside the render worker."""
import argparse
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import contextlib
import hashlib
import json
import signal
import sys
import threading
import time

from . import publishing as p
from .storage import db, encode, identifier, query

LEASE_SECONDS = 120
PREPARE_AHEAD = 30 * 60
DUE_WINDOW = 60


class DispatcherHold(RuntimeError):
    retryable = False
    uncertain = False

    def __init__(self, message, state):
        super().__init__(message)
        self.state = state


def _heartbeat(now=None):
    now = time.time() if now is None else now
    with db() as connection:
        connection.execute("INSERT INTO publishing_runtime(name,value,updated) VALUES ('heartbeat','running',?) ON CONFLICT(name) DO UPDATE SET updated=excluded.updated", (now,))


def _refresh(connection, now):
    posts = connection.execute("SELECT id,batch_id,state FROM publishing_posts WHERE state NOT IN ('published','cancelled')").fetchall()
    for post in posts:
        states = [row[0] for row in connection.execute("SELECT state FROM publishing_deliveries WHERE post_id=?", (post["id"],))]
        active = [state for state in states if state != "cancelled"]
        if not active:
            continue
        if all(state == "published" for state in active):
            state = "published"
        elif "unknown_result" in active:
            state = "unknown_result"
        elif "needs_reschedule" in active:
            state = "needs_reschedule"
        elif "published" in active:
            state = "partial"
        elif all(state in {"failed", "blocked"} for state in active):
            state = "failed"
        else:
            continue
        connection.execute("UPDATE publishing_posts SET state=?,updated=? WHERE id=?", (state, now, post["id"]))
    connection.execute("""UPDATE publishing_batches SET state='complete',updated=?
        WHERE state IN ('armed','paused') AND EXISTS (SELECT 1 FROM publishing_posts p WHERE p.batch_id=publishing_batches.id)
        AND NOT EXISTS (SELECT 1 FROM publishing_posts p WHERE p.batch_id=publishing_batches.id AND p.state NOT IN ('published','cancelled'))""", (now,))


def recover(now=None):
    """Expired publication leases require reconciliation; they are never reposted."""
    now = time.time() if now is None else now
    with db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        expired = connection.execute("SELECT * FROM publishing_deliveries WHERE lease_until<? AND lease_owner IS NOT NULL", (now,)).fetchall()
        for item in expired:
            state = "unknown_result" if item["phase"] == "publish" else "queued"
            error = "Publication was interrupted. Reconcile its remote result before retrying." if state == "unknown_result" else None
            connection.execute("UPDATE publishing_deliveries SET state=?,error=?,lease_owner=NULL,lease_until=NULL,updated=? WHERE id=?", (state, error, now, item["id"]))
            connection.execute("UPDATE publishing_attempts SET state='interrupted',finished=?,error=? WHERE delivery_id=? AND finished IS NULL", (now, error, item["id"]))
        # A paused Mac never catches up by flooding either platform.
        connection.execute("""UPDATE publishing_deliveries SET state='needs_reschedule',error='The publishing time was missed. Choose a new time and review again.',lease_owner=NULL,lease_until=NULL,updated=?
            WHERE state NOT IN ('published','cancelled','unknown_result','publishing')
            AND post_id IN (SELECT p.id FROM publishing_posts p JOIN publishing_batches b ON b.id=p.batch_id
                WHERE b.state='armed' AND p.due_at<=?)""", (now, now - DUE_WINDOW))
        connection.execute("""UPDATE publishing_attempts SET state='needs_reschedule',finished=?,error='The publishing window was missed.'
            WHERE finished IS NULL AND delivery_id IN (SELECT id FROM publishing_deliveries WHERE state='needs_reschedule')""", (now,))
        _refresh(connection, now)


def _claim(now):
    with db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        # Both preparation and publication are serialized per destination account.
        # Independent Instagram/YouTube deliveries can progress independently.
        candidates = connection.execute("""SELECT d.id,d.state,p.due_at FROM publishing_deliveries d
            JOIN publishing_posts p ON p.id=d.post_id JOIN publishing_batches b ON b.id=p.batch_id
            JOIN publishing_accounts a ON a.id=d.account_id
            WHERE b.state='armed' AND b.reviewed_revision=b.revision AND a.state='connected'
            AND p.state NOT IN ('cancelled','published') AND d.next_attempt<=?
            AND d.state IN ('queued','prepared') AND (d.lease_until IS NULL OR d.lease_until<?)
            AND p.due_at>? AND ((d.state='prepared' AND p.due_at<=?) OR (d.state='queued' AND p.due_at<=?))
            AND NOT EXISTS (SELECT 1 FROM publishing_deliveries busy WHERE busy.account_id=d.account_id
                AND busy.lease_owner IS NOT NULL AND busy.lease_until>=?)
            ORDER BY CASE WHEN d.state='prepared' AND p.due_at<=? THEN 0 ELSE 1 END,p.due_at,p.position,d.id LIMIT 1""",
            (now, now, now - DUE_WINDOW, now, now + PREPARE_AHEAD, now, now)).fetchone()
        if candidates is None:
            return None
        phase = "publish" if candidates["state"] == "prepared" else "prepare"
        token, aid = identifier(), identifier()
        connection.execute("UPDATE publishing_deliveries SET state=?,lease_owner=?,lease_until=?,phase=?,attempt_count=attempt_count+1,updated=? WHERE id=?", ("publishing" if phase == "publish" else "preparing", token, now + LEASE_SECONDS, phase, now, candidates["id"]))
        connection.execute("INSERT INTO publishing_attempts(id,delivery_id,phase,state,started) VALUES (?,?,?,'running',?)", (aid, candidates["id"], phase, now))
        return {"id": candidates["id"], "token": token, "attempt": aid, "phase": phase}


def _load(claim):
    rows = query("SELECT * FROM publishing_deliveries WHERE id=? AND lease_owner=?", (claim["id"], claim["token"]))
    if not rows:
        return None
    delivery = rows[0]
    delivery["provider_data"] = json.loads(delivery["provider_data"])
    post = query("SELECT * FROM publishing_posts WHERE id=?", (delivery["post_id"],))[0]
    batch = query("SELECT * FROM publishing_batches WHERE id=?", (post["batch_id"],))[0]
    account = query("SELECT * FROM publishing_accounts WHERE id=?", (delivery["account_id"],))[0]
    asset = query("SELECT * FROM publishing_assets WHERE id=?", (post["asset_id"],))[0]
    account["config"] = json.loads(account["config"])
    asset["metadata"] = json.loads(asset["metadata"])
    payload = p.post_for_platform(post, asset, delivery["platform"])
    delivery["content_revision"] = hashlib.sha256(encode(payload).encode()).hexdigest()
    return delivery, post, batch, account, asset, payload


def _checkpoint(claim, changes, now=None):
    if not isinstance(changes, dict):
        raise ValueError("A provider checkpoint must be an object.")
    with db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute("SELECT provider_data FROM publishing_deliveries WHERE id=? AND lease_owner=?", (claim["id"], claim["token"])).fetchone()
        if not row:
            raise RuntimeError("The publishing lease is no longer owned by this dispatcher.")
        data = json.loads(row["provider_data"])
        nested = changes.get("provider_data", changes)
        if not isinstance(nested, dict):
            raise ValueError("A provider checkpoint must contain an object.")
        moment = time.time() if now is None else now
        if claim["phase"] == "publish" and ((nested.get("publish_intent") and not nested.get("published")) or changes.get("publication_check")):
            guard = connection.execute("""SELECT b.state,b.revision,b.reviewed_revision,p.due_at,a.state account_state
                FROM publishing_deliveries d JOIN publishing_posts p ON p.id=d.post_id
                JOIN publishing_batches b ON b.id=p.batch_id JOIN publishing_accounts a ON a.id=d.account_id
                WHERE d.id=?""", (claim["id"],)).fetchone()
            if not guard or guard["state"] != "armed" or guard["revision"] != guard["reviewed_revision"] or guard["account_state"] != "connected":
                raise DispatcherHold("Publication is on hold because the queue or account changed.", "prepared")
            if not guard["due_at"] <= moment < guard["due_at"] + DUE_WINDOW:
                raise DispatcherHold("The publishing time was missed. Reschedule and review again.", "needs_reschedule")
        nested = {key: value for key, value in nested.items() if key != "publication_check"}
        data.update(nested)
        connection.execute("UPDATE publishing_deliveries SET provider_data=?,remote_id=coalesce(?,remote_id),url=coalesce(?,url),lease_until=?,updated=? WHERE id=? AND lease_owner=?", (encode(data), changes.get("remote_id"), changes.get("url"), moment + LEASE_SECONDS, moment, claim["id"], claim["token"]))


@contextlib.contextmanager
def _keep_lease(claim, clock=time.time):
    stop = threading.Event()
    def heartbeat():
        while not stop.wait(20):
            now = clock()
            with db() as connection:
                connection.execute("UPDATE publishing_deliveries SET lease_until=? WHERE id=? AND lease_owner=?", (now + LEASE_SECONDS, claim["id"], claim["token"]))
            _heartbeat(now)
    thread = threading.Thread(target=heartbeat, daemon=True, name="publishing-lease")
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=1)


def _finish(claim, state, now, result=None, error=None, retry_at=0):
    result = result or {}
    with db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute("SELECT * FROM publishing_deliveries WHERE id=? AND lease_owner=?", (claim["id"], claim["token"])).fetchone()
        if row is None:
            # A pause/cancel/edit can invalidate preparation while the network call returns.
            return
        data = json.loads(row["provider_data"])
        data.update(result.get("provider_data", {}))
        connection.execute("""UPDATE publishing_deliveries SET state=?,provider_data=?,remote_id=coalesce(?,remote_id),url=coalesce(?,url),
            error=?,next_attempt=?,lease_owner=NULL,lease_until=NULL,prepared_at=CASE WHEN ?='prepared' THEN ? ELSE prepared_at END,
            published_at=CASE WHEN ?='published' THEN ? ELSE published_at END,updated=? WHERE id=? AND lease_owner=?""",
            (state, encode(data), result.get("remote_id"), result.get("url"), error, retry_at,
             state, now, state, now, now, claim["id"], claim["token"]))
        connection.execute("UPDATE publishing_attempts SET state=?,finished=?,error=? WHERE id=?", (state, now, error, claim["attempt"]))
        _refresh(connection, now)


def _safe_error(exc):
    # ProviderError messages are intentionally public. Unknown exceptions can contain
    # OAuth headers, resumable session URLs or raw network bodies and stay private.
    if exc.__class__.__name__ == "ProviderError":
        return str(exc)[:1000]
    if isinstance(exc, ValueError):
        return str(exc)[:1000]
    return "The publishing provider failed. Check the connection and retry preparation."


def _execute(claim, provider_factory, clock):
    loaded = _load(claim)
    if not loaded:
        return 0
    delivery, post, batch, account, asset, payload = loaded
    publication_started = False
    try:
        if batch["state"] != "armed" or batch["revision"] != batch["reviewed_revision"]:
            _finish(claim, "queued", clock())
            return 0
        if post["due_at"] + DUE_WINDOW <= clock():
            _finish(claim, "needs_reschedule", clock(), error="The publishing time was missed. Reschedule and review again.")
            return 0
        if p.digest_file(asset["path"]) != asset["sha256"]:
            raise ValueError("The approved video has changed. Import it again and review the new file.")
        provider = provider_factory(delivery["platform"])
        checkpoint = lambda changes: _checkpoint(claim, changes, clock())
        with _keep_lease(claim, clock):
            if claim["phase"] == "publish":
                fresh = _load(claim)
                if not fresh or fresh[2]["state"] != "armed" or fresh[1]["due_at"] > clock():
                    _finish(claim, "prepared", clock())
                    return 0
                if fresh[1]["due_at"] + DUE_WINDOW <= clock():
                    _finish(claim, "needs_reschedule", clock(), error="The publishing time was missed. Reschedule and review again.")
                    return 0
                publication_started = True
                result = provider.publish(account, asset, payload, delivery, checkpoint) or {}
                _finish(claim, "published", clock(), result)
            else:
                result = provider.prepare(account, asset, payload, delivery, checkpoint) or {}
                if result.get("published"):
                    _finish(claim, "published", clock(), result)
                elif post["due_at"] + DUE_WINDOW <= clock():
                    _finish(claim, "needs_reschedule", clock(), result, "Preparation finished after the publishing window. Reschedule and review again.")
                else:
                    ready = result.get("ready", True)
                    _finish(claim, "prepared" if ready else "queued", clock(), result,
                            retry_at=0 if ready else clock() + max(10, result.get("retry_after", 30)))
        return 1
    except Exception as exc:
        current = clock()
        uncertain = bool(getattr(exc, "uncertain", False))
        retryable = bool(getattr(exc, "retryable", False))
        if isinstance(exc, DispatcherHold):
            state, retry_at = exc.state, 0
        elif publication_started and (uncertain or not hasattr(exc, "retryable")):
            state, retry_at = "unknown_result", 0
        elif retryable:
            delay = max(float(getattr(exc, "retry_after", 0) or 0), min(900, 5 * 2 ** min(delivery["attempt_count"], 7)))
            if claim["phase"] == "publish" and current + delay >= post["due_at"] + DUE_WINDOW:
                state, retry_at = "needs_reschedule", 0
            else:
                state, retry_at = ("prepared" if claim["phase"] == "publish" else "queued"), current + delay
        else:
            state, retry_at = "blocked", 0
        _finish(claim, state, current, error=str(exc) if isinstance(exc, DispatcherHold) else _safe_error(exc), retry_at=retry_at)
        return 0


def run_once(provider_factory=None, now=None, max_operations=50):
    """Run bounded due work, keeping independent accounts responsive during uploads.

    A four-thread pool performs I/O; SQLite leases serialize each account across
    threads and cron processes. The coordinator keeps checking newly due slots
    while any upload is running. `now` is only for deterministic tests.
    """
    if type(max_operations) is not int or not 1 <= max_operations <= 1000:
        raise ValueError("Choose between 1 and 1,000 dispatch operations.")
    p.init()
    if provider_factory is None:
        from .social_providers import get_provider
        provider_factory = get_provider
    clock = (lambda: now) if now is not None else time.time
    _heartbeat(clock())
    recover(clock())
    completed, started, last_maintenance = 0, 0, clock()
    pending = set()
    with ThreadPoolExecutor(max_workers=4, thread_name_prefix="publishing") as pool:
        while True:
            moment = clock()
            if moment - last_maintenance >= 5:
                recover(moment)
                _heartbeat(moment)
                last_maintenance = moment
            while len(pending) < 4 and started < max_operations:
                claim = _claim(clock())
                if not claim:
                    break
                pending.add(pool.submit(_execute, claim, provider_factory, clock))
                started += 1
            if not pending:
                break
            done, pending = wait(pending, timeout=.5, return_when=FIRST_COMPLETED)
            for future in done:
                completed += future.result()
    _heartbeat(clock())
    return {"operations": completed}


def reconcile(owner, delivery_id):
    """An explicit read-only remote lookup resolves an interrupted publish."""
    from .social_providers import get_provider
    row = p.owned("deliveries", delivery_id, owner)
    if row["state"] != "unknown_result":
        raise ValueError("Only a publication with an unknown result needs reconciliation.")
    now, token = time.time(), identifier()
    claim = {"id": delivery_id, "token": token, "attempt": identifier(), "phase": "reconcile"}
    with db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        current = p.owned("deliveries", delivery_id, owner, connection)
        if current["lease_until"] and current["lease_until"] > now:
            raise ValueError("This delivery is already being reconciled.")
        connection.execute("UPDATE publishing_deliveries SET lease_owner=?,lease_until=? WHERE id=?", (token, now + LEASE_SECONDS, delivery_id))
        connection.execute("INSERT INTO publishing_attempts(id,delivery_id,phase,state,started) VALUES (?,?,'reconcile','running',?)", (claim["attempt"], delivery_id, now))
    delivery, post, _, account, asset, payload = _load(claim)
    try:
        with _keep_lease(claim):
            result = get_provider(delivery["platform"]).reconcile(account, asset, payload, delivery, lambda changes: _checkpoint(claim, changes)) or {}
        if result.get("published"):
            _finish(claim, "published", time.time(), result)
        elif result.get("definitely_not_published"):
            # A confirmed private/unpublished object can be explicitly rescheduled.
            _finish(claim, "needs_reschedule", time.time(), result, "Remote checks confirm this video was not published. Reschedule and review it.")
        else:
            _finish(claim, "unknown_result", time.time(), result, "The remote publication result is still uncertain. Check the platform before taking further action.")
    except Exception as exc:
        _finish(claim, "unknown_result", time.time(), error=_safe_error(exc))
    return p.public_delivery(p.owned("deliveries", delivery_id, owner))


def main(argv=None):
    parser = argparse.ArgumentParser(description="Dispatch reviewed ClipFarm publishing queues.")
    parser.add_argument("--once", action="store_true", help="Run one bounded tick, suitable for cron.")
    parser.add_argument("--interval", type=int, default=10, help="Daemon polling seconds (2–60).")
    parser.add_argument("--max-operations", type=int, default=50)
    args = parser.parse_args(argv)
    if not 2 <= args.interval <= 60 or not 1 <= args.max_operations <= 1000:
        parser.error("Use interval 2–60 seconds and max-operations 1–1000.")
    from .storage import init
    init()
    p.init()
    stop = threading.Event()
    def halt(*_):
        stop.set()
    signal.signal(signal.SIGTERM, halt)
    signal.signal(signal.SIGINT, halt)
    while not stop.is_set():
        try:
            result = run_once(max_operations=args.max_operations)
            if args.once:
                print(encode(result))
        except Exception as exc:
            print(_safe_error(exc), file=sys.stderr, flush=True)
            if args.once:
                return 1
        if args.once:
            return 0
        stop.wait(args.interval)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
