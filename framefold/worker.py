"""Single local worker with crash-safe stage and per-clip checkpoints."""
import errno
import json
import os
import shutil
import sqlite3
import time

from . import analysis, media, transcript
from .storage import ROOT, db, encode, execute, identifier, init, query

ACTIVE = ("queued", "running")


def directory(job):
    path = ROOT / job["id"]
    path.mkdir(mode=0o700, exist_ok=True)
    return path


def ready_notice(job):
    path = ROOT / job["id"] / "analysis.json"
    try:
        return json.loads(path.read_text()).get("notice")
    except FileNotFoundError:
        return None


def set_stage(job, stage):
    execute("UPDATE jobs SET state='running',stage=? WHERE id=?", (stage, job["id"]))


def cancelled(job):
    return query("SELECT cancelled FROM jobs WHERE id=?", (job["id"],))[0]["cancelled"]


def process(job):
    from . import local_ranker
    job_id = job["id"]
    source = ROOT / (job["source"] + ".source")
    info = json.loads(job["metadata"])
    settings = json.loads(job["settings"])
    path = directory(job)
    try:
        if cancelled(job):
            return
        if job["stage"] < 2:
            set_stage(job, 1)
            preview = path / "preview.jpg"
            if not preview.is_file():
                temp = path / "preview.tmp.jpg"
                media.ffmpeg(source, "-map", f"0:{info['video_index']}", "-frames:v", "1",
                             "-vf", "scale=720:-2", str(temp))
                temp.replace(preview)
            set_stage(job, 2)
        if cancelled(job):
            return
        manifest = path / "analysis.json"
        if not manifest.exists():
            if info["duration_ms"] > media.WINDOW_MS:
                result = analysis.build(source, info, path, settings.get("selector"), lambda: cancelled(job), settings.get("duration"))
                if result is None:
                    return
            else:
                result = media.analyze(source, info, path)
            if settings.get("duration"):
                result["duration"] = settings["duration"]
            temporary = manifest.with_suffix(".tmp")
            temporary.write_text(encode(result))
            temporary.replace(manifest)
        else:
            result = json.loads(manifest.read_text())
        indexed = result.get("format") == analysis.FORMAT
        if cancelled(job):
            return
        if job["stage"] < 3:
            semantic = None
            ratings = {}
            def score_passages(candidates):
                checkpoint = path / (local_ranker.VERSION + ".json")
                if checkpoint.is_file():
                    ratings.update({int(key): value for key, value in json.loads(checkpoint.read_text()).items()})
                else:
                    if indexed:
                        analysis.interval_evidence(path, candidates)
                    else:
                        for candidate in candidates:
                            lo, hi = candidate["start_ms"]//500, (candidate["end_ms"]+499)//500
                            candidate["scene_changes"] = sum(value >= 20 for value in result["motion"][lo:hi])
                            candidate["audio_peak"] = round(max(result["energy"][lo:hi], default=0))
                    ratings.update(local_ranker.scores(candidates, ROOT))
                    if ratings:
                        pending = checkpoint.with_suffix(".tmp")
                        pending.write_text(encode(ratings), encoding="utf-8")
                        pending.replace(checkpoint)
                return ratings

            if settings.get("selector", "auto") in ("auto", "local") and not media.setting("RANKER"):
                speech = analysis.cues(path, 0, info["duration_ms"]) if indexed else result["speech"]
                try:
                    semantic = transcript.select(speech, info["duration_ms"], settings["count"], settings.get("duration"), ROOT,
                                                 editorial=score_passages if settings.get("selector") == "local" else None)
                except (ImportError, RuntimeError) as exc:
                    print(f"Transcript ranking unavailable: {exc}", flush=True)
            if semantic is not None:
                picks, selector = semantic, local_ranker.VERSION if ratings else transcript.VERSION
            elif indexed:
                picks, selector = analysis.picks(path, settings["count"]), result["selector"]
            else:
                picks, selector = media.select(result, info["duration_ms"], settings["count"], settings.get("selector"))
            with db() as connection:
                connection.executemany(
                    "INSERT INTO clips (id,job,rank,start_ms,end_ms,reason,options) VALUES (?,?,?,?,?,?,?)",
                    [(identifier(), job_id, i, pick["start_ms"], pick["end_ms"], pick["reason"], job["settings"])
                     for i, pick in enumerate(picks, 1)],
                )
                connection.execute("UPDATE jobs SET stage=3,selector=? WHERE id=?", (selector, job_id))
        if cancelled(job):
            return
        clips = query("SELECT * FROM clips WHERE job=? AND state='queued' ORDER BY rank", (job_id,))
        set_stage(job, 4)
        for clip in clips:
            if cancelled(job):
                return
            try:
                if shutil.disk_usage(ROOT).free < 512 * 1024**2:
                    raise ValueError("Free at least 512 MB of disk space and retry.")
                speech = analysis.cues(path, clip["start_ms"], clip["end_ms"]) if indexed else result["speech"]
                artifact = media.render(source, info, clip, path, speech)
                execute("UPDATE clips SET state='ready',artifact=?,error=NULL WHERE id=?",
                        (encode(artifact), clip["id"]))
            except (ValueError, OSError) as exc:
                print(f"Clip {clip['id']}: {exc}", flush=True)
                execute("UPDATE clips SET state='failed',error=? WHERE id=?",
                        (public_error(exc, "Video export failed. Check FFmpeg and retry."), clip["id"]))
    except (ValueError, OSError, sqlite3.Error) as exc:
        print(f"Run {job_id}: {exc}", flush=True)
        execute("UPDATE jobs SET state='failed',error=? WHERE id=?",
                (public_error(exc, "Could not process this video. Try a different source."), job_id))
        return
    finally:
        if cancelled(job):
            execute("UPDATE jobs SET state='cancelled' WHERE id=?", (job_id,))
    with db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        state = connection.execute(
            "SELECT count(*) total, count(CASE WHEN state='ready' THEN 1 END) ready,"
            " count(CASE WHEN state='failed' THEN 1 END) failed,"
            " count(CASE WHEN state='queued' THEN 1 END) queued FROM clips WHERE job=?", (job_id,)
        ).fetchone()
        # Revisions or retries can arrive while another clip is rendering.
        next_state = ("queued" if state["queued"] else "no_matches" if not state["total"] else
                      "partial" if state["ready"] and state["failed"] else "ready" if state["ready"] else "failed")
        connection.execute("UPDATE jobs SET state=CASE WHEN cancelled THEN 'cancelled' ELSE ? END WHERE id=?",
                           (next_state, job_id))


