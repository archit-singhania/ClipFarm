# Premium UI implementation and local verification

Implementation recorded on **6 December 2026**. The premium interface is enabled in the local application at `http://127.0.0.1:8765/`.

## Implemented stages

| Stage | Result |
| --- | --- |
| 1. Baselines | Recorded the original Generator, Effects and Publishing at desktop and mobile sizes, source hashes and short interaction samples in [premium-ui-baseline.json](premium-ui-baseline.json). The original tracked sources match the recorded hashes. |
| 2. Shared materials | Added coordinated typography, spacing, panel surfaces, borders, focus states, buttons and responsive controls across all ten themes. |
| 3. Editing and publishing | Added source/export editor previews, caption safe-area guides, explicit save status and retry recovery; run/result filters and counts; a publishing selection bar, selected-video preview, live platform post text, workflow stages and queue List/Posting days views. |
| 4. Shared motion | Added persistent Auto, Reduced and Off preferences. Existing Cinema effects consult the same controller. Operating-system preferences and forced colors take precedence over ambient animation. |
| 5. 3D background | Added one deferred, locally bundled Three.js scene with a procedural curved film strip, lighting and restrained pointer parallax. No remote models, textures or CDN requests are required. |
| 6. Work-aware fallbacks | Playback, editing, upload, export, review, foreground effects and hidden/inactive pages stop the animation loop. Mobile, reduced motion, Off and failed WebGL/module loading retain a static background. |
| 7. Local verification | Executed browser workflows, accessibility checks, theme and viewport checks, failure fallbacks, lifecycle checks and measured performance samples. Device limitations are listed below. |

The source preview uses an owner-scoped, byte-range-enabled endpoint. Switching views preserves edit inputs. Saving creates an edited copy; failed saves preserve the form for retry. The safe-area guides are editor overlays and are never burned into exports.

Publishing retains its existing draft, review and arm gates. Queue metadata now includes the next outstanding due time and attention count. Posting days uses each batch's timezone, loads ten batches on demand and shows longer post lists in increments of 120. The list remains the default and includes every batch. Closed or empty calendar results have explicit empty states.

## Local workflow checks

| Check | Observed result |
| --- | --- |
| Python suite during implementation | 95 cases executed: 93 passed, 2 existing opt-in cases skipped. Includes the new source-preview ownership and byte-range check. |
| Final publishing backend checks | 27 tests passed after adding next-due/attention metadata, including transitions through published and held outcomes. |
| Core interface matrix | 240 theme/route/viewport checks and 86 axe scans passed. Covers 320, 390, 768 and 1440 pixels, keyboard use, theme persistence, zoom, rating export and recovery flows. |
| Editor and Cinema | All ten effects, mouse/keyboard/touch behavior, real upload→render→playback→revision→MP4/ZIP download and the 100-result grid passed under production CSP. New checks cover source dimensions/poster/trim stopping, source/export switching, safe-area guides and recovery from an unavailable save endpoint. |
| Isolated publishing browser test | 18 workflow groups passed with fake providers and a temporary database. Includes upload failure/retry recovery, real uploads/range playback, caption overrides, schedule preview, review/arm/pause/resume, independent destinations, missed slots, cancellation, reconciliation and populated queue views at 320 pixels. |
| Additional themes and tablet layout | 38 axe scans returned zero violations: all ten themes with actual WebGL and ambient disabled at 1440 pixels, eight routes at 1024 pixels in both modes, populated composer and narrow Posting days views. Ten different GPU material palettes were observed. |
| Actual 100-video library | All four measured mode/viewport contexts opened 100 videos with `preload="none"`, readyState 0 and zero playback requests before selection. No API writes were made. |
| Ambient lifecycle and fallback | Real WebGL2 geometry, native playback pause, editing/modal pause, 50 route changes, Off persistence, live OS preference changes, context loss, mobile, forced colors, blocked WebGL and blocked module loading passed. |

The publishing fixture exercises delivery behavior against deterministic fake providers. The real Instagram and YouTube accounts remain disconnected; no real social post was sent. No production video edits or 100-clip rerender were performed for this UI change.

Screenshots: [desktop Generator](premium-ui-evidence/generator-desktop.png), [mobile Generator](premium-ui-evidence/generator-mobile.png), [desktop composer](premium-ui-evidence/composer-desktop.png), [mobile composer](premium-ui-evidence/composer-mobile.png), and [320-pixel populated Posting days fixture](premium-ui-evidence/posting-days-mobile.png). Composer players intentionally wait for Play; the publishing screenshots use fake-provider fixture accounts where shown.

## Responsiveness and asset budgets

