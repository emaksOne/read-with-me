"""Turning the matched words of a line into the runs of text to draw."""

from collections.abc import Sequence

from read_with_me.line_fitting import Color, Fit, PagePixels, PlacedWord
from read_with_me.processed_pages import Run
from read_with_me.typeface import Piece, advance, ink_of

# Text is laid out at this font size and scaled.
_LAYOUT_SIZE = 256


def runs_to_draw(page: PagePixels, fit: Fit) -> list[Run]:
    return [run for words in _words_drawn_together(fit) for run in _lay_out(page, fit, words)]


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
