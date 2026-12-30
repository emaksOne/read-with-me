"""Fixing a processed page: a selected area of it is read again and merged into the page."""

import io
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from read_with_me.app import create_app
from read_with_me.config import Config
from read_with_me.line_finder import FoundLine
from read_with_me.provider import ImagePart, ProviderError
from read_with_me.typeface import FONT_FILE
from tests.bundled_book_helpers import write_book_archive
from tests.chat_helpers import user_text
from tests.fake_provider import FakeProvider
from tests.pdf_fixtures import drawn_pdf, filled, printed, text_pdf
from tests.test_processed_pages import (
    GREETING,
    GREETING_LINES,
    GREETING_REPLY,
    HEIGHT,
    OTHER_PAGE,
    THREE_LINES,
    THREE_LINES_FOUND,
    THREE_LINES_REPLY,
    WIDTH,
    Book,
    FakeLineFinder,
    area,
    book_text,
    found,
)

pytestmark = pytest.mark.skipif(
    not FONT_FILE.exists(), reason="redrawing measures with Avenir Next, a macOS font"
)


class SelectionFinder(FakeLineFinder):
    """Like the real recognizer, it reports lines in fractions of the image it gets; `lines`
    are in fractions of the page. `view` is the part of the page the image must show."""

    def __init__(self) -> None:
        super().__init__()
        self.view: tuple[float, float, float, float] | None = None  # None: the whole page

    def __call__(self, image: Image.Image) -> list[FoundLine]:
        lines = super().__call__(image)
        if self.view is None:
            return lines
        left, top, right, bottom = self.view
        shape = (right - left) * WIDTH / ((bottom - top) * HEIGHT)
        assert image.width / image.height == pytest.approx(shape, rel=0.03)

        def in_view(point: tuple[float, float]) -> tuple[float, float]:
            return (point[0] - left) / (right - left), (point[1] - top) / (bottom - top)

        return [
            FoundLine(line.text, (in_view(a), in_view(b), in_view(c), in_view(d)))
            for line in lines
            for a, b, c, d in [line.corners]
        ]


ROOM = 12  # points around the selection that are read too


class FixableBook(Book):
    finder: SelectionFinder

    def select(
        self, x0: float, x1: float, y0: float, y1: float, reach: tuple[float, ...] | None = None
    ) -> list[float]:
        """The selection between these points, y from the bottom, as the request has it. The
        recognizer will see it with the room around it; reach is what it has to be extended to
        so that it has all of the lines that belong to it."""
        rx0, rx1, ry0, ry1 = reach or (x0, x1, y0, y1)
        self.finder.view = (
            max(rx0 - ROOM, 0) / WIDTH,
            max(HEIGHT - ry1 - ROOM, 0) / HEIGHT,
            min(rx1 + ROOM, WIDTH) / WIDTH,
            min(HEIGHT - ry0 + ROOM, HEIGHT) / HEIGHT,
        )
        return [x0 / WIDTH, 1 - y1 / HEIGHT, x1 / WIDTH, 1 - y0 / HEIGHT]

    def post_fix(self, box: Any, page: int = 1) -> Any:
        return self.client.post(f"{self.url}/{page}/fix", json={"box": box})

    def fix(self, box: list[float]) -> Any:
        response = self.post_fix(box)
        assert response.status_code == 200, response.text
        return response.json()

    def missed(self, text: str, x0: float, x1: float, baseline: float) -> dict[str, Any]:
        """A line Claude reports as missed, in thousandths of the image it gets."""
        assert self.finder.view
        left, top, right, bottom = self.finder.view
        box = found(text, x0, x1, baseline).box
        values = (
            (box.left - left) / (right - left),
            (box.top - top) / (bottom - top),
            (box.right - left) / (right - left),
            (box.bottom - top) / (bottom - top),
        )
        return {"t": text, "k": "plain", "box": [round(value * 1000) for value in values]}


@pytest.fixture
def finder() -> SelectionFinder:
    return SelectionFinder()


@pytest.fixture
def pages() -> list[str]:
    return [GREETING, OTHER_PAGE]


