"""What is visible on one PDF page: its words and its drawn shapes.

PDFium's own text extraction isn't enough: it returns text that is clipped away, guesses
at spaces, and doesn't tell fonts apart. So this reads characters one by one and checks
each against the clip of the object that draws it.
"""

import ctypes
import math
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any, Literal

import pypdfium2 as pdfium
import pypdfium2.raw as raw

from read_with_me.text_mode.geometry import Box, bounds

_MONOSPACED = (
    "mono", "menlo", "courier", "consol", "typewriter", "cmtt", "source code", "inconsolata",
)  # fmt: skip
_MATHEMATICAL = (
    "katex_math", "katex_size", "katex_ams", "katex_cal", "math", "cmmi", "cmsy", "cmex",
    "symbol", "stix",
)  # fmt: skip
# The name given to fonts that have none (Type 3), followed by a number.
NAMELESS = "#"

# In font sizes: a wider gap between two characters separates words.
_WORD_GAP = 0.16
# In font sizes: the same for monospaced text, from the start of one character to the next.
_MONOSPACED_STEP = 0.9
# A nameless font whose letters are this much wider than the main one's is its bold.
_BOLD_WIDTH_RATIO = 1.05

UNKNOWN_CHARACTER = "\ufffd"
_ZERO_WIDTH = ("\ufeff", "\u200b")
# PDFium's stand-ins for a hyphen at a line end.
_LINE_END_HYPHENS = (0x02, 0xFFFE)

Color = tuple[int, int, int, int]
Matrix = tuple[float, float, float, float, float, float]
_IDENTITY: Matrix = (1, 0, 0, 1, 0, 0)


class UnsupportedPageError(ValueError):
    """The conversion rules can't read this page; it has to be shown as a picture."""


@dataclass(frozen=True)
class Font:
    name: str
    bold: bool
    italic: bool
    monospaced: bool
    mathematical: bool

    @property
    def nameless(self) -> bool:
        return self.name.startswith(NAMELESS)

    @property
    def family(self) -> str:
        """The name without its weight: text in bold still belongs to the body font."""
        if self.nameless:
            return NAMELESS
        name = self.name.replace(",", "-").split("-")[0]
        return name.replace("PSMT", "").replace("MT", "")


@dataclass(frozen=True)
class Segment:
    """A part of a word in one font."""

    text: str
    font: Font
    bold: bool  # also true for the bold variant of a nameless font
    box: Box


@dataclass(eq=False)  # compared by identity: a word is one place on the page
class Word:
    segments: list[Segment]
    box: Box  # as high as a line of text, like a highlight
    ink: Box  # as high as its letters
    baseline: float
    size: float
    mathematical: bool
    rotated: bool
    color: Color | None
    after_space: bool  # whether the PDF has a space before it
    first_origin: float  # where its first and last characters start
    last_origin: float

    def __post_init__(self) -> None:
        self.text = "".join(segment.text for segment in self.segments)
        self.monospaced = all(segment.font.monospaced for segment in self.segments)
        self.bold = all(segment.bold for segment in self.segments)

    @property
    def font(self) -> Font:
        return self.segments[0].font

    @property
    def unreadable(self) -> bool:
        """Whether the PDF doesn't say which character a glyph stands for."""
        return any(
            character == UNKNOWN_CHARACTER or "\ue000" <= character <= "\uf8ff"
            for character in self.text
        )


@dataclass(eq=False)
class Shape:
    box: Box
    kind: Literal["path", "image", "shading"]
    fill: Color | None = None
    stroke: Color | None = None
    segment_count: int = 0

    @property
    def is_white(self) -> bool:
        return self.stroke is None and self.fill is not None and min(self.fill[:3]) >= 252


@dataclass(frozen=True)
class PageContent:
    number: int
    width: float
    height: float
    words: list[Word]  # in the PDF's own order
    shapes: list[Shape]


def read_page(pdf: pdfium.PdfDocument, number: int) -> PageContent:
    """Raises UnsupportedPageError, or PdfiumError for a page PDFium can't load."""
    page = pdf[number - 1]
    try:
        width, height = page.get_size()
        if page.get_rotation() or page.get_bbox()[:2] != (0.0, 0.0):
            raise UnsupportedPageError("the page is rotated, or its origin is not its corner")
        objects = _PageObjects(page, width, height)
        text_page = page.get_textpage()
        try:
            glyphs = list(_visible_glyphs(text_page, objects.text_clips, height))
        finally:
            text_page.close()
    finally:
        page.close()
    return PageContent(number, width, height, _words(glyphs), objects.shapes)


