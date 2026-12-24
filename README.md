# Maneframe: AI lion dance commentator

Upload a lion dance performance clip and get funny, time-synced play-by-play commentary, read aloud while the video plays, then download it as an mp4 (original size or vertical 9:16) for Instagram or TikTok. A vision language model running on your own PC (Qwen on llama.cpp) watches the footage, a text-to-speech voice speaks the lines, and the server schedules them so they never overlap. If the model or the voice fails, you see an error, a reported gap or a "no audio" notice, never made-up content.

![demo](docs/demo.gif)

[Full clip with sound](docs/demo.mp4) (screen recording of the app playing a 40 s clip with generated commentary).

- **Stack:** Python, FastAPI, OpenCV, ffmpeg, llama.cpp, React/Vite; WebSocket progress, with finished commentary playable while the rest is still being analyzed.
- **Runs on:** Windows, as a portable zip ([download and run](#download-and-run-windows)) or from source ([quickstart](#quickstart-powershell-from-the-repo-root)). The default voice (edge-tts) needs internet; [offline voices](#offline-voices-piper-and-kokoro-optional) are optional.
- **Status:** a working prototype for lion dance teams. This README describes v0.4.0, [`CHANGELOG.md`](CHANGELOG.md) lists what is new, and the download is the [latest release](https://github.com/ryanphan07/maneframe/releases/latest).

## Results

Speed on the development PC (integrated AMD Radeon 860M, 15.6 GB RAM). Every figure is from [`docs/BENCHMARKS.md`](docs/BENCHMARKS.md), with the session (or, where no session is recorded, the date) that measured it.

| What was measured | Result | Where |
|---|---|---|
| 327 s performance, end to end, Qwen3.6-35B-A3B | 1397.1 s; 53 quips, all with audio, 0 audio overlaps; first playable quip after 82.3 s | [run of 2026-11-05](docs/BENCHMARKS.md#2026-11-05-0224-long-clip-hoco2026-327-s-qwen36-35b-a3b) |
| 40.2 s clip, Qwen3.5-9B | 188.5 s; 7 quips, all with audio | [session 26](docs/BENCHMARKS.md#2026-11-02-2213-9b-vs-35b-a3b-live-verification-session-26) |
| 40.2 s clip, Qwen3.6-35B-A3B, cold start | 211.9 s; 7 quips, all with audio | [session 31](docs/BENCHMARKS.md#2026-11-03-qwen36-35b-a3b-re-measure-tts-cost-session-31) |
| 4.8 s clip, Qwen3.5-9B | 66.1 s; 1 quip with audio | [session 16](docs/BENCHMARKS.md#2026-10-28-2041) |
| Converting a 40 s 4K 120 fps HDR phone clip | about 1 min, from 25+ min (extrapolated) before the fix | [session 34](docs/BENCHMARKS.md#2026-10-28-1707) |

Quality is rated by the owner blind, from the frames alone: a line is "grounded" when it is true to the footage. The rules for winning were fixed before the ratings, and most experiments did not win.

| Question | Result | Where |
|---|---|---|
| Is Qwen4-35B-A3B not worse than Qwen3.6-35B-A3B? | **Passed, not shown better:** grounded 37 of 40 (92.5%) against 34 of 40 (85.0%); difference +7.5 points, Newcombe 95% interval -7.2 to +22.4 | [session 73](docs/BENCHMARKS.md#2026-12-08-session-73-burst-4-gate-2-verdict) |
| Is it fast enough? (at most 1.25 times the time per window) | **Passed:** 37.175 s against 31.270 s per window, ratio 1.189 | [session 71](docs/BENCHMARKS.md#2026-12-06-session-71-b13042-q3-and-qwen4-burst-4-gate-1) |
| Does bf16 on a cloud GPU beat the local quantized 35B? | **No:** a tie on grounding. GPU cost of the bf16 runs: $0.483219 | [session 64 ratings](docs/research/grounding.md#session-64-burst-2-runs-and-the-owner-rating-pool), [cost](docs/BENCHMARKS.md#2026-12-01-session-64-burst-2-arms-local-q3-and-modal-h200-bf16) |
| Does a LoRA fine-tune of the 9B beat the untuned 9B? | **No:** the tuned model was grounded less often, and both win rules failed | [session 69](docs/research/distillation.md#m-result-s69) |
| Can an LLM judge stand in for the owner's ratings? | **No:** agreement stayed below the bar on two rubrics, so the judge was dropped | [session 61](docs/research/grounding.md#session-61-judge-check-against-the-owner), [session 62](docs/research/grounding.md#session-62-rubric-v4-and-a-fresh-judge-check-d23) |

## Interesting parts of the code

- [`services/commentary.py`](backend/app/services/commentary.py): voices each window while the model reads the next, and shifts or drops lines so audio never overlaps.
- [`services/llm.py`](backend/app/services/llm.py): asks for schema-constrained JSON and still parses the messy replies a local model sends without it.
- [`services/framing.py`](backend/app/services/framing.py): 9:16 export that pans after the performers, or blurs the background when the action is too wide.
- [`scripts/blind_review.py`](backend/scripts/blind_review.py): shuffles runs into one rating sheet with the arm hidden, then reports rates with confidence intervals.
- [`packaging/launcher.py`](packaging/launcher.py): first-run model download with resume and checksums, and a Windows job object so no server is left running.

## How it works

```
Browser (React/Vite)                    FastAPI backend                         Local services
  upload ---------------------------->  POST /api/upload  (check name and size, save, create job)
  progress <---- WS /ws/analyze/{id} -  background pipeline
                                          1 extracting    OpenCV: duration, motion crop box (one sequential pass)
                                          2 analyzing     10 s windows, 6 frames each ------> llama-server
                                                          (image_url parts, JSON quips) <---- (multimodal Qwen, --mmproj)
                                          3 synthesizing  edge-tts per quip --------------> Microsoft edge-tts (internet)
                                                          mp3 durations (mutagen), schedule so audio never overlaps
  result <---- GET /api/jobs/{id} ----  quips: timestamp, text, audio_url, duration_sec
  plays video + queued audio clips in sync (video ducks while a clip plays)
```

Key design points:
- Motion-based crop: wide stage shots are cropped once per video to where the bright, moving performers are, so the model sees them at useful resolution.
- Windowed analysis: one LLM call per 10 s window, passing what the model saw and said in the last two windows to avoid repeats.
- Server-side scheduling: an audio line never starts before the previous one ends plus 0.3 s. It is shifted up to 2 s later, otherwise dropped; the finished quip list shows a dropped line as skipped, with the reason. A line that would run past the end of the video starts up to 2 s earlier, otherwise it is dropped, unless it is the only spoken line. Lines without audio are still shown.
- Styles and continuity: `hype`, `deadpan` or `broadcast` commentary from a dropdown; each window gets the previous quips and a lion dance glossary. Output is schema-constrained (`LLM_JSON_SCHEMA`).
- Progressive results: audio is synthesized per window, so the finished part of the commentary plays while the rest is still being analyzed.
- Phone clips: HEVC, unreadable, rotated, HDR (HLG/PQ) and oversized (long side above `TRANSCODE_MAX_SIDE`, including H.264) uploads are converted to upright SDR H.264 first (at most 1080p and 30 fps, HDR tone-mapped to SDR; a 40 s 4K 120 fps HDR clip converts in about a minute, `docs/BENCHMARKS.md`, session 34). The H.264 size and HDR triggers were tested on tiny generated clips only, not a real 4K H.264 clip.
- mp4 export (original size or vertical 9:16, optional start/end trim, for Instagram and TikTok), moment labels (CSV) and an eval script (`backend/scripts/eval_commentary.py`) for judging commentary quality.
- One command: `start.ps1` starts the model and the app.
- Honest failure: a window the model fails on (after one retry) is skipped and reported ("skipped n of m parts" with the time ranges), never filled with invented text; the job ends in an error if the model server is unreachable, 3 windows in a row fail or more than half fail. A failed TTS clip only removes that line's audio.

## Download and run (Windows)

For team members: no Python, Node, ffmpeg or git needed (the video tool is downloaded for you on the first run). Windows 10 or 11, 64-bit, about 16 GB of memory for the better model. The first run downloads a language model and the video tool (ffmpeg, 30 MB), so it needs an internet connection and 8 to 19 GB of free disk space (the download plus 2 GB).

1. Download `maneframe-<version>-win64.zip` from the Releases page of this repository on GitHub.
2. Right-click the zip, choose Properties, tick **Unblock** at the bottom, click OK. (This avoids a Windows warning every time you start Maneframe. If there is no Unblock box, skip this step.)
3. Right-click the zip, choose **Extract All**, and extract to a folder you will keep (for example in Documents). Do not run it from inside the zip.
4. Open the folder and double-click `Start Maneframe.bat`.
   - If Windows shows **Open File - Security Warning** ("The publisher could not be verified"), click **Run**. Untick "Always ask before opening this file" to stop it repeating.
   - If Windows shows **Windows protected your PC** (SmartScreen), click **More info**, then **Run anyway**.
   - The program is not code-signed yet, which is why Windows warns. It is open source; this repository holds the code it is built from.
5. First run only: the black window shows this PC's memory, graphics card and free disk space, and offers two language models. Press Enter for the recommended one, or type `9` or `35`:
   - `35`: Qwen3.6-35B-A3B, download 16.5 GB (model 15.7 GB + vision 0.8 GB). Better commentary; recommended with 15 GB of RAM or more.
   - `9`: Qwen3.5-9B, download 6.1 GB (model 5.3 GB + vision 0.9 GB). For PCs with less memory.
   The model is downloaded once from Hugging Face and checked against a checksum: a few minutes on a fast connection, much longer on slow Wi-Fi. If it is interrupted, or you close the window, start Maneframe again and it continues where it stopped. A connection that crawls is dropped and resumed automatically. Only three failures in a row without any new data stop a download. A choice whose download did not finish is offered again as the Enter default.
   If the black window says "This PC could not load ... not enough graphics memory", close Maneframe (the black window), then double-click `Change model.bat` and choose `9`. Maneframe then starts with that model.
6. The browser opens. Keep the black window open while you use Maneframe; close it, or press Ctrl+C, to stop. Ports start at 8080 (language model) and 8000 (app) and move up when taken. One copy runs per data folder; starting Maneframe again opens the running one in your browser.

To switch models later, close Maneframe (the black window), then double-click `Change model.bat` (downloaded models are kept, so switching back needs no download). Commentary voices use edge-tts, so generating the audio needs internet even after the model and the video tool are downloaded.

Where things are: the models, your uploaded clips, labels and logs live in `%LOCALAPPDATA%\Maneframe` (paste that into the Explorer address bar), or in the folder named by the `MANEFRAME_DATA_DIR` environment variable, so a newer zip reuses the model. Deleting the unzipped folder does not remove them. To remove Maneframe completely, delete the unzipped folder and the `%LOCALAPPDATA%\Maneframe` folder. The licence texts of the bundled software are in the `THIRD_PARTY_NOTICES` folder of the zip.

### Building the zip

Developers, from the repo root with the backend venv, Node and internet: `.\scripts\package.ps1` writes `build\maneframe-<git describe>-win64.zip` (git-ignored). It builds `frontend\dist`, unpacks the python.org embeddable Python 3.12 and installs `backend\requirements.txt` into it from wheels (no Piper or Kokoro), adds the llama.cpp `b10679` Vulkan `llama-server` with its license, copies the licence texts of Python, llama.cpp and every installed package into `THIRD_PARTY_NOTICES` (from the components themselves), copies `backend\app`, and adds `packaging\launcher.py`, `models.json` (the two models: Hugging Face repo, pinned commit, file sizes, sha256, license) and `Start Maneframe.bat` and `Change model.bat`. The sha256 of the Python and llama.cpp downloads is pinned in the script. The launcher runs on the package's own Python and passes settings to the backend as environment variables (`UPLOAD_DIR`, `LABELS_DIR`, `LLM_BASE_URL`, `PUBLIC_BASE_URL`). A release is made with `scripts\release.ps1`; see [`docs/releases/README.md`](docs/releases/README.md).

## Requirements (from source)
- Windows (developed natively on Windows 11), Python 3.12, Node 24 (CI and local tests run on 24; Node 20 fails to load undici 8, a Vitest dependency, and there is no `engines` field in `frontend/package.json`).
- A running llama-server with a multimodal Qwen model and its mmproj file.
- Internet access for edge-tts (an unofficial Microsoft endpoint; needs `edge-tts>=7.3.1`), or an offline voice (Piper or Kokoro, below).

## Quickstart (PowerShell, from the repo root)

One command, after the one-time setup:

```powershell
# One-time setup
cd backend; python -m venv venv; venv\Scripts\Activate.ps1; pip install -r requirements.txt; cd ..
copy backend\.env.example backend\.env   # then set LLAMA_SERVER_PATH, LLM_MODEL_PATH and LLM_MMPROJ_PATH (and LLM_CTX if needed)

.\start.ps1
```
`start.ps1` checks the venv, ffmpeg and the frontend build (it builds the frontend if `frontend\dist` is missing), takes the llama-server host and port from `LLM_BASE_URL` in `backend\.env`, starts llama-server on that port only if nothing answers there (log in `logs\`) and waits for it, starts the backend on port 8000 (which also serves the built frontend) and opens http://localhost:8000. Ctrl+C stops only the processes the script started; a llama-server that was already running is left alone. If something else holds the port (`/health` without llama-server's JSON, or `/v1/models` lists no model, for example Docker Desktop on 8080), the script stops at once and names the port; free it or change `LLM_BASE_URL`. A port that accepts connections but speaks no HTTP gets 30 s before the script stops.

Manual path (run the pieces yourself; `npm run dev` gives hot reload on port 5173):

```powershell
# 1. LLM (separate terminal; adjust paths)
llama-server -m <model.gguf> --mmproj <mmproj-F16.gguf> -c 32768 -np 1 -ngl 99 --port 8080 --jinja

# 2. Backend
cd backend; venv\Scripts\Activate.ps1
uvicorn app.main:app --port 8000          # also serves frontend\dist at http://localhost:8000 when it is built

# 3. Frontend dev server (another terminal; optional)
cd frontend; npm install; npm run dev     # http://localhost:5173
```
With `npm run dev`, the page's address must be in `CORS_ORIGINS` (`http://127.0.0.1:5173` is not in the default). `start.ps1` and the portable zip serve this PC only; to open the app from another device, run the backend by hand with `--host` and set `PUBLIC_BASE_URL` to the address typed on that device (not tried).

Open the app, choose a clip (`.mp4`, `.mov`, `.avi`; at most 30 min and 2 GB by default, see `MAX_VIDEO_SECONDS`/`MAX_UPLOAD_MB`), wait for the progress bar, press play. When it finishes, "Download video" renders a shareable mp4 (H.264 + AAC, original size, optional captions). Expect minutes of processing on an integrated GPU (see [Results](#results)).

## Offline voices (Piper and Kokoro, optional)

edge-tts needs internet. `TTS_ENGINE=piper` speaks with [Piper](https://github.com/OHF-Voice/piper1-gpl), which runs on the CPU with no network (about 0.05 s per line after a 2 s first load; `docs/BENCHMARKS.md`, session 32). The default stays `edge`. Piper writes wav files; the player and the mp4 export take them like the mp3s.

```powershell
backend\venv\Scripts\Activate.ps1
pip install piper-tts==1.8.0
python -m piper.download_voices en_US-lessac-medium --data-dir models/piper
```

Then put `TTS_ENGINE=piper` in `backend/.env` and restart. The voice (two files, about 63 MB) goes in `models/piper/`, which is git-ignored; never commit voice models. Other voices: `PIPER_MODEL_PATH=models/piper/<name>.onnx` (relative paths start at the repo root; list voices with `python -m piper.download_voices`; check each voice's licence). `PIPER_LENGTH_SCALE` below 1 speaks faster. If Piper or the voice file is missing, or a line fails to synthesize, that line has no audio and the log says why; nothing is substituted.

### Kokoro

`TTS_ENGINE=kokoro` speaks with [Kokoro](https://github.com/thewh1teagle/kokoro-onnx) (82M parameters, CPU onnxruntime only, so the GPU stays with llama-server). About 0.5 s of synthesis per second of audio while the model runs (`docs/BENCHMARKS.md`, session 39), 3 to 4 s extra once for the model load. Output is wav, like Piper.

```powershell
backend\venv\Scripts\Activate.ps1
pip install kokoro-onnx==0.5.0
New-Item -ItemType Directory -Force models/kokoro
$base = 'https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0'
Invoke-WebRequest "$base/kokoro-v1.0.onnx" -OutFile models/kokoro/kokoro-v1.0.onnx
Invoke-WebRequest "$base/voices-v1.0.bin" -OutFile models/kokoro/voices-v1.0.bin
```

Then set `TTS_ENGINE=kokoro` (and `KOKORO_VOICE=af_nicole`, the default voice) in `backend/.env` and restart. `kokoro-v1.0.int8.onnx` (92 MB) is also in the release; it was not faster than the full model on the test machine. The files go in `models/kokoro/` (git-ignored, never commit them). `KOKORO_VOICE` takes one voice or a blend, `af_nicole:0.7,af_bella:0.3` (weights are normalized); an unknown voice stops startup and lists the valid ones. To audition voices run `python backend/scripts/voice_samples.py` (writes `logs/voices/index.html` with players; `--voices` takes a list). `KOKORO_GAIN_DB` is a fixed gain at synthesis (peak limited to -1 dBFS); measured, af_nicole was only 1.4 dB quieter than edge's GuyNeural (session 39), so it is 0. If the package or files are missing, or a line fails, that line has no audio and the log says why; nothing is substituted.

## API

| Route | Purpose |
|---|---|
| `GET /api/styles` | `{styles: [...], default, max_upload_mb}`: the files in `prompts/styles/` (the values `style` accepts) and the upload limit |
| `POST /api/upload` (multipart `file`, optional form field `style`) | Checks the name, extension and size, saves the clip and starts a job; returns `{job_id, filename}` without reading the video. `style` must be one of `GET /api/styles`, else 400. 400 `{"detail": ...}` on bad input; 413 when `Content-Length` shows the file is over `MAX_UPLOAD_MB` (the web app also checks before uploading); 507 `{"detail": ...}` when the clip does not fit on the disk. Conversion to upright H.264 (when needed), the corruption check and the length limit are the job's first step (status `extracting`, message `Converting video`); a clip that fails them ends the job in `error` with the reason |
| `GET /api/jobs/{job_id}` | `{job_id, status, progress, message, result}`; `result` is `{quips: [{timestamp, text, audio_url, duration_sec}], audio_available, style, ...}` once completed; while running `{partial: {quips, windows_done, total_windows, ready_until}}` or null (finished quips so far, never shown as complete). 404 if unknown |
| `POST /api/jobs/{job_id}/cancel` | Stops a running job and deletes its files; returns `{job_id, status, message}` with status `error` and message `Cancelled.` A job that already failed is returned unchanged (200). 409 if completed, 404 if unknown |
| `WS /ws/analyze/{job_id}` | Server to client only: `{status, progress, message?}` with status in `uploading, extracting, analyzing, synthesizing, completed, error`. Sends the current state first, closes after a terminal state; unknown job closes with 4404 |
| `POST /api/jobs/{job_id}/export?captions=1&aspect=original&start=&end=` | Renders the mp4 (same options, rules and errors as the GET below, errors as JSON) and returns `{"url": "/api/jobs/{id}/export.mp4?captions=1"}` (the URL repeats `aspect`, `start` and `end` when set); the web app calls this first, then downloads from the URL so the file is never held in browser memory |
| `GET /api/jobs/{job_id}/export.mp4?captions=1&aspect=original&start=&end=` | Renders the finished job with ffmpeg and returns an mp4: original audio ducked 14 dB while a quip plays, each quip compressed and normalized to -14 LUFS (both TTS engines come out equally loud), quips mixed in at their timestamps, quip text burned in at the bottom when `captions` is 1 (default). `aspect=9:16` frames the clip automatically (no option): the motion is tracked per ~1.5 s segment; either a fixed-size 9:16 window follows it, panning smoothly (speed limited, dead band), or, when the action is wider than that window in at least half of the segments with motion, the whole frame is scaled to the output width over a blurred copy of itself. The output is 1080x1920, or narrower when the source is smaller (a 1080p clip gives 1080x1920 in fit mode and 608x1080 in window mode). Captions sit in the lower third, or near the top for a caption whose lower third would cover the performers. Tracking costs an extra decode pass; the choice can be wrong for a clip and there is no override (DECISIONS D9). Exports cached before this change keep the old static-crop file under the same name until the job expires. `start` and `end` (seconds, default the whole clip) trim: only quips whose audio starts inside [start, end) are used, shifted by -start, and a quip that would run past `end` is dropped, not cut. Cached per job, captions, aspect and range. 400 for an unknown aspect, `start >= end`, a negative start or a range outside the clip; 409 until completed, 404 if the source video or audio is gone, 507 if the disk is full, 500 `{"detail": ...}` if ffmpeg fails |
| `GET /api/jobs/{job_id}/labels` | `{labels: [{id, t, label, quality, note, created_at}], label_options, qualities}`; labels are sorted by time. `label_options` are the terms in `prompts/lion_dance_glossary.txt` plus `other`; `qualities` are `good`, `needs work`, `none`. 404 if the job or its video is gone |
| `POST /api/jobs/{job_id}/labels` | Body `{t, label, quality, note?}`; returns the new label with 201. 400 `{"detail"}` if `t` is outside 0 to the video duration, the label or quality is not in the lists, or the note is over 500 characters; 422 on a malformed body |
| `DELETE /api/jobs/{job_id}/labels/{id}` | 204; 404 if the label is unknown |
| `GET /api/jobs/{job_id}/labels.csv` | The labels as a CSV download (`id,t,label,quality,note,created_at`; notes starting with `=`, `+`, `-` or `@` get a leading `'`) |
| `GET /api/labels.csv` | Every labeled video in one CSV (`hash,filename,id,t,label,quality,note,created_at`), no live job needed. Each label file in `data/labels/` also stores the video's original (sanitized) filename and duration |
| `GET /api/jobs/{job_id}/video` | The job's prepared copy of the video (converted to H.264 when the upload needed it) with HTTP Range support; the player switches to it when the browser cannot decode the local file. 409 until the conversion step is done, 404 if the job or file is gone |
| `GET /uploads/audio/{job_id}/{file}` | Generated speech clips (`.mp3` from edge-tts, `.wav` from Piper or Kokoro). Upload paths are never served |

## Configuration (`backend/.env`, see `backend/.env.example`)

| Setting | Default | Meaning |
|---|---|---|
| `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`, `LLM_TIMEOUT`, `LLM_MAX_TOKENS`, `LLM_TEMPERATURE`, `LLM_ENABLE_THINKING`, `LLM_JSON_SCHEMA` | `http://127.0.0.1:8080/v1`, local-key, local, 300 s, 500, 0.8, false, true | LLM endpoint and limits |
| `LLAMA_SERVER_PATH`, `LLM_MODEL_PATH`, `LLM_MMPROJ_PATH`, `LLM_CTX`, `LLAMA_EXTRA_ARGS` | empty, empty, empty, 8192, empty | Used by `start.ps1` only, to launch llama-server when nothing answers at `LLM_BASE_URL`. `LLAMA_EXTRA_ARGS` is split on whitespace and added after start.ps1's own arguments (Qwen4: `--lazy-mode on -ot per_layer_token_embd=CPU`, see `.env.example`); for a split GGUF, `LLM_MODEL_PATH` is part 1 and start.ps1 stops if another part is missing. start.ps1 prints the llama-server command it runs |
| `WINDOW_SECONDS`, `FRAMES_PER_WINDOW`, `FRAME_WIDTH` | 10, 6, 896 | Vision windowing |
| `MAX_QUIPS_PER_WINDOW`, `MIN_QUIP_GAP_SEC` | 3, 4.5 | Quip budget (4.5 s is about the speech time of an 8-word line) |
| `TTS_ENGINE`, `PIPER_MODEL_PATH`, `PIPER_LENGTH_SCALE` | edge, models/piper/en_US-lessac-medium.onnx, 0.9 | Speech engine (`edge`, `piper` or `kokoro`) and Piper settings |
| `KOKORO_MODEL_PATH`, `KOKORO_VOICES_PATH`, `KOKORO_VOICE`, `KOKORO_SPEED`, `KOKORO_LANG`, `KOKORO_GAIN_DB` | models/kokoro/kokoro-v1.0.onnx, models/kokoro/voices-v1.0.bin, af_nicole, 1.0, en-us, 0 | Kokoro model files, voice or blend, speed, language, fixed gain in dB |
| `TTS_VOICE`, `TTS_RATE`, `TTS_TIMEOUT_SECONDS`, `TTS_CONCURRENCY`, `TTS_RETRIES`, `TTS_RETRY_DELAY_SECONDS`, `TTS_START_STAGGER_SECONDS`, `TTS_ENABLED` | en-US-GuyNeural, +10%, 30, 1, 1, 1, 0.3, true | Speech |
| `UPLOAD_DIR` | `backend/uploads` | Uploaded videos, audio and exports |
| `MAX_SHIFT_SEC` | 2.0 | Largest move, later to avoid audio overlap or earlier to finish before the video ends |
| `LABELS_DIR` | `data/labels` | Where moment labels are stored, one `<sha256 of the video>.json` per clip; git-ignored and kept after jobs expire |
| `LABEL_MATCH_SECONDS` | 2.0 | Eval only: how far a quip may be from a labeled moment when `eval_commentary.py --labels` scores a run |
| `FFMPEG_PATH`, `EXPORT_TIMEOUT_SECONDS`, `TRANSCODE_TIMEOUT_SECONDS` | bundled, 1800, 3600 | ffmpeg for mp4 export: empty uses the binary from `imageio-ffmpeg` (installed by requirements.txt); set a path to use your own |
| `EXPORT_DUCK_DB`, `EXPORT_QUIP_LUFS` | -14, -14 | mp4 export: how far the original audio is lowered under a quip, and the loudness each quip is normalized to |
| `TRANSCODE_MAX_SIDE`, `TRANSCODE_MAX_FPS` | 1920, 30 | A clip is converted when it is HEVC or unreadable, rotated, HDR (HLG/PQ), or its long side is above `TRANSCODE_MAX_SIDE`; the copy is scaled to at most that long side and frame rate and HDR is tone-mapped to SDR. Frame rate alone does not trigger a conversion |
| `MAX_VIDEO_SECONDS`, `MAX_UPLOAD_MB` | 1800, 2048 | Upload limits (guards, not speed promises) |
| `JOB_TTL_SECONDS`, `JOB_STALE_SECONDS`, `CLEANUP_INTERVAL_SECONDS` | 3600, 1800, 600 | Job expiry (the newest completed job does not expire while the server runs); stale-running-job timeout; cleanup interval |
| `CORS_ORIGINS`, `PUBLIC_BASE_URL`, `LOG_LEVEL` | localhost:5173/3000, http://localhost:8000, INFO | Server. Requests are answered only when addressed to `localhost`, `127.0.0.1`, `::1` or the host of `PUBLIC_BASE_URL`, and a web page may call only from that same address or one in `CORS_ORIGINS` |

The system prompt is `backend/app/prompts/commentary_system.txt` plus `lion_dance_glossary.txt` (marked DRAFT until reviewed), an optional `examples.txt` (added only when it has real examples) and the chosen style from `prompts/styles/*.txt`. Restart the backend after editing. Each window also gets the last two windows' summaries and recent quips as earlier context.

To compare prompts or styles: list clip paths in `eval/clips.txt`, run `python scripts/eval_commentary.py --styles hype,deadpan` from `backend/` with the venv active (LLM step only; needs llama-server), rate the rows in `eval/results/<timestamp>.csv`, then `python scripts/eval_commentary.py --summarize` prints the mean rating per prompt hash and style. For HEVC or HDR phone clips add `--prepared-dir <folder>`, so they are converted as a job would.

To check timing against your own moment labels, download `GET /api/labels.csv` and run `python scripts/eval_commentary.py --labels maneframe_labels.csv --run ../eval/results/<timestamp>.csv` from `backend/` (no model). It reports, per clip and in total, how many labeled moments have a quip within `LABEL_MATCH_SECONDS` (`--label-window` overrides it), how many quips are near no labeled moment, and the median distance. It measures timing only, not humor or grounding, and uses the model's timestamps: a job can still shift or drop a line to fit its audio.

## Tests

From the repo root in PowerShell:

```powershell
backend\venv\Scripts\python -m pip install -r backend\requirements-dev.txt   # once
backend\venv\Scripts\python -m pytest backend/tests -q
cd frontend
npm test
npm run lint
npm run build
npm run test:smoke  # upload to downloaded mp4 in a browser with a fake model and no voice service; runs in CI
npm run test:e2e    # optional: real browser against the real stack, needs the model
```
CI runs the backend tests on Windows, the release script test (`scripts\test_release.ps1`) in both PowerShells on Windows, the frontend test, lint and build on Linux, and a browser smoke check on Windows (`npm run test:smoke`: upload to downloaded mp4 with a fake model and no voice); test counts are in [`docs/CONVENTIONS.md`](docs/CONVENTIONS.md) Commands. Backend tests fake the LLM and edge-tts and use real tiny videos and a real mp3; the real Piper, Kokoro and ffmpeg tests are skipped without them.

`npm run test:e2e` (Playwright, Chromium with autoplay allowed) is kept out of `npm test`. It builds `frontend/dist`, starts llama-server from `backend/.env` (`LLAMA_SERVER_PATH`, `LLM_MODEL_PATH`, `LLM_MMPROJ_PATH`, `LLM_BASE_URL`) unless one is already healthy there, and starts the backend on port 8000 (that port must be free; uploads go to `logs/e2e/data`, not the real uploads folder). It needs `shorter_test.mp4` and `hoco_40s.mp4` in your Downloads folder (override with `E2E_CLIP_SHORT`, `E2E_CLIP_LONG`), `ffprobe` on PATH (or `FFPROBE_PATH`), and the Playwright browser (`npx playwright install chromium`). Screenshots per scenario land in `logs/e2e/` (git-ignored). `E2E_CHANNEL=msedge` runs Edge instead of Chromium. Everything the run started is stopped at the end.
Not covered by automated tests: the real edge-tts service and what the audio sounds like.

The portable zip was also run on a second Windows laptop (Intel iGPU plus NVIDIA RTX 4060): v0.3.0 ran the 9B end to end but could not load the 35B, and v0.3.1 loaded the 35B, completed a 40 s clip and exported a playable mp4.

Still untested: clips longer than 327 s, a PC without the Visual C++ runtime, the HEVC fallback player in a real browser, a real 4K H.264 clip.

## Troubleshooting
- "The AI model is not reachable or timed out": start llama-server (`start.ps1` does) and check `LLM_BASE_URL`.
- "The AI model rejected the request": llama-server returned an HTTP error (the status is in the backend log); check the model and mmproj files and `-c`.
- `start.ps1` says a port is held by something that is not llama-server: another program (Docker Desktop often takes 8080) uses the port in `LLM_BASE_URL`. Quit it, or change the port there.
- No audio, "audio unavailable" notice: edge-tts needs internet (or set `TTS_ENGINE` to `piper` or `kokoro`). A transient failure is retried once; after 2 lines in a row cannot reach edge-tts the app stops trying for 60 s. Lines without audio are shown as text, with the notice when no line has audio. `backend\venv\Scripts\python backend\scripts\tts_check.py` synthesizes 6 test lines with your settings and prints OK or FAIL for each.
- Running `uvicorn` by hand, progress stops: selecting text in its console window (Windows QuickEdit) pauses the server until you press Enter.
- A system proxy is not used for a model addressed as `localhost`, `127.0.0.1` or `::1`; a model addressed by another name of this PC goes through it.
- Portable zip: logs are in `%LOCALAPPDATA%\Maneframe\logs`.

## Known limitations
- Single user, in-memory jobs (lost on restart), no auth, one job at a time (a second upload gets 409). Starting the backend deletes leftover job files (`<job id>_<name>` videos, `<job id>` audio and export folders) in `uploads/`; other files there are left alone. A running clip can be cancelled from the page, but an upload still in progress cannot.
- Slow on local hardware: on the development PC processing takes several times the clip's length (see [Results](#results)). Clips up to `MAX_VIDEO_SECONDS` are allowed, but the longest measured is 327 s.
- A very large phone clip (the 327 s original is 6 GB of 4K 120 fps HDR) is over the default 2 GB upload limit; see [`docs/research/large_uploads.md`](docs/research/large_uploads.md). A 40 s, 752 MB cut of it was processed end to end.
- Commentary can be wrong about what happens, and the owner rates its humor low.
- A window the model fails on leaves a gap without commentary.
- `.avi` and some `.mov` files are accepted by the server but may not play in the browser.
- Runs natively on Windows only; there are no Docker files.

## More
- [`docs/CONVENTIONS.md`](docs/CONVENTIONS.md) contracts and rules, [`docs/DECISIONS.md`](docs/DECISIONS.md) design decisions, [`docs/STATE.md`](docs/STATE.md) what is implemented, [`docs/BENCHMARKS.md`](docs/BENCHMARKS.md) measurements, [`docs/TASKS.md`](docs/TASKS.md) roadmap.
- [`LICENSE`](LICENSE): MIT.
