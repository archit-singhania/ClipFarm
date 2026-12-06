"""Isolated queue/lease tests. No credentials, real media, or network are used."""
from concurrent.futures import ThreadPoolExecutor
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from framefold import publishing as p, publisher, publishing_api, storage


NOW = 1893456000  # 2030-01-01 00:00:00 UTC
OWNER = "a" * 32
OTHER = "b" * 32
INFO = {"duration_ms": 60000, "width": 1080, "height": 1920, "codec": "h264", "audio": True}


class Failure(RuntimeError):
    retryable = False
    uncertain = False


class Retry(Failure):
    retryable = True
    retry_after = 15


class FakeProvider:
    def __init__(self, prepare_error=None, publish_error=None):
        self.prepares = []
        self.publications = []
        self.prepare_error = prepare_error
        self.publish_error = publish_error
        self.lock = threading.Lock()

    def prepare(self, account, asset, post, delivery, checkpoint):
        with self.lock:
            self.prepares.append(delivery["id"])
        checkpoint({"provider_data": {"session_url": "https://private.invalid/session", "offset": 123}})
        if self.prepare_error:
            raise self.prepare_error
        return {"ready": True, "provider_data": {"video_id": "private-object"}, "remote_id": "private-object"}

    def publish(self, account, asset, post, delivery, checkpoint):
        with self.lock:
            self.publications.append(delivery["id"])
        if self.publish_error:
            raise self.publish_error
        return {"remote_id": "public-object", "url": "https://example.invalid/video"}


