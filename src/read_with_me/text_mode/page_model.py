"""A converted page: an ordered list of blocks, and the JSON it is stored and served as.

Boxes in the JSON are [x, y, width, height] as fractions of the page, like highlights.
Every word and picture has its number in reading order, from 0, as "item": highlights refer
to them by it. Nobody else may count them.
"""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any, Literal

from read_with_me.text_mode.geometry import Box
from read_with_me.text_mode.pdf_page import Segment, Word

PictureKind = Literal["figure", "table", "formula", "unsure", "page"]


@dataclass
class WordSpan:
    word: Word
    glued: bool = False  # follows the previous one without a space
    script: Literal["sub", "sup"] | None = None
    drop_hyphen: bool = False  # ends in a hyphen that only marked the line's end


@dataclass
class InlinePicture:
    """A fraction, a root or an unknown glyph inside a line."""

    box: Box
    words: list[Word]
    line_size: float
    line_baseline: float
    glued: bool = False


Span = WordSpan | InlinePicture


@dataclass
class TextBlock:
    kind: Literal["heading", "paragraph", "list_item"]
    spans: list[Span]
    level: int = 0  # 1 to 3 for a heading, 0 and up for the nesting of a list item
    marker: Word | None = None  # a list item's number or bullet; None if it was drawn
    boxed: bool = False  # inside a grey panel or a callout
    indented: bool = False
    small: bool = False


@dataclass
class CodeWord:
    word: Word
    spaces: int  # before it


@dataclass
class CodeBlock:
    lines: list[list[CodeWord]]
    boxed: bool = False


@dataclass
class PictureBlock:
    kind: PictureKind
    box: Box
    words: list[Word]
    caption: list[Span]
    caption_above: bool = False


Block = TextBlock | CodeBlock | PictureBlock


def words_of(blocks: list[Block]) -> Iterator[Word]:
    """Every word of the blocks, as often as it would be shown."""
    for block in blocks:
        if isinstance(block, CodeBlock):
            for line in block.lines:
                yield from (code_word.word for code_word in line)
            continue
        if isinstance(block, PictureBlock):
            yield from block.words
            spans = block.caption
        else:
            if block.marker:
                yield block.marker
            spans = block.spans
        for span in spans:
            if isinstance(span, InlinePicture):
                yield from span.words
            else:
                yield span.word


# Renders a part of the page; returns the picture's id and its size in pixels.
Render = Callable[[Box, PictureKind | Literal["inline"]], tuple[int, int, int]]


class PageJson:
    """Writes blocks as JSON, leaving out every flag that is false."""

    def __init__(self, width: float, height: float, body_size: float, render: Render) -> None:
        self._width = width
        self._height = height
        self._body_size = body_size
        self._render = render
        self._numbered = 0

    def block(self, block: Block) -> dict[str, Any]:
        if isinstance(block, PictureBlock):
            # In reading order, for the numbers.
            above = self._spans(block.caption) if block.caption_above else []
            picture = self._picture(block.box, block.words, block.kind)
            picture["width_em"] = round(block.box.width / self._body_size, 2)
            written: dict[str, Any] = {"type": "picture", "kind": block.kind, "picture": picture}
            if caption := above or self._spans(block.caption):
                written |= {"caption": caption, "caption_above": block.caption_above}
            return written
        if isinstance(block, CodeBlock):
            lines = [[self._code_word(word) for word in line] for line in block.lines]
            return {"type": "code", "lines": lines} | _flags(boxed=block.boxed)
        result: dict[str, Any] = {"type": block.kind}
        if block.kind != "paragraph":
            result["level"] = block.level
        if block.kind == "list_item":
            result["marker"] = self._marker(block.marker)
        return (
            result
            | _flags(boxed=block.boxed, indented=block.indented, small=block.small)
            | {"spans": self._spans(block.spans)}
        )

    def _spans(self, spans: list[Span]) -> list[dict[str, Any]]:
        result = []
        for span in spans:
            if isinstance(span, InlinePicture):
                picture = self._picture(span.box, span.words, "inline")
                picture["height_em"] = round(span.box.height / span.line_size, 2)
                # How far it reaches below the baseline.
                picture["drop_em"] = round((span.box.bottom - span.line_baseline) / span.line_size, 2)
                result.append({"picture": picture} | _flags(glued=span.glued))
                continue
            parts = _by_style(span.word.segments)
            for index, (text, style, box) in enumerate(parts):
                if span.drop_hyphen and index == len(parts) - 1:
                    text = text[:-1]
                item = self._item(text, box)
                item |= _flags(glued=span.glued or index > 0)
                if style:
                    item["style"] = style
                if span.script:
                    item["script"] = span.script
                result.append(item)
        return result

    def _code_word(self, item: CodeWord) -> dict[str, Any]:
        result = self._item(item.word.text, item.word.box)
        if item.spaces:
            result["spaces"] = item.spaces
        return result

    def _marker(self, word: Word | None) -> dict[str, Any] | None:
        """None stands for a plain bullet, drawn or from a font only the PDF has."""
        if word is None or word.unreadable:
            return None
        return self._item(word.text, word.box)

    def _picture(
        self, box: Box, words: list[Word], kind: PictureKind | Literal["inline"]
    ) -> dict[str, Any]:
        number, width, height = self._render(box, kind)
        text = " ".join(w.text for w in words)
        return {"id": number, "width": width, "height": height} | self._item(text, box)

    def _item(self, text: str, box: Box) -> dict[str, Any]:
        number = self._numbered
        self._numbered += 1
        return {"item": number, "text": text, "box": self._fractions(box)}

    def _fractions(self, box: Box) -> list[float]:
        return [
            round(box.left / self._width, 4),
            round(box.top / self._height, 4),
            round(box.width / self._width, 4),
            round(box.height / self._height, 4),
        ]


def _by_style(segments: list[Segment]) -> list[tuple[str, str, Box]]:
    """A word's parts that look different: text, style (any of b, i, c) and box."""
    parts: list[tuple[str, str, Box]] = []
    for segment in segments:
        style = (
            ("b" if segment.bold else "")
            + ("i" if segment.font.italic else "")
            + ("c" if segment.font.monospaced else "")
        )
        if parts and parts[-1][1] == style:
            text, _, box = parts[-1]
            parts[-1] = (text + segment.text, style, box.union(segment.box))
        else:
            parts.append((segment.text, style, segment.box))
    return parts


def _flags(**flags: bool) -> dict[str, bool]:
    return {name: True for name, value in flags.items() if value}
