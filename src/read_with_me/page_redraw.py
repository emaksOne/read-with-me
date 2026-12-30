"""Redrawing a scanned page: which lines can be drawn as real text, where and how, and the
page image without their old pixels.

A line that cannot be matched to its ink with confidence is "hard": it keeps its pixels, and
only its text is known.
"""

import logging
import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, replace

import numpy as np
from numpy.typing import NDArray

from read_with_me.line_finder import Box, FoundLine
from read_with_me.line_fitting import (
    INK_CONTRAST,
    PIXELS_PER_POINT,
    Color,
    Fit,
    Margin,
    Mask,
    NotDrawable,
    PagePixels,
    Patch,
    Pixels,
    PlacedWord,
    contrast,
    fit_words,
    runs_of,
)
from read_with_me.page_correction import Correction, MissedLine
from read_with_me.processed_pages import Badge, Line, PageContent, Run
from read_with_me.typeface import (
    BLANK,
    Piece,
    Token,
    Word,
    advance,
    ink_of,
    is_mark,
    parse_tokens,
    text_of,
    without_tags,
)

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
# Text is laid out at this font size and scaled.
_LAYOUT_SIZE = 256

log = logging.getLogger(__name__)


@dataclass
class _PrintedLine:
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
    badges = [replace(badge, box=_snap_to_ring(pixels, badge.box)) for badge in correction.badges]
    page = PagePixels(pixels, [badge.box for badge in badges])
    lines = [
        _PrintedLine(number, line, without_tags(read.text), parse_tokens(read.text), read.plain)
        for number, (line, read) in enumerate(zip(found, correction.lines, strict=True), 1)
        if read.text
    ]
    _fit_lines(page, lines)
    lines = _attach_lone_marks(page, lines)
    for line in lines:
        if line.fit:
            _place_marks_after_blanks(page, line.fit, line.tokens)
    for missed in correction.missed:
        _add_missed_line(page, lines, missed)
    _give_up_lines_with_old_ink(page, lines)
    _even_out_sizes(_fits(lines))
    content = PageContent(
        lines=[_describe(page, line) for line in _in_reading_order(page, lines)],
        badges=[Badge(box=b.box, tracks=list(b.tracks)) for b in badges if b.tracks],
    )
    return _paint_over(page, _fits(lines)), content


def _fits(lines: Sequence[_PrintedLine]) -> list[Fit]:
    return [line.fit for line in lines if line.fit]


# --- matching the lines to their ink ---


def _fit_lines(page: PagePixels, lines: Sequence[_PrintedLine]) -> None:
    """First each line on its own. The good ones show which font sizes the page has; with
    these, the others get a second chance."""
    drawable = [
        line for line in lines if line.plain and any(line.tokens) and not line.is_lone_mark
    ]
    for line in drawable:
        line.fit = _first_fit(page, line, _around_box(page, line))
    if not _fits(lines):
        return
    sizes = _common_sizes(_fits(lines))
    for line in drawable:
        if not line.fit:
            line.fit = _first_fit(page, line, _near_box(page, line, lines), sizes)
    body_size = float(np.median([fit.size for fit in _fits(lines)]))
    for line in drawable:
        # Few letters say little about their size: they must fit the usual one too.
        if (
            line.fit
            and line.fit.character_count <= 3
            and abs(line.fit.size / body_size - 1) > 0.3
        ):
            line.fit = _first_fit(
                page, line, _around_box(page, line), [body_size]
            ) or _first_fit(page, line, _near_box(page, line, lines), sizes)


