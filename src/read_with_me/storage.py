"""SQLite repository. The only module that touches the database."""

import sqlite3
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DATABASE_FILENAME = "read_with_me.sqlite3"

# Each entry migrates the schema from version N to N+1 (index N). Append only.
_MIGRATIONS: tuple[str, ...] = (
    "",  # 0 -> 1: empty database created by the walking skeleton
    """
    CREATE TABLE books (
        -- AUTOINCREMENT: ids are never reused, so a new book never meets a deleted one's directory.
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL,
        filename TEXT NOT NULL,
        page_count INTEGER NOT NULL,
        has_text_layer INTEGER NOT NULL,
        last_page INTEGER NOT NULL DEFAULT 1,
        active_chat_id INTEGER,
        created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
    );
    """,
)
SCHEMA_VERSION = len(_MIGRATIONS)


class PageOutOfRangeError(ValueError):
    """A page number outside the book; the message is fit to show the reader."""


@dataclass(frozen=True)
class Book:
    id: int
    title: str
    filename: str
    page_count: int
    has_text_layer: bool
    last_page: int
    active_chat_id: int | None
    created_at: str


_BOOK_COLUMNS = (
    "id, title, filename, page_count, has_text_layer, last_page, active_chat_id, created_at"
)


def _row_to_book(row: Any) -> Book:
    id_, title, filename, page_count, has_text_layer, last_page, active_chat_id, created_at = row
    return Book(
        id=id_,
        title=title,
        filename=filename,
        page_count=page_count,
        has_text_layer=bool(has_text_layer),
        last_page=last_page,
        active_chat_id=active_chat_id,
        created_at=created_at,
    )


class Storage:
    def __init__(self, data_dir: Path) -> None:
        data_dir.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(data_dir / DATABASE_FILENAME, check_same_thread=False)
        # Sync routes run in a thread pool; serialize access to the one connection.
        self._lock = threading.Lock()
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._migrate()

    def _migrate(self) -> None:
        (version,) = self._conn.execute("PRAGMA user_version").fetchone()
        for step in range(version, SCHEMA_VERSION):
            with self._conn:
                if _MIGRATIONS[step].strip():
                    self._conn.executescript(_MIGRATIONS[step])
                self._conn.execute(f"PRAGMA user_version = {step + 1}")

    def add_book(
        self, *, title: str, filename: str, page_count: int, has_text_layer: bool
    ) -> Book:
        with self._lock, self._conn:
            cursor = self._conn.execute(
                "INSERT INTO books (title, filename, page_count, has_text_layer) "
                "VALUES (?, ?, ?, ?)",
                (title, filename, page_count, int(has_text_layer)),
            )
            book = self._select_book(cursor.lastrowid)
        assert book is not None
        return book

    def get_book(self, book_id: int) -> Book | None:
        with self._lock:
            return self._select_book(book_id)

    def _select_book(self, book_id: int | None) -> Book | None:
        row = self._conn.execute(
            f"SELECT {_BOOK_COLUMNS} FROM books WHERE id = ?", (book_id,)
        ).fetchone()
        return None if row is None else _row_to_book(row)

    def list_books(self) -> list[Book]:
        with self._lock:
            rows = self._conn.execute(
                f"SELECT {_BOOK_COLUMNS} FROM books ORDER BY title COLLATE NOCASE, id"
            ).fetchall()
        return [_row_to_book(row) for row in rows]

    def set_last_page(self, book_id: int, last_page: int) -> Book | None:
        """Returns the updated book, or None if there is no such book.

        Raises PageOutOfRangeError if the book has no such page.
        """
        with self._lock, self._conn:
            book = self._select_book(book_id)
            if book is None:
                return None
            if not 1 <= last_page <= book.page_count:
                raise PageOutOfRangeError(
                    f"Page {last_page} is not in this book (pages 1–{book.page_count})."
                )
            self._conn.execute("UPDATE books SET last_page = ? WHERE id = ?", (last_page, book_id))
            return self._select_book(book_id)

    def delete_book(self, book_id: int) -> bool:
        """Deletes the book; foreign keys cascade to everything that belongs to it.

        Returns False if there was no such book.
        """
        with self._lock, self._conn:
            cursor = self._conn.execute("DELETE FROM books WHERE id = ?", (book_id,))
        return cursor.rowcount > 0

    def close(self) -> None:
        self._conn.close()
