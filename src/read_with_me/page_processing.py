"""Processing pages of the bundled book: recognize the text, correct it with Claude, and
make it drawable."""

import asyncio
import io
import logging
import threading
from pathlib import Path

import numpy as np
import pypdfium2 as pdfium
from PIL import Image

from read_with_me.ingestion import PDF_FILENAME
from read_with_me.line_finder import FoundLine, LineFinder
from read_with_me.line_fitting import PIXELS_PER_POINT
from read_with_me.one_shot import AssistantError
from read_with_me.page_correction import Correction, correct_page
from read_with_me.page_redraw import redraw_page
from read_with_me.processed_pages import ProcessedPage, ProcessedPages
from read_with_me.provider import ChatProvider

# The page image for the recognizer and Claude, in pixels per point: the scan has no more detail.
READING_SCALE = 2

log = logging.getLogger(__name__)
# pdfium must not be used by two threads at once.
_pdfium_lock = threading.Lock()


class AlreadyInProgressError(Exception):
    """The page is being processed right now."""


class BundledBook:
    """The bundled book of the running app: its processed pages, and processing more."""

    def __init__(
        self,
        book_id: int,
        directory: Path,
        provider: ChatProvider,
        model: str,
        find_lines: LineFinder,
    ) -> None:
        self.id = book_id
        self.pages = ProcessedPages(directory)
        self._directory = directory.resolve()
        self._provider = provider
        self._model = model
        self._find_lines = find_lines
        self._in_progress: set[int] = set()

    async def process(self, page: int) -> ProcessedPage:
        """Processes the page and saves the result in place of an earlier one. If that
        fails nothing changes, and AssistantError or AlreadyInProgressError is raised."""
        if page in self._in_progress:
            raise AlreadyInProgressError
        self._in_progress.add(page)
        try:
            return await self._process(page)
        except AssistantError:
            raise
        except Exception:
            log.exception("Could not process page %d", page)
            raise AssistantError(
                "other", "Something went wrong while processing the page. Please try again."
            ) from None
        finally:
            self._in_progress.discard(page)

    async def _process(self, page: int) -> ProcessedPage:
        """The heavy steps run in worker threads, so that the app stays responsive."""
        small, full = await asyncio.to_thread(_render, self._directory / PDF_FILENAME, page)
        lines = await asyncio.to_thread(self._find_lines, small)
        correction = await correct_page(
            self._provider, self._model, self._directory, small, lines
        )
        return await asyncio.to_thread(self._redraw_and_save, page, full, lines, correction)

    def _redraw_and_save(
        self, page: int, image: Image.Image, lines: list[FoundLine], correction: Correction
    ) -> ProcessedPage:
        cleaned, content = redraw_page(np.asarray(image), lines, correction)
        png = io.BytesIO()
        Image.fromarray(cleaned).save(png, "PNG")
        return self.pages.save(page, content, png.getvalue())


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
