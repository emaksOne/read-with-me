"""Processing a page of the bundled book: recognized, corrected, redrawn and saved."""

import io
import json
import subprocess
import sys
import threading
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np
import pypdfium2 as pdfium
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from read_with_me.app import create_app
from read_with_me.config import Config
from read_with_me.line_finder import FoundLine
from read_with_me.provider import Done, ImagePart, ProviderError, TextDelta
from read_with_me.typeface import FONT_FILE
from tests.bundled_book_helpers import write_book_archive
from tests.chat_helpers import user_text
from tests.fake_provider import FakeProvider
from tests.pdf_fixtures import drawn_pdf, filled, printed, stroke, text_pdf

pytestmark = pytest.mark.skipif(
    not FONT_FILE.exists(), reason="redrawing measures with Avenir Next, a macOS font"
)

# Small pages keep these tests fast. All positions below are in points, y from the bottom.
WIDTH, HEIGHT = 300, 200
RED = (0.8, 0.1, 0.1)
GREEN = (0.88, 0.94, 0.82)

GREETING = "\n".join(
    [
        printed("Ana:", 20, 160, bold=True),
        printed("Bom dia! Como está?", 60, 160),
        printed("Diego: Muito bem, obrigado.", 20, 130),
    ]
)
OTHER_PAGE = printed("Outra página.", 20, 160)


def found(text: str, x0: float, x1: float, baseline: float, size: float = 10) -> FoundLine:
    """A line as the recognizer reports it: its text and the box around its letters."""
    left, right = x0 / WIDTH, x1 / WIDTH
    top, bottom = 1 - (baseline + 0.75 * size) / HEIGHT, 1 - (baseline - 0.22 * size) / HEIGHT
    return FoundLine(text, ((left, top), (right, top), (right, bottom), (left, bottom)))


GREETING_LINES = [
    found("Ana: Bom dia! Como esta?", 20, 160, 160),
    found("Diego: Muito bern, obrigado.", 20, 147, 130),
]
GREETING_REPLY = [
    ("<b>Ana:</b> Bom dia! Como está?", "plain"),
    ("Diego: Muito bem, obrigado.", "plain"),
]


class FakeLineFinder:
    """Reports the given lines, whatever the image shows."""

    def __init__(self) -> None:
        self.lines: list[FoundLine] = GREETING_LINES
        self.error: Exception | None = None
        self.started = threading.Event()
        self.release = threading.Event()  # finding lines waits until this is set
        self.release.set()

    def __call__(self, image: Image.Image) -> list[FoundLine]:
        self.started.set()
        assert self.release.wait(10)
        if self.error:
            raise self.error
        return self.lines


class Book:
    """The bundled book, made of generated pages, in a running app."""

    def __init__(self, client: TestClient, provider: FakeProvider, finder: FakeLineFinder) -> None:
        self.client = client
        self.provider = provider
        self.finder = finder
        [book] = client.get("/api/books").json()
        self.id: int = book["id"]
        self.url = f"/api/books/{self.id}/processed-pages"

    def claude_replies(
        self,
        lines: list[tuple[str, str]],
        badges: list[Any] | None = None,
        missed: list[Any] | None = None,
    ) -> None:
        """Without missed lines the reply does not mention them at all."""
        body: dict[str, Any] = {
            "lines": [{"n": n, "t": t, "k": k} for n, (t, k) in enumerate(lines, 1)],
            "badges": badges or [],
        }
        if missed is not None:
            body["missed"] = missed
        self.claude_replies_with(json.dumps(body))

    def claude_replies_with(self, reply: str) -> None:
        self.provider.will_reply(TextDelta(reply[:20]), TextDelta(reply[20:]), Done())

    def process(self, page: int = 1) -> Any:
        response = self.client.post(f"{self.url}/{page}")
        assert response.status_code == 200, response.text
        return response.json()

    def pages(self) -> Any:
        return self.client.get(self.url).json()["pages"]

    def image(self, page: int = 1) -> Any:
        """The cleaned page image as an array of pixels."""
        response = self.client.get(f"{self.url}/{page}/image")
        assert response.status_code == 200
        assert response.headers["content-type"] == "image/png"
        return np.asarray(Image.open(io.BytesIO(response.content)).convert("RGB")).astype(int)

    def original(self, page: int = 1) -> Any:
        """The page of the PDF as an array of pixels, in the size of the cleaned image."""
        with pdfium.PdfDocument(self.client.get(f"/api/books/{self.id}/file").content) as pdf:
            scale = self.image(page).shape[1] / WIDTH
            return np.asarray(pdf[page - 1].render(scale=scale).to_pil().convert("RGB")).astype(int)


