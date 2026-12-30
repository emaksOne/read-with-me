"""Processed pages of the bundled book, saved as files in the book's directory.

A page is an image, the scan without the text that can be redrawn, and a description that
says what to draw and names the image. The description is written last and is what makes a
page processed, so an earlier result stays whole until the new one is complete.
"""

import re
import threading
import uuid
from pathlib import Path

from pydantic import BaseModel

from read_with_me.ingestion import TEXT_FILENAME, replace_page_text, write_atomically
from read_with_me.line_finder import Box

PAGES_DIRNAME = "processed"
_DESCRIPTION_NAME = re.compile(r"(\d+)\.json")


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

    def image(self, page: int) -> bytes | None:
        """The page's PNG."""
        with self._lock:
            saved = self.get(page)
            return self._image_path(page, saved.version).read_bytes() if saved else None

    def save(self, page: int, content: PageContent, image: bytes) -> ProcessedPage:
        """Replaces the page's result, and its text in the book's text file. If anything
        fails, the earlier result and text stay."""
        saved = ProcessedPage(
            page=page, version=uuid.uuid4().hex, lines=content.lines, badges=content.badges
        )
        page_text = "\n".join(line.text for line in saved.lines)
        with self._lock:
            self._directory.mkdir(exist_ok=True)
            image_path = self._image_path(page, saved.version)
            old_text = self._text_path.read_text("utf-8")
            try:
                write_atomically(image_path, image)
                self._write_text(replace_page_text(old_text, page, page_text))
                write_atomically(
                    self._description_path(page), saved.model_dump_json(indent=1).encode("utf-8")
                )
            except BaseException:
                self._write_text(old_text)
                image_path.unlink(missing_ok=True)
                raise
            self._remove_other_images(page, image_path)
        return saved

    def _write_text(self, text: str) -> None:
        write_atomically(self._text_path, text.encode("utf-8"))

    def _remove_other_images(self, page: int, current: Path) -> None:
        """Also those of a processing that was cut short."""
        for path in self._directory.glob(f"{page}-*"):
            if path != current:
                path.unlink(missing_ok=True)

    def _description_path(self, page: int) -> Path:
        return self._directory / f"{page}.json"

    def _image_path(self, page: int, version: str) -> Path:
        return self._directory / f"{page}-{version}.png"