def public_error(exc, default):
    message = str(exc)
    return message if isinstance(exc, ValueError) and not message.startswith("Media processing failed.") else default


def lock_worker(lock):
    if os.name == "nt":
        import msvcrt
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            if exc.errno != errno.EACCES:
                raise
            raise BlockingIOError("Worker lock is held") from exc
    else:
        import fcntl
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)


def serve():
    init()
    with (ROOT / "worker.lock").open("a") as lock:
        try:
            lock_worker(lock)
        except BlockingIOError:
            raise SystemExit("The worker is already running for this data directory.")
        for temporary in ROOT.glob("*/*.tmp.mp4"):
            try:
                temporary.unlink(missing_ok=True)
            except PermissionError as exc:
                # An encoder from the interrupted worker may still be finishing.
                if getattr(exc, "winerror", None) != 32:
                    raise
        next_cleanup = 0
        while True:
            jobs = query("""SELECT jobs.*,sources.metadata FROM jobs JOIN sources ON sources.id=jobs.source
                          WHERE jobs.state IN ('queued','running') ORDER BY jobs.created LIMIT 1""")
            if jobs:
                process(jobs[0])
            else:
                if os.environ.get("CLIPFARM_RETENTION_DAYS") and time.monotonic() >= next_cleanup:
                    from .retention import sweep
                    next_cleanup = time.monotonic() + 3600
                    try:
                        sweep()
                    except (ValueError, OSError) as exc:
                        print(f"Retention cleanup deferred: {exc}", flush=True)
                time.sleep(0.6)


def online():
    with (ROOT / "worker.lock").open("a") as lock:
        try:
            lock_worker(lock)
            return False
        except BlockingIOError:
            return True


if __name__ == "__main__":
    os.umask(0o077)
    serve()
