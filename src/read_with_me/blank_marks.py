"""Punctuation printed right after a blank to fill in ("___?"). It often touches the blank's
rule, so it is looked for at the rule's end, not among the words."""

from collections.abc import Sequence

import numpy as np

from read_with_me.line_fitting import (
    INK_CONTRAST,
    PIXELS_PER_POINT,
    Fit,
    PagePixels,
    Patch,
    PlacedWord,
    contrast,
    runs_of,
)
from read_with_me.typeface import Token, Word, ink_of


def place_marks_after_blanks(page: PagePixels, fit: Fit, tokens: Sequence[Token]) -> None:
    """Finds the marks of the line that were not matched with its words, and adds them to fit."""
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
