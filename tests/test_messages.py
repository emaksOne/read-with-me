import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from read_with_me.app import create_app
from read_with_me.config import Config
from read_with_me.provider import Done, ProviderError, SessionStarted, TextDelta, TextPart
from tests.fake_provider import FakeProvider
from tests.pdf_fixtures import text_pdf


def add_book(client: TestClient, title: str = "Deep Learning", pages: int = 3) -> Any:
    pdf = text_pdf([f"Text of page {n}." for n in range(1, pages + 1)], title=title)
    response = client.post("/api/books", files={"file": ("book.pdf", pdf, "application/pdf")})
    assert response.status_code == 201
    return response.json()


def new_chat(client: TestClient, book_id: int) -> Any:
    response = client.post(f"/api/books/{book_id}/chats")
    assert response.status_code == 201
    return response.json()


def ask(
    client: TestClient,
    chat_id: int,
    content: str = "What is a gradient?",
    current_page: int = 1,
    current_page_text: str = "Text of page 1.",
) -> list[tuple[str, Any]]:
    """Sends a message and returns the reply's SSE events as (event, data) pairs."""
    with client.stream(
        "POST",
        f"/api/chats/{chat_id}/messages",
        json={
            "content": content,
            "current_page": current_page,
            "current_page_text": current_page_text,
        },
    ) as response:
        assert response.status_code == 200, response.read()
        assert response.headers["content-type"].startswith("text/event-stream")
        return parse_sse(response.read().decode())


def parse_sse(body: str) -> list[tuple[str, Any]]:
    events = []
    for block in body.split("\n\n"):
        if not block.strip():
            continue
        fields = dict(line.split(": ", 1) for line in block.splitlines())
        events.append((fields["event"], json.loads(fields["data"])))
    return events


def test_the_reply_streams_as_text_events_and_ends_with_done(
    client: TestClient, provider: FakeProvider
) -> None:
    chat = new_chat(client, add_book(client)["id"])
    provider.will_reply(TextDelta("A gradient "), TextDelta("is a vector."), Done())

    events = ask(client, chat["id"])

    assert events == [
        ("text", {"text": "A gradient "}),
        ("text", {"text": "is a vector."}),
        ("done", {}),
    ]


def history(client: TestClient, chat_id: int) -> list[tuple[str, str, str]]:
    response = client.get(f"/api/chats/{chat_id}/messages")
    assert response.status_code == 200
    return [(m["role"], m["content"], m["status"]) for m in response.json()]


def test_both_messages_persist_across_a_restart(
    client: TestClient, provider: FakeProvider, config: Config
) -> None:
    chat = new_chat(client, add_book(client)["id"])
    provider.will_reply(TextDelta("A gradient "), TextDelta("is a vector."), Done())

    ask(client, chat["id"], "What is a gradient?")

    with TestClient(create_app(config, provider=FakeProvider())) as restarted:
        assert history(restarted, chat["id"]) == [
            ("user", "What is a gradient?", "complete"),
            ("assistant", "A gradient is a vector.", "complete"),
        ]


def test_a_new_chat_has_no_messages_and_an_unknown_chat_is_not_found(
    client: TestClient,
) -> None:
    chat = new_chat(client, add_book(client)["id"])

    assert history(client, chat["id"]) == []
    assert client.get("/api/chats/999/messages").status_code == 404


def chat_title(client: TestClient, chat: Any) -> str:
    chats = client.get(f"/api/books/{chat['book_id']}/chats").json()
    title: str = next(c["title"] for c in chats if c["id"] == chat["id"])
    return title


def test_the_first_message_names_a_new_chat(client: TestClient) -> None:
    chat = new_chat(client, add_book(client)["id"])

    ask(client, chat["id"], "  What does\nequation 3.2 mean?  ")
    ask(client, chat["id"], "And equation 3.3?")

    assert chat_title(client, chat) == "What does equation 3.2 mean?"


def test_a_long_first_message_is_cut_to_about_40_characters(client: TestClient) -> None:
    chat = new_chat(client, add_book(client)["id"])

    ask(client, chat["id"], "How does the backpropagation algorithm compute gradients for each layer?")

    assert chat_title(client, chat) == "How does the backpropagation algorithm…"


def test_a_renamed_chat_keeps_its_name(client: TestClient) -> None:
    chat = new_chat(client, add_book(client)["id"])
    client.patch(f"/api/chats/{chat['id']}", json={"title": "Chapter 3"})

    ask(client, chat["id"], "What is a gradient?")

    assert chat_title(client, chat) == "Chapter 3"