def area(image: Any, x0: float, x1: float, y0: float, y1: float) -> Any:
    """The part of a page image between these points, y from the bottom."""
    scale = image.shape[1] / WIDTH
    return image[
        round((HEIGHT - y1) * scale) : round((HEIGHT - y0) * scale),
        round(x0 * scale) : round(x1 * scale),
    ]


@pytest.fixture
def finder() -> FakeLineFinder:
    return FakeLineFinder()


@pytest.fixture
def pages() -> list[str]:
    """What the pages of the book show; a test can ask for others with parametrize."""
    return [GREETING, OTHER_PAGE]


@pytest.fixture
def book(
    config: Config, provider: FakeProvider, finder: FakeLineFinder, pages: list[str]
) -> Iterator[Book]:
    write_book_archive(config, drawn_pdf(pages, (WIDTH, HEIGHT)))
    with TestClient(create_app(config, provider=provider, find_lines=finder)) as client:
        yield Book(client, provider, finder)


def book_text(config: Config, book: Book) -> str:
    path: Path = config.data_dir / "books" / str(book.id) / "book.txt"
    return path.read_text("utf-8")


def test_a_page_comes_back_with_its_corrected_lines_ready_to_draw(book: Book) -> None:
    book.claude_replies(GREETING_REPLY)

    page = book.process()

    assert page["page"] == 1
    assert [line["text"] for line in page["lines"]] == [
        "Ana: Bom dia! Como está?",
        "Diego: Muito bem, obrigado.",
    ]
    assert [line["plain"] for line in page["lines"]] == [True, True]
    assert page["badges"] == []
    name, words = page["lines"][0]["runs"]
    assert (name["text"], name["bold"], name["italic"]) == ("Ana:", True, False)
    assert (words["text"], words["bold"]) == ("Bom dia! Como está?", False)
    for run, x0 in ((name, 20), (words, 60)):
        assert run["x0"] * WIDTH == pytest.approx(x0, abs=1.5)
        assert run["baseline"] * HEIGHT == pytest.approx(HEIGHT - 160, abs=0.7)
        assert run["size"] * HEIGHT == pytest.approx(10, rel=0.15)
        assert run["color"] == "#191919"
    assert words["x1"] * WIDTH == pytest.approx(158, abs=4)
    left, top, right, bottom = page["lines"][0]["box"]
    assert left <= name["x0"] and right >= words["x1"]
    assert top < name["baseline"] < bottom
    assert book.pages() == [1]
    assert book.client.get(f"{book.url}/1").json() == page


def test_tags_other_than_bold_and_italic_never_get_into_the_text(book: Book) -> None:
    book.claude_replies(
        [
            ("<b>Ana:</b> Bom dia!<br>Como está<sup>(1)</sup>?", "plain"),
            ("Diego: <u>Muito</u> bem, 2 < 3 > 1.", "hard"),
        ]
    )

    first, second = book.process()["lines"]

    assert first["text"] == "Ana: Bom dia! Como está(1)?"
    assert first["plain"] is False  # raised characters can't be drawn
    assert second["text"] == "Diego: Muito bem, 2 < 3 > 1."


def test_the_old_text_is_gone_from_the_image_and_the_rest_is_untouched(book: Book) -> None:
    book.finder.lines = GREETING_LINES[:1]
    book.claude_replies(GREETING_REPLY[:1])

    book.process()

    assert (area(book.image(), 0, WIDTH, 145, 200) == 255).all()
    assert (area(book.image(), 0, WIDTH, 0, 145) == area(book.original(), 0, WIDTH, 0, 145)).all()


@pytest.mark.parametrize(
    "pages",
    [
        [
            "\n".join(
                [
                    filled(0, 100, WIDTH, 100, GREEN),
                    printed("7.", 20, 160, bold=True, color=RED),
                    printed("Pinta o gato.", 34, 160, bold=True),
                ]
            )
        ]
    ],
)
def test_a_red_number_is_a_run_of_its_own_and_the_background_is_filled_in(book: Book) -> None:
    book.finder.lines = [found("7. Pinta o qato.", 20, 104, 160)]
    book.claude_replies([("<b>7. Pinta o gato.</b>", "plain")])

    [line] = book.process()["lines"]

    number, words = line["runs"]
    assert (number["text"], number["bold"]) == ("7.", True)
    red, green, blue = (int(number["color"][i : i + 2], 16) for i in (1, 3, 5))
    assert red > 180 and green < 80 and blue < 80
    assert (words["text"], words["bold"], words["color"]) == ("Pinta o gato.", True, "#191919")
    around = area(book.image(), 0, WIDTH, 110, 200)
    assert np.abs(around - around[0, 0]).max() <= 2


