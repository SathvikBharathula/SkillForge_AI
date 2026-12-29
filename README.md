# SkillForge AI

**Learn. Practice. Prove your skills.**

SkillForge AI is a multilingual learning and interview preparation platform designed to help learners upload study materials, follow personalized roadmaps, practice adaptive technical and voice interviews, and track readiness over time.

> **Current Stage:** Phase 4 — Voice-First Multilingual Experience (`LISTEN → SPEAK → UNDERSTAND → EVALUATE → RESPOND`). Built on top of Phase 1 (Foundation), Phase 2 (Sarvam AI), and Phase 3 (Learning Engine).

---

## Technology Stack

- **Backend:** Python 3.13, Flask (application factory + blueprints)
- **AI Infrastructure:** Sarvam AI official Python SDK (`sarvamai`) — `sarvam-105b` (V2 Chat Completions), `saaras:v4` (STT), `bulbul:v4-flash` (TTS)
- **Database:** SQLite with Flask-SQLAlchemy
- **Authentication:** Secure session cookies (`HttpOnly`, `SameSite=Lax`) and Werkzeug password hashing
- **Frontend:** HTML5, CSS3, Vanilla JavaScript (Fetch API)
- **Testing:** pytest (using an isolated in-memory SQLite database)
- **Version Control:** Git

---

## Project Structure

```text
SkillForge-AI/
    app.py                      # Application entry point
    config.py                   # Environment-based configuration classes
    requirements.txt            # Python dependencies
    .env.example                # Environment variable template
    .gitignore                  # Git ignore rules
    README.md                   # Project documentation

    backend/
        __init__.py             # Flask application factory (create_app)
        extensions.py           # Shared SQLAlchemy extension instance
        models/
            __init__.py         # Model exports
            user.py             # User model with password hashing
            learning.py         # Architectural blueprint for Phase 2+ models
        routes/
            __init__.py         # Blueprint registration & page routes
            ai_routes.py        # /api/ai/* authenticated Sarvam AI endpoints
            auth_routes.py      # /api/register, /api/login, /api/logout, /api/me
            dashboard_routes.py # /api/dashboard (protected placeholder metrics)
            health_routes.py    # /api/health
        services/
            __init__.py         # Public service layer exports
            sarvam_client.py    # Reusable SarvamAI SDK client & safe error mapping
            prompt_service.py   # Prompt templates & multilingual evaluation rubric
            llm_service.py      # sarvam-105b V2 explanations, questions, evaluation, feedback
            speech_service.py   # saaras:v4 speech-to-text with codemix preservation
            tts_service.py      # bulbul:v4-flash text-to-speech with speaker validation

    frontend/
        templates/
            base.html           # Shared base layout
            index.html          # Landing page
            login.html          # Sign-in page
            register.html       # Registration page
            dashboard.html      # Authenticated learner dashboard
        static/
            css/
                style.css       # Deep navy & teal SaaS design system
            js/
                main.js         # Fetch API client & UI interactions

    database/                   # Local SQLite database directory (git-ignored DB files)
    uploads/                    # Safe upload staging directory (git-ignored contents)

    tests/
        __init__.py
        test_app.py             # App factory, DB init, hashing, security & error tests
        test_routes.py          # API endpoints, auth flows & page route tests
```

---

## Setup & Installation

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

Copy `.env.example` to `.env` and update `SECRET_KEY` with a strong random value:

```powershell
Copy-Item .env.example .env
```

Generate a secure key:

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

| Variable | Description | Default |
| --- | --- | --- |
| `FLASK_ENV` | Active config (`development`, `testing`, `production`) | `development` |
| `FLASK_DEBUG` | Enable debug reloader (`true` / `false`) | `true` |
| `FLASK_HOST` | Host interface to bind | `127.0.0.1` |
| `FLASK_PORT` | Port to serve the application | `5000` |
| `SECRET_KEY` | Flask session signing key (**required in production**) | Dev fallback |
| `DATABASE_URL` | Optional custom SQLAlchemy database URI | `sqlite:///.../database/skillforge.db` |
| `MAX_CONTENT_LENGTH_MB` | Maximum upload payload size in MB | `16` |
| `SARVAM_API_KEY` | Sarvam AI subscription key (server-side only; never commit) | Unset |
| `SARVAM_CHAT_MODEL` | Chat completions model ID | `sarvam-105b` |
| `SARVAM_STT_MODEL` | Speech-to-text model ID | `saaras:v4` |
| `SARVAM_TTS_MODEL` | Text-to-speech model ID | `bulbul:v4-flash` |
| `SARVAM_TTS_SPEAKER` | Default Bulbul v4 Flash persona voice ID (e.g., `kavitha_te_conversation`) | Unset |
| `SARVAM_API_BASE_URL` | Sarvam AI REST base URL | `https://api.sarvam.ai` |

### Sarvam AI Setup (Phase 2)