def user_text(provider: FakeProvider) -> str:
    request = provider.last_request
    return "\n".join(part.text for part in request.user_content if isinstance(part, TextPart))


def test_the_assistant_is_told_the_book_page_question_and_model(
    client: TestClient, provider: FakeProvider, config: Config
) -> None:
    book = add_book(client, title="Pattern Recognition", pages=5)
    chat = new_chat(client, book["id"])
    client.patch(f"/api/chats/{chat['id']}", json={"model": "opus"})

    ask(
        client,
        chat["id"],
        "Why is the prior Gaussian?",
        current_page=4,
        current_page_text="Bayesian curve fitting assumes a Gaussian prior.",
    )

    request = provider.last_request
    assert "Pattern Recognition" in request.system_prompt
    assert "page 4" in user_text(provider)
    assert "Bayesian curve fitting assumes a Gaussian prior." in user_text(provider)
    assert "Why is the prior Gaussian?" in user_text(provider)
    assert request.model == "opus"
    book_folder = (config.data_dir / "books" / str(book["id"])).resolve()
    assert request.working_directory == book_folder
    assert (book_folder / "book.pdf").is_file()
    assert "book.txt" in request.system_prompt
    assert "page number" in request.system_prompt
    assert request.resume_session_id is None


def test_with_web_search_on_the_assistant_may_read_the_book_and_the_web(
    client: TestClient, provider: FakeProvider
) -> None:
    ask(client, new_chat(client, add_book(client)["id"])["id"])

    assert sorted(provider.last_request.allowed_tools) == [
        "Glob", "Grep", "Read", "WebFetch", "WebSearch"
    ]


def test_with_web_search_off_the_assistant_may_only_read_the_book(tmp_path: Path) -> None:
    provider = FakeProvider()
    config = Config(data_dir=tmp_path / "data", web_search=False)
    with TestClient(create_app(config, provider=provider)) as client:
        ask(client, new_chat(client, add_book(client)["id"])["id"])

    assert sorted(provider.last_request.allowed_tools) == ["Glob", "Grep", "Read"]


def test_the_session_id_is_streamed_and_the_next_message_resumes_it(
    client: TestClient, provider: FakeProvider
) -> None:
    chat = new_chat(client, add_book(client)["id"])
    provider.will_reply(SessionStarted("session-1"), TextDelta("Hi."), Done())

    events = ask(client, chat["id"], "Hello")
    ask(client, chat["id"], "A follow-up")

    assert ("session", {"session_id": "session-1"}) in events
    assert provider.requests[0].resume_session_id is None
    assert provider.requests[1].resume_session_id == "session-1"


def test_a_provider_error_is_streamed_and_kept_with_the_partial_reply(
    client: TestClient, provider: FakeProvider
) -> None:
    chat = new_chat(client, add_book(client)["id"])
    provider.will_reply(
        TextDelta("Partial"),
        ProviderError("usage_limit", "Usage limit reached.", "2026-12-13T18:00:00+00:00"),
    )

    events = ask(client, chat["id"], "What is a gradient?")

    assert events[-1] == (
        "error",
        {
            "kind": "usage_limit",
            "message": "Usage limit reached.",
            "reset_at": "2026-12-13T18:00:00+00:00",
        },
    )
    messages = client.get(f"/api/chats/{chat['id']}/messages").json()
    assert [(m["role"], m["content"], m["status"], m["error_kind"]) for m in messages] == [
        ("user", "What is a gradient?", "complete", None),
        ("assistant", "Partial", "error", "usage_limit"),
    ]


def test_a_reply_that_ends_without_done_is_an_error(
    client: TestClient, provider: FakeProvider
) -> None:
    chat = new_chat(client, add_book(client)["id"])
    provider.will_reply(TextDelta("Cut off"))

    events = ask(client, chat["id"])

    assert events[-1][0] == "error"
    assert events[-1][1]["kind"] == "other"
    assert history(client, chat["id"])[-1] == ("assistant", "Cut off", "error")


def test_messages_to_an_unknown_chat_or_page_or_blank_are_refused(
    client: TestClient, provider: FakeProvider
) -> None:
    chat = new_chat(client, add_book(client, pages=3)["id"])
    valid = {"content": "Hi", "current_page": 1, "current_page_text": ""}

    assert client.post("/api/chats/999/messages", json=valid).status_code == 404
    for change in ({"current_page": 4}, {"current_page": 0}, {"content": "   "}):
        response = client.post(f"/api/chats/{chat['id']}/messages", json=valid | change)
        assert response.status_code == 422, change

    assert provider.requests == []
    assert history(client, chat["id"]) == []
    assert chat_title(client, chat) == "New chat"
