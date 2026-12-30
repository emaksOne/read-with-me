"""Fitting a line's corrected text to its ink on the scanned page.

The recognizer gives only a rough box and Claude only the text. To redraw a line in place,
each word must be matched to its own ink: the font's word widths say how the ink should be
split. Everything that does not add up raises NotDrawable, and the line keeps its pixels:
a blurry line is better than a wrong one.

Lengths called "points" are PDF points; all others are pixels of the rendered page.
"""

from collections.abc import Sequence
from copy import copy
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from numpy.typing import NDArray
from scipy import ndimage

from read_with_me.box import Box
from read_with_me.typeface import Token, Word, ink_of, is_mark

# The page is rendered at this scale. The screenshots inside have about 2 pixels per point.
PIXELS_PER_POINT = 4

Pixels = NDArray[np.uint8]  # height x width x RGB
Mask = NDArray[np.bool_]

# A pixel is ink if a color channel differs from the background by more than this (of 255).
INK_CONTRAST = 40
# Font sizes seen in the book, in points.
_MIN_SIZE, _MAX_SIZE = 5, 26
# Fonts are measured at this size and scaled.
_MEASURE_SIZE = 100
# Near-black ink is drawn in one color, so that body text looks even.
_BLACK = (25, 25, 25)

Color = tuple[int, int, int]


class NotDrawable(Exception):
    """The text cannot be matched to the ink; says why, for the log."""


@dataclass(frozen=True)
class Margin:
    """Room added around the recognizer's box, in points. Negative cuts into the box."""

    x: float
    y: float


@dataclass(frozen=True)
class Patch:
    """Pixels to paint over with the background color."""

    top: int
    left: int
    mask: Mask

    def fill(self, page: NDArray[Any], value: Any) -> None:
        """Sets these pixels of an array as large as the page. The mask may go beyond it."""
        height, width = self.mask.shape
        region = page[self.top : self.top + height, self.left : self.left + width]
        region[self.mask[: region.shape[0], : region.shape[1]]] = value


@dataclass(frozen=True)
class PlacedWord:
    """A word and the columns its ink takes on the page."""

    word: Word
    token: int  # its index in the line's tokens
    x0: int
    x1: int
    color: Color


@dataclass
class Fit:
    """A line whose text was matched to its ink."""

    words: list[PlacedWord]  # from left to right
    baseline: float
    size: float
    background: NDArray[np.float64]
    patches: list[Patch] = field(default_factory=list)

    @property
    def x0(self) -> int:
        return min(word.x0 for word in self.words)

    @property
    def x1(self) -> int:
        return max(word.x1 for word in self.words)

    @property
    def character_count(self) -> int:
        return sum(len(piece.text) for placed in self.words for piece in placed.word)


class PagePixels:
    """The rendered page, and which of its pixels are not text."""

    def __init__(self, pixels: Pixels, protected: Sequence[Box]) -> None:
        self.pixels = pixels
        self.height, self.width = pixels.shape[:2]
        self.rules = _find_rules(pixels)
        self.protected = np.zeros((self.height, self.width), bool)
        for box in protected:
            self.protected[box.rows(self.height, 3, 4), box.columns(self.width, 3, 4)] = True

    def without(self, taken: Mask) -> "PagePixels":
        """The same page with these pixels protected too: no line can use their ink."""
        page = copy(self)
        page.protected = self.protected | taken
        return page


def contrast(pixels: Pixels, background: NDArray[np.float64]) -> NDArray[np.float64]:
    """How much each pixel differs from the background, in its most different channel."""
    difference: NDArray[np.float64] = np.abs(pixels.astype(int) - background).max(axis=2)
    return difference


def runs_of(positions: NDArray[np.intp], max_step: float = 1) -> list[NDArray[np.intp]]:
    """Splits sorted positions where the step to the next one is larger than max_step."""
    return np.split(positions, np.where(np.diff(positions) > max_step)[0] + 1)


