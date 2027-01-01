"""The regions of a page that are shown as pictures: drawings, tables, formulas on their
own line, and anything the rules can't read as text.

Shapes that only decorate text (backgrounds, underlines, the bar of a callout) are told
apart first. What is left is grouped into regions, which then take in their labels.
"""

from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from typing import Literal

from read_with_me.text_mode.book_profile import PageMetrics
from read_with_me.text_mode.geometry import Box, bounds
from read_with_me.text_mode.lines import (
    CAPTION,
    COLUMN_GAP,
    OPERATOR,
    PROSE,
    RUNNING_TEXT,
    Line,
    build_lines,
)
from read_with_me.text_mode.pdf_page import PageContent, Shape, Word

RegionKind = Literal["figure", "table", "formula", "unsure"]

# In points: shapes this close to each other belong to one drawing.
_CLUSTER_GAP = 6


@dataclass(eq=False)
class Region:
    box: Box
    kind: RegionKind
    shapes: list[Shape] = field(default_factory=list)
    words: list[Word] = field(default_factory=list)
    caption: list[Line] = field(default_factory=list)

    @property
    def caption_above(self) -> bool:
        return bool(self.caption) and self.caption[0].box.top < self.box.top

    def add_words(self, words: Iterable[Word]) -> None:
        """Takes in those it doesn't have yet, and grows around them."""
        held = set(self.words)
        new = [w for w in dict.fromkeys(words) if w not in held]
        if new:
            self.words += new
            self.box = self.box.union(bounds(w.ink for w in new))


@dataclass(frozen=True)
class InlineDrawing:
    """A fraction or a root inside a line of text."""

    line: Line
    box: Box


def without_backgrounds(page: PageContent, words: list[Word]) -> list[Shape]:
    return [s for s in page.shapes if not _is_background(s, page, words)]


def _is_background(shape: Shape, page: PageContent, words: list[Word]) -> bool:
    if shape.is_white:
        return True
    box = shape.box
    if shape.kind == "image":
        covers_page = box.width > 0.9 * page.width and box.height > 0.9 * page.height
        return covers_page and len(words) > 20
    if shape.kind == "path" and not shape.stroke and box.width > 0.75 * page.width:
        behind = sum(box.contains(w.ink.center, w.ink.middle, margin=2) for w in words)
        return box.height > 0.5 * page.height or len(words) > 20 and behind > 0.8 * len(words)
    return False


def take_bullets(shapes: list[Shape], lines: list[Line], page: PageMetrics) -> list[Shape]:
    """Marks the lines that have a small square or circle as their bullet, and returns the
    other shapes."""
    rest = []
    for shape in shapes:
        line = _line_of_bullet(shape, lines, page)
        if line is None:
            rest.append(shape)
        else:
            line.drawn_bullet = shape.box.left
    return rest


def _line_of_bullet(shape: Shape, lines: list[Line], page: PageMetrics) -> Line | None:
    box = shape.box
    if (
        shape.kind != "path"
        or not 1.5 < box.width <= 0.75 * page.size
        or box.height > 0.75 * page.size
        or abs(box.width - box.height) >= 1.5
        or box.left < page.left - 2
    ):
        return None
    for line in lines:
        if (
            line.box.top - 1 <= box.middle <= line.box.bottom + 1
            and 0 < line.box.left - box.right < 2.5 * page.size
            and line.widest_gap() < COLUMN_GAP * page.size
        ):
            return line if line.box.left < page.left + 0.4 * page.column else None
    return None


