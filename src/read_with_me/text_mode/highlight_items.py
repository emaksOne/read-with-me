"""Finds the words and pictures of a converted page that the reader's highlights are on.

A highlight is a box per line, measured in the desktop's PDF viewer; the words' boxes are
the converter's. Both are as high as a line of text, but never exactly the same.
"""

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Any, Literal

from read_with_me.storage import Highlight
from read_with_me.text_mode.geometry import Box

# A word counts when at least this much of its width is covered.
_COVERED = 0.5
# A fraction's letters, which have the boxes, are narrower than its bar.
_INLINE_COVERED = 0.3
# Boxes are on the same line when they share this much of the lower one's height. Boxes of
# neighbouring lines overlap too where lines are set tightly.
_SAME_LINE = 0.5


@dataclass(frozen=True)
class _Item:
    box: Box
    kind: Literal["word", "inline", "picture"]


def highlighted_items(page: dict[str, Any], highlights: Iterable[Highlight]) -> list[dict[str, Any]]:
    """For each highlight of the page that is on any item, in the given order:

    runs: [first, last] of items next to each other that are covered: words and pictures
    inside a line. pictures: the highlight's boxes on each larger picture, as [x, y, width,
    height] in fractions of the picture.
    """
    items = list(_items(page["blocks"]))
    result = []
    for highlight in highlights:
        rects = [Box(x, y, x + w, y + h) for x, y, w, h in highlight.rects]
        covered = _covered(items, rects)
        pictures = [
            {"item": number, "boxes": boxes}
            for number, item in enumerate(items)
            if item.kind == "picture" and (boxes := _boxes_on(item.box, rects))
        ]
        if covered or pictures:
            result.append(
                {
                    "id": highlight.id,
                    "color": highlight.color,
                    "runs": _runs(covered),
                    "pictures": pictures,
                }
            )
    return result


def _items(blocks: list[dict[str, Any]]) -> Iterator[_Item]:
    """The page's words and pictures in the order of buildBlocks() in text-blocks.js."""
    for block in blocks:
        if block["type"] == "code":
            for line in block["lines"]:
                yield from (_word(word) for word in line)
        elif block["type"] == "picture":
            picture = _Item(_box(block["picture"]), "picture")
            caption = list(_spans(block.get("caption", [])))
            yield from [*caption, picture] if block.get("caption_above") else [picture, *caption]
        else:
            if block.get("marker"):
                yield _word(block["marker"])
            yield from _spans(block["spans"])


def _spans(spans: list[dict[str, Any]]) -> Iterator[_Item]:
    for span in spans:
        yield _Item(_box(span["picture"]), "inline") if "picture" in span else _word(span)


def _word(word: dict[str, Any]) -> _Item:
    return _Item(_box(word), "word")


def _box(data: dict[str, Any]) -> Box:
    x, y, width, height = data["box"]
    return Box(x, y, x + width, y + height)


def _covered(items: list[_Item], rects: list[Box]) -> list[int]:
    """The numbers of the covered words and pictures inside lines."""
    enough = {"word": _COVERED, "inline": _INLINE_COVERED}
    covered = {
        number
        for number, item in enumerate(items)
        if item.kind != "picture" and _coverage(item.box, rects) >= enough[item.kind]
    }
    # A highlight is one stretch of text, but what stands for a symbol may have no box.
    between = {
        number
        for number, item in enumerate(items)
        if item.kind == "inline" and number - 1 in covered and number + 1 in covered
    }
    return sorted(covered | between)


def _on_line(box: Box, rect: Box) -> bool:
    shared = box.intersection(rect)
    return shared.width > 0 and shared.height >= _SAME_LINE * min(box.height, rect.height)


def _coverage(box: Box, rects: list[Box]) -> float:
    """How much of the box's width the rects on its line cover together."""
    covered, reached = 0.0, box.left
    for rect in sorted(rect for rect in rects if _on_line(box, rect)):
        covered += max(0.0, min(rect.right, box.right) - max(rect.left, reached))
        reached = max(reached, rect.right)
    return covered / box.width if box.width > 0 else 0.0


def _boxes_on(picture: Box, rects: list[Box]) -> list[list[float]]:
    boxes = []
    for rect in rects:
        if not _on_line(picture, rect):
            continue  # a line beside the picture that only reaches into its margin
        part = rect.intersection(picture)
        boxes.append(
            [
                round((part.left - picture.left) / picture.width, 4),
                round((part.top - picture.top) / picture.height, 4),
                round(part.width / picture.width, 4),
                round(part.height / picture.height, 4),
            ]
        )
    return boxes


def _runs(numbers: list[int]) -> list[list[int]]:
    runs: list[list[int]] = []
    for number in numbers:
        if runs and runs[-1][1] == number - 1:
            runs[-1][1] = number
        else:
            runs.append([number, number])
    return runs
