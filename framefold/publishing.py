"""Durable, owner-scoped publishing queues, separate from video rendering.

Media is pinned in independent snapshots: expiring a render never expires a post.
An upload or import creates a draft. Only a reviewed revision can be armed.
"""
import errno
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import time
from datetime import datetime, timedelta, timezone
from fractions import Fraction
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from . import media
from .storage import ROOT, db, encode, identifier, query

PLATFORMS = {"instagram", "youtube"}
TOKEN = re.compile(r"[a-f0-9]{32}\Z")
RESERVE = 3 * 1024**3
MAX_UPLOAD = 4 * 1024**3
FINAL = {"published", "cancelled"}


class ExportRebuilding(ValueError):
    """The known gallery batch is intentionally unavailable during replacement."""


SCHEMA = """
CREATE TABLE IF NOT EXISTS publishing_accounts (
 id TEXT PRIMARY KEY, owner TEXT NOT NULL, platform TEXT NOT NULL,
 external_id TEXT NOT NULL DEFAULT '', name TEXT NOT NULL, secret_ref TEXT,
 config TEXT NOT NULL DEFAULT '{}', state TEXT NOT NULL DEFAULT 'setup',
 created REAL NOT NULL, updated REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS publishing_accounts_owner ON publishing_accounts(owner);
CREATE TABLE IF NOT EXISTS publishing_assets (
 id TEXT PRIMARY KEY, owner TEXT NOT NULL, name TEXT NOT NULL, path TEXT NOT NULL,
 sha256 TEXT NOT NULL, bytes INTEGER NOT NULL, metadata TEXT NOT NULL,
 attribution TEXT NOT NULL DEFAULT '', source_clip TEXT, created REAL NOT NULL,
 UNIQUE(owner,sha256)
);
CREATE TABLE IF NOT EXISTS publishing_batches (
 id TEXT PRIMARY KEY, owner TEXT NOT NULL, name TEXT NOT NULL,
 state TEXT NOT NULL DEFAULT 'draft', revision INTEGER NOT NULL DEFAULT 1,
 reviewed_revision INTEGER, timezone TEXT NOT NULL, cron TEXT NOT NULL,
 start_at REAL NOT NULL, defaults TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS publishing_posts (
 id TEXT PRIMARY KEY, owner TEXT NOT NULL,
 batch_id TEXT NOT NULL REFERENCES publishing_batches(id),
 asset_id TEXT NOT NULL REFERENCES publishing_assets(id), position INTEGER NOT NULL,
 title TEXT NOT NULL, content TEXT NOT NULL, due_at REAL NOT NULL,
 state TEXT NOT NULL DEFAULT 'draft', created REAL NOT NULL, updated REAL NOT NULL,
 UNIQUE(batch_id,position)
);
CREATE TABLE IF NOT EXISTS publishing_deliveries (
 id TEXT PRIMARY KEY, owner TEXT NOT NULL,
 post_id TEXT NOT NULL REFERENCES publishing_posts(id),
 account_id TEXT NOT NULL REFERENCES publishing_accounts(id), platform TEXT NOT NULL,
 state TEXT NOT NULL DEFAULT 'draft', idempotency_key TEXT NOT NULL UNIQUE,
 provider_data TEXT NOT NULL DEFAULT '{}', remote_id TEXT, url TEXT, error TEXT,
 attempt_count INTEGER NOT NULL DEFAULT 0, next_attempt REAL NOT NULL DEFAULT 0,
 lease_owner TEXT, lease_until REAL, phase TEXT, prepared_at REAL, published_at REAL,
 created REAL NOT NULL, updated REAL NOT NULL, UNIQUE(post_id,account_id)
);
CREATE INDEX IF NOT EXISTS publishing_due ON publishing_deliveries(state,next_attempt);
CREATE INDEX IF NOT EXISTS publishing_owner_posts ON publishing_posts(owner,batch_id);
CREATE TABLE IF NOT EXISTS publishing_attempts (
 id TEXT PRIMARY KEY, delivery_id TEXT NOT NULL REFERENCES publishing_deliveries(id),
 phase TEXT NOT NULL, state TEXT NOT NULL, started REAL NOT NULL, finished REAL,
 error TEXT, details TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS publishing_runtime (
 name TEXT PRIMARY KEY, value TEXT NOT NULL, updated REAL NOT NULL
);
"""


def init():
    with db() as connection:
        connection.executescript(SCHEMA)
    (ROOT / "publishing" / "assets").mkdir(parents=True, exist_ok=True, mode=0o700)


def owned(table, uid, owner, connection=None):
    if table not in {"accounts", "assets", "batches", "posts", "deliveries"} or not isinstance(uid, str) or not TOKEN.fullmatch(uid):
        raise LookupError
    if connection is None:
        with db() as connection:
            return owned(table, uid, owner, connection)
    row = connection.execute(f"SELECT * FROM publishing_{table} WHERE id=? AND owner=?", (uid, owner)).fetchone()
    if row is None:
        raise LookupError
    return dict(row)


def utc(value):
    return datetime.fromtimestamp(float(value), timezone.utc).isoformat().replace("+00:00", "Z")


def timestamp(value, zone="UTC"):
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
        return float(value)
    if not isinstance(value, str) or len(value) > 80:
        raise ValueError("Choose a valid date and time.")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            local = parsed.replace(tzinfo=ZoneInfo(zone))
            if local.astimezone(timezone.utc).astimezone(local.tzinfo).replace(tzinfo=None) != parsed:
                raise ValueError("This local time does not exist because the clocks change. Choose another time.")
            parsed = local
        return parsed.timestamp()
    except (OverflowError, ZoneInfoNotFoundError) as exc:
        raise ValueError("Choose a valid date, time and IANA timezone.") from exc