class Drawings:
    """Finds the regions of one page. Takes the captions and the drawn words out of lines."""

    def __init__(
        self, words: list[Word], lines: list[Line], shapes: list[Shape], page: PageMetrics
    ) -> None:
        self._page = page
        self._words = words
        self._lines = lines
        # Boxes behind text: grey panels, callouts, code boxes.
        self.panels: list[Box] = []
        self.regions: list[Region] = []
        self.inline: list[InlineDrawing] = []

        drawn = [s for s in shapes if not self._decorates_text(s, shapes)]
        for cluster in _clusters(drawn):
            self._place_cluster(cluster)
        for region in self.regions:
            self._take_in_words(region)
        self._add_regions_without_shapes()
        self._merge_regions()
        self._recognise_formulas()
        self.regions = [r for r in self.regions if not self._is_leftover(r)]
        self._add_rotated_words()
        self._remove_drawn_words_from_lines()
        self._attach_captions()
        for region in self.regions:
            region.kind = _final_kind(region, page.size)

    # --- Shapes that only decorate text

    def _decorates_text(self, shape: Shape, shapes: list[Shape]) -> bool:
        if shape.kind != "path":
            return False
        if self._is_underline(shape.box) or self._is_highlight(shape):
            return True
        if self._is_panel(shape):
            self.panels.append(shape.box)
            return True
        if self._is_callout_bar(shape, shapes):
            self._add_callout(shape.box)
            return True
        return False

    def _is_underline(self, box: Box) -> bool:
        if box.height >= 2.6 or box.width <= 2:
            return False
        for line in self._lines:
            if (
                line.kind in (*RUNNING_TEXT, "caption")
                and -0.5 * line.size < box.top - line.baseline < 0.45 * line.size
                and line.box.left - 3 <= box.left
                and box.right <= line.box.right + 4
            ):
                # Under mathematics it may be the bar of a fraction.
                return not any(
                    w.mathematical and w.box.right > box.left and w.box.left < box.right
                    for w in line.words
                )
        return False

    def _is_highlight(self, shape: Shape) -> bool:
        """A marked passage, or the pill behind a code name."""
        page, box = self._page, shape.box
        part_of_line = box.height <= 2.2 * page.size and box.width < 0.99 * page.column
        plain = box.height <= 1.6 * page.size and shape.fill and not shape.stroke
        return bool(
            (part_of_line or plain)
            and box.height > 4
            and self._is_within_line(box)
            and not any(w.mathematical for w in self._words_in(box, margin=0))
        )

    def _is_within_line(self, box: Box) -> bool:
        return any(
            line.kind in RUNNING_TEXT
            and min(line.box.bottom, box.bottom) - max(line.box.top, box.top) > -1.5
            and line.box.left - 4 <= box.left
            and box.right <= line.box.right + 6
            for line in self._lines
        )

    def _is_panel(self, shape: Shape) -> bool:
        page, box = self._page, shape.box
        if box.width < 0.8 * page.column:
            return False
        inside = [
            line
            for line in self._lines
            if box.left - 4 <= line.box.left
            and line.box.right <= box.right + max(4, 0.1 * page.column)
            and box.top - 3 <= line.box.middle <= box.bottom + 3
        ]
        if not inside:
            return False
        only = inside[0] if len(inside) == 1 else None
        holds_text = (
            box.height > 6
            and all(line.kind in (*PROSE, "math") for line in inside)
            and any(line.kind != "caption" for line in inside)
        )
        behind_one_line = (
            only is not None
            and only.kind != "columns"
            and not shape.stroke
            and only.box.left < box.left + 2 * page.size
        )
        if not holds_text and not behind_one_line:
            return False
        has_full_line = only is not None or any(
            line.box.width > 0.5 * box.width or line.kind == "code" for line in inside
        )
        textual = sum(
            len(line.text)
            for line in inside
            if only is not None or line.kind in ("body", "code", "heading")
        )
        return has_full_line and textual >= 0.5 * sum(len(line.text) for line in inside)

    def _is_callout_bar(self, shape: Shape, shapes: list[Shape]) -> bool:
        """A thin bar at the margin with text to its right, unless it is a table's edge."""
        page, box = self._page, shape.box
        if (
            shape.stroke
            or not self._looks_like_bar(box)
            or box.left < page.left - 4
            or not any(
                line.kind in RUNNING_TEXT
                and 0 < line.box.left - box.right < 3 * page.size
                and box.top - 2 < line.box.middle < box.bottom + 2
                for line in self._lines
            )
        ):
            return False
        return not any(
            other is not shape
            and other.box.width > 3 * page.size
            and other.box.height < 5
            and abs(other.box.left - box.left) < 5
            and box.top - 4 < other.box.top < box.bottom + 4
            for other in shapes
        )

    def _looks_like_bar(self, box: Box) -> bool:
        size = self._page.size
        return box.width < 5 and box.height > 1.2 * size and box.left < self._page.left + 1.5 * size

    def _add_callout(self, bar: Box) -> None:
        self.panels.append(Box(bar.left, bar.top - 2, self._page.right + 5, bar.bottom + 2))

    # --- From groups of shapes to regions

    def _place_cluster(self, shapes: list[Shape]) -> None:
        """Makes the group a region, unless it belongs to the text."""
        box = bounds(s.box for s in shapes)
        if self._is_inline_math(box) or self._is_text_fraction(box, shapes):
            return
        if not self._is_decoration(box, shapes):
            self.regions.append(Region(box, "figure", shapes))

    def _is_inline_math(self, box: Box) -> bool:
        """A root or the bar of a fraction inside a line of text."""
        size = self._page.size
        if box.height >= 3 * size or box.width >= 0.6 * self._page.column:
            return False
        near = self._math_near(box)
        line = next((line for line in self._lines if self._hosts(line, box)), None)
        if not near or line is None:
            return False
        drawn = [w for w in near if _centre_in(w, box, margin=2)]
        if box.height < 2.5:  # a bar: what stands over and under it
            drawn += [
                w for w in near if w.box.left > box.left - 2 and w.box.right < box.right + 2
            ] or near
        parts = {
            w
            for w in near
            if abs(w.ink.middle - box.middle) < 1.1 * size
            and box.left - 1 < w.box.center < box.right + 1
        }
        for other in list(self._lines):  # the numerator and denominator join the line
            if other is line or other.kind == "code" or parts.isdisjoint(other.words):
                continue
            line.words += [w for w in other.words if w in parts]
            other.words = [w for w in other.words if w not in parts]
            if other.words:
                other.fit()
            else:
                self._lines.remove(other)
        line.absorb([])
        zone = bounds([box, *(w.ink for w in drawn), *(w.ink for w in parts)])
        zone = zone._replace(left=box.left - 1, right=box.right + 1)
        self.inline.append(InlineDrawing(line, zone))
        return True

    def _hosts(self, line: Line, box: Box) -> bool:
        reach = 0.6 * self._page.size
        return (
            line.kind in RUNNING_TEXT
            and line.box.top - reach < box.middle < line.box.bottom + reach
            and line.box.left <= box.left + 1
            and any(
                not w.mathematical
                and (w.box.right <= box.left + 1 or w.box.left >= box.right - 1)
                for w in line.words
            )
        )

    def _math_near(self, box: Box) -> list[Word]:
        reach = 1.2 * self._page.size
        return [
            w
            for w in self._words
            if w.mathematical
            and w.box.right > box.left - 2
            and w.box.left < box.right + 2
            and w.ink.bottom > box.top - reach
            and w.ink.top < box.bottom + reach
        ]

    def _is_text_fraction(self, box: Box, shapes: list[Shape]) -> bool:
        """A fraction set in the text font: a short rule, text centred above and below it."""
        page = self._page
        if (
            box.height >= 3
            or len(shapes) != 1
            or box.width >= 0.7 * page.column
            or self._math_near(box)
        ):
            return False
        over = [
            w for w in self._words if box.left - 3 < w.box.left and w.box.right < box.right + 3
        ]
        above = [w for w in over if 0 < box.middle - w.ink.middle < 1.3 * page.size]
        below = [w for w in over if 0 < w.ink.middle - box.middle < 1.3 * page.size]
        for part in (above, below):
            if not part or (
                abs(bounds(w.box for w in part).center - box.center) >= 0.1 * box.width + 3
            ):
                return False
        region = Region(box, "formula", shapes)
        region.add_words(above + below)
        self.regions.append(region)
        for line in self._lines:
            if not set(region.words).isdisjoint(line.words):
                line.kind = "math"
        return True

    def _is_decoration(self, box: Box, shapes: list[Shape]) -> bool:
        page = self._page
        holds_words = bool(self._words_in(box, margin=2))
        if not holds_words and all(s.box.height < 3 for s in shapes) and box.height < 3:
            if not self._math_near(box):
                return True  # a rule
        if not holds_words and box.width < 32:  # an icon, a callout's bar, a copy button
            if (
                box.left < page.left + 2
                or any(panel.touches(box) for panel in self.panels)
                or self._is_within_line(box)
            ):
                for shape in shapes:
                    if self._looks_like_bar(shape.box):
                        self._add_callout(shape.box)
                return True
        if box.width <= 0.9 * page.column:
            return False
        beside = [
            line
            for line in self._lines
            if box.left - 2 <= line.box.left and box.top - 2 <= line.box.middle <= box.bottom + 2
        ]
        if beside and all(line.kind == "code" for line in beside):
            # The outline of a code box drawn edge by edge, perhaps with a button in it.
            if all(
                min(s.box.width, s.box.height) < 5
                or s.box.width > 0.9 * page.column
                or max(s.box.width, s.box.height) < 28
                for s in shapes
            ):
                self.panels.append(box)
                return True
        return (
            not holds_words
            and not beside
            and all(min(s.box.width, s.box.height) < 6 for s in shapes)
        )

    def _take_in_words(self, region: Region) -> None:
        """Pulls in every word inside the region and grows with it, until nothing changes."""
        while True:
            held = set(region.words)
            inside = {w for w in self._words_in(region.box, margin=1) if w not in held}
            labels = [
                word
                for line in self._lines
                if self._belongs_to(line, region, held | inside)
                for word in line.words
                if word not in held
            ]
            if not inside and not labels:
                return
            region.add_words([w for w in self._words if w in inside] + labels)

    def _belongs_to(self, line: Line, region: Region, drawn: set[Word]) -> bool:
        """Whether a whole line goes into the region: the rest of a label or a formula."""
        beside = region.box.top + 1 < line.box.middle < region.box.bottom - 1
        overlaps = not drawn.isdisjoint(line.words)
        if line.kind in ("math", "columns", "other"):
            return overlaps or beside
        if line.kind in RUNNING_TEXT:
            short = line.box.width < 0.45 * self._page.column and line.drawn_bullet is None
            return overlaps or region.kind == "figure" and beside and short
        return False

    def _add_regions_without_shapes(self) -> None:
        """Formulas made of characters only, and lines that don't read as text."""
        drawn = self._drawn_words()
        for line in self._lines:
            if line.kind not in ("math", "columns", "other") or not drawn.isdisjoint(line.words):
                continue
            if (
                line.kind == "other"
                and not line.in_drawing
                and line.family == self._page.family
                and not any(self._is_just_beside(line, region) for region in self.regions)
            ):
                continue
            kind: RegionKind = "formula" if line.kind == "math" else "unsure"
            box = bounds(w.ink for w in line.words)
            self.regions.append(Region(box, kind, words=list(line.words)))

    def _is_just_beside(self, line: Line, region: Region) -> bool:
        distance = max(region.box.top - line.box.bottom, line.box.top - region.box.bottom)
        return 0 <= distance < 2.2 * self._page.size

    def _merge_regions(self) -> None:
        """In a single column, everything in one vertical band is one picture."""
        merged = True
        while merged:
            merged = False
            self.regions.sort(key=lambda r: r.box.top)
            for index, (upper, lower) in enumerate(zip(self.regions, self.regions[1:])):
                if self._are_one(upper, lower):
                    region = Region(
                        upper.box.union(lower.box),
                        _merged_kind(upper, lower),
                        upper.shapes + lower.shapes,
                        list(dict.fromkeys(upper.words + lower.words)),
                    )
                    self._take_in_words(region)
                    self.regions[index : index + 2] = []
                    self.regions.append(region)
                    merged = True
                    break

    def _are_one(self, upper: Region, lower: Region) -> bool:
        size = self._page.size
        kinds = {upper.kind, lower.kind}
        gap = lower.box.top - upper.box.bottom
        if gap < 0 and kinds != {"formula"}:
            return True
        if kinds == {"formula"}:
            limit = 0.75 * size
        elif "formula" in kinds:
            limit = 0.9 * size
        else:
            limit = 2.6 * size
        return gap < limit and not self._has_prose_between(upper.box, lower.box)

    def _has_prose_between(self, upper: Box, lower: Box) -> bool:
        start, end = min(upper.bottom, lower.bottom), max(upper.top, lower.top)
        return any(
            line.kind in PROSE and start - 2 <= line.box.middle <= end + 2 for line in self._lines
        )

    def _recognise_formulas(self) -> None:
        """A figure whose text is mathematics is a formula."""
        for region in self.regions:
            if (
                region.kind != "figure"
                or not region.words
                or region.box.height >= 7 * self._page.size
                or any(s.kind == "image" for s in region.shapes)
            ):
                continue
            total = sum(len(w.text) for w in region.words)
            mathematical = sum(len(w.text) for w in region.words if w.mathematical)
            only_rules = all(s.box.height < 3 or not s.stroke for s in region.shapes)
            if mathematical > 0.7 * total or only_rules and mathematical > 0.3 * total:
                region.kind = "formula"

    def _is_leftover(self, region: Region) -> bool:
        """A small mark or a coloured band without text."""
        page, box = self._page, region.box
        if region.words:
            return False
        small = box.height < 1.2 * page.size and box.width < 3 * page.size
        band = (
            box.height < 0.8 * page.size
            and box.width > 0.9 * page.column
            and all(s.kind == "path" and not s.stroke for s in region.shapes)
        )
        return small or band

    def _add_rotated_words(self) -> None:
        """Rotated text is the label of the axis next to it; otherwise nobody can tell."""
        drawn = self._drawn_words()
        rotated = [w for w in self._words if w.rotated and w not in drawn]
        alone = []
        for word in rotated:
            for region in self.regions:
                if region.shapes and region.box.touches(word.ink, dx=2.5 * self._page.size):
                    region.add_words([word])
                    break
            else:
                alone.append(word)
        self.regions += [Region(word.ink, "unsure", words=[word]) for word in alone]

    # --- The text around the regions

    def _remove_drawn_words_from_lines(self) -> None:
        drawn = self._drawn_words()
        for line in list(self._lines):
            rest = [w for w in line.words if w not in drawn]
            if not rest:
                self._lines.remove(line)
            elif len(rest) < len(line.words):
                line.words = rest
                line.fit()

    def _attach_captions(self) -> None:
        used: set[Line] = set()
        for region in sorted(self.regions, key=lambda r: r.box.top):
            if region.kind == "formula":
                continue
            free = [line for line in self._lines if line not in used]
            first = self._caption_below(region, free) or self._caption_above(region, free)
            if first is not None:
                region.caption = [first, *self._rest_of_caption(first)]
                used.update(region.caption)
        self._lines[:] = [line for line in self._lines if line not in used]

    def _caption_below(self, region: Region, lines: list[Line]) -> Line | None:
        page = self._page
        below = [
            line
            for line in lines
            if -4 <= line.box.top - region.box.bottom < 3.5 * page.size + 2
        ]
        for line in below[:2]:
            centred = (
                abs(line.box.center - (page.left + page.right) / 2) < 0.08 * page.column
                and line.box.left > page.left + 4
            )
            if line.kind == "caption" or (
                line.size < 0.93 * page.size
                and line.family == page.family
                and len(line.words) >= 3
                and (centred or line.box.width > 0.9 * page.column)
            ):
                return line
            if line.kind in PROSE:
                return None
        return None

    def _caption_above(self, region: Region, lines: list[Line]) -> Line | None:
        """Only a table has its caption above."""
        above = [
            line
            for line in lines
            if -4 <= region.box.top - line.box.bottom < 3.5 * self._page.size - 2
        ]
        if above and above[-1].kind == "caption" and above[-1].text.lower().startswith("table"):
            return above[-1]
        return None

    def _rest_of_caption(self, first: Line) -> Iterator[Line]:
        page = self._page
        spacing = (2.6 if first.size < 0.93 * page.size else 1.9) * first.size
        last = first
        for line in self._lines[self._lines.index(first) + 1 :]:
            body_text = (
                page.is_body_size(first.size)
                and line.kind == "body"
                and line.box.left < page.left + 3
            )
            if (
                abs(line.size - first.size) >= 0.4
                or line.baseline - last.baseline >= spacing
                or CAPTION.match(line.text)
                or line.first.bold != first.first.bold
                or body_text
            ):
                return
            yield line
            last = line

    def _drawn_words(self) -> set[Word]:
        return {word for region in self.regions for word in region.words}

    def _words_in(self, box: Box, margin: float) -> list[Word]:
        return [w for w in self._words if _centre_in(w, box, margin)]


