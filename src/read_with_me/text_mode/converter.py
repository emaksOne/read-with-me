"""Turns the pages of one PDF into blocks, as JSON with the pictures they need.

A page the rules can't read, or where a word would be lost or shown twice, becomes one
picture of the whole page: the reader never gets garbled text without noticing.
"""

import json
import logging
from collections import Counter
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import pypdfium2 as pdfium

from read_with_me.text_mode.blocks import build_blocks
from read_with_me.text_mode.book_profile import SourceBook
from read_with_me.text_mode.drawings import Drawings, take_bullets, without_backgrounds
from read_with_me.text_mode.geometry import Box
from read_with_me.text_mode.line_kinds import classify_lines
from read_with_me.text_mode.lines import build_lines
from read_with_me.text_mode.page_model import (
    Block,
    PageJson,
    PictureBlock,
    PictureKind,
    words_of,
)
from read_with_me.text_mode.pdf_page import NAMELESS, UnsupportedPageError
from read_with_me.text_mode.pictures import (
    Purpose,
    chat_picture,
    screen_picture,
    webp,
    zoom_picture,
)

log = logging.getLogger(__name__)

# Raise it whenever a change to the rules or to the JSON should reach books that were
# already converted.
CONVERTER_VERSION = 1


class WordCheckError(Exception):
    """The blocks don't hold every word of the page exactly once."""


@dataclass(frozen=True)
class ConvertedPage:
    json: bytes
    pictures: list[bytes]  # WebP, by id


class Converter:
    def __init__(self, pdf_path: Path, text_path: Path) -> None:
        """Raises PdfiumError if the PDF can't be opened."""
        self._pdf = pdfium.PdfDocument(pdf_path)
        self._text_path = text_path
        self._book: SourceBook | None = None

    def close(self) -> None:
        self._pdf.close()

    def convert(self, number: int) -> ConvertedPage:
        """The page as blocks, or as one picture if that fails. Raises PdfiumError if
        PDFium can't load the page at all."""
        try:
            return self._pack(number, *self.blocks(number))
        except (UnsupportedPageError, WordCheckError) as error:
            log.info("Page %d is shown as a picture: %s", number, error)
        except Exception as error:
            # No traceback: it goes to the terminal, and messages may quote the book.
            log.warning("Could not convert page %d: %s", number, type(error).__name__)
        return self.whole_page(number)

    def whole_page(self, number: int) -> ConvertedPage:
        with closing(self._pdf[number - 1]) as page:
            width, height = page.get_size()
        block = PictureBlock("page", Box(0, 0, width, height), words=[], caption=[])
        return self._pack(number, [block], body_size=10)

    def blocks(self, number: int) -> tuple[list[Block], float]:
        """The page's blocks and the size of body text. Raises UnsupportedPageError or
        WordCheckError, or anything else if a rule has a bug."""
        if self._book is None:
            text = self._text_path.read_text("utf-8", errors="replace")
            self._book = SourceBook(self._pdf, text)
        book = self._book
        content = book.page(number)
        metrics = book.metrics(content)
        repeated = set(book.running_header_and_footer(content))
        words = [w for w in content.words if w not in repeated]
        if metrics.family != NAMELESS:
            # In a book with named fonts, a nameless one usually holds formulas.
            for word in words:
                word.mathematical = word.mathematical or word.font.nameless

        lines = build_lines(w for w in words if not w.rotated)
        shapes = take_bullets(without_backgrounds(content, words), lines, metrics)
        classify_lines(lines, shapes, metrics)
        drawings = Drawings(words, lines, shapes, metrics)
        blocks = build_blocks(drawings, lines, metrics, book.code_padding(number))

        shown, expected = Counter(words_of(blocks)), Counter(words)
        if shown != expected:
            raise WordCheckError(
                f"{(expected - shown).total()} words lost, {(shown - expected).total()} repeated"
            )
        return blocks, metrics.size

    def picture(
        self, number: int, fractions: tuple[float, float, float, float], purpose: Purpose
    ) -> bytes:
        """A region of the page, given as x, y, width and height in fractions of it."""
        make: dict[Purpose, Callable[[Any, Box], bytes]] = {
            "zoom": zoom_picture,
            "chat": chat_picture,
        }
        with closing(self._pdf[number - 1]) as page:
            width, height = page.get_size()
            x, y, w, h = fractions
            box = Box(x * width, y * height, (x + w) * width, (y + h) * height)
            return make[purpose](page, box.intersection(Box(0, 0, width, height)))

    def _pack(self, number: int, blocks: list[Block], body_size: float) -> ConvertedPage:
        pictures: list[bytes] = []
        with closing(self._pdf[number - 1]) as page:
            width, height = page.get_size()

            def render(box: Box, kind: PictureKind | Literal["inline"]) -> tuple[int, int, int]:
                image = screen_picture(page, box, kind)
                pictures.append(webp(image))
                return len(pictures) - 1, image.width, image.height

            writer = PageJson(width, height, body_size, render)
            content = {
                "page": number,
                "version": CONVERTER_VERSION,
                "width": round(width, 2),
                "height": round(height, 2),
                "blocks": [writer.block(block) for block in blocks],
            }
        data = json.dumps(content, ensure_ascii=False, separators=(",", ":"))
        return ConvertedPage(data.encode("utf-8", "replace"), pictures)