def _field(text, low, high, sunday=False):
    result = set()
    for part in text.split(","):
        pieces = part.split("/")
        if len(pieces) > 2:
            raise ValueError("Use a valid five-field cron expression.")
        step = int(pieces[1]) if len(pieces) == 2 else 1
        if step < 1 or step > high + 1:
            raise ValueError("Cron steps must be positive and within their field range.")
        base = pieces[0]
        if base == "*":
            start, end = low, high
        elif "-" in base:
            bounds = base.split("-")
            if len(bounds) != 2:
                raise ValueError("Invalid cron range.")
            start, end = map(int, bounds)
        else:
            start = int(base)
            end = high if len(pieces) == 2 else start
        if not low <= start <= end <= high:
            raise ValueError("Cron values fall outside their permitted range.")
        result.update(range(start, end + 1, step))
    return {0 if sunday and item == 7 else item for item in result}


def schedule_times(values, count, now=None):
    if type(count) is not int or not 1 <= count <= 500:
        raise ValueError("Schedule between 1 and 500 videos at once.")
    zone_name, expression = values.get("timezone", "UTC"), values.get("cron", "")
    if not isinstance(zone_name, str) or not isinstance(expression, str) or len(expression) > 200:
        raise ValueError("Choose a timezone and five-field cron expression.")
    try:
        zone = ZoneInfo(zone_name)
        fields = expression.split()
        if len(fields) != 5:
            raise ValueError("Cron needs five fields: minute hour day month weekday.")
        minute, hour, day, month, weekday = [_field(value, *limits, sunday=(index == 4))
            for index, (value, limits) in enumerate(zip(fields, [(0,59), (0,23), (1,31), (1,12), (0,7)]))]
    except (ValueError, ZoneInfoNotFoundError) as exc:
        raise ValueError("Choose a valid IANA timezone and numeric five-field cron expression.") from exc
    start = timestamp(values.get("start_at", utc(time.time() if now is None else now)), zone_name)
    cursor = math.ceil(start / 60) * 60
    result = []
    # Iterate UTC minutes so DST gaps are skipped and repeated times have real UTC identities.
    for _ in range(366 * 24 * 60 * 3):
        local = datetime.fromtimestamp(cursor, zone)
        dom = local.day in day
        dow = (local.weekday() + 1) % 7 in weekday
        day_matches = (dom or dow) if not fields[2].startswith("*") and not fields[4].startswith("*") else dom and dow
        if local.minute in minute and local.hour in hour and local.month in month and day_matches:
            result.append(cursor)
            if len(result) == count:
                return result
        cursor += 60
    raise ValueError("This cron schedule has too few occurrences in the next three years.")


