"""Official social upload adapters. Credentials live only in the macOS Keychain.

The publisher supplies a durable checkpoint callback. Never discard a resumable
session/container or repeat an uncertain public publish with a new remote object.
Network and credential dependencies are injectable for offline tests.
"""
import base64
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
import hashlib
import hmac
import http.client
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import secrets
import sys
import threading
import time
from urllib.parse import parse_qs, urlencode, urlsplit

from .public_network import direct_connection, https_url

GRAPH = "https://graph.facebook.com/v27.0"
GOOGLE = "https://www.googleapis.com"
YT_SCOPE = "https://www.googleapis.com/auth/youtube.force-ssl"
MAX_RESPONSE = 2 * 1024 * 1024
CHUNK = 8 * 1024 * 1024


class ProviderError(RuntimeError):
    def __init__(self, message, *, category="provider", retryable=False,
                 retry_after=60, uncertain=False):
        super().__init__(message)
        self.category, self.retryable = category, retryable
        self.retry_after, self.uncertain = retry_after, uncertain


@dataclass
class Response:
    status: int
    headers: dict
    body: bytes = b""

    def json(self):
        try:
            return json.loads(self.body or b"{}")
        except (ValueError, UnicodeError):
            raise ProviderError("The provider returned an invalid response.",
                                category="transient", retryable=True) from None


def retry_delay(headers):
    value = headers.get("retry-after", "")
    try:
        return max(1, min(86400, float(value)))
    except (TypeError, ValueError):
        try:
            return max(1, min(86400, parsedate_to_datetime(value).timestamp() - time.time()))
        except (ValueError, TypeError, OverflowError):
            return 60


def checked(response):
    if response.status < 400:
        return response
    try:
        error = response.json().get("error", {})
        if not isinstance(error, dict):
            error = {}
        reasons = [item.get("reason", "") for item in error.get("errors", [])]
        code = error.get("code")
        transient = error.get("is_transient", False)
    except (ProviderError, AttributeError, TypeError):
        error, reasons, code, transient = {}, [], None, False
    # Do not return provider messages: they can reflect codes, URLs or secrets.
    if response.status == 401 or code in (102, 190) or "authError" in reasons:
        raise ProviderError("This account needs to be connected again.", category="auth")
    if any(r in ("quotaExceeded", "dailyLimitExceeded", "uploadLimitExceeded") for r in reasons) or code in (4, 17, 32, 613):
        raise ProviderError("The account or API quota is exhausted. Retry after the quota resets.",
                            category="quota", retryable=True, retry_after=max(3600, retry_delay(response.headers)))
    if response.status in (408, 425, 429) or response.status >= 500 or transient:
        raise ProviderError("The provider is temporarily unavailable.", category="transient",
                            retryable=True, retry_after=retry_delay(response.headers))
    if response.status == 403 or code in (10, 200):
        raise ProviderError("The app or account lacks publishing permission. Check account setup.", category="permission")
    raise ProviderError("The provider rejected this request. Check the media and account settings.", category="validation")


class Transport:
    """Public HTTPS, pinned DNS, no redirects and no request/response logging."""
    def request(self, method, url, *, headers=None, json_body=None, form=None,
                data=None, allowed_hosts=None):
        parsed = https_url(url)
        if allowed_hosts and parsed.hostname not in allowed_hosts:
            raise ProviderError("The provider returned an unexpected upload host.", category="validation")
        headers = dict(headers or {})
        if json_body is not None:
            data = json.dumps(json_body, ensure_ascii=False).encode()
            headers["Content-Type"] = "application/json; charset=utf-8"
        elif form is not None:
            data = urlencode(form).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        if isinstance(data, bytes):
            headers["Content-Length"] = str(len(data))
        connection = direct_connection(parsed.hostname)
        try:
            path = parsed.path or "/"
            if parsed.query:
                path += "?" + parsed.query
            connection.request(method, path, body=data, headers=headers)
            raw = connection.getresponse()
            body = raw.read(MAX_RESPONSE + 1)
            if len(body) > MAX_RESPONSE:
                raise ProviderError("The provider response is too large.", category="validation")
            result = Response(raw.status, {k.lower(): v for k, v in raw.getheaders()}, body)
            if 300 <= result.status < 400 and result.status != 308:
                raise ProviderError("The provider returned an unexpected redirect.", category="validation")
            return result
        except (OSError, TimeoutError, http.client.HTTPException) as exc:
            raise ProviderError("The provider could not be reached. The saved upload can be resumed.",
                                category="network", retryable=True) from exc
        finally:
            connection.close()


