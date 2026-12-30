"""Redrawing a scanned page: which lines can be drawn as real text, where and how, and the
page image without their old pixels.

A line that cannot be matched to its ink with confidence is "hard": it keeps its pixels, and
only its text is known.
"""

import logging
import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, replace
from typing import NamedTuple

import numpy as np
from numpy.typing import NDArray

from read_with_me.badge_finder import snap_to_ring
from read_with_me.blank_marks import place_marks_after_blanks
from read_with_me.box import Box
from read_with_me.line_finder import FoundLine
from read_with_me.line_fitting import (
    INK_CONTRAST,
    PIXELS_PER_POINT,
    Fit,
    Margin,
    Mask,
    NotDrawable,
    PagePixels,
    Pixels,
    contrast,
    fit_words,
)
from read_with_me.page_correction import Correction, MissedLine
from read_with_me.processed_pages import Badge, Line, PageContent
from read_with_me.run_layout import runs_to_draw
from read_with_me.typeface import BLANK, Token, is_mark, parse_tokens, text_of, without_tags

# Lines ending further than this above or below their start are tilted. In points.
_MAX_DROP = 6
# Tried in this order: the recognizer's box can cut letters or take in other lines.
_MARGINS = (
    Margin(2, 4),
    Margin(2, 3),
    Margin(5, 4),
    Margin(5, 3),
    Margin(2, 2.25),
    Margin(0, 3),
    Margin(-1, 3),
)
_RETRY_MARGINS = (Margin(2, 3.5), Margin(6, 3.5), Margin(2, 3), Margin(6, 3))
# Claude's box of a missed line is an estimate. It can be this many line heights too high or
# too low, and some points too far left or right.
_MAX_SHIFT = 1.5
_ESTIMATE_MARGINS = (Margin(3, 3.5), Margin(8, 3.5), Margin(14, 3.5))
# Marks that Claude reads right after a blank although the recognizer's box ends before it.
_LOOSE_MARKS = set(".,;:?!…")

log = logging.getLogger(__name__)


class _Font(NamedTuple):
    """The font size of a line, and how many characters it was measured on."""

    size: float
    character_count: int


@dataclass(frozen=True)
class KnownText:
    """What earlier processing found out about the type on the page. It helps to read a
    small area, which has few lines to learn from."""

    fonts: Sequence[_Font] = ()
    line_heights: Sequence[float] = ()

    @classmethod
    def of(cls, page: PagePixels, lines: Sequence[Line]) -> "KnownText":
        return cls(
            fonts=[
                _Font(line.runs[0].size * page.height, len(re.sub(r"[\s_]", "", line.text)))
                for line in lines
                if line.runs
            ],
            line_heights=[line.box.height for line in lines],
        )


@dataclass
class PrintedLine:
    number: int  # as in the request to Claude; missed lines get the next ones
    found: FoundLine
    text: str  # without tags
    tokens: list[Token]
    plain: bool  # as Claude says
    fit: Fit | None = None  # None: the line is hard

    @property
    def is_lone_mark(self) -> bool:
        words = [token for token in self.tokens if token]
        return len(words) == 1 and is_mark(words[0])


def redraw_page(
    pixels: Pixels, found: Sequence[FoundLine], correction: Correction
) -> tuple[Pixels, PageContent]:
    """The page image without the text to redraw, and what to draw on it."""
    badges = [replace(badge, box=snap_to_ring(pixels, badge.box)) for badge in correction.badges]
    page = PagePixels(pixels, [badge.box for badge in badges])
    lines = read_lines(page, found, correction)
    content = PageContent(
        lines=[describe(page, line) for line in lines],
        badges=[Badge(box=b.box, tracks=list(b.tracks)) for b in badges if b.tracks],
    )
    return paint_over(page.pixels, _fits(lines)), content


def read_lines(
    page: PagePixels,
    found: Sequence[FoundLine],
    correction: Correction,
    known: KnownText = KnownText(),
) -> list[PrintedLine]:
    """The lines that are printed there, in reading order, matched to their ink as far as
    that is possible."""
    lines = [
        PrintedLine(number, line, without_tags(read.text), parse_tokens(read.text), read.plain)
        for number, (line, read) in enumerate(zip(found, correction.lines, strict=True), 1)
        if read.text
    ]
    _fit_lines(page, lines, known)
    lines = _attach_lone_marks(page, lines)
    for line in lines:
        if line.fit:
            place_marks_after_blanks(page, line.fit, line.tokens)
    for missed in correction.missed:
        _add_missed_line(page, lines, missed, known)
    _give_up_lines_with_old_ink(page, lines)
    _even_out_sizes(_fits(lines), known)
    return list(_in_reading_order(page, lines))


