"""Production WSGI entry point for Gunicorn / Render deployment."""

from __future__ import annotations

import os

from backend import create_app

app = create_app(os.environ.get("FLASK_ENV", "production"))
