# ClipFarm

Upload a video or paste a public recording link, choose **3, 5, 10, 15, 20, 50, or 100 clips**, and select **Generate clips**. Download individual MP4s or a ZIP from Results. Details lets you save a separate copy with a new trim, crop or caption setting.

[Play the public ClipFarm demo](https://clipfarm-screening-room.atsin2526.chatgpt.site). The demo has three downloadable HD excerpts from *Sintel*. Use the local app below for your own footage.

## Start

### Windows (PowerShell)

Install Python 3.11 or newer. Install the media tools once, then open a new PowerShell window so it picks up the updated PATH.

```powershell
winget install --id Gyan.FFmpeg --exact --scope user
```

From the project folder, run the following commands. Calling the virtual environment's Python directly works without PowerShell script activation.

```powershell
ffmpeg -version
ffprobe -version
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m clipfarm
```

On later starts, run only the last command from the project folder. Open [the generator](http://127.0.0.1:8765/) and check [worker health](http://127.0.0.1:8765/api/health) for `"online": true`. Press Ctrl+C in the server terminal to stop a foreground run.

### macOS and Linux

Use Python 3.11+, FFmpeg and FFprobe on macOS or Linux. FFmpeg needs its `libx264` encoder. The Python requirements include yt-dlp for recording links and Pillow for caption rendering.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m clipfarm
```

Open [ClipFarm locally](http://127.0.0.1:8765). The server starts a separate worker and writes private data under `data/`. To run the worker separately, use `python -m framefold.server --no-worker` and `python -m framefold.worker`. Both processes must use the same working directory or `CLIPFARM_DATA`. Use the same browser profile and localhost address to reopen previous runs.

Select **Theme** in the header to change the workspace palette. The five dark options are Charcoal, Oxblood, Petrol, Ultraviolet and Ember. The five light options are Forest, Navy, Porcelain, Matcha and Rosé. Your browser remembers the selection and applies it across open ClipFarm tabs on the same site.

### Premium workspace and motion

The workspace includes consistent panels and controls, a sticky source monitor, source/export preview tabs in the editor, caption safe-area guides, explicit save status, and filters for processing runs and results. Publishing adds a selection bar, live destination-specific post previews, a five-step workflow and a **Posting days** view alongside the queue list. Posting days groups resolved times in each batch’s timezone; it shows ten batches initially and pages long post lists.

Use **Motion: Auto / Reduced / Off** in the header. Auto adds a locally bundled 3D film-strip background on supported desktop devices. Playback, editing, uploads, rendering, review and hidden tabs pause its animation loop. Mobile, reduced-motion preferences, forced colors and WebGL failures use a static background. These controls affect the workspace only; exported videos stay unchanged.

For a temporary static scene, open `http://127.0.0.1:8765/?ambient=off`. To switch off the premium layout and ambient background for this visit, use `http://127.0.0.1:8765/?classic=1`. Neither URL changes saved edits or queue state. The classic option is a same-build layout fallback, not a previous app version.

The release bundle is included under `web/`, so normal Python startup needs no Node server or CDN. After changing `web/ambient-scene.js`, rebuild it with:

```sh
npm ci
npm run build:ambient
```

The root lockfile pins Three.js and esbuild. The build checks the 250 KiB gzip scene budget and includes the Three.js license. See [implementation and verification results](docs/premium-ui-implementation-results.md) for measured budgets and remaining device coverage.

### Publish and schedule videos

Open **Publishing** to attach finished videos, import completed runs, edit post captions and hashtags, and schedule Instagram Reels and YouTube Shorts. Review the actual files, destination text, audience and times, then arm the queue. Missed times are held for rescheduling. The publishing worker runs independently of video rendering.

Follow the [account setup and scheduler guide](docs/publishing-setup.md) for macOS Keychain credentials, Google authorization, the Meta HTTPS helper, and absolute cron/daemon commands. Accounts start disconnected. The Mac must be awake and online when it dispatches posts. Use `--no-publisher` if running the publishing CLI separately; `--no-worker` disables only the clip renderer.

The animation batch renderer at `scripts/final_cartoon_edition.py` rebuilds clean source footage with English character subtitles, or AI film narration when an edit has no dialogue. Word highlights cycle through yellow, cyan and pink. Separate transcript JSON files identify character dialogue and AI narration; source and music attribution stays in posting descriptions, with no on-screen footer. Embedded music is cleared for reuse with attribution; it does not include unlicensed commercial chart recordings.

To browse the completed 100-clip batch, run `.venv/bin/python -m framefold.gallery --port 8877` from the project folder, then open [the gallery](http://127.0.0.1:8877/). Its read-only server supports byte ranges for seeking. The gallery does not run the publishing queue.

### Enable keyless speech captions

Install [whisper.cpp](https://github.com/ggml-org/whisper.cpp) so `whisper-cli` is on PATH. Put the English tiny weights at `data/models/ggml-tiny.en.bin`, or set `CLIPFARM_WHISPER_MODEL` to an absolute path for a compatible local model. The service uses these files offline. A multilingual model is needed for multilingual transcription. When a model is missing, the app can still select visual/audio candidates and displays a caption setup message. Sources without audio skip speech recognition.

```sh
mkdir -p data/models
curl -fL https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-tiny.en.bin \
  -o data/models/ggml-tiny.en.bin
```

Under **Export settings → Highlight selection**, General highlights is the default. The experimental film-trailer model uses a small local LightGBM ranker trained on matches between openly licensed films and their official trailers. The server records the selected model for each run. For the training evidence and limitations see the [model workflow](ml/README.md).

Choose **Local editorial AI** to try Qwen on the CPU. Install llama.cpp with `winget install --id ggml.llamacpp --exact` and place the Q4_K_M GGUF in `data/models/qwen2.5-1.5b-instruct-q4_k_m.gguf`. This mode also uses the Whisper and MiniLM setup below. Downloads are one-time and inference is offline. Use `CLIPFARM_LLAMA_CLI` and `CLIPFARM_LLM_MODEL` for custom locations or `CLIPFARM_LLM_GPU_LAYERS` with a compatible GPU build. Run Details shows the selector used after processing. [Official model download](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/blob/main/qwen2.5-1.5b-instruct-q4_k_m.gguf)

For English spoken footage, General highlights can use the free local MiniLM sentence encoder. It ranks complete passages against the full transcript and skips overlapping or semantically repetitive picks. Auto or Target gives the editor room to finish a thought. Exact keeps the requested length and can return fewer picks if the extra time would cross another sentence. Without a timed transcript or installed sentence model, General highlights uses the existing signal-based selector. The Results header identifies transcript-ranked runs.

For a fresh install, enable Whisper above, install the Python requirements, then download these two files once. In PowerShell use:

```powershell
$dir = 'data/models/all-MiniLM-L6-v2'
$base = 'https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/resolve/1110a243fdf4706b3f48f1d95db1a4f5529b4d41'
New-Item -ItemType Directory -Force $dir | Out-Null
curl.exe -fL "$base/tokenizer.json" -o "$dir/tokenizer.json"
curl.exe -fL "$base/onnx/model_quint8_avx2.onnx" -o "$dir/model.onnx"
```

An original pick has an optional **Rate this pick** form in Details. Record a 0–3 judgment, genre and training permission, then export that run's JSONL locally. For blinded review of all proposed windows, use the review tool under `ml/`. When combining exports, group alternate edits of the same source together before evaluating the model.

The renderer uses FFmpeg's libass subtitles filter where available, with a Pillow overlay fallback. `CLIPFARM_CAPTION_FONT` can specify a local font with the required glyph coverage. Captions are burned where detected and included as SRT and VTT. There is no paid API dependency. Decoding and encoding use the host's CPU, disk and electricity.

## Runs and recovery

- Paste a link to a single finished recording on YouTube, Twitch, Kick, Rumble or another supported site. Common bare links such as `youtu.be/…` also work. The importer handles public direct media, supported embedded players, and finished HLS/DASH recordings. The provider must make playable, unprotected media available from your network. For private, expired, or restricted links, upload an original you have permission to use.
- Video uploads and recording imports have no fixed file-size or duration ceiling. Allow disk space for the original, temporary tracks and exported clips. The app retains 512 MiB of free space. Videos must contain at least two seconds of playable footage within the UHD source pixel limit. Keep the tab open during transfer. Uploads display progress.
- On long recordings the worker analyzes and transcribes five-minute windows. It writes each completed window to disk and ranks candidates across the full source. After restart it resumes at the last checkpoint and skips ready files. Cancel stops at the next analysis window, stage or clip boundary.
- Results and History display ready original clips against the requested target. Edits are counted separately. Results exposes files as soon as they pass verification, and a full ZIP download streams them without making another on-disk copy. A static or low-signal source may return fewer clips or none. A partial run keeps ready files and offers retries for failed clips.
- Export supports 9:16, 16:9, 1:1, 4:5 and 3:4 in HD or double-dimension UHD presets. The default vertical HD is 1080 × 1920. Fit preserves the complete image. Center crop fills the frame. Results labels upscaled outputs.
- **Follow subject** estimates the movement of a compact foreground subject and smooths the crop. When tracking loses the subject, 9:16 uses a full-height center crop. Other ratios fall back to the full frame. Select Fit entire frame to preserve the source edges. **Center crop** gives a fixed alternative.
- **Auto Frame** is the default for new runs. It detects strong cuts, checks for stable motion and dense edges, and tries to detect a framed corner facecam. An uncertain shot uses Fit. **Split** gives you manual control over two source halves. **Adaptive** gives the first panel 70% and **Equal** gives each panel half. Portrait stacks the panels and landscape places them side by side.
- Open **Export settings → Caption style** to configure fonts, sizes, colors, strokes, backgrounds and placement. Drag inside the preview or use the two position sliders. The same controls appear when you edit a copy in Clip Details. Word emphasis uses Whisper timings where available. Downloadable SRT and VTT carry the caption text and timing.
- A soundtrack can be attached in Export settings or on a revision. The renderer loops it to the clip length and lowers its level under foreground audio using FFmpeg sidechain compression.
- The service binds to loopback. Browser sessions scope sources, runs and downloads. Local files remain on disk for reopening. Set `CLIPFARM_RETENTION_DAYS` to a positive whole number to expire terminal runs older than that many days, measured from run creation. The idle worker checks hourly and retains source files still in use by another run. Stop the app before moving its data directory. The loopback service is designed for one local workstation.

## Static example

Download a ZIP from a run you have permission to publish, then build a static folder. It includes verified clips, caption files when present, the theme picker and a labeled Example run page.

```sh
python3 -m framefold.demo ~/Downloads/clipfarm-clips.zip /tmp/clipfarm-example --name "My example source"
```

Serve the generated folder over HTTP. Supply `--credit` when publishing material that requires attribution. The static demo includes pre-rendered MP4s, caption files, and a downloadable bundle. The local workspace handles new uploads.

## Check the implementation

```sh
python3 -m compileall -q framefold ml
node --check web/app.js
node --check web/cinema.js
node --check web/theme.js
python3 -m unittest discover -s tests -v
```

The optional browser matrix uses `npm ci --prefix tests/browser` and `npm test --prefix tests/browser` with Chrome installed.

With FFmpeg on PATH, set `CHROME_PATH` to the Chrome executable and `PYTHON` to the project Python executable. Run `node tests/browser/cinema.cjs` to exercise the ten effects, touch controls, rendering, revisions, and downloads in a temporary library. Set `CLIPFARM_LIVE_LINK` to a short public video URL to include a real provider import.

Set `CLIPFARM_TEST_LARGE_BATCH=1` to include the two-hour, 100-export HTTP test. It transfers more than 1 GiB and verifies the SHA-256 of each MP4 in the ZIP.

The speech test additionally uses `FRAMEFOLD_WHISPER_MODEL` and macOS `say`, or a permitted direct video link set in `FRAMEFOLD_TEST_SPEECH_URL`. See the [implementation summary](IMPLEMENTATION.md), [upstream audit](third_party/README.md) and [local ranker workflow](ml/README.md).

### Try the ten effects

Open **Preview the 10 effects** on the generator. The preview uses local stills and lets you advance each stage yourself. A real run advances when the worker reports progress. [Open the effects preview](http://127.0.0.1:8765/#/effects)

| Action | What to look for |
| --- | --- |
| Move the mouse left and right across the source. On touch or keyboard, activate **Compare framing**. | The crop lens shows the part of the source under the pointer. Compare holds the crop in the center. |
| Flick a poster in **Recent footage** and release. | The strip keeps moving briefly and settles. A plain click opens that sample run. |
| Choose **Start sample run**. | A short tunnel leads into the run timeline. |
| Choose **Select sample moments**, then **Reveal sample clips**. | The timeline gains three selected ranges, then three ready links. A field of particles clears from a visible poster as the clips appear. |
| Scroll past the source, then back up. | The source folds into the header thumbnail and expands again on return. |
| Choose **View run overview** and use **Next** twice. | The view moves through the source, selected moments and verified clips in depth. Escape returns to the run. |
| Click **Clip info** on a poster, then click it again. | The poster flips to its reason, time range and settings, then back to its image. During real playback, the same button shows the information beside the player and preserves the playhead. |
| Select **Reel view**. Drag, swipe, or use the arrow buttons or arrow keys. | The posters rotate around the center pick. A tap on the centered poster opens it. |
| Open **Details** from a poster. | The larger image reveals outward. Use **Back to sample run** and **Replay sample run** to repeat the transitions. |

When your device uses reduced motion, the same controls move directly to their end states. The preview creates no media files or saved runs.

### Test it manually

1. Start ClipFarm and open the generator in the same browser you use for your runs. [Local generator](http://127.0.0.1:8765/)
2. Select **Video link**, paste `https://youtu.be/HOfdboHvshg`, choose **5** under **Clip target**, and click **Generate clips**. The link points to Blender’s 52-second *Sintel* trailer. [Original video](https://www.youtube.com/watch?v=HOfdboHvshg)
3. When the run finishes, play a pick. Choose **Download all**, unzip the archive, and compare the number of MP4s with the ready count in Results. Reopen **My runs** in the same browser to verify that the run is saved.
4. For a longer test, select **New run**, then **Upload file**. Choose a recording with many distinct moments, set the target to **100**, and keep the tab open during transfer. Results shows how many original picks finished. A short or repetitive recording can yield fewer than the target.

### Manual acceptance checks

| Feature | Action | What to check |
|---|---|---|
| Duration | Upload a varied recording. Repeat with Auto, Target 10 s, Exact 5 s, and Range 4–8 s. | In Results, inspect measured lengths. Exact should be within 0.05 s. Target allows 20% variation and Range respects its configured interval, with up to 0.25 s of container timing tolerance. |
| Export presets | Use a moving subject. Try all five aspect ratios, Fit, Center crop and Follow subject. Include an HD export and a UHD copy. | Play the files. Fit shows the full image, Center crop fills the frame, and Follow subject follows clear motion or falls back on ambiguous scenes. UHD doubles each HD dimension for the same ratio. |
| Audio and captions | Test a silent video and a spoken recording. For transcription first complete the whisper.cpp setup above. Attach a short soundtrack to a spoken clip. | The silent original plays without speech captions. Check subtitle timing against speech, inspect SRT/VTT, and listen for music looping and dropping under the voice. |
| Revisions and feedback | In Details trim a ready pick, change crop or captions and save a copy. Rate the original and export feedback. | Both versions play. Original count stays the same. The feedback JSONL contains the rating and your training permission. |
| Selection and scale | Run the same source with General highlights and the film-trailer model. Try each clip target. For 100, use a long recording with many distinct events. | Inspect the selection and original count. Download an early ready clip while later ones render. Compare the final ZIP and Results. Fewer picks are valid when there are too few distinct moments. |
| Recovery | On a long run, restart the foreground app after several clips finish. On a separate run choose Cancel. If a clip reports an export failure, correct the cause and select Retry clip. | Reopen My runs in the same browser. Completed clips should still play, unfinished work should resume after restart, and cancellation should preserve ready downloads. |
| Input handling | Try a finished public recording link, an unavailable link, a non-video upload and a static video. | The supported public recording imports if available from your network. Invalid inputs show an error. Low-signal footage can finish with no matches. |
| History and theme | Change Theme, refresh, and open a second tab. Then open the site in a private browser window. | The same browser profile retains the theme and history. The private session starts with its own run history. |

For a repeatable maximum-batch check in PowerShell, set `$env:CLIPFARM_TEST_LARGE_BATCH='1'` and run `.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_workflow.py -k two_hour -v`. Allow time and disk space for a two-hour upload and 100 exports. The test checks the downloaded files by SHA-256.

### Duration tolerances

Choose **Auto** for natural highlights, or choose a preset or custom length between one second and five minutes. **Target** permits a 20% deviation to reach a timed sentence ending or fit the source. **Exact** selects the requested interval and verifies the rendered file within 50 milliseconds, allowing for the 30 fps output and container timing. **Range** keeps source intervals between the specified minimum and maximum. Target and Range share the existing 250 ms container verification tolerance. All bounds are stored as integer milliseconds.

The generator rejects sources shorter than the required minimum. ClipFarm ranks evidence-backed windows before removing overlapping or visually repeated picks. For configured lengths of 30 seconds or more, at least 15% of each selected interval must contain detected speech, motion or audio activity. A run can finish with fewer clips than requested. Results show measured export durations. In Details, trim and save a separate copy between one second and five minutes.

### Music Assistant

Open [Music](http://127.0.0.1:8765/#/music) and paste a public YouTube, YouTube Music or Shorts link that you have permission to download and edit. Choose M4A for a soundtrack or MP4 for a video, then import and save the preview. Live, private, restricted or protected recordings may be unavailable. Local audio and video files also work.

Select a soundtrack and a video to export a mixed MP4. The music start is an offset into the song. Music loops to fit the video and gets quieter under the original sound. Set original volume to zero to replace that sound. H.264 video is copied without re-encoding. Other supported video formats are converted to H.264. **Use soundtrack in Generator** sends the selected file to the next run with the Generator's usual mix settings.

Downloads and mixes are temporary until saved. Save them before refreshing the page. Nothing is published automatically. Keep room on the ClipFarm data volume for inputs, output and the existing 512 MiB disk reserve.
