from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from read_with_me.app import create_app
from read_with_me.config import Config
from tests.clients import mac_client
from tests.pdf_fixtures import text_pdf


def add_book(client: TestClient, title: str = "Deep Learning") -> Any:
    pdf = text_pdf(["Page one text."], title=title)
    response = client.post("/api/books", files={"file": ("book.pdf", pdf, "application/pdf")})
    assert response.status_code == 201
    return response.json()


def new_chat(client: TestClient, book_id: int) -> Any:
    response = client.post(f"/api/books/{book_id}/chats")
    assert response.status_code == 201
    return response.json()


def test_new_chat_is_named_new_chat_with_the_default_model(client: TestClient) -> None:
    book = add_book(client)

    chat = new_chat(client, book["id"])

    assert chat["title"] == "New chat"
    assert chat["model"] == "sonnet"
    assert chat["book_id"] == book["id"]
    assert client.get(f"/api/books/{book['id']}/chats").json() == [chat]


def test_a_book_lists_only_its_own_chats_oldest_first(client: TestClient) -> None:
    first_book = add_book(client, "First")
    second_book = add_book(client, "Second")
    a = new_chat(client, first_book["id"])
    other = new_chat(client, second_book["id"])
    b = new_chat(client, first_book["id"])

    listed = client.get(f"/api/books/{first_book['id']}/chats").json()

    assert [chat["id"] for chat in listed] == [a["id"], b["id"]]
    assert [c["id"] for c in client.get(f"/api/books/{second_book['id']}/chats").json()] == [
        other["id"]
    ]


def test_chats_of_an_unknown_book_are_not_found(client: TestClient) -> None:
    assert client.get("/api/books/999/chats").status_code == 404
    assert client.post("/api/books/999/chats").status_code == 404


def test_renaming_a_chat_persists_across_a_restart(client: TestClient, config: Config) -> None:
    book = add_book(client)
    chat = new_chat(client, book["id"])

    response = client.patch(f"/api/chats/{chat['id']}", json={"title": "  Backprop questions  "})

    assert response.status_code == 200
    assert response.json()["title"] == "Backprop questions"
    assert response.json()["model"] == "sonnet"
    with mac_client(create_app(config)) as restarted:
        listed = restarted.get(f"/api/books/{book['id']}/chats").json()
    assert [c["title"] for c in listed] == ["Backprop questions"]


def test_blank_title_is_rejected(client: TestClient) -> None:
    chat = new_chat(client, add_book(client)["id"])

    for title in ("", "   ", None):
        response = client.patch(f"/api/chats/{chat['id']}", json={"title": title})
        assert response.status_code == 422, title

    assert client.get(f"/api/books/{chat['book_id']}/chats").json()[0]["title"] == "New chat"


def test_each_chat_keeps_its_own_model(client: TestClient, config: Config) -> None:
    book = add_book(client)
    opus = new_chat(client, book["id"])
    default = new_chat(client, book["id"])

    response = client.patch(f"/api/chats/{opus['id']}", json={"model": "opus"})

    assert response.status_code == 200
    assert response.json()["model"] == "opus"
    assert response.json()["title"] == "New chat"
    with mac_client(create_app(config)) as restarted:
        listed = restarted.get(f"/api/books/{book['id']}/chats").json()
    assert {c["id"]: c["model"] for c in listed} == {opus["id"]: "opus", default["id"]: "sonnet"}


def test_unknown_model_is_rejected(client: TestClient) -> None:
    chat = new_chat(client, add_book(client)["id"])

    response = client.patch(f"/api/chats/{chat['id']}", json={"model": "gpt-4"})

    assert response.status_code == 422
    assert client.get(f"/api/books/{chat['book_id']}/chats").json()[0]["model"] == "sonnet"