@pytest.fixture
def book(
    config: Config, provider: FakeProvider, finder: SelectionFinder, pages: list[str]
) -> Iterator[FixableBook]:
    write_book_archive(config, drawn_pdf(pages, (WIDTH, HEIGHT)))
    with TestClient(create_app(config, provider=provider, find_lines=finder)) as client:
        yield FixableBook(client, provider, finder)


def texts(page: Any) -> list[tuple[str, bool]]:
    return [(line["text"], line["plain"]) for line in page["lines"]]


def with_blurry_second_line(book: FixableBook, text: str = "Diego: Muito bern.") -> Any:
    book.claude_replies([GREETING_REPLY[0], (text, "hard")])
    return book.process()


SECOND_LINE = (15, 155, 125, 142)


def test_a_blurry_line_in_the_area_becomes_sharp(config: Config, book: FixableBook) -> None:
    before = with_blurry_second_line(book)
    image = book.image()
    box = book.select(*SECOND_LINE)
    book.finder.lines = GREETING_LINES[1:]
    book.claude_replies(GREETING_REPLY[1:])

    page = book.fix(box)

    assert texts(page) == [
        ("Ana: Bom dia! Como está?", True),
        ("Diego: Muito bem, obrigado.", True),
    ]
    assert page["lines"][0] == before["lines"][0]
    [run] = page["lines"][1]["runs"]
    assert run["x0"] * WIDTH == pytest.approx(20, abs=1.5)
    assert run["baseline"] * HEIGHT == pytest.approx(HEIGHT - 130, abs=0.7)
    assert run["size"] * HEIGHT == pytest.approx(10, rel=0.15)
    assert page["version"] != before["version"]
    assert book.client.get(f"{book.url}/1").json() == page
    assert (book.image() == 255).all()
    assert not (image == 255).all()
    assert "Como está?\nDiego: Muito bem, obrigado.\n" in book_text(config, book)
    assert "bern" not in book_text(config, book)
    assert "Outra página." in book_text(config, book)


@pytest.mark.parametrize("pages", [[THREE_LINES]])
def test_a_line_the_first_run_missed_is_added_in_its_place(
    config: Config, book: FixableBook
) -> None:
    before = process_three_lines(book)
    box = book.select(15, 200, 145, 157)
    book.finder.lines = [found("vou ao mercado.", 44, 119, 148)]
    book.claude_replies([("vou ao mercado.", "plain")])

    page = book.fix(box)

    assert texts(page) == [
        ("Ana: Bom dia! Hoje", True),
        ("vou ao mercado.", True),
        ("Diego: Muito bem.", True),
    ]
    assert [page["lines"][0], page["lines"][2]] == before["lines"]
    assert (book.image() == 255).all()
    assert "Hoje\nvou ao mercado.\nDiego" in book_text(config, book)


def process_three_lines(book: FixableBook, missed: list[Any] | None = None) -> Any:
    """The first run misses the second of the page's three lines."""
    book.finder.lines = THREE_LINES_FOUND
    book.claude_replies(THREE_LINES_REPLY, missed=missed)
    return book.process()


@pytest.mark.parametrize("pages", [[THREE_LINES]])
def test_a_line_only_claude_sees_in_the_area_is_added(book: FixableBook) -> None:
    process_three_lines(book)
    box = book.select(15, 200, 145, 157)
    book.finder.lines = []
    book.claude_replies([], missed=[book.missed("vou ao mercado.", 44, 119, 148)])

    page = book.fix(box)

    assert texts(page)[1] == ("vou ao mercado.", True)
    assert page["lines"][1]["runs"][0]["x0"] * WIDTH == pytest.approx(44, abs=1.5)
    assert (book.image() == 255).all()


