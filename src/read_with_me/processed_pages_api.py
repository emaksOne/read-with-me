"""HTTP routes for the processed pages of the bundled book. Other books have none."""

from fastapi import APIRouter, HTTPException, Request, Response, status
from pydantic import BaseModel

from read_with_me.books_api import bundled_book
from read_with_me.one_shot import AssistantError
from read_with_me.page_processing import AlreadyInProgressError, BundledBook
from read_with_me.processed_pages import ProcessedPage

router = APIRouter(prefix="/api/books/{book_id}/processed-pages")


class ProcessedPagesOut(BaseModel):
    pages: list[int]


def _get_book(request: Request, book_id: int) -> BundledBook:
    book = bundled_book(request, book_id)
    if book is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This book has no processed pages.")
    return book


@router.get("")
def list_processed_pages(request: Request, book_id: int) -> ProcessedPagesOut:
    return ProcessedPagesOut(pages=_get_book(request, book_id).pages.numbers())


@router.get("/{page}")
def get_processed_page(request: Request, book_id: int, page: int) -> ProcessedPage:
    saved = _get_book(request, book_id).pages.get(page)
    if saved is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This page is not processed.")
    return saved


@router.get("/{page}/image")
def get_processed_page_image(
    request: Request, book_id: int, page: int, v: str | None = None
) -> Response:
    """The current image; 404 if v names another version, whose description would not fit it."""
    image = _get_book(request, book_id).pages.image(page, version=v)
    if image is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "There is no such image of this page.")
    return Response(image, media_type="image/png")


@router.post("/{page}")
async def process_page(request: Request, book_id: int, page: int) -> ProcessedPage:
    """409 while the page is being processed; 502 with {kind, message, reset_at} on failure,
    and nothing changes."""
    book = _get_book(request, book_id)
    record = request.app.state.storage.get_book(book_id)
    if record is None or not 1 <= page <= record.page_count:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "The book has no such page.")
    try:
        return await book.process(page)
    except AlreadyInProgressError:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "This page is already being processed."
        ) from None
    except AssistantError as error:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, error.detail()) from None
