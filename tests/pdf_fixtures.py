"""Generate small, valid PDFs for tests, without any PDF-writing dependency."""

import zlib


def text_pdf(pages: list[str], title: str | None = None) -> bytes:
    """A PDF whose pages show real (extractable) text; a newline starts a new line."""
    return _build([_text_page(text) for text in pages], title)


def image_only_pdf(page_count: int = 2, title: str | None = None) -> bytes:
    """A PDF whose pages are just a picture: no text layer, like a scan."""
    return _build([_image_page() for _ in range(page_count)], title)


def drawn_pdf(pages: list[str], size: tuple[int, int]) -> bytes:
    """A PDF of drawings: each page is made of the operators that `printed`, `stroke` and
    `filled` return, joined with newlines."""
    resources = (
        b"<< /Font << "
        b"/F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >> "
        b"/F2 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold "
        b"/Encoding /WinAnsiEncoding >> >> >>"
    )
    return _build([(page.encode("cp1252"), resources) for page in pages], None, size)


Color = tuple[float, float, float]
BLACK: Color = (0, 0, 0)


def printed(
    text: str, x: float, baseline: float, size: float = 10, bold: bool = False, color: Color = BLACK
) -> str:
    """Draws text; baseline is counted from the bottom of the page, as in all PDFs."""
    red, green, blue = color
    return (
        f"BT {red} {green} {blue} rg /{'F2' if bold else 'F1'} {size} Tf "
        f"{x} {baseline} Td ({_escape(text)}) Tj ET"
    )


def stroke(x0: float, x1: float, y: float, width: float = 0.7) -> str:
    """Draws a thin black horizontal line, like a blank to fill in."""
    return f"0 0 0 RG {width} w {x0} {y} m {x1} {y} l S"


def filled(x: float, y: float, width: float, height: float, color: Color) -> str:
    red, green, blue = color
    return f"{red} {green} {blue} rg {x} {y} {width} {height} re f"


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


# A page is its content stream plus resources; "%(image)d" is replaced by the
# object number of the shared image once it exists.
def _text_page(text: str) -> tuple[bytes, bytes]:
    lines = "\n".join(f"({_escape(line)}) Tj 0 -24 Td" for line in text.split("\n"))
    content = f"BT /F1 18 Tf 72 720 Td {lines} ET".encode("latin-1")
    resources = b"<< /Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >> >>"
    return content, resources


def _image_page() -> tuple[bytes, bytes]:
    # A 2x2 grey image stretched across the page.
    return b"q 468 0 0 648 72 72 cm /Im1 Do Q", b"<< /XObject << /Im1 %(image)d 0 R >> >>"


def _build(
    pages: list[tuple[bytes, bytes]], title: str | None, size: tuple[int, int] = (612, 792)
) -> bytes:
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
    for content, resources in pages:
        resources = resources % {b"image": image}
        stream = add(b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream")
        kids.append(
            add(
                b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 %d %d] "
                b"/Resources %s /Contents %d 0 R >>" % (pages_obj, *size, resources, stream)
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