def _find_rules(pixels: Pixels) -> Mask:
    """Long thin horizontal lines: blanks to fill in, table borders."""
    min_length = 14 * PIXELS_PER_POINT
    min_dotted_length = 30 * PIXELS_PER_POINT
    thickness = 2 * PIXELS_PER_POINT
    calm_distance = int(1.6 * PIXELS_PER_POINT)
    image = pixels.astype(int)
    height, width = image.shape[:2]
    # Thin: the pixel differs from those a little above and a little below it.
    differs = np.abs(image[thickness:] - image[:-thickness]).max(axis=2) > INK_CONTRAST
    thin = np.zeros((height, width), bool)
    thin[thickness:-thickness] = differs[thickness:] & differs[:-thickness]

    rules = np.zeros((height, width), bool)

    def add(y: np.intp, run: NDArray[np.intp]) -> None:
        # With the blurred pixels around the line.
        rules[max(y - 3, 0) : y + 4, max(run[0] - 1, 0) : run[-1] + 2] = True

    for y in np.where(thin.sum(axis=1) >= min_length)[0]:
        for run in runs_of(np.where(thin[y])[0]):
            if len(run) >= min_length:
                add(y, run)

    def is_calm(y: np.intp, run: NDArray[np.intp]) -> bool:
        """Whether the row has one color there: nothing is printed on it."""
        row = image[min(max(y, 0), height - 1), run]
        same = np.abs(row - np.median(row, axis=0)).max(axis=1) < 25
        return bool(same.mean() > 0.97)

    # Dotted lines are the same once the gaps between their dots are closed. So is a row of
    # small letters, but above and below a dotted line there is nothing.
    closed = ndimage.binary_closing(np.pad(thin, 8), np.ones((1, 7)))[8:-8, 8:-8]
    for y in np.where(closed.sum(axis=1) >= min_dotted_length)[0]:
        for run in runs_of(np.where(closed[y])[0]):
            if (
                len(run) >= min_dotted_length
                and is_calm(y - calm_distance, run)
                and is_calm(y + calm_distance, run)
            ):
                add(y, run)
    return rules


@dataclass(frozen=True)
class _Region:
    """The part of the page around a line, seen against its background."""

    top: int
    left: int
    pixels: Pixels
    background: NDArray[np.float64]
    contrast: NDArray[np.float64]
    ink: Mask  # letters of this line
    foreign_ink: Mask  # letters of other lines, pictures
    rules: Mask
    protected: Mask


def _look_at(page: PagePixels, box: Box, margin: Margin) -> _Region:
    margin_x, margin_y = int(margin.x * PIXELS_PER_POINT), int(margin.y * PIXELS_PER_POINT)
    rows = box.rows(page.height, margin_y, margin_y)
    columns = box.columns(page.width, margin_x, margin_x)
    top, left = rows.start, columns.start
    pixels = page.pixels[rows, columns]
    protected = page.protected[rows, columns]
    rules = page.rules[rows, columns]
    free = pixels[~protected]
    if len(free) < 50:
        raise NotDrawable("nothing but a badge there")
    # The background is the most common color; close shades count as one.
    shades = free // 8
    colors, counts = np.unique(shades, axis=0, return_counts=True)
    background = np.median(free[(shades == colors[counts.argmax()]).all(axis=1)], axis=0)
    difference = contrast(pixels, background)
    ink = (difference > INK_CONTRAST) & ~protected & ~rules
    if not ink.any():
        raise NotDrawable("no ink")
    # Letters belong to this line if they are centered on it and no taller than its letters.
    # The box alone can't tell: it often cuts letters, or takes in those of the next line.
    letters, count = ndimage.label(ink, np.ones((3, 3)))
    own = np.zeros(count + 1, bool)
    line_top, line_bottom = box.top * page.height, box.bottom * page.height
    line_height = box.height * page.height
    for number, (letter, _) in enumerate(ndimage.find_objects(letters), 1):
        center = top + (letter.start + letter.stop) / 2
        own[number] = (
            line_top - 0.12 * line_height <= center <= line_bottom + 0.12 * line_height
            and letter.stop - letter.start <= 1.35 * line_height
        )
    own_ink = own[letters] & ink
    if not own_ink.any():
        raise NotDrawable("no ink of its own")
    return _Region(
        top=top,
        left=left,
        pixels=pixels,
        background=background,
        contrast=difference,
        ink=own_ink,
        foreign_ink=ink & ~own_ink,
        rules=rules,
        protected=protected,
    )


