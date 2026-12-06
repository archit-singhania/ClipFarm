# ClipFarm premium interface implementation plan

Implementation update, 6 December 2026: the local premium layout and shared 3D background are implemented. See [implementation results and remaining device coverage](premium-ui-implementation-results.md) for verification evidence. The stages and targets below are retained as the original design plan.

Build a cinematic editing workspace with a slowly moving 3D film strip in the background, richer surfaces, clearer previews, and a more focused publishing flow. The footage, editing controls and posting decisions should remain the most prominent parts of the interface. Start with layout and consistency, then add the background as an optional enhancement after those improvements pass accessibility and performance checks.

This plan covers Generator, My runs, clip details, Effects preview and Publishing. It assumes the existing local Python service and vanilla JavaScript application remain in place. Estimated effort is **8–12 focused development days for one frontend engineer**, including visual iteration and verification. This estimate assumes no changes to publishing APIs, account authorization or video rendering.

## Existing foundation

The application already has a strong starting point: Barlow Condensed headings, DM Sans body text, ten coordinated themes, a warm gold primary action, local font files, a source monitor and reusable card surfaces. `web/cinema.js` already implements crop inspection, poster flips, a 3D reel, particles and transition effects. It checks reduced motion and visibility in several places. `web/cinema.css` also supplies reduced motion and reduced transparency styles.

The next pass should make those parts feel like one product. Generator, Effects preview and Publishing currently share the same dark material language, but their heading scale, spacing, control density and empty states need a common set of rules. On a 390-pixel screen, the Publishing heading and counters occupy most of the first screen before the upload area. The new layout should bring the next useful action closer to the top.

Preserve the current narrow-header wrapping, theme-picker width bounds and Publishing container queries. These rules handle a narrow content area even when browser zoom does not change the viewport media-query breakpoint. Use the existing [verification report](end-to-end-verification.md) as the functional baseline, then attach the fresh recheck results before starting implementation. Premium styling must retain those behaviors.

## Visual direction

Use a softly lit film studio as the visual reference. Keep the charcoal canvas and warm white typography, introduce champagne edges and a subtle illuminated film strip behind the open space around the page header. Use a quiet foreground with a small number of crisp surfaces. Source thumbnails and video should supply most of the color.

| Element | Proposed treatment | Implementation target |
| --- | --- | --- |
| Background | One slow 3D film strip arc with two distant frame shapes, a dark vignette and a gentle accent glow | A single decorative canvas beneath the content |
| Page headings | Condensed display type with consistent width and a shorter mobile variant | Shared title styles; roughly 48–80 pixels on desktop and 34–44 pixels on mobile |
| Panels | Slightly raised, mostly opaque surfaces with a fine illuminated top edge | Shared surface tokens; keep body text on a stable background |
| Primary actions | One warm gold action per section, with a clear busy and disabled state | Shared button component styles and state rules |
| Inputs | Clear labels, restrained focus ring and consistent height | A common 44-pixel minimum interaction target where practical |
| Media cards | Larger clean thumbnails, useful status badges and a compact action row | Preserve the source aspect ratio and native video controls |
| Status | Text and icons alongside color for ready, working, held, failed and published | The same names and visual treatment across runs and Publishing |
| Dialogs | Solid surfaces, deliberate spacing and a clear primary decision | No background movement while a review or account dialog is open |

Derive the 3D material colors from `--canvas`, `--surface`, `--text` and `--action`, so all ten themes continue to work. Dark themes can use a faint highlight; light themes should use shallow shadows and a low contrast accent. Keep large blurred backdrops limited to small overlays, because a moving scene behind many blurred panels can increase rendering work.

## Page improvements

### Generator and clip editing

Keep the current two-column source and settings arrangement on a large screen. Group the form into **Source**, **Clip length**, **Output** and **Captions and audio**, with the current output summary visible next to the main action. Show advanced settings only when expanded. After a source is selected, use its actual thumbnail and duration to make the workspace feel personal.

The preview should retain native playback controls and offer explicit source and output views. Provide a caption preview with safe-area guides that can be toggled. In clip details, keep the video visible while the user adjusts trim, framing and caption style; on mobile, place these controls below the player in compact sections. A persistent save state should distinguish unsaved edits, saving and saved copies.

### My runs and results

Use a compact run header with source, progress, ready count and the next available action. Make a normal grid the primary browsing view; keep the existing 3D reel as an optional view. Add stable filters for ready, processing and failed clips, with a clear return to all clips. Long result collections should render thumbnails lazily and pause offscreen media.

Use the actual 100-clip collection as the large-library design fixture. Keep the current `preload="none"` behavior on Publishing library and post-preview videos; opening the page should not start 100 media downloads or decoders. Add lightweight poster images if needed, and load an active preview on demand. Apply a small tilt only to the focused or hovered card, rather than animating the whole grid.

