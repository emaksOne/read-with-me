"""What a single page can't tell: the book's body font, margins, line spacing, repeated
headers and footers, and the words it uses."""

import re
from collections import Counter, OrderedDict
from dataclasses import dataclass

import pypdfium2 as pdfium

from read_with_me.text_mode.lines import CAPTION, build_lines
from read_with_me.text_mode.pdf_page import NAMELESS, PageContent, Word, read_page

# About this many pages, spread over the book, are enough to learn from.
_SAMPLED_PAGES = 40
# Neighbouring pages are needed again and again; the rest would only fill the memory.
_CACHED_PAGES = 60
# Headers and footers are looked for this close to the edge, as a share of the height...
_EDGE = 0.09
# ...and must come back within this many pages.
_NEARBY_PAGES = 4


@dataclass(frozen=True)
class Margins:
    left: float
    right: float


@dataclass(frozen=True)
class BookProfile:
    family: str
    size: float
    margins: tuple[Margins, Margins]  # of even and of odd pages
    line_pitch: float
    numbered_captions: bool  # "Figure 3: ..." rather than bare captions
    word_counts: Counter[str]


@dataclass(frozen=True)
class PageMetrics:
    """The profile as it applies to one page."""

    profile: BookProfile
    number: int
    width: float
    height: float

    @property
    def family(self) -> str:
        return self.profile.family

    @property
    def size(self) -> float:
        """The size of body text; the rules measure distances in it."""
        return self.profile.size

    @property
    def left(self) -> float:
        return self.profile.margins[self.number % 2].left

    @property
    def right(self) -> float:
        return self.profile.margins[self.number % 2].right

    @property
    def column(self) -> float:
        return self.right - self.left

    @property
    def line_pitch(self) -> float:
        return self.profile.line_pitch

    @property
    def numbered_captions(self) -> bool:
        return self.profile.numbered_captions

    def is_body_size(self, size: float) -> bool:
        return _is_close(size, self.size)


def _is_close(size: float, body_size: float) -> bool:
    return abs(size - body_size) <= 0.06 * body_size