def _fits(lines: Sequence[PrintedLine]) -> list[Fit]:
    return [line.fit for line in lines if line.fit]


# --- matching the lines to their ink ---


def _fit_lines(page: PagePixels, lines: Sequence[PrintedLine], known: KnownText) -> None:
    """First each line on its own. The good ones show which font sizes the page has; with
    these, the others get a second chance."""
    drawable = [
        line for line in lines if line.plain and any(line.tokens) and not line.is_lone_mark
    ]
    for line in drawable:
        line.fit = _first_fit(page, line, _around_box(page, line))
    fonts = _fonts(lines, known)
    if not fonts:
        return
    sizes = _common_sizes(fonts)
    line_height = _line_height(lines, known)
    for line in drawable:
        if not line.fit:
            line.fit = _first_fit(page, line, _near_box(page, line, lines, line_height), sizes)
    body_size = float(np.median([font.size for font in _fonts(lines, known)]))
    for line in drawable:
        # Few letters say little about their size: they must fit the usual one too.
        if (
            line.fit
            and line.fit.character_count <= 3
            and abs(line.fit.size / body_size - 1) > 0.3
        ):
            line.fit = _first_fit(
                page, line, _around_box(page, line), [body_size]
            ) or _first_fit(page, line, _near_box(page, line, lines, line_height), sizes)


def _first_fit(
    page: PagePixels,
    line: PrintedLine,
    places: Sequence[tuple[Box, Margin]],
    sizes: Sequence[float] | None = None,
    check_letters: bool = False,
) -> Fit | None:
    reason = "it is tilted"
    for words in _word_choices(line.tokens):
        for box, margin in places:
            try:
                return fit_words(page, box, margin, line.tokens, words, sizes, check_letters)
            except NotDrawable as error:
                reason = str(error)
    log.info("Line %d is not drawn yet: %s", line.number, reason)
    return None


def _word_choices(tokens: Sequence[Token]) -> list[list[int]]:
    """Which of the tokens to look for: first without the marks that may be outside the box
    (see place_marks_after_blanks), then all words."""
    words = [index for index, token in enumerate(tokens) if token]

    def may_be_outside(index: int) -> bool:
        word = tokens[index]
        neighbours = (*tokens[max(index - 1, 0) : index], *tokens[index + 1 : index + 2])
        return (
            word is not None
            and set(text_of(word)) <= _LOOSE_MARKS
            and (index in (0, len(tokens) - 1) or None in neighbours)
        )

    inside = [index for index in words if not may_be_outside(index)]
    return [words] if len(inside) in (0, len(words)) else [inside, words]


def _around_box(page: PagePixels, line: PrintedLine) -> list[tuple[Box, Margin]]:
    if line.found.drop * page.height > _MAX_DROP * PIXELS_PER_POINT:
        return []
    return [(line.found.box, margin) for margin in _MARGINS]


def _near_box(
    page: PagePixels, line: PrintedLine, lines: Sequence[PrintedLine], height: float
) -> list[tuple[Box, Margin]]:
    """The recognizer's box, and boxes one line high inside it: around a tilted reading of a
    level line it is much too high."""
    left, top, right, bottom = line.found.box
    boxes = []
    if line.found.box.height < 1.8 * height and _around_box(page, line):
        boxes.append(line.found.box)
    for y in np.arange(top, max(bottom - height, top) + 1e-6, height / 4):
        boxes.append(Box(left, float(y), right, float(y) + height))

    def is_taken(box: Box) -> bool:
        return any(
            other is not line
            and other.found.box.is_above_or_below(box)
            and abs(other.found.box.middle - box.middle) < height / 2
            for other in lines
        )

    return [
        (box, margin)
        for box in boxes
        if box == line.found.box or not is_taken(box)
        for margin in _RETRY_MARGINS
    ]


def _line_height(lines: Sequence[PrintedLine], known: KnownText) -> float:
    return float(np.median([line.found.box.height for line in lines] + [*known.line_heights]))


def _fonts(lines: Sequence[PrintedLine], known: KnownText) -> list[_Font]:
    return [_Font(fit.size, fit.character_count) for fit in _fits(lines)] + [*known.fonts]