def digest_file(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _mp4_layout(path):
    """Inspect top-level atom positions and edit lists without reading media bytes."""
    moov, mdat, edits = None, None, False
    size = Path(path).stat().st_size
    def edited(data):
        offset = 0
        while offset + 8 <= len(data):
            length = int.from_bytes(data[offset:offset+4], "big")
            kind = data[offset+4:offset+8]
            header = 8
            if length == 1 and offset + 16 <= len(data):
                length, header = int.from_bytes(data[offset+8:offset+16], "big"), 16
            if length < header or offset + length > len(data):
                break
            payload = data[offset+header:offset+length]
            if kind == b"elst" and len(payload) >= 8 and int.from_bytes(payload[4:8], "big") > 0:
                return True
            if kind in {b"moov", b"trak", b"edts"} and edited(payload):
                return True
            offset += length
        return False
    with Path(path).open("rb") as stream:
        offset = 0
        while offset + 8 <= size:
            stream.seek(offset)
            header = stream.read(8)
            length, kind = int.from_bytes(header[:4], "big"), header[4:]
            header_size = 8
            if length == 1:
                length, header_size = int.from_bytes(stream.read(8), "big"), 16
            elif length == 0:
                length = size - offset
            if length < header_size or offset + length > size:
                break
            if kind == b"moov":
                moov = offset
                if length <= 16 * 1024**2:
                    edits = edited(stream.read(length - header_size))
            elif kind == b"mdat" and mdat is None:
                mdat = offset
            offset += length
    return {"faststart": moov is not None and mdat is not None and moov < mdat, "edit_lists": edits}


def probe_details(path):
    info = media.probe(path)
    raw = json.loads(media.command([media.FFPROBE, "-v", "error", *media.INPUT,
        "-format_whitelist", "mov,matroska,webm,avi,mpeg,mpegts,flv,ogg", "-show_streams", "-show_format", "-of", "json", str(path)], timeout=30))
    video = next(row for row in raw["streams"] if row.get("index") == info["video_index"])
    audio = next((row for row in raw["streams"] if row.get("codec_type") == "audio"), {})
    def integer(value):
        try:
            return int(value)
        except (ValueError, TypeError):
            return None
    try:
        fps = float(Fraction(video.get("avg_frame_rate", "0/1")))
    except (ValueError, ZeroDivisionError):
        fps = 0
    technical = {"fps": fps, "pixel_format": video.get("pix_fmt"), "field_order": video.get("field_order"),
                 "video_bitrate": integer(video.get("bit_rate") or raw["format"].get("bit_rate")),
                 "audio_codec": audio.get("codec_name"), "audio_sample_rate": integer(audio.get("sample_rate")),
                 "audio_channels": integer(audio.get("channels")), "audio_bitrate": integer(audio.get("bit_rate"))}
    if "mov" in info["format"].split(",") or "mp4" in info["format"].split(","):
        technical.update(_mp4_layout(path))
    return info | {"publishing": technical}


def public_asset(row):
    result = {key: value for key, value in dict(row).items() if key not in {"owner", "path"}}
    result["metadata"] = json.loads(result["metadata"]) if isinstance(result["metadata"], str) else result["metadata"]
    return result


def public_account(row):
    # Provider config may include account identifiers, but never return unknown fields.
    result = {key: value for key, value in dict(row).items() if key not in {"owner", "config", "secret_ref"}}
    config = json.loads(row["config"]) if isinstance(row.get("config"), str) else row.get("config", {})
    result["config"] = {key: config[key] for key in ("client_id", "app_id", "config_id", "helper_url", "scopes", "expires_at", "channel_id", "username") if key in config}
    result["configured"] = bool(row.get("secret_ref"))
    return result


def save_account(owner, platform, updates, account_id=None):
    if platform not in PLATFORMS:
        raise ValueError("Choose Instagram or YouTube.")
    now = time.time()
    with db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        existing = owned("accounts", account_id, owner, connection) if account_id else None
        if existing and existing["platform"] != platform:
            raise ValueError("The account platform cannot be changed.")
        values = (existing or {"external_id": "", "name": platform.title(), "secret_ref": None, "config": "{}", "state": "setup"}) | {
            key: value for key, value in updates.items() if key in {"external_id", "name", "secret_ref", "config", "state"}}
        if isinstance(values["config"], dict):
            values["config"] = encode(values["config"])
        uid = account_id or identifier()
        if values["state"] == "connected":
            duplicate = connection.execute("SELECT id FROM publishing_accounts WHERE owner=? AND platform=? AND external_id=? AND state='connected' AND id!=?", (owner, platform, str(values["external_id"]), uid)).fetchone()
            if duplicate:
                raise ValueError("This destination is already connected. Use the existing account to avoid duplicate posts.")
        if existing and (existing["external_id"] != str(values["external_id"]) or existing["config"] != values["config"] or values["state"] != "connected"):
            _account_change(connection, existing, now)
        connection.execute("""INSERT INTO publishing_accounts
            (id,owner,platform,external_id,name,secret_ref,config,state,created,updated)
            VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
            external_id=excluded.external_id,name=excluded.name,secret_ref=excluded.secret_ref,
            config=excluded.config,state=excluded.state,updated=excluded.updated""",
            (uid, owner, platform, str(values["external_id"]), str(values["name"])[:200], values["secret_ref"],
             values["config"], values["state"], now, now))
    return owned("accounts", uid, owner)


def _account_change(connection, account, now):
    active = connection.execute("""SELECT id FROM publishing_deliveries WHERE account_id=? AND
        (state IN ('publishing','unknown_result') OR (state='preparing' AND lease_until>?)) LIMIT 1""", (account["id"], now)).fetchone()
    if active:
        raise ValueError("Pause the queue and let the current preparation finish, or reconcile the uncertain publication, before changing this account.")
    batches = connection.execute("""SELECT DISTINCT b.* FROM publishing_batches b JOIN publishing_posts p ON p.batch_id=b.id
        JOIN publishing_deliveries d ON d.post_id=p.id WHERE d.account_id=? AND b.state NOT IN ('complete','cancelled')""", (account["id"],)).fetchall()
    for row in batches:
        _editable(connection, dict(row), now)
    for row in batches:
        _invalidate(connection, row["id"], now)


def prepare_account_change(owner, uid):
    """Deactivate dispatch before OAuth or Keychain can change account identity."""
    now = time.time()
    with db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        account = owned("accounts", uid, owner, connection)
        _account_change(connection, account, now)
        connection.execute("UPDATE publishing_accounts SET state='not_connected',updated=? WHERE id=?", (now, uid))
    return owned("accounts", uid, owner)


def snapshot(owner, path, name, metadata=None, attribution="", source_clip=None, expected_digest=None):
    path = Path(path)
    if not path.is_file() or path.is_symlink():
        raise ValueError("Choose an existing video file.")
    info = metadata if metadata is not None else probe_details(path)
    if not isinstance(info, dict) or info.get("duration_ms", 0) < 1000:
        raise ValueError("Choose a playable video at least one second long.")
    digest = digest_file(path)
    if expected_digest and digest != expected_digest:
        raise ValueError("The verified export changed. Finish rebuilding and verifying the batch before importing it.")
    uid = identifier()
    target = ROOT / "publishing" / "assets" / (uid + ".mp4")
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.link(path, target)
    except OSError as exc:
        if exc.errno not in (errno.EXDEV, errno.EPERM, errno.ENOTSUP):
            raise
        if shutil.disk_usage(ROOT).free < RESERVE + path.stat().st_size:
            raise ValueError("Free enough disk space for the video and a 3 GB reserve before importing.")
        shutil.copyfile(path, target)
    try:
        # Detect any concurrent replacement or in-place write during snapshot creation.
        if digest_file(target) != digest:
            raise ValueError("The video changed while being imported. Retry after the export finishes.")
        with db() as connection:
            connection.execute("INSERT OR IGNORE INTO publishing_assets (id,owner,name,path,sha256,bytes,metadata,attribution,source_clip,created) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (uid, owner, Path(str(name)).name[:240] or "Video", str(target), digest, target.stat().st_size,
                 encode(info), str(attribution).strip(), source_clip, time.time()))
            row = dict(connection.execute("SELECT * FROM publishing_assets WHERE owner=? AND sha256=?", (owner, digest)).fetchone())
        if row["id"] != uid:
            target.unlink(missing_ok=True)
        return public_asset(row)
    except BaseException:
        target.unlink(missing_ok=True)
        raise