@pytest.mark.parametrize(
    "reading",
    [
        pytest.param([("Diego: Muito bem, obrigado por tudo isto.", "plain")], id="does not fit"),
        pytest.param([("Diego: Muito bern, obrigado.", "hard")], id="hard"),
        pytest.param([("", "hard")], id="no text"),
        pytest.param([], id="not found"),
    ],
)
def test_a_sharp_line_that_cannot_be_drawn_again_stays_and_nothing_is_saved(
    config: Config, book: FixableBook, reading: list[tuple[str, str]]
) -> None:
    book.claude_replies(GREETING_REPLY)
    before = book.process()
    image, text = book.image(), book_text(config, book)
    box = book.select(*SECOND_LINE)
    book.finder.lines = GREETING_LINES[1 : 1 + len(reading)]
    book.claude_replies(reading)

    assert book.fix(box) == before

    assert book.client.get(f"{book.url}/1").json() == before
    assert (book.image() == image).all()
    assert book_text(config, book) == text


def test_a_sharp_line_stays_while_another_line_of_the_area_gets_better(book: FixableBook) -> None:
    before = with_blurry_second_line(book)
    box = book.select(10, 200, 120, 175)
    book.finder.lines = GREETING_LINES
    book.claude_replies([("Ana: Boa noite!", "plain"), GREETING_REPLY[1]])

    page = book.fix(box)

    assert page["lines"][0] == before["lines"][0]
    assert texts(page)[1:] == [("Diego: Muito bem, obrigado.", True)]
    assert (book.image() == 255).all()


def test_a_sharp_line_gets_another_text_if_that_can_be_drawn_too(
    config: Config, book: FixableBook
) -> None:
    book.claude_replies([GREETING_REPLY[0], ("Diego: Muito bern, obrigado.", "plain")])
    assert book.process()["lines"][1]["plain"] is True
    box = book.select(*SECOND_LINE)
    book.finder.lines = GREETING_LINES[1:]
    book.claude_replies(GREETING_REPLY[1:])

    assert texts(book.fix(box))[1:] == [("Diego: Muito bem, obrigado.", True)]

    assert (book.image() == 255).all()
    assert "bern" not in book_text(config, book)


def test_a_line_that_stays_blurry_gets_the_new_text(config: Config, book: FixableBook) -> None:
    with_blurry_second_line(book)
    box = book.select(*SECOND_LINE)
    book.finder.lines = GREETING_LINES[1:]
    book.claude_replies([("Diego: Muito bem, obrigado.", "hard")])

    page = book.fix(box)

    assert texts(page)[1:] == [("Diego: Muito bem, obrigado.", False)]
    kept = (0, WIDTH, 120, 145)
    assert (area(book.image(), *kept) == area(book.original(), *kept)).all()
    assert "bern" not in book_text(config, book)


def test_reading_the_same_again_changes_nothing(book: FixableBook) -> None:
    before = with_blurry_second_line(book)
    box = book.select(10, 200, 120, 175)
    book.finder.lines = GREETING_LINES
    book.claude_replies([GREETING_REPLY[0], ("Diego: Muito bern.", "hard")])

    assert book.fix(box) == before


@pytest.mark.parametrize("first_kind", ["plain", "hard"])
def test_a_line_that_is_now_found_in_two_parts_is_not_there_twice(
    config: Config, book: FixableBook, first_kind: str
) -> None:
    book.finder.lines = GREETING_LINES[:1]
    book.claude_replies([("<b>Ana:</b> Bom dia! Como está?", first_kind)])
    book.process()
    box = book.select(15, 170, 155, 172)
    book.finder.lines = [found("Ana:", 20, 41, 160), found("Bom dia! Como está?", 60, 160, 160)]
    book.claude_replies([("<b>Ana:</b>", "plain"), ("Bom dia! Como está?", "plain")])

    page = book.fix(box)

    assert " ".join(text for text, _ in texts(page)) == "Ana: Bom dia! Como está?"
    assert all(plain for _, plain in texts(page))
    assert book_text(config, book).count("Bom dia") == 1
    assert (area(book.image(), 0, WIDTH, 145, 200) == 255).all()


