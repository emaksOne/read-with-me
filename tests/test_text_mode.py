"""Text mode over HTTP: generated PDFs in, blocks and pictures out."""

import io
from collections.abc import Sequence
from typing import Any

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from read_with_me.provider import ImagePart
from tests.chat_helpers import ask, new_chat
from tests.fake_provider import FakeProvider
from tests.pdf_fixtures import Page, drawn_pdf, image_only_pdf

LEFT = 72
# Lines that fill the width, as most lines of a book do.
PROSE = [
    "Gradient descent walks down the slope of the loss one small step at a time and",
    "stops when the ground is flat in every direction, which may be a local minimum",
]


def upload(client: TestClient, pages: Sequence[Page]) -> int:
    response = client.post(
        "/api/books", files={"file": ("book.pdf", drawn_pdf(pages), "application/pdf")}
    )
    assert response.status_code == 201
    book_id: int = response.json()["id"]
    return book_id


def page_url(book_id: int, page: int) -> str:
    return f"/api/books/{book_id}/text-mode/pages/{page}"


def get_page(client: TestClient, book_id: int, page: int = 1) -> Any:
    response = client.get(page_url(book_id, page))
    assert response.status_code == 200, response.text
    return response.json()


def blocks_of(client: TestClient, *pages: Page) -> list[Any]:
    blocks: list[Any] = get_page(client, upload(client, pages))["blocks"]
    return blocks


def text_of(spans: list[Any]) -> str:
    """Running text as the phone shows it: a space before every span that isn't glued."""
    text = ""
    for span in spans:
        text += "" if span.get("glued") or not text else " "
        text += f"[{span['picture']['text']}]" if "picture" in span else span["text"]
    return text


def outline(blocks: list[Any]) -> list[tuple[str, str]]:
    """Each block's type and text; a picture's kind and the text in it."""
    found = []
    for block in blocks:
        if block["type"] == "picture":
            found.append((block["kind"], block["picture"]["text"]))
        elif block["type"] == "code":
            found.append(("code", code_of(block)))
        else:
            found.append((block["type"], text_of(block["spans"])))
    return found


def code_of(block: Any) -> str:
    return "\n".join(
        "".join(" " * word.get("spaces", 0) + word["text"] for word in line)
        for line in block["lines"]
    )


def prose_page(*paragraphs: list[str]) -> Page:
    page, y = Page(), 100.0
    for lines in paragraphs:
        page.lines(LEFT, y, lines)
        y += 16 * len(lines) + 14
    return page


# --- Text


def test_lines_are_joined_into_paragraphs_in_reading_order(client: TestClient) -> None:
    page = Page()
    # Drawn bottom up: the order on the page counts, not the one in the file.
    page.lines(LEFT, 160, ["The second paragraph starts here."])
    page.lines(LEFT, 100, PROSE)

    assert outline(blocks_of(client, page)) == [
        ("paragraph", " ".join(PROSE)),
        ("paragraph", "The second paragraph starts here."),
    ]


def test_a_hyphen_at_a_line_end_goes_only_if_the_book_writes_the_word_without_it(
    client: TestClient,
) -> None:
    first = prose_page(
        [
            "The optimisation of a decision-making system always starts with its training",
            "data, and much later ends with careful optimisation of its decision-making.",
        ]
    )
    second = prose_page(
        [
            "Whoever reads this far has understood that the slow and careful optimi-",
            "sation of every single part of it is what makes a good and fast decision-",
            "making system.",
        ]
    )

    book_id = upload(client, [first, second])

    [(_, text)] = outline(get_page(client, book_id, 2)["blocks"])
    assert "careful optimisation of every" in text
    assert "fast decision-making system." in text


def test_headings_and_lists_keep_their_structure(client: TestClient) -> None:
    page = Page()
    page.text(LEFT, 90, "Choosing a model", font="Helvetica-Bold", size=20)
    page.lines(LEFT, 130, PROSE)
    page.lines(LEFT, 180, ["1. Collect the data", "2. Train the model"])
    page.text(LEFT + 20, 212, "- check for leaks")

    blocks = blocks_of(client, page)

    assert [(b["type"], b.get("level")) for b in blocks] == [
        ("heading", 1), ("paragraph", None), ("list_item", 0), ("list_item", 0), ("list_item", 1),
    ]  # fmt: skip
    assert [b["marker"]["text"] for b in blocks[2:]] == ["1.", "2.", "-"]
    assert [text_of(b["spans"]) for b in blocks[2:]] == [
        "Collect the data", "Train the model", "check for leaks",
    ]  # fmt: skip


def test_bold_italic_and_code_words_are_marked(client: TestClient) -> None:
    page = prose_page(PROSE)
    page.text(LEFT, 146, "Use", size=12).text(97, 146, "fit", font="Courier", size=12)
    page.text(124, 146, "with", font="Helvetica-Bold").text(154, 146, "care.", font="Helvetica-Oblique")

    *_, last = blocks_of(client, page)

    assert [(s["text"], s.get("style")) for s in last["spans"]] == [
        ("Use", None), ("fit", "c"), ("with", "b"), ("care.", "i"),
    ]  # fmt: skip