class KeychainStore:
    """Explicit macOS backend; never accepts a plaintext keyring fallback."""
    service = "com.clipfarm.publisher"

    def __init__(self):
        self.lock = threading.RLock()

    def backend(self):
        if sys.platform != "darwin":
            raise ProviderError("Publishing credentials require the macOS Keychain on this Mac.", category="setup")
        try:
            from keyring.backends.macOS import Keyring
            return Keyring()
        except ImportError:
            raise ProviderError("Install publishing support: .venv/bin/python -m pip install -r requirements-publishing.txt", category="setup") from None

    def get(self, ref):
        with self.lock:
            try:
                raw = self.backend().get_password(self.service, ref)
                if not raw:
                    raise ProviderError("Saved credentials are missing. Connect this account again.", category="auth")
                return json.loads(raw)
            except ProviderError:
                raise
            except Exception:
                raise ProviderError("The macOS Keychain is locked or unavailable. Unlock it before publishing.", category="auth") from None

    def set(self, ref, value):
        with self.lock:
            try:
                self.backend().set_password(self.service, ref, json.dumps(value))
            except ProviderError:
                raise
            except Exception:
                raise ProviderError("The macOS Keychain could not save these credentials.", category="setup") from None

    def delete(self, ref):
        with self.lock:
            try:
                self.backend().delete_password(self.service, ref)
            except ProviderError:
                raise
            except Exception:
                raise ProviderError("The macOS Keychain could not remove these credentials.", category="setup") from None


def _config(account):
    value = account.get("config", {})
    return json.loads(value) if isinstance(value, str) else dict(value or {})


def _state(delivery):
    value = delivery.get("provider_data", {})
    return json.loads(value) if isinstance(value, str) else dict(value or {})


def _asset_path(asset):
    return Path(asset.get("path") or asset.get("file_path") or asset.get("snapshot_path") or "")


def _tags(value):
    if isinstance(value, str):
        value = value.replace(",", " ").split()
    return " ".join("#" + str(x).strip().lstrip("#") for x in (value or []) if str(x).strip())


def _text(post, platform):
    override = post.get(platform, {})
    if not isinstance(override, dict):
        override = {}
    value = dict(post) | override
    return value


def _fingerprint(post):
    return hashlib.sha256(json.dumps({key: post.get(key) for key in
        ("content_revision", "title", "caption", "description", "hashtags", "made_for_kids")}, sort_keys=True).encode()).hexdigest()


def _description(text, platform):
    if text.get("assembled_caption"):
        return text.get("caption", "") if platform == "instagram" else (text.get("description") or text.get("caption", ""))
    value = text.get("caption", "") if platform == "instagram" else (text.get("description") or text.get("caption", ""))
    tags = _tags(text.get("hashtags"))
    return (value + "\n\n" + tags).strip() if tags else value


def _due_guard(post):
    due = post.get("due_at")
    if isinstance(due, (int, float)) and not due <= time.time() < due + 60:
        raise ProviderError("The publishing window was missed. Review and reschedule this post.",
                            category="timing", retryable=True, retry_after=60)


class BaseProvider:
    def __init__(self, store=None, transport=None):
        self.store = store or KeychainStore()
        self.http = transport or Transport()

    def save(self, state, checkpoint, **updates):
        state.update(updates)
        checkpoint({"provider_data": dict(state)})

    def result(self, state, **extra):
        return {"provider_data": dict(state), **extra}


