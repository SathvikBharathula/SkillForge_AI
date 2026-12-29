"""Application entry point for SkillForge AI."""

from __future__ import annotations

import os

from pathlib import Path

from backend import create_app

BASE_DIR = Path(__file__).resolve().parent
app = create_app()


if __name__ == "__main__":
    host = os.environ.get("FLASK_HOST", "127.0.0.1")
    port = int(os.environ.get("FLASK_PORT", "5000"))
    debug = os.environ.get("FLASK_DEBUG", "true").lower() == "true"
    extra_files = [str(BASE_DIR / ".env")] if debug else None
    app.run(host=host, port=port, debug=debug, extra_files=extra_files)
