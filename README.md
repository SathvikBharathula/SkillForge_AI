# SkillForge AI

**Learn. Practice. Prove your skills.**

SkillForge AI is a multilingual, voice-first learning and technical interview preparation platform powered by **Sarvam AI**. Learners upload their own study PDFs, turn them into structured personalized roadmaps, study source-grounded explanations, answer practice questions by typing or speaking naturally (including Telugu-English code-mixed speech), receive transparent rubric evaluations with spoken feedback, and track real persisted progress over time.

> **Project Status:** **Phase 6 (Production Ready)** — Phases 1–6 (Foundation, Sarvam AI, Learning Engine, Voice Studio, Editorial Light UI & Visual Refinement, Hardening, E2E Tests, and Render Deployment Config) are complete. **97 automated tests passing** (external Sarvam calls mocked in pytest).

---

## Problem Statement

Students preparing for exams and technical interviews often rely on dense, static PDFs and rigid English-only practice tools:
- Reading long lecture notes passively doesn't build recall or reveal knowledge gaps.
- Generic chatbots hallucinate content unrelated to the learner's actual syllabus.
- Multilingual learners who understand concepts clearly in natural code-mixed speech (e.g., Telugu-English) are unfairly penalized by grammar- or accent-sensitive platforms.

## Solution & Key Differentiators

1. **Syllabus-Grounded Learning Engine:** Uploads real PDFs, extracts text page-by-page (detecting scanned/encrypted/corrupt PDFs), analyzes units/chapters/topics in chunks with `sarvam-105b`, and builds idempotent ordered roadmaps.
2. **Voice-First Multilingual Experience:** `LISTEN → SPEAK → UNDERSTAND → EVALUATE → RESPOND` using `saaras:v4` (`mode="codemix"`) for transcription and `bulbul:v4-flash` for natural spoken explanations and coaching feedback.
3. **Fair, Transparent Code-Mix Evaluation:** Evaluates technical understanding—not English grammar or accent—and computes `overall_score` deterministically server-side using weighted rubric criteria (`40%` correctness, `30%` concept coverage, `20%` technical accuracy, `10%` clarity).
4. **Honest Analytics, Zero Fake Data:** Every metric, module progress bar, score history chart, and strong/weak topic flag is computed strictly from persisted SQLite records.
5. **Editorial Light Workspace:** Crisp, distraction-free UI (`#F6F5F1` paper canvas, `#EFECE5` linen rail, `#0B6E66` teal-pine accent, `Newsreader` + `Inter` + `JetBrains Mono`) built purely with HTML5, CSS3, and Vanilla JavaScript.

---

## Implemented Features (5 Unified Workspace Views)

- **Overview:** Continue Learning spotlight, 5-cell live metrics ledger (materials, modules, completed/pending topics, average score, overall completion), module progress snapshot, and chronological activity feed.
- **Library & Roadmaps:** Collapsible horizontal PDF upload strip, responsive materials grid, full-width Roadmap Workspace with inline goal builder, progress hero + **Resume Learning** action, 2-column expandable module curriculum grid, and expandable Document Outline accordions (`Expand All / Collapse All`).
- **Study & Practice:** Focused topic banner with Previous/Next topic navigation, grounded multi-level explanations (`simple`, `technical`, `practical example`, `concepts`, `recap`) with source-page citations, adaptive practice question generator, rubric evaluation cards, recent attempts, and quick **Answer by Voice** link.
- **Voice Studio:** Browser `MediaRecorder` microphone capture with dynamic MIME detection (`.webm`, `.ogg`, `.mp4`, `.wav`), `saaras:v4` auto-detect/code-mix transcription, editable transcript review before submission, rubric evaluation synced live to Overview/Analytics, and `bulbul:v4-flash` spoken explanation/feedback playback with Play/Pause/Replay/Stop controls.
- **Progress & Analytics:** Chart.js module completion bar chart, chronological assessment score trend line chart, strong (`>= 75%`) vs. areas-to-improve (`< 75%`) topic breakdowns, and recent assessment history table.

---

## Architecture & Project Structure