class YouTubeProvider(BaseProvider):
    hosts = {"www.googleapis.com", "youtube.googleapis.com"}

    def token(self, account):
        value = self.store.get(account["secret_ref"])
        if value.get("access_token") and value.get("expires_at", 0) > time.time() + 120:
            return value["access_token"]
        if not value.get("refresh_token"):
            raise ProviderError("Connect YouTube again to grant offline publishing access.", category="auth")
        form = {"grant_type": "refresh_token", "client_id": _config(account)["client_id"],
                "refresh_token": value["refresh_token"]}
        if value.get("client_secret"):
            form["client_secret"] = value["client_secret"]
        response = self.http.request("POST", "https://oauth2.googleapis.com/token", form=form,
                                     allowed_hosts={"oauth2.googleapis.com"})
        if response.status == 400:
            raise ProviderError("Google authorization has expired or was revoked. Connect again.", category="auth")
        token = checked(response).json()
        if not token.get("access_token"):
            raise ProviderError("Google did not return an access token.", category="auth")
        value.update(access_token=token["access_token"], expires_at=time.time() + token.get("expires_in", 3600))
        if token.get("refresh_token"):
            value["refresh_token"] = token["refresh_token"]
        self.store.set(account["secret_ref"], value)
        return value["access_token"]

    def call(self, method, url, account, **kwargs):
        headers = kwargs.pop("headers", {}) | {"Authorization": "Bearer " + self.token(account)}
        return checked(self.http.request(method, url, headers=headers, allowed_hosts=self.hosts, **kwargs))

    def prepare(self, account, asset, post, delivery, checkpoint):
        state, text = _state(delivery), _text(post, "youtube")
        fingerprint = _fingerprint(text)
        description = _description(text, "youtube")
        path = _asset_path(asset)
        size = path.stat().st_size
        title = text.get("title") or path.stem
        if text.get("made_for_kids") not in (True, False, 0, 1):
            raise ProviderError("Choose the YouTube made-for-kids audience before uploading.", category="validation")
        if len(title) > 100 or len(description.encode("utf-8")) > 5000:
            raise ProviderError("YouTube title or description exceeds its limit.", category="validation")
        metadata = {"snippet": {"title": title, "description": description, "categoryId": "1"},
                    "status": {"privacyStatus": "private", "selfDeclaredMadeForKids": bool(text["made_for_kids"]),
                               "embeddable": True, "publicStatsViewable": True, "license": "youtube"}}
        if state.get("video_id") and state.get("metadata_fingerprint") != fingerprint:
            if state.get("publish_intent") or state.get("published"):
                raise ProviderError("This video may already be public. Reconcile it before changing its metadata.", category="unknown_result", uncertain=True)
            self.call("PUT", GOOGLE + "/youtube/v3/videos?part=snippet,status", account,
                      json_body={"id": state["video_id"], **metadata})
            self.save(state, checkpoint, metadata_fingerprint=fingerprint)
        if not state.get("video_id"):
            if not state.get("session_url"):
                response = self.call("POST", GOOGLE + "/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status", account,
                    headers={"X-Upload-Content-Length": str(size), "X-Upload-Content-Type": "video/mp4"},
                    json_body=metadata)
                session = response.headers.get("location")
                if not session or https_url(session).hostname not in self.hosts:
                    raise ProviderError("Google did not return a valid resumable upload session.", category="validation")
                self.save(state, checkpoint, session_url=session, uploaded_bytes=0, upload_started=time.time(), metadata_fingerprint=fingerprint)
            else:
                response = self.call("PUT", state["session_url"], account,
                    headers={"Content-Length": "0", "Content-Range": f"bytes */{size}"}, data=b"")
                self._upload_response(response, state, checkpoint, size)
            if not state.get("video_id"):
                with path.open("rb") as stream:
                    stream.seek(state.get("uploaded_bytes", 0))
                    while not state.get("video_id"):
                        offset = stream.tell()
                        chunk = stream.read(CHUNK)
                        if not chunk:
                            raise ProviderError("Google has not confirmed the completed upload; it will be checked again.", category="transient", retryable=True)
                        response = self.call("PUT", state["session_url"], account,
                            headers={"Content-Type": "video/mp4", "Content-Range": f"bytes {offset}-{offset + len(chunk) - 1}/{size}"}, data=chunk)
                        self._upload_response(response, state, checkpoint, size)
                        if state.get("uploaded_bytes", 0) != stream.tell() and not state.get("video_id"):
                            stream.seek(state.get("uploaded_bytes", 0))
        if state.get("metadata_fingerprint") != fingerprint:
            self.call("PUT", GOOGLE + "/youtube/v3/videos?part=snippet,status", account,
                      json_body={"id": state["video_id"], **metadata})
            self.save(state, checkpoint, metadata_fingerprint=fingerprint)
        response = self.call("GET", GOOGLE + "/youtube/v3/videos?" + urlencode({"part": "status,processingDetails", "id": state["video_id"]}), account).json()
        items = response.get("items", [])
        if not items:
            raise ProviderError("The uploaded YouTube video cannot be found. Reconnect or inspect it in YouTube Studio.", category="auth")
        item = items[0]
        processing = item.get("processingDetails", {}).get("processingStatus")
        status = item.get("status", {}).get("uploadStatus")
        if processing in ("failed", "terminated") or status in ("failed", "rejected", "deleted"):
            raise ProviderError("YouTube could not process this video. Inspect it in YouTube Studio.", category="media")
        ready = processing == "succeeded" or status == "processed"
        self.save(state, checkpoint, ready=ready)
        return self.result(state, ready=ready, retry_after=60, remote_id=state["video_id"], url="https://youtu.be/" + state["video_id"])

    def _upload_response(self, response, state, checkpoint, size):
        if response.status == 308:
            value = response.headers.get("range", "")
            try:
                offset = int(value.rsplit("-", 1)[1]) + 1 if value else 0
            except (ValueError, IndexError):
                raise ProviderError("Google returned an invalid upload offset.", category="validation") from None
            if not 0 <= offset <= size:
                raise ProviderError("Google returned an invalid upload offset.", category="validation")
            self.save(state, checkpoint, uploaded_bytes=offset)
        else:
            video_id = response.json().get("id")
            if not video_id:
                raise ProviderError("Google has not confirmed the video ID. Resume this upload instead of creating another.", category="unknown_result", uncertain=True)
            self.save(state, checkpoint, video_id=video_id, uploaded_bytes=size)
            checkpoint({"remote_id": video_id})

    def publish(self, account, asset, post, delivery, checkpoint):
        state = _state(delivery)
        video_id = state.get("video_id") or delivery.get("remote_id")
        if not video_id or not state.get("ready"):
            raise ProviderError("The YouTube upload is not ready to publish.", category="processing", retryable=True)
        text = _text(post, "youtube")
        privacy = text.get("privacy") or "public"
        if privacy not in ("public", "unlisted", "private"):
            raise ProviderError("Choose a valid YouTube privacy setting.", category="validation")
        current = self.call("GET", GOOGLE + "/youtube/v3/videos?" + urlencode({"part": "status", "id": video_id}), account).json().get("items", [])
        if not current:
            raise ProviderError("The staged YouTube video cannot be found.", category="unknown_result", uncertain=True)
        writable = {key: value for key, value in current[0].get("status", {}).items() if key in
                    ("embeddable", "license", "publicStatsViewable", "selfDeclaredMadeForKids", "containsSyntheticMedia")}
        writable.update(privacyStatus=privacy, selfDeclaredMadeForKids=bool(text.get("made_for_kids")))
        # status.update resets these values if omitted. Initial staged uploads use
        # these explicit defaults; preserve any current API-reported choices.
        writable.setdefault("embeddable", True)
        writable.setdefault("publicStatsViewable", True)
        writable.setdefault("license", "youtube")
        access = self.token(account)
        _due_guard(post)
        self.save(state, checkpoint, publish_intent=True)
        try:
            checked(self.http.request("PUT", GOOGLE + "/youtube/v3/videos?part=status",
                headers={"Authorization": "Bearer " + access}, allowed_hosts=self.hosts,
                json_body={"id": video_id, "status": writable}))
        except ProviderError as exc:
            if exc.category in ("network", "transient"):
                exc.uncertain = True
            if not exc.uncertain:
                self.save(state, checkpoint, publish_intent=False)
            raise
        self.save(state, checkpoint, published=True)
        return self.result(state, published=True, remote_id=video_id, url="https://youtu.be/" + video_id)

    def reconcile(self, account, asset, post, delivery, checkpoint):
        state = _state(delivery)
        video_id = state.get("video_id") or delivery.get("remote_id")
        if not video_id:
            return self.result(state, ready=False, published=False)
        result = self.call("GET", GOOGLE + "/youtube/v3/videos?" + urlencode({"part": "status", "id": video_id}), account).json()
        items = result.get("items", [])
        if not items:
            raise ProviderError("The saved YouTube video could not be reconciled. Inspect YouTube Studio.", category="unknown_result", uncertain=True)
        actual_privacy = items[0].get("status", {}).get("privacyStatus")
        intended_privacy = _text(post, "youtube").get("privacy") or "public"
        published = bool(state.get("publish_intent")) and actual_privacy == intended_privacy
        self.save(state, checkpoint, published=published)
        return self.result(state, published=published, definitely_not_published=not published and actual_privacy == "private",
                           ready=bool(state.get("ready")), remote_id=video_id, url="https://youtu.be/" + video_id)


