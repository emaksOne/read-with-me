"""HTTP routes for text mode: a book's pages as blocks of text and pictures.

Whether a book has text mode is its has_text_layer, and its page_count is the book's.
A page is JSON as `text_mode.page_model` writes it: data only, never HTML.
"""

import json
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from read_with_me.storage import Book, Highlight, Storage
from read_with_me.text_mode.converter import CONVERTER_VERSION
from read_with_me.text_mode.highlight_items import highlighted_items
from read_with_me.text_mode.service import BookDeletedError, PageUnavailableError, TextMode

router = APIRouter(prefix="/api/books/{book_id}/text-mode/pages/{page}")


def _text_mode(request: Request) -> TextMode:
    text_mode: TextMode = request.app.state.text_mode
    return text_mode


def _book_not_found() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, "Book not found.")


# Sync, so that the database is read in a worker thread; the routes only wait.
def _book_with_page(request: Request, book_id: int, page: int) -> Book:
    storage: Storage = request.app.state.storage
    book = storage.get_book(book_id)
    if book is None:
        raise _book_not_found()
    if not book.has_text_layer:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "This book is scanned: it has only original pages."
        )
    if not 1 <= page <= book.page_count:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"The book has no page {page}.")
    return book


BookWithPage = Annotated[Book, Depends(_book_with_page)]


def _unavailable() -> HTTPException:
    return HTTPException(
        status.HTTP_503_SERVICE_UNAVAILABLE, "This page is available only as an original page."
    )


async def _content(request: Request, book: Book, page: int) -> bytes:
    try:
        return await _text_mode(request).page(book, page)
    except BookDeletedError:
        raise _book_not_found() from None
    except PageUnavailableError:
        raise _unavailable() from None


@router.get("", response_class=Response)
async def get_page(request: Request, book: BookWithPage, page: int) -> Response:
    """Waits for the conversion if the page isn't ready; it goes before all other pages."""
    content = await _content(request, book, page)
    return Response(content, media_type="application/json", headers={"Cache-Control": "no-cache"})


def _page_highlights(request: Request, book_id: int, page: int) -> list[Highlight]:
    storage: Storage = request.app.state.storage
    return [h for h in storage.list_highlights(book_id) or [] if h.page_number == page]


@router.get("/highlights")
async def get_highlights(
    book: BookWithPage,
    page: int,
    request: Request,
    highlights: Annotated[list[Highlight], Depends(_page_highlights)],
) -> dict[str, Any]:
    """The highlights of the page, oldest first, on the words and pictures of its JSON (see
    `highlighted_items`), which are numbered from 0 in reading order: a list item's marker
    goes before its text, a caption before or after its picture as caption_above says.

    version is that of the JSON they are for, or null without any highlights."""
    if not highlights:
        return {"version": None, "highlights": []}
    content = json.loads(await _content(request, book, page))
    return {
        "version": content["version"],
        "highlights": highlighted_items(content, highlights),
    }


@router.get("/pictures/{picture_id}", response_class=Response)
async def get_picture(
    request: Request,
    book: BookWithPage,
    page: int,
    picture_id: int,
    size: Literal["screen", "zoom", "chat"] = "screen",
    v: int | None = None,
) -> Response:
    """screen: to show between the text, with the pixels the page's JSON announces.
    zoom: sharp at full screen. chat: a PNG the screenshot endpoint accepts.

    v is the version from the page's JSON; with it, the browser may keep the picture."""
    try:
        data = await _text_mode(request).picture(
            book, page, picture_id, None if size == "screen" else size
        )
    except BookDeletedError:
        raise _book_not_found() from None
    except PageUnavailableError:
        raise _unavailable() from None
    if data is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Picture not found.")
    forever = v == CONVERTER_VERSION
    return Response(
        data,
        media_type="image/png" if size == "chat" else "image/webp",
        headers={
            "Cache-Control": "private, max-age=31536000, immutable" if forever else "no-cache"
        },
    )
