"""SQLite repository. The only module that touches the database."""

import sqlite3
from pathlib import Path

DATABASE_FILENAME = "read_with_me.sqlite3"
SCHEMA_VERSION = 1


class Storage:
    def __init__(self, data_dir: Path) -> None:
        data_dir.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(data_dir / DATABASE_FILENAME, check_same_thread=False)
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._migrate()

    def _migrate(self) -> None:
        (version,) = self._conn.execute("PRAGMA user_version").fetchone()
        if version < SCHEMA_VERSION:
            # Tables arrive with the features that need them (books, chats, ...).
            self._conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            self._conn.commit()

    def close(self) -> None:
        self._conn.close()
