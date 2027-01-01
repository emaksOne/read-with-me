"""SQLite repository. The only module that touches the database."""

import json
import re
import sqlite3
import threading
from dataclasses import dataclass, replace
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
    """
    CREATE TABLE artifacts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        chat_id INTEGER NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
        -- NULL while pending in the chat's input; set when the message is sent.
        message_id INTEGER REFERENCES messages(id) ON DELETE CASCADE,
        kind TEXT NOT NULL CHECK (kind IN ('text', 'screenshot')),
        text TEXT,
        image_filename TEXT,
        page_number INTEGER NOT NULL,
        created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
    );
    CREATE INDEX artifacts_chat_id ON artifacts (chat_id);
    CREATE INDEX artifacts_message_id ON artifacts (message_id);
    """,
    """
    CREATE TABLE highlights (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        book_id INTEGER NOT NULL REFERENCES books(id) ON DELETE CASCADE,
        page_number INTEGER NOT NULL,
        -- JSON [[x, y, w, h], ...]: one box per line, as fractions of the page size.
        rects TEXT NOT NULL,
        text TEXT NOT NULL,
        color TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
    );
    CREATE INDEX highlights_book_id ON highlights (book_id);
    """,
    """
    CREATE TABLE bookmarks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        book_id INTEGER NOT NULL REFERENCES books(id) ON DELETE CASCADE,
        page_number INTEGER NOT NULL,
        name TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
        UNIQUE (book_id, page_number)
    );
    """,
    # A default bookmark is created by the app and cannot be renamed or deleted.
    "ALTER TABLE bookmarks ADD COLUMN is_default INTEGER NOT NULL DEFAULT 0;",
    # Whether the book has been checked for a table of contents (existing rows: not yet).
    "ALTER TABLE books ADD COLUMN toc_checked INTEGER NOT NULL DEFAULT 0;",
    # A thread is a child chat: a side conversation that branched off its parent after
    # the parent's message forked_after_message_id (NULL if the parent had none yet).
    """
    ALTER TABLE chats ADD COLUMN parent_chat_id INTEGER REFERENCES chats(id) ON DELETE CASCADE;
    ALTER TABLE chats ADD COLUMN forked_after_message_id INTEGER;
    CREATE INDEX chats_parent_chat_id ON chats (parent_chat_id);
    """,
    # chat_text artifacts quote an earlier chat message, so they have no page.
    """
    CREATE TABLE artifacts_new (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        chat_id INTEGER NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
        message_id INTEGER REFERENCES messages(id) ON DELETE CASCADE,
        kind TEXT NOT NULL CHECK (kind IN ('text', 'screenshot', 'chat_text')),
        text TEXT,
        image_filename TEXT,
        page_number INTEGER CHECK (page_number IS NOT NULL OR kind = 'chat_text'),
        created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
    );
    INSERT INTO artifacts_new SELECT id, chat_id, message_id, kind, text, image_filename,
        page_number, created_at FROM artifacts;
    DROP TABLE artifacts;
    ALTER TABLE artifacts_new RENAME TO artifacts;
    CREATE INDEX artifacts_chat_id ON artifacts (chat_id);
    CREATE INDEX artifacts_message_id ON artifacts (message_id);
    """,
)
SCHEMA_VERSION = len(_MIGRATIONS)


class PageOutOfRangeError(ValueError):
    """A page number outside the book; the message is fit to show the reader."""


def check_page(book: "Book", page: int) -> None:
    """Raises PageOutOfRangeError if the book has no such page."""
    if not 1 <= page <= book.page_count:
        raise PageOutOfRangeError(f"Page {page} is not in this book (pages 1–{book.page_count}).")


class ChatNotInBookError(ValueError):
    """A chat id that is not one of the book's chats; the message is fit to show the reader."""


class ReadElsewhereError(RuntimeError):
    """The book's last page is not the one the device knew: another one moved on since."""


class ThreadOfThreadError(ValueError):
    """Threads are one level deep; the message is fit to show the reader."""


class EmptyMessageError(ValueError):
    """A message with neither text nor artifacts; the message is fit to show the reader."""