def test_two_parts_of_a_line_are_not_there_twice_if_it_is_now_found_whole(
    config: Config, book: FixableBook
) -> None:
    book.finder.lines = [found("Ana:", 20, 41, 160), found("Bom dia! Como está?", 60, 160, 160)]
    book.claude_replies([("<b>Ana:</b>", "plain"), ("Bom dia! Como está?", "hard")])
    assert [plain for _, plain in texts(book.process())] == [True, False]
    box = book.select(15, 170, 155, 172)
    book.finder.lines = GREETING_LINES[:1]
    book.claude_replies(GREETING_REPLY[:1])

    assert texts(book.fix(box)) == [("Ana: Bom dia! Como está?", True)]

    assert book_text(config, book).count("Bom dia") == 1


@pytest.mark.parametrize("pages", [[THREE_LINES]])
def test_words_wrongly_added_to_the_line_above_move_to_their_own_line(book: FixableBook) -> None:
    book.finder.lines = THREE_LINES_FOUND
    book.claude_replies([("Ana: Bom dia! Hoje vou ao mercado.", "plain"), THREE_LINES_REPLY[1]])
    assert texts(book.process())[0] == ("Ana: Bom dia! Hoje vou ao mercado.", False)
    box = book.select(15, 200, 145, 172)
    book.finder.lines = [THREE_LINES_FOUND[0], found("vou ao mercado.", 44, 119, 148)]
    book.claude_replies([THREE_LINES_REPLY[0], ("vou ao mercado.", "plain")])

    assert texts(book.fix(box)) == [
        ("Ana: Bom dia! Hoje", True),
        ("vou ao mercado.", True),
        ("Diego: Muito bem.", True),
    ]


@pytest.mark.parametrize("pages", [[THREE_LINES]])
@pytest.mark.parametrize("bottom", [145, 140])
def test_a_blurry_line_saved_too_high_becomes_sharp(book: FixableBook, bottom: float) -> None:
    """Claude's estimate of its place was off, so its saved middle can be outside."""
    estimate = found("", 44, 119, 153).box
    wrong_place = {
        "t": "vou ao mercado.", "k": "hard", "box": [round(value * 1000) for value in estimate]
    }
    before = process_three_lines(book, missed=[wrong_place])
    assert texts(before)[1] == ("vou ao mercado.", False)
    box = book.select(40, 125, bottom, 154.5, reach=(40, 125, bottom, 160.5))
    book.finder.lines = [found("vou ao mercado.", 44, 119, 148)]
    book.claude_replies([("vou ao mercado.", "plain")])

    page = book.fix(box)

    assert texts(page) == [
        ("Ana: Bom dia! Hoje", True), ("vou ao mercado.", True), ("Diego: Muito bem.", True)
    ]
    assert (book.image() == 255).all()


SAME_TWICE = "\n".join([printed("Ana: Sim, claro.", 20, 160), printed("Rui: Sim, claro.", 20, 148)])


@pytest.mark.parametrize("pages", [[SAME_TWICE]])
def test_neighbouring_lines_that_are_alike_stay_two_lines(book: FixableBook) -> None:
    book.finder.lines = [found("Ana: Sim, claro.", 20, 95, 160)]
    book.claude_replies([("Ana: Sim, claro.", "hard")])
    book.process()
    box = book.select(15, 200, 145, 157, reach=(15, 200, 145, 167.5))
    book.finder.lines = [
        found("Ana: Sim, claro.", 20, 95, 160), found("Rui: Sim, claro.", 20, 95, 148)
    ]
    book.claude_replies([("Ana: Sim, claro.", "plain"), ("Rui: Sim, claro.", "plain")])

    assert texts(book.fix(box)) == [("Ana: Sim, claro.", False), ("Rui: Sim, claro.", True)]


CROWDED = "\n".join(
    [
        filled(0, 100, WIDTH, 100, (0.88, 0.94, 0.82)),
        printed("Ana: Bom dia! Como está?", 20, 160),
        printed("Quero um gato grande", 20, 148),
        printed("por favor.", 200, 148),
        printed("Diego: Muito bem.", 20, 136),
    ]
)


