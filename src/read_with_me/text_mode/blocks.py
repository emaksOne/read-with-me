"""Puts a page's lines and regions in reading order and joins lines into blocks."""

import re
from collections import Counter
from dataclasses import dataclass
from statistics import median
from typing import Literal

from read_with_me.text_mode.book_profile import PageMetrics
from read_with_me.text_mode.drawings import Drawings, Region
from read_with_me.text_mode.geometry import Box, bounds
from read_with_me.text_mode.lines import BULLET, NUMBER, SENTENCE_END, Line
from read_with_me.text_mode.page_model import (
    Block,
    CodeBlock,
    CodeWord,
    InlinePicture,
    PictureBlock,
    Span,
    TextBlock,
    WordSpan,
)
from read_with_me.text_mode.pdf_page import Word

_REFERENCE = re.compile(r"\[\d+\]")
_WEB_ADDRESS_AT_END = re.compile(r"(https?://|www\.)\S*$")
_CLOSING = re.compile(r"^[,.;:)]")
_CLOSING_MATH = re.compile(r"^[,.;)\]]")
# In points: how much of its surroundings a picture shows.
_PICTURE_MARGIN = 4


@dataclass
class _Draft:
    """A block of text while it collects lines."""

    kind: Literal["heading", "paragraph", "list_item", "code"]
    lines: list[Line]
    start: float = 0  # where its bullet or its text begins
    level: int = 0


def build_blocks(
    drawings: Drawings, lines: list[Line], page: PageMetrics, code_padding: float | None
) -> list[Block]:
    """code_padding is the usual distance between a code box's edge and its text, if known."""
    return _BlockBuilder(drawings, lines, page, code_padding).build()


