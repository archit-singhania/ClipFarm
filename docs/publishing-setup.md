# ClipFarm publishing setup and operation

The **Publishing** tab is in the main application at
<http://127.0.0.1:8765/#/publishing>. The clip gallery on port 8877 is a preview
site. It does not run the publisher. Videos can be attached directly in Publishing
or imported from a completed ClipFarm run or the 100-animation export batch.

This release implements one creator's own Instagram Professional account and
YouTube channel. Accounts start **not connected**. App credentials, account
authorization and the Meta HTTPS helper must be configured before a queue can be
armed. No installation, account connection or code test publishes a video.

## 1. Install the local credential dependency

From `/Users/architsinghania/Documents/ClipFarm`:

```sh
.venv/bin/python -m pip install -r requirements-publishing.txt
.venv/bin/python -m clipfarm
```

The Mac stores app secrets and access/refresh tokens in its login Keychain under
`com.clipfarm.publisher`. The database stores opaque references, account IDs and
non-secret setup fields. ClipFarm explicitly uses the native macOS backend and
fails visibly if the Keychain is locked, unavailable or the dependency is missing.
It does not fall back to a plaintext file. Unlock the login Keychain and allow the
chosen Python executable access when macOS requests it. Verify that the same
executable can access the Keychain in your intended background session.

## 2. Connect your YouTube channel

1. Create or select your own project in Google Cloud Console, enable **YouTube
   Data API v3**, and configure Google Auth Platform branding and audience.
2. For use with your own account, use Google's available personal-use setup. If
   using an External application in **Testing**, refresh tokens for non-profile
   scopes may expire after seven days. Choose the appropriate personal/production
   configuration rather than relying on a test token indefinitely. Google may
   require verification when offering the app to other users.
3. Create an OAuth client of type **Desktop app**. Copy its client ID and, if
   provided, client secret into Publishing → Accounts → YouTube. These fields are
   entered in the local app, not this document or a chat message.
4. Save setup, choose **Connect**, open the authorization link in your regular
   browser, and choose the correct channel. Return to ClipFarm to finish.