Span = tuple[int, int]


def _split_ink(
    columns: NDArray[np.intp], words: Sequence[Word], sizes: Sequence[float] | None, loose_end: bool
) -> tuple[list[Span], float]:
    """Splits the columns that have ink into the words, by comparing with the font's own
    word widths at every likely size. Returns the columns of each word, and how badly they
    fit (0 is perfect). With loose_end, ink after the last word may be left over."""
    runs = runs_of(columns)
    starts = [int(run[0]) for run in runs]
    ends = [int(run[-1]) + 1 for run in runs]
    word_count, run_count = len(words), len(runs)
    if run_count < word_count:
        raise NotDrawable("fewer pieces of ink than words")
    widths = [ink_of(word, _MEASURE_SIZE).width / _MEASURE_SIZE for word in words]
    if sizes is None:
        step = PIXELS_PER_POINT / 4
        candidates = list(np.arange(5.5 * PIXELS_PER_POINT, 24 * PIXELS_PER_POINT, step))
        skipped_start_cost = 1.0
    else:
        candidates = [size * factor for size in sizes for factor in (0.96, 1, 1.04)]
        skipped_start_cost = 0.1
    impossible = 1e18
    best_cost, best_spans = impossible, None
    for size in candidates:
        if sum(widths) * size > (ends[-1] - starts[0]) * 1.25:
            break
        # costs[i, j]: the least cost of putting the first i words into the first j runs.
        costs = np.full((word_count + 1, run_count + 1), impossible)
        previous = np.zeros((word_count + 1, run_count + 1), int)
        costs[0, 0] = 0
        costs[0, 1:run_count] = skipped_start_cost
        for i in range(word_count):
            for j in range(i, run_count):
                if costs[i, j] == impossible:
                    continue
                # A gap narrower than a space hardly separates two words.
                gap = (starts[j] - ends[j - 1]) / size if j else np.inf
                gap_cost = 0 if gap > 0.16 else 30 * (0.16 - gap)
                for end in range(j + 1, run_count + 1):
                    excess = (ends[end - 1] - starts[j]) / size - widths[i]
                    if excess > 1.2:
                        break
                    cost = costs[i, j] + gap_cost + (excess * 4) ** 2 / (1 + widths[i] * 0.5)
                    if cost < costs[i + 1, end]:
                        costs[i + 1, end] = cost
                        previous[i + 1, end] = j
        last = run_count
        if loose_end:
            leftover_cost = np.where(np.arange(run_count + 1) < run_count, 0.1, 0)
            last = int(np.argmin(costs[word_count] + leftover_cost))
        if costs[word_count, last] == impossible:
            continue
        cost = costs[word_count, last] / word_count
        if cost < best_cost:
            spans = []
            for i in range(word_count, 0, -1):
                first = previous[i, last]
                spans.append((starts[first], ends[last - 1]))
                last = first
            best_cost, best_spans = cost, spans[::-1]
    if best_spans is None:
        raise NotDrawable("the ink cannot be split into the words")
    return best_spans, float(best_cost)


