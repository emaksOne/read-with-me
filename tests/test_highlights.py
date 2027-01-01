from typing import Any

from fastapi.testclient import TestClient

from read_with_me.app import create_app
from read_with_me.config import Config
from tests.chat_helpers import add_book
from tests.clients import mac_client
from tests.fake_provider import FakeProvider

LINE_1 = {"x": 0.1, "y": 0.2, "w": 0.5, "h": 0.02}
LINE_2 = {"x": 0.1, "y": 0.23, "w": 0.3, "h": 0.02}


def highlight_body(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "page": 1,
        "rects": [LINE_1, LINE_2],
        "text": "A gradient is a vector.",
        "color": "#ffe94d",
    }
    return {**body, **overrides}


def add_highlight(client: TestClient, book_id: int, **overrides: Any) -> Any:
    response = client.post(f"/api/books/{book_id}/highlights", json=highlight_body(**overrides))
    assert response.status_code == 201, response.text
    return response.json()


def list_highlights(client: TestClient, book_id: int) -> Any:
    response = client.get(f"/api/books/{book_id}/highlights")
    assert response.status_code == 200
    return response.json()


def test_a_highlight_keeps_its_page_lines_text_and_color_across_a_restart(
    client: TestClient, config: Config
) -> None:
    book = add_book(client)

    created = add_highlight(client, book["id"], page=2)

    assert created["page"] == 2
    assert created["rects"] == [LINE_1, LINE_2]
    assert created["text"] == "A gradient is a vector."
    assert created["color"] == "#ffe94d"
    with mac_client(create_app(config, provider=FakeProvider())) as restarted:
        assert list_highlights(restarted, book["id"]) == [created]


def test_highlights_are_kept_per_book_and_listed_by_page(client: TestClient) -> None:
    first = add_book(client, "First")
    second = add_book(client, "Second")
    late = add_highlight(client, first["id"], page=3)
    early = add_highlight(client, first["id"], page=1)
    other = add_highlight(client, second["id"], page=1)

    assert [h["id"] for h in list_highlights(client, first["id"])] == [early["id"], late["id"]]
    assert [h["id"] for h in list_highlights(client, second["id"])] == [other["id"]]


def test_a_highlights_color_can_be_changed(client: TestClient) -> None:
    book = add_book(client)
    created = add_highlight(client, book["id"])

    response = client.patch(f"/api/highlights/{created['id']}", json={"color": "#8CC8FF"})

    assert response.status_code == 200
    assert response.json() == {**created, "color": "#8cc8ff"}
    assert list_highlights(client, book["id"]) == [response.json()]


def test_a_highlight_can_be_removed(client: TestClient) -> None:
    book = add_book(client)
    doomed = add_highlight(client, book["id"])
    kept = add_highlight(client, book["id"], page=2)

    assert client.delete(f"/api/highlights/{doomed['id']}").status_code == 204

    assert [h["id"] for h in list_highlights(client, book["id"])] == [kept["id"]]


def test_changing_or_removing_a_missing_highlight_is_404(client: TestClient) -> None:
    book = add_book(client)
    gone = add_highlight(client, book["id"])
    client.delete(f"/api/highlights/{gone['id']}")

    assert client.patch(f"/api/highlights/{gone['id']}", json={"color": "#ffffff"}).status_code == 404
    assert client.delete(f"/api/highlights/{gone['id']}").status_code == 404
    assert client.patch("/api/highlights/999", json={"color": "#ffffff"}).status_code == 404
    assert client.delete("/api/highlights/999").status_code == 404


def test_a_missing_book_has_no_highlights_to_add_or_list(client: TestClient) -> None:
    assert client.post("/api/books/999/highlights", json=highlight_body()).status_code == 404
    assert client.get("/api/books/999/highlights").status_code == 404


def test_deleting_a_book_removes_its_highlights(client: TestClient, config: Config) -> None:
    book = add_book(client)
    other = add_book(client, "Other")
    doomed = add_highlight(client, book["id"])
    kept = add_highlight(client, other["id"])

    assert client.delete(f"/api/books/{book['id']}").status_code == 204

    assert client.patch(f"/api/highlights/{doomed['id']}", json={"color": "#ffffff"}).status_code == 404
    assert client.get(f"/api/books/{book['id']}/highlights").status_code == 404
    assert [h["id"] for h in list_highlights(client, other["id"])] == [kept["id"]]


def test_a_highlight_needs_a_page_of_the_book(client: TestClient) -> None:
    book = add_book(client, pages=3)
    url = f"/api/books/{book['id']}/highlights"

    beyond = client.post(url, json=highlight_body(page=4))
    assert beyond.status_code == 422
    assert "pages 1–3" in beyond.json()["detail"]
    assert client.post(url, json=highlight_body(page=0)).status_code == 422


def test_a_highlight_needs_valid_rects_text_and_color(client: TestClient) -> None:
    url = f"/api/books/{add_book(client)['id']}/highlights"
    bad_bodies = [
        highlight_body(rects=[]),
        highlight_body(rects=[{**LINE_1, "w": 0}]),
        highlight_body(rects=[{**LINE_1, "x": -0.1}]),
        highlight_body(rects=[{**LINE_1, "x": 1.5}]),
        highlight_body(rects=[{"x": 0.1, "y": 0.1}]),
        highlight_body(text="   "),
        highlight_body(color="yellow"),
        highlight_body(color="#fff"),
    ]
    for body in bad_bodies:
        assert client.post(url, json=body).status_code == 422, body
    assert client.patch("/api/highlights/1", json={"color": "red"}).status_code == 422
