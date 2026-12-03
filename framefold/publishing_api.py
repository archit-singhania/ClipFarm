"""Publishing routes for the existing same-origin loopback HTTP handler."""
from pathlib import Path
import shlex
import sys
from urllib.parse import parse_qs, unquote, urlsplit

from . import publishing as p
from .storage import ROOT, db, query


def _service():
    from .social_providers import get_service
    return get_service()


def _provider_call(method, *args, **kwargs):
    try:
        return method(*args, **kwargs)
    except Exception as exc:
        if exc.__class__.__name__ == "ProviderError":
            raise ValueError(str(exc)) from None
        raise


def scheduler_info():
    project = Path(__file__).resolve().parents[1]
    executable = project / ".venv" / "bin" / "python"
    if not executable.exists():
        executable = Path(sys.executable).resolve()
    command = [str(executable), str(project / "clipfarm_publish.py"), "--data", str(ROOT)]
    return {"command": shlex.join(command), "once_command": shlex.join(command + ["--once"]),
            "cron": "* * * * * " + shlex.join(command + ["--once"]),
            "instructions": "Run the daemon while this Mac stays awake and online, or install the cron command once. Missed times are held for rescheduling."}


def _accounts(handler, parts):
    owner, method = handler.owner, handler.command
    if method == "GET" and not parts:
        return handler.reply({"accounts": [p.public_account(row) for row in query("SELECT * FROM publishing_accounts WHERE owner=? ORDER BY created", (owner,))]})
    if method == "POST" and parts == ["setup"]:
        values = handler.body()
        platform = values.get("platform")
        if platform not in p.PLATFORMS:
            raise ValueError("Choose Instagram or YouTube.")
        payload = values.get("payload", values)
        if not isinstance(payload, dict):
            raise ValueError("Provide valid account settings.")
        updates = _provider_call(_service().configure_account, platform, payload)
        account = p.save_account(owner, platform, updates)
        return handler.reply({"account": p.public_account(account)}, 201)
    if len(parts) != 2:
        raise LookupError
    uid, action = parts
    account = p.owned("accounts", uid, owner)
    if method == "POST" and action == "setup":
        values = handler.body()
        payload = values.get("payload", values)
        if not isinstance(payload, dict):
            raise ValueError("Provide valid account settings.")
        account = p.prepare_account_change(owner, uid)
        updates = _provider_call(_service().configure_account, account["platform"], payload, account)
        return handler.reply({"account": p.public_account(p.save_account(owner, account["platform"], updates, uid))})
    if method == "POST" and action == "connect":
        account = p.prepare_account_change(owner, uid)
        return handler.reply(_provider_call(_service().begin_connection, account))
    if method == "GET" and action == "connection":
        params = parse_qs(urlsplit(handler.path).query)
        connection_id = params.get("connection_id", [""])[0]
        if not connection_id or len(connection_id) > 200:
            raise ValueError("Choose a valid connection request.")
        result = _provider_call(_service().connection_status, connection_id, account)
        updates = result.pop("account_updates", None)
        if updates:
            account = p.save_account(owner, account["platform"], updates, uid)
        result["account"] = p.public_account(account)
        return handler.reply(result)
    if method == "POST" and action == "disconnect":
        account = p.prepare_account_change(owner, uid)
        updates = _provider_call(_service().disconnect, account)
        account = p.save_account(owner, account["platform"], updates, uid)
        with db() as connection:
            connection.execute("""UPDATE publishing_batches SET state='paused' WHERE state='armed' AND id IN
                (SELECT p.batch_id FROM publishing_posts p JOIN publishing_deliveries d ON d.post_id=p.id WHERE d.account_id=?)""", (uid,))
        return handler.reply({"account": p.public_account(account)})
    raise LookupError


def handle(handler, parts):
    """Call with the route after /api/publishing; returns the handler reply."""
    if parts and parts[0] == "publishing":
        parts = parts[1:]
    owner, method = handler.owner, handler.command
    if not parts or parts == ["status"]:
        if method != "GET":
            raise LookupError
        return handler.reply(p.status(owner) | {"scheduler": scheduler_info()})
    if parts[0] == "accounts":
        return _accounts(handler, parts[1:])
    if parts == ["scheduler"] and method == "GET":
        return handler.reply(scheduler_info())
    if parts == ["schedule", "preview"] and method == "POST":
        values = handler.body()
        count = values.get("count", 5)
        return handler.reply({"times": [p.utc(value) for value in p.schedule_times(values, count)]})
    if parts == ["assets"]:
        if method == "GET":
            return handler.reply({"assets": [p.public_asset(row) for row in query("SELECT * FROM publishing_assets WHERE owner=? ORDER BY created DESC LIMIT 1000", (owner,))]})
        if method == "POST":
            name = Path(unquote(handler.headers.get("X-File-Name", "Uploaded video"))).name
            asset = p.upload(owner, handler.rfile, int(handler.headers.get("Content-Length", "0")), name)
            return handler.reply({"asset": asset}, 201)
    if parts == ["assets", "import"] and method == "POST":
        values = handler.body()
        if values.get("export_batch"):
            try:
                assets = p.import_export(owner, values["export_batch"])
            except p.ExportRebuilding as exc:
                return handler.reply({"error": str(exc)}, 409)
        else:
            assets = p.import_clips(owner, values.get("clip_ids"))
        return handler.reply({"assets": assets}, 201)
    if parts == ["importable"] and method == "GET":
        clips = query("""SELECT c.id,c.rank,c.job,c.artifact,s.name FROM clips c
            JOIN jobs j ON j.id=c.job JOIN sources s ON s.id=j.source
            WHERE j.owner=? AND c.state='ready' ORDER BY j.created DESC,c.rank LIMIT 500""", (owner,))
        return handler.reply({"clips": clips, "export_batches": [{"id": "cartoon-100", "name": "100 animation shorts"}]
            if (ROOT / "exports" / "cartoon-100" / "batch-state.json").is_file() else []})
    if len(parts) == 3 and parts[0] == "assets" and parts[2] in {"play", "download"} and method == "GET":
        asset = p.owned("assets", parts[1], owner)
        return handler.file(Path(asset["path"]), attachment=parts[2] == "download")
    if parts == ["batches"]:
        if method == "GET":
            return handler.reply({"batches": [p._public_batch(row) for row in query("SELECT * FROM publishing_batches WHERE owner=? ORDER BY created DESC LIMIT 100", (owner,))]})
        if method == "POST":
            return handler.reply(p.create_batch(owner, handler.body()), 201)
    if parts[0] == "batches" and len(parts) in {2, 3}:
        uid = parts[1]
        if method == "GET" and len(parts) == 2:
            return handler.reply(p.batch_detail(owner, uid))
        if method == "GET" and parts[2:] == ["preflight"]:
            return handler.reply({"errors": p.validation_errors(owner, uid)})
        if method == "POST" and len(parts) == 3:
            return handler.reply(p.batch_action(owner, uid, parts[2], handler.body()))
    if len(parts) == 3 and parts[0] == "posts" and method == "POST":
        return handler.reply(p.post_action(owner, parts[1], parts[2], handler.body()))
    if parts == ["history"] and method == "GET":
        return handler.reply({"deliveries": p.history(owner)})
    if len(parts) == 3 and parts[0] == "deliveries" and parts[2] == "reconcile" and method == "POST":
        from .publisher import reconcile
        return handler.reply({"delivery": reconcile(owner, parts[1])})
    raise LookupError
