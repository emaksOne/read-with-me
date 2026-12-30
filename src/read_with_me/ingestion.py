"""Book ingestion: turn an uploaded PDF into a book with its own directory.

A book directory holds the PDF copy and the extracted text, one `=== Page N ===`
header per page, so grep/read results inside it carry page numbers.
"""

import io
import logging
import re
import shutil
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path, PurePath

from pypdf import PageObject, PdfReader
from pypdf.errors import PyPdfError

from read_with_me.storage import Book, BookmarkPageTakenError, Storage
from read_with_me.toc import TOC_BOOKMARK_NAME, find_toc_page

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


def write_atomically(path: Path, data: bytes) -> None:
    """Writes the file under a temporary name, then renames it: it is there whole or not at all."""
    part = path.with_name(path.name + ".part")
    part.write_bytes(data)
    part.replace(path)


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
        _write_files(directory, data, parsed.page_texts)
    except BaseException:
        remove_book(storage, books_dir, book.id)
        raise
    _bookmark_table_of_contents(storage, book, parsed.page_texts)
    return book


def restore_files(books_dir: Path, book: Book, data: bytes) -> None:
    """Writes the files of a book that has a record but whose adding was cut short."""
    directory = book_dir(books_dir, book.id)
    directory.mkdir(parents=True, exist_ok=True)
    _write_files(directory, data, _parse(data, book.filename).page_texts)


def _write_files(directory: Path, data: bytes, page_texts: list[str]) -> None:
    """The PDF goes last: a book that has it has everything."""
    write_atomically(directory / TEXT_FILENAME, _page_marked_text(page_texts).encode("utf-8"))
    write_atomically(directory / PDF_FILENAME, data)


def backfill_table_of_contents(storage: Storage, books_dir: Path) -> None:
    """Bookmark the contents page of books added before default bookmarks existed, from
    their stored text. Each book is checked once; one that cannot be read is left
    unchecked (retried next start) and never stops the others."""
    for book in storage.list_books_unchecked_for_toc():
        try:
            text = (book_dir(books_dir, book.id) / TEXT_FILENAME).read_text("utf-8")
            _bookmark_toc_page(storage, book, _split_pages(text, book.page_count))
        except Exception as error:
            log.warning("Could not check book %d for a table of contents: %s", book.id, error)


_PAGE_HEADER = re.compile(r"^=== Page (\d+) ===\n", re.MULTILINE)


def _split_pages(text: str, page_count: int) -> list[str]:
    """Inverse of _page_marked_text: the text of each page, indexed by page number - 1."""
    parts = _PAGE_HEADER.split(text)  # ["", "1", text1, "2", text2, ...]
    pages = [""] * page_count
    for number, page_text in zip(parts[1::2], parts[2::2]):
        if 1 <= int(number) <= page_count:
            pages[int(number) - 1] = page_text
    return pages


def replace_page_texts(text: str, page_texts: Mapping[int, str]) -> str:
    """The text of a book with the texts of some pages replaced; the rest stays as it is."""
    parts = _PAGE_HEADER.split(text)  # as in _split_pages
    result = [parts[0]]
    for number, old in zip(parts[1::2], parts[2::2]):
        new = page_texts.get(int(number))
        result += f"=== Page {number} ===\n", old if new is None else _page_body(new)
    return "".join(result)


def _page_body(page_text: str) -> str:
    # A line that looks like a page header must not become one.
    return _PAGE_HEADER.sub(lambda header: " " + header[0], page_text.strip() + "\n") + "\n"


def _bookmark_table_of_contents(storage: Storage, book: Book, page_texts: list[str]) -> None:
    """Adds the default `table-content` bookmark if the book has a contents page. Never
    raises: on failure the book stays unchecked and the start-up back-fill retries it."""
    try:
        _bookmark_toc_page(storage, book, page_texts)
    except Exception as error:
        log.warning("Could not bookmark the table of contents of book %d: %s", book.id, error)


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


def _bookmark_toc_page(storage: Storage, book: Book, page_texts: list[str]) -> None:
    """Adds the default bookmark on the contents page, if any, and marks the book checked."""
    if (page := find_toc_page(page_texts)) is not None:
        try:
            storage.add_bookmark(
                book.id, page_number=page, name=TOC_BOOKMARK_NAME, is_default=True
            )
        except BookmarkPageTakenError:
            pass  # the reader's own bookmark wins
    storage.mark_toc_checked(book.id)