def test_punctuation_after_a_symbol_has_no_space_before_it(client: TestClient) -> None:
    page = prose_page([*PROSE, "where the value"])
    page.text(160, 132, "a", font="Symbol").text(170, 132, ", as before, is the rate.")

    [(_, text)] = outline(blocks_of(client, page))

    assert text.endswith("where the value \N{GREEK SMALL LETTER ALPHA}, as before, is the rate.")


def test_code_keeps_line_breaks_indentation_and_blank_lines(client: TestClient) -> None:
    code = ["def train(data):", "    for row in data:", "        step(row)", "", "    return 1"]
    page = prose_page(PROSE)
    page.rectangle(LEFT, 150, 468, 90, grey=0.95)
    page.lines(LEFT + 8, 166, code, font="Courier", size=10, pitch=14)
    page.lines(LEFT, 270, PROSE)

    assert outline(blocks_of(client, page)) == [
        ("paragraph", " ".join(PROSE)),
        ("code", "\n".join(code)),
        ("paragraph", " ".join(PROSE)),
    ]


def test_headers_and_footers_are_left_out(client: TestClient) -> None:
    pages = [
        prose_page(PROSE)
        .text(LEFT, 40, "Chapter 2: Gradients", size=9)
        .text(300, 770, str(number), size=9)
        for number in (11, 12, 13)
    ]

    book_id = upload(client, pages)

    assert outline(get_page(client, book_id, 2)["blocks"]) == [("paragraph", " ".join(PROSE))]


def test_text_the_pdf_hides_is_not_shown(client: TestClient) -> None:
    page = prose_page(PROSE).clipped_text(LEFT, 300, "The secret draft of this chapter.")

    assert outline(blocks_of(client, page)) == [("paragraph", " ".join(PROSE))]


def test_book_text_is_data_not_html(client: TestClient) -> None:
    page = prose_page([*PROSE, "and then <b>bold</b> <script>alert(1)</script> is shown."])

    [(_, text)] = outline(blocks_of(client, page))

    assert text.endswith("and then <b>bold</b> <script>alert(1)</script> is shown.")


def test_every_word_has_its_box_on_the_page(client: TestClient) -> None:
    [block] = blocks_of(client, prose_page(PROSE))

    first = block["spans"][0]
    assert first["text"] == "Gradient"
    x, y, width, height = first["box"]
    # Its baseline is 100 points down a page of 612 x 792.
    assert x == pytest.approx(LEFT / 612, abs=0.005)
    assert 0.06 < width < 0.09
    assert y < 100 / 792 < y + height < 106 / 792


# --- Pictures


def drawing(page: Page) -> Page:
    """Two labelled boxes with an arrow between them, 150 to 230 points down."""
    page.rectangle(150, 150, 100, 80).rectangle(350, 150, 100, 80).line(250, 190, 350, 190)
    return page.text(170, 194, "Encoder", size=9).text(370, 194, "Decoder", size=9)


def test_a_drawing_is_a_picture_with_its_labels_and_caption(client: TestClient) -> None:
    page = drawing(prose_page(PROSE)).text(200, 250, "Figure 1: A small model", size=9)
    page.lines(LEFT, 290, PROSE)

    blocks = blocks_of(client, page)

    assert [b["type"] for b in blocks] == ["paragraph", "picture", "paragraph"]
    figure = blocks[1]
    assert figure["kind"] == "figure"
    assert figure["picture"]["text"] == "Encoder Decoder"
    assert text_of(figure["caption"]) == "Figure 1: A small model"
    x, y, width, height = figure["picture"]["box"]
    assert x < 150 / 612 and x + width > 450 / 612
    assert y < 150 / 792 and 230 / 792 < y + height < 245 / 792


def test_a_table_and_a_separate_formula_are_pictures(client: TestClient) -> None:
    page = prose_page(PROSE)
    page.text(250, 150, "y = a + b", font="Symbol")
    page.lines(LEFT, 180, PROSE)
    for row in range(3):
        for column in range(3):
            page.rectangle(LEFT + column * 156, 220 + row * 20, 156, 20)
            page.text(80 + column * 156, 234 + row * 20, f"cell {row}{column}", size=9)
    page.lines(LEFT, 310, PROSE)

    blocks = blocks_of(client, page)

    assert [b.get("kind", b["type"]) for b in blocks] == [
        "paragraph", "formula", "paragraph", "table", "paragraph",
    ]  # fmt: skip
    assert "cell 22" in blocks[3]["picture"]["text"]


def test_columns_without_lines_are_shown_as_a_picture(client: TestClient) -> None:
    page = prose_page(PROSE)
    for row, (left, right) in enumerate([("fast", "slow"), ("cheap", "dear"), ("new", "old")]):
        page.text(LEFT, 150 + row * 16, left).text(350, 150 + row * 16, right)

    blocks = blocks_of(client, page)

    assert [b.get("kind", b["type"]) for b in blocks] == ["paragraph", "unsure"]