@pytest.mark.parametrize(
    "pages",
    [
        [
            "\n".join(
                [printed("Ana: Bom dia", 20, 160), stroke(84, 150, 158), printed("?", 150, 160)]
            )
        ]
    ],
)
def test_a_blank_stays_on_the_page_and_the_mark_after_it_is_redrawn(book: Book) -> None:
    book.finder.lines = [found("Ana: Bom dia", 20, 80, 160)]
    book.claude_replies([("Ana: Bom dia ___?", "plain")])

    [line] = book.process()["lines"]

    assert line["text"] == "Ana: Bom dia ___?"
    assert [run["text"] for run in line["runs"]] == ["Ana: Bom dia", "?"]
    assert line["runs"][1]["x0"] * WIDTH == pytest.approx(150, abs=1.5)
    rule = (86, 146, 155, 161)
    assert (area(book.image(), *rule) == area(book.original(), *rule)).all()
    assert (area(book.image(), 153, WIDTH, 145, 200) == 255).all()


@pytest.mark.parametrize("pages", [[printed("Ana: Bom dia", 20, 160) + stroke(84, 150, 158)]])
def test_a_mark_found_as_its_own_line_joins_the_line_it_ends(book: Book) -> None:
    book.finder.lines = [found("Ana: Bom dia", 20, 80, 160), found("-", 140, 156, 160)]
    book.claude_replies([("Ana: Bom dia", "plain"), ("___?", "plain")])

    assert [line["text"] for line in book.process()["lines"]] == ["Ana: Bom dia ___?"]


@pytest.mark.parametrize("text", ["Ana: Bom dia", "Ana: Bom dia ___", "Ana: Bom dia ___?"])
@pytest.mark.parametrize(
    "pages",
    [
        [
            "\n".join(
                [printed("Ana: Bom dia", 20, 160), stroke(84, 150, 158), printed("?", 150, 160)]
            )
        ]
    ],
)
def test_a_mark_after_a_blank_reported_as_missed_joins_its_line_once(book: Book, text: str) -> None:
    book.finder.lines = [found("Ana: Bom dia", 20, 80, 160)]
    book.claude_replies(
        [(text, "plain")],
        missed=[missed("___?", 84, 156, 160), missed("___?", 84, 156, 60), missed("", 1, 9, 60)],
    )

    [line] = book.process()["lines"]

    assert line["text"] == "Ana: Bom dia ___?"
    assert [run["text"] for run in line["runs"]] == ["Ana: Bom dia", "?"]
    assert (area(book.image(), 153, WIDTH, 145, 200) == 255).all()


@pytest.mark.parametrize(
    "reading",
    [
        pytest.param(("Diego: Muito bem, obrigado.", "hard"), id="Claude says so"),
        pytest.param(("Diego: Sim.", "plain"), id="text too short"),
        pytest.param(("Diego: Muito bem, obrigado por tudo isto.", "plain"), id="text too long"),
        pytest.param(("Diego: Muito ___ bem, obrigado.", "plain"), id="blank that is not there"),
    ],
)
def test_text_that_does_not_fit_the_ink_keeps_its_pixels(
    book: Book, reading: tuple[str, str]
) -> None:
    book.claude_replies([GREETING_REPLY[0], reading])

    plain, hard = book.process()["lines"]

    assert plain["plain"] is True
    assert (hard["plain"], hard["runs"], hard["text"]) == (False, [], reading[0])
    assert hard["box"] == pytest.approx(GREETING_LINES[1].box)
    assert (area(book.image(), 0, WIDTH, 120, 145) == area(book.original(), 0, WIDTH, 120, 145)).all()


