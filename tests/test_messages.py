from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from read_with_me.app import create_app
from read_with_me.config import Config
from read_with_me.provider import Done, ProviderError, SessionStarted, TextDelta
from tests.chat_helpers import add_book, ask, history, history_with_errors, new_chat, user_text
from tests.clients import mac_client
from tests.fake_provider import FakeProvider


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


def test_both_messages_persist_across_a_restart(
    client: TestClient, provider: FakeProvider, config: Config
) -> None:
    chat = new_chat(client, add_book(client)["id"])
    provider.will_reply(TextDelta("A gradient "), TextDelta("is a vector."), Done())

    ask(client, chat["id"], "What is a gradient?")

    with mac_client(create_app(config, provider=FakeProvider())) as restarted:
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
    with mac_client(create_app(config, provider=provider)) as client:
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
    assert history_with_errors(client, chat["id"]) == [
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


def test_a_failed_reply_and_its_kind_show_when_history_reloads_and_the_question_can_be_resent(
    client: TestClient, provider: FakeProvider, config: Config
) -> None:
    chat = new_chat(client, add_book(client)["id"])
    provider.will_reply(ProviderError("not_logged_in", "Run `claude` and log in."))

    failed = ask(client, chat["id"], "What is a gradient?")
    ask(client, chat["id"], "What is a gradient?")  # the reader resends it

    assert failed == [
        ("error", {"kind": "not_logged_in", "message": "Run `claude` and log in.", "reset_at": None})
    ]
    with mac_client(create_app(config, provider=FakeProvider())) as restarted:
        reloaded = history_with_errors(restarted, chat["id"])
    assert reloaded == [
        ("user", "What is a gradient?", "complete", None),
        ("assistant", "", "error", "not_logged_in"),
        ("user", "What is a gradient?", "complete", None),
        ("assistant", "OK.", "complete", None),
    ]


def test_a_provider_that_crashes_is_an_inline_error_and_the_app_keeps_working(
    client: TestClient, provider: FakeProvider
) -> None:
    chat = new_chat(client, add_book(client)["id"])
    provider.will_reply(TextDelta("Partial"), RuntimeError("the CLI went away"))

    events = ask(client, chat["id"])

    assert events[-1][0] == "error"
    assert events[-1][1]["kind"] == "other"
    assert "the CLI went away" not in events[-1][1]["message"]
    assert history(client, chat["id"])[-1] == ("assistant", "Partial", "error")
    assert client.get("/api/status").json()["replying"] is False
    assert ask(client, chat["id"])[-1] == ("done", {})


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
