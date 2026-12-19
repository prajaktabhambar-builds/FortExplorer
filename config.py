"""FORT EXPLORER - Application Configuration."""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
UPLOADS_DIR = BASE_DIR / "assets" / "images" / "uploads"

try:
    from dotenv import load_dotenv
    load_dotenv(BASE_DIR / ".env")
except ImportError:
    pass


class Config:
    APP_NAME = "FORT EXPLORER"
    APP_TAGLINE = "Discover History. Explore Heritage. Create Memories."
    APP_VERSION = "2.0.0"

    SECRET_KEY = os.environ.get("SECRET_KEY", "fort-explorer-sahyadri-heritage-secret-key-change-in-prod")
    DATABASE_PATH = os.environ.get("DATABASE_PATH", str(DATA_DIR / "fort_explorer.db"))
    SQL_DUMP_PATH = os.environ.get("SQL_DUMP_PATH", str(BASE_DIR / "database_production_dump.sql"))
    UPLOADS_DIR = str(UPLOADS_DIR)
    MAX_CONTENT_LENGTH = 10 * 1024 * 1024  # 10 MB

    # Session security
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    PERMANENT_SESSION_LIFETIME = 86400 * 7  # 7 days

    # Optional Gemini API key for AI Heritage Assistant fallback
    GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")

    # Timezone
    TIMEZONE = "Asia/Kolkata"
