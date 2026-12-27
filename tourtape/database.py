"""The SQLite database and its migrations."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


class Database:
    def __init__(self, path: Path, migrations_dir: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch(mode=0o600)  # It holds tokens. SQLite gives its other files the same mode.
        self._migrate(migrations_dir)

    @contextmanager
    def read(self) -> Iterator[sqlite3.Connection]:
        with self._transaction("BEGIN") as conn:
            yield conn

    @contextmanager
    def write(self) -> Iterator[sqlite3.Connection]:
        """Everything in the block is saved together, or not at all if it raises."""
        with self._transaction("BEGIN IMMEDIATE") as conn:
            yield conn

    @contextmanager
    def _transaction(self, begin: str) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute(begin)
            yield conn
            conn.execute("COMMIT")
        finally:
            conn.close()  # Rolls back what was not committed.

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=10, autocommit=True)
        conn.row_factory = sqlite3.Row
        return conn

    def _migrate(self, folder: Path) -> None:
        """Runs each migration that this database hasn't had yet, in the order of their names.

        The names of those that ran are recorded, not a version number, so branches can each
        add one. Foreign keys are off meanwhile: a migration may have to replace a table, and
        dropping the old one must not delete the rows that refer to it.
        """
        conn = self._connect()
        try:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute("PRAGMA foreign_keys = OFF")
            conn.execute("CREATE TABLE IF NOT EXISTS migrations (name TEXT PRIMARY KEY) STRICT")
            done = {row["name"] for row in conn.execute("SELECT name FROM migrations")}
            for file in sorted(folder.glob("*.sql")):
                if file.stem in done:
                    continue
                conn.executescript("BEGIN IMMEDIATE;\n" + file.read_text(encoding="utf-8"))
                if conn.execute("PRAGMA foreign_key_check").fetchone():
                    raise RuntimeError(f"Migration {file.stem} leaves rows that refer to nothing")
                conn.execute("INSERT INTO migrations VALUES (?)", [file.stem])
                conn.execute("COMMIT")
        finally:
            conn.close()
