# ClipFarm end to end verification results

Latest recheck completed: 5 December 2026, Asia/Kolkata. The repeat run began on 4 December and includes fresh media, archive, browser and application tests.

The local application, final 100-clip batch, gallery, downloads and publishing queue passed the checks below after the layout and gallery fixes. **Live Instagram and YouTube publication is still unverified:** the real workspace has no connected social accounts. Provider responses were simulated for the complete queue tests; no real post was sent.

## Results

| Area | Result | Evidence and scope |
| --- | --- | --- |
| Python application tests | Passed | All 94 cases passed together in 359.073 seconds, including both optional speech and large-batch cases, with no skips. |
| Large recording workflow | Passed | A recording with a real two-hour timeline and an upload exceeding 1 GiB produced 100 distinct HD clips. All 100 streamed ZIP entries matched their exported file hashes. Temporary test files were removed. |
| Speech caption workflow | Passed | A separate spoken fixture completed upload, recognition, selection, caption rendering and output checks with the installed local Whisper model. |
| Existing browser workflows | Passed | 240 theme and route checks, 86 automated accessibility scans, theme persistence, keyboard controls, blocked storage, reduced motion and 200 percent zoom. |
| Effects and editing | Passed | All ten effects, actual rendered pixels, mouse and keyboard interaction, touch gestures, production content security policy, upload, render, playback, revision, individual MP4 and run ZIP download. A separate controlled 500 ms frame-cadence regression also passed. |
| Publishing workflow | Passed with simulated providers | Sixteen scenario groups used a real isolated HTTP server, database and Chrome browser. Four representative accessibility scans had zero findings. |
| Final media files | Passed | Every one of the 100 actual final MP4s was independently probed and fully decoded, including its complete audio stream. All files have distinct verified hashes. |
| Actual gallery playback | Passed | Chrome opened all 100 real clips and presented decoded frames near the start, middle and end: 300 frame checks. It also verified dimensions, duration, exact HTTP byte ranges, title search and all 14 film filters. |
| Final ZIP | Passed | The refreshed archive contains 100 MP4s with unique entry names. CRC checks passed, all 600 video and sidecar hashes matched the local files, and the bundled gallery and catalog match the refreshed folder. |
| HTTPS helper tests | Passed locally | Three Worker tests covered pairing, one-time authorization-code handoff, rejection of invalid state and webhook signatures, and valid webhook acknowledgement. This does not verify a deployed helper. |
| Native credential storage | Passed locally | In a separate process, the actual macOS Keychain adapter saved, read and deleted a uniquely named dummy item, then confirmed it was absent. No real account credentials were accessed. |
| Real local scheduler launcher | Passed | The absolute CLI ran from `/private/tmp` against the real empty queue and exited successfully with zero operations. Real delivery records remain zero. |
| Running services | Passed | The main application on port 8765 and gallery on port 8877 respond. The real publishing worker reports online; connected social accounts remain zero. |

## Final clip checks

The batch contains **40 clips with English character subtitles and 60 clips with AI narration**. The 40 dialogue transcripts match the published source-caption windows. The 60 narration transcripts match their authored scripts; their source windows have no English dialogue in the reference tracks. Intentionally invented speech is not presented as a literal English translation.

All 100 outputs are vertical 1080 × 1920 H.264 MP4s, approximately one minute long, with AAC stereo audio at 48 kHz. Actual audio bitrates are within the publishing preflight limit. MP4 metadata comes before the media data for streaming, and the files have no edit lists. Full decoding found no failures or non-finite audio samples. Decoded peak and RMS measurements are recorded for each file.

SRT, VTT and transcript JSON agree for every clip. The caption palette contains yellow, cyan and pink highlights, with alternating top and bottom placement. Character word highlights interpolate within the published phrase timings; generated narration uses Piper phoneme alignment.

Six decoded edge samples per clip passed the border check. A caption-time frame from every clip was also inspected in the four contact sheets. No added credit footer or added letterbox padding was found in those samples. Source artwork, picture frames, dark scenes and fades remain part of the footage. Automated full decoding and sampled visual inspection are not a human review of every scene or every spoken word.

The contact-sheet clip numbers label the audit images; the MP4s retain the plain video footer.

Music is the existing **21-track licensed selection**, with source and music attribution in the separate posting descriptions. The archive does not contain a complete collection of commercial trending recordings from 2020 through 2026. Platform monetization is not established by this technical audit.

## Publishing checks

The isolated browser workflow verified streaming upload, content-hash deduplication, playable video previews, byte-range responses, attachment downloads, caption templates, hashtags, separate Instagram and YouTube text, explicit YouTube audience and privacy choices, timezone and cron previews, and per-post edits and ordering.

Queue tests exercised draft review, arming, preparation, pausing, resuming, per-platform results and delivery history. Each simulated destination published exactly once. Missed times held for rescheduling; they did not trigger catch-up posting. Cancelling a post or the remaining batch stopped the intended deliveries. An uncertain publication result held until explicit reconciliation instead of being blindly reposted.