class SourceBook:
    """An open PDF with its profile. Reading a page is slow, so recent pages are kept."""

    def __init__(self, pdf: pdfium.PdfDocument, text: str) -> None:
        """text is the book's whole text, used only to count words."""
        self.pdf = pdf
        self.page_count = len(pdf)
        self._pages: OrderedDict[int, PageContent | Exception] = OrderedDict()
        self.profile = self._learn(text)

    def page(self, number: int) -> PageContent:
        """Raises what read_page raises."""
        found = self._pages.get(number)
        if found is None:
            try:
                found = read_page(self.pdf, number)
            except Exception as error:
                found = error
            self._pages[number] = found
            if len(self._pages) > _CACHED_PAGES:
                self._pages.popitem(last=False)
        self._pages.move_to_end(number)
        if isinstance(found, Exception):
            raise found
        return found

    def metrics(self, page: PageContent) -> PageMetrics:
        return PageMetrics(self.profile, page.number, page.width, page.height)

    def running_header_and_footer(self, page: PageContent) -> list[Word]:
        """Words at the page's edge that come back at the same height on a nearby page,
        digits aside. A line without a number or a real word may be a drawing's label."""
        nearby: Counter[tuple[str, int]] = Counter()
        for number in self._near(page.number):
            if number != page.number:
                nearby.update({(pattern, y) for pattern, y, _ in self._edge_lines(number)})
        found = []
        for pattern, y, words in self._edge_lines(page.number):
            repeated = any(nearby[(pattern, y + shift)] for shift in (-1, 0, 1))
            if repeated and re.search(r"#|[A-Za-z]{4}|^[ivxlc]+$", pattern):
                found += words
        return found

    def code_padding(self, number: int) -> float | None:
        """The distance from a code box's edge to its leftmost text, here or on a nearby
        page; None if there is no such box."""
        closest: float | None = None
        padding: float | None = None
        for near in self._near(number):
            page = self._page_or_none(near)
            if page is None:
                continue
            column = self.metrics(page).column
            boxes = [
                s.box
                for s in page.shapes
                if s.box.width > 0.7 * column
                and s.box.height < 0.95 * page.height
                and not (s.is_white and s.box.height > 0.8 * page.height)
            ]
            for word in page.words:
                if not word.monospaced or word.rotated:
                    continue
                edges = [
                    b.left
                    for b in boxes
                    if b.top - 2 <= word.ink.middle <= b.bottom + 2
                    and b.left - 3 <= word.box.left
                    and b.height > 0.9 * word.size
                ]
                if not edges:
                    continue
                distance = word.box.left - max(edges)
                if distance < 3 * word.size and (closest is None or distance < closest):
                    closest, padding = distance, word.first_origin - max(edges)
        return padding

    def _near(self, number: int) -> range:
        return range(
            max(1, number - _NEARBY_PAGES), min(self.page_count, number + _NEARBY_PAGES) + 1
        )

    def _page_or_none(self, number: int) -> PageContent | None:
        try:
            return self.page(number)
        except Exception:  # an unreadable neighbour only teaches nothing
            return None

    def _edge_lines(self, number: int) -> list[tuple[str, int, list[Word]]]:
        """The lines near the top and bottom: text with digits masked, height, words."""
        page = self._page_or_none(number)
        if page is None:
            return []
        top, bottom = _EDGE * page.height, (1 - _EDGE) * page.height
        words = [
            w for w in page.words if not w.rotated and (w.box.bottom < top or w.box.top > bottom)
        ]
        return [
            (re.sub(r"\d+", "#", line.text), round(line.baseline), line.words)
            for line in build_lines(words)
        ]

    def _learn(self, text: str) -> BookProfile:
        step = max(1, self.page_count // _SAMPLED_PAGES)
        characters: Counter[tuple[str, float]] = Counter()  # by font family and size
        monospaced = set()
        pages = []
        for number in range(1 + step // 2, self.page_count + 1, step):
            page = self._page_or_none(number)
            if page is None:
                continue
            upright = [w for w in page.words if not w.rotated]
            for word in upright:
                characters[(word.font.family, round(word.size, 1))] += len(word.text)
            monospaced |= {w.font.family for w in page.words if w.monospaced}
            pages.append((number, build_lines(upright)))

        families: Counter[str] = Counter()
        for (family, _), count in characters.items():
            if family not in monospaced:
                families[family] += count
        family = families.most_common(1)[0][0] if families else NAMELESS
        sizes = [(count, size) for (name, size), count in characters.items() if name == family]
        size = max(sizes)[1] if sizes else 10.0

        starts: tuple[Counter[int], Counter[int]] = (Counter(), Counter())
        ends: tuple[Counter[int], Counter[int]] = (Counter(), Counter())
        pitches: Counter[float] = Counter()
        for number, lines in pages:
            body = [_is_close(line.size, size) and len(line.text) > 40 for line in lines]
            for line, is_body in zip(lines, body):
                if is_body:
                    starts[number % 2][round(line.box.left)] += 1
                    ends[number % 2][round(line.box.right)] += 1
            for line, below, is_body in zip(lines, lines[1:], body):
                pitch = below.baseline - line.baseline
                if is_body and _is_close(below.size, size) and 0 < pitch < 3 * size:
                    pitches[round(pitch * 2) / 2] += 1
        return BookProfile(
            family=family,
            size=size,
            margins=_margins(starts, ends),
            line_pitch=pitches.most_common(1)[0][0] if pitches else 1.3 * size,
            numbered_captions=any(CAPTION.match(line.text) for _, lines in pages for line in lines),
            word_counts=Counter(re.findall(r"[a-z]+(?:-[a-z]+)*", text.lower())),
        )


def _margins(
    starts: tuple[Counter[int], Counter[int]], ends: tuple[Counter[int], Counter[int]]
) -> tuple[Margins, Margins]:
    """Where body lines start and end, which may differ between even and odd pages."""
    found: list[Margins | None] = []
    for lefts, rights in zip(starts, ends):
        if not lefts:
            found.append(None)
            continue
        common = 0.15 * lefts.most_common(1)[0][1]
        left = min(x for x, count in lefts.items() if count >= common)
        # The right edge of the longest lines, leaving out the few that stick out.
        passed, right = 0, 0
        for right in sorted(rights, reverse=True):
            passed += rights[right]
            if passed >= 0.03 * rights.total():
                break
        found.append(Margins(left, right))
    even, odd = found
    fallback = even or odd or Margins(50, 540)
    return even or fallback, odd or fallback