@pytest.mark.parametrize("pages", [[printed("Casa", 20, 160) + "\n" + printed("X", 46, 160)]])
def test_a_line_with_old_ink_left_beside_it_gets_its_pixels_back(book: Book) -> None:
    book.finder.lines = [found("Casa", 20, 43.5, 160)]
    book.claude_replies([("Casa", "plain")])

    [line] = book.process()["lines"]

    assert (line["text"], line["plain"], line["runs"]) == ("Casa", False, [])
    assert (book.image() == book.original()).all()


@pytest.mark.parametrize(
    "pages",
    [
        [
            "\n".join(
                [filled(x, 120, 4, 70, (0.2 + x % 24 / 60, 0.8, 0.3)) for x in range(0, 200, 4)]
                + [filled(17, bottom, 45, top - bottom, (0.4, 0.17, 0.56))]
                + [printed("Bom dia!", 20, 160, color=(1, 1, 1))]
            )
        ]
        for bottom, top in ((154, 170), (158, 172), (152, 168))
    ],
)
def test_a_caption_that_fills_its_box_on_a_picture_is_drawn(book: Book) -> None:
    book.finder.lines = [found("Bom dia!", 20, 59, 160)]
    book.claude_replies([("Bom dia!", "plain")])

    [line] = book.process()["lines"]

    assert line["plain"] is True
    assert line["runs"][0]["color"] == "#ffffff"
    picture = area(book.original(), 64, 190, 125, 185)
    assert (area(book.image(), 64, 190, 125, 185) == picture).all()


@pytest.mark.parametrize(
    "pages",
    [
        [
            "\n".join(
                [filled(x, 150, 4, 30, (0.6 + x % 24 / 60, 0.8, 0.9)) for x in range(0, 200, 4)]
                + [printed("Bom dia!", 20, 160)]
            )
        ]
    ],
)
def test_text_on_a_picture_keeps_its_pixels_whatever_claude_says(book: Book) -> None:
    book.finder.lines = [found("Bom dia!", 20, 59, 160)]
    book.claude_replies([("Bom dia!", "plain")])

    [line] = book.process()["lines"]

    assert line["plain"] is False
    assert (book.image() == book.original()).all()


def test_a_line_that_is_not_on_the_page_is_left_out(book: Book) -> None:
    book.finder.lines = [*GREETING_LINES, found("lixo", 200, 220, 130)]
    book.claude_replies([*GREETING_REPLY, ("", "hard")])

    assert len(book.process()["lines"]) == 2


@pytest.mark.parametrize(
    "pages",
    [
        [
            "\n".join(
                [
                    printed("Ana: Quero", 20, 160),
                    stroke(76, 140, 158),
                    printed("por favor.", 144, 160),
                    printed("Diego: Sim.", 20, 130),
                ]
            )
        ]
    ],
)
def test_a_line_cut_at_a_blank_is_read_as_one(config: Config, book: Book) -> None:
    book.finder.lines = [
        found("Ana: Quero", 20, 73, 160),
        found("Diego: Sim.", 20, 74, 130),
        found("por favor.", 144, 188, 160),
    ]
    book.claude_replies(
        [("Ana: Quero ___", "plain"), ("Diego: Sim.", "plain"), ("por favor.", "plain")]
    )

    texts = [line["text"] for line in book.process()["lines"]]

    assert texts == ["Ana: Quero ___", "por favor.", "Diego: Sim."]
    assert "Ana: Quero ___\npor favor.\nDiego: Sim.\n" in book_text(config, book)


def test_badges_give_their_tracks_in_order_and_the_missing_cd_gives_none(book: Book) -> None:
    book.claude_replies(
        GREETING_REPLY,
        badges=[
            {"label": "A 25/26", "box": [700, 100, 800, 250]},
            {"label": "B 12", "box": [700, 400, 800, 550]},
            {"label": "B 3/4", "box": [500, 400, 600, 550]},
            {"label": "A 7", "box": [700, 700, 800, 850]},
        ],
    )

    assert book.process()["badges"] == [
        {"box": [0.7, 0.1, 0.8, 0.25], "tracks": [25, 26]},
        {"box": [0.7, 0.7, 0.8, 0.85], "tracks": [7]},
    ]


def missed(
    text: str, x0: float, x1: float, baseline: float, kind: str = "plain", off: float = 0
) -> dict[str, Any]:
    """A line Claude reports as missed; its box is `off` points too low and too far right."""
    left, top, right, bottom = found(text, x0 + off, x1 + off, baseline - off).box
    return {"t": text, "k": kind, "box": [round(v * 1000) for v in (left, top, right, bottom)]}