Five independent full-document observations per mode and viewport were recorded in [premium-ui-performance.json](premium-ui-performance.json). The query sample index forces a new document so layout-shift measurements do not accumulate across repetitions. Typing timings include browser automation overhead.

| Premium interface metric | Desktop 1440 px | Mobile 390 px |
| --- | ---: | ---: |
| Median first usable Generator |84.46ms |81.28ms |
| Typing completion p95 |6.62ms |5.04ms |
| Maximum observed layout shift |0.000164 |0 |
| Median first-usable change versus same-build classic |−10.62ms |+5.91ms |

`?classic=1` is a same-build style/background fallback, not the original application binary. The original baseline contains one route-timing sample per viewport on a different date, so its deltas are descriptive rather than a controlled regression gate. Measurements were not made on an otherwise idle machine.

[Asset budget evidence](premium-ui-asset-budgets.json) records approximately 7.05 KiB additional boot JavaScript and 4.58 KiB additional CSS when compressed, within the 12 KiB/8 KiB targets. The deferred scene bundle is 545,156 bytes uncompressed and 137,275 bytes with the build tool's gzip settings, within the 250 KiB compressed budget. The current loopback server sends uncompressed files; the size report also records gzip level 9 comparisons separately.

The measured scene uses 3 draw calls, 2,728 triangles, at most 999,600 drawing-buffer pixels in the desktop sample, an effective DPR cap of 1.25 and a 30 fps cap. Persistent slow rendering reduces resolution/rate, then uses the static fallback.

## Five-minute scene and playback measurements

The [final ambient/performance report](premium-ui-motion-performance.json) passed all 15 checks, with no uncaught browser errors.

| Sample | Observed result |
| --- | --- |
| Five-minute idle scene | 8,999 rendered frames, approximately 30 fps; scene CPU work p95 **0.40 ms**, within the 2 ms target. No quality reduction was needed. |
| Five-minute 1080p playback, scene disabled | 8,996 video frames counted, **zero dropped frames**. |
| Five-minute 1080p playback, scene enabled and automatically paused | 8,995 video frames counted, **zero dropped frames**; **zero ambient frames rendered during playback**. |
| Additional dropped frames | **0 percentage points**, within the one-percentage-point limit. |

Both playback samples loop the same representative real HD clip in the current build. They compare the scene-disabled and automatically-paused paths, not the old application version. Concurrent local QA and the host workload were not isolated; the CPU measure covers scene work on the main thread and does not measure total GPU or battery cost.

## Evidence and rerunning

- [Original baseline](premium-ui-baseline.json)
- [Interaction and library measurements](premium-ui-performance.json)
- [Additional theme/accessibility checks](premium-ui-theme-checks.json)
- [Compressed asset budgets and source hashes](premium-ui-asset-budgets.json)
- [Final isolated publishing checks](premium-ui-publishing-checks.json)
- [Final ambient lifecycle and long performance checks](premium-ui-motion-performance.json)

Install browser test dependencies with `npm ci --prefix tests/browser`. With local Chrome and the Python environment available, use:

```sh
export PYTHON="$PWD/.venv/bin/python"
export CHROME_PATH="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
npm test --prefix tests/browser
npm run test:cinema --prefix tests/browser
npm run test:publishing --prefix tests/browser
npm run test:ambient --prefix tests/browser
npm run test:premium-themes --prefix tests/browser
npm run test:premium-metrics --prefix tests/browser
```

The ambient, theme and metrics scripts require the running local app and its existing 100-clip batch fixture. They use disposable browser contexts; metrics/theme scripts block API writes. To repeat the long sample, set `PREMIUM_PERF_MS=300000 PREMIUM_VIDEO_MS=300000` when running `tests/browser/ambient.cjs`. That performs five minutes idle and five minutes for each playback comparison mode.

Run `npm ci` and `npm run build:ambient` at the project root after editing the scene source. The release bundle and license are included, so Python app startup requires no Node server.

## Rollback and coverage limits

`?ambient=off` leaves the premium layout in place and disables the scene for that visit. `?classic=1` also disables premium layout styles for that visit. Both fallback paths were exercised and issued no publishing mutations. Opening either URL reloads the page, so finish or preserve unsaved composer text first; the visible Motion control works without reloading. The preference persists across visits.

The checks used installed headless Chrome on this Mac, including actual WebGL2 through the Apple M3 renderer. Mobile sizes are emulated. Hidden-document behavior was explicitly emulated because headless Chrome reports its tabs visible. Headed Safari and a physical phone have not been verified, so the broader device rollout gate from the original plan remains open. The original pre-change five-minute playback baseline was not recorded; the final long playback check compares scene-disabled and automatically-paused modes in the same build.