1. Sign in to the [Sarvam AI Dashboard](https://dashboard.sarvam.ai/) and create an API subscription key.
2. Copy `.env.example` to `.env` (`.env` is git-ignored) and set `SARVAM_API_KEY=<your-key>`.
3. Optionally set `SARVAM_TTS_SPEAKER` to a valid Bulbul v4 Flash persona voice ID (format `<name>_<language>_<style>`, such as `kavitha_te_conversation` for Telugu or `simran_en_customer` for English).
4. Start Flask (`python app.py`). Missing `SARVAM_API_KEY` will **not** prevent startup; AI endpoints return HTTP `503` with a safe configuration message until the key is added.

### Phase 4: Voice Studio & Multilingual Experience

- **Workflow:** `LISTEN → SPEAK → UNDERSTAND → EVALUATE → RESPOND`
  1. Select a learning topic and practice question inside **Voice Studio**.
  2. Click the microphone button to grant permission and record via the browser `MediaRecorder` API (supports dynamic MIME detection for `.webm`, `.ogg`, `.mp4`, and `.wav`).
  3. Audio is uploaded via `multipart/form-data` (field `audio`) to `POST /api/ai/transcribe` (`saaras:v4`, `mode="codemix"`).
  4. Review and edit the transcript (natural Telugu-English code-mixed answers are supported and evaluated on technical understanding, not grammar/accent).
  5. Submit via `POST /api/learning/topics/<id>/evaluate` to save results with the deterministic weighted rubric.
  6. Click **Listen to Feedback** or **Listen to Explanation** to synthesize audio via `POST /api/ai/speak` (`bulbul:v4-flash`) with Play, Pause, Stop, and Replay controls.
- **Speaker & Language Configuration:** Only SDK-verified languages and Bulbul v4 Flash persona IDs are exposed in `/api/ai/status` and the Voice Studio UI. Set `SARVAM_TTS_SPEAKER` in `.env` (for example `aparna_en_edtech` for `en-IN`, `kavitha_te_conversation` for `te-IN`, or `ishita_hi_edtech` for `hi-IN`) or pick a verified persona directly in Voice Studio.
- **Browser Compatibility:** Requires a modern browser supporting `navigator.mediaDevices.getUserMedia` and `MediaRecorder` over `localhost` or HTTPS (Chrome, Edge, Firefox, Safari). Microphone tracks stop immediately after recording, and Blob URLs are revoked automatically when replaced or on page unload.
- **Test Status:** Automated pytest suites (`tests/test_ai.py`, `tests/test_learning.py`, `tests/test_voice.py`) mock all external Sarvam calls so zero API credits are consumed during CI. Live microphone recording requires browser interaction on the user's device.

### Phase 2 Verification Status

- **Implemented & mocked-tested:** Sarvam client wrapper, V2 chat explanations/questions/evaluation/feedback (`sarvam-105b`), Saaras v4 STT (`saaras:v4`, `mode="codemix"`), Bulbul v4 Flash TTS (`bulbul:v4-flash`), authenticated `/api/ai/*` endpoints, and the dashboard AI Playground UI.
- **Not tested against live Sarvam credits:** Automated pytest tests mock all external SDK calls. Run a live smoke test only after configuring your real `SARVAM_API_KEY` in `.env`.
- **Not yet implemented (Phase 3+):** PDF/document ingestion pipelines, persistent learning roadmaps, voice recording UI, and live analytics engine.

---

## Running the Application

```bash
python app.py
```

The application starts at `http://127.0.0.1:5000/`.

- Landing Page: `http://127.0.0.1:5000/`
- Register: `http://127.0.0.1:5000/register`
- Sign In: `http://127.0.0.1:5000/login`
- Dashboard: `http://127.0.0.1:5000/dashboard` (redirects to `/login` when signed out)

---

## Running Tests

The test suite uses an isolated in-memory SQLite database (`sqlite:///:memory:`) and never touches `database/skillforge.db`.

```bash
pytest -v
```

---

## Available Endpoints

### Page Routes

| Method | Path | Auth | Description |
| --- | --- | --- | --- |
| `GET` | `/` | Public | Landing page |
| `GET` | `/login` | Public | Login screen (redirects to `/dashboard` if signed in) |
| `GET` | `/register` | Public | Registration screen (redirects to `/dashboard` if signed in) |
| `GET` | `/dashboard` | Session | Learner dashboard (redirects to `/login` if signed out) |

### API Routes

| Method | Path | Auth | Description |
| --- | --- | --- | --- |
| `GET` | `/api/health` | Public | Backend health check |
| `POST` | `/api/register` | Public | Register user with validation & password hashing |
| `POST` | `/api/login` | Public | Authenticate user and create session cookie |
| `POST` | `/api/logout` | Session / Public | Clear current user session |
| `GET` | `/api/me` | Session | Return authenticated user profile (no `password_hash`) |
| `GET` | `/api/dashboard` | Session | Return structured placeholder dashboard metrics |
| `GET` | `/api/ai/status` | Session | Return Sarvam AI configuration status and model IDs (never the API key) |
| `POST` | `/api/ai/explain` | Session | Generate structured topic explanation via `sarvam-105b` (V2) |
| `POST` | `/api/ai/questions` | Session | Generate structured technical questions via `sarvam-105b` (V2) |
| `POST` | `/api/ai/evaluate` | Session | Evaluate answer (supports Telugu-English code-mix) with weighted rubric |
| `POST` | `/api/ai/transcribe` | Session | Transcribe uploaded audio (`multipart/form-data`, field `audio`) via `saaras:v4` |
| `POST` | `/api/ai/speak` | Session | Synthesize playable audio via `bulbul:v4-flash` |

#### Example Health Response

```json
{
    "status": "success",
    "message": "SkillForge AI backend is running"
}
```

---

## Architectural Notes

- **Application Factory (`create_app`):** Keeps configuration, database initialization, and testing completely isolated.
- **Blueprint Modularity:** Health, authentication, dashboard, and page routes are separated cleanly for maintainability.
- **Future Domain Readiness:** `backend/models/learning.py` documents the planned `LearningMaterial`, `LearningModule`, `Assessment`, `AssessmentResult`, and `LearningProgress` schemas without polluting the Phase 1 database.
- **Security Hygiene:** No secrets or API keys exist in frontend code, passwords are stored exclusively as salted hashes via Werkzeug, sessions use `HttpOnly` + `SameSite=Lax` cookies, and API errors return clean JSON without stack traces.