THREE_LINES = "\n".join(
    [
        printed("Ana: Bom dia! Hoje", 20, 160),
        printed("vou ao mercado.", 44, 148),
        printed("Diego: Muito bem.", 20, 130),
    ]
)
THREE_LINES_FOUND = [
    found("Ana: Bom dia! Hoje", 20, 109, 160),
    found("Diego: Muito bem.", 20, 104, 130),
]
THREE_LINES_REPLY = [("Ana: Bom dia! Hoje", "plain"), ("Diego: Muito bem.", "plain")]


@pytest.mark.parametrize("pages", [[THREE_LINES]])
@pytest.mark.parametrize("off", [0, 4, -4])
def test_a_line_the_recognizer_missed_is_drawn_in_its_place(
    config: Config, book: Book, off: float
) -> None:
    book.finder.lines = THREE_LINES_FOUND
    book.claude_replies(
        THREE_LINES_REPLY, missed=[missed("vou ao <b>mercado</b>.", 44, 119, 148, off=off)]
    )

    lines = book.process()["lines"]

    assert [line["text"] for line in lines] == [
        "Ana: Bom dia! Hoje",
        "vou ao mercado.",
        "Diego: Muito bem.",
    ]
    assert all(line["plain"] for line in lines)
    assert [run["text"] for run in lines[1]["runs"]] == ["vou ao", "mercado", "."]
    assert lines[1]["runs"][0]["x0"] * WIDTH == pytest.approx(44, abs=1.5)
    assert lines[1]["runs"][0]["baseline"] * HEIGHT == pytest.approx(HEIGHT - 148, abs=0.7)
    assert (book.image() == 255).all()
    assert "Hoje\nvou ao mercado.\nDiego" in book_text(config, book)


@pytest.mark.parametrize(
    "pages",
    [
        [
            "\n".join(
                [
                    filled(20, 155, 100, 14, (0.0, 0.4, 0.6)),
                    printed("S", 66, 159, bold=True, color=(1, 1, 1)),
                    printed("sala verde", 46, 140),
                ]
            )
        ]
    ],
)
def test_a_missed_single_letter_in_a_table_header_is_drawn(book: Book) -> None:
    book.finder.lines = [found("sala verde", 46, 93, 140)]
    book.claude_replies([("sala verde", "plain")], missed=[missed("<b>S</b>", 66, 73, 159, off=2)])

    header, word = book.process()["lines"]

    assert (header["text"], header["plain"], word["text"]) == ("S", True, "sala verde")
    [run] = header["runs"]
    assert run["x0"] * WIDTH == pytest.approx(66, abs=1)
    assert run["bold"] is True and run["color"] == "#ffffff"
    banner = area(book.image(), 22, 118, 157, 167)
    assert np.abs(banner - banner[0, 0]).max() <= 2


@pytest.mark.parametrize("pages", [[THREE_LINES]])
@pytest.mark.parametrize("off", [0, 4])
def test_a_missed_line_that_repeats_a_given_one_is_dropped(book: Book, off: float) -> None:
    book.finder.lines = THREE_LINES_FOUND
    again = missed("Diego: Muito bem.", 20, 104, 130, off=off)
    part = missed("Bom dia!", 44, 83, 160, off=off)
    middle = missed("vou ao mercado.", 44, 119, 148)
    book.claude_replies(THREE_LINES_REPLY, missed=[again, part, middle, middle])

    lines = book.process()["lines"]

    assert [line["text"] for line in lines] == [
        "Ana: Bom dia! Hoje",
        "vou ao mercado.",
        "Diego: Muito bem.",
    ]
    assert all(line["plain"] for line in lines)


@pytest.mark.parametrize("pages", [[THREE_LINES]])
@pytest.mark.parametrize(
    ("text", "kind"),
    [("vou.", "plain"), ("vou ao mercado novo da cidade.", "plain"), ("vou ao mercado.", "hard")],
)
def test_a_missed_line_that_does_not_fit_its_ink_keeps_its_pixels(
    book: Book, text: str, kind: str
) -> None:
    book.finder.lines = THREE_LINES_FOUND
    book.claude_replies(THREE_LINES_REPLY, missed=[missed(text, 44, 119, 148, kind)])

    above, line, below = book.process()["lines"]

    assert (line["text"], line["plain"], line["runs"]) == (text, False, [])
    assert above["plain"] and below["plain"]
    kept = (0, WIDTH, 146, 156)
    assert (area(book.image(), *kept) == area(book.original(), *kept)).all()


