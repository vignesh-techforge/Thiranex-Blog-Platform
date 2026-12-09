"""Application configuration. Optional overrides are read from environment variables (.env)."""
import os
import secrets
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def env_bool(name, default=False):
    return os.environ.get(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


def resolve_path(value, default_name):
    """Turn a DATABASE_PATH value into an absolute path (relative paths start at the project folder)."""
    path = Path(value or default_name)
    return str(path if path.is_absolute() else BASE_DIR / path)


def load_secret_key():
    """Use SECRET_KEY from the environment, or create one once and keep it in .secret_key."""
    key = os.environ.get("SECRET_KEY", "").strip()
    if key:
        return key
    key_file = BASE_DIR / ".secret_key"
    try:
        if key_file.exists():
            saved = key_file.read_text(encoding="utf-8").strip()
            if saved:
                return saved
        key = secrets.token_hex(32)
        key_file.write_text(key, encoding="utf-8")
        return key
    except OSError:
        return secrets.token_hex(32)  # sessions reset on restart, but the app still works


class Config:
    SECRET_KEY = load_secret_key()

    # SQLite database file
    DATABASE_PATH = resolve_path(os.environ.get("DATABASE_PATH"), "blog_platform.db")

    # Image uploads
    UPLOAD_FOLDER = str(BASE_DIR / "static" / "uploads")
    ALLOWED_IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "webp"}
    MAX_CONTENT_LENGTH = 2 * 1024 * 1024  # 2 MB

    # Secure session cookies
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = env_bool("SESSION_COOKIE_SECURE", False)
    PERMANENT_SESSION_LIFETIME = timedelta(hours=8)

    # CSRF tokens stay valid as long as the session
    WTF_CSRF_TIME_LIMIT = None

    # Blog settings
    CATEGORIES = [
        "Technology", "Programming", "Education",
        "Lifestyle", "Travel", "Health", "Other",
    ]
    POSTS_PER_PAGE = 6


class TestConfig(Config):
    """Isolated configuration for automated tests: a separate throw-away database file."""
    TESTING = True
    SECRET_KEY = "test-secret-key"
    DATABASE_PATH = resolve_path(os.environ.get("TEST_DATABASE_PATH"), "blog_platform_test.db")
    WTF_CSRF_ENABLED = False