def test_new_chats_use_the_configured_default_model(tmp_path: Path) -> None:
    config = Config(data_dir=tmp_path / "data", default_model="haiku")
    with mac_client(create_app(config)) as client:
        chat = new_chat(client, add_book(client)["id"])

    assert chat["model"] == "haiku"


def test_deleted_chat_is_gone(client: TestClient) -> None:
    book = add_book(client)
    kept = new_chat(client, book["id"])
    doomed = new_chat(client, book["id"])

    response = client.delete(f"/api/chats/{doomed['id']}")

    assert response.status_code == 204
    assert [c["id"] for c in client.get(f"/api/books/{book['id']}/chats").json()] == [kept["id"]]
    assert client.delete(f"/api/chats/{doomed['id']}").status_code == 404
    assert client.patch(f"/api/chats/{doomed['id']}", json={"title": "x"}).status_code == 404


def test_active_chat_is_remembered_per_book_across_a_restart(
    client: TestClient, config: Config
) -> None:
    first_book = add_book(client, "First")
    second_book = add_book(client, "Second")
    new_chat(client, first_book["id"])
    first_active = new_chat(client, first_book["id"])
    second_active = new_chat(client, second_book["id"])
    assert first_book["active_chat_id"] is None

    for book, chat in ((first_book, first_active), (second_book, second_active)):
        response = client.patch(f"/api/books/{book['id']}", json={"active_chat_id": chat["id"]})
        assert response.status_code == 200
        assert response.json()["active_chat_id"] == chat["id"]

    with mac_client(create_app(config)) as restarted:
        assert restarted.get(f"/api/books/{first_book['id']}").json()["active_chat_id"] == (
            first_active["id"]
        )
        assert restarted.get(f"/api/books/{second_book['id']}").json()["active_chat_id"] == (
            second_active["id"]
        )


def test_setting_the_active_chat_leaves_the_last_page_alone(client: TestClient) -> None:
    book = add_book(client)
    chat = new_chat(client, book["id"])

    client.patch(f"/api/books/{book['id']}", json={"last_page": 1})
    response = client.patch(f"/api/books/{book['id']}", json={"active_chat_id": chat["id"]})

    assert response.json()["last_page"] == 1
    response = client.patch(f"/api/books/{book['id']}", json={"active_chat_id": None})
    assert response.status_code == 200
    assert response.json()["active_chat_id"] is None


def test_another_books_chat_cannot_be_made_active(client: TestClient) -> None:
    book = add_book(client, "Mine")
    foreign = new_chat(client, add_book(client, "Other")["id"])

    for chat_id in (foreign["id"], 999):
        response = client.patch(f"/api/books/{book['id']}", json={"active_chat_id": chat_id})
        assert response.status_code == 422, chat_id

    assert client.get(f"/api/books/{book['id']}").json()["active_chat_id"] is None


def test_deleting_the_active_chat_clears_it_from_the_book(client: TestClient) -> None:
    book = add_book(client)
    chat = new_chat(client, book["id"])
    client.patch(f"/api/books/{book['id']}", json={"active_chat_id": chat["id"]})

    client.delete(f"/api/chats/{chat['id']}")

    assert client.get(f"/api/books/{book['id']}").json()["active_chat_id"] is None


def test_deleting_a_book_deletes_its_chats(client: TestClient) -> None:
    doomed = add_book(client, "Doomed")
    kept = add_book(client, "Kept")
    doomed_chat = new_chat(client, doomed["id"])
    kept_chat = new_chat(client, kept["id"])

    assert client.delete(f"/api/books/{doomed['id']}").status_code == 204

    assert client.patch(f"/api/chats/{doomed_chat['id']}", json={"title": "x"}).status_code == 404
    assert client.delete(f"/api/chats/{doomed_chat['id']}").status_code == 404
    assert client.get(f"/api/books/{doomed['id']}/chats").status_code == 404
    assert [c["id"] for c in client.get(f"/api/books/{kept['id']}/chats").json()] == [
        kept_chat["id"]
    ]
