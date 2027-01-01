"""Words joined into lines of text."""

import re
from collections import Counter
from collections.abc import Iterable
from statistics import median
from typing import Literal

from read_with_me.text_mode.geometry import Box
from read_with_me.text_mode.pdf_page import Word

LineKind = Literal[
    "body",
    "heading",
    "code",
    "math",
    "caption",
    "columns",  # words far apart: a table row, or labels side by side
    "other",
]
RUNNING_TEXT: tuple[LineKind, ...] = ("body", "heading")
# What keeps two drawings apart when it stands between them.
PROSE: tuple[LineKind, ...] = ("body", "heading", "code", "caption")

CAPTION = re.compile(r"^(figure|fig\.?|table|listing|algorithm)\s*[A-Z]?\d", re.I)
# The last four are how Symbol and Wingdings bullets come out of Word documents.
BULLET = re.compile("^[•●○◦▪■▸►‣∙·⁃–—\uf0b7\uf0a7\uf076\uf0d8-]$")
NUMBER = re.compile(r"^(\(?\d{1,3}[.)]|\(?[a-zA-Z][.)]|[ivx]{1,4}[.)])$")
OPERATOR = re.compile(r"[=≈≤≥∑∏∫√∂∇∈±×÷→←∞≠∼]")
# In font sizes: words further apart than this don't read as one line.
COLUMN_GAP = 3.5
SENTENCE_END = re.compile(r"[.!?:;][\"'”’)\]]*$")


class Line:
    def __init__(self, words: list[Word]) -> None:
        self.words = words
        self.kind: LineKind = "other"
        self.drawn_bullet: float | None = None  # where a bullet drawn as a shape starts
        self.in_drawing = False  # a caption below proves that it labels a drawing
        self.panel: int | None = None  # the box it stands in
        self.fit()

    def fit(self) -> None:
        """Takes size and position from the words."""
        self.words.sort(key=lambda w: w.box.left)
        sizes: Counter[float] = Counter()
        for word in self.words:
            sizes[round(word.size, 1)] += len(word.text)
        most = max(sizes.values())
        self.size = max(size for size, count in sizes.items() if count >= 0.5 * most)
        main = [w for w in self.words if abs(w.size - self.size) < 0.8] or self.words
        self.baseline = median(w.baseline for w in main)
        self.box = Box(
            self.words[0].box.left,
            min(w.box.top for w in main),
            max(w.box.right for w in self.words),
            max(w.box.bottom for w in main),
        )

    def absorb(self, words: Iterable[Word]) -> None:
        """Adds fragments such as a script or a numerator, without becoming a higher line."""
        top, bottom, baseline = self.box.top, self.box.bottom, self.baseline
        self.words += words
        self.fit()
        self.box = self.box._replace(top=top, bottom=bottom)
        self.baseline = baseline

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words)

    @property
    def first(self) -> Word:
        return self.words[0]

    @property
    def last(self) -> Word:
        return self.words[-1]

    @property
    def family(self) -> str:
        """The font family of most of its text. Code names inside a sentence don't count."""
        families: Counter[str] = Counter()
        for word in self.words:
            if not word.monospaced:
                families[word.font.family] += len(word.text)
        return families.most_common(1)[0][0] if families else self.first.font.family

    @property
    def starts_with_marker(self) -> bool:
        return bool(BULLET.match(self.first.text) or NUMBER.match(self.first.text))

    def widest_gap(self, skip_marker: bool = False) -> float:
        words = self.words[1:] if skip_marker and self.starts_with_marker else self.words
        gaps = (after.box.left - before.box.right for before, after in zip(words, words[1:]))
        return max(gaps, default=0)

    def math_share(self) -> float:
        return _share(self.words, sum(len(w.text) for w in self.words if w.mathematical))

    def code_share(self) -> float:
        segments = (segment for word in self.words for segment in word.segments)
        return _share(self.words, sum(len(s.text) for s in segments if s.font.monospaced))


def _share(words: list[Word], characters: int) -> float:
    return characters / max(1, sum(len(w.text) for w in words))


def build_lines(words: Iterable[Word]) -> list[Line]:
    """The words as lines from top to bottom. Large words come first, so that scripts and
    other small words can join the line they belong to."""
    drafts: list[_DraftLine] = []
    for word in sorted(words, key=lambda w: (-round(w.size), w.baseline, w.box.left)):
        best = min(
            (draft for draft in drafts if draft.accepts(word)),
            key=lambda draft: abs(word.baseline - draft.baseline),
            default=None,
        )
        if best is None:
            drafts.append(_DraftLine(word))
        else:
            best.add(word)
    return sorted((Line(draft.words) for draft in drafts), key=lambda line: line.baseline)


class _DraftLine:
    """A line while it is collecting words: its first and largest word sets the baseline."""

    def __init__(self, word: Word) -> None:
        self.words = [word]
        self.baseline = word.baseline
        self._size = word.size
        self._top, self._bottom = word.box.top, word.box.bottom

    def accepts(self, word: Word) -> bool:
        overlap = min(self._bottom, word.ink.bottom) - max(self._top, word.ink.top)
        on_baseline = abs(word.baseline - self.baseline) < 0.25 * self._size
        beside = overlap > 0.6 * max(0.1, word.ink.height) and word.size < 0.95 * self._size
        if not on_baseline and not beside:
            return False
        return word.size > 0.8 * self._size or any(self._adjoin(word, w) for w in self.words)

    def _adjoin(self, small: Word, word: Word) -> bool:
        distance = max(small.box.left - word.box.right, word.box.left - small.box.right)
        return distance < 1.2 * self._size

    def add(self, word: Word) -> None:
        self.words.append(word)
        if word.size > 0.8 * self._size:
            self._top = min(self._top, word.box.top)
            self._bottom = max(self._bottom, word.box.bottom)
