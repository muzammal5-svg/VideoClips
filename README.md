# VideoClips AI

Turn a long video into short, captioned, vertical clips. Paste a YouTube URL or upload a file; the pipeline transcribes it, picks the most engaging moments, reframes them to 9:16, burns in word-by-word karaoke captions, and gives you playable MP4s.

**It runs with zero configuration and zero API keys.** No Redis, no Celery, no OpenAI account — a built-in heuristic scorer picks the clips when no LLM key is present. Add a key when you want better selection.

---

## Quick start

Two terminals, four commands.

```bash
cd backend && pip install -r requirements.txt && uvicorn app.main:app --reload --port 8000
```

```bash
cd frontend && npm install && npm run dev
```

Open http://localhost:3000, register an account, and paste a video URL.

The only hard external dependency is **FFmpeg** on your PATH. Check that the instance is actually able to produce video:

```bash
curl http://localhost:8000/api/health/ready
```

A `503` with `"ffmpeg": false` means the API is up but every job would fail — install FFmpeg first.

### Try it with no video at all

```bash
DEMO_MODE=true uvicorn app.main:app --port 8000
```

Demo mode synthesizes a real source video with FFmpeg and runs it through the *actual* pipeline, so the clips you get back genuinely play. It is not a set of mocked responses.

---

## Prerequisites

| | Required | Notes |
|---|---|---|
| Python 3.11+ | yes | |
| Node.js 20+ | yes | Next.js 16 needs 20.9+ |
| FFmpeg + ffprobe | yes | the whole product is a thin shell around it |
| yt-dlp | for URL imports | installed via `requirements.txt` |
| OpenAI / Anthropic key | no | improves clip selection; heuristic fallback otherwise |
| Redis | no | only for `PIPELINE_BACKEND=celery` |

```bash
# macOS
brew install ffmpeg

# Ubuntu / Debian
sudo apt install ffmpeg

# Windows
winget install Gyan.FFmpeg
```

---

## Architecture

```
video-cuts/
├── backend/                    FastAPI + SQLAlchemy 2.0 (async)
│   ├── app/
│   │   ├── api/routes/         auth · projects · clips · transcript · health
│   │   ├── core/               config · database · security · filenames · zipstream
│   │   ├── models/             SQLAlchemy ORM
│   │   ├── schemas/            Pydantic v2 request/response models
│   │   ├── services/
│   │   │   ├── runner.py       pluggable job backend (thread pool | Celery)
│   │   │   ├── pipeline.py     download → transcribe → select → render
│   │   │   ├── downloader.py   yt-dlp + upload ingestion
│   │   │   ├── transcriber.py  faster-whisper (local) or Whisper API
│   │   │   ├── clipper.py      LLM clip selection + heuristic fallback
│   │   │   ├── renderer.py     FFmpeg cut · reframe · caption burn-in
│   │   │   ├── captions.py     ASS subtitle generation (6 presets)
│   │   │   └── storage.py      local filesystem or S3/R2
│   │   └── workers/            Celery tasks (opt-in)
│   └── tests/                  119 tests
├── frontend/                   Next.js 16 App Router · React 19 · Tailwind
│   └── src/
│       ├── app/api/            server-side proxy routes for binary assets
│       ├── components/clip/    ClipCard · ClipPlayer
│       ├── lib/                api client, backend URL resolution
│       └── store/              Zustand auth + editor state
└── docker-compose.yml
```

### How a job actually runs

```
pending → downloading → transcribing → analyzing → clipping → done
                                                        ↘ error (any stage)
```

`PIPELINE_BACKEND` decides *where* that runs:

- **`thread`** (default) — a bounded `ThreadPoolExecutor` inside the API process. One machine, no broker, no second process to babysit. `PIPELINE_WORKERS` caps concurrent jobs; transcoding is CPU-bound, so 2 is a sane default.
- **`celery`** — dispatches to Celery workers over Redis when you need to scale across machines.

The pipeline code is identical either way. The frontend polls project status every 3s and updates live.

### Why binary assets go through Next.js

The browser can't attach an `Authorization` header to a `<video src>` or an `<a download>`. So four Next.js route handlers (`/api/clips/[id]/stream`, `/download`, `/thumbnail`, `/api/projects/[id]/download-all`) read the auth cookie server-side, call the backend with a Bearer token, and pipe the body straight back — streamed, never buffered. `Range` headers are forwarded in both directions so seeking works.

---

## Features

