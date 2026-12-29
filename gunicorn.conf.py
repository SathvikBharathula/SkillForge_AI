"""Gunicorn configuration tuned for Render + SQLite persistent storage.

Uses a single worker process with threads to avoid SQLite multi-process write
lock contention while keeping concurrent I/O (including Sarvam AI requests)
responsive for a small hackathon deployment.
"""

from __future__ import annotations

import os

bind = f"0.0.0.0:{os.environ.get('PORT', '5000')}"
worker_class = "gthread"
workers = int(os.environ.get("WEB_CONCURRENCY", "1"))
threads = int(os.environ.get("GUNICORN_THREADS", "4"))
timeout = int(os.environ.get("GUNICORN_TIMEOUT", "120"))
graceful_timeout = 30
keepalive = 5

# Send logs directly to stdout/stderr for Render log streaming.
accesslog = "-"
errorlog = "-"
loglevel = os.environ.get("GUNICORN_LOG_LEVEL", "info")
capture_output = True

# Avoid sharing SQLite connections across forked workers.
preload_app = False
