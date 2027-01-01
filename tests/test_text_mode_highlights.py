"""Highlights in text mode over HTTP: which words and pictures a highlight made on the
PDF page falls on."""

from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.pdf_fixtures import Page
from tests.test_highlights import add_highlight
from tests.test_text_mode import LEFT, PROSE, drawing, get_page, page_url, prose_page, upload

YELLOW, BLUE = "#ffe94d", "#8cc8ff"


def rect(left: float, top: float, right: float, bottom: float) -> dict[str, float]:
    """A highlight's box, given in points of a Letter page."""
    return {
        "x": left / 612, "y": top / 792, "w": (right - left) / 612, "h": (bottom - top) / 792,
    }  # fmt: skip


def line(baseline: float, left: float = LEFT, right: float = 540, size: float = 12) -> dict[str, float]:
    """A box as the desktop makes it for a line: as high as its font."""
    return rect(left, baseline - 0.9 * size, right, baseline + 0.2 * size)


def get_highlights(client: TestClient, book_id: int, page: int = 1) -> Any:
    response = client.get(f"{page_url(book_id, page)}/highlights")
    assert response.status_code == 200, response.text
    return response.json()


def items_of(page: Any) -> list[Any]:
    """The page's words and pictures by their numbers, which must leave none out."""
    found: dict[int, Any] = {}

    def look_in(value: Any) -> None:
        if isinstance(value, dict):
            if "item" in value:
                assert value["item"] not in found
                found[value["item"]] = value
            for inner in value.values():
                look_in(inner)
        elif isinstance(value, list):
            for inner in value:
                look_in(inner)

    look_in(page["blocks"])
    return [found[number] for number in range(len(found))]


def highlighted(client: TestClient, book_id: int, page: int = 1) -> list[tuple[str, list[str]]]:
    """Each highlight's colour and the text of each of its runs."""
    items = items_of(get_page(client, book_id, page))
    return [
        (mark["color"], [" ".join(i["text"] for i in items[a : b + 1]) for a, b in mark["runs"]])
        for mark in get_highlights(client, book_id, page)["highlights"]
    ]


def test_words_and_pictures_are_numbered_in_reading_order(client: TestClient) -> None:
    page = prose_page(["See the steps and the table."])
    page.lines(LEFT, 140, ["1. Collect data"])
    page.rectangle(LEFT, 160, 468, 40, grey=0.95)
    page.lines(LEFT + 8, 176, ["if x:", "    go()"], font="Courier", size=10, pitch=14)
    page.text(LEFT, 230, "Table 1: Speed", size=9)
    for row in range(3):
        for column in range(3):
            page.rectangle(LEFT + column * 156, 240 + row * 20, 156, 20)
            page.text(80 + column * 156, 254 + row * 20, f"{row}{column}", size=9)
    page.rectangle(150, 340, 100, 80).rectangle(350, 340, 100, 80).line(250, 380, 350, 380)
    page.text(170, 384, "Encoder", size=9).text(200, 440, "Figure 1: A model", size=9)
    book_id = upload(client, [page])

    items = items_of(get_page(client, book_id))

    assert [item["text"] for item in items] == [
        "See", "the", "steps", "and", "the", "table.",
        "1.", "Collect", "data",
        "if", "x:", "go()",
        "Table", "1:", "Speed", "00 01 02 10 11 12 20 21 22",
        "Encoder", "Figure", "1:", "A", "model",
    ]  # fmt: skip


def test_a_highlight_is_on_its_words_also_across_lines(client: TestClient) -> None:
    book_id = upload(client, [prose_page(PROSE)])
    # From "the loss" in the first line to "stops when" in the second.
    add_highlight(client, book_id, rects=[line(100, left=297), line(116, right=133)], color=BLUE)

    [(color, [run])] = highlighted(client, book_id)

    assert color == BLUE
    assert run == "the loss one small step at a time and stops when"


def test_a_word_counts_when_most_of_it_is_covered(client: TestClient) -> None:
    book_id = upload(client, [prose_page(PROSE)])
    # "Gradient" is 72 to 118 points from the left, "walks" 167 to 196.
    add_highlight(client, book_id, rects=[line(100, left=85, right=175)])
    add_highlight(client, book_id, rects=[line(100, left=105, right=190)], color=BLUE)

    assert highlighted(client, book_id) == [
        (YELLOW, ["Gradient descent"]),
        (BLUE, ["descent walks"]),
    ]