**Clip generation**
- YouTube / Vimeo / direct-URL import via yt-dlp, or direct upload up to 2 GB
- Whisper transcription with word-level timestamps (local `faster-whisper` or hosted API)
- LLM clip selection with a virality score and a generated hook per clip — falls back to a heuristic scorer (keyword density, question/number/emphasis markers, sentence-boundary snapping) when no key is configured
- Topic steering: ask for "only the parts about pricing"

**Rendering**
- Aspect ratios: 9:16, 1:1, 4:5, 16:9
- Reframe modes: `crop` (content-aware), `blur` (blurred pillarbox), `fit` (letterbox)
- Six caption presets: `default`, `minimal`, `bold_yellow`, `subtitle`, `hormozi`, `podcast`
- Word-by-word karaoke highlighting, generated as one ASS `Dialogue` event per word, so the active word scales and recolours independently
- Hook titles: a short line burned across the top for the opening 3 seconds, written by the clip selector and editable per clip
- `+faststart` so the MP4 moov atom is at the front and playback begins before the file is fully buffered

**Delivery**
- HTTP Range streaming (206 / `Content-Range` / suffix ranges / 416) for instant seeking
- One-click **Download all** as a streamed ZIP — no memory blow-up, no browser blocking a burst of synthetic clicks
- Human filenames: `My_Video_clip1.mp4`, `My_Video_clips.zip`

**Editing**
- Adjust in/out points, caption style, aspect ratio, hook text → re-render on demand
- Transcript editor; corrections flow into the burned captions

**Operations**
- `/api/health`, `/api/health/ready` (503 when FFmpeg is missing), `/api/health/capabilities`
- Per-route rate limiting, upload size / duration / clip-count caps
- Docker images for both services; Celery, Redis, and Flower behind an opt-in compose profile

---

## Configuration

Every value is optional — copy `backend/.env.example` to `backend/.env` and change what you need. The full annotated list lives in that file; the ones that matter most:

| Variable | Default | Notes |
|---|---|---|
| `SECRET_KEY` | auto-generated | **Set this in production.** Left blank, it rotates on every restart and logs everyone out. |
| `DATABASE_URL` | `sqlite+aiosqlite:///./videoclips.db` | use `postgresql+asyncpg://…` in prod |
| `PIPELINE_BACKEND` | `thread` | `thread` or `celery` |
| `PIPELINE_WORKERS` | `2` | concurrent video jobs |
| `LLM_PROVIDER` | `auto` | `auto` \| `openai` \| `anthropic` \| `heuristic` |
| `OPENAI_API_KEY` | — | optional; enables LLM clip selection |
| `WHISPER_BACKEND` | `faster` | `faster` (local) or `openai` (hosted) |
| `WHISPER_MODEL` | `base` | `tiny` … `large-v3` |
| `WHISPER_DEVICE` | `auto` | `auto` \| `cpu` \| `cuda` |
| `STORAGE_BACKEND` | `local` | `local` or `s3` (S3 / R2 / MinIO) |
| `FFMPEG_PRESET` / `FFMPEG_CRF` | `veryfast` / `21` | speed vs. size |
| `DEMO_MODE` | `false` | synthesize a source video and run the real pipeline |
| `CORS_ORIGINS` | localhost:3000 | JSON array or comma-separated |

Frontend (`frontend/.env.local`):

| Variable | Default | Notes |
|---|---|---|
| `NEXT_PUBLIC_API_URL` | `http://localhost:8000` | what the **browser** calls |
| `API_INTERNAL_URL` | falls back to the above | what the **Next.js server** calls — set to `http://api:8000` in Docker, where `localhost` would resolve to the frontend's own container |

Generate a secret:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

### Whisper: speed vs. quality

| Model | Size | Speed (CPU) | Quality |
|---|---|---|---|
| `tiny` | 75 MB | ~32× realtime | rough |
| `base` | 145 MB | ~16× | fine for clip selection |
| `small` | 244 MB | ~6× | good |
| `medium` | 769 MB | ~2× | great |
| `large-v3` | 1.5 GB | ~1× | best |

Caption text is *visible on screen*, so transcript errors are user-facing. With a GPU, run `medium` or `large-v3` with `WHISPER_DEVICE=cuda`.

---

## Docker

```bash
cp backend/.env.example backend/.env      # optional; defaults work
docker compose up --build
```

Starts the API (with FFmpeg baked in) and the frontend. Frontend on :3000, API on :8000, docs at :8000/api/docs.

