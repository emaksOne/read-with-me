import json

from typing import Any

from fastapi.testclient import TestClient

from read_with_me.provider import Done, ProviderError, TextDelta
from tests.chat_helpers import add_book, user_text
from tests.fake_provider import FakeProvider


def reply_json(provider: FakeProvider, translation: str, in_context: str | None) -> None:
    body = json.dumps({"translation": translation, "in_context": in_context})
    half = len(body) // 2
    provider.will_reply(TextDelta(body[:half]), TextDelta(body[half:]), Done())


def translate(
    client: TestClient, book_id: int, text: str, context: str = "", target: str = "uk"
) -> Any:
    return client.post(
        "/api/translate",
        json={"book_id": book_id, "text": text, "context": context, "target": target},
    )


def test_a_word_comes_back_with_its_translation_and_its_meaning_in_context(
    client: TestClient, provider: FakeProvider
) -> None:
    book = add_book(client)
    reply_json(provider, "банк", "берег")

    response = translate(client, book["id"], "bank", "We sat on the bank of the river.", "uk")

    assert response.status_code == 200
    assert response.json() == {"translation": "банк", "in_context": "берег"}
    asked = user_text(provider)
    assert "bank" in asked
    assert "We sat on the bank of the river." in asked
    assert "Ukrainian" in asked


def test_a_sentence_comes_back_with_its_translation_only(
    client: TestClient, provider: FakeProvider
) -> None:
    book = add_book(client)
    reply_json(provider, "Привіт, світе.", "should be ignored")

    response = translate(client, book["id"], "Hello there. How are you today?", "ignored", "uk")

    assert response.json() == {"translation": "Привіт, світе.", "in_context": None}
    assert "ignored" not in user_text(provider).replace("should be ignored", "")


def test_a_long_selection_without_punctuation_is_a_sentence(
    client: TestClient, provider: FakeProvider
) -> None:
    book = add_book(client)
    reply_json(provider, "x", None)

    response = translate(client, book["id"], "one two three four five six seven eight")

    assert response.json()["in_context"] is None


def test_an_unsupported_language_or_empty_text_is_rejected(
    client: TestClient, provider: FakeProvider
) -> None:
    book = add_book(client)

    assert translate(client, book["id"], "bank", target="de").status_code == 422
    assert translate(client, book["id"], "   ").status_code == 422
    assert provider.requests == []


def test_an_unknown_book_is_not_found(client: TestClient) -> None:
    assert translate(client, 999, "bank").status_code == 404


def test_provider_errors_keep_their_kind(client: TestClient, provider: FakeProvider) -> None:
    book = add_book(client)
    provider.will_reply(ProviderError("not_logged_in", "Log in."))
    provider.will_reply(ProviderError("usage_limit", "Limit.", "2030-01-01T00:00:00Z"))
    provider.will_reply(TextDelta("not json"), Done())
    provider.will_reply(RuntimeError("boom"))

    results = [translate(client, book["id"], "bank").json()["detail"] for _ in range(4)]

    assert [r["kind"] for r in results] == ["not_logged_in", "usage_limit", "other", "other"]
    assert results[1]["reset_at"] == "2030-01-01T00:00:00Z"
    assert all(r["message"] for r in results)


def test_translating_creates_no_chat_and_runs_without_tools(
    client: TestClient, provider: FakeProvider
) -> None:
    book = add_book(client)
    reply_json(provider, "банк", None)

    translate(client, book["id"], "bank")

    assert client.get(f"/api/books/{book['id']}/chats").json() == []
    request = provider.last_request
    assert request.allowed_tools == ()
    assert request.resume_session_id is None
