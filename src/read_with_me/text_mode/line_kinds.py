"""What each line on a page is: body text, a heading, code, a formula, a caption..."""

import re
from collections import Counter
from collections.abc import Sequence

from read_with_me.text_mode.book_profile import PageMetrics
from read_with_me.text_mode.lines import (
    CAPTION,
    COLUMN_GAP,
    OPERATOR,
    RUNNING_TEXT,
    SENTENCE_END,
    Line,
    LineKind,
)
from read_with_me.text_mode.pdf_page import Font, Shape

_CAPTION_WITH_COLON = re.compile(r"^(figure|table|listing)\s*\d[\d.]*:", re.I)
_MAX_CAPTION_LENGTH = 220
_MAX_HEADING_LENGTH = 120


def classify_lines(lines: list[Line], shapes: Sequence[Shape], page: PageMetrics) -> None:
    """Sets every line's kind, and joins stray fragments to the line they overlap."""
    for line in lines:
        line.kind = _kind(line, page)
    _find_captions_and_headings(lines, page)
    _find_drawing_labels(lines, shapes, page)
    _join_fragments(lines, page)


def _kind(line: Line, page: PageMetrics) -> LineKind:
    first, box, text = line.first, line.box, line.text
    if line.code_share() > 0.8:
        return "code"
    if len(text) < _MAX_CAPTION_LENGTH and (
        _CAPTION_WITH_COLON.match(text)
        or CAPTION.match(text)
        and (not page.is_body_size(line.size) or box.left > page.left + 8 or first.bold)
    ):
        return "caption"
    if line.widest_gap(skip_marker=True) > COLUMN_GAP * line.size:
        return "columns"
    if _is_formula(line, page):
        return "math"
    in_body_font = line.family == page.family
    body_or_heading: LineKind = (
        "heading"
        if all(w.bold for w in line.words) and len(text) < _MAX_HEADING_LENGTH
        else "body"
    )
    if in_body_font and page.is_body_size(line.size) and _starts_near_margin(line, page):
        return body_or_heading
    if in_body_font and line.size > 1.06 * page.size and box.left < page.left + 0.3 * page.column:
        return "heading"
    if line.math_share() > 0.5 and _starts_near_margin(line, page):
        return "body" if box.left < page.left + 3 * page.size else "math"
    small_print = box.left < page.left + page.size or (
        box.left < page.left + 2.5 * page.size and len(text) > 12
    )
    return body_or_heading if in_body_font and small_print else "other"


def _is_formula(line: Line, page: PageMetrics) -> bool:
    """Mathematics on a line of its own: set in from both margins, with few plain words."""
    if line.drawn_bullet is not None or line.starts_with_marker:
        return False
    if (
        line.box.left <= page.left + 0.12 * page.column
        or line.box.right >= page.right - 0.05 * page.column
    ):
        return False
    if line.math_share() <= 0.15 and not (OPERATOR.search(line.text) and len(line.words) < 25):
        return False
    plain = [w for w in line.words if not w.mathematical and re.search(r"[A-Za-z]{3}", w.text)]
    return len(plain) <= 6


def _starts_near_margin(line: Line, page: PageMetrics) -> bool:
    long = line.box.width > 0.4 * page.column or line.drawn_bullet is not None
    indent = 0.3 * page.column if long else 4.5 * page.size
    return page.left - 4 <= line.box.left <= page.left + indent


def _find_captions_and_headings(lines: list[Line], page: PageMetrics) -> None:
    """Kinds that show only in comparison with the neighbouring lines."""
    main_font = _main_font(lines)
    for index, line in enumerate(lines):
        above = lines[index - 1] if index else None
        below = lines[index + 1] if index + 1 < len(lines) else None
        if line.kind in ("body", "other") and _is_unnumbered_caption(line, page):
            line.kind = "caption"
        if above and above.kind == "caption" and _continues_caption(above, line, page):
            line.kind = "caption"
        # A heading of body size, set in another weight of a font without a name.
        if (
            line.kind == "body"
            and main_font is not None
            and main_font.nameless
            and line.drawn_bullet is None
            and line.box.left < page.left + 3
            and line.box.right < page.left + 0.6 * page.column
            and not SENTENCE_END.search(line.text)
            and all(
                s.font.nameless and s.font != main_font for w in line.words for s in w.segments
            )
            and (not above or line.baseline - above.baseline > 1.3 * page.line_pitch)
            and (not below or below.baseline - line.baseline > 1.15 * page.line_pitch)
        ):
            line.kind = "heading"


def _main_font(lines: list[Line]) -> Font | None:
    fonts: Counter[Font] = Counter()
    for line in lines:
        for word in line.words:
            for segment in word.segments:
                fonts[segment.font] += len(segment.text)
    return fonts.most_common(1)[0][0] if fonts else None


def looks_like_caption(line: Line, page: PageMetrics) -> bool:
    """Small print that is centred or fills the width."""
    centred = (
        abs(line.box.center - (page.left + page.right) / 2) < 0.08 * page.column
        and line.box.left > page.left + 4
    )
    return (
        line.size < 0.93 * page.size
        and line.family == page.family
        and len(line.words) >= 3
        and (centred or line.box.width > 0.9 * page.column)
    )


def _is_unnumbered_caption(line: Line, page: PageMetrics) -> bool:
    """In a book without "Figure 3", what looks like a caption is one, unless it is tiny."""
    return (
        not page.numbered_captions
        and line.size > 0.6 * page.size
        and looks_like_caption(line, page)
    )


def _continues_caption(above: Line, line: Line, page: PageMetrics) -> bool:
    spacing = 2.6 if line.size < 0.93 * page.size else 1.95
    return (
        abs(line.size - above.size) < 0.3
        and 0 < line.baseline - above.baseline < spacing * line.size
        and not (page.is_body_size(line.size) and line.kind == "body")
        and line.first.font.name == above.last.font.name
    )


def _find_drawing_labels(
    lines: list[Line], shapes: Sequence[Shape], page: PageMetrics
) -> None:
    """Small text between a figure's caption and the body text above it labels the figure."""
    for index, caption in enumerate(lines):
        if caption.kind != "caption" or caption.text.lower().startswith(("table", "listing")):
            continue
        start = index
        while start > 0 and not _ends_drawing(lines[start - 1], page):
            start -= 1
        top = lines[start - 1].box.bottom if start else 0
        if any(
            s.box.height > 3 and s.box.top > top - 2 and s.box.bottom < caption.box.top + 2
            for s in shapes
        ):
            for line in lines[start:index]:
                line.in_drawing = line.kind != "math"
                if line.kind in RUNNING_TEXT:
                    line.kind = "other"


def _ends_drawing(line: Line, page: PageMetrics) -> bool:
    return line.kind in ("code", "caption") or (
        line.size > 0.96 * page.size and line.kind in RUNNING_TEXT
    )


def _join_fragments(lines: list[Line], page: PageMetrics) -> None:
    """A small piece that overlaps a body line within its width is a part of that line."""
    for fragment in list(lines):
        if fragment.kind not in ("other", "math") and len(fragment.text) > 3:
            continue
        for line in lines:
            overlap = min(fragment.box.bottom, line.box.bottom) - max(
                fragment.box.top, line.box.top
            )
            if (
                line is not fragment
                and line.kind in RUNNING_TEXT
                and len(line.words) > 3
                and overlap > 0.2 * fragment.box.height
                and line.box.left <= fragment.box.left
                and fragment.box.right <= line.box.right + 2 * page.size
                and fragment.size < 0.95 * line.size
            ):
                line.absorb(fragment.words)
                lines.remove(fragment)
                break
