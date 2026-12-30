"""Processing pages of the bundled book: recognize the text, correct it with Claude, and
make it drawable."""

import asyncio
import io
import logging
import threading
from collections.abc import Coroutine
from pathlib import Path
from typing import Any

import numpy as np
import pypdfium2 as pdfium
from PIL import Image

from read_with_me.box import Box
from read_with_me.ingestion import PDF_FILENAME
from read_with_me.line_finder import FoundLine, LineFinder
from read_with_me.line_fitting import PIXELS_PER_POINT, Pixels
from read_with_me.one_shot import AssistantError
from read_with_me.page_correction import Correction, correct_page
from read_with_me.page_fix import fix_area, part_to_read
from read_with_me.page_redraw import redraw_page
from read_with_me.processed_pages import PageContent, ProcessedPage, ProcessedPages
from read_with_me.provider import ChatProvider

# The page image for the recognizer and Claude, in pixels per point: the scan has no more detail.
READING_SCALE = 2

log = logging.getLogger(__name__)
# pdfium must not be used by two threads at once.
_pdfium_lock = threading.Lock()


class AlreadyInProgressError(Exception):
    """The page is being processed right now."""


class NotProcessedError(Exception):
    """Only a processed page can be fixed."""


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
        return await self._run(page, self._process(page))

    async def fix(self, page: int, area: Box) -> ProcessedPage:
        """Reads this area of a processed page again and saves the page with what became
        better. Returns the page as it was if nothing did. Raises NotProcessedError, or fails
        like process()."""
        return await self._run(page, self._fix(page, area))

    async def _run(
        self, page: int, work: Coroutine[Any, Any, ProcessedPage]
    ) -> ProcessedPage:
        """One piece of work on a page at a time."""
        if page in self._in_progress:
            work.close()
            raise AlreadyInProgressError
        self._in_progress.add(page)
        try:
            return await work
        except (AssistantError, NotProcessedError):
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
        small, full = await asyncio.to_thread(
            self._render, page, READING_SCALE, PIXELS_PER_POINT
        )
        lines = await asyncio.to_thread(self._find_lines, small)
        correction = await correct_page(
            self._provider, self._model, self._directory, small, lines
        )
        return await asyncio.to_thread(self._redraw_and_save, page, full, lines, correction)

    def _render(self, page: int, *scales: int) -> list[Image.Image]:
        """The scanned page in these sizes, in pixels per point. It is a mosaic of overlapping
        screenshots, so it is drawn as a whole, not taken from the PDF image by image."""
        path = self._directory / PDF_FILENAME
        with _pdfium_lock, pdfium.PdfDocument(path) as pdf:
            pdf_page = pdf[page - 1]
            return [
                pdf_page.render(scale=scale).to_pil().convert("RGB") for scale in scales
            ]

    def _redraw_and_save(
        self, page: int, image: Image.Image, lines: list[FoundLine], correction: Correction
    ) -> ProcessedPage:
        return self._save(page, *redraw_page(np.asarray(image), lines, correction))

    async def _fix(self, page: int, area: Box) -> ProcessedPage:
        # Nothing else changes the page meanwhile: see _run().
        saved = self.pages.get(page)
        if saved is None:
            raise NotProcessedError
        [scan] = await asyncio.to_thread(self._render, page, PIXELS_PER_POINT)
        part = part_to_read(saved, area, scan.width, scan.height)
        view = await asyncio.to_thread(_enlarged, scan, part)
        lines = await asyncio.to_thread(self._find_lines, view)
        correction = await correct_page(
            self._provider, self._model, self._directory, view, lines, is_part=True
        )
        return await asyncio.to_thread(
            self._merge_and_save,
            saved,
            scan,
            area,
            part,
            [line.on_page(part) for line in lines],
            correction.on_page(part),
        )

    def _merge_and_save(
        self,
        saved: ProcessedPage,
        scan: Image.Image,
        area: Box,
        part: Box,
        lines: list[FoundLine],
        correction: Correction,
    ) -> ProcessedPage:
        png = self.pages.image(saved.page, saved.version)
        if png is None:
            raise FileNotFoundError(f"the image of page {saved.page} is gone")
        picture = np.asarray(Image.open(io.BytesIO(png)).convert("RGB"))
        fixed = fix_area(np.asarray(scan), picture, saved, area, part, lines, correction)
        return self._save(saved.page, *fixed) if fixed else saved

    def _save(self, page: int, cleaned: Pixels, content: PageContent) -> ProcessedPage:
        png = io.BytesIO()
        Image.fromarray(cleaned).save(png, "PNG")
        return self.pages.save(page, content, png.getvalue())


def _enlarged(scan: Image.Image, part: Box) -> Image.Image:
    """This part of the scan, as large as it gets without having more pixels a side than a
    whole page has when it is read."""
    view = scan.crop(
        (
            round(part.left * scan.width),
            round(part.top * scan.height),
            round(part.right * scan.width),
            round(part.bottom * scan.height),
        )
    )
    longest = max(scan.size) * READING_SCALE // PIXELS_PER_POINT
    view.thumbnail((longest, longest))
    return view
