"""Shared Flask extensions initialized in the application factory."""

from __future__ import annotations

from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()