def _first_fit(
    page: PagePixels,
    line: _PrintedLine,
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
    (see _place_marks_after_blanks), then all words."""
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


def _around_box(page: PagePixels, line: _PrintedLine) -> list[tuple[Box, Margin]]:
    if line.found.drop * page.height > _MAX_DROP * PIXELS_PER_POINT:
        return []
    return [(line.found.box, margin) for margin in _MARGINS]


def _near_box(
    page: PagePixels, line: _PrintedLine, lines: Sequence[_PrintedLine]
) -> list[tuple[Box, Margin]]:
    """The recognizer's box, and boxes one line high inside it: around a tilted reading of a
    level line it is much too high."""
    left, top, right, bottom = line.found.box
    height = _line_height(lines)
    boxes = []
    if bottom - top < 1.8 * height and _around_box(page, line):
        boxes.append(line.found.box)
    for y in np.arange(top, max(bottom - height, top) + 1e-6, height / 4):
        boxes.append((left, float(y), right, float(y) + height))

    def is_taken(box: Box) -> bool:
        return any(
            other is not line
            and min(other.found.box[2], box[2]) > max(other.found.box[0], box[0])
            and abs(_middle(other.found.box) - _middle(box)) < height / 2
            for other in lines
        )

    return [
        (box, margin)
        for box in boxes
        if box == line.found.box or not is_taken(box)
        for margin in _RETRY_MARGINS
    ]


def _line_height(lines: Sequence[_PrintedLine]) -> float:
    return float(np.median([line.found.box[3] - line.found.box[1] for line in lines]))


def _middle(box: Box) -> float:
    return (box[1] + box[3]) / 2


# --- lines the recognizer missed ---


def _add_missed_line(page: PagePixels, lines: list[_PrintedLine], missed: MissedLine) -> None:
    """Puts the line in its place among the others, unless it repeats one of them. The ink
    decides: what fits ink that no other line uses is no repetition."""
    left, top, right, bottom = missed.box
    line = _PrintedLine(
        number=max((other.number for other in lines), default=0) + 1,
        found=FoundLine(missed.text, ((left, top), (right, top), (right, bottom), (left, bottom))),
        text=without_tags(missed.text),
        tokens=parse_tokens(missed.text),
        plain=missed.plain,
    )
    if not any(token and not is_mark(token) for token in line.tokens):
        _add_missed_mark(page, lines, line)
        return
    fits = _fits(lines)
    if line.plain and fits:
        free = page.without(_ink_in_use(page, lines))
        places = _near_estimate(missed.box, _line_height(lines))
        sizes = _common_sizes(fits)
        line.fit = _first_fit(free, line, places, sizes, check_letters=True)
        if line.fit:
            # The estimate may have cut off a full stop or an accent. Now the place is known.
            exact = [(_box_of(page, line), margin) for margin in _ESTIMATE_MARGINS]
            line.fit = _first_fit(free, line, exact, sizes, check_letters=True)
        if line.fit:
            _place_marks_after_blanks(free, line.fit, line.tokens)
    if not line.fit and _repeats_a_line(line, lines):
        return
    lines.insert(_place_in_order(page, line, lines), line)


def _add_missed_mark(
    page: PagePixels, lines: Sequence[_PrintedLine], mark: _PrintedLine
) -> None:
    """Joins a missed mark after a blank to its line, if it is really printed there."""
    owner = _line_ended_by(page, mark, lines)
    if not owner or not owner.fit or owner.text.endswith(mark.text):
        return
    text, tokens = owner.text, owner.tokens
    _attach(owner, mark)
    _place_marks_after_blanks(page, owner.fit, owner.tokens)
    if all(word.token != len(owner.tokens) - 1 for word in owner.fit.words):
        owner.text, owner.tokens = text, tokens


def _ink_in_use(page: PagePixels, lines: Sequence[_PrintedLine]) -> Mask:
    """The ink of drawn lines, and all of the box of the others."""
    used = np.zeros((page.height, page.width), bool)
    for line in lines:
        if not line.fit:
            left, top, right, bottom = line.found.box
            used[
                max(int(top * page.height), 0) : int(bottom * page.height) + 1,
                max(int(left * page.width), 0) : int(right * page.width) + 1,
            ] = True
            continue
        for patch in line.fit.patches:
            height, width = patch.mask.shape
            region = used[patch.top : patch.top + height, patch.left : patch.left + width]
            region |= patch.mask[: region.shape[0], : region.shape[1]]
    return used


def _near_estimate(box: Box, line_height: float) -> list[tuple[Box, Margin]]:
    """Boxes of a line's height around Claude's box, the nearest first."""
    left, _, right, _ = box
    shifts = sorted(np.arange(-_MAX_SHIFT, _MAX_SHIFT + 0.01, 0.25), key=abs)
    tops = [_middle(box) + (float(shift) - 0.5) * line_height for shift in shifts]
    return [
        ((left, top, right, top + line_height), margin)
        for top in tops
        for margin in _ESTIMATE_MARGINS
    ]


def _repeats_a_line(line: _PrintedLine, lines: Sequence[_PrintedLine]) -> bool:
    """Whether a line near it has the same words, or has them among others."""

    def words(text: str) -> str:
        return " " + " ".join(re.findall(r"\w+", text.casefold())) + " "

    reach = 2 * _line_height([*lines, line])
    left, _, right, _ = line.found.box
    return any(
        words(line.text) in words(other.text)
        and abs(_middle(other.found.box) - _middle(line.found.box)) < reach
        and other.found.box[0] < right
        and other.found.box[2] > left
        for other in lines
    )


def _place_in_order(page: PagePixels, line: _PrintedLine, lines: Sequence[_PrintedLine]) -> int:
    """After the line it continues: the one just before it on its level, else the nearest
    one above it in its column, else any before it on its level."""
    if not lines:
        return 0
    left, top, right, bottom = _box_of(page, line)
    middle, height = (top + bottom) / 2, _line_height(lines)
    before, above = [], []  # (distance, index)
    for index, other in enumerate(lines):
        other_box = _box_of(page, other)
        rise = middle - _middle(other_box)
        if abs(rise) < height / 2:
            if other_box[0] < left:
                before.append(((left - other_box[2]) * page.width, index))
        elif rise > 0 and other_box[0] < right and other_box[2] > left:
            above.append((rise * page.height, index))
    near = 3 * height * page.height
    for candidates, limit in ((before, near), (above, near), (before, None), (above, None)):
        if candidates and (limit is None or min(candidates)[0] < limit):
            return min(candidates)[1] + 1
    # Nothing leads to it: before the first line that is lower.
    lower = (index for index, other in enumerate(lines) if _middle(_box_of(page, other)) > middle)
    return next(lower, len(lines))


# --- punctuation after blanks ---


def _attach_lone_marks(page: PagePixels, lines: Sequence[_PrintedLine]) -> list[_PrintedLine]:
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
    page: PagePixels, mark: _PrintedLine, lines: Sequence[_PrintedLine]
) -> _PrintedLine | None:
    """The line on the level of a blank with a mark that ends nearest before them."""
    if not mark.is_lone_mark or mark.tokens[0] is not None:
        return None
    x = mark.found.box[0] * page.width
    y = _middle(mark.found.box) * page.height
    ends = [
        (line.fit.x1, index)
        for index, line in enumerate(lines)
        if line.fit
        and line.fit.baseline - 0.9 * line.fit.size < y
        and y < line.fit.baseline + 0.35 * line.fit.size
        and line.fit.words[-1].x0 < x
    ]
    return lines[max(ends)[1]] if ends else None


def _attach(owner: _PrintedLine, mark: _PrintedLine) -> None:
    if owner.tokens[-1] is None:  # the same blank
        owner.tokens = owner.tokens[:-1]
        owner.text = owner.text.removesuffix(BLANK).rstrip()
    owner.tokens = owner.tokens + mark.tokens
    owner.text += " " + mark.text


def _place_marks_after_blanks(page: PagePixels, fit: Fit, tokens: Sequence[Token]) -> None:
    """Finds the marks printed right after a blank that were not matched with the words.
    They often touch the blank's rule, so they are looked for at its end."""
    drawn = {word.token: word for word in fit.words}
    first_x0, last_x1 = fit.x0, None
    found = []
    for index, token in enumerate(tokens):
        if index in drawn:
            last_x1 = drawn[index].x1
        elif token is not None and (index == 0 or tokens[index - 1] is None):
            blank_end = _end_of_blank(page, fit, last_x1, first_x0)
            placed = blank_end and _mark_at(page, fit, index, token, blank_end)
            if placed:
                found.append(placed)
    for word, patch in found:
        fit.words.append(word)
        fit.patches.append(patch)
    fit.words.sort(key=lambda word: word.x0)


def _end_of_blank(
    page: PagePixels, fit: Fit, after: int | None, first_x0: int
) -> int | None:
    """Where the blank after this column ends or, with None, the one before the first word."""
    baseline, size = int(fit.baseline), fit.size
    band = page.rules[max(baseline - int(0.2 * size), 0) : baseline + int(0.45 * size)].any(axis=0)
    start = max(int(after if after is not None else first_x0 - 60 * size), 0)
    columns = np.where(band[start:])[0]
    if not len(columns) or (after is not None and columns[0] > 2.5 * size):
        return None
    ends = [start + int(rule[-1]) + 1 for rule in runs_of(columns, max_step=2)]
    if after is not None:
        return ends[0]
    before = [end for end in ends if end <= first_x0]
    return before[-1] if before else None


def _mark_at(
    page: PagePixels, fit: Fit, index: int, mark: Word, blank_end: int
) -> tuple[PlacedWord, Patch] | None:
    baseline, size = int(fit.baseline), fit.size
    overlap = int(0.6 * size)  # how far the mark may reach back over the rule
    top, bottom = max(baseline - int(size), 0), baseline + int(0.4 * size)
    left = max(blank_end - overlap, 0)
    right = min(
        blank_end + int(0.95 * size),
        page.width,
        *(word.x0 - 2 for word in fit.words if word.x0 > blank_end),
    )
    ink = contrast(page.pixels[top:bottom, left:right], fit.background) > INK_CONTRAST
    off_rule = ink & ~page.rules[top:bottom, left:right]
    columns = np.where(ink.any(axis=0))[0]
    columns = columns[columns >= overlap - 3]
    if not len(columns) or not off_rule.any():
        return None
    # Under the mark the rule hides its left edge, so its width is counted from the right one.
    width = ink_of(mark, size).width
    end = int(runs_of(columns, max_step=0.2 * size)[0][-1]) + 1
    if end - 1.4 * width > overlap + 0.3 * size:
        return None
    above_rule = np.where(off_rule[: int(0.75 * size), :end].sum(axis=0) >= 2)[0]
    start = min(int(end - width), int(above_rule[0]) if len(above_rule) else end)
    if end - start > 1.9 * width + 4:
        return None
    word = PlacedWord(mark, index, left + start, left + end, color=fit.words[-1].color)
    patch_left = max(left + start - 1, 0)
    patch_right = left + end + PIXELS_PER_POINT // 2 + 1
    return word, Patch(top, patch_left, np.ones((bottom - top, patch_right - patch_left), bool))


# --- the cleaned image ---


def _paint_over(page: PagePixels, fits: Sequence[Fit]) -> Pixels:
    """The page without the old text of these lines."""
    cleaned = page.pixels.copy()
    for fit in fits:
        for patch in fit.patches:
            height, width = patch.mask.shape
            region = cleaned[patch.top : patch.top + height, patch.left : patch.left + width]
            region[patch.mask[: region.shape[0], : region.shape[1]]] = fit.background
    return cleaned


def _give_up_lines_with_old_ink(page: PagePixels, lines: Sequence[_PrintedLine]) -> None:
    """Old ink around the new text would look like dirt, or be a letter that is in the ink
    but not in the text. Such a line is hard after all."""
    cleaned = _paint_over(page, _fits(lines))
    for line in lines:
        if line.fit and _has_old_ink(page, cleaned, line.fit):
            log.info("Line %d keeps its pixels: old ink is left around it", line.number)
            line.fit = None


def _has_old_ink(page: PagePixels, cleaned: Pixels, fit: Fit) -> bool:
    size = fit.size
    rows = slice(max(int(fit.baseline - 0.8 * size), 0), int(fit.baseline + 0.32 * size))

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
        if ((seen(x0, x1) > 60) & ~other).sum() > 0.03 * size**2:
            return True
    return False


# --- describing the result ---


def _common_sizes(fits: Sequence[Fit]) -> list[float]:
    """The font sizes of the page: nearly equal ones become one, their median."""
    # Lines of a few letters are measured badly.
    telling = [fit for fit in fits if fit.character_count > 3] or fits
    groups: list[list[float]] = []
    for size in sorted(fit.size for fit in telling):
        if groups and size <= groups[-1][0] * 1.12:
            groups[-1].append(size)
        else:
            groups.append([size])
    return [float(np.median(group)) for group in groups]


def _even_out_sizes(fits: Sequence[Fit]) -> None:
    """Gives each line the nearest of the page's sizes, so that body text looks even."""
    if not fits:
        return
    sizes = _common_sizes(fits)
    for fit in fits:
        nearest = min(sizes, key=lambda size: abs(size - fit.size))
        if abs(nearest / fit.size - 1) < 0.3:
            fit.size = nearest


def _in_reading_order(
    page: PagePixels, lines: Sequence[_PrintedLine]
) -> Iterator[_PrintedLine]:
    """The recognizer's order, which follows columns, except that a printed line it cut at a
    blank is put together again."""
    next_part: dict[int, _PrintedLine] = {}
    for line in lines:
        before = [other for other in lines if _is_continued_by(page, other.fit, line.fit)]
        if before:
            nearest = max(before, key=lambda other: other.fit.x1 if other.fit else 0)
            next_part[nearest.number] = line
    continued = {line.number for line in next_part.values()}
    for line in lines:
        if line.number not in continued:
            part: _PrintedLine | None = line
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


def _describe(page: PagePixels, line: _PrintedLine) -> Line:
    left, top, right, bottom = _box_of(page, line)
    if not line.fit:
        return Line(text=line.text, box=(left, top, right, bottom), plain=False, runs=[])
    groups = _words_drawn_together(line.fit)
    runs = [run for words in groups for run in _lay_out(page, line.fit, words)]
    left, right = min(run.x0 for run in runs), max(run.x1 for run in runs)
    return Line(text=line.text, box=(left, top, right, bottom), plain=True, runs=runs)


def _box_of(page: PagePixels, line: _PrintedLine) -> Box:
    """The box around the matched ink, else the one the line was found with."""
    left, top, right, bottom = line.found.box
    if fit := line.fit:
        left, right = fit.x0 / page.width, fit.x1 / page.width
        # From the top of accented capitals to the bottom of letters like "g".
        top = (fit.baseline - 0.95 * fit.size) / page.height
        bottom = (fit.baseline + 0.25 * fit.size) / page.height
    return max(left, 0.0), max(top, 0.0), min(right, 1.0), min(bottom, 1.0)


def _words_drawn_together(fit: Fit) -> list[list[PlacedWord]]:
    """Neighbouring words of one color. Drawn as one text they get the font's own spacing;
    each word on its own would show how roughly its ink was measured."""
    groups: list[list[PlacedWord]] = []
    for word in fit.words:
        if (
            groups
            and word.x0 - groups[-1][-1].x1 < 0.55 * fit.size
            and _is_like(word.color, groups[-1][0].color)
        ):
            groups[-1].append(word)
        else:
            groups.append([word])
    return groups


def _is_like(color: Color, other: Color) -> bool:
    return max(abs(a - b) for a, b in zip(color, other)) < 60


def _lay_out(page: PagePixels, fit: Fit, words: Sequence[PlacedWord]) -> list[Run]:
    """Splits the text of these words by style, and spreads it over the width of their ink."""
    pieces: list[Piece] = []
    for placed in words:
        if pieces:
            pieces[-1] = pieces[-1]._replace(text=pieces[-1].text + " ")
        for piece in placed.word:
            if pieces and pieces[-1].style == piece.style:
                pieces[-1] = pieces[-1]._replace(text=pieces[-1].text + piece.text)
            else:
                pieces.append(piece)
    # The ink of each piece when all are drawn in a row from 0.
    edges = []
    start = 0.0
    for piece in pieces:
        ink = ink_of((piece._replace(text=piece.text.rstrip()),), _LAYOUT_SIZE)
        edges.append((start + ink.left, start + ink.right))
        start += advance(piece, _LAYOUT_SIZE)
    left, right = edges[0][0], edges[-1][1]
    ink_x0, ink_x1 = words[0].x0, words[-1].x1
    scale = fit.size / _LAYOUT_SIZE
    # Letters are not squeezed or stretched more than looks natural.
    stretch = min(max((ink_x1 - ink_x0) / ((right - left) * scale), 0.85), 1.18)

    def x_on_page(x: float) -> float:
        middle = (ink_x0 + ink_x1) / 2
        return float((middle + (x - (left + right) / 2) * scale * stretch) / page.width)

    red, green, blue = words[0].color
    return [
        Run(
            text=piece.text.rstrip(),
            x0=x_on_page(x0),
            x1=x_on_page(x1),
            baseline=fit.baseline / page.height,
            size=fit.size / page.height,
            color=f"#{red:02x}{green:02x}{blue:02x}",
            bold=piece.style.bold,
            italic=piece.style.italic,
        )
        for piece, (x0, x1) in zip(pieces, edges)
    ]


# --- badges ---


def _snap_to_ring(pixels: Pixels, box: Box) -> Box:
    """Claude sees only roughly where a badge is. Moves the box to the badge's purple ring,
    if it is near."""
    height, width = pixels.shape[:2]
    center_x, center_y = (box[0] + box[2]) / 2 * width, (box[1] + box[3]) / 2 * height
    red, green, blue = (pixels[..., channel].astype(int) for channel in range(3))
    purple = (blue - green > 50) & (red - green > 15) & (green < 130)
    angles = np.linspace(0, 2 * np.pi, 72, endpoint=False)
    reach = 9 * PIXELS_PER_POINT
    shifts = np.arange(-reach, reach + 1, 2)
    best_share, best_box = 0.55, box  # at least this share of the circle must be purple
    for radius in np.arange(10 * PIXELS_PER_POINT, 15 * PIXELS_PER_POINT, 2):
        circle_y = center_y + shifts[:, None] + radius * np.sin(angles)
        circle_x = center_x + shifts[:, None] + radius * np.cos(angles)
        rows = np.clip(circle_y.astype(int), 0, height - 1)
        columns = np.clip(circle_x.astype(int), 0, width - 1)
        shares = purple[rows[:, None, :], columns[None, :, :]].mean(axis=2)
        row, column = np.unravel_index(shares.argmax(), shares.shape)
        if shares[row, column] > best_share:
            best_share = float(shares[row, column])
            x, y = center_x + shifts[column], center_y + shifts[row]
            outer = radius + 0.6 * PIXELS_PER_POINT  # the found circle is inside the ring
            best_box = (
                float(max((x - outer) / width, 0)),
                float(max((y - outer) / height, 0)),
                float(min((x + outer) / width, 1)),
                float(min((y + outer) / height, 1)),
            )
    return best_box
