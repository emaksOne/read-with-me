"""HTTP routes for highlights: colored marks the reader paints over book text.

A highlight is one page's worth of a selection: a box per line, as fractions of the
page's size so it holds at any zoom. It never touches the book's text.
"""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import AfterValidator, BaseModel, Field, StringConstraints

from read_with_me.storage import Highlight, PageOutOfRangeError, Storage

router = APIRouter(prefix="/api")

MAX_HIGHLIGHT_TEXT_LENGTH = 20_000
MAX_HIGHLIGHT_RECTS = 1_000

# Lowercased so the same color is always stored the same way.
Color = Annotated[
    str,
    StringConstraints(pattern=r"^#[0-9a-fA-F]{6}$"),
    AfterValidator(str.lower),
]
Fraction = Annotated[float, Field(ge=0, le=1)]


class RectIn(BaseModel):
    x: Fraction
    y: Fraction
    w: Annotated[float, Field(gt=0, le=1)]
    h: Annotated[float, Field(gt=0, le=1)]


class HighlightIn(BaseModel):
    page: Annotated[int, Field(ge=1)]
    rects: Annotated[list[RectIn], Field(min_length=1, max_length=MAX_HIGHLIGHT_RECTS)]
    text: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=1, max_length=MAX_HIGHLIGHT_TEXT_LENGTH
        ),
    ]
    color: Color


class HighlightPatch(BaseModel):
    color: Color


class HighlightOut(BaseModel):
    id: int
    book_id: int
    page: int
    rects: list[RectIn]
    text: str
    color: str
    created_at: str

    @classmethod
    def of(cls, highlight: Highlight) -> "HighlightOut":
        return cls(
            id=highlight.id,
            book_id=highlight.book_id,
            page=highlight.page_number,
            rects=[RectIn(x=x, y=y, w=w, h=h) for x, y, w, h in highlight.rects],
            text=highlight.text,
            color=highlight.color,
            created_at=highlight.created_at,
        )


def _storage(request: Request) -> Storage:
    storage: Storage = request.app.state.storage
    return storage


def _book_not_found() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, "Book not found.")


def _highlight_not_found() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, "Highlight not found.")


@router.post("/books/{book_id}/highlights", status_code=status.HTTP_201_CREATED)
def create_highlight(request: Request, book_id: int, body: HighlightIn) -> HighlightOut:
    try:
        created = _storage(request).add_highlight(
            book_id,
            page_number=body.page,
            rects=[(r.x, r.y, r.w, r.h) for r in body.rects],
            text=body.text,
            color=body.color,
        )
    except PageOutOfRangeError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None
    if created is None:
        raise _book_not_found()
    return HighlightOut.of(created)


@router.get("/books/{book_id}/highlights")
def list_highlights(request: Request, book_id: int) -> list[HighlightOut]:
    highlights = _storage(request).list_highlights(book_id)
    if highlights is None:
        raise _book_not_found()
    return [HighlightOut.of(highlight) for highlight in highlights]


@router.patch("/highlights/{highlight_id}")
def update_highlight(request: Request, highlight_id: int, patch: HighlightPatch) -> HighlightOut:
    updated = _storage(request).update_highlight_color(highlight_id, patch.color)
    if updated is None:
        raise _highlight_not_found()
    return HighlightOut.of(updated)


@router.delete("/highlights/{highlight_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_highlight(request: Request, highlight_id: int) -> None:
    if not _storage(request).delete_highlight(highlight_id):
        raise _highlight_not_found()
