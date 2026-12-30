"""The bundled book: a Portuguese student's book that comes as one archive.

The archive in the data directory holds the PDF and the audio tracks. At app start the
book is put in the library and its audio in the book's own directory. A marker file,
written last, says that all of it is there, so later starts don't open the archive.
"""

import hashlib
import logging
import zipfile
from pathlib import Path

from read_with_me.ingestion import (
    PDF_FILENAME,
    book_dir,
    ingest,
    restore_files,
    write_atomically,
)
from read_with_me.storage import Book, Storage

ARCHIVE_FILENAME = "portuguese-book.zip"
MARKER_FILENAME = "bundled"
AUDIO_DIRNAME = "audio"
TRACKS = range(1, 73)
_ARCHIVE_PDF = "book.pdf"
# Also how a book whose adding was cut short is recognized.
_BOOK_FILENAME = "Português em Foco 1.pdf"

log = logging.getLogger(__name__)


def audio_path(books_dir: Path, book_id: int, track: int) -> Path:
    return book_dir(books_dir, book_id) / AUDIO_DIRNAME / f"{track:02}.mp3"


def set_up_bundled_book(storage: Storage, books_dir: Path, archive_path: Path) -> int | None:
    """Makes sure the bundled book and its audio are in the library. Returns the book's
    id, or None if there is no book. A bad archive is logged and never stops the app."""
    for book in storage.list_books():
        if (book_dir(books_dir, book.id) / MARKER_FILENAME).exists():
            return book.id
    if not archive_path.exists():
        log.info("No bundled book: %s is not there.", archive_path)
        return None
    try:
        return _unpack(storage, books_dir, archive_path)
    except Exception as error:
        log.error("Could not set up the bundled book from %s: %s", archive_path, error)
        return None


def _unpack(storage: Storage, books_dir: Path, archive_path: Path) -> int:
    """Everything is read, and so checked, before the library is touched."""
    with zipfile.ZipFile(archive_path) as archive:
        pdf = archive.read(_ARCHIVE_PDF)
        tracks = {track: archive.read(f"audio/{track:02}.mp3") for track in TRACKS}
    book_id = _find_or_add(storage, books_dir, pdf).id
    for track, data in tracks.items():
        path = audio_path(books_dir, book_id, track)
        path.parent.mkdir(exist_ok=True)
        write_atomically(path, data)
    write_atomically(book_dir(books_dir, book_id) / MARKER_FILENAME, b"")
    return book_id


def _find_or_add(storage: Storage, books_dir: Path, pdf: bytes) -> Book:
    """The reader's own copy of the book if there is one, else a new book."""
    books = storage.list_books()
    for book in books:
        if _is_same_file(book_dir(books_dir, book.id) / PDF_FILENAME, pdf):
            return book
    for book in books:
        # The app was stopped while it was adding the book.
        if (
            book.filename == _BOOK_FILENAME
            and not (book_dir(books_dir, book.id) / PDF_FILENAME).exists()
        ):
            restore_files(books_dir, book, pdf)
            return book
    return ingest(storage, books_dir, pdf, _BOOK_FILENAME)


def _is_same_file(path: Path, data: bytes) -> bool:
    if not path.exists() or path.stat().st_size != len(data):
        return False
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").digest() == hashlib.sha256(data).digest()
