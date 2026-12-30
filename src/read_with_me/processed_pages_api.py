"""HTTP routes that process pages of the bundled book: recognize the text, correct it with
Claude, and make it drawable. Other books have no such pages."""

import asyncio
import io
import logging
import threading
from pathlib import Path

import numpy as np
import pypdfium2 as pdfium
from fastapi import APIRouter, HTTPException, Request, Response, status
from PIL import Image
from pydantic import BaseModel

from read_with_me.ingestion import PDF_FILENAME, book_dir
from read_with_me.line_fitting import PIXELS_PER_POINT
from read_with_me.one_shot import AssistantError
from read_with_me.page_correction import correct_page
from read_with_me.page_redraw import redraw_page
from read_with_me.processed_pages import ProcessedPage, ProcessedPages

router = APIRouter(prefix="/api/books/{book_id}/processed-pages")

# The page image for the recognizer and Claude, in pixels per point: the scan has no more detail.
READING_SCALE = 2

log = logging.getLogger(__name__)
# pdfium must not be used by two threads at once.
_pdfium_lock = threading.Lock()


class ProcessedPagesOut(BaseModel):
    pages: list[int]


def _saved_pages(request: Request, book_id: int) -> ProcessedPages:
    """The processed pages of this book; 404 unless it is the bundled one."""
    pages: ProcessedPages | None = request.app.state.processed_pages
    if pages is None or book_id != request.app.state.bundled_book_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This book has no processed pages.")
    return pages


def _not_processed() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, "This page is not processed.")


@router.get("")
def list_processed_pages(request: Request, book_id: int) -> ProcessedPagesOut:
    return ProcessedPagesOut(pages=_saved_pages(request, book_id).numbers())


@router.get("/{page}")
def get_processed_page(request: Request, book_id: int, page: int) -> ProcessedPage:
    saved = _saved_pages(request, book_id).get(page)
    if saved is None:
        raise _not_processed()
    return saved


@router.get("/{page}/image")
def get_processed_page_image(request: Request, book_id: int, page: int) -> Response:
    image = _saved_pages(request, book_id).image(page)
    if image is None:
        raise _not_processed()
    return Response(image, media_type="image/png")


@router.post("/{page}")
async def process_page(request: Request, book_id: int, page: int) -> ProcessedPage:
    """Processes the page and saves the result in place of an earlier one. 409 while it is
    being processed; 502 with {kind, message, reset_at} on failure, and nothing changes."""
    saved_pages = _saved_pages(request, book_id)
    book = request.app.state.storage.get_book(book_id)
    if book is None or not 1 <= page <= book.page_count:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "The book has no such page.")
    in_progress: set[int] = request.app.state.pages_in_progress
    if page in in_progress:
        raise HTTPException(status.HTTP_409_CONFLICT, "This page is already being processed.")
    in_progress.add(page)
    try:
        return await _process(request, saved_pages, book_id, page)
    except AssistantError as error:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, error.detail()) from None
    except Exception:
        log.exception("Could not process page %d", page)
        failure = AssistantError(
            "other", "Something went wrong while processing the page. Please try again."
        )
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, failure.detail()) from None
    finally:
        in_progress.discard(page)


async def _process(
    request: Request, saved_pages: ProcessedPages, book_id: int, page: int
) -> ProcessedPage:
    """The heavy steps run in worker threads, so that the app stays responsive."""
    state = request.app.state
    directory = book_dir(state.books_dir, book_id).resolve()
    small, full = await asyncio.to_thread(_render, directory / PDF_FILENAME, page)
    lines = await asyncio.to_thread(state.find_lines, small)
    correction = await correct_page(
        state.chat_service.provider, state.default_model, directory, small, lines
    )

    def redraw_and_save() -> ProcessedPage:
        cleaned, content = redraw_page(np.asarray(full), lines, correction)
        png = io.BytesIO()
        Image.fromarray(cleaned).save(png, "PNG")
        return saved_pages.save(page, content, png.getvalue())

    return await asyncio.to_thread(redraw_and_save)


def _render(pdf_path: Path, page: int) -> tuple[Image.Image, Image.Image]:
    """The page for reading and, larger, for redrawing. It is a mosaic of overlapping
    screenshots, so it is drawn as a whole, not taken from the PDF image by image."""
    with _pdfium_lock, pdfium.PdfDocument(pdf_path) as pdf:
        pdf_page = pdf[page - 1]
        small, full = (
            pdf_page.render(scale=scale).to_pil().convert("RGB")
            for scale in (READING_SCALE, PIXELS_PER_POINT)
        )
        return small, full