class InstagramProvider(BaseProvider):
    def token(self, account):
        value = self.store.get(account["secret_ref"])
        if not value.get("access_token"):
            raise ProviderError("Connect Instagram before publishing.", category="auth")
        expiry = value.get("expires_at", 0)
        if expiry and expiry < time.time() + 86400:
            if expiry <= time.time() or not value.get("client_business_id"):
                raise ProviderError("Instagram authorization has expired. Connect again.", category="auth")
            proof = hmac.new(value["app_secret"].encode(), value["access_token"].encode(), hashlib.sha256).hexdigest()
            result = checked(self.http.request("POST", GRAPH + "/" + value["client_business_id"] + "/system_user_access_tokens",
                headers={"Authorization": "Bearer " + value["access_token"]},
                form={"appsecret_proof": proof, "system_user_id": value.get("system_user_id", ""), "set_token_expires_in_60_days": "true"},
                allowed_hosts={"graph.facebook.com"})).json()
            if not result.get("access_token"):
                raise ProviderError("Meta could not refresh this authorization. Connect again.", category="auth")
            value.update(access_token=result["access_token"], expires_at=time.time() + 60 * 86400)
            self.store.set(account["secret_ref"], value)
        return value["access_token"]

    def call(self, method, path, account, **kwargs):
        return checked(self.http.request(method, GRAPH + path,
            headers={"Authorization": "Bearer " + self.token(account)}, allowed_hosts={"graph.facebook.com"}, **kwargs))

    def prepare(self, account, asset, post, delivery, checkpoint):
        state, text = _state(delivery), _text(post, "instagram")
        fingerprint = _fingerprint(text)
        if state.get("container_id") and state.get("metadata_fingerprint") != fingerprint:
            if state.get("publish_intent") or state.get("published"):
                raise ProviderError("This Reel may already be public. Reconcile it before changing its caption.", category="unknown_result", uncertain=True)
            self.save(state, checkpoint, container_id=None, upload_uri=None, upload_complete=False,
                      upload_started=False, ready=False, container_status=None)
        if not state.get("container_id"):
            limit = self.call("GET", "/" + account["external_id"] + "/content_publishing_limit?fields=config,quota_usage", account).json()
            for value in limit.get("data", []):
                cap = value.get("config", {}).get("quota_total")
                if cap and value.get("quota_usage", 0) >= cap:
                    raise ProviderError("Instagram's rolling publishing quota is exhausted.", category="quota", retryable=True, retry_after=3600)
            caption = _description(text, "instagram")
            if len(caption) > 2200 or caption.count("#") > 30 or caption.count("@") > 20:
                raise ProviderError("Instagram caption, hashtag or mention limit exceeded.", category="validation")
            result = self.call("POST", "/" + account["external_id"] + "/media", account,
                form={"media_type": "REELS", "upload_type": "resumable", "caption": caption, "share_to_feed": "true"}).json()
            if not result.get("id") or not result.get("uri"):
                raise ProviderError("Meta did not return a resumable Reel upload.", category="validation")
            if https_url(result["uri"]).hostname != "rupload.facebook.com":
                raise ProviderError("Meta returned an unexpected upload host.", category="validation")
            self.save(state, checkpoint, container_id=result["id"], upload_uri=result["uri"], created_at=time.time(), upload_complete=False, metadata_fingerprint=fingerprint)
        if time.time() - state.get("created_at", time.time()) >= 23 * 3600:
            raise ProviderError("The Instagram container has expired. Review and reschedule this post.", category="expired")
        if not state.get("upload_complete"):
            # A lost upload response is checked through container status first.
            if state.get("upload_started"):
                result = self._status(account, state)
                if result in ("FINISHED", "IN_PROGRESS", "PUBLISHED"):
                    self.save(state, checkpoint, upload_complete=True)
                elif result == "ERROR":
                    raise ProviderError("Instagram rejected the uploaded media.", category="media")
            if not state.get("upload_complete"):
                path = _asset_path(asset)
                size = path.stat().st_size
                self.save(state, checkpoint, upload_started=True)
                with path.open("rb") as stream:
                    checked(self.http.request("POST", state["upload_uri"],
                        headers={"Authorization": "OAuth " + self.token(account), "offset": "0", "file_size": str(size),
                                 "Content-Length": str(size), "Content-Type": "application/octet-stream"},
                        data=stream, allowed_hosts={"rupload.facebook.com"}))
                self.save(state, checkpoint, upload_complete=True)
        status = self._status(account, state)
        if status in ("ERROR", "EXPIRED"):
            raise ProviderError("Instagram could not process this Reel. Review the video before rescheduling.", category="media")
        self.save(state, checkpoint, ready=status == "FINISHED", container_status=status)
        return self.result(state, ready=status == "FINISHED", retry_after=60, published=status == "PUBLISHED")

    def _status(self, account, state):
        return self.call("GET", "/" + state["container_id"] + "?fields=status_code", account).json().get("status_code", "IN_PROGRESS")

    def publish(self, account, asset, post, delivery, checkpoint):
        state = _state(delivery)
        if not state.get("container_id") or not state.get("ready"):
            raise ProviderError("The Instagram Reel is not ready to publish.", category="processing", retryable=True)
        access = self.token(account)  # Refresh before the final local due check.
        _due_guard(post)
        self.save(state, checkpoint, publish_intent=True)
        try:
            result = checked(self.http.request("POST", GRAPH + "/" + account["external_id"] + "/media_publish",
                headers={"Authorization": "Bearer " + access}, allowed_hosts={"graph.facebook.com"},
                form={"creation_id": state["container_id"]})).json()
        except ProviderError as exc:
            if exc.category in ("network", "transient"):
                exc.uncertain = True
            if not exc.uncertain:
                self.save(state, checkpoint, publish_intent=False)
            raise
        media_id = result.get("id")
        if not media_id:
            raise ProviderError("Meta has not confirmed the published media ID. Reconcile the saved container.", category="unknown_result", uncertain=True)
        self.save(state, checkpoint, media_id=media_id, published=True)
        checkpoint({"remote_id": media_id})
        # Publishing succeeded even if a subsequent permalink lookup fails.
        return self.result(state, published=True, remote_id=media_id, url=None)

    def reconcile(self, account, asset, post, delivery, checkpoint):
        state = _state(delivery)
        if not state.get("container_id"):
            return self.result(state, ready=False, published=False)
        status = self._status(account, state)
        published = status == "PUBLISHED" or state.get("published", False)
        self.save(state, checkpoint, container_status=status, published=published, ready=status == "FINISHED")
        url = None
        media_id = state.get("media_id") or delivery.get("remote_id")
        if published and media_id:
            url = self.call("GET", "/" + media_id + "?fields=permalink", account).json().get("permalink")
        return self.result(state, published=published, definitely_not_published=status == "FINISHED" and not state.get("publish_intent"),
                           ready=status == "FINISHED", remote_id=media_id, url=url)