def fit_words(
    page: PagePixels,
    box: Box,
    margin: Margin,
    tokens: Sequence[Token],
    placed: Sequence[int],
    sizes: Sequence[float] | None = None,
    check_letters: bool = False,
) -> Fit:
    """Matches the words with these indices in tokens to the ink in the box. With sizes,
    only these font sizes are tried, and the ink must match well. With check_letters, single
    letters must have the right height too. Raises NotDrawable."""
    region = _look_at(page, box, margin)
    words = [word for index in placed if (word := tokens[index]) is not None]
    columns = np.where(region.ink.any(axis=0))[0]
    last_word = max(index for index, token in enumerate(tokens) if token is not None)
    spans, cost = _split_ink(columns, words, sizes, loose_end=placed[-1] != last_word)
    if sizes is not None and cost > 0.35:
        raise NotDrawable("the ink does not fit the words well")
    _check_blanks(region, tokens, dict(zip(placed, spans)))
    _check_not_cut(page, region, spans)
    size = _size_of(spans, words)
    spans = [_with_first_sliver(region, columns, spans[0], size), *spans[1:]]
    _check_heights(region, spans, words, size, check_letters)
    return Fit(
        words=[
            PlacedWord(
                word=word,
                token=index,
                x0=region.left + start,
                x1=region.left + end,
                color=_color_of(region, (start, end)),
            )
            for index, word, (start, end) in zip(placed, words, spans)
        ],
        baseline=region.top + _baseline(region, spans, words, size),
        size=size,
        background=region.background,
        patches=[_old_text(region, spans)],
    )


def _check_blanks(region: _Region, tokens: Sequence[Token], span_of: dict[int, Span]) -> None:
    """A blank between two words must really be printed between them."""
    end: int | None = None
    after_blank = False
    for index, token in enumerate(tokens):
        if token is None:
            after_blank = True
        elif index in span_of:
            start, next_end = span_of[index]
            if after_blank and end is not None:
                rule_length = region.rules[:, end : start + 2].any(axis=0).sum()
                if rule_length < 8 * PIXELS_PER_POINT:
                    raise NotDrawable("no blank between the words")
            end, after_blank = next_end, False


def _check_not_cut(page: PagePixels, region: _Region, spans: Sequence[Span]) -> None:
    """Ink at the region's edge goes on outside: erasing would leave a part of it."""
    text = region.ink[:, spans[0][0] : spans[-1][1]]
    height, width = region.ink.shape
    if (
        (region.top > 0 and text[0].any())
        or (region.top + height < page.height and text[-1].any())
        or (region.left > 0 and spans[0][0] == 0)
        or (region.left + width < page.width and spans[-1][1] == width)
    ):
        raise NotDrawable("the text is cut")


def _size_of(spans: Sequence[Span], words: Sequence[Word]) -> float:
    """The font size at which the words are as wide as their ink."""
    widths = np.array([end - start for start, end in spans])
    # How much wider each word is than at the measuring size.
    ratios = np.array(
        [width / ink_of(word, _MEASURE_SIZE).width for width, word in zip(widths, words)]
    )
    size = float(_MEASURE_SIZE * widths.sum() / (widths / ratios).sum())
    telling = _telling(spans, words)
    if (np.abs(ratios[telling] * _MEASURE_SIZE / size - 1) > 0.28).any():
        raise NotDrawable("the words have other widths")
    if not _MIN_SIZE * PIXELS_PER_POINT < size < _MAX_SIZE * PIXELS_PER_POINT:
        raise NotDrawable("the size is not one of the book's")
    return size


def _telling(spans: Sequence[Span], words: Sequence[Word]) -> Mask:
    """Which words are large enough for their proportions to mean something."""
    return np.array(
        [
            end - start > 5 * PIXELS_PER_POINT and sum(len(piece.text) for piece in word) > 1
            for (start, end), word in zip(spans, words)
        ]
    )


