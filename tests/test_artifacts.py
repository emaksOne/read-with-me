from typing import Any

from fastapi.testclient import TestClient

from read_with_me.app import create_app
from read_with_me.config import Config
from read_with_me.provider import Done, ProviderError, SessionNotFound, SessionStarted, TextDelta
from tests.chat_helpers import add_book, ask, history, new_chat, user_text
from tests.clients import mac_client
from tests.fake_provider import FakeProvider


def add_text(client: TestClient, chat_id: int, text: str, page: int = 1) -> Any:
    response = client.post(f"/api/chats/{chat_id}/artifacts", json={"text": text, "page": page})
    assert response.status_code == 201, response.text
    return response.json()


def pending(client: TestClient, chat_id: int) -> list[tuple[str, int]]:
    response = client.get(f"/api/chats/{chat_id}/artifacts", params={"pending": "true"})
    assert response.status_code == 200
    return [(a["text"], a["page"]) for a in response.json()]


def test_pending_text_artifacts_are_kept_per_chat_across_a_restart(
    client: TestClient, config: Config
) -> None:
    book = add_book(client)
    chat = new_chat(client, book["id"])
    other = new_chat(client, book["id"])

    created = add_text(client, chat["id"], "A gradient is a vector.", page=2)
    add_text(client, chat["id"], "Backprop applies the chain rule.", page=3)
    add_text(client, other["id"], "Elsewhere.", page=1)

    assert created["kind"] == "text"
    assert created["page"] == 2
    assert created["message_id"] is None
    with mac_client(create_app(config, provider=FakeProvider())) as restarted:
        assert pending(restarted, chat["id"]) == [
            ("A gradient is a vector.", 2),
            ("Backprop applies the chain rule.", 3),
        ]
        assert pending(restarted, other["id"]) == [("Elsewhere.", 1)]


def test_a_pending_artifact_can_be_removed(client: TestClient) -> None:
    chat = new_chat(client, add_book(client)["id"])
    doomed = add_text(client, chat["id"], "Added by mistake.")
    add_text(client, chat["id"], "Keep me.")

    assert client.delete(f"/api/artifacts/{doomed['id']}").status_code == 204

    assert pending(client, chat["id"]) == [("Keep me.", 1)]
    assert client.delete(f"/api/artifacts/{doomed['id']}").status_code == 404


def test_an_artifact_needs_text_a_page_of_the_book_and_a_chat(client: TestClient) -> None:
    chat = new_chat(client, add_book(client, pages=3)["id"])
    url = f"/api/chats/{chat['id']}/artifacts"

    assert client.post(url, json={"text": "   ", "page": 1}).status_code == 422
    beyond = client.post(url, json={"text": "Hi", "page": 4})
    assert beyond.status_code == 422
    assert "pages 1–3" in beyond.json()["detail"]
    assert client.post("/api/chats/999/artifacts", json={"text": "Hi", "page": 1}).status_code == 404
    assert client.get("/api/chats/999/artifacts").status_code == 404


def message_artifacts(client: TestClient, chat_id: int) -> list[list[tuple[str, int]]]:
    """Each message's artifacts as (text, page), in order."""
    response = client.get(f"/api/chats/{chat_id}/messages")
    assert response.status_code == 200
    return [[(a["text"], a["page"]) for a in m["artifacts"]] for m in response.json()]


def test_sending_attaches_the_chats_pending_artifacts_to_the_message(client: TestClient) -> None:
    book = add_book(client)
    chat = new_chat(client, book["id"])
    other = new_chat(client, book["id"])
    first = add_text(client, chat["id"], "A gradient is a vector.", page=2)
    add_text(client, chat["id"], "Backprop applies the chain rule.", page=3)
    add_text(client, other["id"], "Not sent.", page=1)

    ask(client, chat["id"], "How are these related?")
    ask(client, chat["id"], "And then?")

    assert message_artifacts(client, chat["id"]) == [
        [("A gradient is a vector.", 2), ("Backprop applies the chain rule.", 3)],
        [],
        [],
        [],
    ]
    assert pending(client, chat["id"]) == []
    assert pending(client, other["id"]) == [("Not sent.", 1)]
    assert client.delete(f"/api/artifacts/{first['id']}").status_code == 409
    assert message_artifacts(client, chat["id"])[0][0] == ("A gradient is a vector.", 2)