def test_a_missed_line_never_takes_the_ink_of_another_line(book: Book) -> None:
    """There is no second "obrigado." on the page: only the one of the last line."""
    book.finder.lines = GREETING_LINES
    book.claude_replies(
        [GREETING_REPLY[0], ("Diego: Muito bem, obrigado.", "hard")],
        missed=[missed("abrigada.", 102, 147, 130)],
    )

    lines = book.process()["lines"]

    assert [(line["text"], line["plain"]) for line in lines][-1] == ("abrigada.", False)
    kept = (0, WIDTH, 120, 145)
    assert (area(book.image(), *kept) == area(book.original(), *kept)).all()


def reply(lines: Any = None, badges: Any = None) -> str:
    good = [{"n": 1, "t": "Ana:", "k": "plain"}, {"n": 2, "t": "Diego:", "k": "plain"}]
    return json.dumps(
        {"lines": good if lines is None else lines, "badges": [] if badges is None else badges}
    )


def missing(**changes: Any) -> str:
    """A reply with one missed line, with these changes."""
    entry = {"t": "vou ao mercado.", "k": "plain", "box": [100, 100, 200, 150]} | changes
    return json.dumps(json.loads(reply()) | {"missed": [entry]})


def badge(label: Any = "A 7", box: Any = (700, 100, 800, 250)) -> str:
    return reply(badges=[{"label": label, "box": box}])


MALFORMED = {
    "not JSON": "Sorry, I cannot read this page.",
    "cut short": reply()[:-20],
    "not an object": "[1]",
    "no badges": '{"lines": []}',
    "unknown line": reply([{"n": 1, "t": "", "k": "hard"}, {"n": 3, "t": "", "k": "hard"}]),
    "line twice": reply([{"n": 1, "t": "", "k": "hard"}] * 2),
    "line missing": reply([{"n": 1, "t": "", "k": "hard"}]),
    "unknown kind": reply([{"n": 1, "t": "", "k": "soft"}, {"n": 2, "t": "", "k": "hard"}]),
    "text is no text": reply([{"n": 1, "t": None, "k": "hard"}, {"n": 2, "t": "", "k": "hard"}]),
    "track 73": badge("A 73"),
    "track 0": badge("A 0/1"),
    "no track": badge("A"),
    "unknown CD": badge("C 7"),
    "no track of the second CD": badge("B"),
    "word with B": badge("Badge"),
    "junk after a B track": badge("B 12 x"),
    "badge outside": badge(box=[900, 100, 1100, 250]),
    "badge without size": badge(box=[700, 100, 700, 250]),
    "badge box of three": badge(box=[700, 100, 800]),
    "missed is no list": json.dumps(json.loads(reply()) | {"missed": "none"}),
    "missed without a box": missing(box=None),
    "missed outside": missing(box=[900, 100, 1100, 150]),
    "missed of unknown kind": missing(k="soft"),
    "missed text is no text": missing(t=7),
}


@pytest.mark.parametrize("name", MALFORMED)
def test_a_malformed_reply_is_an_error_and_saves_nothing(
    config: Config, book: Book, name: str
) -> None:
    before = book_text(config, book)
    book.claude_replies_with(MALFORMED[name])

    response = book.client.post(f"{book.url}/1")

    assert response.status_code == 502
    detail = response.json()["detail"]
    assert detail["kind"] == "other" and detail["message"] and detail["reset_at"] is None
    assert book.pages() == []
    assert book.client.get(f"{book.url}/1").status_code == 404
    assert book_text(config, book) == before


def test_failures_keep_their_kind_and_the_earlier_result(config: Config, book: Book) -> None:
    book.claude_replies(GREETING_REPLY)
    first = book.process()
    image, text = book.image(), book_text(config, book)
    book.provider.will_reply(ProviderError("not_logged_in", "Log in."))
    book.provider.will_reply(ProviderError("usage_limit", "Limit.", "2030-01-01T00:00:00Z"))
    book.provider.will_reply(RuntimeError("boom"))
    book.claude_replies_with("junk")

    details = [book.client.post(f"{book.url}/1").json()["detail"] for _ in range(4)]
    book.finder.error = RuntimeError("no text recognition")
    details.append(book.client.post(f"{book.url}/1").json()["detail"])

    assert [d["kind"] for d in details] == ["not_logged_in", "usage_limit", *["other"] * 3]
    assert details[0]["message"] == "Log in."
    assert details[1]["reset_at"] == "2030-01-01T00:00:00Z"
    assert all(d["message"] for d in details)
    assert book.client.get(f"{book.url}/1").json() == first
    assert (book.image() == image).all()
    assert book_text(config, book) == text