def _with_first_sliver(
    region: _Region, columns: NDArray[np.intp], first: Span, size: float
) -> Span:
    """The first word's columns, with thin ink just before them that the split left out,
    unless it is part of something longer."""
    start, end = first
    skipped = [int(column) for column in columns if start - 0.3 * size <= column < start]
    if skipped:
        before = region.ink[:, max(int(start - 0.55 * size), 0) : skipped[0]]
        if not before.any():
            return skipped[0], end
    return first


def _ink_rows(region: _Region, span: Span) -> tuple[int, int]:
    """The first row of the word's ink, and the one after its last."""
    rows = np.where(region.ink[:, span[0] : span[1]].any(axis=1))[0]
    return int(rows[0]), int(rows[-1]) + 1


def _check_heights(
    region: _Region,
    spans: Sequence[Span],
    words: Sequence[Word],
    size: float,
    check_letters: bool,
) -> None:
    """Letters as wide as expected but with another height are other letters."""
    ratios = []
    for span, word in zip(spans, words):
        expected = ink_of(word, size)
        top, bottom = _ink_rows(region, span)
        ratios.append((bottom - top) / expected.height)
        if is_mark(word):
            width_ratio = (span[1] - span[0] + 2) / (expected.width + 2)
            height_ratio = (bottom - top + 2) / (expected.height + 2)
            if not (0.4 < width_ratio < 1.9 and 0.4 < height_ratio < 1.9):
                raise NotDrawable("a mark looks different")
    is_telling = _telling(spans, words)
    if check_letters:
        is_telling |= np.array([not is_mark(word) for word in words])
    telling = np.array(ratios)[is_telling]
    if len(telling) and (
        telling.max() > 1.8 or np.median(telling) > 1.55 or telling.min() < 0.65
    ):
        raise NotDrawable("the words have other heights")


def _baseline(
    region: _Region, spans: Sequence[Span], words: Sequence[Word], size: float
) -> float:
    """The baseline, as a row of the region, that puts most words onto their ink."""
    offsets = []
    for span, word in zip(spans, words):
        expected = ink_of(word, size)
        top, bottom = _ink_rows(region, span)
        offsets.append(((top - expected.top) + (bottom - expected.bottom)) / 2)
    return float(np.median(offsets))


def _color_of(region: _Region, span: Span) -> Color:
    """The word's color, from the quarter of its pixels that blurring changed least."""
    columns = slice(*span)
    ink = region.ink[:, columns]
    pixels = region.pixels[:, columns][ink]
    difference = region.contrast[:, columns][ink]
    color = np.median(pixels[difference >= np.percentile(difference, 75)], axis=0)
    # Thin black letters are blurred to gray, or to a dark shade of the background.
    background = region.background
    share = color @ background / (background @ background)
    is_faded_black = (
        background.min() > 150
        and share < 0.65
        and np.abs(color - share * background).max() < 30
    )
    if is_faded_black:
        return _BLACK
    red, green, blue = (int(channel) for channel in color)
    return red, green, blue


def _old_text(region: _Region, spans: Sequence[Span]) -> Patch:
    """What to paint over to erase the text: its ink with the blur around it, but not rules,
    badges or other ink. Raises NotDrawable if the background there is not one color."""
    text = region.ink.copy()
    text[:, : spans[0][0]] = False
    text[:, spans[-1][1] :] = False
    blur = ndimage.binary_dilation(text, iterations=int(1.1 * PIXELS_PER_POINT))
    erased = blur & ~ndimage.binary_dilation(region.foreign_ink, iterations=2)
    around = (
        ndimage.binary_dilation(erased, iterations=2)
        & ~ndimage.binary_dilation(text, iterations=PIXELS_PER_POINT)
        & ~ndimage.binary_dilation(
            region.foreign_ink | region.rules | region.protected, iterations=3
        )
    )
    seen = region.contrast[around]
    if len(seen) < 20 or np.median(seen) > 8 or (seen <= 30).mean() < 0.75:
        raise NotDrawable("the background is not uniform")
    return Patch(region.top, region.left, erased & ~region.protected & ~region.rules)
