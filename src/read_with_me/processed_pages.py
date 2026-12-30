"""Processed pages of the bundled book, saved as files in the book's directory.

A page is an image, the scan without the text that can be redrawn, and a description that
says what to draw and names the image. Writing the description is what makes a page
processed: an earlier result stays whole until then. The book's text file follows it, and
if the app is killed in between, it catches up at the next start.
"""

import logging
import re
import threading
import uuid
from collections.abc import Sequence
from pathlib import Path

from pydantic import BaseModel

from read_with_me.box import Box
from read_with_me.ingestion import TEXT_FILENAME, replace_page_texts, write_atomically

PAGES_DIRNAME = "processed"
_DESCRIPTION_NAME = re.compile(r"(\d+)\.json")

log = logging.getLogger(__name__)


class Run(BaseModel):
    """Text in one style and color. x values are fractions of the page width, the others of
    its height."""

    text: str
    x0: float  # edges of the ink to draw
    x1: float
    baseline: float
    size: float  # font size
    color: str  # "#rrggbb"
    bold: bool
    italic: bool


class Line(BaseModel):
    text: str  # without style; blanks are "___"
    box: Box
    plain: bool  # drawn from its runs; other lines are still in the image
    runs: list[Run]


class Badge(BaseModel):
    """A headphone badge and the audio tracks it stands for, in playing order."""

    box: Box
    tracks: list[int]


class PageContent(BaseModel):
    lines: list[Line]  # in reading order
    badges: list[Badge]


class ProcessedPage(PageContent):
    page: int
    version: str  # another one after every processing

    @property
    def full_text(self) -> str:
        return "\n".join(line.text for line in self.lines)


class ProcessedPages:
    """The saved results of one book. Its methods can be called from any thread."""

    def __init__(self, book_directory: Path) -> None:
        self._directory = book_directory / PAGES_DIRNAME
        self._text_path = book_directory / TEXT_FILENAME
        # Saving a page rewrites the text of the whole book, and removes the old image.
        self._lock = threading.Lock()

    def numbers(self) -> list[int]:
        """The processed pages, in page order."""
        if not self._directory.is_dir():
            return []
        names = (_DESCRIPTION_NAME.fullmatch(path.name) for path in self._directory.iterdir())
        return sorted(int(name[1]) for name in names if name)

    def get(self, page: int) -> ProcessedPage | None:
        try:
            return ProcessedPage.model_validate_json(self._description_path(page).read_bytes())
        except FileNotFoundError:
            return None

    def image(self, page: int, version: str | None = None) -> bytes | None:
        """The page's PNG; None if the page, or this version of it, is not there (any more)."""
        with self._lock:
            saved = self.get(page)
            if saved is None or version not in (None, saved.version):
                return None
            return self._image_path(page, saved.version).read_bytes()

    def update_book_text(self) -> None:
        """Brings the book's text file in line with the processed pages. Never raises: the
        pages can be read without it."""
        try:
            with self._lock:
                saved = [page for number in self.numbers() if (page := self.get(number))]
                if saved:
                    self._write_texts_of(saved)
        except Exception as error:
            log.error("Could not update the text of the processed pages: %s", error)

    def save(self, page: int, content: PageContent, image: bytes) -> ProcessedPage:
        """Replaces the page's result, and its text in the book's text file. If anything
        fails, the earlier result and text stay."""
        saved = ProcessedPage(
            page=page, version=uuid.uuid4().hex, lines=content.lines, badges=content.badges
        )
        with self._lock:
            self._directory.mkdir(exist_ok=True)
            image_path = self._image_path(page, saved.version)
            before = self.get(page)
            try:
                write_atomically(image_path, image)
                self._write_description(saved)
                self._write_texts_of([saved])
            except BaseException:
                if self.get(page) == saved:
                    if before:
                        self._write_description(before)
                    else:
                        self._description_path(page).unlink()
                image_path.unlink(missing_ok=True)
                raise
            self._remove_other_images(page, image_path)
        return saved

    def _write_description(self, page: ProcessedPage) -> None:
        data = page.model_dump_json(indent=1).encode("utf-8")
        write_atomically(self._description_path(page.page), data)

    def _write_texts_of(self, pages: Sequence[ProcessedPage]) -> None:
        old = self._text_path.read_text("utf-8")
        new = replace_page_texts(old, {page.page: page.full_text for page in pages})
        if new != old:
            write_atomically(self._text_path, new.encode("utf-8"))

    def _remove_other_images(self, page: int, current: Path) -> None:
        """Also those of a processing that was cut short."""
        for path in self._directory.glob(f"{page}-*"):
            if path != current:
                path.unlink(missing_ok=True)

    def _description_path(self, page: int) -> Path:
        return self._directory / f"{page}.json"

    def _image_path(self, page: int, version: str) -> Path:
        return self._directory / f"{page}-{version}.png"