class ArtifactDeletion(Enum):
    DELETED = auto()
    NOT_FOUND = auto()
    # The artifact belongs to a sent message, so it stays.
    SENT = auto()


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
    # A thread's main chat; None for a main chat (a chat tab).
    parent_chat_id: int | None = None
    # A thread knows its parent's messages up to and including this one.
    forked_after_message_id: int | None = None

    @property
    def is_thread(self) -> bool:
        return self.parent_chat_id is not None


_CHAT_COLUMNS = (
    "id, book_id, title, model, session_id, created_at, parent_chat_id, forked_after_message_id"
)


def _row_to_chat(row: Any) -> Chat:
    id_, book_id, title, model, session_id, created_at, parent_chat_id, forked_after = row
    return Chat(
        id=id_,
        book_id=book_id,
        title=title,
        model=cast(Model, model),
        session_id=session_id,
        created_at=created_at,
        parent_chat_id=parent_chat_id,
        forked_after_message_id=forked_after,
    )


# text: a passage from the book; screenshot: a region of a page; chat_text: a passage
# quoted from an earlier chat message (no page).
ArtifactKind = Literal["text", "screenshot", "chat_text"]


@dataclass(frozen=True)
class Artifact:
    """Something the reader picked from the book to ask about: pending in the chat's
    input until a message is sent, then part of that message."""

    id: int
    chat_id: int
    message_id: int | None
    kind: ArtifactKind
    # A text artifact's passage.
    text: str | None
    # A screenshot artifact's image file, in its book's screenshots folder.
    image_filename: str | None
    # None only for a chat_text artifact.
    page_number: int | None
    created_at: str


_ARTIFACT_COLUMNS = "id, chat_id, message_id, kind, text, image_filename, page_number, created_at"


def _row_to_artifact(row: Any) -> Artifact:
    id_, chat_id, message_id, kind, text, image_filename, page_number, created_at = row
    return Artifact(
        id=id_,
        chat_id=chat_id,
        message_id=message_id,
        kind=cast(ArtifactKind, kind),
        text=text,
        image_filename=image_filename,
        page_number=page_number,
        created_at=created_at,
    )


@dataclass(frozen=True)
class ArtifactImage:
    """Where a screenshot artifact's image file is: its book and file name."""

    book_id: int
    filename: str


Role = Literal["user", "assistant"]
MessageStatus = Literal["complete", "stopped", "error"]


# A box on a page, such as one line's: x, y, width, height as fractions of the page's size.
Rect = tuple[float, float, float, float]


@dataclass(frozen=True)
class Highlight:
    id: int
    book_id: int
    page_number: int
    rects: tuple[Rect, ...]
    text: str
    color: str
    created_at: str


_HIGHLIGHT_COLUMNS = "id, book_id, page_number, rects, text, color, created_at"


def _row_to_highlight(row: Any) -> Highlight:
    id_, book_id, page_number, rects, text, color, created_at = row
    return Highlight(
        id=id_,
        book_id=book_id,
        page_number=page_number,
        rects=tuple(cast(Rect, tuple(rect)) for rect in json.loads(rects)),
        text=text,
        color=color,
        created_at=created_at,
    )


@dataclass(frozen=True)
class Bookmark:
    id: int
    book_id: int
    page_number: int
    name: str
    created_at: str
    is_default: bool = False


_BOOKMARK_COLUMNS = "id, book_id, page_number, name, created_at, is_default"
_DEFAULT_BOOKMARK_NAME = re.compile(r"bookmark (\d+)")


def _row_to_bookmark(row: Any) -> Bookmark:
    return Bookmark(
        id=row[0],
        book_id=row[1],
        page_number=row[2],
        name=row[3],
        created_at=row[4],
        is_default=bool(row[5]),
    )


class BookmarkPageTakenError(ValueError):
    """The page already has a bookmark."""


class DefaultBookmarkError(ValueError):
    """A default bookmark cannot be renamed or deleted; the message is fit to show the reader."""