# --- lines the recognizer missed ---


def _add_missed_line(
    page: PagePixels, lines: list[PrintedLine], missed: MissedLine, known: KnownText
) -> None:
    """Puts the line in its place among the others, unless it repeats one of them. The ink
    decides: what fits ink that no other line uses is no repetition."""
    left, top, right, bottom = missed.box
    line = PrintedLine(
        number=max((other.number for other in lines), default=0) + 1,
        found=FoundLine(missed.text, ((left, top), (right, top), (right, bottom), (left, bottom))),
        text=without_tags(missed.text),
        tokens=parse_tokens(missed.text),
        plain=missed.plain,
    )
    if not any(token and not is_mark(token) for token in line.tokens):
        _add_missed_mark(page, lines, line)
        return
    fonts = _fonts(lines, known)
    line_height = _line_height(lines or [line], known)
    if line.plain and fonts:
        free = page.without(_ink_in_use(page, lines))
        places = _near_estimate(missed.box, line_height)
        sizes = _common_sizes(fonts)
        line.fit = _first_fit(free, line, places, sizes, check_letters=True)
        if line.fit:
            # The estimate may have cut off a full stop or an accent. Now the place is known.
            exact = [(box_of(page, line), margin) for margin in _ESTIMATE_MARGINS]
            line.fit = _first_fit(free, line, exact, sizes, check_letters=True)
        if line.fit:
            place_marks_after_blanks(free, line.fit, line.tokens)
    others = [(other.text, other.found.box) for other in lines]
    if not line.fit and repeats_a_line(line.text, missed.box, others, line_height):
        return
    boxes = [box_of(page, other) for other in lines]
    aspect = page.height / page.width
    lines.insert(place_in_order(box_of(page, line), boxes, line_height, aspect), line)


def _add_missed_mark(
    page: PagePixels, lines: Sequence[PrintedLine], mark: PrintedLine
) -> None:
    """Joins a missed mark after a blank to its line, if it is really printed there."""
    owner = _line_ended_by(page, mark, lines)
    if not owner or not owner.fit or owner.text.endswith(mark.text):
        return
    text, tokens = owner.text, owner.tokens
    _attach(owner, mark)
    place_marks_after_blanks(page, owner.fit, owner.tokens)
    if all(word.token != len(owner.tokens) - 1 for word in owner.fit.words):
        owner.text, owner.tokens = text, tokens


def _ink_in_use(page: PagePixels, lines: Sequence[PrintedLine]) -> Mask:
    """The ink of drawn lines, and all of the box of the others."""
    used = np.zeros((page.height, page.width), bool)
    for line in lines:
        if line.fit:
            for patch in line.fit.patches:
                patch.fill(used, True)
        else:
            box = line.found.box
            used[box.rows(page.height, after=1), box.columns(page.width, after=1)] = True
    return used


def _near_estimate(box: Box, line_height: float) -> list[tuple[Box, Margin]]:
    """Boxes of a line's height around Claude's box, the nearest first."""
    shifts = sorted(np.arange(-_MAX_SHIFT, _MAX_SHIFT + 0.01, 0.25), key=abs)
    tops = [box.middle + (float(shift) - 0.5) * line_height for shift in shifts]
    return [
        (Box(box.left, top, box.right, top + line_height), margin)
        for top in tops
        for margin in _ESTIMATE_MARGINS
    ]


def words_in(text: str) -> str:
    """The words without case and punctuation, each between two spaces."""
    return " " + " ".join(re.findall(r"\w+", text.casefold())) + " "


def repeats_a_line(
    text: str, box: Box, others: Sequence[tuple[str, Box]], line_height: float
) -> bool:
    """Whether a line near it has the same words, or has them among others."""
    return any(
        words_in(text) in words_in(other_text)
        and abs(other_box.middle - box.middle) < 2 * line_height
        and other_box.is_above_or_below(box)
        for other_text, other_box in others
    )