```text
SKILLFORGE/
    app.py                          # Local dev entry point (reads PORT & FLASK_DEBUG safely)
    wsgi.py                         # Production WSGI entry point for Gunicorn / Render
    gunicorn.conf.py                # Render + SQLite tuned Gunicorn config (1 worker, 4 threads)
    render.yaml                     # Render Blueprint (starter plan + /var/data persistent disk)
    config.py                       # Environment configs, URL normalization, validation helpers
    requirements.txt                # Python runtime & test dependencies
    .env.example                    # Safe environment variable template (no real secrets)
    .gitignore                      # Excludes .env, SQLite DBs, uploaded PDFs, caches
    README.md

    backend/
        __init__.py                 # Flask factory, ProxyFix, CSRF origin guard, headers, errors
        extensions.py               # Shared SQLAlchemy instance
        models/
            __init__.py
            user.py                 # User model with salted Werkzeug password hashing
            learning.py             # Material, Roadmap, Module, Topic, Assessment, Result, Progress
        routes/
            __init__.py             # Blueprint registration & HTML page routes
            health_routes.py        # GET /api/health (SELECT 1 DB connectivity check)
            auth_routes.py          # /api/register, /api/login, /api/logout, /api/me
            dashboard_routes.py     # Legacy Phase 1 GET /api/dashboard (placeholder metrics)
            ai_routes.py            # /api/ai/* (status, explain, questions, evaluate, transcribe, speak)
            learning_routes.py      # /api/materials/*, /api/roadmaps/*, /api/learning/*, /api/progress
        services/
            sarvam_client.py        # Official SarvamAI SDK wrapper & safe redacted error mapping
            prompt_service.py       # Grounded prompts & multilingual code-mix evaluation rubric
            llm_service.py          # sarvam-105b V2 JSON extraction, repair retry, scoring rubric
            speech_service.py       # saaras:v4 STT with SDK-verified languages & temp-file cleanup
            tts_service.py          # bulbul:v4-flash TTS with SDK-verified persona validation
            document_service.py     # PDF validation, UUID storage, anti-traversal, keyword retrieval
            document_understanding_service.py  # Chunked PDF outline extraction & resilient merging
            learning_service.py     # Roadmaps, grounded explanations, assessments, progress engine

    frontend/
        templates/
            base.html, index.html, login.html, register.html, dashboard.html
        static/
            css/style.css           # Editorial Light design system & responsive breakpoints
            js/main.js              # View router, auth forms, mobile rail, toasts, AI status badge
            js/learning.js          # Library, accordions, roadmaps, Study Studio, Analytics charts
            js/voice_studio.js      # MediaRecorder capture, STT, evaluation sync, TTS playback

    database/                       # Default local SQLite directory (DB files git-ignored)
    uploads/                        # Default local PDF upload directory (contents git-ignored)

    tests/
        test_app.py                 # App factory, DB init, password hashing, headers, error handlers
        test_routes.py              # Auth, health, legacy dashboard, HTML page routes
        test_ai.py                  # Sarvam client, LLM, STT, TTS validation & config tests
        test_learning.py            # PDF upload, analysis, roadmaps, evaluations, isolation
        test_voice.py               # Voice Studio STT/TTS/assessment & safe JS contracts
        test_phase5.py              # Analytics accuracy, Phase 5/5.1 UI & JS safety contracts
        test_phase6_e2e.py          # 10 end-to-end journeys, CSRF, rollbacks, repair retry
        test_phase6_production.py   # Production config, ProxyFix, DB health, WSGI/Render config
```

---

## Technology Stack

- **Backend:** Python 3.13, Flask 3.1, Flask-SQLAlchemy 3.1, SQLAlchemy 2.1, Werkzeug (`ProxyFix`, password hashing)
- **AI Infrastructure:** Official Sarvam AI Python SDK (`sarvamai>=0.1.52`) — `sarvam-105b` (V2 Chat Completions), `saaras:v4` (STT), `bulbul:v4-flash` (TTS)
- **PDF Processing:** `pypdf` (page-by-page extraction, encrypted/corrupt/scanned detection)
- **Database:** SQLite (default local & initial Render Persistent Disk; `postgres://` normalization ready for future Postgres migration)
- **Frontend:** HTML5, CSS3, Vanilla JavaScript (Fetch API, `MediaRecorder` API, Chart.js 4.4 CDN)
- **Production Server:** Gunicorn (`gthread`, configured in `gunicorn.conf.py` for Linux/Render)
- **Testing:** `pytest` (isolated in-memory SQLite + `tmp_path` uploads; zero live API credits consumed)

