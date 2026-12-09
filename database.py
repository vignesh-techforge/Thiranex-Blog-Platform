"""SQLite helpers (Python's built-in sqlite3). Every query uses ? placeholders (parameterized)."""
import sqlite3
from pathlib import Path

from flask import current_app, g

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"


def connect(db_path):
    """Open a SQLite connection that returns rows as dict-like objects and enforces foreign keys."""
    conn = sqlite3.connect(db_path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def get_db():
    """One connection per request, stored on flask.g."""
    if "db" not in g:
        g.db = connect(current_app.config["DATABASE_PATH"])
    return g.db


def close_db(exception=None):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def init_app(app):
    app.teardown_appcontext(close_db)


def query_all(sql, params=()):
    """SELECT many rows -> list of dicts."""
    return [dict(row) for row in get_db().execute(sql, params).fetchall()]


def query_one(sql, params=()):
    """SELECT one row -> dict or None."""
    row = get_db().execute(sql, params).fetchone()
    return dict(row) if row else None


def execute(sql, params=(), return_rowcount=False):
    """INSERT / UPDATE / DELETE with commit.

    Returns the new row id, or the affected row count if return_rowcount=True.
    """
    conn = get_db()
    try:
        cursor = conn.execute(sql, params)
        conn.commit()
        return cursor.rowcount if return_rowcount else cursor.lastrowid
    except sqlite3.Error:
        conn.rollback()
        raise


def init_db(db_path):
    """Create the database file and all tables from schema.sql (safe to run many times)."""
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = connect(db_path)
    try:
        conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        conn.commit()
    finally:
        conn.close()


def list_tables(db_path):
    conn = connect(db_path)
    try:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ).fetchall()
        return [row["name"] for row in rows]
    finally:
        conn.close()