def picture(client: TestClient, url: str, **params: Any) -> Image.Image:
    response = client.get(url, params=params)
    assert response.status_code == 200, response.text
    image = Image.open(io.BytesIO(response.content))
    assert response.headers["content-type"] == f"image/{(image.format or '').lower()}"
    return image


def test_a_picture_has_the_announced_size_and_a_sharper_version(client: TestClient) -> None:
    book_id = upload(client, [drawing(prose_page(PROSE))])
    page = get_page(client, book_id)
    [figure] = [b["picture"] for b in page["blocks"] if b["type"] == "picture"]
    url = f"{page_url(book_id, 1)}/pictures/{figure['id']}"

    shown = picture(client, url, v=page["version"])
    zoomed = picture(client, url, size="zoom")
    for_chat = picture(client, url, size="chat")

    assert shown.format == "WEBP"
    assert shown.size == (figure["width"], figure["height"])
    assert zoomed.width >= 1.5 * shown.width
    assert zoomed.width / zoomed.height == pytest.approx(shown.width / shown.height, rel=0.02)
    assert for_chat.format == "PNG"
    # Cut from the right place: the boxes' lines are black on white.
    assert min(shown.convert("L").tobytes()) < 100
    assert client.get(f"{page_url(book_id, 1)}/pictures/99").status_code == 404


@pytest.mark.parametrize(
    ("width", "height", "box"),
    [
        pytest.param(612, 792, (290, 300, 24, 24), id="tiny"),
        pytest.param(8000, 8000, (100, 400, 7800, 7000), id="very large"),
        pytest.param(14000, 2000, (100, 500, 13000, 12), id="very wide"),
        pytest.param(2000, 14000, (500, 500, 12, 12000), id="very tall"),
    ],
)
def test_a_picture_of_any_size_can_be_sent_to_the_chat(
    client: TestClient, provider: FakeProvider, width: int, height: int, box: tuple[int, ...]
) -> None:
    page = Page(width=width, height=height).lines(LEFT, 100, PROSE)
    x, y, w, h = box
    book_id = upload(client, [page.image(x, y, w, h).lines(LEFT, height - 200, PROSE)])
    [figure] = [b["picture"] for b in get_page(client, book_id)["blocks"] if b["type"] == "picture"]
    url = f"{page_url(book_id, 1)}/pictures/{figure['id']}"
    chat_id = new_chat(client, book_id)["id"]

    png = client.get(url, params={"size": "chat"}).content
    added = client.post(
        f"/api/chats/{chat_id}/artifacts",
        files={"image": ("screenshot.png", png, "image/png")},
        data={"page": "1"},
    )
    ask(client, chat_id)

    assert added.status_code == 201, added.text
    assert ImagePart("image/png", png) in provider.last_request.user_content
    size = Image.open(io.BytesIO(png)).size
    assert max(size) <= 2000
    assert min(size) >= 32  # anything thinner is hardly a picture to Claude


def test_only_a_picture_with_a_version_may_be_kept_by_the_browser(client: TestClient) -> None:
    book_id = upload(client, [drawing(prose_page(PROSE))])
    version = get_page(client, book_id)["version"]
    url = f"{page_url(book_id, 1)}/pictures/0"

    assert "immutable" in client.get(url, params={"v": version}).headers["cache-control"]
    assert client.get(url).headers["cache-control"] == "no-cache"
    assert client.get(page_url(book_id, 1)).headers["cache-control"] == "no-cache"


# --- Pages the rules can't read, and books without text


@pytest.mark.parametrize(
    "odd", [Page(rotate=90), Page(origin=(20, 30))], ids=["rotated", "offset origin"]
)
def test_a_page_the_rules_cannot_read_is_one_picture(client: TestClient, odd: Page) -> None:
    book_id = upload(client, [prose_page(PROSE), odd.lines(LEFT, 100, PROSE), prose_page(PROSE)])

    page = get_page(client, book_id, 2)

    [block] = page["blocks"]
    assert (block["type"], block["kind"]) == ("picture", "page")
    assert block["picture"]["box"] == [0, 0, 1, 1]
    shown = picture(client, f"{page_url(book_id, 2)}/pictures/0")
    assert shown.size == (block["picture"]["width"], block["picture"]["height"])
    assert (shown.width > shown.height) == (page["width"] > page["height"])
    assert outline(get_page(client, book_id, 3)["blocks"]) == [("paragraph", " ".join(PROSE))]


def test_a_scanned_book_has_only_original_pages(client: TestClient) -> None:
    response = client.post(
        "/api/books", files={"file": ("scan.pdf", image_only_pdf(), "application/pdf")}
    )
    book = response.json()

    assert book["has_text_layer"] is False
    assert client.get(page_url(book["id"], 1)).status_code == 409


def test_unknown_books_and_pages_are_not_found(client: TestClient) -> None:
    book_id = upload(client, [prose_page(PROSE)])

    assert client.get(page_url(book_id + 1, 1)).status_code == 404
    assert client.get(page_url(book_id, 0)).status_code == 404
    assert client.get(page_url(book_id, 2)).status_code == 404
