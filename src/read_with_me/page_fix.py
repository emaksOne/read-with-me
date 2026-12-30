"""Merging a new reading of one area into a processed page.

What was erased from the page is the difference between the scan and the saved image. So the
drawn lines of the area can get their ink back to be read again, while the ink of all other
drawn lines stays out of reach.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher

import numpy as np
from numpy.typing import NDArray
from scipy import ndimage

from read_with_me.badge_finder import snap_to_ring
from read_with_me.box import Box
from read_with_me.line_finder import FoundLine
from read_with_me.line_fitting import (
    INK_CONTRAST,
    PIXELS_PER_POINT,
    Fit,
    PagePixels,
    Pixels,
    contrast,
)
from read_with_me.page_correction import Correction
from read_with_me.page_redraw import (
    KnownText,
    describe,
    paint_over,
    place_in_order,
    read_lines,
    repeats_a_line,
    words_in,
)
from read_with_me.processed_pages import Line, PageContent
from read_with_me.typeface import without_tags

# Read around the area, in points: enough to see where a line at its edge ends.
_ROOM = 12
# What ends this close to the edge of the part that was read may go on outside. In points.
_CUT = 2
# Two readings of one line have at least this share of their characters in common.
_SAME_TEXT = 0.7
# This much alike, a line was surely found again, even if it is not where it was thought to be.
_SURELY_SAME_TEXT = 0.85
# A new line is another reading of a drawn one if it uses more than this share of its ink.
_INK_SHARED = 0.05
# It also is one if at least this share of its own ink is that of the drawn line.
_OWN_INK_SHARED = 0.5
# New lines can replace a drawn one if they leave no more ink of it than this, in pixels: less
# than a full stop has.
_INK_LEFT = 8
# New lines can replace a hard line, of which only a rough place is known, if they have its
# text or cover this share of its width.
_WIDTH_COVERED = 0.6
# If they lack some of its words, they must cover this much: then the words are not there.
_WHOLE_WIDTH_COVERED = 0.9


def part_to_read(saved: PageContent, area: Box, page_width: int, page_height: int) -> Box:
    """What to look at to read the area again: all of each line that belongs to it, or could
    if its place is a bad estimate, and some room around them. The size of the page is in
    pixels, as it is redrawn."""
    part = area
    for line in saved.lines:
        reach = 0.0 if line.plain else 1.5 * line.box.height
        near = area._replace(top=area.top - reach, bottom=area.bottom + reach)
        if near.contains_middle_of(line.box):
            part = part.around(line.box)
    room = _ROOM * PIXELS_PER_POINT
    x, y = room / page_width, room / page_height
    return Box(part.left - x, part.top - y, part.right + x, part.bottom + y).within_page()


@dataclass(eq=False)
class _NewLine:
    line: Line
    fit: Fit | None  # None: the line is hard


@dataclass
class _Group:
    """Old lines, as indexes, and the new lines that read the same print."""

    old: list[int]
    new: list[_NewLine]


def fix_area(
    scan: Pixels,
    picture: Pixels,
    saved: PageContent,
    area: Box,
    part: Box,
    found: Sequence[FoundLine],
    correction: Correction,
) -> tuple[Pixels, PageContent] | None:
    """The page's image and content after a new reading of the area; None if nothing changed.
    picture is the saved image. found and correction are what was read in this part of the
    page, with places on the page."""
    if scan.shape != picture.shape:
        raise ValueError("the saved image has another size than the scan")
    merge = _Merge(scan, picture, saved, area, part, found, correction)
    return merge.result()


class _Merge:
    def __init__(
        self,
        scan: Pixels,
        picture: Pixels,
        saved: PageContent,
        area: Box,
        part: Box,
        found: Sequence[FoundLine],
        correction: Correction,
    ) -> None:
        self._picture = picture
        self._saved = saved
        self._old = saved.lines
        self._area = area
        self._part = part
        self._height, self._width = scan.shape[:2]
        heights = [line.box.height for line in self._old] or [line.box.height for line in found]
        self._line_height = float(np.median(heights)) if heights else 0.0
        self._in_area = [
            area.contains_middle_of(line.box)
            or (not line.plain and self._is_found_inside(line, found, correction))
            for line in self._old
        ]
        self._ink = _ErasedInk(scan, picture, self._old, self._in_area)
        self._new = self._read_again(scan, found, correction)

    def _is_found_inside(
        self, line: Line, found: Sequence[FoundLine], correction: Correction
    ) -> bool:
        """Whether a hard line, whose saved place can be a bad estimate, was now found in
        the area. Its saved place must have been read too: a line with the same text can
        be there."""
        if self._part.around(line.box) != self._part:
            return False
        readings = [
            (other.box, read.text) for other, read in zip(found, correction.lines, strict=True)
        ]
        readings += [(missed.box, missed.text) for missed in correction.missed]
        again = [
            box
            for box, text in readings
            if self._is_near(line.box, box)
            and _likeness(line.text, without_tags(text)) >= _SURELY_SAME_TEXT
        ]
        if not again:
            return False
        nearest = min(again, key=lambda box: abs(box.middle - line.box.middle))
        return self._area.contains_middle_of(nearest) and not self._may_be_cut(nearest)

    def _read_again(
        self, scan: Pixels, found: Sequence[FoundLine], correction: Correction
    ) -> list[_NewLine]:
        """The lines in the part of the page that was read. They can use the ink that is
        free, and that of the lines in the area."""
        taken = np.zeros((self._height, self._width), bool)
        for line, belongs in zip(self._old, self._in_area):
            if not belongs and not line.plain:
                rows = line.box.rows(self._height, after=1)
                taken[rows, line.box.columns(self._width, after=1)] = True
        badges = [badge.box for badge in self._saved.badges]
        badges += [snap_to_ring(scan, badge.box) for badge in correction.badges]
        self._readable = self._ink.put_back(scan, self._picture)
        page = PagePixels(self._readable, badges).without(taken)
        lines = read_lines(page, found, correction, KnownText.of(page, self._old))
        return [_NewLine(describe(page, line), line.fit) for line in lines]

    def result(self) -> tuple[Pixels, PageContent] | None:
        groups = self._groups()
        replaced: dict[int, list[_NewLine]] = {}  # by the first of the old lines
        dropped: set[int] = set()  # old lines
        for group in groups:
            if group.old and group.new and self._is_better(group):
                replaced[group.old[0]] = group.new
                dropped.update(group.old)
        lines: list[Line] = []
        for index, line in enumerate(self._old):
            lines += [new.line for new in replaced.get(index, ())]
            if index not in dropped:
                lines.append(line)
        accepted = [new for news in replaced.values() for new in news]
        for group in groups:
            if not group.old:
                for new in group.new:
                    if self._is_addition(new, lines):
                        boxes = [line.box for line in lines]
                        aspect = self._height / self._width
                        place = place_in_order(new.line.box, boxes, self._line_height, aspect)
                        lines.insert(place, new.line)
                        accepted.append(new)
        if not accepted:
            return None
        image = paint_over(self._picture, [new.fit for new in accepted if new.fit])
        return image, PageContent(lines=lines, badges=self._saved.badges)

    # --- which lines are the same print ---

    def _groups(self) -> list[_Group]:
        """The new lines, together with the old lines of the area that they read again. A
        new line that reads a line outside of the area is left out."""
        links = self._links()
        groups: list[_Group] = []
        for new in self._new:
            old = [index for index, other in links if other is new]
            if any(not self._in_area[index] for index in old):
                if not new.fit:
                    continue
                old = [index for index in old if self._in_area[index]]
            joined = [group for group in groups if set(group.old) & set(old)]
            groups = [group for group in groups if group not in joined]
            groups.append(
                _Group(
                    old=sorted({*old, *(index for group in joined for index in group.old)}),
                    new=[*(line for group in joined for line in group.new), new],
                )
            )
        return groups

    def _links(self) -> list[tuple[int, _NewLine]]:
        links = []
        candidates = []  # pairs that only their text and place can tell about
        for new in self._new:
            shared = self._ink.used_by([new.fit] if new.fit else [])
            enough = np.minimum(
                _INK_SHARED * self._ink.totals,
                _OWN_INK_SHARED * (_ink_amount(self._readable, new.fit) if new.fit else 0),
            )
            for index, line in enumerate(self._old):
                if new.fit and line.plain:
                    if shared[index] > enough[index]:
                        links.append((index, new))
                elif self._is_near(line.box, new.line.box) and (
                    # A line outside is no other reading of one inside, however alike.
                    not self._in_area[index]
                    or self._area.contains_middle_of(new.line.box)
                    or self._is_at_the_place_of(line.box, new.line.box)
                ):
                    candidates.append((index, new))

        def score(pair: tuple[int, _NewLine]) -> tuple[float, float]:
            line, new = self._old[pair[0]], pair[1].line
            distance = abs(line.box.middle - new.box.middle)
            return _likeness(line.text, new.text), -distance

        # Neighbouring lines can be alike, so each line is paired with the one most like it.
        alike = [pair for pair in candidates if score(pair)[0] >= _SAME_TEXT]
        for pair in alike:
            rivals = [other for other in alike if other[0] == pair[0] or other[1] is pair[1]]
            if pair == max(rivals, key=score):
                links.append(pair)
        with_pair = {id(line) for index, new in links for line in (self._old[index], new)}
        for index, new in candidates:
            line = self._old[index]
            if self._is_at_the_place_of(line.box, new.line.box) and (
                (id(line) not in with_pair and id(new) not in with_pair)
                or words_in(line.text) in words_in(new.line.text)
                or words_in(new.line.text) in words_in(line.text)
            ):
                links.append((index, new))
        return links

    def _is_near(self, box: Box, other: Box) -> bool:
        distance = abs(box.middle - other.middle)
        return distance < 2 * self._line_height and box.is_above_or_below(other)

    def _is_at_the_place_of(self, box: Box, other: Box) -> bool:
        """Whether they are on one level, and most of the shorter one is in the other."""
        common = min(box.right, other.right) - max(box.left, other.left)
        return abs(box.middle - other.middle) < self._line_height / 2 and common > 0.5 * min(
            box.right - box.left, other.right - other.left
        )

    def _may_be_cut(self, box: Box) -> bool:
        x = _CUT * PIXELS_PER_POINT / self._width
        y = _CUT * PIXELS_PER_POINT / self._height
        part = self._part
        return (
            (part.left > 0 and box.left < part.left + x)
            or (part.top > 0 and box.top < part.top + y)
            or (part.right < 1 and box.right > part.right - x)
            or (part.bottom < 1 and box.bottom > part.bottom - y)
        )

    # --- what to take over ---

    def _is_better(self, group: _Group) -> bool:
        """Whether the new lines can take the place of the old ones, and change anything."""
        old = [self._old[index] for index in group.old]
        # A drawn line is only given up if all of its ink is drawn again.
        left = self._ink.totals - self._ink.used_by([new.fit for new in group.new if new.fit])
        for index, line in zip(group.old, old):
            if line.plain and left[index] > _INK_LEFT:
                return False
            if not line.plain and not self._is_read_again(line, group.new):
                return False
        text, new_text = _text(old), _text(new.line for new in group.new)
        if all(line.plain for line in old):
            # A mark that the new reading lacks was printed: it was matched to its ink before.
            lacks_marks = words_in(text) == words_in(new_text) and len(new_text) < len(text)
            return text != new_text and not lacks_marks
        return any(new.fit for new in group.new) or text != new_text

    def _is_read_again(self, line: Line, news: Sequence[_NewLine]) -> bool:
        columns = np.zeros(self._width, bool)
        for new in news:
            columns[new.line.box.columns(self._width)] = True
        covered = columns[line.box.columns(self._width)].mean()
        if _lacks_words(_text(new.line for new in news), line.text):
            return bool(covered >= _WHOLE_WIDTH_COVERED)
        return bool(covered >= _WIDTH_COVERED) or any(
            _likeness(line.text, new.line.text) >= _SAME_TEXT for new in news
        )

    def _is_addition(self, new: _NewLine, lines: Sequence[Line]) -> bool:
        """Whether a line that reads no old one is a line that was missed so far. The ink
        proves it for a drawn line; what is known of a hard one is less certain."""
        box = new.line.box
        if not self._area.contains_middle_of(box):
            return False
        if new.fit:
            return True
        others = [(line.text, line.box) for line in lines]
        return not (
            self._may_be_cut(box)
            or repeats_a_line(new.line.text, box, others, self._line_height)
            or any(self._is_at_the_place_of(box, other) for _, other in others)
        )


def _ink_amount(pixels: Pixels, fit: Fit) -> int:
    """How many pixels of ink the line was matched to."""
    amount = 0
    for patch in fit.patches:
        height, width = patch.mask.shape
        seen = contrast(
            pixels[patch.top : patch.top + height, patch.left : patch.left + width],
            fit.background,
        )
        mask = patch.mask[: seen.shape[0], : seen.shape[1]]
        amount += int((mask & (seen > INK_CONTRAST)).sum())
    return amount


def _text(lines: Iterable[Line]) -> str:
    return " ".join(line.text for line in lines)


def _likeness(text: str, other: str) -> float:
    """The share of their characters that two texts have in common."""
    return SequenceMatcher(None, words_in(text), words_in(other), autojunk=False).ratio()


def _lacks_words(text: str, old: str) -> bool:
    """Whether words of the old text have no counterpart, not even a different one."""
    old_words, words = words_in(old).split(), words_in(text).split()
    changes = SequenceMatcher(None, old_words, words, autojunk=False).get_opcodes()
    return any(i1 - i0 > j1 - j0 for _, i0, i1, j0, j1 in changes)


class _ErasedInk:
    """The old text of the drawn lines of the area, which the saved image no longer shows."""

    def __init__(
        self, scan: Pixels, picture: Pixels, lines: Sequence[Line], in_area: Sequence[bool]
    ) -> None:
        height, width = scan.shape[:2]
        # For each pixel the number of the line it was erased with, counted from 1.
        self._owner = np.zeros((height, width), np.int32)
        self._is_ink = np.zeros((height, width), bool)
        self._line_count = len(lines)
        drawn = [(number, line) for number, line in enumerate(lines, 1) if line.plain]
        wanted = [number for number, line in drawn if in_area[number - 1]]
        if wanted:
            # Lines a little above and below can have erased pixels next to those of the area.
            boxes = [lines[number - 1].box for number in wanted]
            reach = round(2 * max(box.height for box in boxes) * height)
            top = min(box.rows(height, before=reach).start for box in boxes)
            bottom = max(box.rows(height, after=reach).stop for box in boxes)
            rows = slice(top, bottom)
            erased = np.abs(scan[rows].astype(np.int16) - picture[rows]).max(axis=2)
            owner = _owners(erased, drawn, top, height)
            self._owner[rows] = np.where(np.isin(owner, wanted), owner, 0)
            self._is_ink[rows] = erased > INK_CONTRAST
        # For each line, how much ink it has, in pixels.
        self.totals = self._count(self._is_ink)

    def put_back(self, scan: Pixels, picture: Pixels) -> Pixels:
        """The picture with this text on it again."""
        image = picture.copy()
        erased = self._owner > 0
        image[erased] = scan[erased]
        return image

    def used_by(self, fits: Sequence[Fit]) -> NDArray[np.intp]:
        """For each line, how much of its ink these lines were matched to."""
        used = np.zeros(self._owner.shape, bool)
        for fit in fits:
            for patch in fit.patches:
                patch.fill(used, True)
        return self._count(used & self._is_ink)

    def _count(self, pixels: NDArray[np.bool_]) -> NDArray[np.intp]:
        """How many of these pixels each line has."""
        return np.bincount(self._owner[pixels], minlength=self._line_count + 1)[1:]


def _owners(
    erased: NDArray[np.int16], lines: Sequence[tuple[int, Line]], top: int, page_height: int
) -> NDArray[np.int32]:
    """The number of the line that each erased pixel belongs to, in rows from top on. Letters
    belong to the line they are centered on, the blur around them to the nearest letter."""
    letters, count = ndimage.label(erased > INK_CONTRAST, np.ones((3, 3)))
    if not count:
        return np.zeros(erased.shape, np.int32)
    places = ndimage.find_objects(letters)
    y = np.array([top + (rows.start + rows.stop) / 2 for rows, _ in places])
    x = np.array([(columns.start + columns.stop) / 2 for _, columns in places])
    page_width = erased.shape[1]
    distances = []
    for _, line in lines:
        left, right = line.box.left * page_width, line.box.right * page_width
        beside = np.maximum(np.maximum(left - x, x - right), 0)
        distances.append(np.hypot(beside, y - line.box.middle * page_height))
    owner_of_letter = np.array([number for number, _ in lines])[np.argmin(distances, axis=0)]
    owners = np.concatenate([[0], owner_of_letter])[letters]
    nearest = ndimage.distance_transform_edt(
        letters == 0, return_distances=False, return_indices=True
    )
    result: NDArray[np.int32] = np.where(erased > 0, owners[tuple(nearest)], 0).astype(np.int32)
    return result
