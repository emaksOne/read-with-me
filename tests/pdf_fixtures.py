"""Generate small, valid PDFs for tests, without any PDF-writing dependency."""

import zlib
from collections.abc import Sequence


def text_pdf(pages: list[str], title: str | None = None) -> bytes:
    """A PDF whose pages show real (extractable) text; a newline starts a new line."""
    return _build([_text_page(text) for text in pages], title)


def image_only_pdf(page_count: int = 2, title: str | None = None) -> bytes:
    """A PDF whose pages are just a picture: no text layer, like a scan."""
    return _build([_image_page() for _ in range(page_count)], title)


class Page:
    """A page to draw on. Positions are in points from the top left corner; text is placed
    by its baseline. Everything the methods draw can be chained."""

    def __init__(
        self, *, width: int = 612, height: int = 792, rotate: int = 0, origin: tuple[int, int] = (0, 0)
    ) -> None:
        self._height = height
        self._fonts: list[str] = []
        self._content: list[str] = []
        x, y = origin
        self._attributes = (
            f"/MediaBox [{x} {y} {x + width} {y + height}] /Rotate {rotate}".encode("ascii")
        )

    def text(self, x: float, y: float, text: str, *, font: str = "Helvetica", size: float = 12) -> "Page":
        """font is one of the 14 every PDF reader has, such as Courier or Times-Bold."""
        if font not in self._fonts:
            self._fonts.append(font)
        name = f"F{self._fonts.index(font)}"
        return self._draw(f"BT /{name} {size} Tf {x} {self._height - y} Td ({_escape(text)}) Tj ET")

    def lines(
        self, x: float, y: float, lines: Sequence[str], *, font: str = "Helvetica", size: float = 12,
        pitch: float = 16,
    ) -> "Page":
        for index, line in enumerate(lines):
            self.text(x, y + index * pitch, line, font=font, size=size)
        return self

    def rectangle(
        self, x: float, y: float, width: float, height: float, *, grey: float | None = None
    ) -> "Page":
        """Filled with a shade (0 is black, 1 white), or just its outline."""
        box = f"{x} {self._height - y - height} {width} {height} re"
        return self._draw(f"q {grey} g {box} f Q" if grey is not None else f"{box} S")

    def line(self, x0: float, y0: float, x1: float, y1: float) -> "Page":
        return self._draw(f"{x0} {self._height - y0} m {x1} {self._height - y1} l S")

    def image(self, x: float, y: float, width: float, height: float) -> "Page":
        return self._draw(f"q {width} 0 0 {height} {x} {self._height - y - height} cm /Im1 Do Q")

    def clipped_text(self, x: float, y: float, text: str) -> "Page":
        """Text the PDF contains but never shows."""
        self._draw("q 0 0 1 1 re W n")
        return self.text(x, y, text)._draw("Q")

    def _draw(self, operators: str) -> "Page":
        self._content.append(operators)
        return self

    def build(self) -> tuple[bytes, bytes, bytes]:
        fonts = " ".join(
            f"/F{index} << /Type /Font /Subtype /Type1 /BaseFont /{font} >>"
            for index, font in enumerate(self._fonts)
        )
        resources = f"<< /Font << {fonts} >> /XObject << /Im1 %(image)d 0 R >> >>".encode("ascii")
        return "\n".join(self._content).encode("latin-1"), resources, self._attributes


def drawn_pdf(pages: Sequence[Page], title: str | None = None) -> bytes:
    return _build([page.build() for page in pages], title)


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


_LETTER = b"/MediaBox [0 0 612 792]"


# A page is its content stream, resources and size; "%(image)d" is replaced by the
# object number of the shared image once it exists.
def _text_page(text: str) -> tuple[bytes, bytes, bytes]:
    lines = "\n".join(f"({_escape(line)}) Tj 0 -24 Td" for line in text.split("\n"))
    content = f"BT /F1 18 Tf 72 720 Td {lines} ET".encode("latin-1")
    resources = b"<< /Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >> >>"
    return content, resources, _LETTER


def _image_page() -> tuple[bytes, bytes, bytes]:
    # A 2x2 grey image stretched across the page.
    return b"q 468 0 0 648 72 72 cm /Im1 Do Q", b"<< /XObject << /Im1 %(image)d 0 R >> >>", _LETTER


def _build(pages: list[tuple[bytes, bytes, bytes]], title: str | None) -> bytes:
    objects: list[bytes] = []

    def add(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    catalog = add(b"")  # placeholder, filled once the page tree exists
    pages_obj = add(b"")
    image_data = zlib.compress(bytes([90, 160, 160, 90]))
    image = add(
        b"<< /Type /XObject /Subtype /Image /Width 2 /Height 2 /ColorSpace /DeviceGray "
        b"/BitsPerComponent 8 /Filter /FlateDecode /Length %d >>\nstream\n" % len(image_data)
        + image_data
        + b"\nendstream"
    )
    kids = []
    for content, resources, attributes in pages:
        resources = resources % {b"image": image}
        stream = add(b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream")
        kids.append(
            add(
                b"<< /Type /Page /Parent %d 0 R %s "
                b"/Resources %s /Contents %d 0 R >>" % (pages_obj, attributes, resources, stream)
            )
        )
    objects[catalog - 1] = b"<< /Type /Catalog /Pages %d 0 R >>" % pages_obj
    objects[pages_obj - 1] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (
        b" ".join(b"%d 0 R" % kid for kid in kids),
        len(kids),
    )
    info = add(b"<< /Title (%s) >>" % _escape(title).encode("latin-1")) if title else None

    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref_at = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    trailer = b"/Size %d /Root %d 0 R" % (len(objects) + 1, catalog)
    if info:
        trailer += b" /Info %d 0 R" % info
    out += b"trailer\n<< %s >>\nstartxref\n%d\n%%%%EOF\n" % (trailer, xref_at)
    return bytes(out)


def contents_page(heading: str = "Contents") -> str:
    """The text of a table-of-contents page: a heading and entries with page numbers."""
    entries = ["Introduction 1", "Basics 9", "Gradients 27", "Optimisation 41"]
    return "\n".join([heading, *entries])


def contents_page_without_page_numbers() -> str:
    """An ebook-style contents page: hyperlinked entries led by section numbers, no page numbers."""
    return "\n".join(
        [
            "contents",
            "preface",
            "Part 1 Preparations",
            "1 Essentials of machine learning system design",
            "1.1 ML system design: What are you?",
            "1.1.1 Why ML system design is so important",
        ]
    )