### Publishing

Make the workflow legible as **Choose videos → Write posts → Schedule → Review → Arm**. Keep the current independent Library, Queue, Accounts and History destinations, but show a compact progress indicator inside the composer so the user knows what remains.

On mobile, compress the counters into a short summary and place **Add videos** near the top when nothing is selected. After selection, show a sticky action bar with the selected count and **Compose batch**. On desktop, use the left side for the selected video and the right side for real post text, platform overrides and schedule controls.

The review screen should show a playable video, full Instagram and YouTube post text, audience and visibility choices, timezone, resolved date and destination account. Use a clear checklist of unresolved issues with links to the relevant field. Keep **Arm queue** distinct from saving a draft. Avoid movement around this decision.

The Queue should prioritize the next delivery and posts needing attention. Offer calendar and list views over the same data, with the list as the accessible default. Show held or uncertain outcomes with a concrete next action such as **Choose new time** or **Check remote result**. In Accounts, show a setup sequence and clear connected, expired and disconnected states. Use truthful status values from the API throughout.

## 3D background architecture

Use **one lazy-loaded Three.js scene** owned by the application shell. The current Three.js `WebGLRenderer` requires WebGL 2, so renderer creation must fall back to the existing CSS background when support is unavailable. Choose the pinned dependency version during implementation and record it in a lockfile. [Three.js WebGLRenderer documentation](https://threejs.org/docs/pages/WebGLRenderer.html)

The first scene should contain a simple film strip arc made from repeated frame geometry and two shallow background planes. Aim for eight or fewer draw calls and fewer than 10,000 triangles. Use a small number of lights and ordinary rough materials. Keep the scene procedural so it needs no downloaded models, HDR environments or user video textures. A gentle highlight can come from the material and lighting rather than a full-screen bloom pass.

Add the canvas in a fixed shell layer with `aria-hidden="true"`, no tab stop and `pointer-events: none`. Keep the entire application in an ordinary DOM layer above it, with solid media and form surfaces. Reserve the scene for the outer gutters and heading space; it must never obscure text or cross over a video player. The canvas dimensions should not participate in document layout.

Mount the background beside `#main`, not inside it. The current `route()` function calls `Cinema.dispose()` and `Publishing.dispose()` before mounting the next page. Keep shell-scene ownership separate from those page cleanups, while allowing routing to update its activity. Preserve the existing order of content, sticky header and foreground Cinema effects. Keep modal review and account dialogs above the decorative layers; native modal dialogs use the browser's top layer. [MDN modal dialog behavior](https://developer.mozilla.org/en-US/docs/Web/API/HTMLDialogElement/showModal)

The 3D scene belongs to the application interface. It is never included in an exported clip, subtitle file or published video.

The application should render its controls before loading the scene. Load a locally bundled module after the first useful paint and an idle opportunity, with a guarded timeout fallback where an idle callback is unavailable. Keep all dependencies local so the existing same-origin content security policy and offline workflow continue to work. The static-file server needs an explicit allowlist for the generated asset paths; preserve its path and origin checks.

Use a small frontend build manifest and lockfile at the project root, separate from `tests/browser/package.json`. A concrete first arrangement is source in `web/ambient-scene.js`, shared control in `web/motion.js`, scene styles in `web/ambient.css`, and a generated `web/ambient.bundle.js`. Serve the exact release filenames through the existing allowlist in `framefold/server.py`. Bundle imports during development so Python startup needs neither a CDN nor a runtime package resolver. Include the release bundle in the installation or documented build step; keep third-party license notices with the bundled code.

### Scene behavior

| Context | Background behavior |
| --- | --- |
| Generator before playback | Slow ambient drift, with a small pointer response on fine pointing devices |
| Library and My runs | Low intensity drift while idle |
| Video playback or active trim and caption editing | Freeze the scene |
| Active HD generation, a large upload or sustained frame contention | Use the static background and preserve control responsiveness |
| Composer text input, schedule editing or review | Static background |
| Existing 3D effect demonstration | Pause the shared scene while the effect owns motion |
| Hidden tab or background window state reported by the page | Stop the animation loop |
| Reduced motion or forced colors | Use a static CSS background; do not initialize WebGL |
| Mobile default | Static material background; keep the same typography and surfaces |
| WebGL failure or context loss | Remove the scene cleanly and keep the CSS background visible |

Use the Page Visibility API to stop work when the document becomes hidden, and resume only when the active route permits motion. Visibility is a browser signal rather than a promise that every pixel is unobscured. [MDN Page Visibility API](https://developer.mozilla.org/en-US/docs/Web/API/Page_Visibility_API)

## Motion and accessibility rules

Introduce a shared motion controller rather than adding another independent animation loop. It should resolve the operating-system preference, a persistent **Motion: Auto / Reduced / Off** setting, route activity, video playback and page visibility. Existing Cinema effects should consult the same controller. An operating-system reduced-motion preference must disable ambient movement in Auto mode. The W3C technique for JavaScript animation uses `matchMedia` to detect this preference and avoid triggering unwanted motion. [W3C reduced motion technique](https://www.w3.org/WAI/WCAG21/Techniques/client-side-script/SCR40)

Give the ambient module a small lifecycle interface: mount, update theme, update activity and dispose. The existing `route()` function should update its activity rather than create another renderer on every navigation. Cinema should notify the controller when a foreground effect begins and ends. A late module load must recheck the current route and preferences before mounting, so navigating away cannot create an unwanted canvas afterward.

Resolve activity in a fixed order: Off or reduced-motion requirements, hidden document, modal dialog, media playback or editing, active export or upload, foreground effect, then idle ambient movement. Pausing must stop the animation loop rather than rendering unchanged frames. A paused scene can draw once after a resize or theme change. Removing the scene must also remove its listeners and observers, dispose its GPU resources, and leave the CSS background immediately usable.

| Motion | Initial value | Boundaries |
| --- | --- | --- |
| Button and focus feedback | 120–160 milliseconds | Opacity, border or small color change |
| Panel reveal | 160–220 milliseconds | At most 6 pixels of travel; no layout shift |
| Desktop card tilt | At most 2 degrees | Fine pointer only; never on inputs, dialogs or playing video |
| Background pointer response | At most 1 degree of camera rotation and 8 CSS pixels of apparent travel | Ease toward a target; no camera zoom |
| Ambient drift | A 24–36 second cycle | Small continuous rotation and translation, paused during work |
| Route transition | At most 180 milliseconds | Keep navigation immediate and preserve predictable focus |

Reduced mode should replace depth, parallax, travel and continuous animation with static states or brief opacity changes. Off should remove decorative transitions altogether. Progress and status must remain understandable through numbers, text and accessible announcements.

Keep keyboard focus visible above every surface. Restore focus after dialogs and preserve a sensible reading order on narrow screens. Text should meet WCAG AA contrast targets of 4.5:1 for normal text and 3:1 for large text; essential control boundaries and focus indicators should meet a 3:1 target against adjacent colors. Test the ten themes with the scene both enabled and disabled. Support 200 percent zoom, forced colors and reduced transparency without losing controls or hiding content. [W3C text contrast](https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html), [W3C non-text contrast](https://www.w3.org/WAI/WCAG22/Understanding/non-text-contrast.html).

## Performance targets

These are acceptance budgets for the prototype, not measured results. Record a baseline with the existing interface on the same Mac and browser before implementation.

| Area | Target and response when exceeded |
| --- | --- |
| Initial loading | Add at most 12 KB of compressed boot JavaScript and 8 KB of compressed critical CSS; the 3D module is deferred |
| Lazy scene code | Aim for at most 250 KB compressed, including the bundled renderer; reduce the dependency surface or choose the CSS treatment if the prototype cannot meet the budget |
| Drawing buffer | Cap effective DPR at 1.25 and total background pixels at about one million; allow a lower resolution than the DOM |
| Rendering frequency | Cap ambient rendering at 30 frames per second on desktop; use a static mobile background for the first release |
| Work per frame | Target under 2 milliseconds of main-thread scene work at the 95th percentile during a five-minute sample |
| Adaptive quality | If the measured frame budget is persistently missed, reduce resolution and render rate, then fall back to static rather than repeatedly recovering |
| Controls | Keep the 95th percentile response below 100 milliseconds in a repeatable local selection, typing and navigation test |
| Video playback | Freeze the scene and add no more than one percentage point of dropped frames in a five-minute 1080p comparison |
| Loading stability | Keep additional cumulative layout shift below 0.02 and median first useful paint within 100 milliseconds of the baseline over five comparable runs |
| Lifecycle | One WebGL context; no accumulated canvases, observers or animation loops after 50 route changes |

A smaller drawing buffer and fewer draw calls are established ways to reduce WebGL work. Keep visual softness in the decorative scene while retaining native DOM text resolution. [MDN WebGL best practices](https://developer.mozilla.org/en-US/docs/Web/API/WebGL_API/WebGL_best_practices)

Use `powerPreference: "low-power"` as a hint, and never rely on it to prove battery savings. Stop the loop explicitly when it is not needed. Dispose scene geometry, materials and renderer resources when the scene is removed. Test context loss and failed module loading. Use the renderer's supported animation-loop and pixel-ratio APIs for lifecycle and sizing. [Three.js renderer options and methods](https://threejs.org/docs/pages/WebGLRenderer.html)

## Implementation sequence

| Phase | Work and concrete files | Completion gate | Estimate |
| --- | --- | --- | --- |
| 1 Establish the baseline | Capture desktop and mobile reference states; record route, playback and interaction timings; inventory existing motion in `web/cinema.js` | A short baseline report and agreed visual direction | 0.5 day |
| 2 Unify layout and materials | Add shared tokens and component rules in `web/style.css` and `web/cinema.css`; refine `web/index.html`, page headings and `web/publishing.css` | Generator, results, details and Publishing work at 320, 390, 768 and 1440 pixels, including 200 percent zoom, with all ten themes | 1–1.5 days |
| 3 Improve the workflows | Refine selection, empty states, composer steps, review and queue presentation in `web/app.js` and `web/publishing.js` | Upload through review remains keyboard accessible; no publishing API behavior changes | 1.5–2 days |
| 4 Centralize motion | Add `web/motion.js`; connect Cinema, routing, theme preference and media playback to it | Reduced, Off, route cleanup and hidden-tab cases pass before WebGL is introduced | 1 day |
| 5 Prototype the 3D scene | Add `web/ambient-scene.js`, `web/ambient.css`, a root build manifest and lockfile, and the generated `web/ambient.bundle.js`; update the explicit asset allowlist in `framefold/server.py` | One scene, graceful CSS fallback, measured bundle and frame budgets | 1.5–2 days |
| 6 Integrate and tune | Connect scene intensity to route, theme and motion state; adjust mobile hierarchy and surface opacity | No interference with playback, editing or queue review | 1 day |
| 7 Verify and release | Extend `tests/browser/check.cjs`, `cinema.cjs`, `effects.cjs` and `publishing-e2e.cjs`; add `tests/browser/ambient.cjs` for scene lifecycle and fallback checks | The acceptance matrix below passes and a rollback has been exercised | 1.5–2.5 days |

Keep the premium styles and the ambient scene behind separate local feature flags during implementation. This allows the improved layout to ship even if 3D needs more tuning. Store the motion preference separately from the existing theme key, so changing appearance does not reset accessibility choices.

The first 3D prototype should appear only in an opt-in Effects preview. Compare its static and moving states in one dark and one light theme before enabling it on Generator. Once the visual direction and budgets pass, reuse that same scene instance across the other permitted routes. This keeps the initial implementation small enough to assess before it becomes the workspace default.

The first visible milestone is the unified layout and improved Publishing flow. The second is a working scene on Generator with performance evidence. The final milestone extends the same behavior across routes after review. Each milestone should have desktop and mobile screenshots and a short list of measurable results.

## Acceptance and rollout

Run functional checks with the scene enabled, disabled and unavailable. Retain existing test coverage for upload, rendering, captions, downloads, immutable publishing assets, review, queue arming, missed slots and independent destinations. Visual changes must not silently create, edit, arm or send a post.

| Check | Pass condition |
| --- | --- |
| Desktop and mobile layout | No unintended horizontal scroll at 320, 390, 768, 1024 and 1440 pixels; essential controls and the open theme picker remain reachable at 200 percent zoom |
| Navigation and focus | Keyboard-only users can upload, edit, select, compose, review and leave dialogs; focus is visible and restored correctly |
| Motion preference | Changing the OS preference while the page is open updates the scene; Reduced and Off create no continuous decorative loop |
| Hidden and active states | The background draw counter stops when hidden, during playback and while a review dialog is open |
| Resource cleanup | Fifty route changes leave one scene at most, with no detached canvases or multiplying listeners |
| Failure handling | Disabled WebGL, context loss, a blocked lazy module and an offline restart retain a usable application |
| Real media | One portrait and one landscape clip play and edit correctly; all 100 library entries can be filtered and selected without autoplaying their videos or initializing offscreen decoders |
| Publishing | Existing browser and scheduler checks still pass; theme, motion and route changes preserve selected asset IDs, unsaved post text, review revision and queue state |
| Local upload states | A finished upload, an interrupted upload, the disk-reserve error and an offline service each retain a clear message and usable next action with the scene enabled or unavailable |
| Visual consistency | All ten themes have readable controls and status; scene highlights stay outside the text and video areas |
| Performance | Budgets are measured on the target Mac in headed Chrome and Safari; mobile layout is checked on a real phone as well as emulation |

Enable the layout first, then enable the scene for an opt-in local preview. Keep a visible motion control and a one-step return to the static background. If the scene misses the performance or accessibility gates, release the premium layout with its CSS background while the scene is refined. The interface can still look complete through typography, spacing, media presentation and clear state design.