def upload(owner, stream, length, name):
    if type(length) is not int or not 0 < length <= MAX_UPLOAD:
        raise ValueError("Upload a video up to 4 GB with a Content-Length header.")
    if shutil.disk_usage(ROOT).free < RESERVE + length:
        raise ValueError("Free enough space for this upload and a 3 GB reserve.")
    target = ROOT / "publishing" / (identifier() + ".upload")
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with target.open("xb") as output:
            remaining = length
            while remaining:
                block = stream.read(min(1024**2, remaining))
                if not block:
                    raise ValueError("The upload ended before the video was complete.")
                output.write(block)
                remaining -= len(block)
        return snapshot(owner, target, name)
    finally:
        target.unlink(missing_ok=True)


def import_clips(owner, clip_ids):
    if not isinstance(clip_ids, list) or not 1 <= len(clip_ids) <= 500 or len(set(clip_ids)) != len(clip_ids):
        raise ValueError("Choose between 1 and 500 different ready clips.")
    records = []
    for uid in clip_ids:
        if not isinstance(uid, str) or not TOKEN.fullmatch(uid):
            raise LookupError
        rows = query("""SELECT c.*,s.name FROM clips c JOIN jobs j ON j.id=c.job
            JOIN sources s ON s.id=j.source WHERE c.id=? AND j.owner=? AND c.state='ready'""", (uid, owner))
        if not rows:
            raise LookupError
        records.append(rows[0])
    return [snapshot(owner, ROOT / row["job"] / (row["id"] + ".mp4"),
                     f"{Path(row['name']).stem} - {row['rank']}.mp4", source_clip=row["id"]) for row in records]


def import_export(owner, batch):
    # A deliberate local gallery import, not a generic filesystem path API.
    if batch != "cartoon-100":
        raise ValueError("Choose the known cartoon-100 export batch.")
    directory = (ROOT / "exports" / batch).resolve()
    manifest = directory / "batch-state.json"
    if not manifest.is_file() or manifest.is_symlink():
        raise ValueError("The cartoon-100 batch is not available on this Mac.")
    data = json.loads(manifest.read_text())
    if data.get("final_edition", {}).get("complete") is False:
        raise ExportRebuilding("The 100-clip final edition is being rebuilt. Import it after all 100 videos have been verified.")
    records = sorted(data.get("clips", {}).items(), key=lambda pair: int(pair[0]))
    if not records or len(records) > 500:
        raise ValueError("The export batch has no ready videos.")
    checked = []
    edition = data.get("final_edition", {})
    expected_version = edition.get("version")
    if expected_version and (edition.get("complete") is not True or len(records) != 100):
        raise ExportRebuilding("The final edition needs all 100 verified videos before it can be imported.")
    for _, row in records:
        path = Path(row.get("path", "")).resolve()
        if not path.is_relative_to(directory) or path.suffix.lower() != ".mp4" or row.get("state") != "ready":
            raise ValueError("The export batch contains an unfinished video or an invalid path.")
        if expected_version and (row.get("artifact", {}).get("version") != expected_version or not row.get("artifact", {}).get("full_decode_verified")):
            raise ExportRebuilding("The batch contains mixed or unverified editions. Finish rebuilding all 100 videos before importing it.")
        checked.append((row, path))
    return [snapshot(owner, path, row.get("title", path.stem) + ".mp4", attribution=row.get("description", ""), expected_digest=row.get("artifact", {}).get("sha256"))
            for row, path in checked]


def _text(value, label, limit=12000):
    if not isinstance(value, str) or len(value) > limit or "\x00" in value:
        raise ValueError(f"Choose valid {label} of at most {limit:,} characters.")
    return value.strip()


def _tags(value):
    if isinstance(value, str):
        value = value.replace(",", " ").split()
    if not isinstance(value, list) or len(value) > 100:
        raise ValueError("Use a list of hashtags or separate them with spaces.")
    result = []
    for tag in value:
        if not isinstance(tag, str) or not re.fullmatch(r"#?\w{1,100}", tag, re.UNICODE):
            raise ValueError("Hashtags can contain letters, numbers and underscores.")
        tag = "#" + tag.lstrip("#")
        if tag.lower() not in {item.lower() for item in result}:
            result.append(tag)
    return result


