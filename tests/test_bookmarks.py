from typing import Any

from fastapi.testclient import TestClient

from read_with_me.app import create_app
from read_with_me.config import Config
from tests.chat_helpers import add_book
from tests.clients import mac_client
from tests.fake_provider import FakeProvider


def add_bookmark(client: TestClient, book_id: int, page: int, **body: Any) -> Any:
    response = client.post(f"/api/books/{book_id}/bookmarks", json={"page": page, **body})
    assert response.status_code == 201, response.text
    return response.json()


def list_bookmarks(client: TestClient, book_id: int) -> Any:
    response = client.get(f"/api/books/{book_id}/bookmarks")
    assert response.status_code == 200
    return response.json()


def test_the_first_bookmark_is_named_bookmark_1_after_its_page(client: TestClient) -> None:
    book = add_book(client, pages=3)

    created = add_bookmark(client, book["id"], 2)

    assert created["book_id"] == book["id"]
    assert created["page"] == 2
    assert created["name"] == "bookmark 1"
    assert created["label"] == "bookmark 1 | page 2"


def test_default_numbers_count_up_per_book(client: TestClient) -> None:
    first = add_book(client, "First", pages=3)
    second = add_book(client, "Second", pages=3)

    names = [add_bookmark(client, first["id"], page)["name"] for page in (3, 1, 2)]
    other = add_bookmark(client, second["id"], 1)

    assert names == ["bookmark 1", "bookmark 2", "bookmark 3"]
    assert other["name"] == "bookmark 1"


def test_numbering_continues_from_the_highest_even_after_deletes(client: TestClient) -> None:
    book = add_book(client, pages=5)
    one = add_bookmark(client, book["id"], 1)
    two = add_bookmark(client, book["id"], 2)
    three = add_bookmark(client, book["id"], 3)

    client.delete(f"/api/bookmarks/{one['id']}")
    assert add_bookmark(client, book["id"], 4)["name"] == "bookmark 4"

    client.delete(f"/api/bookmarks/{three['id']}")
    client.delete(f"/api/bookmarks/{two['id']}")
    # bookmark 4 is still the highest.
    assert add_bookmark(client, book["id"], 5)["name"] == "bookmark 5"


def test_a_deleted_highest_number_is_reused(client: TestClient) -> None:
    book = add_book(client, pages=3)
    add_bookmark(client, book["id"], 1)
    highest = add_bookmark(client, book["id"], 2)
    client.delete(f"/api/bookmarks/{highest['id']}")

    assert add_bookmark(client, book["id"], 3)["name"] == "bookmark 2"


def test_custom_names_do_not_count_for_numbering(client: TestClient) -> None:
    book = add_book(client, pages=4)
    add_bookmark(client, book["id"], 1, name="Chapter 9")
    add_bookmark(client, book["id"], 2, name="bookmark 7 revisited")

    assert add_bookmark(client, book["id"], 3)["name"] == "bookmark 1"


def test_a_second_bookmark_on_a_page_is_refused_and_the_first_kept(client: TestClient) -> None:
    book = add_book(client)
    first = add_bookmark(client, book["id"], 1)

    response = client.post(f"/api/books/{book['id']}/bookmarks", json={"page": 1})

    assert response.status_code == 409
    assert list_bookmarks(client, book["id"]) == [first]


def test_two_books_can_each_bookmark_the_same_page(client: TestClient) -> None:
    first = add_book(client, "First")
    second = add_book(client, "Second")

    add_bookmark(client, first["id"], 1)
    add_bookmark(client, second["id"], 1)


def test_a_bookmark_needs_a_page_of_the_book(client: TestClient) -> None:
    book = add_book(client, pages=3)
    url = f"/api/books/{book['id']}/bookmarks"

    beyond = client.post(url, json={"page": 4})
    assert beyond.status_code == 422
    assert "pages 1–3" in beyond.json()["detail"]
    assert client.post(url, json={"page": 0}).status_code == 422
    assert list_bookmarks(client, book["id"]) == []


def test_a_missing_book_has_no_bookmarks_to_add_or_list(client: TestClient) -> None:
    assert client.post("/api/books/999/bookmarks", json={"page": 1}).status_code == 404
    assert client.get("/api/books/999/bookmarks").status_code == 404