class _PageObjects:
    """Walks the page's objects, nested ones included, with the clip that applies to each.

    Boxes in here are in PDF coordinates, where y grows upwards: `top` is the lower edge.
    """

    def __init__(self, page: Any, width: float, height: float) -> None:
        self.shapes: list[Shape] = []
        # The visible area of each text object by its address; None if it's off the page.
        self.text_clips: dict[int, Box | None] = {}
        self._page_height = height
        self._walk(
            raw.FPDFPage_CountObjects, raw.FPDFPage_GetObject, page, _IDENTITY,
            Box(0, 0, width, height),
        )  # fmt: skip

    def _walk(
        self,
        count: Callable[[Any], int],
        get: Callable[[Any, int], Any],
        parent: Any,
        matrix: Matrix,
        clip: Box,
    ) -> None:
        for index in range(count(parent)):
            obj = get(parent, index)
            kind = raw.FPDFPageObj_GetType(obj)
            own_box = _object_box(obj)
            if own_box is None:
                continue
            box = _transform(matrix, own_box)
            overlap = box.intersection(clip)
            if overlap.width < -1 or overlap.height < -1:
                if kind == raw.FPDF_PAGEOBJ_TEXT:
                    self.text_clips[_address(obj)] = None
                if kind != raw.FPDF_PAGEOBJ_FORM:
                    continue
            own_clip = _object_clip(obj)
            visible = clip
            if own_clip is not None:
                visible = clip.intersection(_transform(matrix, own_clip))
            if kind == raw.FPDF_PAGEOBJ_FORM:
                self._walk(
                    raw.FPDFFormObj_CountObjects, raw.FPDFFormObj_GetObject, obj,
                    _compose(_object_matrix(obj), matrix), visible,
                )  # fmt: skip
            elif kind == raw.FPDF_PAGEOBJ_TEXT:
                self.text_clips[_address(obj)] = visible
            else:
                self._add_shape(obj, kind, box.intersection(visible))

    def _add_shape(self, obj: Any, kind: int, seen: Box) -> None:
        if seen.width < 0 or seen.height < 0:
            return
        box = Box(
            seen.left, self._page_height - seen.bottom, seen.right, self._page_height - seen.top
        )
        if kind == raw.FPDF_PAGEOBJ_IMAGE:
            self.shapes.append(Shape(box, "image"))
        elif kind == raw.FPDF_PAGEOBJ_SHADING:
            self.shapes.append(Shape(box, "shading"))
        else:
            fill_mode, strokes = ctypes.c_int(), ctypes.c_int()
            raw.FPDFPath_GetDrawMode(obj, fill_mode, strokes)
            fill = _color(obj, raw.FPDFPageObj_GetFillColor) if fill_mode.value else None
            stroke = _color(obj, raw.FPDFPageObj_GetStrokeColor) if strokes.value else None
            fill = fill if fill and fill[3] else None  # fully transparent
            stroke = stroke if stroke and stroke[3] else None
            if fill or stroke:
                self.shapes.append(
                    Shape(box, "path", fill, stroke, raw.FPDFPath_CountSegments(obj))
                )


@dataclass(frozen=True)
class _TextStyle:
    """What all characters of one text object share."""

    font: Font
    size: float
    rotated: bool
    color: Color | None


@dataclass(frozen=True)
class _Glyph:
    text: str
    style: _TextStyle
    ink: Box
    origin: float
    baseline: float
    cell_left: float  # the space the font reserves for it
    cell_right: float
    starts_word: bool  # something that isn't a visible character came before it
    after_space: bool


def _visible_glyphs(
    text_page: Any, text_clips: dict[int, Box | None], page_height: float
) -> Iterator[_Glyph]:
    left, right, bottom, top, x, y = (ctypes.c_double() for _ in range(6))
    cell = raw.FS_RECTF()
    fonts: dict[int, Font] = {}
    styles: dict[int, _TextStyle] = {}
    starts_word = after_space = True
    high_surrogate = 0
    for index in range(raw.FPDFText_CountChars(text_page)):
        obj = raw.FPDFText_GetTextObject(text_page, index)
        if not obj:  # a line break PDFium adds
            starts_word = after_space = True
            continue
        key = _address(obj)
        clip = text_clips.get(key)
        if clip is None:
            starts_word = True
            continue
        if raw.FPDFText_IsGenerated(text_page, index) == 1:
            continue  # a space PDFium guessed; the gap between the characters decides
        code = raw.FPDFText_GetUnicode(text_page, index)
        if 0xD800 <= code < 0xDC00:  # PDFium gives characters beyond 16 bits in two halves
            high_surrogate = code
            continue
        character = _character(code, high_surrogate)
        high_surrogate = 0
        if character.isspace() or character in _ZERO_WIDTH:
            starts_word = after_space = True
            continue
        raw.FPDFText_GetCharBox(text_page, index, left, right, bottom, top)
        if code < 32 and right.value <= left.value and top.value <= bottom.value:
            continue
        center, middle = (left.value + right.value) / 2, (bottom.value + top.value) / 2
        if not clip.contains(center, middle, margin=0.5):
            starts_word = True
            continue
        style = styles.get(key)
        if style is None:
            style = styles[key] = _text_style(text_page, index, obj, fonts)
        raw.FPDFText_GetLooseCharBox(text_page, index, cell)
        raw.FPDFText_GetCharOrigin(text_page, index, x, y)
        yield _Glyph(
            text=character,
            style=style,
            ink=Box(left.value, page_height - top.value, right.value, page_height - bottom.value),
            origin=x.value,
            baseline=page_height - y.value,
            cell_left=cell.left,
            cell_right=cell.right,
            starts_word=starts_word,
            after_space=after_space,
        )
        starts_word = after_space = False


