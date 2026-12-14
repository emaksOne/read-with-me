"""HTTP routes for bookmarks: one named marker per book page."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field, StringConstraints

from read_with_me.storage import (
    Bookmark,
    BookmarkPageTakenError,
    DefaultBookmarkError,
    PageOutOfRangeError,
    Storage,
)

router = APIRouter(prefix="/api")

MAX_BOOKMARK_NAME_LENGTH = 60

# Only the name part; the ` | page P` suffix is derived, never stored.
Name = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_BOOKMARK_NAME_LENGTH),
]


class BookmarkIn(BaseModel):
    page: Annotated[int, Field(ge=1)]
    name: Name | None = None


class BookmarkPatch(BaseModel):
    name: Name


class BookmarkOut(BaseModel):
    id: int
    book_id: int
    page: int
    name: str
    label: str
    # Created by the app: shown like any bookmark, but cannot be renamed or deleted.
    default: bool

    @classmethod
    def of(cls, bookmark: Bookmark) -> "BookmarkOut":
        return cls(
            id=bookmark.id,
            book_id=bookmark.book_id,
            page=bookmark.page_number,
            name=bookmark.name,
            label=f"{bookmark.name} | page {bookmark.page_number}",
            default=bookmark.is_default,
        )


def _storage(request: Request) -> Storage:
    storage: Storage = request.app.state.storage
    return storage


def _book_not_found() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, "Book not found.")


def _bookmark_not_found() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, "Bookmark not found.")


@router.post("/books/{book_id}/bookmarks", status_code=status.HTTP_201_CREATED)
def create_bookmark(request: Request, book_id: int, body: BookmarkIn) -> BookmarkOut:
    try:
        created = _storage(request).add_bookmark(book_id, page_number=body.page, name=body.name)
    except PageOutOfRangeError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None
    except BookmarkPageTakenError as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from None
    if created is None:
        raise _book_not_found()
    return BookmarkOut.of(created)


@router.get("/books/{book_id}/bookmarks")
def list_bookmarks(request: Request, book_id: int) -> list[BookmarkOut]:
    bookmarks = _storage(request).list_bookmarks(book_id)
    if bookmarks is None:
        raise _book_not_found()
    return [BookmarkOut.of(bookmark) for bookmark in bookmarks]


@router.patch("/bookmarks/{bookmark_id}")
def rename_bookmark(request: Request, bookmark_id: int, patch: BookmarkPatch) -> BookmarkOut:
    try:
        renamed = _storage(request).rename_bookmark(bookmark_id, patch.name)
    except DefaultBookmarkError as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from None
    if renamed is None:
        raise _bookmark_not_found()
    return BookmarkOut.of(renamed)


@router.delete("/bookmarks/{bookmark_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_bookmark(request: Request, bookmark_id: int) -> None:
    try:
        deleted = _storage(request).delete_bookmark(bookmark_id)
    except DefaultBookmarkError as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from None
    if not deleted:
        raise _bookmark_not_found()