def test_bookmarks_are_listed_by_page_and_only_for_their_book(client: TestClient) -> None:
    first = add_book(client, "First", pages=3)
    second = add_book(client, "Second", pages=3)
    late = add_bookmark(client, first["id"], 3)
    early = add_bookmark(client, first["id"], 1)
    other = add_bookmark(client, second["id"], 2)

    assert list_bookmarks(client, first["id"]) == [early, late]
    assert list_bookmarks(client, second["id"]) == [other]


def test_renaming_changes_the_name_and_keeps_the_page_suffix(client: TestClient) -> None:
    book = add_book(client, pages=3)
    created = add_bookmark(client, book["id"], 3)

    response = client.patch(f"/api/bookmarks/{created['id']}", json={"name": "  Key proof  "})

    assert response.status_code == 200
    assert response.json() == {**created, "name": "Key proof", "label": "Key proof | page 3"}
    assert list_bookmarks(client, book["id"]) == [response.json()]


def test_a_name_may_be_given_on_creation(client: TestClient) -> None:
    book = add_book(client)

    created = add_bookmark(client, book["id"], 1, name=" Intro ")

    assert created["label"] == "Intro | page 1"


def test_names_of_60_characters_are_kept_and_longer_ones_refused(client: TestClient) -> None:
    book = add_book(client, pages=2)
    created = add_bookmark(client, book["id"], 1)
    url = f"/api/bookmarks/{created['id']}"

    assert client.patch(url, json={"name": "x" * 60}).status_code == 200
    assert client.patch(url, json={"name": "y" * 61}).status_code == 422
    assert client.post(f"/api/books/{book['id']}/bookmarks", json={"page": 2, "name": "z" * 61}).status_code == 422
    assert list_bookmarks(client, book["id"])[0]["name"] == "x" * 60


def test_an_empty_name_is_refused_and_the_bookmark_unchanged(client: TestClient) -> None:
    book = add_book(client)
    created = add_bookmark(client, book["id"], 1)

    for name in ("", "   "):
        assert client.patch(f"/api/bookmarks/{created['id']}", json={"name": name}).status_code == 422
    assert client.patch(f"/api/bookmarks/{created['id']}", json={}).status_code == 422
    assert list_bookmarks(client, book["id"]) == [created]


def test_a_bookmark_can_be_removed_and_its_page_marked_again(client: TestClient) -> None:
    book = add_book(client)
    doomed = add_bookmark(client, book["id"], 1)

    assert client.delete(f"/api/bookmarks/{doomed['id']}").status_code == 204

    assert list_bookmarks(client, book["id"]) == []
    add_bookmark(client, book["id"], 1)


def test_renaming_or_removing_a_missing_bookmark_is_404(client: TestClient) -> None:
    book = add_book(client)
    gone = add_bookmark(client, book["id"], 1)
    client.delete(f"/api/bookmarks/{gone['id']}")

    assert client.patch(f"/api/bookmarks/{gone['id']}", json={"name": "x"}).status_code == 404
    assert client.delete(f"/api/bookmarks/{gone['id']}").status_code == 404
    assert client.patch("/api/bookmarks/999", json={"name": "x"}).status_code == 404
    assert client.delete("/api/bookmarks/999").status_code == 404


def test_bookmarks_survive_a_restart(client: TestClient, config: Config) -> None:
    book = add_book(client, pages=3)
    first = add_bookmark(client, book["id"], 1)
    second = add_bookmark(client, book["id"], 3, name="Renamed")

    with mac_client(create_app(config, provider=FakeProvider())) as restarted:
        assert list_bookmarks(restarted, book["id"]) == [first, second]


def test_deleting_a_book_removes_its_bookmarks(client: TestClient) -> None:
    book = add_book(client)
    other = add_book(client, "Other")
    doomed = add_bookmark(client, book["id"], 1)
    kept = add_bookmark(client, other["id"], 1)

    assert client.delete(f"/api/books/{book['id']}").status_code == 204

    assert client.patch(f"/api/bookmarks/{doomed['id']}", json={"name": "x"}).status_code == 404
    assert client.get(f"/api/books/{book['id']}/bookmarks").status_code == 404
    assert list_bookmarks(client, other["id"]) == [kept]
