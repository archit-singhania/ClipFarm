"""Official adapter protocol checks with no provider calls or live posting."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import time
import unittest
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import urlopen
from unittest.mock import patch

from framefold.social_providers import (InstagramProvider, KeychainStore, ProviderError,
    ProviderService, Response, Transport, YT_SCOPE, YouTubeProvider, checked)


class Store:
    def __init__(self):
        self.values = {"ref": {"access_token": "secret-token", "refresh_token": "refresh",
                               "expires_at": time.time() + 7 * 86400, "app_secret": "meta-secret"}}

    def get(self, ref):
        return copy.deepcopy(self.values[ref])

    def set(self, ref, value):
        self.values[ref] = copy.deepcopy(value)


def response(value=None, status=200, **headers):
    return Response(status, headers, json.dumps(value or {}).encode())


class HTTP:
    def __init__(self, *responses):
        self.responses, self.calls = list(responses), []

    def request(self, method, url, **kwargs):
        if hasattr(kwargs.get("data"), "read"):
            kwargs["data"] = kwargs["data"].read()
        self.calls.append((method, url, kwargs))
        if not self.responses:
            raise AssertionError("Unexpected request: " + method + " " + url)
        value = self.responses.pop(0)
        if isinstance(value, Exception):
            raise value
        return value


class Providers(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "clip.mp4"
        self.path.write_bytes(b"test-video")
        self.asset = {"path": str(self.path), "metadata": {}}
        self.post = {"title": "Clip", "caption": "Story", "description": "Story", "hashtags": ["animation"], "made_for_kids": False}
        self.store = Store()
        self.account = {"id": "acct", "platform": "youtube", "secret_ref": "ref", "external_id": "channel", "config": {"client_id": "desktop"}}
        self.delivery = {"provider_data": {}}
        self.checkpoints = []

    def checkpoint(self, value):
        self.checkpoints.append(copy.deepcopy(value))
        self.delivery.update(copy.deepcopy(value))

    def test_youtube_stages_private_and_publishes_separately(self):
        http = HTTP(response(status=200, location="https://www.googleapis.com/upload/youtube/v3/videos?upload_id=session"),
                    response({"id": "vid"}, status=201),
                    response({"items": [{"status": {"uploadStatus": "processed"}}]}),
                    response({"items": [{"status": {"privacyStatus": "private", "embeddable": False, "license": "creativeCommon"}}]}), response({"id": "vid"}))
        provider = YouTubeProvider(self.store, http)
        prepared = provider.prepare(self.account, self.asset, self.post, self.delivery, self.checkpoint)
        self.assertTrue(prepared["ready"])
        initial = http.calls[0][2]["json_body"]
        self.assertEqual(initial["status"]["privacyStatus"], "private")
        self.assertNotIn("publishAt", initial["status"])
        self.assertEqual(initial["snippet"]["description"], "Story\n\n#animation")
        self.assertEqual(http.calls[1][2]["data"], b"test-video")
        self.assertEqual(self.delivery["remote_id"], "vid")
        provider.publish(self.account, self.asset, self.post, self.delivery, self.checkpoint)
        self.assertTrue(self.delivery["provider_data"]["published"])
        self.assertEqual(http.calls[-1][2]["json_body"]["status"]["privacyStatus"], "public")
        self.assertFalse(http.calls[-1][2]["json_body"]["status"]["embeddable"])
        self.assertEqual(http.calls[-1][2]["json_body"]["status"]["license"], "creativeCommon")
        self.assertTrue(any(c.get("provider_data", {}).get("publish_intent") for c in self.checkpoints))

    def test_resumes_existing_session_without_creating_another(self):
        self.delivery["provider_data"] = {"session_url": "https://www.googleapis.com/upload/youtube/v3/videos?upload_id=existing",
            "uploaded_bytes": 0}
        http = HTTP(response(status=308, range="bytes=0-3"), response({"id": "vid"}, status=201),
                    response({"id": "vid"}), response({"items": [{"processingDetails": {"processingStatus": "succeeded"}}]}))
        result = YouTubeProvider(self.store, http).prepare(self.account, self.asset, self.post, self.delivery, self.checkpoint)
        self.assertTrue(result["ready"])
        self.assertFalse(any(method == "POST" for method, _, _ in http.calls))
        self.assertEqual(http.calls[1][2]["data"], b"-video")
        self.assertEqual(http.calls[1][2]["headers"]["Content-Range"], "bytes 4-9/10")

    def test_uncertain_publication_is_reconciled_read_only(self):
        self.delivery["provider_data"] = {"video_id": "vid", "ready": True}
        http = HTTP(response({"items": [{"status": {"privacyStatus": "private"}}]}),
                    ProviderError("network", category="network", retryable=True),
                    response({"items": [{"status": {"privacyStatus": "public"}}]}))
        provider = YouTubeProvider(self.store, http)
        with self.assertRaises(ProviderError) as caught:
            provider.publish(self.account, self.asset, self.post, self.delivery, self.checkpoint)
        self.assertTrue(caught.exception.uncertain)
        result = provider.reconcile(self.account, self.asset, self.post, self.delivery, self.checkpoint)
        self.assertTrue(result["published"])
        self.assertEqual([call[0] for call in http.calls], ["GET", "PUT", "GET"])

    def test_youtube_edit_updates_the_same_private_video(self):
        self.delivery["provider_data"] = {"video_id": "vid", "metadata_fingerprint": "old", "ready": True}
        http = HTTP(response({"id": "vid"}), response({"items": [{"status": {"uploadStatus": "processed"}}]}))
        YouTubeProvider(self.store, http).prepare(self.account, self.asset, self.post, self.delivery, self.checkpoint)
        self.assertEqual(http.calls[0][0], "PUT")
        self.assertEqual(http.calls[0][2]["json_body"]["id"], "vid")
        self.assertEqual(http.calls[0][2]["json_body"]["status"]["privacyStatus"], "private")

    def test_youtube_unlisted_target_and_missed_window(self):
        self.delivery["provider_data"] = {"video_id": "vid", "ready": True}
        self.post["privacy"] = "unlisted"
        http = HTTP(response({"items": [{"status": {"privacyStatus": "private"}}]}), response({"id": "vid"}),
                    response({"items": [{"status": {"privacyStatus": "unlisted"}}]}))
        provider = YouTubeProvider(self.store, http)
        provider.publish(self.account, self.asset, self.post, self.delivery, self.checkpoint)
        self.assertEqual(http.calls[1][2]["json_body"]["status"]["privacyStatus"], "unlisted")
        self.assertTrue(provider.reconcile(self.account, self.asset, self.post, self.delivery, self.checkpoint)["published"])
        self.post["due_at"] = time.time() - 61
        late = HTTP(response({"items": [{"status": {"privacyStatus": "private"}}]}))
        with self.assertRaises(ProviderError) as caught:
            YouTubeProvider(self.store, late).publish(self.account, self.asset, self.post, self.delivery, self.checkpoint)
        self.assertEqual(caught.exception.category, "timing")
        self.assertTrue(caught.exception.retryable)
        self.assertEqual(len(late.calls), 1)

    def test_reconcile_without_remote_id_never_uploads(self):
        result = YouTubeProvider(self.store, HTTP()).reconcile(self.account, self.asset, self.post, self.delivery, self.checkpoint)
        self.assertFalse(result["published"])
        self.assertNotIn("definitely_not_published", result)

    def test_instagram_checkpoints_before_local_upload(self):
        self.account.update(platform="instagram", external_id="ig")
        http = HTTP(response({"data": [{"config": {"quota_total": 100}, "quota_usage": 2}]}),
            response({"id": "container", "uri": "https://rupload.facebook.com/ig-api-upload/v27.0/container"}),
            response({"success": True}), response({"status_code": "FINISHED"}), response({"id": "media"}))
        provider = InstagramProvider(self.store, http)
        result = provider.prepare(self.account, self.asset, self.post, self.delivery, self.checkpoint)
        self.assertTrue(result["ready"])
        self.assertTrue(self.delivery["provider_data"]["upload_complete"])
        self.assertEqual(http.calls[2][2]["data"], b"test-video")
        self.assertEqual(http.calls[2][2]["headers"]["Authorization"], "OAuth secret-token")
        self.assertTrue(any(c.get("provider_data", {}).get("upload_started") for c in self.checkpoints))
        self.assertEqual(provider.publish(self.account, self.asset, self.post, self.delivery, self.checkpoint)["remote_id"], "media")

    def test_published_container_without_media_id_never_creates_duplicate(self):
        self.account.update(platform="instagram", external_id="ig")
        self.delivery["provider_data"] = {"container_id": "container", "publish_intent": True}
        http = HTTP(response({"status_code": "PUBLISHED"}))
        result = InstagramProvider(self.store, http).reconcile(self.account, self.asset, self.post, self.delivery, self.checkpoint)
        self.assertTrue(result["published"])
        self.assertIsNone(result["remote_id"])
        self.assertEqual(http.calls[0][0], "GET")

    def test_caption_edit_cannot_replace_an_uncertain_container(self):
        self.delivery["provider_data"] = {"container_id": "container", "publish_intent": True, "metadata_fingerprint": "old"}
        with self.assertRaises(ProviderError) as caught:
            InstagramProvider(self.store, HTTP()).prepare(self.account, self.asset, self.post, self.delivery, self.checkpoint)
        self.assertTrue(caught.exception.uncertain)

    def test_assembled_caption_preserves_exact_text(self):
        self.post.update(assembled_caption=True, caption="Story #animation\nFilm credit", description="Story #animation\nFilm credit")
        http = HTTP(response(location="https://www.googleapis.com/upload/youtube/v3/videos?upload_id=s"),
                    response({"id": "v"}), response({"items": [{"status": {"uploadStatus": "processed"}}]}))
        YouTubeProvider(self.store, http).prepare(self.account, self.asset, self.post, self.delivery, self.checkpoint)
        self.assertEqual(http.calls[0][2]["json_body"]["snippet"]["description"], self.post["description"])

    def test_http_errors_are_classified_without_secret_reflection(self):
        for status, body, category, retryable in [(401, {"message": "secret-token"}, "auth", False),
            (403, {"errors": [{"reason": "quotaExceeded"}]}, "quota", True),
            (503, {"message": "secret-token"}, "transient", True), (400, {}, "validation", False)]:
            with self.subTest(status=status):
                with self.assertRaises(ProviderError) as caught:
                    checked(response({"error": body}, status=status, **{"retry-after": "90"}))
                self.assertEqual(caught.exception.category, category)
                self.assertEqual(caught.exception.retryable, retryable)
                self.assertNotIn("secret-token", str(caught.exception))

    def test_upload_host_allowlist_precedes_any_network_call(self):
        with self.assertRaises(ProviderError):
            Transport().request("PUT", "https://attacker.invalid/upload", allowed_hosts={"www.googleapis.com"})

    def test_credentials_never_returned_by_setup(self):
        result = ProviderService(self.store, HTTP()).configure_account("instagram", {
            "app_id": "app", "app_secret": "app-secret", "config_id": "cfg", "helper_url": "https://bridge.example",
            "helper_secret": "helper-secret"})
        rendered = json.dumps(result)
        self.assertNotIn("app-secret", rendered)
        self.assertNotIn("helper-secret", rendered)
        self.assertEqual(result["state"], "not_connected")
        self.assertEqual(self.store.values[result["secret_ref"]]["app_secret"], "app-secret")

    def test_keychain_rejects_plaintext_or_non_native_fallback(self):
        with patch("framefold.social_providers.sys.platform", "linux"):
            with self.assertRaises(ProviderError) as caught:
                KeychainStore().get("ref")
            self.assertEqual(caught.exception.category, "setup")

    def test_google_pkce_loopback_validates_state_and_consumes_code(self):
        http = HTTP(response({"access_token": "access", "refresh_token": "refresh", "expires_in": 3600, "scope": YT_SCOPE}),
                    response({"items": [{"id": "channel", "snippet": {"title": "My channel"}}]}))
        service = ProviderService(self.store, http)
        started = service.begin_connection(self.account)
        params = parse_qs(urlsplit(started["authorization_url"]).query)
        self.assertEqual(params["code_challenge_method"], ["S256"])
        self.assertEqual(params["scope"], [YT_SCOPE])
        redirect = params["redirect_uri"][0]
        with self.assertRaises(Exception):
            urlopen(redirect + "?" + urlencode({"state": "wrong", "code": "bad"}), timeout=2)
        self.assertEqual(service.connection_status(started["connection_id"], self.account)["state"], "pending")
        with urlopen(redirect + "?" + urlencode({"state": params["state"][0], "code": "once"}), timeout=2) as read:
            self.assertEqual(read.status, 200)
        connected = service.connection_status(started["connection_id"], self.account)
        self.assertEqual(connected["account_updates"]["external_id"], "channel")
        self.assertEqual(service.connection_status(started["connection_id"], self.account), connected)
        self.assertEqual(len(http.calls), 2)
        exchange = http.calls[0][2]["form"]
        challenge = __import__("base64").urlsafe_b64encode(hashlib.sha256(exchange["code_verifier"].encode()).digest()).rstrip(b"=").decode()
        self.assertEqual(challenge, params["code_challenge"][0])
        with self.assertRaises(ValueError):
            service.connection_status(started["connection_id"], self.account | {"id": "someone-else"})

    def test_new_connection_invalidates_old_cached_success(self):
        service = ProviderService(self.store, HTTP())
        old = {"account_id": "acct", "platform": "youtube", "expires_at": time.time() + 600,
               "status": "pending", "result": {"state": "connected", "account_updates": {"external_id": "old-channel"}}}
        service.pending["old-request"] = old
        started = service.begin_connection(self.account)
        self.assertEqual(service.connection_status("old-request", self.account)["state"], "failed")
        self.assertNotIn("result", old)
        service.disconnect(self.account)
        self.assertEqual(service.connection_status(started["connection_id"], self.account)["state"], "failed")

    def test_setup_invalidates_pending_code_before_replacing_credentials(self):
        service = ProviderService(self.store, HTTP())
        service.pending["old-request"] = {"account_id": "acct", "expires_at": time.time() + 600,
                                          "status": "pending", "code": "old-code"}
        service.configure_account("youtube", {"client_id": "new-desktop"}, self.account)
        self.assertEqual(service.connection_status("old-request", self.account)["state"], "failed")
        self.assertNotIn("code", service.pending["old-request"])


if __name__ == "__main__":
    unittest.main()