@pytest.mark.parametrize("unwritable", ["processed/1.json", "book.txt"])
def test_a_failure_while_saving_keeps_the_earlier_result(
    config: Config, book: Book, unwritable: str
) -> None:
    book.claude_replies(GREETING_REPLY)
    first = book.process()
    image, text = book.image(), book_text(config, book)
    book_directory = config.data_dir / "books" / str(book.id)
    # Makes writing this file fail.
    (book_directory / f"{unwritable}.part").mkdir()
    directory = book_directory / "processed"
    files = sorted(directory.iterdir())
    book.claude_replies([GREETING_REPLY[0], ("Outro texto", "hard")])

    response = book.client.post(f"{book.url}/1")

    assert response.status_code == 502
    assert response.json()["detail"]["kind"] == "other"
    assert book.client.get(f"{book.url}/1").json() == first
    assert (book.image() == image).all()
    assert book_text(config, book) == text
    assert sorted(directory.iterdir()) == files


def test_a_failure_while_saving_the_first_result_leaves_the_page_unprocessed(
    config: Config, book: Book
) -> None:
    text = book_text(config, book)
    (config.data_dir / "books" / str(book.id) / "book.txt.part").mkdir()
    book.claude_replies([GREETING_REPLY[0], ("Outro texto", "hard")])

    assert book.client.post(f"{book.url}/1").status_code == 502

    assert book.pages() == []
    assert book.client.get(f"{book.url}/1").status_code == 404
    assert book_text(config, book) == text


def test_the_books_text_catches_up_with_pages_saved_just_before_a_kill(
    config: Config, book: Book
) -> None:
    path = config.data_dir / "books" / str(book.id) / "book.txt"
    original = path.read_bytes()
    for page, lines in ((1, GREETING_REPLY), (2, [("Uma nova página.", "hard")])):
        book.finder.lines = GREETING_LINES[: len(lines)]
        book.claude_replies([(f"{text} Sim.", kind) for text, kind in lines])
        book.process(page)
    text = book_text(config, book)
    assert "Sim." in text
    path.write_bytes(original)  # the app was killed before it wrote this file

    with TestClient(create_app(config, provider=FakeProvider())):
        assert book_text(config, book) == text


def test_the_app_starts_although_the_books_text_cannot_be_updated(
    config: Config, book: Book
) -> None:
    book.claude_replies(GREETING_REPLY)
    book.process()
    (config.data_dir / "books" / str(book.id) / "book.txt").unlink()

    with TestClient(create_app(config, provider=FakeProvider())) as restarted:
        assert restarted.get(book.url).json() == {"pages": [1]}


def test_an_image_is_only_served_for_the_current_version(book: Book) -> None:
    book.claude_replies(GREETING_REPLY)
    first = book.process()
    image = f"{book.url}/1/image"
    assert book.client.get(image, params={"v": first["version"]}).status_code == 200
    book.claude_replies(GREETING_REPLY)

    second = book.process()

    assert book.client.get(image, params={"v": first["version"]}).status_code == 404
    current = book.client.get(image, params={"v": second["version"]})
    assert current.status_code == 200
    assert current.content == book.client.get(image).content


def test_processing_again_replaces_the_result(config: Config, book: Book) -> None:
    book.claude_replies(GREETING_REPLY)
    first = book.process()
    book.claude_replies([("Ana:", "hard"), ("Diego:", "hard")])

    second = book.process()

    assert second["version"] != first["version"]
    assert book.client.get(f"{book.url}/1").json() == second
    assert (book.image() == book.original()).all()
    assert "Muito bem" not in book_text(config, book)


def test_processed_pages_survive_a_restart(config: Config, book: Book) -> None:
    for page, lines in ((2, [("Outra página.", "hard")]), (1, GREETING_REPLY)):
        book.finder.lines = GREETING_LINES[: len(lines)]
        book.claude_replies(lines)
        book.process(page)
    page, image = book.client.get(f"{book.url}/1").json(), book.image()

    with TestClient(create_app(config, provider=FakeProvider())) as restarted:
        assert restarted.get(book.url).json() == {"pages": [1, 2]}
        assert restarted.get(f"{book.url}/1").json() == page
        assert Image.open(io.BytesIO(restarted.get(f"{book.url}/1/image").content)).size == (
            image.shape[1],
            image.shape[0],
        )