@dataclass(frozen=True)
class Message:
    id: int
    chat_id: int
    role: Role
    content: str
    status: MessageStatus
    error_kind: str | None
    created_at: str
    # Only a user message has artifacts: those pending in its chat when it was sent.
    artifacts: tuple[Artifact, ...] = ()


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
        expected_last_page: int | None = None,
        active_chat_id: int | None | Unset = UNSET,
    ) -> Book | None:
        """Changes the given fields, all or none. Returns the updated book, or None if
        there is no such book. Pass active_chat_id=None to clear the active chat.

        Raises PageOutOfRangeError if the book has no such page, ReadElsewhereError if
        last_page would replace another page than expected_last_page (if given), and
        ChatNotInBookError if the chat is not one of the book's.
        """
        with self._lock, self._conn:
            book = self._select_book(book_id)
            if book is None:
                return None
            if last_page is not None:
                check_page(book, last_page)
                if expected_last_page is not None and book.last_page not in (
                    expected_last_page, last_page,
                ):
                    raise ReadElsewhereError
                self._conn.execute(
                    "UPDATE books SET last_page = ? WHERE id = ?", (last_page, book_id)
                )
            if not isinstance(active_chat_id, Unset):
                if active_chat_id is not None:
                    chat = self._select_chat(active_chat_id)
                    if chat is None or chat.book_id != book_id:
                        raise ChatNotInBookError("That chat does not belong to this book.")
                    if chat.is_thread:
                        raise ChatNotInBookError("A thread cannot be a chat tab.")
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
        """The book's main chats (not threads), oldest first, or None if there is no such book."""
        with self._lock:
            if self._select_book(book_id) is None:
                return None
            rows = self._conn.execute(
                f"SELECT {_CHAT_COLUMNS} FROM chats WHERE book_id = ? "
                "AND parent_chat_id IS NULL ORDER BY id",
                (book_id,),
            ).fetchall()
        return [_row_to_chat(row) for row in rows]

    def list_threads(self, chat_id: int) -> list[Chat] | None:
        """The chat's threads, newest first, or None if there is no such chat."""
        with self._lock:
            if self._select_chat(chat_id) is None:
                return None
            rows = self._conn.execute(
                f"SELECT {_CHAT_COLUMNS} FROM chats WHERE parent_chat_id = ? ORDER BY id DESC",
                (chat_id,),
            ).fetchall()
        return [_row_to_chat(row) for row in rows]

    def start_thread(
        self, parent_chat_id: int, *, title: str, content: str, quote: str | None
    ) -> tuple[Chat, Message] | None:
        """Creates a thread off the chat, forked after its latest message, with the
        reader's first message (and the quote, as a chat_text artifact, attached to it).
        Returns both, or None if there is no such chat; all or nothing.

        Raises ThreadOfThreadError if the chat is itself a thread, and EmptyMessageError
        if there is neither content nor a quote.
        """
        with self._lock, self._conn:
            parent = self._select_chat(parent_chat_id)
            if parent is None:
                return None
            if parent.is_thread:
                raise ThreadOfThreadError("A thread cannot have threads of its own.")
            if not content and not quote:
                raise EmptyMessageError("Type a question or quote a passage.")
            (forked_after,) = self._conn.execute(
                "SELECT MAX(id) FROM messages WHERE chat_id = ?", (parent_chat_id,)
            ).fetchone()
            cursor = self._conn.execute(
                "INSERT INTO chats (book_id, title, model, parent_chat_id, "
                "forked_after_message_id) VALUES (?, ?, ?, ?, ?)",
                (parent.book_id, title, parent.model, parent_chat_id, forked_after),
            )
            thread = self._select_chat(cursor.lastrowid)
            assert thread is not None
            message = self._insert_message(thread.id, "user", content, "complete", None)
            if quote:
                self._conn.execute(
                    "INSERT INTO artifacts (chat_id, message_id, kind, text) "
                    "VALUES (?, ?, 'chat_text', ?)",
                    (thread.id, message.id, quote),
                )
            artifacts = self._select_message_artifacts(thread.id).get(message.id, [])
        return thread, replace(message, artifacts=tuple(artifacts))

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
        """Adds the reader's message, with the chat's pending artifacts attached to it.
        Returns it, or None if there is no such chat.

        Raises EmptyMessageError, keeping nothing, if content is empty and there are no
        pending artifacts. rename=(old, new): if this is the chat's first user message and the chat is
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
            attached = self._conn.execute(
                "UPDATE artifacts SET message_id = ? WHERE chat_id = ? AND message_id IS NULL",
                (message.id, chat_id),
            ).rowcount
            if not content and not attached:
                # Raised inside the transaction, so nothing above is kept.
                raise EmptyMessageError("Type a question or add a passage from the book.")
            artifacts = self._select_message_artifacts(chat_id).get(message.id, [])
        return replace(message, artifacts=tuple(artifacts))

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
        """The chat's messages with their artifacts, oldest first, or None if there is
        no such chat."""
        with self._lock:
            if self._select_chat(chat_id) is None:
                return None
            rows = self._conn.execute(
                f"SELECT {_MESSAGE_COLUMNS} FROM messages WHERE chat_id = ? ORDER BY id",
                (chat_id,),
            ).fetchall()
            artifacts = self._select_message_artifacts(chat_id)
        messages = [_row_to_message(row) for row in rows]
        return [replace(m, artifacts=tuple(artifacts.get(m.id, []))) for m in messages]

    def _select_message_artifacts(self, chat_id: int) -> dict[int, list[Artifact]]:
        """The chat's sent artifacts, by message id."""
        by_message: dict[int, list[Artifact]] = {}
        for artifact in self._select_artifacts(chat_id, pending_only=False):
            if artifact.message_id is not None:
                by_message.setdefault(artifact.message_id, []).append(artifact)
        return by_message

    def add_text_artifact(self, chat_id: int, text: str, page_number: int) -> Artifact | None:
        """Adds a pending text artifact to the chat. Returns it, or None if there is no
        such chat. Raises PageOutOfRangeError if the chat's book has no such page."""
        return self._add_artifact(chat_id, "text", page_number, text=text)

    def add_chat_text_artifact(self, chat_id: int, text: str) -> Artifact | None:
        """Adds a pending passage quoted from the chat. Returns it, or None if there is
        no such chat."""
        return self._add_artifact(chat_id, "chat_text", None, text=text)

    def add_screenshot_artifact(
        self, chat_id: int, image_filename: str, page_number: int
    ) -> Artifact | None:
        """Adds a pending screenshot artifact whose image is already saved. Returns it,
        or None if there is no such chat. Raises PageOutOfRangeError if the chat's book
        has no such page."""
        return self._add_artifact(
            chat_id, "screenshot", page_number, image_filename=image_filename
        )

    def _add_artifact(
        self,
        chat_id: int,
        kind: ArtifactKind,
        page_number: int | None,
        *,
        text: str | None = None,
        image_filename: str | None = None,
    ) -> Artifact | None:
        with self._lock, self._conn:
            chat = self._select_chat(chat_id)
            if chat is None:
                return None
            book = self._select_book(chat.book_id)
            assert book is not None
            if page_number is not None:
                check_page(book, page_number)
            cursor = self._conn.execute(
                "INSERT INTO artifacts (chat_id, kind, text, image_filename, page_number) "
                "VALUES (?, ?, ?, ?, ?)",
                (chat_id, kind, text, image_filename, page_number),
            )
            row = self._conn.execute(
                f"SELECT {_ARTIFACT_COLUMNS} FROM artifacts WHERE id = ?", (cursor.lastrowid,)
            ).fetchone()
        return _row_to_artifact(row)

    def list_artifacts(self, chat_id: int, *, pending_only: bool = False) -> list[Artifact] | None:
        """The chat's artifacts (only the pending ones if asked), oldest first, or None
        if there is no such chat."""
        with self._lock:
            if self._select_chat(chat_id) is None:
                return None
            return self._select_artifacts(chat_id, pending_only=pending_only)

    def _select_artifacts(self, chat_id: int, *, pending_only: bool) -> list[Artifact]:
        where = " AND message_id IS NULL" if pending_only else ""
        rows = self._conn.execute(
            f"SELECT {_ARTIFACT_COLUMNS} FROM artifacts WHERE chat_id = ?{where} ORDER BY id",
            (chat_id,),
        ).fetchall()
        return [_row_to_artifact(row) for row in rows]

    def get_artifact_image(self, artifact_id: int) -> ArtifactImage | None:
        """Where the screenshot artifact's image is, or None if there is no such
        screenshot artifact."""
        with self._lock:
            row = self._conn.execute(
                "SELECT chats.book_id, artifacts.image_filename FROM artifacts "
                "JOIN chats ON chats.id = artifacts.chat_id "
                "WHERE artifacts.id = ? AND artifacts.image_filename IS NOT NULL",
                (artifact_id,),
            ).fetchone()
        return None if row is None else ArtifactImage(book_id=row[0], filename=row[1])

    def list_chat_images(self, chat_id: int) -> list[ArtifactImage]:
        """Where the images of all the chat's (and its threads') screenshot artifacts are."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT chats.book_id, artifacts.image_filename FROM artifacts "
                "JOIN chats ON chats.id = artifacts.chat_id "
                "WHERE (chats.id = ? OR chats.parent_chat_id = ?) "
                "AND artifacts.image_filename IS NOT NULL",
                (chat_id, chat_id),
            ).fetchall()
        return [ArtifactImage(book_id=book_id, filename=filename) for book_id, filename in rows]

    def delete_pending_artifact(self, artifact_id: int) -> ArtifactDeletion:
        """Deletes the artifact if it is still pending; a sent one is part of the history."""
        with self._lock, self._conn:
            row = self._conn.execute(
                "SELECT message_id FROM artifacts WHERE id = ?", (artifact_id,)
            ).fetchone()
            if row is None:
                return ArtifactDeletion.NOT_FOUND
            if row[0] is not None:
                return ArtifactDeletion.SENT
            self._conn.execute("DELETE FROM artifacts WHERE id = ?", (artifact_id,))
        return ArtifactDeletion.DELETED

    def add_highlight(
        self, book_id: int, *, page_number: int, rects: list[Rect], text: str, color: str
    ) -> Highlight | None:
        """Returns the new highlight, or None if there is no such book. Raises
        PageOutOfRangeError if the book has no such page."""
        with self._lock, self._conn:
            book = self._select_book(book_id)
            if book is None:
                return None
            check_page(book, page_number)
            cursor = self._conn.execute(
                "INSERT INTO highlights (book_id, page_number, rects, text, color) "
                "VALUES (?, ?, ?, ?, ?)",
                (book_id, page_number, json.dumps(rects), text, color),
            )
            highlight = self._select_highlight(cursor.lastrowid)
        assert highlight is not None
        return highlight

    def _select_highlight(self, highlight_id: int | None) -> Highlight | None:
        row = self._conn.execute(
            f"SELECT {_HIGHLIGHT_COLUMNS} FROM highlights WHERE id = ?", (highlight_id,)
        ).fetchone()
        return None if row is None else _row_to_highlight(row)

    def list_highlights(self, book_id: int) -> list[Highlight] | None:
        """The book's highlights by page, then oldest first; None if there is no such book."""
        with self._lock:
            if self._select_book(book_id) is None:
                return None
            rows = self._conn.execute(
                f"SELECT {_HIGHLIGHT_COLUMNS} FROM highlights WHERE book_id = ? "
                "ORDER BY page_number, id",
                (book_id,),
            ).fetchall()
        return [_row_to_highlight(row) for row in rows]

    def update_highlight_color(self, highlight_id: int, color: str) -> Highlight | None:
        """Returns the updated highlight, or None if there is no such highlight."""
        with self._lock, self._conn:
            self._conn.execute("UPDATE highlights SET color = ? WHERE id = ?", (color, highlight_id))
            return self._select_highlight(highlight_id)

    def delete_highlight(self, highlight_id: int) -> bool:
        """Returns False if there was no such highlight."""
        with self._lock, self._conn:
            cursor = self._conn.execute("DELETE FROM highlights WHERE id = ?", (highlight_id,))
        return cursor.rowcount > 0

    def add_bookmark(
        self, book_id: int, *, page_number: int, name: str | None, is_default: bool = False
    ) -> Bookmark | None:
        """Returns the new bookmark, or None if there is no such book. A missing name gets
        `bookmark N`, N one above the highest default number in the book. Raises
        PageOutOfRangeError if the book has no such page and BookmarkPageTakenError if the
        page already has a bookmark."""
        with self._lock, self._conn:
            book = self._select_book(book_id)
            if book is None:
                return None
            check_page(book, page_number)
            if name is None:
                name = self._next_default_bookmark_name(book_id)
            try:
                cursor = self._conn.execute(
                    "INSERT INTO bookmarks (book_id, page_number, name, is_default) "
                    "VALUES (?, ?, ?, ?)",
                    (book_id, page_number, name, int(is_default)),
                )
            except sqlite3.IntegrityError:
                raise BookmarkPageTakenError(
                    f"Page {page_number} already has a bookmark."
                ) from None
            bookmark = self._select_bookmark(cursor.lastrowid)
        assert bookmark is not None
        return bookmark

    def _next_default_bookmark_name(self, book_id: int) -> str:
        rows = self._conn.execute(
            "SELECT name FROM bookmarks WHERE book_id = ?", (book_id,)
        ).fetchall()
        numbers = [
            int(match.group(1))
            for (existing,) in rows
            if (match := _DEFAULT_BOOKMARK_NAME.fullmatch(existing))
        ]
        return f"bookmark {max(numbers, default=0) + 1}"

    def _select_bookmark(self, bookmark_id: int | None) -> Bookmark | None:
        row = self._conn.execute(
            f"SELECT {_BOOKMARK_COLUMNS} FROM bookmarks WHERE id = ?", (bookmark_id,)
        ).fetchone()
        return None if row is None else _row_to_bookmark(row)

    def list_bookmarks(self, book_id: int) -> list[Bookmark] | None:
        """The book's bookmarks by page; None if there is no such book."""
        with self._lock:
            if self._select_book(book_id) is None:
                return None
            rows = self._conn.execute(
                f"SELECT {_BOOKMARK_COLUMNS} FROM bookmarks WHERE book_id = ? "
                "ORDER BY page_number",
                (book_id,),
            ).fetchall()
        return [_row_to_bookmark(row) for row in rows]

    def rename_bookmark(self, bookmark_id: int, name: str) -> Bookmark | None:
        """Returns the updated bookmark, or None if there is no such bookmark. Raises
        DefaultBookmarkError for a default bookmark."""
        with self._lock, self._conn:
            existing = self._select_bookmark(bookmark_id)
            if existing is not None and existing.is_default:
                raise DefaultBookmarkError("A default bookmark cannot be renamed.")
            self._conn.execute("UPDATE bookmarks SET name = ? WHERE id = ?", (name, bookmark_id))
            return self._select_bookmark(bookmark_id)

    def delete_bookmark(self, bookmark_id: int) -> bool:
        """Returns False if there was no such bookmark. Raises DefaultBookmarkError for a
        default bookmark."""
        with self._lock, self._conn:
            existing = self._select_bookmark(bookmark_id)
            if existing is not None and existing.is_default:
                raise DefaultBookmarkError("A default bookmark cannot be deleted.")
            cursor = self._conn.execute("DELETE FROM bookmarks WHERE id = ?", (bookmark_id,))
        return cursor.rowcount > 0

    def mark_toc_checked(self, book_id: int) -> None:
        with self._lock, self._conn:
            self._conn.execute("UPDATE books SET toc_checked = 1 WHERE id = ?", (book_id,))

    def list_books_unchecked_for_toc(self) -> list[Book]:
        with self._lock:
            rows = self._conn.execute(
                f"SELECT {_BOOK_COLUMNS} FROM books WHERE toc_checked = 0 ORDER BY id"
            ).fetchall()
        return [_row_to_book(row) for row in rows]

    def close(self) -> None:
        self._conn.close()