def _centre_in(word: Word, box: Box, margin: float) -> bool:
    return box.contains(word.box.center, word.ink.middle, margin)


def _clusters(shapes: list[Shape]) -> list[list[Shape]]:
    """Groups of shapes that lie close together."""
    clusters: list[tuple[Box, list[Shape]]] = []
    for shape in shapes:
        box, group = shape.box, [shape]
        apart = []
        for cluster in clusters:
            if cluster[0].touches(box, _CLUSTER_GAP, _CLUSTER_GAP):
                box, group = box.union(cluster[0]), group + cluster[1]
            else:
                apart.append(cluster)
        clusters = [*apart, (box, group)]
    return [group for _, group in clusters]


def _merged_kind(a: Region, b: Region) -> RegionKind:
    kinds: tuple[RegionKind, ...] = ("figure", "formula", "unsure")
    return next(kind for kind in kinds if kind in (a.kind, b.kind))


def _final_kind(region: Region, body_size: float) -> RegionKind:
    """Tells tables from figures, by the caption or by their grid."""
    if region.kind != "figure":
        return region.kind
    caption = region.caption[0].text.lower() if region.caption else ""
    if caption.startswith("table"):
        return "table"
    if caption.startswith("fig") or not _has_grid(region, body_size):
        return "figure"
    return "table"


def _has_grid(region: Region, body_size: float) -> bool:
    """Lines or fills in at least three rows spanning the region, with text in columns."""
    if len(region.words) <= 6 or any(
        s.kind != "path" or s.segment_count > 9 for s in region.shapes
    ):
        return False
    width = region.box.width
    row: Callable[[Shape], int] = lambda shape: round(shape.box.top / 3)
    full_rows = {row(s) for s in region.shapes if s.box.width > 0.9 * width}
    cells = [s for s in region.shapes if s.box.height < 60]
    counts = Counter(row(s) for s in cells)
    covered: defaultdict[int, float] = defaultdict(float)
    for cell in cells:
        covered[row(cell)] += cell.box.width
    grid_rows = [y for y, count in counts.items() if count >= 2 and covered[y] > 0.93 * width]
    return (len(full_rows) >= 3 or len(grid_rows) >= 3) and any(
        line.widest_gap() > body_size for line in build_lines(region.words)
    )