def place_in_order(box: Box, others: Sequence[Box], line_height: float, aspect: float) -> int:
    """After the line it continues: the one just before it on its level, else the nearest
    one above it in its column. The first line of a column goes before the next one in it;
    others go after any line before them on their level. aspect is the page's
    height / width."""
    before, above = [], []  # (distance as a fraction of the page height, index)
    for index, other in enumerate(others):
        rise = box.middle - other.middle
        if abs(rise) < line_height / 2:
            if other.left < box.left:
                before.append(((box.left - other.right) / aspect, index))
        elif rise > 0 and other.is_above_or_below(box):
            above.append((rise, index))
    near = 3 * line_height
    for candidates in (before, above):
        if candidates and min(candidates)[0] < near:
            return min(candidates)[1] + 1
    below = [
        (other.middle - box.middle, index)
        for index, other in enumerate(others)
        if other.middle - box.middle > line_height / 2 and other.is_above_or_below(box)
    ]
    # With several lines between them, the one before is in another column, not in a table.
    if before and below and min(below)[0] < near and min(below)[1] - min(before)[1] > 2:
        return min(below)[1]
    for candidates in (before, above):
        if candidates:
            return min(candidates)[1] + 1
    # Nothing leads to it: before the first line that is lower.
    lower = (index for index, other in enumerate(others) if other.middle > box.middle)
    return next(lower, len(others))


# --- punctuation after blanks ---


def _attach_lone_marks(page: PagePixels, lines: Sequence[PrintedLine]) -> list[PrintedLine]:
    """The mark after a blank is sometimes found as a line of its own ("___?"). Joins it to
    the line it ends."""
    rest = []
    for line in lines:
        owner = _line_ended_by(page, line, lines)
        if owner and line.plain:
            _attach(owner, line)
        else:
            rest.append(line)
    return rest


def _line_ended_by(
    page: PagePixels, mark: PrintedLine, lines: Sequence[PrintedLine]
) -> PrintedLine | None:
    """The line on the level of a blank with a mark that ends nearest before them."""
    if not mark.is_lone_mark or mark.tokens[0] is not None:
        return None
    x = mark.found.box.left * page.width
    y = mark.found.box.middle * page.height
    ends = [
        (line.fit.x1, index)
        for index, line in enumerate(lines)
        if line.fit
        and line.fit.baseline - 0.9 * line.fit.size < y
        and y < line.fit.baseline + 0.35 * line.fit.size
        and line.fit.words[-1].x0 < x
    ]
    return lines[max(ends)[1]] if ends else None


def _attach(owner: PrintedLine, mark: PrintedLine) -> None:
    if owner.tokens[-1] is None:  # the same blank
        owner.tokens = owner.tokens[:-1]
        owner.text = owner.text.removesuffix(BLANK).rstrip()
    owner.tokens = owner.tokens + mark.tokens
    owner.text += " " + mark.text


# --- the cleaned image ---


def paint_over(pixels: Pixels, fits: Sequence[Fit]) -> Pixels:
    """The image of the page without the old text of these lines."""
    cleaned = pixels.copy()
    for fit in fits:
        for patch in fit.patches:
            patch.fill(cleaned, fit.background)
    return cleaned


def _give_up_lines_with_old_ink(page: PagePixels, lines: Sequence[PrintedLine]) -> None:
    """Old ink around the new text would look like dirt, or be a letter that is in the ink
    but not in the text. Such a line is hard after all."""
    cleaned = paint_over(page.pixels, _fits(lines))
    for line in lines:
        if line.fit and _has_old_ink(page, cleaned, line.fit):
            log.info("Line %d keeps its pixels: old ink is left around it", line.number)
            line.fit = None


def _has_old_ink(page: PagePixels, cleaned: Pixels, fit: Fit) -> bool:
    size = fit.size
    rows = _rows_of_background(cleaned, fit)

    def seen(x0: int, x1: int) -> NDArray[np.float64]:
        return contrast(cleaned[rows, x0:x1], fit.background)

    for word in fit.words:
        # Rules are no old ink, if they go on beside the word: a letter can look like one.
        reach = int(0.8 * size)
        goes_on = page.rules[rows, max(word.x0 - reach, 0) : word.x0].all(axis=1) | (
            page.rules[rows, word.x1 : word.x1 + reach].all(axis=1)
        )
        rules = page.rules[rows, word.x0 : word.x1] & goes_on[:, None]
        if ((seen(word.x0, word.x1) > INK_CONTRAST) & ~rules).sum() > 2:
            return True
    reach = int(0.5 * size)
    for x0, x1 in ((max(fit.x0 - reach, 0), fit.x0), (fit.x1, min(fit.x1 + reach, page.width))):
        other = page.rules[rows, x0:x1] | page.protected[rows, x0:x1]
        old_ink = (seen(x0, x1) > 60) & ~other
        # A column in another color from top to bottom, which no letter has, is the edge of
        # the box that the text is printed on. What is behind it is not part of the line.
        edges = np.where((seen(x0, x1) > INK_CONTRAST).mean(axis=0) > 0.95)[0]
        if len(edges):
            old_ink = old_ink[:, edges[-1] + 1 :] if x1 == fit.x0 else old_ink[:, : edges[0]]
        if old_ink.sum() > 0.03 * size**2:
            return True
    return False