def content(values, asset, index, previous=None):
    base = previous or {}
    title = _text(values.get("title", base.get("title", "{title}")), "a title", 1000)
    caption = _text(values.get("caption", base.get("caption", "")), "a caption")
    hashtags = _tags(values.get("hashtags", base.get("hashtags", [])))
    overrides = values.get("platforms", base.get("platforms", {}))
    if not isinstance(overrides, dict) or set(overrides) - PLATFORMS:
        raise ValueError("Choose valid platform caption overrides.")
    # A common caption edit also changes inherited platform values, while explicit
    # platform overrides remain independent. Stored content is already expanded.
    if previous and "platforms" not in values:
        overrides = {platform: dict(record) for platform, record in overrides.items()}
        for raw in overrides.values():
            for field in ("title", "caption", "hashtags"):
                if field in values and raw.get(field) == base.get(field):
                    raw.pop(field, None)
    substitutions = {"filename": asset["name"], "title": Path(asset["name"]).stem, "index": str(index)}
    def expand(text):
        for key, value in substitutions.items():
            text = text.replace("{" + key + "}", value)
        return text
    result = {"title": expand(title), "caption": expand(caption), "hashtags": hashtags, "platforms": {}}
    for platform in PLATFORMS:
        raw = overrides.get(platform, {})
        if not isinstance(raw, dict):
            raise ValueError("Choose valid platform caption overrides.")
        record = {"title": expand(_text(raw.get("title", title), "a title", 1000)),
                  "caption": expand(_text(raw.get("caption", caption), "a caption")),
                  "hashtags": _tags(raw.get("hashtags", hashtags))}
        if platform == "youtube":
            record["made_for_kids"] = raw.get("made_for_kids", values.get("made_for_kids", base.get("platforms", {}).get("youtube", {}).get("made_for_kids")))
            record["privacy"] = raw.get("privacy", values.get("privacy", base.get("platforms", {}).get("youtube", {}).get("privacy")))
        result["platforms"][platform] = record
    return result


def post_for_platform(post, asset, platform):
    payload = post["content"] if isinstance(post["content"], dict) else json.loads(post["content"])
    specific = payload["platforms"][platform]
    # Credits are never silently dropped or truncated; they live below the video.
    description = "\n\n".join(part for part in (specific["caption"], " ".join(specific["hashtags"]), asset.get("attribution", "")) if part)
    return {"id": post["id"], "title": specific["title"], "caption": description, "assembled_caption": True,
            "description": description, "hashtags": specific["hashtags"],
            "made_for_kids": specific.get("made_for_kids"), "privacy": specific.get("privacy"),
            "due_at": post["due_at"]}


