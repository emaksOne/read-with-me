"""SQLite repository. The only module that touches the database."""

import sqlite3
import threading
from dataclasses import dataclass
from enum import Enum, auto
from pathlib import Path
from typing import Any, Literal, cast

from read_with_me.config import Model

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
    """
    CREATE TABLE chats (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        book_id INTEGER NOT NULL REFERENCES books(id) ON DELETE CASCADE,
        title TEXT NOT NULL,
        model TEXT NOT NULL,
        session_id TEXT,
        created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
    );
    CREATE INDEX chats_book_id ON chats (book_id);
    """,
    """
    CREATE TABLE messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        chat_id INTEGER NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
        role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
        content TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('complete', 'stopped', 'error')),
        error_kind TEXT,
        created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
    );
    CREATE INDEX messages_chat_id ON messages (chat_id);
    """,
)
SCHEMA_VERSION = len(_MIGRATIONS)


class PageOutOfRangeError(ValueError):
    """A page number outside the book; the message is fit to show the reader."""


class ChatNotInBookError(ValueError):
    """A chat id that is not one of the book's chats; the message is fit to show the reader."""


class Unset(Enum):
    """Marks an argument that was not given, where None is a meaningful value."""

    UNSET = auto()


UNSET = Unset.UNSET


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


@dataclass(frozen=True)
class Chat:
    id: int
    book_id: int
    title: str
    model: Model
    # The provider's conversation to resume, once the chat has had a reply.
    session_id: str | None
    created_at: str


_CHAT_COLUMNS = "id, book_id, title, model, session_id, created_at"


def _row_to_chat(row: Any) -> Chat:
    id_, book_id, title, model, session_id, created_at = row
    return Chat(
        id=id_,
        book_id=book_id,
        title=title,
        model=cast(Model, model),
        session_id=session_id,
        created_at=created_at,
    )


Role = Literal["user", "assistant"]
MessageStatus = Literal["complete", "stopped", "error"]


@dataclass(frozen=True)
class Message:
    id: int
    chat_id: int
    role: Role
    content: str
    status: MessageStatus
    error_kind: str | None
    created_at: str


_MESSAGE_COLUMNS = "id, chat_id, role, content, status, error_kind, created_at"