def test_only_the_text_of_that_page_changes_in_the_books_text(config: Config, book: Book) -> None:
    before = book_text(config, book)
    old = "Ana: Bom dia! Como está?\nDiego: Muito bem, obrigado."
    assert old in before and "Outra página." in before
    book.claude_replies([("<b>Ana:</b> Bom dia!", "hard"), ("=== Page 2 ===", "hard")])

    book.process()

    assert book_text(config, book) == before.replace(old, "Ana: Bom dia!\n === Page 2 ===")


def test_a_page_is_processed_once_at_a_time(book: Book) -> None:
    book.finder.release.clear()
    book.claude_replies(GREETING_REPLY)
    with ThreadPoolExecutor() as pool:
        first = pool.submit(book.client.post, f"{book.url}/1")
        assert book.finder.started.wait(10)

        second = book.client.post(f"{book.url}/1")
        others = book.client.get("/api/books")
        book.finder.release.set()

        assert second.status_code == 409
        assert "already being processed" in second.json()["detail"]
        assert others.status_code == 200
        assert first.result().status_code == 200
    assert len(book.provider.requests) == 1
    book.claude_replies(GREETING_REPLY)
    book.process()


def test_other_books_and_pages_out_of_range_are_not_found(book: Book) -> None:
    other = book.client.post(
        "/api/books", files={"file": ("other.pdf", text_pdf(["Text."]), "application/pdf")}
    ).json()

    for page in (0, 3, -1):
        assert book.client.post(f"{book.url}/{page}").status_code == 404, page
        assert book.client.get(f"{book.url}/{page}").status_code == 404, page
    for book_id in (other["id"], 999):
        url = f"/api/books/{book_id}/processed-pages"
        assert book.client.get(url).status_code == 404
        assert book.client.post(f"{url}/1").status_code == 404
        assert book.client.get(f"{url}/1").status_code == 404
        assert book.client.get(f"{url}/1/image").status_code == 404
    assert book.pages() == []
    assert book.client.get(f"{book.url}/1/image").status_code == 404
    assert book.provider.requests == []


def test_claude_gets_the_page_and_the_numbered_lines_and_no_tools_or_chat(book: Book) -> None:
    book.claude_replies(GREETING_REPLY)

    book.process()

    request = book.provider.last_request
    [image] = [part for part in request.user_content if isinstance(part, ImagePart)]
    assert image.media_type == "image/png"
    assert Image.open(io.BytesIO(image.data)).size == (WIDTH * 2, HEIGHT * 2)
    assert "1 (67,162,533,211) Ana: Bom dia! Como esta?\n2 (" in user_text(book.provider)
    assert request.allowed_tools == ()
    assert request.resume_session_id is None
    assert request.model == "sonnet"
    assert book.client.get(f"/api/books/{book.id}/chats").json() == []


def test_the_app_starts_where_macos_text_recognition_is_missing(tmp_path: Path) -> None:
    script = (
        "import sys\n"
        "sys.modules.update(dict.fromkeys(['Vision', 'objc', 'Foundation']))\n"
        "from pathlib import Path\n"
        "from read_with_me.app import create_app\n"
        "from read_with_me.config import Config\n"
        "create_app(Config(data_dir=Path(sys.argv[1])))\n"
    )
    subprocess.run([sys.executable, "-c", script, str(tmp_path)], check=True)


@pytest.mark.live
def test_live_a_page_is_processed_with_real_text_recognition_and_claude(config: Config) -> None:
    """Needs macOS."""
    write_book_archive(config, drawn_pdf([GREETING], (WIDTH, HEIGHT)))
    with TestClient(create_app(config)) as client:
        [book] = client.get("/api/books").json()

        response = client.post(f"/api/books/{book['id']}/processed-pages/1")

        assert response.status_code == 200, response.text
        page = response.json()
        text = " ".join(line["text"] for line in page["lines"])
        assert "Bom dia! Como está?" in text
        assert "Muito bem, obrigado." in text
        runs = [run for line in page["lines"] for run in line["runs"]]
        assert any(run["text"].startswith("Ana") and run["bold"] for run in runs)
        assert page["badges"] == []
