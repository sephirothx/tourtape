"""Single values that are kept in the database, such as the chosen library."""

import json
import sqlite3
from typing import Any

from tourtape.redaction import learn


def get(conn: sqlite3.Connection, key: str, default: Any = None) -> Any:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", [key]).fetchone()
    return json.loads(row["value"]) if row else default


def put(conn: sqlite3.Connection, key: str, value: Any) -> None:
    learn(key, value)
    conn.execute("REPLACE INTO settings (key, value) VALUES (?, ?)", [key, json.dumps(value)])


def learn_secrets(conn: sqlite3.Connection) -> None:
    """Has the logs leave out the keys and tokens that were saved before this start."""
    for row in conn.execute("SELECT key, value FROM settings"):
        learn(row["key"], json.loads(row["value"]))


def remove(conn: sqlite3.Connection, key: str) -> None:
    conn.execute("DELETE FROM settings WHERE key = ?", [key])