@pytest.mark.parametrize("pages", [[CROWDED]])
@pytest.mark.parametrize(
    ("kind", "reach"),
    # Blurry lines near the area are looked at too: they may be saved in a wrong place.
    [("plain", (121, 141, 166)), ("hard", (121, 133.8, 166))],
)
def test_lines_badges_and_pixels_outside_stay_even_if_the_area_cuts_them(
    book: FixableBook, kind: str, reach: tuple[float, float, float]
) -> None:
    book.finder.lines = [
        found("Ana: Bom dia! Como está?", 20, 138, 160),
        found("Quero um gato grande", 20, 121, 148),
        found("por favor.", 200, 245, 148),
        found("Diego: Muito bem.", 20, 104, 136),
    ]
    book.claude_replies(
        [
            ("Ana: Bom dia! Como está?", kind),
            ("Quero um pato", "hard"),
            ("por favor.", kind),
            ("Diego: Muito bem.", kind),
        ],
        badges=[{"label": "A 7", "box": [700, 700, 800, 850]}],
    )
    before, image = book.process(), book.image()
    # Only the middle of the second line is inside. The first line is cut by the right edge
    # of what is read; the part of it that can be seen has its middle inside.
    box = book.select(15, 76, 141, 166, reach=(15, *reach))
    book.finder.lines = [
        found("Ana: Bom dia! Como est", 20, 131.5, 160),
        found("Quero um gato grande", 20, 121, 148),
    ]
    book.claude_replies(
        [("Ana: Bom dia! Como est", "plain"), ("Quero um gato grande", "plain")],
        missed=[book.missed("Diego: Muito bem.", 20, 104, 137)],
        badges=[{"label": "A 9", "box": [800, 100, 900, 200]}],
    )

    page = book.fix(box)

    assert texts(page)[1] == ("Quero um gato grande", True)
    for index in (0, 2, 3):
        assert page["lines"][index] == before["lines"][index]
    assert len(page["lines"]) == 4
    assert page["badges"] == before["badges"]
    now = book.image()
    outside = [(0, WIDTH, 159, 200), (0, WIDTH, 0, 144), (130, WIDTH, 0, 200)]
    assert all((area(now, *place) == area(image, *place)).all() for place in outside)
    assert np.ptp(area(now, 20, 121, 147, 155), axis=(0, 1)).max() <= 2


def test_an_area_without_the_middle_of_a_line_changes_nothing(book: FixableBook) -> None:
    before = with_blurry_second_line(book)
    box = book.select(15, 60, 125, 165)
    book.finder.lines = [found("Ana:", 20, 41, 160), found("Diego: Mui", 20, 71.5, 130)]
    book.claude_replies([("<b>Ana:</b>", "plain"), ("Diego: Mui", "plain")])

    assert book.fix(box) == before


def test_other_pages_and_books_cannot_be_fixed(book: FixableBook) -> None:
    other = book.client.post(
        "/api/books", files={"file": ("other.pdf", text_pdf(["Text."]), "application/pdf")}
    ).json()
    box = [0.1, 0.1, 0.5, 0.5]

    assert book.post_fix(box).status_code == 404  # not processed
    for page in (0, 3, -1):
        assert book.post_fix(box, page).status_code == 404
    for book_id in (other["id"], 999):
        url = f"/api/books/{book_id}/processed-pages/1/fix"
        assert book.client.post(url, json={"box": box}).status_code == 404
    assert book.provider.requests == []
    assert book.pages() == []


@pytest.mark.parametrize(
    "box",
    [
        [0.2, 0.2, 0.2, 0.4],
        [0.4, 0.2, 0.2, 0.4],
        [0.2, 0.2, 0.4, 0.2],
        [0.2, 0.2, 0.201, 0.4],
        [0.2, 0.2, 0.4, 0.201],
        [-0.1, 0.2, 0.4, 0.4],
        [0.2, 0.2, 0.4, 1.1],
        [1.2, 0.2, 1.4, 0.4],
        [0.2, 0.2, 0.4],
        ["a", 0.2, 0.4, 0.4],
        None,
    ],
)
def test_an_area_that_is_none_is_refused(book: FixableBook, box: Any) -> None:
    before = with_blurry_second_line(book)

    assert book.post_fix(box).status_code == 422

    assert len(book.provider.requests) == 1
    assert book.client.get(f"{book.url}/1").json() == before