def test_the_prompt_quotes_each_artifact_with_its_page_before_the_question(
    client: TestClient, provider: FakeProvider
) -> None:
    chat = new_chat(client, add_book(client)["id"])
    add_text(client, chat["id"], "A gradient is a vector.", page=2)
    add_text(client, chat["id"], "Backprop applies\nthe chain rule.", page=3)

    ask(client, chat["id"], "How are these related?")

    prompt = user_text(provider)
    assert '<quote page="2">\nA gradient is a vector.\n</quote>' in prompt
    assert '<quote page="3">\nBackprop applies\nthe chain rule.\n</quote>' in prompt
    assert prompt.index('<quote page="3">') < prompt.index("How are these related?")
    assert prompt.index('<quote page="2">') < prompt.index('<quote page="3">')

    ask(client, chat["id"], "And then?")

    assert "<quote" not in user_text(provider)


def test_artifacts_can_be_sent_without_a_question(
    client: TestClient, provider: FakeProvider
) -> None:
    chat = new_chat(client, add_book(client)["id"])
    add_text(client, chat["id"], "Backprop applies the chain rule.", page=3)

    ask(client, chat["id"], "   ")

    assert message_artifacts(client, chat["id"])[0] == [("Backprop applies the chain rule.", 3)]
    assert '<quote page="3">' in user_text(provider)
    chats = client.get(f"/api/books/{chat['book_id']}/chats").json()
    assert chats[0]["title"] == "Backprop applies the chain rule."


def test_an_empty_message_without_artifacts_is_refused(
    client: TestClient, provider: FakeProvider
) -> None:
    chat = new_chat(client, add_book(client)["id"])

    response = client.post(
        f"/api/chats/{chat['id']}/messages", json={"content": "  ", "current_page": 1}
    )

    assert response.status_code == 422
    assert client.get(f"/api/chats/{chat['id']}/messages").json() == []
    assert provider.requests == []


def test_a_failed_message_keeps_its_artifacts(client: TestClient, provider: FakeProvider) -> None:
    chat = new_chat(client, add_book(client)["id"])
    add_text(client, chat["id"], "A gradient is a vector.", page=2)
    provider.will_reply(ProviderError("other", "Boom."))

    ask(client, chat["id"], "Explain")

    assert history(client, chat["id"])[1][2] == "error"
    assert message_artifacts(client, chat["id"])[0] == [("A gradient is a vector.", 2)]


def test_a_refused_send_leaves_the_artifacts_pending(client: TestClient) -> None:
    chat = new_chat(client, add_book(client, pages=3)["id"])
    add_text(client, chat["id"], "A gradient is a vector.", page=2)

    response = client.post(
        f"/api/chats/{chat['id']}/messages", json={"content": "Explain", "current_page": 9}
    )

    assert response.status_code == 422
    assert pending(client, chat["id"]) == [("A gradient is a vector.", 2)]


def test_deleting_a_book_deletes_its_artifacts(client: TestClient) -> None:
    doomed = add_book(client, title="Doomed")
    chat = new_chat(client, doomed["id"])
    sent = add_text(client, chat["id"], "Sent.")
    ask(client, chat["id"], "Explain")
    unsent = add_text(client, chat["id"], "Pending.")
    kept_chat = new_chat(client, add_book(client, title="Kept")["id"])
    add_text(client, kept_chat["id"], "Still here.")

    assert client.delete(f"/api/books/{doomed['id']}").status_code == 204

    assert client.delete(f"/api/artifacts/{sent['id']}").status_code == 404
    assert client.delete(f"/api/artifacts/{unsent['id']}").status_code == 404
    assert pending(client, kept_chat["id"]) == [("Still here.", 1)]


def test_a_recovery_transcript_keeps_earlier_artifacts_and_requotes_the_new_ones(
    client: TestClient, provider: FakeProvider
) -> None:
    chat = new_chat(client, add_book(client)["id"])
    add_text(client, chat["id"], "A gradient is a vector.", page=2)
    provider.will_reply(SessionStarted("session-1"), TextDelta("It is."), Done())
    ask(client, chat["id"], "")
    add_text(client, chat["id"], "Backprop applies the chain rule.", page=3)
    provider.will_reply(SessionNotFound())

    ask(client, chat["id"], "And this?")

    retry = user_text(provider)
    assert "A gradient is a vector." in retry
    assert "p. 2" in retry
    assert retry.index("A gradient is a vector.") < retry.index("It is.")
    assert '<quote page="3">\nBackprop applies the chain rule.\n</quote>' in retry