def _character(code: int, high_surrogate: int) -> str:
    if code in _LINE_END_HYPHENS:
        return "-"
    if 0xDC00 <= code < 0xE000:
        if not high_surrogate:
            return UNKNOWN_CHARACTER
        return chr(0x10000 + ((high_surrogate - 0xD800) << 10) + (code - 0xDC00))
    return chr(code) if code not in (0, 0xFFFF) else UNKNOWN_CHARACTER


def _text_style(text_page: Any, index: int, obj: Any, fonts: dict[int, Font]) -> _TextStyle:
    font_handle = raw.FPDFTextObj_GetFont(obj)
    font_key = _address(font_handle)
    if font_key not in fonts:
        fonts[font_key] = _font(font_handle, number=len(fonts))
    size = ctypes.c_float()
    raw.FPDFTextObj_GetFontSize(obj, size)
    matrix = raw.FS_MATRIX()
    raw.FPDFText_GetMatrix(text_page, index, matrix)
    return _TextStyle(
        font=fonts[font_key],
        size=size.value * (math.hypot(matrix.c, matrix.d) or 1),
        rotated=abs(matrix.b) > 0.2 * abs(matrix.a) + 1e-6,
        color=_color(obj, raw.FPDFPageObj_GetFillColor),
    )


def _font(handle: Any, number: int) -> Font:
    buffer = ctypes.create_string_buffer(128)
    raw.FPDFFont_GetBaseFontName(handle, buffer, 128)
    name = buffer.value.decode("utf-8", "replace").split("+")[-1]
    flags = raw.FPDFFont_GetFlags(handle)
    lower = name.lower()
    return Font(
        name=name or f"{NAMELESS}{number}",
        bold="bold" in lower or "black" in lower,
        italic="italic" in lower or "oblique" in lower,
        monospaced=any(part in lower for part in _MONOSPACED) or (flags > 0 and bool(flags & 1)),
        mathematical=any(part in lower for part in _MATHEMATICAL),
    )


def _words(glyphs: list[_Glyph]) -> list[Word]:
    bold_fonts = _bold_nameless_fonts(glyphs)
    groups: list[list[_Glyph]] = []
    for glyph in glyphs:
        if groups and not _separate(groups[-1], glyph):
            groups[-1].append(glyph)
        else:
            groups.append([glyph])
    words = []
    previous: list[_Glyph] | None = None
    for group in groups:
        words.append(_word(group, bold_fonts, after_gap=_after_gap(previous, group[0])))
        previous = group
    return words


def _gap(word: list[_Glyph], glyph: _Glyph) -> float:
    """The empty space between a word and the next character, by ink or by reserved space,
    whichever is smaller: a slanted letter reaches over its neighbour."""
    gap = glyph.ink.left - max(g.ink.right for g in word)
    if glyph.style.rotated:
        return gap
    end = max(word[-1].ink.right, word[-1].cell_right)
    return min(gap, max(glyph.origin, glyph.cell_left) - end)


def _after_gap(word: list[_Glyph] | None, glyph: _Glyph) -> bool:
    return (
        word is not None
        and not glyph.starts_word
        and _gap(word, glyph) > _WORD_GAP * glyph.style.size
    )


def _separate(word: list[_Glyph], glyph: _Glyph) -> bool:
    """Whether the glyph starts a new word rather than continuing this one."""
    first, last, style = word[0], word[-1], glyph.style
    if glyph.starts_word or style.rotated != first.style.rotated:
        return True
    if style.rotated:
        return False
    if (
        abs(glyph.baseline - first.baseline) > 0.12 * style.size
        or abs(style.size - first.style.size) > 0.12 * style.size
    ):
        return True
    gap = _gap(word, glyph)
    if style.font.monospaced:
        if glyph.origin - last.origin > _MONOSPACED_STEP * style.size:
            return True
    elif gap > _WORD_GAP * style.size:
        return True
    return gap < -0.6 * style.size and glyph.ink.left < min(g.ink.left for g in word)


