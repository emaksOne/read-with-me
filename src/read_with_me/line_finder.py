"""The LineFinder interface, the seam between the app and local text recognition (OCR),
and the recognizer built into macOS."""

import io
from dataclasses import dataclass
from typing import Any, Protocol

from PIL import Image

from read_with_me.box import Box

Point = tuple[float, float]


@dataclass(frozen=True)
class FoundLine:
    """A line of text on a page image. Coordinates are fractions of the image size,
    counted from the top left corner."""

    text: str  # as recognized: it may be wrong
    # Top left, top right, bottom right, bottom left. Not a level rectangle if the line is tilted.
    corners: tuple[Point, Point, Point, Point]

    @property
    def box(self) -> Box:
        """The level box around the line."""
        xs = [x for x, _ in self.corners]
        ys = [y for _, y in self.corners]
        return Box(min(xs), min(ys), max(xs), max(ys))

    @property
    def drop(self) -> float:
        """How much lower or higher the line ends than it starts."""
        return abs(self.corners[1][1] - self.corners[0][1])

    def on_page(self, part: Box) -> "FoundLine":
        """The line, found on an image of this part of the page, with its place on the page."""
        a, b, c, d = (part.point_on_page(x, y) for x, y in self.corners)
        return FoundLine(self.text, (a, b, c, d))


class LineFinder(Protocol):
    def __call__(self, image: Image.Image) -> list[FoundLine]:
        """The lines of text on the image. Called in a worker thread."""
        ...


# Vision has no European Portuguese; Claude corrects what this gets wrong.
_LANGUAGE = "pt-BR"


def find_lines_with_vision(image: Image.Image) -> list[FoundLine]:
    """Finds lines with Vision, the text recognition of macOS."""
    # Imported here: these exist only on macOS, and the app must start without them.
    import objc
    import Vision
    from Foundation import NSData

    with objc.autorelease_pool():
        png = io.BytesIO()
        image.save(png, "PNG")
        data = NSData.dataWithBytes_length_(png.getvalue(), len(png.getvalue()))
        handler = Vision.VNImageRequestHandler.alloc().initWithData_options_(data, None)
        request = Vision.VNRecognizeTextRequest.alloc().init()
        request.setRecognitionLanguages_([_LANGUAGE])
        request.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
        request.setUsesLanguageCorrection_(True)
        succeeded, error = handler.performRequests_error_([request], None)
        if not succeeded:
            raise RuntimeError(f"Vision could not read the page: {error}")
        return [_found_line(observation) for observation in request.results()]


def _found_line(observation: Any) -> FoundLine:
    def point(corner: Any) -> Point:
        return float(corner.x), 1 - float(corner.y)  # Vision counts y from the bottom

    return FoundLine(
        text=str(observation.topCandidates_(1)[0].string()),
        corners=(
            point(observation.topLeft()),
            point(observation.topRight()),
            point(observation.bottomRight()),
            point(observation.bottomLeft()),
        ),
    )