def test_boxes_that_reach_into_the_neighbouring_lines_do_not_mark_them(client: TestClient) -> None:
    page = Page().lines(LEFT, 100, ["The line above it", "the marked line", "the line below"], pitch=12.5)
    book_id = upload(client, [page])
    add_highlight(client, book_id, rects=[rect(LEFT, 101, 200, 117)])

    assert highlighted(client, book_id) == [(YELLOW, ["the marked line"])]


def test_several_boxes_on_one_line_cover_a_word_together(client: TestClient) -> None:
    book_id = upload(client, [prose_page(PROSE)])
    boxes = [line(100, LEFT, 90), line(100, 86, 100), line(100, 121, 130), line(100, 121, 130)]
    add_highlight(client, book_id, rects=boxes)

    assert highlighted(client, book_id) == [(YELLOW, ["Gradient"])]


def test_both_parts_of_a_word_split_at_the_line_end_are_marked(client: TestClient) -> None:
    lines = [
        "Whoever reads this far has understood that the slow and careful optimi-",
        "sation of every single part of it is what makes a good and fast system.",
    ]
    book_id = upload(client, [prose_page(["A word on optimisation."]), prose_page(lines)])
    add_highlight(client, book_id, page=2, rects=[line(100, 412), line(116, right=150)])

    [(_, [run])] = highlighted(client, book_id, 2)

    assert run == "optimi sation of every"
    assert highlighted(client, book_id, 1) == []


def test_sub_and_superscripts_go_with_their_line(client: TestClient) -> None:
    page = prose_page([*PROSE, "so that x"])
    page.text(118, 128, "2", size=7).text(124, 132, "and y").text(156, 135, "i", size=7)
    page.text(161, 132, "stay small.")
    book_id = upload(client, [page])
    spans = get_page(client, book_id)["blocks"][0]["spans"]
    assert [s["script"] for s in spans if "script" in s] == ["sup", "sub"]
    add_highlight(client, book_id, rects=[line(132)])

    assert highlighted(client, book_id) == [(YELLOW, ["so that x 2 and y i stay small."])]


def test_a_fraction_inside_a_line_is_part_of_the_run(client: TestClient) -> None:
    page = prose_page([*PROSE, "where the rate"])
    page.text(154, 127, "a", font="Symbol", size=8).line(153, 129, 161, 129)
    page.text(154, 137, "b", font="Symbol", size=8).text(166, 132, "decides how far to go.")
    book_id = upload(client, [page])
    inline = [s for s in get_page(client, book_id)["blocks"][0]["spans"] if "picture" in s]
    assert len(inline) == 1
    # The desktop makes boxes of their own for the small letters of a fraction.
    boxes = [line(132, right=150), line(127, 154, 159, 8), line(137, 154, 159, 8), line(132, 166)]
    add_highlight(client, book_id, rects=boxes)
    add_highlight(client, book_id, rects=boxes[:3])  # ends with the fraction
    add_highlight(client, book_id, rects=[boxes[0], boxes[3]])  # no boxes for the letters
    add_highlight(client, book_id, rects=boxes[:1])

    marks = get_highlights(client, book_id)["highlights"]

    assert [mark["pictures"] for mark in marks] == [[], [], [], []]
    before, fraction, after = "where the rate", inline[0]["picture"]["text"], "decides how far to go."
    assert [runs for _, runs in highlighted(client, book_id)] == [
        [f"{before} {fraction} {after}"],
        [f"{before} {fraction}"],
        [f"{before} {fraction} {after}"],
        [before],
    ]


def test_list_markers_and_code_are_marked_too(client: TestClient) -> None:
    page = prose_page(PROSE)
    page.lines(LEFT, 150, ["1. Collect the data", "2. Train the model"])
    page.rectangle(LEFT, 200, 468, 60, grey=0.95)
    page.lines(LEFT + 8, 216, ["def train(data):", "    return 1"], font="Courier", size=10, pitch=14)
    book_id = upload(client, [page])
    add_highlight(client, book_id, rects=[line(166)])
    add_highlight(client, book_id, rects=[line(216, size=10), line(230, size=10)])

    assert highlighted(client, book_id) == [
        (YELLOW, ["2. Train the model"]),
        (YELLOW, ["def train(data): return 1"]),
    ]


