"""Rectangles on a page, in points from its top left corner."""

from collections.abc import Iterable
from functools import reduce
from typing import NamedTuple


class Box(NamedTuple):
    left: float
    top: float
    right: float
    bottom: float

    @property
    def width(self) -> float:
        return self.right - self.left

    @property
    def height(self) -> float:
        return self.bottom - self.top

    @property
    def center(self) -> float:
        return (self.left + self.right) / 2

    @property
    def middle(self) -> float:
        return (self.top + self.bottom) / 2

    def union(self, other: "Box") -> "Box":
        return Box(
            min(self.left, other.left),
            min(self.top, other.top),
            max(self.right, other.right),
            max(self.bottom, other.bottom),
        )

    def intersection(self, other: "Box") -> "Box":
        """The common part; its width or height is negative if there is none."""
        return Box(
            max(self.left, other.left),
            max(self.top, other.top),
            min(self.right, other.right),
            min(self.bottom, other.bottom),
        )

    def grown(self, margin: float) -> "Box":
        return Box(
            self.left - margin, self.top - margin, self.right + margin, self.bottom + margin
        )

    def touches(self, other: "Box", dx: float = 0, dy: float = 0) -> bool:
        """Whether the boxes overlap or are at most dx and dy apart."""
        return (
            self.left - dx <= other.right
            and other.left - dx <= self.right
            and self.top - dy <= other.bottom
            and other.top - dy <= self.bottom
        )

    def contains(self, x: float, y: float, margin: float = 0) -> bool:
        return (
            self.left - margin <= x <= self.right + margin
            and self.top - margin <= y <= self.bottom + margin
        )


def bounds(boxes: Iterable[Box]) -> Box:
    """The smallest box around all of them; there must be at least one."""
    return reduce(Box.union, boxes)
