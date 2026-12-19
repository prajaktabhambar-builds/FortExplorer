"""SQLite database connection management for Fort Explorer."""

import os
import shutil
import sqlite3
from pathlib import Path
from flask import current_app, g


def _configure_conn(conn: sqlite3.Connection) -> sqlite3.Connection:
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = OFF;")
    try:
        if not os.environ.get("VERCEL"):
            conn.execute("PRAGMA journal_mode = WAL;")
    except sqlite3.OperationalError:
        pass
    return conn


def get_db() -> sqlite3.Connection:
    """Get request-scoped SQLite connection."""
    if "db" not in g:
        db_path = current_app.config["DATABASE_PATH"]
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        g.db = _configure_conn(sqlite3.connect(db_path, detect_types=sqlite3.PARSE_DECLTYPES))
    return g.db


def close_db(e=None) -> None:
    db = g.pop("db", None)
    if db is not None:
        db.close()


def query_all(sql: str, params=()) -> list[dict]:
    cur = get_db().execute(sql, params)
    return [dict(row) for row in cur.fetchall()]


def query_one(sql: str, params=()) -> dict | None:
    cur = get_db().execute(sql, params)
    row = cur.fetchone()
    return dict(row) if row is not None else None


def execute_db(sql: str, params=()) -> int:
    db = get_db()
    cur = db.execute(sql, params)
    db.commit()
    return cur.lastrowid


def ensure_database(db_path: str, dump_path: str, seed_db_path: str | None = None) -> None:
    """Initialize SQLite DB: on Vercel copy bundled seed DB into writable /tmp; locally seed from SQL dump."""
    if seed_db_path and os.path.abspath(db_path) != os.path.abspath(seed_db_path):
        if (not os.path.exists(db_path) or os.path.getsize(db_path) == 0) and os.path.exists(seed_db_path):
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(seed_db_path, db_path)
            return

    needs_seed = not os.path.exists(db_path) or os.path.getsize(db_path) == 0
    if not needs_seed:
        try:
            conn = sqlite3.connect(db_path)
            count = conn.execute(
                "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='forts'"
            ).fetchone()[0]
            if count == 0:
                needs_seed = True
            else:
                fort_rows = conn.execute("SELECT COUNT(*) FROM forts").fetchone()[0]
                if fort_rows == 0:
                    needs_seed = True
            conn.close()
        except sqlite3.Error:
            needs_seed = True

    if needs_seed and os.path.exists(dump_path):
        from fortexplorer.migrate_sql import migrate_mysql_dump_to_sqlite
        migrate_mysql_dump_to_sqlite(dump_path, db_path)