class ProviderService:
    """Local setup and one-time connection transactions, scoped to account IDs."""
    def __init__(self, store=None, transport=None):
        self.store, self.http = store or KeychainStore(), transport or Transport()
        self.pending = {}
        self.generations = {}
        self.lock = threading.RLock()

    def _cancel_connections(self, account_id):
        """Invalidate old consent windows, including their cached success result."""
        with self.lock:
            self.generations[account_id] = self.generations.get(account_id, 0) + 1
            for pending in self.pending.values():
                if pending["account_id"] == account_id:
                    pending.pop("result", None)
                    pending.pop("code", None)
                    pending.pop("exchanged_token", None)
                    pending.update(status="failed", error="A newer account setup or connection replaced this request.")
            return self.generations[account_id]

    def configure_account(self, platform, payload, account=None):
        if platform not in ("youtube", "instagram"):
            raise ValueError("Choose YouTube or Instagram.")
        old = account or {}
        if old.get("id"):
            self._cancel_connections(old["id"])
        ref = old.get("secret_ref") or "account-" + secrets.token_urlsafe(24)
        saved = self.store.get(ref) if old.get("secret_ref") else {}
        config = _config(old)
        public_fields = ("client_id",) if platform == "youtube" else ("app_id", "config_id", "helper_url")
        secret_fields = ("client_secret",) if platform == "youtube" else ("app_secret", "helper_secret")
        for field in public_fields:
            if payload.get(field):
                config[field] = str(payload[field]).strip()
        for field in secret_fields:
            if payload.get(field):
                saved[field] = str(payload[field]).strip()
        if any(not config.get(field) for field in public_fields) or (platform == "instagram" and any(not saved.get(f) for f in secret_fields)):
            raise ValueError("Fill in the required app and HTTPS helper settings.")
        if platform == "instagram":
            parsed = https_url(config["helper_url"])
            if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
                raise ValueError("Use the HTTPS helper origin, without a path or query.")
            config["helper_url"] = config["helper_url"].rstrip("/")
        # A changed app configuration requires explicit fresh authorization.
        for field in ("access_token", "refresh_token", "expires_at", "client_business_id", "system_user_id"):
            saved.pop(field, None)
        self.store.set(ref, saved)
        return {"secret_ref": ref, "config": config, "state": "not_connected", "external_id": "",
                "name": str(payload.get("name") or ("YouTube" if platform == "youtube" else "Instagram"))[:100]}

    def begin_connection(self, account):
        generation = self._cancel_connections(account["id"])
        config = _config(account)
        credential = self.store.get(account["secret_ref"])
        ident, state = secrets.token_urlsafe(24), secrets.token_urlsafe(32)
        pending = {"account_id": account["id"], "platform": account["platform"], "state": state,
                   "expires_at": time.time() + 600, "status": "pending"}
        if account["platform"] == "youtube":
            verifier = secrets.token_urlsafe(64)
            challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
            pending["verifier"] = verifier
            class Callback(BaseHTTPRequestHandler):
                def do_GET(self):
                    parsed = urlsplit(self.path)
                    query = parse_qs(parsed.query)
                    valid = (parsed.path == "/oauth/callback" and hmac.compare_digest(query.get("state", [""])[0], state)
                             and time.time() < pending["expires_at"] and not pending.get("code"))
                    if valid and query.get("code"):
                        pending["code"] = query["code"][0]
                        message = "Authorization received. Return to ClipFarm to finish connecting."
                        status = 200
                    elif valid and query.get("error"):
                        pending.update(status="failed", error="Google authorization was cancelled.")
                        message, status = pending["error"], 400
                    else:
                        message, status = "Invalid or expired authorization. Start again in ClipFarm.", 400
                    body = ("<!doctype html><meta charset=utf-8><title>ClipFarm</title><p>" + message + "</p>").encode()
                    self.send_response(status)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)

                def log_message(self, *args):
                    pass

            server = HTTPServer(("127.0.0.1", 0), Callback)
            server.timeout = 1
            redirect = f"http://127.0.0.1:{server.server_port}/oauth/callback"
            pending["redirect_uri"] = redirect

            def listen():
                try:
                    while time.time() < pending["expires_at"] and not pending.get("code") and pending["status"] == "pending":
                        server.handle_request()
                finally:
                    server.server_close()

            threading.Thread(target=listen, daemon=True, name="clipfarm-google-oauth").start()
            params = {"client_id": config["client_id"], "redirect_uri": redirect, "response_type": "code", "scope": YT_SCOPE,
                      "state": state, "code_challenge": challenge, "code_challenge_method": "S256", "access_type": "offline", "prompt": "consent"}
            url = "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(params)
        elif account["platform"] == "instagram":
            poll_token = secrets.token_urlsafe(32)
            pending["poll_token"] = poll_token
            checked(self.http.request("PUT", config["helper_url"] + "/v1/transactions/" + state,
                headers={"Authorization": "Bearer " + credential["helper_secret"]}, json_body={"poll_token": poll_token}))
            pending["redirect_uri"] = config["helper_url"] + "/oauth/callback"
            url = "https://www.facebook.com/v27.0/dialog/oauth?" + urlencode({"client_id": config["app_id"], "redirect_uri": pending["redirect_uri"],
                  "state": state, "config_id": config["config_id"], "response_type": "code", "override_default_response_type": "true"})
        else:
            raise ValueError("Unsupported account platform.")
        with self.lock:
            if generation != self.generations.get(account["id"]):
                pending.update(status="failed")
                raise ValueError("A newer account connection replaced this request. Use the latest authorization link.")
            self.pending = {key: value for key, value in self.pending.items() if value["expires_at"] > time.time()}
            self.pending[ident] = pending
        return {"connection_id": ident, "authorization_url": url, "state": "pending", "expires_at": pending["expires_at"]}

    def connection_status(self, connection_id, account):
        with self.lock:
            pending = self.pending.get(connection_id)
            if not pending or pending["account_id"] != account["id"]:
                raise ValueError("This connection request was not found. Start again.")
            if pending.get("result"):
                return pending["result"]
            if pending["expires_at"] <= time.time():
                return {"state": "failed", "error": "The authorization request expired. Connect again."}
            if pending["status"] == "failed":
                return {"state": "failed", "error": pending.get("error", "Authorization failed.")}
            config, saved = _config(account), self.store.get(account["secret_ref"])
            if pending["platform"] == "instagram" and not pending.get("code"):
                response = self.http.request("GET", config["helper_url"] + "/v1/transactions/" + pending["state"],
                    headers={"Authorization": "Bearer " + pending["poll_token"]})
                if response.status == 202:
                    return {"state": "pending"}
                result = checked(response).json()
                if result.get("error"):
                    pending.update(status="failed", error="Meta authorization was cancelled or rejected.")
                    return {"state": "failed", "error": pending["error"]}
                pending["code"] = result.get("code")
            if not pending.get("code"):
                return {"state": "pending"}
            if pending["platform"] == "youtube":
                form = {"client_id": config["client_id"], "code": pending["code"], "code_verifier": pending["verifier"],
                        "redirect_uri": pending["redirect_uri"], "grant_type": "authorization_code"}
                if saved.get("client_secret"):
                    form["client_secret"] = saved["client_secret"]
                token = pending.get("exchanged_token")
                if not token:
                    token = checked(self.http.request("POST", "https://oauth2.googleapis.com/token", form=form,
                        allowed_hosts={"oauth2.googleapis.com"})).json()
                    pending["exchanged_token"] = token
                if not token.get("access_token") or not token.get("refresh_token"):
                    raise ProviderError("Google did not grant offline publishing. Connect again and approve access.", category="auth")
                if token.get("scope") and YT_SCOPE not in token["scope"].split():
                    raise ProviderError("Google did not grant the publishing scope.", category="permission")
                saved.update(access_token=token["access_token"], refresh_token=token["refresh_token"], expires_at=time.time() + token.get("expires_in", 3600))
                channels = checked(self.http.request("GET", GOOGLE + "/youtube/v3/channels?part=snippet&mine=true",
                    headers={"Authorization": "Bearer " + token["access_token"]}, allowed_hosts=YouTubeProvider.hosts)).json().get("items", [])
                if len(channels) != 1:
                    raise ProviderError("Choose one YouTube channel during authorization, then reconnect.", category="setup")
                external_id, name = channels[0]["id"], channels[0].get("snippet", {}).get("title", "YouTube")
            else:
                # Meta documents GET for this server-to-server exchange. It is
                # never logged, sent to the browser or forwarded to the helper.
                url = GRAPH + "/oauth/access_token?" + urlencode({"client_id": config["app_id"], "client_secret": saved["app_secret"],
                      "code": pending["code"], "redirect_uri": pending["redirect_uri"]})
                token = pending.get("exchanged_token")
                if not token:
                    token = checked(self.http.request("GET", url, allowed_hosts={"graph.facebook.com"})).json()
                    pending["exchanged_token"] = token
                access = token.get("access_token")
                if not access:
                    raise ProviderError("Meta did not grant an access token.", category="auth")
                headers = {"Authorization": "Bearer " + access}
                me = checked(self.http.request("GET", GRAPH + "/me?fields=client_business_id", headers=headers, allowed_hosts={"graph.facebook.com"})).json()
                accounts = checked(self.http.request("GET", GRAPH + "/me/assigned_instagram_accounts?fields=id,username", headers=headers,
                    allowed_hosts={"graph.facebook.com"})).json().get("data", [])
                preferred = config.get("instagram_account_id")
                if preferred:
                    accounts = [item for item in accounts if item["id"] == preferred]
                if len(accounts) != 1:
                    raise ProviderError("Authorize exactly one Instagram Professional account for this connection.", category="setup")
                external_id, name = accounts[0]["id"], accounts[0].get("username", "Instagram")
                saved.update(access_token=access, client_business_id=me.get("client_business_id"), system_user_id=me.get("id"), config_id=config["config_id"], instagram_account_ids=[external_id],
                             expires_at=time.time() + token["expires_in"] if token.get("expires_in") else 0)
                if not saved.get("client_business_id"):
                    raise ProviderError("Meta did not return the client business ID. Check the Unified Login configuration.", category="setup")
            self.store.set(account["secret_ref"], saved)
            pending.pop("code", None)
            pending.pop("verifier", None)
            pending.pop("exchanged_token", None)
            pending["result"] = {"state": "connected", "account_updates": {"state": "connected", "external_id": external_id, "name": name, "config": config}}
            return pending["result"]

    def disconnect(self, account):
        self._cancel_connections(account["id"])
        if account.get("secret_ref"):
            value = self.store.get(account["secret_ref"])
            # Keep app setup in Keychain so reconnect does not need secret entry.
            for field in ("access_token", "refresh_token", "expires_at", "client_business_id", "system_user_id", "instagram_account_ids"):
                value.pop(field, None)
            self.store.set(account["secret_ref"], value)
        return {"state": "disconnected"}


_service = None


def get_service():
    global _service
    if _service is None:
        _service = ProviderService()
    return _service


def get_provider(platform):
    service = get_service()
    if platform == "youtube":
        return YouTubeProvider(service.store, service.http)
    if platform == "instagram":
        return InstagramProvider(service.store, service.http)
    raise ValueError("Unsupported publishing platform.")
