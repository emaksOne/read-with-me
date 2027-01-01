"""HTTP routes for the library: thin layer over ingestion and storage."""

from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, File, HTTPException, Request, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, field_validator

from read_with_me.ingestion import PDF_FILENAME, NotAPdfError, book_dir, ingest, remove_book
from read_with_me.storage import (
    UNSET,
    Book,
    ChatNotInBookError,
    PageOutOfRangeError,
    ReadElsewhereError,
    Storage,
)
from read_with_me.text_mode.service import TextMode

router = APIRouter(prefix="/api/books")


class BookOut(BaseModel):
    id: int
    title: str
    filename: str
    page_count: int
    has_text_layer: bool
    last_page: int
    active_chat_id: int | None
    created_at: str

    @classmethod
    def of(cls, book: Book) -> "BookOut":
        return cls.model_validate(book, from_attributes=True)


def _storage(request: Request) -> Storage:
    storage: Storage = request.app.state.storage
    return storage


def _books_dir(request: Request) -> Path:
    books_dir: Path = request.app.state.books_dir
    return books_dir


def _get_book(request: Request, book_id: int) -> Book:
    book = _storage(request).get_book(book_id)
    if book is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Book not found.")
    return book


# Sync handlers: FastAPI runs them in a worker thread, keeping PDF parsing off the event loop.
@router.post("", status_code=status.HTTP_201_CREATED)
def add_book(request: Request, file: Annotated[UploadFile, File()]) -> BookOut:
    filename = file.filename or "Untitled.pdf"
    try:
        book = ingest(_storage(request), _books_dir(request), file.file.read(), filename)
    except NotAPdfError as error:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(error)) from None
    return BookOut.of(book)


@router.get("")
def list_books(request: Request) -> list[BookOut]:
    return [BookOut.of(book) for book in _storage(request).list_books()]


@router.get("/{book_id}")
def get_book(request: Request, book_id: int) -> BookOut:
    return BookOut.of(_get_book(request, book_id))


class BookPatch(BaseModel):
    """Omitted fields are left as they are. active_chat_id may be null (no active chat).

    With expected_last_page, the page the device last knew of, last_page is refused with 409
    if the book was read on elsewhere meanwhile."""

    last_page: Annotated[int, Field(ge=1)] | None = None
    expected_last_page: int | None = None
    active_chat_id: int | None = None

    # Validators skip defaults, so this only rejects an explicit null.
    @field_validator("last_page")
    @classmethod
    def _not_null(cls, value: int | None) -> int:
        if value is None:
            raise ValueError("must not be null")
        return value


@router.patch("/{book_id}")
def update_book(request: Request, book_id: int, patch: BookPatch) -> BookOut:
    try:
        book = _storage(request).update_book(
            book_id,
            last_page=patch.last_page,
            expected_last_page=patch.expected_last_page,
            active_chat_id=(
                patch.active_chat_id if "active_chat_id" in patch.model_fields_set else UNSET
            ),
        )
    except ReadElsewhereError:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "The book was read on another device meanwhile."
        ) from None
    except (PageOutOfRangeError, ChatNotInBookError) as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None
    if book is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Book not found.")
    return BookOut.of(book)


@router.delete("/{book_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_book(request: Request, book_id: int) -> None:
    if not remove_book(_storage(request), _books_dir(request), book_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Book not found.")
    text_mode: TextMode = request.app.state.text_mode
    text_mode.forget(book_id)


@router.get("/{book_id}/file")
def get_book_file(request: Request, book_id: int) -> FileResponse:
    book = _get_book(request, book_id)
    return FileResponse(
        book_dir(_books_dir(request), book.id) / PDF_FILENAME,
        media_type="application/pdf",
        filename=book.filename,
        content_disposition_type="inline",
    )