class _BlockBuilder:
    def __init__(
        self, drawings: Drawings, lines: list[Line], page: PageMetrics, code_padding: float | None
    ) -> None:
        self._regions = drawings.regions
        self._panels = drawings.panels
        self._lines = lines
        self._page = page
        self._code_padding = code_padding
        captions = [line for region in drawings.regions for line in region.caption]
        self._inline_boxes = {
            line: [w.ink.grown(0.5) for w in line.words if w.unreadable]
            for line in lines + captions
        }
        for drawing in drawings.inline:
            if drawing.line in self._inline_boxes:
                self._inline_boxes[drawing.line].append(drawing.box)
        for line in lines:
            line.panel = self._panel_of(line)
        self._right_edges = {line.panel: self._right_edge(line.panel) for line in lines}

    def build(self) -> list[Block]:
        drafts = self._drafts()
        levels: list[float] = []
        for start in sorted(
            {round(d.start) for d in drafts if isinstance(d, _Draft) and d.kind == "list_item"}
        ):
            if not levels or start - levels[-1] > 0.8 * self._page.size:
                levels.append(start)
        blocks: list[Block] = []
        for draft in drafts:
            if isinstance(draft, Region):
                blocks.append(self._picture(draft))
            elif draft.kind == "code":
                blocks.append(self._code(draft.lines))
            else:
                if draft.kind == "list_item":
                    draft.level = max(
                        (i for i, start in enumerate(levels) if start <= draft.start + 1),
                        default=0,
                    )
                blocks.append(self._text(draft))
        return blocks

    # --- Reading order, and where a block ends

    def _drafts(self) -> list[_Draft | Region]:
        items: list[tuple[float, Line | Region]] = [(line.box.top, line) for line in self._lines]
        items += [(self._reading_position(region), region) for region in self._regions]
        items.sort(key=lambda item: item[0])
        drafts: list[_Draft | Region] = []
        current: _Draft | None = None
        for _, item in items:
            if isinstance(item, Region):
                drafts.append(item)
                current = None
                continue
            draft = self._next_draft(current, item)
            if draft is not current:
                drafts.append(draft)
                current = draft
            else:
                draft.lines.append(item)
        return drafts

    def _reading_position(self, region: Region) -> float:
        """From top to bottom, but a picture at the end of a line comes after that line."""
        beside = [
            line.box.top + 0.01
            for line in self._lines
            if region.box.height < 3 * self._page.size
            and line.box.right <= region.box.left + 2
            and region.box.top < line.box.middle < region.box.bottom
        ]
        return max([region.box.top, *beside])

    def _next_draft(self, current: _Draft | None, line: Line) -> _Draft:
        """The current block if the line continues it, otherwise a new one."""
        page = self._page
        above = current.lines[-1] if current else None
        spacing = line.baseline - above.baseline if above else float("inf")
        marked = self._is_list_item(current, line)
        start = line.drawn_bullet if line.drawn_bullet is not None else line.first.box.left

        if line.kind == "code" and not self._is_code_in_sentence(current, line, spacing):
            if (
                current
                and above
                and current.kind == "code"
                and above.panel == line.panel
                and spacing < 5 * line.size
            ):
                return current
            return _Draft("code", [line])

        if line.kind == "heading" or (
            line.kind == "other"
            and line.size > 1.15 * page.size
            and line.first.font.family == page.family
        ):
            if (
                current
                and above
                and current.kind == "heading"
                and abs(line.size - above.size) < 0.3
                and spacing < 1.75 * line.size
                and not marked
                and above.box.right > page.left + 0.6 * page.column
            ):
                return current
            if (
                marked
                and page.is_body_size(line.size)
                and (line.drawn_bullet is not None or BULLET.match(line.first.text))
            ):
                return _Draft("list_item", [line], start)
            level = 1 if line.size > 1.5 * page.size else 2 if line.size > 1.2 * page.size else 3
            return _Draft("heading", [line], level=level)

        if marked:
            return _Draft("list_item", [line], start)
        if (
            current
            and current.kind in ("paragraph", "list_item")
            and self._continues_text(current, line, spacing)
        ):
            return current
        return _Draft("paragraph", [line], line.box.left)

    def _is_list_item(self, current: _Draft | None, line: Line) -> bool:
        if line.drawn_bullet is not None:
            return True
        if len(line.words) < 2:
            return False
        if BULLET.match(line.first.text):
            return True
        return (
            NUMBER.match(line.first.text) is not None
            and line.words[1].box.left - self._page.left > self._page.size
            and not self._is_mid_sentence(current, line)
        )

    def _is_mid_sentence(self, current: _Draft | None, line: Line) -> bool:
        """Whether the line goes on with a sentence that filled the line above, so that a
        number at its start is just a number."""
        page = self._page
        if current is None or current.kind not in ("paragraph", "list_item"):
            return False
        above = current.lines[-1]
        in_numbered_item = current.kind == "list_item" and NUMBER.match(current.lines[0].first.text)
        return (
            not in_numbered_item
            and abs(line.box.left - above.box.left) < 2
            and line.baseline - above.baseline < 1.25 * page.line_pitch
            and not SENTENCE_END.search(above.last.text)
            and above.box.right > self._right_edge_of(line) - 0.15 * page.column
        )

    def _is_code_in_sentence(self, current: _Draft | None, line: Line, spacing: float) -> bool:
        """A line of nothing but code names, inside a paragraph and without its own box."""
        if current is None or current.kind not in ("paragraph", "list_item"):
            return False
        in_code_box = any(
            panel.top - 2 <= line.box.middle <= panel.bottom + 2
            and all(
                other.kind == "code"
                for other in self._lines
                if panel.top <= other.box.middle <= panel.bottom
            )
            for panel in self._panels
        )
        return (
            not in_code_box
            and spacing < 1.25 * self._page.line_pitch
            and line.panel == current.lines[-1].panel
            and line.size > 0.75 * self._page.size
        )

    def _continues_text(self, current: _Draft, line: Line, spacing: float) -> bool:
        page = self._page
        above = current.lines[-1]
        if line.panel != above.panel:
            return False
        # Code names inside a line are set smaller, so they don't count.
        size = max((w.size for w in line.words if not w.monospaced), default=line.size)
        starts_with_code = line.first.monospaced and line.size > 0.75 * page.size
        same_size = (
            page.is_body_size(size)
            and page.is_body_size(above.size)
            or abs(line.size - above.size) < 0.12 * page.size
            or starts_with_code
            or page.is_body_size(line.size)
            and page.is_body_size(above.size)
        )
        if not same_size or self._ended_short(above, line):
            return False

        opening = current.lines[0]
        in_reference = _REFERENCE.match(opening.first.text)
        if (
            in_reference
            and _REFERENCE.match(line.first.text)
            and SENTENCE_END.search(above.last.text)
        ):
            return False
        pitch = (
            page.line_pitch if page.is_body_size(size) or starts_with_code else 1.45 * line.size
        )
        if in_reference:
            pitch = max(pitch, 1.75 * line.size)
        if spacing > 1.25 * pitch + (1.5 if line.size < above.size else 0):
            return False

        text_left = opening.first.box.left
        if current.kind == "list_item" and opening.drawn_bullet is None:
            text_left = opening.words[1].box.left
        indent = line.box.left - text_left
        return indent <= 0.8 * page.size and (
            current.kind != "list_item" or -indent <= 0.8 * page.size
        )

    def _ended_short(self, above: Line, line: Line) -> bool:
        """Whether the line above was the last one of its paragraph: the next line's first
        word would have fitted into it."""
        page = self._page
        last, first = above.last.text, line.first
        room = self._right_edge_of(line) - above.box.right
        needed = first.box.width + 0.28 * line.size
        ends_sentence = SENTENCE_END.search(last) is not None
        # "**Interviewer**: ..." after a finished sentence starts a paragraph, however full
        # the line above is.
        ending = next((w.text for w in line.words if w.text[-1:] in (":", ".", "?")), "")
        next_speaker = (
            first.bold and not above.last.bold and ends_sentence and ending.endswith(":")
        )
        if next_speaker:
            return True
        return (
            (ends_sentence or room > needed + 0.2 * page.column)
            and room > needed + 0.5 * page.size
            and not (first.text[:1].islower() and not ends_sentence)
            and not last.endswith(",")
        )

    def _panel_of(self, line: Line) -> int | None:
        """The smallest box behind the line."""
        around = [
            (panel.height, index)
            for index, panel in enumerate(self._panels)
            if panel.top - 3 <= line.box.middle <= panel.bottom + 3
            and panel.left - 3 <= line.box.left
        ]
        return min(around)[1] if around else None

    def _right_edge(self, panel: int | None) -> float:
        """How far full lines reach, inside a box or outside of all."""
        ends = [line.box.right for line in self._lines if line.panel == panel and line.kind == "body"]
        return max(ends) if len(ends) > 3 else max([*ends, self._page.right])

    def _right_edge_of(self, line: Line) -> float:
        return self._right_edges[line.panel]

    # --- From drafts to finished blocks

    def _picture(self, region: Region) -> PictureBlock:
        return PictureBlock(
            kind=region.kind,
            box=self._with_margin(region.box),
            words=region.words,
            caption=self._spans(region.caption),
            caption_above=region.caption_above,
        )

    def _with_margin(self, box: Box) -> Box:
        """The box with a margin that stops before the neighbouring text."""
        above = max((n.box.bottom for n in self._lines if n.box.bottom <= box.top + 3), default=0)
        below = min(
            (n.box.top for n in self._lines if n.box.top >= box.bottom - 3),
            default=self._page.height,
        )
        return Box(
            max(0, box.left - _PICTURE_MARGIN),
            max(0, box.top - _PICTURE_MARGIN, min(above - 1, box.top - 1)),
            min(self._page.width, box.right + _PICTURE_MARGIN),
            min(self._page.height, box.bottom + _PICTURE_MARGIN, max(below + 1, box.bottom + 1)),
        )

    def _text(self, draft: _Draft) -> TextBlock:
        assert draft.kind != "code"
        page, first = self._page, draft.lines[0]
        boxed = first.panel is not None
        marker = None
        words = [line.words for line in draft.lines]
        if draft.kind == "list_item" and first.drawn_bullet is None:
            marker, words[0] = first.first, first.words[1:]
        paragraph = draft.kind == "paragraph"
        return TextBlock(
            kind=draft.kind,
            spans=self._spans(draft.lines, words),
            level=draft.level,
            marker=marker,
            boxed=boxed,
            indented=paragraph and not boxed and draft.start > page.left + 1.2 * page.size,
            small=paragraph and first.size < 0.9 * page.size,
        )

    def _spans(self, lines: list[Line], words: list[list[Word]] | None = None) -> list[Span]:
        """The words of the lines as running text; words leaves some of them out."""
        spans: list[Span] = []
        before: Word | None = None
        for line, line_words in zip(lines, words or [line.words for line in lines]):
            pictures = _merge_overlapping(self._inline_boxes.get(line, []))
            drawn: dict[Box, list[Word]] = {}
            at_line_start = True
            for word in line_words:
                picture = next(
                    (p for p in pictures if p.left - 1 <= word.box.center <= p.right + 1), None
                )
                if picture in drawn:
                    drawn[picture].append(word)
                    before = word
                    continue
                glued = before is not None and not at_line_start and _is_glued(before, word, line)
                if picture is not None:
                    drawn[picture] = [word]
                    span: Span = InlinePicture(
                        picture, drawn[picture], line.size, line.baseline, glued
                    )
                else:
                    span = WordSpan(word, glued, _script(word, line))
                    if at_line_start and spans and isinstance(spans[-1], WordSpan):
                        self._join_across_lines(spans[-1], span)
                spans.append(span)
                before, at_line_start = word, False
            for span in spans:
                if isinstance(span, InlinePicture) and span.box in drawn:
                    span.box = bounds([span.box, *(w.ink for w in span.words)])
        return spans

    def _join_across_lines(self, last: WordSpan, first: WordSpan) -> None:
        """Glues a word or a web address that was split at the line's end."""
        before, after = last.word.text, first.word.text
        if re.search(r"\w[-\u00ad]$", before) and re.match(r"\w", after):
            first.glued = True
            last.drop_hyphen = self._is_typesetting_hyphen(before, after)
        elif (
            _WEB_ADDRESS_AT_END.search(before)
            and last.word.color == first.word.color
            and (not before.endswith(".") or after[0].islower())
        ):
            first.glued = True

    def _is_typesetting_hyphen(self, before: str, after: str) -> bool:
        """Whether the hyphen only marks the line's end, unlike the one in
        "decision-making". The way the book writes the word elsewhere decides."""
        if before.endswith("\u00ad"):
            return True
        start = re.search(r"([A-Za-z]+(?:-[A-Za-z]+)*)-$", before)
        end = re.match(r"[a-z][A-Za-z]*", after)
        if not start or not end:
            return False
        first, second = start[1].lower(), end[0].lower()
        counts = self._page.profile.word_counts
        return counts[first.split("-")[-1] + second] > counts[f"{first}-{second}"]

    def _code(self, lines: list[Line]) -> CodeBlock:
        """Keeps line breaks, indentation and blank lines. Columns are counted from the
        character positions, as the PDF may not contain the spaces."""
        steps = [
            (w.last_origin - w.first_origin) / (len(w.text) - 1)
            for line in lines
            for w in line.words
            if len(w.text) > 3 and w.monospaced
        ]
        step = (median(steps) if steps else 0) or 0.6 * lines[0].size
        left = min(line.first.first_origin for line in lines)
        usual_left = self._usual_code_left(lines[0])
        if usual_left is not None and left - usual_left > 1.5 * step:
            left = usual_left  # continued from the previous page, already indented
        spacings = [below.baseline - line.baseline for line, below in zip(lines, lines[1:])]
        pitch = min(
            (s for s in spacings if s > 0.9 * lines[0].size), default=1.2 * lines[0].size
        )
        rows: list[list[CodeWord]] = []
        above: Line | None = None
        for line in lines:
            if above:
                blank = round((line.baseline - above.baseline) / pitch) - 1
                rows += [[] for _ in range(min(3, blank))]
            row, column = [], 0
            for word in line.words:
                earliest = column + (1 if column and word.after_space else 0)
                at = max(round((word.first_origin - left) / step), earliest)
                row.append(CodeWord(word, at - column))
                column = at + len(word.text)
            rows.append(row)
            above = line
        return CodeBlock(rows, boxed=lines[0].panel is not None)

    def _usual_code_left(self, line: Line) -> float | None:
        edges = [
            panel.left
            for panel in self._panels
            if panel.top - 3 <= line.box.middle <= panel.bottom + 3
            and panel.left - 3 <= line.box.left
        ]
        if not edges or self._code_padding is None:
            return None
        return max(edges) + self._code_padding


def _is_glued(before: Word, word: Word, line: Line) -> bool:
    """Whether two words of one line have no space between them."""
    if not word.after_space and word.box.left - before.box.right < 0.22 * line.size:
        return True
    if before.monospaced and not word.monospaced:
        return _CLOSING.match(word.text) is not None
    # Formulas are spaced by position, often with a little room around punctuation.
    return (before.mathematical or word.mathematical) and (
        _CLOSING_MATH.match(word.text) is not None or before.text.endswith(("(", "["))
    )


def _script(word: Word, line: Line) -> Literal["sub", "sup"] | None:
    shift = word.baseline - line.baseline
    smaller = word.size < 0.82 * line.size or (
        word.size < 0.95 * line.size and abs(shift) > 0.15 * line.size
    )
    if not smaller or word.monospaced:
        return None
    if shift > 0.08 * line.size:
        return "sub"
    return "sup" if shift < -0.12 * line.size else None


def _merge_overlapping(boxes: list[Box]) -> list[Box]:
    merged: list[Box] = []
    for box in sorted(boxes):
        if merged and box.left < merged[-1].right + 2:
            merged[-1] = merged[-1].union(box)
        else:
            merged.append(box)
    return merged