def _rows_of_background(cleaned: Pixels, fit: Fit) -> slice:
    """The rows of the line, from accents to the tails of letters, up to the edges of the
    box that the text is printed on: rows in another color all along the line."""
    top = max(int(fit.baseline - 0.8 * fit.size), 0)
    bottom = int(fit.baseline + 0.32 * fit.size)
    seen = contrast(cleaned[top:bottom, fit.x0 : fit.x1], fit.background)
    edges = top + np.where((seen > INK_CONTRAST).mean(axis=1) > 0.95)[0]
    above = edges[edges < fit.baseline - 0.6 * fit.size]
    below = edges[edges > fit.baseline]
    return slice(
        int(above[-1]) + 1 if len(above) else top, int(below[0]) if len(below) else bottom
    )


# --- describing the result ---


def _common_sizes(fonts: Sequence[_Font]) -> list[float]:
    """The font sizes of the page: nearly equal ones become one, their median."""
    # Lines of a few letters are measured badly.
    telling = [font for font in fonts if font.character_count > 3] or fonts
    groups: list[list[float]] = []
    for size in sorted(font.size for font in telling):
        if groups and size <= groups[-1][0] * 1.12:
            groups[-1].append(size)
        else:
            groups.append([size])
    return [float(np.median(group)) for group in groups]


def _even_out_sizes(fits: Sequence[Fit], known: KnownText) -> None:
    """Gives each line the nearest of the page's sizes, so that body text looks even."""
    if not fits:
        return
    sizes = _common_sizes([_Font(fit.size, fit.character_count) for fit in fits] + [*known.fonts])
    for fit in fits:
        nearest = min(sizes, key=lambda size: abs(size - fit.size))
        if abs(nearest / fit.size - 1) < 0.3:
            fit.size = nearest


def _in_reading_order(
    page: PagePixels, lines: Sequence[PrintedLine]
) -> Iterator[PrintedLine]:
    """The recognizer's order, which follows columns, except that a printed line it cut at a
    blank is put together again."""
    next_part: dict[int, PrintedLine] = {}
    for line in lines:
        before = [other for other in lines if _is_continued_by(page, other.fit, line.fit)]
        if before:
            nearest = max(before, key=lambda other: other.fit.x1 if other.fit else 0)
            next_part[nearest.number] = line
    continued = {line.number for line in next_part.values()}
    for line in lines:
        if line.number not in continued:
            part: PrintedLine | None = line
            while part:
                yield part
                part = next_part.get(part.number)


def _is_continued_by(page: PagePixels, left: Fit | None, right: Fit | None) -> bool:
    """Whether the lines are on one level with a blank between them."""
    if not left or not right or left.x1 >= right.x0:
        return False
    if abs(left.baseline - right.baseline) > 0.5 * left.size:
        return False
    top, bottom = left.baseline - 0.1 * left.size, left.baseline + 0.35 * left.size
    between = page.rules[max(int(top), 0) : int(bottom), left.x1 : right.x0]
    return bool(between.any(axis=0).mean() > 0.6)


def describe(page: PagePixels, line: PrintedLine) -> Line:
    box = box_of(page, line)
    if not line.fit:
        return Line(text=line.text, box=box, plain=False, runs=[])
    runs = runs_to_draw(page, line.fit)
    box = box._replace(left=min(run.x0 for run in runs), right=max(run.x1 for run in runs))
    return Line(text=line.text, box=box, plain=True, runs=runs)


def box_of(page: PagePixels, line: PrintedLine) -> Box:
    """The box around the matched ink, else the one the line was found with."""
    box = line.found.box
    if fit := line.fit:
        box = Box(
            left=fit.x0 / page.width,
            # From the top of accented capitals to the bottom of letters like "g".
            top=(fit.baseline - 0.95 * fit.size) / page.height,
            right=fit.x1 / page.width,
            bottom=(fit.baseline + 0.25 * fit.size) / page.height,
        )
    return box.within_page()