ClipFarm uses PKCE, a random state and a short-lived loopback listener on
`127.0.0.1` with a randomly chosen port. The callback is handled by that listener;
you do not configure a public Google redirect server. It requests
`https://www.googleapis.com/auth/youtube.force-ssl`, which covers uploading and
changing the staged video's privacy. The narrower upload-only scope does not
authorize the required `videos.update` operation. Only IDs created or retained by
this publishing queue are managed. [Google desktop OAuth](https://developers.google.com/identity/protocols/oauth2/native-app),
[videos.update](https://developers.google.com/youtube/data/reference/rest/v3/videos/update).

Every YouTube post needs a title, description, explicit privacy and an explicit
**made for kids / not made for kids** audience choice. Animation alone does not
determine this setting. Hashtags belong in the visible description. Shorts use the
normal video upload API; the file must meet the vertical/square and duration
criteria, rather than being uploaded to a separate Shorts endpoint.

## 3. Set up Meta and the Instagram HTTPS helper

Use an Instagram **Business or Creator** account and a Meta app configured for
Instagram API with **Unified Login**. This path uses Facebook Login for Business,
a Business Integration System User access token and `graph.facebook.com`; it
does not depend on a linked Facebook Page. Your app and the authorized client
business need the portfolios, roles and asset access required by Meta's current
setup. Development-mode testing requires an appropriate app role and control of
the client business. Serving unrelated clients requires additional access review.
[Meta Unified Login getting started](https://developers.facebook.com/documentation/instagram-platform/instagram-api-with-unified-login/get-started).

1. In Meta's App Dashboard, add the applicable Instagram use case and Facebook
   Login for Business configuration. Choose a **System-user access token**
   configuration and the intended expiration. Save its **Configuration ID**.
2. Enable publishing permissions `instagram_basic` and
   `instagram_content_publish`. Token management requires `business_management`.
   Inspect the configuration's preview for any permissions Meta makes mandatory
   for its login template. ClipFarm does not use messaging or advertising APIs.
3. Deploy the included [Cloudflare helper](../cloudflare/instagram-bridge/README.md)
   to your own Cloudflare account. Follow its exact secret and redirect setup.
   The helper needs HTTPS; a localhost-only Meta callback is not this setup.
4. Register `https://YOUR-HELPER/oauth/callback` as the exact OAuth redirect in
   Meta, and verify `https://YOUR-HELPER/webhooks` using the helper's verification
   secret. Configure only the subscriptions the selected use case requires.
5. In Publishing → Accounts → Instagram, enter the Meta **app ID**, **app secret**,
   **configuration ID**, HTTPS **helper origin**, and **local pairing secret**.
   Save setup, choose **Connect**, and authorize exactly one Professional account.
6. Return to ClipFarm and complete the connection. A valid login displays the
   selected account name. An error remains disconnected and explains what to fix.

The helper temporarily receives the authorization **code**, and the Mac exchanges
it for the token directly with Meta. Codes expire after ten minutes and are handed
off once. Provider tokens and videos never pass through the helper. Signed
webhooks are validated and acknowledged; their bodies are not retained. Callback
request logging is disabled. Tokens are kept with their client-business,
configuration and account IDs. Their lifetime follows the chosen configuration;
expiring tokens are rotated through Meta's token management API, while revoked
access requires reconnecting. [Meta authentication](https://developers.facebook.com/documentation/instagram-platform/instagram-api-with-unified-login/authentication),
[BISU token management](https://developers.facebook.com/documentation/facebook-login/facebook-login-for-business#bisu-token-api).

## 4. Compose and review a batch

1. Attach finished videos or import the completed export batch. Uploading a
   finished video here does not run the clip generator.
2. Choose destinations, enter real post text, hashtags and the YouTube title,
   privacy and audience. Edit individual posts when their descriptions differ.
   Attribution from licensed assets stays in the post description; it is not
   burned as a footer into the picture.
3. Choose this batch's first date/time, IANA timezone and spacing, or use the
   advanced five-field cron pattern. The preview shows resolved posting times.
   Cron patterns are parsed as schedule data and never run as shell commands.
4. Review every selected video, destination, caption and scheduled time. Resolve
   all preflight errors, then **Arm** the queue. Arming authorizes preparation and
   publishing for that reviewed revision. Later content or schedule changes need
   review again. Pause or cancel stops future dispatches.

Prepared media and the source file are separate: the queue keeps an immutable
asset snapshot so ordinary clip cleanup cannot remove a scheduled upload. Video
preflight checks the shared Shorts/Reels profile and platform text limits. Use
MP4 H.264, portrait HD, AAC audio, faststart and no letterboxing. For Instagram,
keep within its current Reel encoding/size limits, including the documented
128 kbps AAC profile; the local preflight reports incompatible files.

Instagram creates a resumable container, uploads local bytes, and waits for a
ready status before `media_publish`. No public media storage is required for this
upload path. Its rolling account quota is checked through Meta's API, and
containers are created near the scheduled time because they expire.
[Meta publishing flow](https://developers.facebook.com/documentation/instagram-platform/content-publishing),
[Reel upload reference](https://developers.facebook.com/documentation/instagram-platform/instagram-graph-api/reference/ig-user/media).

YouTube uploads are explicitly **private during preparation**. At the local due
time, the publisher applies the chosen final privacy. It does not set YouTube's
server-side `publishAt`: the same Mac-offline holding behavior applies to both
destinations. Resumable upload sessions and remote IDs are durably checkpointed.
[YouTube resumable uploads](https://developers.google.com/youtube/data/guides/using_resumable_upload_protocol),
[videos.insert](https://developers.google.com/youtube/data/reference/rest/v3/videos/insert).

## 5. Keep the local scheduler running

The main app starts a separate publisher child by default and stops that child
when the app closes. Use `--no-publisher` only when you want to manage publishing
separately. For a publisher independent of the web app, run this in Terminal:

```sh
/Users/architsinghania/Documents/ClipFarm/.venv/bin/python /Users/architsinghania/Documents/ClipFarm/clipfarm_publish.py --data /Users/architsinghania/Documents/ClipFarm/data
```

Or install this **single** entry with `crontab -e` to check the queue each minute:

```cron
* * * * * /Users/architsinghania/Documents/ClipFarm/.venv/bin/python /Users/architsinghania/Documents/ClipFarm/clipfarm_publish.py --data /Users/architsinghania/Documents/ClipFarm/data --once
```

The Publishing tab also shows commands built from the active installation/data
paths. Use its command if those paths differ. The launcher sets the data root
before importing storage, so it works outside the project directory. The
publisher runs separately from long video-render tasks. Database leases prevent
concurrent cron invocations or an overlapping app publisher from claiming the
same delivery. Closing the web app does not stop a separately started daemon or
your installed cron entry.

The Mac must be awake, online and able to unlock its Keychain. Preparation begins
up to thirty minutes before a slot. A slot missed by sixty seconds is held as
**needs reschedule**, with no catch-up burst after waking. A video not ready in
time also needs a new slot. Check the publisher heartbeat in the tab; starting the
web app alone does not install cron or guarantee an always-running scheduler.

## Recovery and limits

- Instagram and YouTube deliveries have independent results. Retrying a failed
  destination does not repost one that succeeded.
- Temporary errors respect backoff/Retry-After. Expired credentials stop for
  reconnecting; quota exhaustion waits for recovery rather than flooding APIs.
- An interrupted publish becomes **unknown result**. Use **Reconcile** to inspect
  the saved remote object. ClipFarm never creates a replacement public post while
  the old result remains uncertain. A published Instagram container can prove
  completion even if a lost response prevents immediately showing its media link.
- Editing a staged YouTube draft updates the same private video. Editing an
  unpublished Instagram caption creates a new unpublished container. Public or
  uncertain objects require reconciliation before replacement.
- Pause/cancel stops local future actions; it does not delete an uploaded private
  draft or an already published post. Inspect those in YouTube Studio/Instagram.
- Disconnect removes locally saved authorization tokens and pauses affected armed
  batches. To revoke the app at the provider, remove its connection in the
  provider's account/business security settings too.
- Platform quotas, account eligibility, moderation, music rights and monetization
  decisions remain controlled by the platforms. Adding captions, AI narration or
  a soundtrack does not by itself guarantee monetization. APIs upload baked-in
  audio; this release does not select commercial tracks from an app's licensed
  music picker. Use only audio with rights for the intended cross-platform use.

## Verification without posting

```sh
.venv/bin/python -m unittest tests.test_social_providers tests.test_publishing
node --test cloudflare/instagram-bridge/test/*.test.mjs
```

Provider tests mock all Google/Meta requests and only open a local loopback socket
to exercise PKCE/state handling. Worker tests check pairing authentication,
one-time handoff, webhook verification and HMAC validation. Live account consent,
the user's helper deployment and a deliberate reviewed test post still need the
account owner; they are never simulated as a successful connection.
