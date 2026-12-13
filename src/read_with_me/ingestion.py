"""Book ingestion: turn an uploaded PDF into a book with its own directory.

A book directory holds the PDF copy and the extracted text, one `=== Page N ===`
header per page, so grep/read results inside it carry page numbers.
"""

import io
import logging
import shutil
from dataclasses import dataclass
from pathlib import Path, PurePath

from pypdf import PageObject, PdfReader
from pypdf.errors import PyPdfError

from read_with_me.storage import Book, Storage

PDF_FILENAME = "book.pdf"
TEXT_FILENAME = "book.txt"
# Below this many non-whitespace characters per page on average, the PDF is
# treated as scanned (no text layer): stray page numbers don't count as text.
MIN_TEXT_CHARS_PER_PAGE = 20
# The PDF spec lets the header start anywhere in the first 1024 bytes.
_HEADER_WINDOW = 1024

log = logging.getLogger(__name__)


class NotAPdfError(ValueError):
    """The upload is not a readable PDF; the message is fit to show the reader."""


@dataclass(frozen=True)
class _ParsedPdf:
    title: str
    page_texts: list[str]
    has_text_layer: bool


def book_dir(books_dir: Path, book_id: int) -> Path:
    return books_dir / str(book_id)


def ingest(storage: Storage, books_dir: Path, data: bytes, filename: str) -> Book:
    """Validate and store an uploaded PDF. Raises NotAPdfError for anything else."""
    parsed = _parse(data, filename)
    book = storage.add_book(
        title=parsed.title,
        filename=filename,
        page_count=len(parsed.page_texts),
        has_text_layer=parsed.has_text_layer,
    )
    directory = book_dir(books_dir, book.id)
    try:
        directory.mkdir(parents=True, exist_ok=False)
        (directory / PDF_FILENAME).write_bytes(data)
        (directory / TEXT_FILENAME).write_text(_page_marked_text(parsed.page_texts), "utf-8")
    except BaseException:
        remove_book(storage, books_dir, book.id)
        raise
    return book


def remove_book(storage: Storage, books_dir: Path, book_id: int) -> bool:
    """Delete a book's record and its whole directory. Returns False if there is no such book."""
    if not storage.delete_book(book_id):
        return False
    # The record goes first: a leftover directory is harmless (ids are never reused),
    # a record whose files are gone is not.
    try:
        shutil.rmtree(book_dir(books_dir, book_id))
    except FileNotFoundError:
        pass
    except OSError as error:
        log.warning("Could not remove the directory of deleted book %d: %s", book_id, error)
    return True


def _parse(data: bytes, filename: str) -> _ParsedPdf:
    not_a_pdf = NotAPdfError(f"“{filename}” is not a PDF. Only PDF files can be added.")
    if b"%PDF-" not in data[:_HEADER_WINDOW]:
        raise not_a_pdf
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise NotAPdfError(
                f"“{filename}” is password-protected. Remove the password and add it again."
            )
        pages = list(reader.pages)
        metadata = reader.metadata
        metadata_title = metadata.title if metadata else None
    except NotAPdfError:
        raise
    except (PyPdfError, ValueError, KeyError, TypeError, AttributeError, IndexError) as error:
        log.info("Rejected unreadable PDF %r: %s", filename, error)
        raise NotAPdfError(f"“{filename}” could not be read as a PDF. It may be damaged.") from None
    if not pages:
        raise NotAPdfError(f"“{filename}” has no pages.")

    page_texts = [_extract_page_text(page, number, filename) for number, page in enumerate(pages, 1)]
    text_chars = sum(len("".join(text.split())) for text in page_texts)
    title = (metadata_title or "").strip() or PurePath(filename).stem or filename
    return _ParsedPdf(
        title=title,
        page_texts=page_texts,
        has_text_layer=text_chars >= MIN_TEXT_CHARS_PER_PAGE * len(page_texts),
    )


def _extract_page_text(page: PageObject, number: int, filename: str) -> str:
    try:
        return page.extract_text()
    except Exception as error:  # one bad page must not lose the whole book
        log.warning("Could not extract text from page %d of %r: %s", number, filename, error)
        return ""


def _page_marked_text(page_texts: list[str]) -> str:
    return "".join(
        f"=== Page {number} ===\n{text.strip()}\n\n" for number, text in enumerate(page_texts, 1)
    )