def test_an_area_whose_numbers_are_not_finite_is_refused(book: FixableBook) -> None:
    with_blurry_second_line(book)

    response = book.client.post(
        f"{book.url}/1/fix",
        content='{"box": [NaN, 0.2, NaN, 0.4]}',
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 422


def test_a_failure_changes_nothing(config: Config, book: FixableBook) -> None:
    before = with_blurry_second_line(book)
    image, text = book.image(), book_text(config, book)
    box = book.select(*SECOND_LINE)
    book.finder.lines = GREETING_LINES[1:]
    book.provider.will_reply(ProviderError("not_logged_in", "Log in."))
    book.provider.will_reply(ProviderError("usage_limit", "Limit.", "2030-01-01T00:00:00Z"))
    book.claude_replies_with("junk")

    details = []
    for step in range(5):
        if step == 3:  # saving fails
            (config.data_dir / "books" / str(book.id) / "book.txt.part").mkdir()
            book.claude_replies(GREETING_REPLY[1:])
        if step == 4:
            book.finder.error = RuntimeError("no text recognition")
        response = book.post_fix(box)
        assert response.status_code == 502
        details.append(response.json()["detail"])

    assert [d["kind"] for d in details] == ["not_logged_in", "usage_limit", *["other"] * 3]
    assert details[1]["reset_at"] == "2030-01-01T00:00:00Z"
    assert all(d["message"] for d in details)
    assert book.client.get(f"{book.url}/1").json() == before
    assert (book.image() == image).all()
    assert book_text(config, book) == text


def test_a_page_is_fixed_or_processed_once_at_a_time(book: FixableBook) -> None:
    with_blurry_second_line(book)
    box = book.select(*SECOND_LINE)
    book.finder.lines = GREETING_LINES[1:]
    book.finder.release.clear()
    book.finder.started.clear()
    book.claude_replies(GREETING_REPLY[1:])
    with ThreadPoolExecutor() as pool:
        first = pool.submit(book.post_fix, box)
        assert book.finder.started.wait(10)

        again = [book.post_fix(box), book.client.post(f"{book.url}/1")]
        book.finder.release.set()

        assert [response.status_code for response in again] == [409, 409]
        assert first.result().status_code == 200
    assert len(book.provider.requests) == 2


def test_processing_again_does_the_whole_page_and_replaces_fixes(book: FixableBook) -> None:
    with_blurry_second_line(book)
    box = book.select(*SECOND_LINE)
    book.finder.lines = GREETING_LINES[1:]
    book.claude_replies(GREETING_REPLY[1:])
    book.fix(box)
    book.finder.lines, book.finder.view = GREETING_LINES, None

    page = with_blurry_second_line(book)

    assert texts(page) == [("Ana: Bom dia! Como está?", True), ("Diego: Muito bern.", False)]


def test_claude_gets_only_the_enlarged_area_with_its_lines(book: FixableBook) -> None:
    with_blurry_second_line(book)
    box = book.select(*SECOND_LINE)
    book.finder.lines = GREETING_LINES[1:]
    book.claude_replies(GREETING_REPLY[1:])

    book.fix(box)

    request = book.provider.last_request
    [image] = [part for part in request.user_content if isinstance(part, ImagePart)]
    # 164 x 41 points: the area and its room.
    width, height = Image.open(io.BytesIO(image.data)).size
    assert width == WIDTH * 2 and height == pytest.approx(WIDTH * 2 * 41 / 164, abs=3)
    text = user_text(book.provider)
    assert "only a part of the page" in text
    assert "\n1 (104,402,878,639) Diego: Muito bern, obrigado." in text
    assert request.allowed_tools == ()


LONG = "Pinta o gato grande que está em casa da Ana."
NUMBERED = printed("1.", 20, 160) + "\n" + printed(LONG, 40, 160)


@pytest.mark.parametrize("pages", [[NUMBERED]])
@pytest.mark.parametrize("rest", [[], [(LONG, "hard")]])
def test_a_small_part_of_a_sharp_line_is_not_added_beside_it(
    book: FixableBook, rest: list[tuple[str, str]]
) -> None:
    book.finder.lines = [found("1. " + LONG, 20, 262, 160)]
    book.claude_replies([("1. " + LONG, "plain")])
    before = book.process()
    box = book.select(15, 280, 155, 172)
    book.finder.lines = [found("1.", 20, 27, 160), found(LONG, 40, 262, 160)][: 1 + len(rest)]
    book.claude_replies([("1.", "plain"), *rest])

    assert book.fix(box) == before


@pytest.mark.parametrize("pages", [[printed(LONG, 20, 160)]])
def test_a_sharp_line_does_not_lose_its_full_stop(book: FixableBook) -> None:
    book.finder.lines = [found(LONG, 20, 242, 160)]
    book.claude_replies([(LONG, "plain")])
    before = book.process()
    box = book.select(15, 280, 155, 172)
    book.claude_replies([(LONG[:-1], "plain")])

    assert book.fix(box) == before


def test_a_blurry_line_does_not_lose_words_that_were_not_read_again(book: FixableBook) -> None:
    book.finder.lines = GREETING_LINES[:1]
    book.claude_replies([("Ana: Bom dia! Como está?", "hard")])
    before = book.process()
    box = book.select(15, 170, 155, 172)
    book.finder.lines = [found("Bom dia! Como está?", 60, 160, 160)]
    book.claude_replies([("Bom dia! Como está?", "plain")])

    assert book.fix(box) == before


@pytest.mark.parametrize("pages", [[SAME_TWICE]])
def test_a_line_outside_does_not_replace_one_like_it_inside(book: FixableBook) -> None:
    book.finder.lines = [found("Ana: Sim, claro.", 20, 95, 160)]
    book.claude_replies([("Ana: Sim, claro.", "hard")])
    before = book.process()
    box = book.select(15, 200, 157, 170)
    book.finder.lines = [found("Rui: Sim, claro.", 20, 95, 148)]
    book.claude_replies([("Rui: Sim, claro.", "plain")])

    assert book.fix(box) == before


@pytest.mark.parametrize("pages", [[THREE_LINES]])
@pytest.mark.parametrize("finder_sees_it", [True, False])
def test_a_blurry_line_saved_a_whole_line_too_high_is_not_there_twice(
    book: FixableBook, finder_sees_it: bool
) -> None:
    estimate = [round(value * 1000) for value in found("", 44, 119, 160).box]
    process_three_lines(book, missed=[{"t": "vou ao mercado.", "k": "hard", "box": estimate}])
    box = book.select(40, 125, 143, 152, reach=(40, 125, 143, 167.5))
    again = [found("vou ao mercado.", 44, 119, 148)] if finder_sees_it else []
    book.finder.lines = again
    book.claude_replies(
        [("vou ao mercado.", "plain")] * len(again),
        missed=[] if again else [book.missed("vou ao mercado.", 44, 119, 148)],
    )

    assert sorted(texts(book.fix(box))) == [
        ("Ana: Bom dia! Hoje", True), ("Diego: Muito bem.", True), ("vou ao mercado.", True)
    ]


COLUMNS = [
    (f"{name} gosta de sopa.", x0, x0 + 85, 160 - 15 * row)
    for x0, names in ((20, ["Ana", "Rui", "Zoe"]), (160, ["Eva", "Leo", "Ivo"]))
    for row, name in enumerate(names)
]


@pytest.mark.parametrize(
    "pages", [["\n".join(printed(text, x0, y) for text, x0, _, y in COLUMNS)]]
)
@pytest.mark.parametrize("missing", range(6))
def test_a_line_added_to_a_column_goes_into_that_column(book: FixableBook, missing: int) -> None:
    rest = [line for index, line in enumerate(COLUMNS) if index != missing]
    book.finder.lines = [found(*line) for line in rest]
    book.claude_replies([(line[0], "plain") for line in rest])
    book.process()
    text, x0, x1, y = COLUMNS[missing]
    box = book.select(x0 - 3, x1 + 3, y - 3, y + 9)
    book.finder.lines = [found(*COLUMNS[missing])]
    book.claude_replies([(text, "plain")])

    assert texts(book.fix(box)) == [(line[0], True) for line in COLUMNS]