---

## Local Setup & Installation

### 1. Create and activate a virtual environment

**Windows (PowerShell):**
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

**macOS / Linux:**
```bash
python3 -m venv .venv
source .venv/bin/activate
```

### 2. Install dependencies
```bash
pip install -r requirements.txt
```

### 3. Configure environment variables
Copy `.env.example` to `.env` (never commit `.env`):
```powershell
Copy-Item .env.example .env
```
Generate a strong `SECRET_KEY`:
```bash
python -c "import secrets; print(secrets.token_hex(32))"
```
Obtain a `SARVAM_API_KEY` from the [Sarvam AI Dashboard](https://dashboard.sarvam.ai/) and add it to `.env`. Optionally configure `SARVAM_TTS_SPEAKER` (verified Bulbul v4 Flash examples: `aparna_en_edtech` for `en-IN`, `kavitha_te_conversation` for `te-IN`, `ishita_hi_edtech` for `hi-IN`).

> Missing `SARVAM_API_KEY` will **not** prevent Flask from starting. AI endpoints safely return HTTP `503` until configured.

### 4. Run locally
```bash
python app.py
```
Open `http://127.0.0.1:5000/` (Landing, `/register`, `/login`, `/dashboard`).

---

## Environment Variables Reference

| Variable | Description | Default |
| --- | --- | --- |
| `FLASK_ENV` | `development`, `testing`, or `production` | `development` |
| `FLASK_DEBUG` | Dev debug toggle (forced `false` in `production`) | `true` (dev) / `false` (prod) |
| `FLASK_HOST` | Local dev host bind | `127.0.0.1` |
| `FLASK_PORT` / `PORT` | Server port (`PORT` takes precedence) | `5000` |
| `SECRET_KEY` | Session signing key (**required, >= 24 chars in production**) | Dev fallback |
| `DATABASE_URL` | SQLAlchemy URI (`postgres://` auto-normalized to `postgresql://`) | `sqlite:///.../database/skillforge.db` |
| `UPLOAD_DIR` | Directory for uploaded PDFs | `uploads/` |
| `MAX_CONTENT_LENGTH_MB` | Maximum upload payload size (MB) | `16` |
| `SARVAM_API_KEY` | Sarvam AI subscription key (server-side only) | Unset |
| `SARVAM_CHAT_MODEL` | Chat completions model ID | `sarvam-105b` |
| `SARVAM_STT_MODEL` | Speech-to-text model ID | `saaras:v4` |
| `SARVAM_TTS_MODEL` | Text-to-speech model ID | `bulbul:v4-flash` |
| `SARVAM_TTS_SPEAKER` | Default Bulbul v4 Flash persona voice ID | Unset |
| `SARVAM_API_BASE_URL` | Sarvam AI REST base URL | `https://api.sarvam.ai` |
| `SARVAM_REQUEST_TIMEOUT` | SDK HTTP timeout (seconds) | `60` |
| `WEB_CONCURRENCY` | Gunicorn worker count (keep `1` for SQLite) | `1` |
| `GUNICORN_THREADS` | Gunicorn threads per worker | `4` |
| `GUNICORN_TIMEOUT` | Gunicorn request timeout (seconds) | `120` |
| `GUNICORN_LOG_LEVEL` | Gunicorn log verbosity | `info` |

---

## API Overview

### Page Routes
- `GET /` (Public landing), `GET /login`, `GET /register`, `GET /dashboard` (session required; redirects to `/login`)

### Health, Auth & Legacy
| Method | Path | Auth | Description |
| --- | --- | --- | --- |
| `GET` | `/api/health` | Public | Liveness + `SELECT 1` DB check (`200` healthy / `503` DB error) |
| `POST` | `/api/register` | Public | Create user with salted password hash & start session |
| `POST` | `/api/login` | Public | Verify credentials & start session |
| `POST` | `/api/logout` | Public/Session | Clear session |
| `GET` | `/api/me` | Session | Safe user profile (never returns `password_hash`) |
| `GET` | `/api/dashboard` | Session | Legacy Phase 1 placeholder metrics (kept for backward compatibility) |

### Sarvam AI Services
| Method | Path | Auth | Description |
| --- | --- | --- | --- |
| `GET` | `/api/ai/status` | Session | Configuration status, models, SDK-verified languages & speakers |
| `POST` | `/api/ai/explain` | Session | Structured explanation (`sarvam-105b`, V2 JSON + repair retry) |
| `POST` | `/api/ai/questions` | Session | Practice questions (`sarvam-105b`, V2 JSON + repair retry) |
| `POST` | `/api/ai/evaluate` | Session | Multilingual rubric evaluation + optional coaching feedback |
| `POST` | `/api/ai/transcribe` | Session | Multipart audio (`audio`) transcription (`saaras:v4`, `codemix`) |
| `POST` | `/api/ai/speak` | Session | Audio synthesis (`bulbul:v4-flash`) returning playable bytes |

### Learning Engine & Progress (Owner-Scoped)
| Method | Path | Auth | Description |
| --- | --- | --- | --- |
| `POST` | `/api/materials/upload` | Session | Validate & store PDF, extract page text, detect OCR needs |
| `GET` | `/api/materials` | Session | List authenticated user's uploaded PDFs |
| `GET` | `/api/materials/<id>` | Session | Get material metadata, extracted outline & roadmap summaries |
| `DELETE` | `/api/materials/<id>` | Session | Delete DB record (cascading children) then physical PDF |
| `POST` | `/api/materials/<id>/process` | Session | Chunked `sarvam-105b` document outline extraction |
| `POST` | `/api/materials/<id>/roadmap` | Session | Generate & persist roadmap idempotently |
| `GET` | `/api/materials/<id>/roadmap` | Session | Retrieve saved roadmap(s) for material |
| `GET` | `/api/roadmaps/<id>` | Session | Retrieve a roadmap with modules & topics |
| `POST` | `/api/learning/explain` | Session | Grounded explanation citing matched PDF pages |
| `GET` | `/api/learning/modules/<id>` | Session | Get module details and ordered topics |
| `GET` | `/api/learning/topics/<id>` | Session | Get topic details, progress & past assessment attempts |
| `POST` | `/api/learning/topics/<id>/questions` | Session | Generate & persist practice assessment |
| `POST` | `/api/learning/topics/<id>/evaluate` | Session | Evaluate answer (duplicate-safe) & update progress |
| `GET` | `/api/assessments/<id>/results` | Session | Retrieve persisted evaluation results |
| `POST` | `/api/learning/topics/<id>/complete` | Session | Idempotently mark topic completed |
| `GET` | `/api/progress` | Session | Real persisted metrics, module progress, score history & activity |

---

## Testing

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

- **Latest Verified Result:** **`97 passed, 0 failed`** (isolated in-memory SQLite + `tmp_path` uploads; never touches `database/skillforge.db`).
- **Mocked vs. Live Distinction:** All automated tests mock Sarvam AI SDK calls so zero API credits are consumed in CI. Browser `MediaRecorder` microphone capture and live Sarvam API calls must be verified manually with a real `SARVAM_API_KEY` on `localhost` or HTTPS.

---

## Production Deployment on Render (Persistent Disk)

The repository includes [render.yaml](file:///c:/Users/sathv/Desktop/SKILLFORGE/render.yaml), [wsgi.py](file:///c:/Users/sathv/Desktop/SKILLFORGE/wsgi.py), and [gunicorn.conf.py](file:///c:/Users/sathv/Desktop/SKILLFORGE/gunicorn.conf.py):

- **Service Plan:** `starter` (**required** — Render's free tier does not support Persistent Disks).
- **Persistent Disk:** Mounted at `/var/data` (1 GB).
  - `DATABASE_URL=sqlite:////var/data/skillforge.db`
  - `UPLOAD_DIR=/var/data/uploads`
- **Build Command:** `pip install -r requirements.txt`
- **Start Command:** `gunicorn -c gunicorn.conf.py wsgi:app`
- **Health Check:** `/api/health`
- **Secrets to set manually in Render Dashboard (`sync: false`):**
  - `SARVAM_API_KEY` (use a rotated production key)
  - `SARVAM_TTS_SPEAKER` (e.g., `kavitha_te_conversation` or `aparna_en_edtech`)
  - `SECRET_KEY` is auto-generated via `generateValue: true`.
- **Safe Initial Data Import (Optional, One-Time):** SkillForge never overwrites an existing production database automatically. If seeding a brand-new empty Render disk with local data, copy `database/skillforge.db` → `/var/data/skillforge.db` and `uploads/*.pdf` → `/var/data/uploads/` once via Render Shell/SSH while writes are paused.

---

## Security & Known Limitations

- **Implemented Security:** Salted Werkzeug password hashing, `HttpOnly` + `SameSite=Lax` cookies (`Secure` in production), `ProxyFix` (1 trusted hop), baseline security headers + `Permissions-Policy: microphone=(self)`, Same-Origin `Origin`/`Referer` CSRF guard on mutating `/api/*` routes, strict `user_id` ownership isolation, UUID upload filenames with anti-traversal validation, safe DOM creation (zero `.innerHTML` / `outerHTML`), and secret-redacted logging.
- **Known Limitations:**
  - CSRF protection relies on `Origin`/`Referer` + `SameSite=Lax` rather than per-session synchronizer tokens (headerless CLI/API clients remain allowed).
  - No Redis/distributed rate limiter is configured for auth or AI endpoints.
  - SQLite suits a small single-worker (`WEB_CONCURRENCY=1`, `threads=4`) deployment; high multi-worker traffic should migrate to managed PostgreSQL (already supported via `DATABASE_URL` normalization) and object storage for PDFs.
  - `gunicorn` runs on Linux/Render only (not natively on Windows).
  - Scanned image-only PDFs are detected and flagged as OCR-required; built-in OCR is not included.
  - `GET /api/dashboard` remains as a legacy Phase 1 placeholder endpoint tested by `tests/test_routes.py`; the live UI uses `GET /api/progress`.
  - Browser microphone capture requires `localhost` or HTTPS.

---

## 3–5 Minute Hackathon Demonstration Script

| Time | Screen | Action & Talking Point |
| --- | --- | --- |
| **0:00 – 0:30** | Landing (`/`) | Introduce **SkillForge AI** (*"Learn. Practice. Prove your skills."*) and the problem: static PDFs + English-only prep unfairly penalize multilingual learners. |
| **0:30 – 1:00** | **Overview** | Sign in and show the **Editorial Light Workspace**: Continue Learning spotlight, live persisted metrics (no fake stats), module progress, and recent activity. |
| **1:00 – 1:50** | **Library & Roadmaps** | Show the uploaded `ML_Unit_IV_V_Exam_Notes.pdf`, expand the **Document Outline** chapters, and highlight the full-width **5-module personalized roadmap** generated by `sarvam-105b` with progress hero & **Resume Learning**. |
| **1:50 – 2:45** | **Study & Practice** | Click **Resume Learning** → show a topic grounded in real PDF page numbers. Generate a multilingual explanation (`en-IN` or `te-en`), click **Listen to Explanation** (`bulbul:v4-flash`), and show adaptive practice questions. |
| **2:45 – 3:45** | **Voice Studio** | Pick a question, click the microphone, and speak a natural Telugu-English code-mixed answer (*"Bagging lo bootstrap samples teesukoni parallel models train chesi variance taggistamu."*). Show `saaras:v4` transcript, review/edit, click **Submit Answer**, highlight the deterministic weighted rubric score, and click **Listen to Feedback**. |
| **3:45 – 4:30** | **Analytics** | Switch straight to **Analytics** (no reload!) to show the live-synced Chart.js score trend, module completion bars, strong vs. weak topics, and persisted history table. Mention Render Persistent Disk readiness & 97 passing tests. |

**Demo Contingency Tip:** Keep one PDF already analyzed and its roadmap saved in the database so you can demo both the full live flow and recover smoothly if venue Wi-Fi slows down Sarvam API calls.
