# SkillForge AI

**Learn. Practice. Prove your skills.**

SkillForge AI is a multilingual learning and interview preparation platform designed to help learners upload study materials, follow personalized roadmaps, practice adaptive technical and voice interviews, and track readiness over time.

> **Current Stage:** Phase 1 — Project Foundation and Architecture. AI integrations (Sarvam AI), PDF parsing, adaptive questioning, and voice processing are intentionally deferred to later phases.

---

## Technology Stack

- **Backend:** Python 3.13, Flask (application factory + blueprints)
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
            auth_routes.py      # /api/register, /api/login, /api/logout, /api/me
            dashboard_routes.py # /api/dashboard (protected placeholder metrics)
            health_routes.py    # /api/health
        services/
            __init__.py         # Reserved service layer for future AI modules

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
| `SARVAM_API_KEY` | Reserved for Phase 2 AI integrations (not used yet) | Unset |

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
