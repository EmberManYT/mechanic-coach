"""Saved mechanic profiles: one SQLite row per finished tuning session.

Every function returns an explicit value on failure (None or an empty list) and never raises, so a locked or
unwritable database cannot break a conversation.
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_PATH = Path(__file__).resolve().parents[1] / "data" / "profiles.db"

_SCHEMA = """CREATE TABLE IF NOT EXISTS profiles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    mechanic TEXT NOT NULL,
    settings TEXT NOT NULL,
    proposed TEXT NOT NULL,
    observed TEXT,
    diagnosis TEXT,
    feedback TEXT,
    summary TEXT NOT NULL)"""


def _path() -> str:
    return os.getenv("MECHANIC_COACH_DB") or str(DEFAULT_PATH)


def _connect():
    connection = sqlite3.connect(_path(), timeout=2.0)
    connection.execute(_SCHEMA)
    return connection


def save(mechanic, settings, proposed, observed, diagnosis, feedback, summary) -> int | None:
    """The new profile's id, or None when it could not be saved."""
    try:
        with _connect() as db:
            cursor = db.execute(
                "INSERT INTO profiles (created_at, mechanic, settings, proposed, observed, diagnosis, feedback, summary) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (datetime.now(timezone.utc).strftime("%Y-%m-%d"), mechanic, json.dumps(settings), json.dumps(proposed),
                 json.dumps(observed), diagnosis, feedback, summary))
            return cursor.lastrowid
    except (sqlite3.Error, OSError, TypeError, ValueError) as error:
        print(f"[mechanic-coach] could not save profile ({type(error).__name__}); continuing", file=sys.stderr, flush=True)
        return None


def recent(limit=5, mechanic=None) -> list[dict]:
    """Newest first; an empty list when there is nothing saved or the database cannot be read."""
    try:
        with _connect() as db:
            query = "SELECT id, created_at, mechanic, diagnosis, summary FROM profiles"
            args = ()
            if mechanic:
                query += " WHERE mechanic = ?"
                args = (mechanic,)
            rows = db.execute(query + " ORDER BY id DESC LIMIT ?", (*args, limit)).fetchall()
    except (sqlite3.Error, OSError) as error:
        print(f"[mechanic-coach] could not read profiles ({type(error).__name__})", file=sys.stderr, flush=True)
        return []
    return [{"id": r[0], "date": r[1], "mechanic": r[2], "diagnosis": r[3], "summary": r[4]} for r in rows]
