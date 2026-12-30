"""The font that redraws the page: styled text, and how much room it takes.

The viewer draws with the same font, Avenir Next, which comes with macOS.
"""

import re
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

from PIL import ImageFont

FONT_FILE = Path("/System/Library/Fonts/Avenir Next.ttc")
BLANK = "___"


class Style(NamedTuple):
    bold: bool
    italic: bool


# Faces inside the font file. Regular text uses Medium: Regular is too thin next to the scan.
_FACES = {
    Style(bold=False, italic=False): 5,  # Medium
    Style(bold=True, italic=False): 0,  # Bold
    Style(bold=False, italic=True): 6,  # Medium Italic
    Style(bold=True, italic=True): 1,  # Bold Italic
}


class Piece(NamedTuple):
    """Text in one style."""

    text: str
    style: Style


Word = tuple[Piece, ...]  # one word can mix styles: a bold name and a regular colon
Token = Word | None  # None is a blank to fill in


class Ink(NamedTuple):
    """Edges of the drawn letters, from the point on the baseline where the text starts."""

    left: float
    top: float
    right: float
    bottom: float

    @property
    def width(self) -> float:
        return self.right - self.left

    @property
    def height(self) -> float:
        return self.bottom - self.top


def parse_tokens(tagged: str) -> list[Token]:
    """The words and blanks of a text with <b> and <i> tags."""
    bold = italic = False
    words: list[list[Piece] | None] = [[]]
    for part in re.split(r"(</?[bi]>|\s+|_{2,})", tagged):
        if not part:
            continue
        if part in ("<b>", "</b>"):
            bold = part == "<b>"
        elif part in ("<i>", "</i>"):
            italic = part == "<i>"
        elif part.isspace():
            words.append([])
        elif part.startswith("__"):
            words += [None, []]
        elif words[-1] is not None:
            words[-1].append(Piece(part, Style(bold, italic)))
    return [None if word is None else tuple(word) for word in words if word is None or word]


def without_tags(tagged: str) -> str:
    """The text as the reader selects it."""
    text = re.sub(r"</?[bi]>", "", tagged)
    return " ".join(re.sub(r"_{2,}", BLANK, text).split())


def text_of(word: Word) -> str:
    return "".join(piece.text for piece in word)


def is_mark(word: Word) -> bool:
    """Whether the word is only punctuation."""
    return not any(character.isalnum() for character in text_of(word))


def advance(piece: Piece, size: float) -> float:
    """How far the next text starts after this one."""
    return _font(piece.style, size).getlength(piece.text)


@lru_cache(maxsize=4096)
def ink_of(word: Word, size: float) -> Ink:
    """The ink of the word drawn at this font size, in the unit of the size."""
    start = 0.0
    boxes = []
    for piece in word:
        left, top, right, bottom = _font(piece.style, size).getbbox(piece.text, anchor="ls")
        boxes.append(Ink(start + left, top, start + right, bottom))
        start += advance(piece, size)
    return Ink(
        left=boxes[0].left,
        top=min(box.top for box in boxes),
        right=boxes[-1].right,
        bottom=max(box.bottom for box in boxes),
    )


def _font(style: Style, size: float) -> ImageFont.FreeTypeFont:
    return _load_font(style, round(size, 1))


@lru_cache(maxsize=256)
def _load_font(style: Style, size: float) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONT_FILE), size, index=_FACES[style])