The Python tests additionally covered concurrent dispatchers, independent account processing, durable upload checkpoints, retry backoff, interrupted publication leases, account changes, duplicate destination identities, stale OAuth state, owner isolation, origin checks and server shutdown. A blocked simulated YouTube upload did not prevent an Instagram delivery from progressing when its time arrived.

The daemon and location-independent CLI were tested. **An operating-system cron entry was not installed during this audit.** The app provides the absolute command for the operator to install if desired. The Mac must remain awake and online to dispatch work, and background access to the login Keychain must be confirmed in that operating session.

## Fixes verified

| Change | Result |
| --- | --- |
| Allow the header and navigation to wrap when available width shrinks | The Publishing navigation stays reachable at 200 percent zoom. |
| Anchor the theme picker to the header container and bound its width | The complete picker stays inside the zoomed viewport. |
| Add container-aware Publishing layouts | Search, counters, composer fields and queue controls fit 320-pixel, 390-pixel and zoomed layouts. |
| Use the same film slug for gallery options and card identifiers | All 14 film filters return their expected clips; display names remain readable. |
| Replace the basic gallery server with a read-only range server | Real media seeks use exact HTTP 206 responses. Tests also cover suffix and open ranges, HEAD, invalid ranges, hidden files, symlinks and host restrictions. |
| Refresh the gallery, catalog and ZIP | The delivered archive contains the tested gallery rather than the earlier HTML. |
| Capture the synchronous first animation frame in the browser test observer | Two actual painted frames are counted as two, including at a controlled 500 ms frame cadence. No product animation duration or assertion timeout was increased. |

The uploader correctly refused new files when free space fell below its 3 GiB reserve. The previously authorized VS Code update cache had grown to about 979 MiB; removing that disposable cache restored headroom. Upload tests then passed without weakening the reserve.

The first repeat effects run timed out on the particle pixel assertion while HD checks ran concurrently. Three instrumented runs passed, and a controlled slow-frame experiment demonstrated that the old observer omitted the synchronous first paint: it counted one sample although the renderer painted twice. The corrected observer captured both real paints. The complete effects workflow and the slow-frame regression then passed. The initial failure had no timing trace, so a specific CPU stall at that instant is not claimed as proven.

## Checks requiring real accounts

The following remain account-dependent and must not be described as verified live publication:

1. Authorize the intended YouTube channel and Instagram Professional account with real app credentials.
2. Deploy or configure the Instagram HTTPS helper and complete its actual OAuth and webhook setup.
3. Confirm actual provider token persistence and refresh, including the intended unattended session. The native Keychain adapter itself has now passed a real dummy-item roundtrip in the current login session.
4. Review one actual clip, its complete posting descriptions, audience, destination and time, then perform a controlled private YouTube upload and the approved Instagram publishing test.
5. Confirm remote processing, the returned platform URLs and delivery history; test a real disconnection and recovery before relying on a long queue.

Follow [the account setup guide](publishing-setup.md). The test suite verifies the local handling of these operations with controlled responses; it cannot prove that a particular unconnected account has the required access, quota or platform approval.

## Evidence and repeatable commands

- [Latest recheck summary](verification-recheck-2026-12-05.json)
- [Fresh per-clip media evidence and archive hash](verification-media-recheck-2026-12-04.json)
- [Fresh browser playback records for all 100 videos](verification-gallery-recheck-2026-12-04.json)
- [Fresh publishing scenario and accessibility results](verification-publishing-recheck-2026-12-04.json)
- [Native Keychain roundtrip evidence](verification-keychain-recheck-2026-12-04.json)
- [Caption-time contact sheets](verification-assets/2026-12-03/media-sheet-1.jpg), [clips 26 through 50](verification-assets/2026-12-03/media-sheet-2.jpg), [clips 51 through 75](verification-assets/2026-12-03/media-sheet-3.jpg), [clips 76 through 100](verification-assets/2026-12-03/media-sheet-4.jpg)

Run from the project folder. Browser checks require the installed browser test dependencies and Chrome. The gallery check requires the final batch and a running gallery on port 8877. The large optional test temporarily needs over 1 GiB of additional storage.

```sh
FRAMEFOLD_WHISPER_MODEL="$PWD/data/models/ggml-tiny.en.bin" CLIPFARM_TEST_LARGE_BATCH=1 .venv/bin/python -m unittest discover -s tests -p 'test_*.py'
PYTHON="$PWD/.venv/bin/python" npm test --prefix tests/browser
PYTHON="$PWD/.venv/bin/python" CHROME_PATH='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome' npm run test:cinema --prefix tests/browser
npm run test:effects-slow --prefix tests/browser
npm run test:publishing --prefix tests/browser
npm run test:gallery --prefix tests/browser
node --test cloudflare/instagram-bridge/test/*.test.mjs
.venv/bin/python scripts/verify_final_batch.py
.venv/bin/python scripts/check_publishing_keychain.py
```

The separate [premium interface action plan](premium-ui-action-plan.md) defines the proposed layout, 3D background, motion controls, performance budgets and rollout gates. The full visual redesign is a planned next stage; this verification applied functional and accessibility fixes.