def test_a_highlight_over_a_picture_is_given_in_fractions_of_the_picture(
    client: TestClient,
) -> None:
    page = drawing(prose_page(PROSE)).text(200, 250, "Figure 1: A small model", size=9)
    book_id = upload(client, [page])
    # On the label "Encoder", on the caption, and on the last line of text above.
    encoder = rect(170, 186, 204, 196)
    add_highlight(client, book_id, rects=[encoder, line(250, size=9), line(116)])

    [mark] = get_highlights(client, book_id)["highlights"]

    items = items_of(get_page(client, book_id))
    [on_picture] = mark["pictures"]
    picture = items[on_picture["item"]]
    assert picture["text"] == "Encoder Decoder"
    [(x, y, width, height)] = on_picture["boxes"]
    left, top, full_width, full_height = picture["box"]
    assert left + x * full_width == pytest.approx(encoder["x"], abs=0.001)
    assert top + y * full_height == pytest.approx(encoder["y"], abs=0.001)
    assert width * full_width == pytest.approx(encoder["w"], abs=0.001)
    assert height * full_height == pytest.approx(encoder["h"], abs=0.001)
    [(_, [text, caption])] = highlighted(client, book_id)
    assert (text[:10], caption) == ("stops when", "Figure 1: A small model")


def test_the_caption_above_a_picture_comes_before_it(client: TestClient) -> None:
    page = prose_page(PROSE).text(LEFT, 150, "Table 1: Speed and cost", size=9)
    for row in range(3):
        for column in range(3):
            page.rectangle(LEFT + column * 156, 160 + row * 20, 156, 20)
            page.text(80 + column * 156, 174 + row * 20, f"cell {row}{column}", size=9)
    book_id = upload(client, [page])
    assert get_page(client, book_id)["blocks"][1]["caption_above"] is True
    add_highlight(client, book_id, rects=[line(150, size=9)])

    assert highlighted(client, book_id) == [(YELLOW, ["Table 1: Speed and cost"])]


def test_a_box_larger_than_the_picture_is_cut_at_its_edges(client: TestClient) -> None:
    book_id = upload(client, [drawing(prose_page(PROSE))])
    add_highlight(client, book_id, rects=[rect(0, 180, 612, 200)])

    [mark] = get_highlights(client, book_id)["highlights"]

    [(x, _, width, _)] = mark["pictures"][0]["boxes"]
    assert (x, width) == (0, 1)


def test_a_page_shown_as_one_picture_has_its_highlights_on_it(client: TestClient) -> None:
    book_id = upload(client, [Page(rotate=90).lines(LEFT, 100, PROSE)])
    box = {"x": 0.8, "y": 0.1, "w": 0.02, "h": 0.5}
    add_highlight(client, book_id, rects=[box])

    [mark] = get_highlights(client, book_id)["highlights"]

    assert mark["runs"] == []
    assert mark["pictures"] == [{"item": 0, "boxes": [list(box.values())]}]


def test_text_mode_follows_changes_to_highlights_and_leaves_them_alone(client: TestClient) -> None:
    book_id = upload(client, [prose_page(PROSE)])
    first = add_highlight(client, book_id, rects=[line(100, right=120)])
    second = add_highlight(client, book_id, rects=[line(116, right=101)])
    version = get_highlights(client, book_id)["version"]
    assert version == get_page(client, book_id)["version"]

    client.patch(f"/api/highlights/{first['id']}", json={"color": BLUE})
    client.delete(f"/api/highlights/{second['id']}")

    assert highlighted(client, book_id) == [(BLUE, ["Gradient"])]
    assert client.get(f"/api/books/{book_id}/highlights").json() == [{**first, "color": BLUE}]


def test_a_highlight_on_nothing_that_text_mode_shows_is_left_out(client: TestClient) -> None:
    book_id = upload(client, [prose_page(PROSE)])
    add_highlight(client, book_id, rects=[line(600)])

    assert get_highlights(client, book_id)["highlights"] == []


def test_unknown_pages_have_no_highlights(client: TestClient) -> None:
    book_id = upload(client, [prose_page(PROSE)])

    assert client.get(f"{page_url(book_id, 2)}/highlights").status_code == 404
    assert client.get(f"{page_url(book_id + 1, 1)}/highlights").status_code == 404