def _word(glyphs: list[_Glyph], bold_fonts: set[Font], after_gap: bool) -> Word:
    first = glyphs[0]
    ink = bounds(g.ink for g in glyphs)
    box = ink
    if not first.style.rotated:
        for g in glyphs:
            line = Box(
                g.ink.left, g.baseline - 0.8 * g.style.size,
                g.ink.right, g.baseline + 0.22 * g.style.size,
            )  # fmt: skip
            box = box.union(line)
    runs: list[list[_Glyph]] = []
    for g in glyphs:
        if runs and runs[-1][0].style.font == g.style.font:
            runs[-1].append(g)
        else:
            runs.append([g])
    return Word(
        segments=[
            Segment(
                text="".join(g.text for g in run),
                font=run[0].style.font,
                bold=run[0].style.font.bold or run[0].style.font in bold_fonts,
                box=box
                if len(runs) == 1
                else Box(
                    min(g.ink.left for g in run), box.top, max(g.ink.right for g in run), box.bottom
                ),
            )
            for run in runs
        ],
        box=box,
        ink=ink,
        baseline=first.baseline,
        size=first.style.size,
        mathematical=any(g.style.font.mathematical for g in glyphs),
        rotated=first.style.rotated,
        color=first.style.color,
        after_space=first.after_space or after_gap,
        first_origin=first.origin,
        last_origin=glyphs[-1].origin,
    )


def _bold_nameless_fonts(glyphs: list[_Glyph]) -> set[Font]:
    """Type 3 fonts carry no name or weight, so their letters' widths are compared."""
    counts: Counter[Font] = Counter()
    widths: dict[Font, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for glyph in glyphs:
        font = glyph.style.font
        if font.nameless:
            counts[font] += 1
            widths[font][glyph.text].append(glyph.ink.width / glyph.style.size)
    if not counts:
        return set()
    main = counts.most_common(1)[0][0]
    usual = {text: sum(found) / len(found) for text, found in widths[main].items()}
    bold = set()
    for font in counts:
        ratios = [
            sum(found) / len(found) / usual[text]
            for text, found in widths[font].items()
            if text.isalpha() and usual.get(text, 0) > 0
        ]
        if font != main and len(ratios) >= 3 and sum(ratios) / len(ratios) > _BOLD_WIDTH_RATIO:
            bold.add(font)
    return bold


# --- PDFium's objects


def _address(handle: Any) -> int:
    return ctypes.addressof(handle.contents)


def _object_box(obj: Any) -> Box | None:
    left, bottom, right, top = (ctypes.c_float() for _ in range(4))
    if not raw.FPDFPageObj_GetBounds(obj, left, bottom, right, top):
        return None
    return Box(left.value, bottom.value, right.value, top.value)


def _object_matrix(obj: Any) -> Matrix:
    m = raw.FS_MATRIX()
    raw.FPDFPageObj_GetMatrix(obj, m)
    return (m.a, m.b, m.c, m.d, m.e, m.f)


def _object_clip(obj: Any) -> Box | None:
    """The box of the object's own clip, or None if it has none."""
    clip_path = raw.FPDFPageObj_GetClipPath(obj)
    if not clip_path:
        return None
    clip: Box | None = None
    x, y = ctypes.c_float(), ctypes.c_float()
    for path in range(max(0, raw.FPDFClipPath_CountPaths(clip_path))):
        points = []
        for index in range(raw.FPDFClipPath_CountPathSegments(clip_path, path)):
            segment = raw.FPDFClipPath_GetPathSegment(clip_path, path, index)
            if raw.FPDFPathSegment_GetPoint(segment, x, y):
                points.append(Box(x.value, y.value, x.value, y.value))
        if points:
            box = bounds(points)
            clip = box if clip is None else clip.intersection(box)
    return clip


def _color(obj: Any, get: Callable[..., int]) -> Color | None:
    red, green, blue, alpha = (ctypes.c_uint() for _ in range(4))
    if not get(obj, red, green, blue, alpha):
        return None
    return (red.value, green.value, blue.value, alpha.value)


def _compose(first: Matrix, then: Matrix) -> Matrix:
    a, b, c, d, e, f = first
    ta, tb, tc, td, te, tf = then
    return (
        a * ta + b * tc, a * tb + b * td,
        c * ta + d * tc, c * tb + d * td,
        e * ta + f * tc + te, e * tb + f * td + tf,
    )  # fmt: skip


def _transform(matrix: Matrix, box: Box) -> Box:
    a, b, c, d, e, f = matrix
    corners = [(x, y) for x in (box.left, box.right) for y in (box.top, box.bottom)]
    xs = [a * x + c * y + e for x, y in corners]
    ys = [b * x + d * y + f for x, y in corners]
    return Box(min(xs), min(ys), max(xs), max(ys))