def _row_to_message(row: Any) -> Message:
    id_, chat_id, role, content, status, error_kind, created_at = row
    return Message(
        id=id_,
        chat_id=chat_id,
        role=cast(Role, role),
        content=content,
        status=cast(MessageStatus, status),
        error_kind=error_kind,
        created_at=created_at,
    )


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

    def update_book(
        self,
        book_id: int,
        *,
        last_page: int | None = None,
        active_chat_id: int | None | Unset = UNSET,
    ) -> Book | None:
        """Changes the given fields, all or none. Returns the updated book, or None if
        there is no such book. Pass active_chat_id=None to clear the active chat.

        Raises PageOutOfRangeError if the book has no such page, and
        ChatNotInBookError if the chat is not one of the book's.
        """
        with self._lock, self._conn:
            book = self._select_book(book_id)
            if book is None:
                return None
            if last_page is not None:
                if not 1 <= last_page <= book.page_count:
                    raise PageOutOfRangeError(
                        f"Page {last_page} is not in this book (pages 1–{book.page_count})."
                    )
                self._conn.execute(
                    "UPDATE books SET last_page = ? WHERE id = ?", (last_page, book_id)
                )
            if not isinstance(active_chat_id, Unset):
                if active_chat_id is not None:
                    chat = self._select_chat(active_chat_id)
                    if chat is None or chat.book_id != book_id:
                        raise ChatNotInBookError("That chat does not belong to this book.")
                self._conn.execute(
                    "UPDATE books SET active_chat_id = ? WHERE id = ?", (active_chat_id, book_id)
                )
            return self._select_book(book_id)

    def delete_book(self, book_id: int) -> bool:
        """Deletes the book; foreign keys cascade to everything that belongs to it.

        Returns False if there was no such book.
        """
        with self._lock, self._conn:
            cursor = self._conn.execute("DELETE FROM books WHERE id = ?", (book_id,))
        return cursor.rowcount > 0

    def add_chat(self, book_id: int, *, title: str, model: Model) -> Chat | None:
        """Returns the new chat, or None if there is no such book."""
        with self._lock, self._conn:
            if self._select_book(book_id) is None:
                return None
            cursor = self._conn.execute(
                "INSERT INTO chats (book_id, title, model) VALUES (?, ?, ?)",
                (book_id, title, model),
            )
            chat = self._select_chat(cursor.lastrowid)
        assert chat is not None
        return chat

    def get_chat(self, chat_id: int) -> Chat | None:
        with self._lock:
            return self._select_chat(chat_id)

    def _select_chat(self, chat_id: int | None) -> Chat | None:
        row = self._conn.execute(
            f"SELECT {_CHAT_COLUMNS} FROM chats WHERE id = ?", (chat_id,)
        ).fetchone()
        return None if row is None else _row_to_chat(row)

    def list_chats(self, book_id: int) -> list[Chat] | None:
        """The book's chats, oldest first, or None if there is no such book."""
        with self._lock:
            if self._select_book(book_id) is None:
                return None
            rows = self._conn.execute(
                f"SELECT {_CHAT_COLUMNS} FROM chats WHERE book_id = ? ORDER BY id", (book_id,)
            ).fetchall()
        return [_row_to_chat(row) for row in rows]

    def update_chat(
        self, chat_id: int, *, title: str | None = None, model: Model | None = None
    ) -> Chat | None:
        """Changes the given fields. Returns the updated chat, or None if there is no such chat."""
        with self._lock, self._conn:
            if title is not None:
                self._conn.execute("UPDATE chats SET title = ? WHERE id = ?", (title, chat_id))
            if model is not None:
                self._conn.execute("UPDATE chats SET model = ? WHERE id = ?", (model, chat_id))
            return self._select_chat(chat_id)

    def delete_chat(self, chat_id: int) -> bool:
        """Deletes the chat (no longer any book's active chat); foreign keys cascade
        to everything that belongs to it. Returns False if there was no such chat.
        """
        with self._lock, self._conn:
            # books.active_chat_id predates the chats table, so it has no foreign key.
            self._conn.execute(
                "UPDATE books SET active_chat_id = NULL WHERE active_chat_id = ?", (chat_id,)
            )
            cursor = self._conn.execute("DELETE FROM chats WHERE id = ?", (chat_id,))
        return cursor.rowcount > 0

    def set_chat_session(self, chat_id: int, session_id: str) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "UPDATE chats SET session_id = ? WHERE id = ?", (session_id, chat_id)
            )

    def add_user_message(
        self, chat_id: int, content: str, *, rename: tuple[str, str] | None = None
    ) -> Message | None:
        """Adds the reader's message. Returns it, or None if there is no such chat.

        rename=(old, new): if this is the chat's first user message and the chat is
        still titled old, it is retitled new.
        """
        with self._lock, self._conn:
            if self._select_chat(chat_id) is None:
                return None
            if rename is not None:
                old, new = rename
                self._conn.execute(
                    "UPDATE chats SET title = ? WHERE id = ? AND title = ? AND NOT EXISTS "
                    "(SELECT 1 FROM messages WHERE chat_id = ? AND role = 'user')",
                    (new, chat_id, old, chat_id),
                )
            message = self._insert_message(chat_id, "user", content, "complete", None)
        return message

    def add_assistant_message(
        self,
        chat_id: int,
        content: str,
        *,
        status: MessageStatus,
        error_kind: str | None = None,
    ) -> Message | None:
        """Adds a reply. Returns it, or None if the chat was deleted meanwhile."""
        with self._lock, self._conn:
            if self._select_chat(chat_id) is None:
                return None
            message = self._insert_message(chat_id, "assistant", content, status, error_kind)
        return message

    def _insert_message(
        self,
        chat_id: int,
        role: Role,
        content: str,
        status: MessageStatus,
        error_kind: str | None,
    ) -> Message:
        cursor = self._conn.execute(
            "INSERT INTO messages (chat_id, role, content, status, error_kind) "
            "VALUES (?, ?, ?, ?, ?)",
            (chat_id, role, content, status, error_kind),
        )
        row = self._conn.execute(
            f"SELECT {_MESSAGE_COLUMNS} FROM messages WHERE id = ?", (cursor.lastrowid,)
        ).fetchone()
        return _row_to_message(row)

    def list_messages(self, chat_id: int) -> list[Message] | None:
        """The chat's messages, oldest first, or None if there is no such chat."""
        with self._lock:
            if self._select_chat(chat_id) is None:
                return None
            rows = self._conn.execute(
                f"SELECT {_MESSAGE_COLUMNS} FROM messages WHERE chat_id = ? ORDER BY id",
                (chat_id,),
            ).fetchall()
        return [_row_to_message(row) for row in rows]

    def close(self) -> None:
        self._conn.close()