def create_batch(owner, values):
    asset_ids, account_ids = values.get("asset_ids"), values.get("account_ids", [])
    if not isinstance(asset_ids, list) or not 1 <= len(asset_ids) <= 500 or len(set(asset_ids)) != len(asset_ids):
        raise ValueError("Choose between 1 and 500 different videos.")
    if not isinstance(account_ids, list) or len(account_ids) > 10 or len(set(account_ids)) != len(account_ids):
        raise ValueError("Choose valid destination accounts.")
    times = schedule_times(values, len(asset_ids))
    name = _text(values.get("name", "Publishing queue"), "a queue name", 200) or "Publishing queue"
    now, uid = time.time(), identifier()
    defaults = {key: values[key] for key in ("title", "caption", "hashtags", "platforms", "made_for_kids", "privacy") if key in values}
    with db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        assets = [owned("assets", key, owner, connection) for key in asset_ids]
        accounts = [owned("accounts", key, owner, connection) for key in account_ids]
        connection.execute("INSERT INTO publishing_batches(id,owner,name,timezone,cron,start_at,defaults,created,updated) VALUES (?,?,?,?,?,?,?,?,?)",
            (uid, owner, name, values.get("timezone", "UTC"), values["cron"], timestamp(values.get("start_at", utc(now)), values.get("timezone", "UTC")), encode(defaults), now, now))
        for position, (asset, due) in enumerate(zip(assets, times), 1):
            pid = identifier()
            contents = content(defaults, asset, position)
            connection.execute("INSERT INTO publishing_posts(id,owner,batch_id,asset_id,position,title,content,due_at,created,updated) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (pid, owner, uid, asset["id"], position, contents["title"], encode(contents), due, now, now))
            for account in accounts:
                did = identifier()
                connection.execute("INSERT INTO publishing_deliveries(id,owner,post_id,account_id,platform,idempotency_key,created,updated) VALUES (?,?,?,?,?,?,?,?)",
                    (did, owner, pid, account["id"], account["platform"], did, now, now))
    return batch_detail(owner, uid)


def _decode_post(row):
    result = dict(row)
    result.pop("owner", None)
    result["content"] = json.loads(result["content"])
    result["due_at"] = utc(result["due_at"])
    return result


def public_delivery(row):
    result = {key: value for key, value in dict(row).items() if key not in {"owner", "provider_data", "lease_owner", "lease_until", "idempotency_key"}}
    for field in ("due_at", "published_at", "prepared_at", "next_attempt"):
        if result.get(field):
            result[field] = utc(result[field])
    return result


def _public_batch(row):
    result = dict(row)
    result.pop("owner", None)
    result["defaults"] = json.loads(result["defaults"])
    result["start_at"] = utc(result["start_at"])
    rows = query("SELECT state,count(*) n FROM publishing_posts WHERE batch_id=? GROUP BY state", (result["id"],))
    result["counts"] = {row["state"]: row["n"] for row in rows}
    result["count"] = sum(result["counts"].values())
    result["attention_count"] = sum(result["counts"].get(state, 0) for state in ("needs_reschedule", "unknown_result", "failed", "partial"))
    upcoming = query("SELECT MIN(due_at) due FROM publishing_posts WHERE batch_id=? AND state NOT IN ('published','cancelled')", (result["id"],))[0]["due"]
    result["next_due_at"] = utc(upcoming) if upcoming is not None else None
    return result


def batch_detail(owner, uid):
    batch = owned("batches", uid, owner)
    posts = [_decode_post(row) for row in query("SELECT * FROM publishing_posts WHERE batch_id=? AND owner=? ORDER BY position", (uid, owner))]
    deliveries = query("SELECT d.* FROM publishing_deliveries d JOIN publishing_posts p ON p.id=d.post_id WHERE p.batch_id=? AND d.owner=?", (uid, owner))
    assets = {row["id"]: public_asset(row) for row in query("SELECT a.* FROM publishing_assets a JOIN publishing_posts p ON p.asset_id=a.id WHERE p.batch_id=? AND a.owner=?", (uid, owner))}
    for post in posts:
        post["deliveries"] = [public_delivery(row) for row in deliveries if row["post_id"] == post["id"]]
        post["asset"] = assets[post["asset_id"]]
    return {"batch": _public_batch(batch), "posts": posts,
            "accounts": [public_account(row) for row in query("SELECT * FROM publishing_accounts WHERE owner=?", (owner,))]}


def _editable(connection, batch, now):
    if batch["state"] in ("cancelled", "complete"):
        raise ValueError("This queue is finished. Create a new draft to post it again.")
    active = connection.execute("""SELECT d.state FROM publishing_deliveries d JOIN publishing_posts p ON p.id=d.post_id
        WHERE p.batch_id=? AND d.state IN ('unknown_result','publishing') LIMIT 1""", (batch["id"],)).fetchone()
    if active:
        raise ValueError("A publication is in progress or needs reconciliation. Resolve its result before editing this queue.")


def _invalidate(connection, batch_id, now):
    connection.execute("UPDATE publishing_batches SET state='draft',revision=revision+1,reviewed_revision=NULL,updated=? WHERE id=?", (now, batch_id))
    connection.execute("UPDATE publishing_posts SET state='draft',updated=? WHERE batch_id=? AND state NOT IN ('published','cancelled')", (now, batch_id))
    connection.execute("""UPDATE publishing_attempts SET state='invalidated',finished=?,error='The reviewed queue changed.' WHERE finished IS NULL
        AND delivery_id IN (SELECT d.id FROM publishing_deliveries d JOIN publishing_posts p ON p.id=d.post_id WHERE p.batch_id=? AND d.state NOT IN ('published','cancelled'))""", (now, batch_id))
    # Keep remote preparation IDs: the dispatcher must not accidentally start duplicate uploads.
    connection.execute("""UPDATE publishing_deliveries SET state='draft',error=NULL,next_attempt=0,prepared_at=NULL,lease_owner=NULL,lease_until=NULL,updated=?
        WHERE post_id IN (SELECT id FROM publishing_posts WHERE batch_id=?) AND state NOT IN ('published','cancelled')""", (now, batch_id))


def validation_errors(owner, uid, now=None, verify_files=True):
    now = time.time() if now is None else now
    detail = batch_detail(owner, uid)
    errors = []
    accounts = {row["id"]: row for row in query("SELECT * FROM publishing_accounts WHERE owner=?", (owner,))}
    for post in detail["posts"]:
        pending = [row for row in post["deliveries"] if row["state"] not in FINAL]
        if post["state"] == "cancelled" or post["state"] == "published":
            continue
        label = f"Video {post['position']}"
        if timestamp(post["due_at"]) < now:
            errors.append(f"{label}: choose a future publishing time.")
        if not pending:
            errors.append(f"{label}: choose at least one destination account.")
        asset = owned("assets", post["asset_id"], owner)
        info = json.loads(asset["metadata"])
        if verify_files and (not Path(asset["path"]).is_file() or digest_file(asset["path"]) != asset["sha256"]):
            errors.append(f"{label}: the pinned video is missing or changed; import it again.")
        for delivery in pending:
            account = accounts.get(delivery["account_id"])
            if not account or account["state"] != "connected" or not account["secret_ref"]:
                errors.append(f"{label}: connect the {delivery['platform']} destination first.")
            platform = delivery["platform"]
            payload = post_for_platform(post, asset, platform)
            if platform == "youtube":
                if type(payload["made_for_kids"]) is not bool or payload["privacy"] not in {"public", "unlisted", "private"}:
                    errors.append(f"{label}: explicitly select YouTube audience and visibility.")
                if not 1 <= len(payload["title"]) <= 100 or len(payload["description"].encode("utf-8")) > 5000 or any(char in payload["title"] for char in "<>"):
                    errors.append(f"{label}: YouTube title must have 1–100 characters and description at most 5,000, including credits.")
                if info.get("duration_ms", 0) > 180000 or info.get("width", 0) > info.get("height", 0):
                    errors.append(f"{label}: Shorts require a square or vertical video up to three minutes.")
            if platform == "instagram":
                if len(payload["caption"]) > 2200 or len(payload["hashtags"]) > 30:
                    errors.append(f"{label}: Instagram allows 2,200 caption characters including credits and 30 hashtags.")
                if not 3000 <= info.get("duration_ms", 0) <= 900000 or asset["bytes"] > 300 * 1024**2:
                    errors.append(f"{label}: Instagram needs a 3-second to 15-minute video no larger than 300 MB.")
                if info.get("codec") not in {"h264", "hevc"}:
                    errors.append(f"{label}: export an H.264 or HEVC version for Instagram.")
                if info.get("width", 0) > 1920:
                    errors.append(f"{label}: Instagram supports a maximum video width of 1,920 pixels.")
                technical = info.get("publishing", {})
                if technical:
                    if not ({"mov", "mp4"} & set(info.get("format", "").split(","))):
                        errors.append(f"{label}: export MP4 or MOV for Instagram.")
                    if not 23 <= technical.get("fps", 0) <= 60:
                        errors.append(f"{label}: Instagram needs 23–60 frames per second.")
                    if technical.get("pixel_format") != "yuv420p" or technical.get("field_order") not in {None, "unknown", "progressive"}:
                        errors.append(f"{label}: export progressive video with yuv420p color for Instagram.")
                    if technical.get("video_bitrate", 0) and technical["video_bitrate"] > 25_000_000:
                        errors.append(f"{label}: Instagram video bitrate must be at most 25 Mbps.")
                    if technical.get("audio_codec") != "aac" or technical.get("audio_channels") not in {1, 2} or not 0 < (technical.get("audio_sample_rate") or 0) <= 48000:
                        errors.append(f"{label}: export AAC mono or stereo audio at up to 48 kHz for Instagram.")
                    if technical.get("audio_bitrate", 0) and technical["audio_bitrate"] > 128000:
                        errors.append(f"{label}: export AAC audio at 128 kbps or less for Instagram.")
                    if technical.get("faststart") is False or technical.get("edit_lists"):
                        errors.append(f"{label}: export MP4 with faststart and no edit lists for Instagram.")
    return list(dict.fromkeys(errors))


def batch_action(owner, uid, action, values=None, now=None):
    values = values or {}
    now = time.time() if now is None else now
    validated_revision = None
    if action in {"review", "arm", "resume"}:
        validated_revision = owned("batches", uid, owner)["revision"]
        errors = validation_errors(owner, uid, now, verify_files=True)
        if errors:
            raise ValueError("\n".join(errors[:15]) + (f"\nAnd {len(errors)-15} more issues." if len(errors) > 15 else ""))
    with db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        batch = owned("batches", uid, owner, connection)
        if action != "pause":
            _editable(connection, batch, now)
        if validated_revision is not None and validated_revision != batch["revision"]:
            raise ValueError("The queue changed during validation. Review the current revision again.")
        if action == "review":
            connection.execute("UPDATE publishing_batches SET state='reviewed',reviewed_revision=revision,updated=? WHERE id=?", (now, uid))
        elif action in {"arm", "resume"}:
            if batch["reviewed_revision"] != batch["revision"] or batch["state"] not in {"reviewed", "paused"}:
                raise ValueError("Review the current queue revision before arming it.")
            connection.execute("UPDATE publishing_batches SET state='armed',updated=? WHERE id=?", (now, uid))
            connection.execute("UPDATE publishing_posts SET state='queued',updated=? WHERE batch_id=? AND state NOT IN ('published','cancelled')", (now, uid))
            connection.execute("""UPDATE publishing_deliveries SET state=CASE WHEN prepared_at IS NOT NULL THEN 'prepared' ELSE 'queued' END,error=NULL,updated=?
                WHERE post_id IN (SELECT id FROM publishing_posts WHERE batch_id=?) AND state IN ('draft','blocked','failed','needs_reschedule')""", (now, uid))
        elif action == "pause":
            if batch["state"] != "armed":
                raise ValueError("Only an armed queue can be paused.")
            connection.execute("UPDATE publishing_batches SET state='paused',updated=? WHERE id=?", (now, uid))
        elif action == "cancel":
            connection.execute("UPDATE publishing_batches SET state='cancelled',updated=? WHERE id=?", (now, uid))
            connection.execute("UPDATE publishing_posts SET state='cancelled',updated=? WHERE batch_id=? AND state!='published'", (now, uid))
            connection.execute("UPDATE publishing_deliveries SET state='cancelled',lease_owner=NULL,lease_until=NULL,updated=? WHERE post_id IN (SELECT id FROM publishing_posts WHERE batch_id=?) AND state!='published'", (now, uid))
            connection.execute("UPDATE publishing_attempts SET state='cancelled',finished=? WHERE finished IS NULL AND delivery_id IN (SELECT d.id FROM publishing_deliveries d JOIN publishing_posts p ON p.id=d.post_id WHERE p.batch_id=? AND d.state='cancelled')", (now, uid))
        elif action in {"reschedule", "reorder", "update"}:
            posts = [dict(row) for row in connection.execute("SELECT * FROM publishing_posts WHERE batch_id=? AND state NOT IN ('published','cancelled') ORDER BY position", (uid,))]
            if not posts:
                raise ValueError("There are no pending videos to update.")
            if action == "reschedule":
                schedule = {"timezone": values.get("timezone", batch["timezone"]), "cron": values.get("cron", batch["cron"]), "start_at": values.get("start_at", utc(now + 60))}
                times = schedule_times(schedule, len(posts), now)
                for post, due in zip(posts, times):
                    connection.execute("UPDATE publishing_posts SET due_at=?,updated=? WHERE id=?", (due, now, post["id"]))
                connection.execute("UPDATE publishing_batches SET timezone=?,cron=?,start_at=? WHERE id=?", (schedule["timezone"], schedule["cron"], timestamp(schedule["start_at"], schedule["timezone"]), uid))
            elif action == "reorder":
                ids = values.get("post_ids")
                if not isinstance(ids, list) or len(ids) != len(posts) or set(ids) != {post["id"] for post in posts}:
                    raise ValueError("Reorder must include every pending video exactly once.")
                slots = sorted((post["position"], post["due_at"]) for post in posts)
                # Negative temporary positions avoid the unique constraint during swaps.
                for position, pid in enumerate(ids, 1):
                    connection.execute("UPDATE publishing_posts SET position=? WHERE id=?", (-position, pid))
                for pid, (position, due) in zip(ids, slots):
                    connection.execute("UPDATE publishing_posts SET position=?,due_at=?,updated=? WHERE id=?", (position, due, now, pid))
            else:
                defaults = json.loads(batch["defaults"]) | {key: values[key] for key in ("title", "caption", "hashtags", "platforms", "made_for_kids", "privacy") if key in values}
                if "name" in values:
                    connection.execute("UPDATE publishing_batches SET name=? WHERE id=?", (_text(values["name"], "a queue name", 200), uid))
                account_ids = values.get("account_ids")
                if account_ids is not None:
                    if not isinstance(account_ids, list) or len(account_ids) > 10 or len(set(account_ids)) != len(account_ids):
                        raise ValueError("Choose valid destination accounts.")
                    accounts = [owned("accounts", aid, owner, connection) for aid in account_ids]
                for post in posts:
                    asset = owned("assets", post["asset_id"], owner, connection)
                    payload = content(defaults, asset, post["position"])
                    connection.execute("UPDATE publishing_posts SET title=?,content=? WHERE id=?", (payload["title"], encode(payload), post["id"]))
                    if account_ids is not None:
                        current = list(connection.execute("SELECT * FROM publishing_deliveries WHERE post_id=?", (post["id"],)))
                        for item in current:
                            if item["account_id"] not in account_ids and item["state"] != "published":
                                connection.execute("UPDATE publishing_deliveries SET state='cancelled',updated=? WHERE id=?", (now, item["id"]))
                        for account in accounts:
                            match = next((item for item in current if item["account_id"] == account["id"]), None)
                            if match:
                                if match["state"] == "cancelled":
                                    connection.execute("UPDATE publishing_deliveries SET state='draft' WHERE id=?", (match["id"],))
                            else:
                                did = identifier()
                                connection.execute("INSERT INTO publishing_deliveries(id,owner,post_id,account_id,platform,idempotency_key,created,updated) VALUES (?,?,?,?,?,?,?,?)", (did, owner, post["id"], account["id"], account["platform"], did, now, now))
                connection.execute("UPDATE publishing_batches SET defaults=? WHERE id=?", (encode(defaults), uid))
            _invalidate(connection, uid, now)
        else:
            raise LookupError
    return batch_detail(owner, uid)


def post_action(owner, uid, action, values=None, now=None):
    now = time.time() if now is None else now
    values = values or {}
    with db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        post = owned("posts", uid, owner, connection)
        batch = owned("batches", post["batch_id"], owner, connection)
        _editable(connection, batch, now)
        if post["state"] in FINAL:
            raise ValueError("This video is already published or cancelled.")
        if action == "cancel":
            connection.execute("UPDATE publishing_posts SET state='cancelled',updated=? WHERE id=?", (now, uid))
            connection.execute("UPDATE publishing_deliveries SET state='cancelled',lease_owner=NULL,lease_until=NULL,updated=? WHERE post_id=? AND state!='published'", (now, uid))
            connection.execute("UPDATE publishing_attempts SET state='cancelled',finished=? WHERE finished IS NULL AND delivery_id IN (SELECT id FROM publishing_deliveries WHERE post_id=? AND state='cancelled')", (now, uid))
            connection.execute("UPDATE publishing_batches SET state='draft',revision=revision+1,reviewed_revision=NULL,updated=? WHERE id=?", (now, batch["id"]))
        elif action == "update":
            asset = owned("assets", post["asset_id"], owner, connection)
            payload = content(values, asset, post["position"], json.loads(post["content"]))
            due = timestamp(values["due_at"], batch["timezone"]) if "due_at" in values else post["due_at"]
            connection.execute("UPDATE publishing_posts SET title=?,content=?,due_at=?,updated=? WHERE id=?", (payload["title"], encode(payload), due, now, uid))
            _invalidate(connection, batch["id"], now)
        else:
            raise LookupError
    return batch_detail(owner, batch["id"])


def history(owner):
    rows = query("""SELECT d.*,p.title,p.due_at,b.id batch_id,b.name batch_name,a.name account_name FROM publishing_deliveries d
        JOIN publishing_posts p ON p.id=d.post_id JOIN publishing_batches b ON b.id=p.batch_id
        JOIN publishing_accounts a ON a.id=d.account_id
        WHERE d.owner=? ORDER BY d.updated DESC LIMIT 500""", (owner,))
    result = []
    for row in rows:
        delivery = public_delivery(row)
        delivery["attempts"] = query("SELECT id,phase,state,started,finished,error FROM publishing_attempts WHERE delivery_id=? ORDER BY started DESC LIMIT 20", (row["id"],))
        result.append(delivery)
    return result


def status(owner):
    runtime = query("SELECT * FROM publishing_runtime WHERE name='heartbeat'")
    last = runtime[0]["updated"] if runtime else None
    counts = query("SELECT state,count(*) n FROM publishing_deliveries WHERE owner=? GROUP BY state", (owner,))
    return {"worker": {"online": bool(last and time.time() - last < 90), "last_seen": utc(last) if last else None},
            "accounts": [public_account(row) for row in query("SELECT * FROM publishing_accounts WHERE owner=? ORDER BY created", (owner,))],
            "counts": {row["state"]: row["n"] for row in counts},
            "capabilities": {"platforms": sorted(PLATFORMS), "max_batch": 500, "missed_policy": "needs_reschedule", "due_window_seconds": 60, "prepare_ahead_minutes": 30, "requires_review": True}}
