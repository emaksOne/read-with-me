"""Pictures cut from a page."""

import io
import math
from typing import Any, Literal

from PIL import Image

from read_with_me.text_mode.geometry import Box
from read_with_me.text_mode.page_model import PictureKind

# What a picture is for: reading on the page, zooming full screen, or the chat.
Purpose = Literal["zoom", "chat"]

# A phone is this many pixels wide, or a little less.
_SCREEN_WIDTH = 1320
# Formulas and tables scroll sideways at a size close to the text's.
_SCROLLED_SCALE = 3.2
_INLINE_SCALE = 4.0
_MAX_SCREEN_PIXELS = 6_000_000
# Safari refuses to decode much larger pictures.
_MAX_ZOOM_SCALE = 8.0
_MAX_ZOOM_PIXELS = 12_000_000
# Claude scales anything larger down. The size limit is that of screenshots.
_MAX_PNG_EDGE = 2000
_MAX_PNG_SCALE = 4.0
# A strip a few pixels thin shows nothing, so it gets a little of the page around it.
_MIN_PNG_EDGE = 32
_MAX_PNG_BYTES = 5 * 1024 * 1024
# WebP can't hold more pixels on a side.
_MAX_EDGE = 16_000


def screen_picture(page: Any, box: Box, kind: PictureKind | Literal["inline"]) -> Image.Image:
    if kind == "inline":
        scale = _INLINE_SCALE
    elif kind in ("figure", "page"):
        scale = min(4.0, max(2.2, _SCREEN_WIDTH / max(60, box.width)))
    else:
        scale = _SCROLLED_SCALE
    return _render(page, box, _limited(scale, box, _MAX_SCREEN_PIXELS))


def zoom_picture(page: Any, box: Box) -> bytes:
    """Sharp enough to zoom far into small labels."""
    return webp(_render(page, box, _limited(_MAX_ZOOM_SCALE, box, _MAX_ZOOM_PIXELS)))


def chat_picture(page: Any, box: Box) -> bytes:
    """A PNG that the chat accepts as a screenshot."""
    scale = min(_MAX_PNG_SCALE, _MAX_PNG_EDGE / max(1, box.width, box.height))
    box = _at_least(_MIN_PNG_EDGE / scale, box, *page.get_size())
    while True:
        data = io.BytesIO()
        _render(page, box, scale).save(data, "PNG")
        if data.tell() <= _MAX_PNG_BYTES:
            return data.getvalue()
        scale *= 0.7


def _at_least(side: float, box: Box, page_width: float, page_height: float) -> Box:
    """The box, made at least this wide and high if the page has the room."""

    def widened(start: float, end: float, room: float) -> tuple[float, float]:
        size = min(side, room)
        if end - start >= size:
            return start, end
        start = min(max(0, (start + end - size) / 2), room - size)
        return start, start + size

    left, right = widened(box.left, box.right, page_width)
    top, bottom = widened(box.top, box.bottom, page_height)
    return Box(left, top, right, bottom)


def webp(image: Image.Image) -> bytes:
    data = io.BytesIO()
    image.save(data, "WEBP", quality=82, method=2)
    return data.getvalue()


def _limited(scale: float, box: Box, max_pixels: int) -> float:
    return min(
        scale,
        math.sqrt(max_pixels / max(1, box.width * box.height)),
        _MAX_EDGE / max(1, box.width, box.height),
    )


def _render(page: Any, box: Box, scale: float) -> Image.Image:
    width, height = page.get_size()
    # Margins to cut off: left, bottom, right, top.
    crop = (box.left, height - box.bottom, width - box.right, box.top)
    bitmap = page.render(scale=scale, crop=crop)
    try:
        # convert() copies, so the picture outlives the bitmap.
        image: Image.Image = bitmap.to_pil().convert("RGB")
        return image
    finally:
        bitmap.close()
