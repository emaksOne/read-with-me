from typing import Any

import pytest
from fastapi.testclient import TestClient

from read_with_me.app import create_app
from read_with_me.config import Config
from read_with_me.storage import Storage
from tests.clients import mac_client
from tests.fake_provider import FakeProvider
from tests.pdf_fixtures import contents_page, contents_page_without_page_numbers, text_pdf


def upload(client: TestClient, pages: list[str]) -> Any:
    pdf = text_pdf(pages, title="Book")
    response = client.post("/api/books", files={"file": ("book.pdf", pdf, "application/pdf")})
    assert response.status_code == 201, response.text
    return response.json()


def bookmarks(client: TestClient, book_id: int) -> Any:
    response = client.get(f"/api/books/{book_id}/bookmarks")
    assert response.status_code == 200
    return response.json()


def test_adding_a_book_with_a_contents_page_bookmarks_it(client: TestClient) -> None:
    book = upload(client, ["Title page", contents_page(), "Chapter one text"])

    [bookmark] = bookmarks(client, book["id"])

    assert bookmark["label"] == "table-content | page 2"
    assert bookmark["default"] is True


def test_a_book_without_a_contents_page_is_added_with_no_bookmark(client: TestClient) -> None:
    book = upload(client, ["Title page", "Chapter one text", "More text"])

    assert bookmarks(client, book["id"]) == []


def test_a_contents_heading_without_entries_is_not_a_contents_page(client: TestClient) -> None:
    book = upload(client, ["Contents", "Chapter one text"])

    assert bookmarks(client, book["id"]) == []


def test_a_scanned_book_is_added_with_no_bookmark(client: TestClient) -> None:
    from tests.pdf_fixtures import image_only_pdf

    response = client.post(
        "/api/books", files={"file": ("scan.pdf", image_only_pdf(3), "application/pdf")}
    )

    assert response.status_code == 201
    assert bookmarks(client, response.json()["id"]) == []


def test_the_first_contents_page_wins_and_the_heading_may_be_spelled_out(
    client: TestClient,
) -> None:
    pages = ["Cover", "Text", contents_page("TABLE OF CONTENTS"), contents_page(), "Text"]

    book = upload(client, pages)

    assert [b["label"] for b in bookmarks(client, book["id"])] == ["table-content | page 3"]


def test_a_contents_heading_deep_in_the_book_is_ignored(client: TestClient) -> None:
    pages = [f"Text of page {n}" for n in range(1, 31)]
    pages[24] = contents_page()  # page 25 of 30: outside the first 20 pages

    book = upload(client, pages)

    assert bookmarks(client, book["id"]) == []


def test_the_scanned_range_grows_to_a_tenth_of_a_long_book(client: TestClient) -> None:
    pages = [f"Text of page {n}" for n in range(1, 301)]
    pages[24] = contents_page()  # page 25 of 300: inside the first 30 pages

    book = upload(client, pages)

    assert [b["label"] for b in bookmarks(client, book["id"])] == ["table-content | page 25"]


def test_the_default_bookmark_cannot_be_renamed_or_deleted(client: TestClient) -> None:
    book = upload(client, ["Title", contents_page(), "Text"])
    [default] = bookmarks(client, book["id"])

    renamed = client.patch(f"/api/bookmarks/{default['id']}", json={"name": "mine"})
    deleted = client.delete(f"/api/bookmarks/{default['id']}")

    assert renamed.status_code == 409
    assert deleted.status_code == 409
    assert bookmarks(client, book["id"]) == [default]


def test_a_user_bookmark_on_the_contents_page_is_refused(client: TestClient) -> None:
    book = upload(client, ["Title", contents_page(), "Text"])

    response = client.post(f"/api/books/{book['id']}/bookmarks", json={"page": 2})

    assert response.status_code == 409


def test_user_bookmark_numbering_ignores_the_default_bookmark(client: TestClient) -> None:
    book = upload(client, ["Title", contents_page(), "Text"])

    response = client.post(f"/api/books/{book['id']}/bookmarks", json={"page": 3})

    assert response.json()["label"] == "bookmark 1 | page 3"
    assert response.json()["default"] is False


def test_the_default_bookmark_persists_across_restart_and_goes_with_its_book(
    client: TestClient, config: Config
) -> None:
    book = upload(client, ["Title", contents_page(), "Text"])
    [default] = bookmarks(client, book["id"])

    with mac_client(create_app(config, provider=FakeProvider())) as restarted:
        assert bookmarks(restarted, book["id"]) == [default]
        assert restarted.delete(f"/api/books/{book['id']}").status_code == 204
        assert restarted.get(f"/api/books/{book['id']}/bookmarks").status_code == 404


def test_a_failure_creating_the_bookmark_does_not_fail_the_upload(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("disk on fire")

    monkeypatch.setattr(Storage, "add_bookmark", broken)

    book = upload(client, ["Title", contents_page(), "Text"])

    monkeypatch.undo()
    assert bookmarks(client, book["id"]) == []


def test_a_contents_page_of_numbered_sections_without_page_numbers_is_found(
    client: TestClient,
) -> None:
    book = upload(client, ["Cover", "Copyright", contents_page_without_page_numbers(), "Text"])

    assert [b["label"] for b in bookmarks(client, book["id"])] == ["table-content | page 3"]


def test_a_heading_followed_by_plain_prose_is_not_a_contents_page(client: TestClient) -> None:
    prose = "Contents\nThis chapter covers many things\nand then some others\nuntil the end"

    book = upload(client, ["Cover", prose, "Text"])

    assert bookmarks(client, book["id"]) == []
