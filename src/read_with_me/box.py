"""Places on a page, as fractions of its size, counted from the top left corner."""

from typing import NamedTuple


class Box(NamedTuple):
    left: float
    top: float
    right: float
    bottom: float

    @property
    def height(self) -> float:
        return self.bottom - self.top

    @property
    def middle(self) -> float:
        """Halfway between top and bottom: the level of a line."""
        return (self.top + self.bottom) / 2

    def is_above_or_below(self, other: "Box") -> bool:
        """Whether some column of the page goes through both, at whatever height they are."""
        return min(self.right, other.right) > max(self.left, other.left)

    def within_page(self) -> "Box":
        """The part of the box that is on the page."""
        return Box(
            max(self.left, 0.0), max(self.top, 0.0), min(self.right, 1.0), min(self.bottom, 1.0)
        )

    def columns(self, page_width: int, before: int = 0, after: int = 0) -> slice:
        """The box's columns in an image of the page, and some more on its two sides."""
        return _pixels(self.left, self.right, page_width, before, after)

    def rows(self, page_height: int, before: int = 0, after: int = 0) -> slice:
        """The box's rows in an image of the page, and some more above and below."""
        return _pixels(self.top, self.bottom, page_height, before, after)


def _pixels(start: float, end: float, size: int, before: int, after: int) -> slice:
    return slice(max(int(start * size) - before, 0), min(int(end * size) + after, size))