Redis, the Celery worker, and Flower are behind a profile, because the default `thread` backend doesn't need them:

```bash
PIPELINE_BACKEND=celery docker compose --profile celery up --build
```

The frontend uses Next.js `output: "standalone"`, so the runtime image ships only the traced dependencies.

---

## API

Interactive docs at `/api/docs`.

```
POST   /api/auth/register              create account → JWT
POST   /api/auth/login                 JWT
GET    /api/auth/me                    current user

GET    /api/projects                   list
POST   /api/projects/url               import from URL          → 202
POST   /api/projects/upload            import from file         → 202
GET    /api/projects/{id}              project + clips
POST   /api/projects/{id}/retry        re-run a failed pipeline → 202
GET    /api/projects/{id}/download     all rendered clips as a streamed ZIP
DELETE /api/projects/{id}              delete project + files

GET    /api/clips/styles               caption presets (UI reads these, never hardcodes)
GET    /api/clips/{id}                 clip detail
PATCH  /api/clips/{id}                 edit; re-renders when render inputs change
POST   /api/clips/{id}/rerender        force re-render          → 202
GET    /api/clips/{id}/stream          Range-capable MP4 stream
GET    /api/clips/{id}/download        MP4 attachment
GET    /api/clips/{id}/thumbnail       JPEG poster
DELETE /api/clips/{id}

GET    /api/transcript/{project_id}    transcript JSON
PUT    /api/transcript/{project_id}    edit segments

GET    /api/health                     liveness
GET    /api/health/ready               readiness — 503 if FFmpeg is missing
GET    /api/health/capabilities        what this instance can do
```

---

## Tests

```bash
cd backend && pytest -q
```

119 tests covering caption generation (ASS colour byte-order, alpha inversion, brace escaping, karaoke word events, hook titles and override-injection escaping), clip editing (PATCH semantics, re-render triggering, trim validation, cross-user isolation), Range request handling (206, suffix ranges, 416, multi-byte offsets), clip selection and the heuristic scorer, download/ingestion, and the API surface end to end. The pipeline is stubbed by an autouse fixture, so the suite needs neither FFmpeg nor network.

```bash
cd frontend && npx tsc --noEmit && npm run build
```

---

## Troubleshooting

**A clip won't play in the browser.** The player now tells you why instead of showing a black rectangle: it reports the clip's `render_status`, surfaces `error_message` from the backend when rendering failed, maps the browser's `MediaError` code to plain English, and offers a retry that remounts the `<video>`. If it says the format is unsupported, the render produced a codec your browser won't decode — check the API logs for the FFmpeg command.

**A downloaded MP4 won't open.** Confirm the file is more than a few hundred bytes and that `ffprobe file.mp4` reports both a video and an audio stream. A zero-length or header-only file means the render was interrupted; use the retry endpoint.

**Everyone gets logged out after a restart.** `SECRET_KEY` is unset, so a new one is generated at boot and every existing JWT becomes invalid. Set it.

**Jobs never leave `pending`.** Either FFmpeg is missing (`/api/health/ready` will say so) or `PIPELINE_BACKEND=celery` is set without a running worker.

**In Docker, video and thumbnails 502.** `API_INTERNAL_URL` isn't set for the frontend service — inside its container, `localhost:8000` is the frontend itself, not the API.

---

## Production checklist

- [ ] Set `SECRET_KEY` to a long random string
- [ ] `DATABASE_URL` → PostgreSQL
- [ ] `STORAGE_BACKEND=s3` with a real bucket, so clips survive a redeploy
- [ ] `ENVIRONMENT=production`, `DEBUG=false`, real `CORS_ORIGINS`
- [ ] Terminate TLS at a reverse proxy; raise its body-size limit above `MAX_UPLOAD_BYTES`
- [ ] Point the load balancer's health check at `/api/health/ready`, not `/api/health`
- [ ] GPU instances with `WHISPER_DEVICE=cuda` and a larger Whisper model
- [ ] Move to `PIPELINE_BACKEND=celery` once one machine stops keeping up
- [ ] Log aggregation and a disk-usage alarm on the output directory

---

## Roadmap

- [ ] Face-tracking auto-reframe (MediaPipe) instead of saliency-based crop
- [ ] Direct publish to TikTok / Instagram / YouTube Shorts
- [ ] Caption translation
- [ ] B-roll and background-music tracks
- [ ] Team workspaces
- [ ] Stripe billing
- [ ] Timeline editor