class Publishing(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for module in (storage, p, publishing_api):
            patched = patch.object(module, "ROOT", self.root)
            patched.start()
            self.addCleanup(patched.stop)
        storage.init()
        p.init()
        self.number = 0

    def asset(self, owner=OWNER, attribution="Source credit; soundtrack license"):
        self.number += 1
        path = self.root / f"original-{self.number}.mp4"
        path.write_bytes(b"fake-media-" + str(self.number).encode())
        return p.snapshot(owner, path, f"Cartoon {self.number}.mp4", INFO, attribution)

    def account(self, platform="youtube", owner=OWNER, state="connected"):
        return p.save_account(owner, platform, {"external_id": "account-1", "name": platform,
            "secret_ref": "keychain-ref-never-returned", "state": state,
            "config": {"client_id": "public-client", "unrecognized_secret": "NEVER-RETURN"}})

    def batch(self, due=NOW+120, platforms=("youtube",), count=1, owner=OWNER, arm=True):
        assets = [self.asset(owner) for _ in range(count)]
        accounts = [self.account(platform, owner) for platform in platforms]
        result = p.create_batch(owner, {"name": "Test queue", "asset_ids": [asset["id"] for asset in assets],
            "account_ids": [account["id"] for account in accounts], "timezone": "UTC", "cron": "* * * * *",
            "start_at": p.utc(due), "title": "{title} · {index}", "caption": "Watch {filename}",
            "hashtags": ["animation", "#shorts"], "platforms": {"youtube": {"made_for_kids": True, "privacy": "public"}}})
        uid = result["batch"]["id"]
        if arm:
            p.batch_action(owner, uid, "review", now=NOW)
            result = p.batch_action(owner, uid, "arm", now=NOW)
        return result

    def delivery(self, result, platform="youtube"):
        return next(row for row in result["posts"][0]["deliveries"] if row["platform"] == platform)

    def state(self, did):
        return p.owned("deliveries", did, OWNER)

    def test_schedules_timezone_cron_and_dst(self):
        values = {"timezone": "Asia/Kolkata", "cron": "30 19 * * *", "start_at": "2030-01-01T19:30:00"}
        result = p.schedule_times(values, 2)
        self.assertEqual([p.utc(x) for x in result], ["2030-01-01T14:00:00Z", "2030-01-02T14:00:00Z"])
        spring = p.schedule_times({"timezone": "America/New_York", "cron": "30 2 * * *", "start_at": "2030-03-09T00:00"}, 3)
        self.assertEqual([p.utc(x) for x in spring], ["2030-03-09T07:30:00Z", "2030-03-11T06:30:00Z", "2030-03-12T06:30:00Z"])
        with self.assertRaises(ValueError):
            p.timestamp("2030-03-10T02:30", "America/New_York")
        stepped = p.schedule_times({"cron": "*/15 9-10 * * 1-5", "start_at": "2030-01-01T09:01:00Z"}, 2)
        self.assertEqual([p.utc(x) for x in stepped], ["2030-01-01T09:15:00Z", "2030-01-01T09:30:00Z"])
        monday = p.schedule_times({"cron": "0 9 */1 * 1", "start_at": "2030-01-01T00:00:00Z"}, 1)
        self.assertEqual(p.utc(monday[0]), "2030-01-07T09:00:00Z")

    def test_owner_isolation_and_no_secrets_in_responses(self):
        result = self.batch()
        with self.assertRaises(LookupError):
            p.batch_detail(OTHER, result["batch"]["id"])
        with self.assertRaises(LookupError):
            p.create_batch(OTHER, {"asset_ids": [result["posts"][0]["asset_id"]], "cron": "* * * * *"})
        serialized = json.dumps(p.status(OWNER)) + json.dumps(result)
        self.assertNotIn("keychain-ref", serialized)
        self.assertNotIn("NEVER-RETURN", serialized)
        self.assertNotIn(str(self.root), serialized)

    def test_snapshot_survives_original_unlink_and_atomic_replace(self):
        asset = self.asset()
        row = p.owned("assets", asset["id"], OWNER)
        original = self.root / "original-1.mp4"
        replacement = self.root / "replacement"
        replacement.write_bytes(b"new edition")
        replacement.replace(original)
        self.assertEqual(p.digest_file(row["path"]), row["sha256"])
        original.unlink()
        self.assertTrue(Path(row["path"]).exists())
        duplicate = p.snapshot(OWNER, Path(row["path"]), "same.mp4", INFO)
        self.assertEqual(duplicate["id"], asset["id"])
        self.assertEqual(len(list((self.root / "publishing" / "assets").glob("*.mp4"))), 1)

    def test_review_arm_requires_exact_revision_and_connected_account(self):
        result = self.batch(arm=False)
        uid = result["batch"]["id"]
        self.assertEqual(result["batch"]["next_due_at"], p.utc(NOW+120))
        self.assertEqual(result["batch"]["attention_count"], 0)
        with self.assertRaisesRegex(ValueError, "Review"):
            p.batch_action(OWNER, uid, "arm", now=NOW)
        p.batch_action(OWNER, uid, "review", now=NOW)
        p.batch_action(OWNER, uid, "update", {"caption": "Changed"}, now=NOW)
        with self.assertRaisesRegex(ValueError, "Review"):
            p.batch_action(OWNER, uid, "arm", now=NOW)
        account_id = result["accounts"][0]["id"]
        p.save_account(OWNER, "youtube", {"state": "disconnected"}, account_id)
        with self.assertRaisesRegex(ValueError, "connect"):
            p.batch_action(OWNER, uid, "review", now=NOW)

    def test_no_publication_until_armed_and_only_in_due_window(self):
        provider = FakeProvider()
        result = self.batch(arm=False)
        uid = result["batch"]["id"]
        publisher.run_once(lambda _: provider, now=NOW)
        self.assertEqual(provider.prepares, [])
        p.batch_action(OWNER, uid, "review", now=NOW)
        p.batch_action(OWNER, uid, "arm", now=NOW)
        publisher.run_once(lambda _: provider, now=NOW)
        did = self.delivery(result)["id"]
        self.assertEqual(self.state(did)["state"], "prepared")
        self.assertEqual(provider.publications, [])
        publisher.run_once(lambda _: provider, now=NOW+119)
        self.assertEqual(provider.publications, [])
        publisher.run_once(lambda _: provider, now=NOW+120)
        publisher.run_once(lambda _: provider, now=NOW+121)
        self.assertEqual(provider.publications, [did])
        self.assertEqual(self.state(did)["state"], "published")
        completed = p.batch_detail(OWNER, uid)["batch"]
        self.assertEqual(completed["state"], "complete")
        self.assertIsNone(completed["next_due_at"])
        self.assertEqual(completed["attention_count"], 0)

    def test_missed_time_holds_instead_of_catchup(self):
        provider = FakeProvider()
        result = self.batch(due=NOW+60)
        publisher.run_once(lambda _: provider, now=NOW+120)
        self.assertEqual(self.state(self.delivery(result)["id"])["state"], "needs_reschedule")
        self.assertEqual(provider.prepares + provider.publications, [])
        uid = result["batch"]["id"]
        held = p.batch_detail(OWNER, uid)["batch"]
        self.assertEqual(held["attention_count"], 1)
        self.assertEqual(held["next_due_at"], p.utc(NOW+60))
        with self.assertRaisesRegex(ValueError, "future"):
            p.batch_action(OWNER, uid, "resume", now=NOW+120)
        p.batch_action(OWNER, uid, "reschedule", {"start_at": p.utc(NOW+300)}, now=NOW+120)
        self.assertEqual(p.batch_detail(OWNER, uid)["batch"]["state"], "draft")

    def test_destinations_have_independent_results(self):
        result = self.batch(platforms=("youtube", "instagram"))
        good, bad = FakeProvider(), FakeProvider(publish_error=Failure("Blocked"))
        factory = lambda platform: good if platform == "youtube" else bad
        publisher.run_once(factory, now=NOW)
        publisher.run_once(factory, now=NOW+120)
        self.assertEqual(self.state(self.delivery(result, "youtube")["id"])["state"], "published")
        self.assertEqual(self.state(self.delivery(result, "instagram")["id"])["state"], "blocked")
        self.assertEqual(p.batch_detail(OWNER, result["batch"]["id"])["posts"][0]["state"], "partial")

    def test_unknown_publication_result_is_never_blindly_retried(self):
        provider = FakeProvider(publish_error=TimeoutError("Bearer SECRET_TOKEN"))
        result = self.batch()
        publisher.run_once(lambda _: provider, now=NOW)
        publisher.run_once(lambda _: provider, now=NOW+120)
        publisher.run_once(lambda _: provider, now=NOW+121)
        did = self.delivery(result)["id"]
        self.assertEqual(self.state(did)["state"], "unknown_result")
        self.assertEqual(provider.publications, [did])
        self.assertNotIn("SECRET_TOKEN", json.dumps(p.history(OWNER)))
        with self.assertRaisesRegex(ValueError, "reconciliation"):
            p.batch_action(OWNER, result["batch"]["id"], "update", {"name": "No duplicate"}, now=NOW+121)

    def test_durable_checkpoint_and_retry_backoff(self):
        provider = FakeProvider(prepare_error=Retry("Try later"))
        result = self.batch()
        did = self.delivery(result)["id"]
        publisher.run_once(lambda _: provider, now=NOW)
        state = self.state(did)
        self.assertEqual(json.loads(state["provider_data"])["offset"], 123)
        self.assertEqual(state["next_attempt"], NOW+15)
        publisher.run_once(lambda _: provider, now=NOW+10)
        self.assertEqual(len(provider.prepares), 1)
        provider.prepare_error = None
        publisher.run_once(lambda _: provider, now=NOW+15)
        self.assertEqual(self.state(did)["state"], "prepared")
        self.assertNotIn("private.invalid", json.dumps(p.history(OWNER)))

    def test_expired_publication_lease_requires_reconciliation(self):
        result = self.batch()
        did = self.delivery(result)["id"]
        storage.execute("UPDATE publishing_deliveries SET state='publishing',phase='publish',lease_owner='dead',lease_until=? WHERE id=?", (NOW-1, did))
        publisher.recover(NOW)
        self.assertEqual(self.state(did)["state"], "unknown_result")

    def test_two_dispatchers_do_not_duplicate_delivery(self):
        provider = FakeProvider()
        result = self.batch()
        with ThreadPoolExecutor(max_workers=2) as executor:
            list(executor.map(lambda _: publisher.run_once(lambda __: provider, now=NOW), range(2)))
        self.assertEqual(len(provider.prepares), 1)
        with ThreadPoolExecutor(max_workers=2) as executor:
            list(executor.map(lambda _: publisher.run_once(lambda __: provider, now=NOW+120), range(2)))
        self.assertEqual(provider.publications, [self.delivery(result)["id"]])

    def test_pause_cancel_reorder_and_edits_invalidate_review(self):
        result = self.batch(count=3)
        uid = result["batch"]["id"]
        p.batch_action(OWNER, uid, "pause", now=NOW)
        provider = FakeProvider()
        publisher.run_once(lambda _: provider, now=NOW)
        self.assertFalse(provider.prepares)
        posts = result["posts"]
        reversed_ids = [post["id"] for post in reversed(posts)]
        changed = p.batch_action(OWNER, uid, "reorder", {"post_ids": reversed_ids}, now=NOW)
        self.assertEqual([post["id"] for post in changed["posts"]], reversed_ids)
        self.assertEqual([post["due_at"] for post in changed["posts"]], [post["due_at"] for post in posts])
        self.assertEqual(changed["batch"]["state"], "draft")
        p.batch_action(OWNER, uid, "cancel", now=NOW)
        self.assertTrue(all(row["state"] == "cancelled" for row in p.history(OWNER)))

    def test_credits_preserved_and_subtitles_not_confused_with_post_caption(self):
        result = self.batch()
        post = result["posts"][0]
        asset = p.owned("assets", post["asset_id"], OWNER)
        payload = p.post_for_platform(post, asset, "youtube")
        self.assertEqual(payload["description"].count("#shorts"), 1)
        self.assertTrue(payload["assembled_caption"])
        self.assertIn("Source credit; soundtrack license", payload["description"])
        self.assertEqual(post["title"], "Cartoon 1 · 1")
        p.post_action(OWNER, post["id"], "update", {"platforms": {"instagram": {"caption": "x"*2200}}}, now=NOW)
        # YouTube still has credits; Instagram gets a clear preflight limit issue.
        raw = storage.query("SELECT * FROM publishing_posts WHERE id=?", (post["id"],))[0]
        self.assertIn("Source credit", p.post_for_platform(raw, asset, "instagram")["caption"])

    def test_arbitrary_export_paths_are_rejected(self):
        with self.assertRaises(ValueError):
            p.import_export(OWNER, "../../etc")
        directory = self.root / "exports" / "cartoon-100"
        directory.mkdir(parents=True)
        (directory / "batch-state.json").write_text(json.dumps({"clips": {"1": {"state": "ready", "path": str(self.root / "outside.mp4")}}}))
        with self.assertRaisesRegex(ValueError, "invalid path"):
            p.import_export(OWNER, "cartoon-100")

    def test_in_place_snapshot_mutation_is_detected(self):
        result = self.batch(arm=False)
        (self.root / "original-1.mp4").write_bytes(b"changed in place")
        errors = p.validation_errors(OWNER, result["batch"]["id"], now=NOW)
        self.assertTrue(any("changed" in error for error in errors))

    def test_pause_between_auth_and_public_request_is_held(self):
        result = self.batch()
        uid = result["batch"]["id"]
        class PausingProvider(FakeProvider):
            def publish(inner, account, asset, post, delivery, checkpoint):
                p.batch_action(OWNER, uid, "pause", now=NOW+120)
                checkpoint({"provider_data": {"publish_intent": True}})
                inner.publications.append("MUST NOT REACH THE PUBLIC MUTATION")
        provider = PausingProvider()
        publisher.run_once(lambda _: provider, now=NOW)
        publisher.run_once(lambda _: provider, now=NOW+120)
        self.assertEqual(provider.publications, [])
        self.assertEqual(self.state(self.delivery(result)["id"])["state"], "prepared")
        self.assertEqual(p.batch_detail(OWNER, uid)["batch"]["state"], "paused")

    def test_confirmed_remote_success_is_saved_even_after_window(self):
        result = self.batch()
        moment = [NOW]
        class SlowResponse(FakeProvider):
            def publish(inner, account, asset, post, delivery, checkpoint):
                checkpoint({"provider_data": {"publish_intent": True}})
                moment[0] = NOW+300
                checkpoint({"provider_data": {"publish_intent": True, "published": True}})
                return {"remote_id": "confirmed"}
        provider = SlowResponse()
        with patch("framefold.publisher.time.time", side_effect=lambda: moment[0]):
            publisher.run_once(lambda _: provider)
            moment[0] = NOW+120
            publisher.run_once(lambda _: provider)
        self.assertEqual(self.state(self.delivery(result)["id"])["state"], "published")

    def test_review_rejects_revision_changed_during_validation(self):
        result = self.batch(arm=False)
        uid = result["batch"]["id"]
        def changing(*args, **kwargs):
            p.batch_action(OWNER, uid, "update", {"caption": "Changed during review"}, now=NOW)
            return []
        with patch.object(p, "validation_errors", side_effect=changing):
            with self.assertRaisesRegex(ValueError, "changed during validation"):
                p.batch_action(OWNER, uid, "review", now=NOW)

    def test_common_caption_edit_changes_inherited_platform_values(self):
        result = self.batch(arm=False)
        post = result["posts"][0]
        changed = p.post_action(OWNER, post["id"], "update", {"caption": "New actual post caption", "hashtags": ["new"]}, now=NOW)
        for platform in p.PLATFORMS:
            effective = changed["posts"][0]["content"]["platforms"][platform]
            self.assertEqual(effective["caption"], "New actual post caption")
            self.assertEqual(effective["hashtags"], ["#new"])

    def test_final_export_rebuilding_returns_conflict(self):
        directory = self.root / "exports" / "cartoon-100"
        directory.mkdir(parents=True)
        (directory / "batch-state.json").write_text(json.dumps({"final_edition": {"complete": False}}))
        class Handler:
            owner, command = OWNER, "POST"
            def body(inner):
                return {"export_batch": "cartoon-100"}
            def reply(inner, value, status=200):
                return value, status
        value, status = publishing_api.handle(Handler(), ["assets", "import"])
        self.assertEqual(status, 409)
        self.assertIn("rebuilt", value["error"])

    def test_real_mp4_preflight_checks_audio_fps_and_atom_layout(self):
        path = self.root / "synthetic.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=108x192:r=30:d=3",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=3", "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "120k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", "-use_editlist", "0", "-shortest", str(path)], check=True)
        info = p.probe_details(path)
        technical = info["publishing"]
        self.assertEqual(technical["fps"], 30)
        self.assertEqual(technical["audio_codec"], "aac")
        self.assertTrue(technical["faststart"])
        self.assertFalse(technical["edit_lists"])
        asset = p.snapshot(OWNER, path, "synthetic.mp4")
        account = self.account("instagram")
        result = p.create_batch(OWNER, {"asset_ids": [asset["id"]], "account_ids": [account["id"]], "cron": "* * * * *", "start_at": p.utc(NOW+120)})
        self.assertEqual(p.validation_errors(OWNER, result["batch"]["id"], now=NOW), [])
        row = p.owned("assets", asset["id"], OWNER)
        changed = json.loads(row["metadata"])
        changed["publishing"].update(audio_bitrate=192000, faststart=False, fps=12)
        storage.execute("UPDATE publishing_assets SET metadata=? WHERE id=?", (json.dumps(changed), asset["id"]))
        errors = p.validation_errors(OWNER, result["batch"]["id"], now=NOW)
        self.assertTrue(any("128 kbps" in item for item in errors))
        self.assertTrue(any("faststart" in item for item in errors))
        self.assertTrue(any("frames per second" in item for item in errors))

    def test_absolute_cli_data_root_from_another_directory(self):
        script = Path(__file__).resolve().parents[1] / "clipfarm_publish.py"
        separate = self.root / "absolute-data"
        completed = subprocess.run([sys.executable, str(script), "--data", str(separate), "--once"], cwd=self.root, capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(completed.stdout), {"operations": 0})
        self.assertTrue((separate / "framefold.sqlite").is_file())
        self.assertFalse((self.root / "data").exists())

    def test_slow_youtube_upload_does_not_block_newly_due_instagram(self):
        result = self.batch(platforms=("youtube", "instagram"))
        instagram = self.delivery(result, "instagram")["id"]
        storage.execute("UPDATE publishing_deliveries SET state='prepared',prepared_at=? WHERE id=?", (NOW, instagram))
        upload_started, release_upload, instagram_published = threading.Event(), threading.Event(), threading.Event()
        moment = [NOW]
        class SlowYouTube(FakeProvider):
            def prepare(inner, *args):
                upload_started.set()
                if not release_upload.wait(5):
                    raise RuntimeError("Test upload was not released")
                return super().prepare(*args)
        class Instagram(FakeProvider):
            def publish(inner, *args):
                result = super().publish(*args)
                instagram_published.set()
                return result
        youtube, instagram_provider = SlowYouTube(), Instagram()
        factory = lambda platform: youtube if platform == "youtube" else instagram_provider
        with patch("framefold.publisher.time.time", side_effect=lambda: moment[0]):
            with ThreadPoolExecutor(max_workers=1) as executor:
                future = executor.submit(publisher.run_once, factory)
                try:
                    self.assertTrue(upload_started.wait(2))
                    moment[0] = NOW+120
                    self.assertTrue(instagram_published.wait(2), "Instagram's due slot was blocked by YouTube upload")
                    self.assertFalse(release_upload.is_set())
                    deadline = time.monotonic() + 2
                    while self.state(instagram)["state"] != "published" and time.monotonic() < deadline:
                        time.sleep(.01)
                    self.assertEqual(self.state(instagram)["state"], "published")
                finally:
                    release_upload.set()
                    future.result(timeout=5)

    def test_oauth_deactivation_invalidates_review_and_duplicate_accounts_rejected(self):
        result = self.batch()
        account = result["accounts"][0]
        with self.assertRaisesRegex(ValueError, "already connected"):
            self.account("youtube")
        changed = p.prepare_account_change(OWNER, account["id"])
        self.assertEqual(changed["state"], "not_connected")
        detail = p.batch_detail(OWNER, result["batch"]["id"])
        self.assertEqual(detail["batch"]["state"], "draft")
        self.assertIsNone(detail["batch"]["reviewed_revision"])
        provider = FakeProvider()
        publisher.run_once(lambda _: provider, now=NOW+120)
        self.assertFalse(provider.prepares + provider.publications)

    def test_account_change_preserves_other_platform_unknown_result(self):
        result = self.batch(platforms=("youtube", "instagram"))
        did = self.delivery(result, "instagram")["id"]
        storage.execute("UPDATE publishing_deliveries SET state='unknown_result',provider_data=? WHERE id=?", ('{"container_id":"keep"}', did))
        account = next(row for row in result["accounts"] if row["platform"] == "youtube")
        with self.assertRaisesRegex(ValueError, "reconciliation"):
            p.prepare_account_change(OWNER, account["id"])
        self.assertEqual(self.state(did)["state"], "unknown_result")
        self.assertEqual(json.loads(self.state(did)["provider_data"])["container_id"], "keep")

    def test_expired_publishing_cannot_be_erased_by_edit_or_cancel(self):
        result = self.batch()
        did = self.delivery(result)["id"]
        storage.execute("UPDATE publishing_deliveries SET state='publishing',lease_until=? WHERE id=?", (NOW-1, did))
        with self.assertRaisesRegex(ValueError, "reconciliation"):
            p.batch_action(OWNER, result["batch"]["id"], "cancel", now=NOW)
        self.assertEqual(self.state(did)["state"], "publishing")

    def test_cancelled_preparation_cannot_resurrect_delivery(self):
        result = self.batch()
        claim = publisher._claim(NOW)
        self.assertIsNotNone(claim)
        p.post_action(OWNER, result["posts"][0]["id"], "cancel", now=NOW)
        publisher._finish(claim, "prepared", NOW, {"remote_id": "late-private-upload"})
        row = self.state(self.delivery(result)["id"])
        self.assertEqual(row["state"], "cancelled")
        self.assertIsNone(row["lease_owner"])
        attempt = storage.query("SELECT * FROM publishing_attempts WHERE id=?", (claim["attempt"],))[0]
        self.assertEqual(attempt["state"], "cancelled")
        self.assertIsNotNone(attempt["finished"])


if __name__ == "__main__":
    unittest.main()
