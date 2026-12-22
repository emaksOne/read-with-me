"""Quick question threads: side conversations that branch off a chat."""

from typing import Any

from fastapi.testclient import TestClient

from read_with_me.provider import Done, ProviderError, SessionNotFound, SessionStarted, TextDelta
from tests.chat_helpers import add_book, ask, history, new_chat, parse_sse, user_text
from tests.fake_provider import FakeProvider, Pause
from tests.test_replies import QUESTION, replying, sse_events


def start_thread(
    client: TestClient,
    chat_id: int,
    content: str = "Why?",
    quote: str | None = "A gradient is a vector.",
) -> list[tuple[str, Any]]:
    """Starts a thread off the chat and returns the reply's SSE events."""
    with client.stream(
        "POST",
        f"/api/chats/{chat_id}/threads",
        json={
            "content": content,
            "quote": quote,
            "current_page": 1,
            "current_page_text": "Text of page 1.",
        },
    ) as response:
        assert response.status_code == 200, response.read()
        return parse_sse(response.read().decode())


def thread_id(events: list[tuple[str, Any]]) -> int:
    name, data = events[0]
    assert name == "thread"
    return int(data["id"])


def chat_with_reply(client: TestClient, provider: FakeProvider) -> Any:
    chat = new_chat(client, add_book(client)["id"])
    provider.will_reply(SessionStarted("main-1"), TextDelta("A gradient is a vector."), Done())
    ask(client, chat["id"], "What is a gradient?")
    return chat


def test_a_thread_forks_the_parents_session_and_then_resumes_its_own(
    client: TestClient, provider: FakeProvider
) -> None:
    chat = chat_with_reply(client, provider)
    provider.will_reply(SessionStarted("thread-1"), TextDelta("Because."), Done())

    events = start_thread(client, chat["id"], "Why a vector?")

    thread = thread_id(events)
    assert events[1:] == [
        ("session", {"session_id": "thread-1"}),
        ("text", {"text": "Because."}),
        ("done", {}),
    ]
    first = provider.last_request
    assert first.resume_session_id == "main-1"
    assert first.fork_session is True

    ask(client, thread, "And then?")

    assert provider.last_request.resume_session_id == "thread-1"
    assert provider.last_request.fork_session is False
    assert history(client, thread) == [
        ("user", "Why a vector?", "complete"),
        ("assistant", "Because.", "complete"),
        ("user", "And then?", "complete"),
        ("assistant", "OK.", "complete"),
    ]


def test_the_parent_chat_is_unchanged_by_a_thread(
    client: TestClient, provider: FakeProvider
) -> None:
    chat = chat_with_reply(client, provider)
    provider.will_reply(SessionStarted("thread-1"), TextDelta("Because."), Done())
    start_thread(client, chat["id"])

    ask(client, chat["id"], "Next question")

    assert provider.last_request.resume_session_id == "main-1"
    assert provider.last_request.fork_session is False
    assert history(client, chat["id"]) == [
        ("user", "What is a gradient?", "complete"),
        ("assistant", "A gradient is a vector.", "complete"),
        ("user", "Next question", "complete"),
        ("assistant", "OK.", "complete"),
    ]


def test_threads_are_listed_under_their_chat_newest_first_and_not_as_tabs(
    client: TestClient, provider: FakeProvider
) -> None:
    chat = chat_with_reply(client, provider)
    other = new_chat(client, chat["book_id"])
    first = thread_id(start_thread(client, chat["id"], "Why is a gradient a vector at all?"))
    second = thread_id(start_thread(client, chat["id"], "", quote="Backprop\napplies it."))

    threads = client.get(f"/api/chats/{chat['id']}/threads").json()

    assert [(t["id"], t["title"]) for t in threads] == [
        (second, "Backprop applies it."),
        (first, "Why is a gradient a vector at all?"),
    ]
    assert client.get(f"/api/chats/{other['id']}/threads").json() == []
    tabs = client.get(f"/api/books/{chat['book_id']}/chats").json()
    assert [c["id"] for c in tabs] == [chat["id"], other["id"]]
    assert client.get("/api/chats/999/threads").status_code == 404


def test_a_thread_cannot_be_the_books_active_chat(
    client: TestClient, provider: FakeProvider
) -> None:
    chat = chat_with_reply(client, provider)
    thread = thread_id(start_thread(client, chat["id"]))

    response = client.patch(f"/api/books/{chat['book_id']}", json={"active_chat_id": thread})

    assert response.status_code == 422


def test_a_thread_cannot_have_threads(client: TestClient, provider: FakeProvider) -> None:
    chat = chat_with_reply(client, provider)
    thread = thread_id(start_thread(client, chat["id"]))
    requests = len(provider.requests)

    response = client.post(
        f"/api/chats/{thread}/threads",
        json={"content": "Deeper?", "quote": "Because.", "current_page": 1},
    )

    assert response.status_code == 422
    assert client.get(f"/api/chats/{thread}/threads").json() == []
    assert len(provider.requests) == requests


def test_a_thread_needs_a_question_or_a_quote_and_an_existing_chat(
    client: TestClient, provider: FakeProvider
) -> None:
    chat = chat_with_reply(client, provider)

    empty = client.post(
        f"/api/chats/{chat['id']}/threads", json={"content": " ", "current_page": 1}
    )
    missing = client.post("/api/chats/999/threads", json={"content": "Hi", "current_page": 1})

    assert empty.status_code == 422
    assert missing.status_code == 404
    assert client.get(f"/api/chats/{chat['id']}/threads").json() == []


def test_a_thread_asks_for_a_brief_answer_about_the_quote_from_the_chat(
    client: TestClient, provider: FakeProvider
) -> None:
    chat = chat_with_reply(client, provider)

    start_thread(client, chat["id"], "Why a vector?", quote="A gradient is a vector.")

    prompt = user_text(provider)
    assert '<quote from="chat">\nA gradient is a vector.\n</quote>' in prompt
    assert "earlier in our conversation" in prompt
    assert "from the book" not in prompt
    assert "side question" in prompt
    assert "brief" in prompt
    assert prompt.index("<quote") < prompt.index("Why a vector?")


def test_the_quote_alone_asks_to_explain_the_passage(
    client: TestClient, provider: FakeProvider
) -> None:
    chat = chat_with_reply(client, provider)

    thread = thread_id(start_thread(client, chat["id"], "", quote="A gradient is a vector."))

    assert "Explain this passage" in user_text(provider)
    messages = client.get(f"/api/chats/{thread}/messages").json()
    assert [(a["kind"], a["text"], a["page"]) for a in messages[0]["artifacts"]] == [
        ("chat_text", "A gradient is a vector.", None)
    ]


def test_the_main_chat_prompt_has_no_thread_instruction(
    client: TestClient, provider: FakeProvider
) -> None:
    chat_with_reply(client, provider)

    assert "side question" not in user_text(provider)


def test_a_thread_that_lost_its_session_is_told_main_up_to_the_fork_and_itself(
    client: TestClient, provider: FakeProvider
) -> None:
    chat = chat_with_reply(client, provider)
    provider.will_reply(SessionStarted("thread-1"), TextDelta("Direction and size."), Done())
    thread = thread_id(start_thread(client, chat["id"], "What makes it a vector?"))
    provider.will_reply(TextDelta("Later in main."), Done())
    ask(client, chat["id"], "Unrelated main question")
    provider.will_reply(SessionNotFound())
    provider.will_reply(SessionStarted("thread-2"), TextDelta("Sure."), Done())

    ask(client, thread, "Say more?")

    lost, retry = provider.requests[-2], provider.requests[-1]
    assert lost.resume_session_id == "thread-1"
    assert retry.resume_session_id is None
    assert retry.fork_session is False
    transcript = user_text(provider)
    assert "What is a gradient?" in transcript
    assert "A gradient is a vector." in transcript
    assert "What makes it a vector?" in transcript
    assert "Direction and size." in transcript
    assert "Unrelated main question" not in transcript
    assert "Later in main." not in transcript
    assert transcript.index("A gradient is a vector.") < transcript.index("What makes it a vector?")
    assert transcript.count("Say more?") == 1


def test_a_thread_off_a_chat_without_a_session_starts_with_its_transcript(
    client: TestClient, provider: FakeProvider
) -> None:
    chat = new_chat(client, add_book(client)["id"])
    provider.will_reply(TextDelta("Half an answer"), ProviderError("other", "Broke."))
    ask(client, chat["id"], "What is a gradient?")

    start_thread(client, chat["id"], "Why?")

    assert provider.last_request.resume_session_id is None
    assert provider.last_request.fork_session is False
    transcript = user_text(provider)
    assert "What is a gradient?" in transcript
    assert "You (cut off): Half an answer" in transcript
    assert transcript.index("Half an answer") < transcript.index("Why?")


def test_a_thread_cannot_start_while_a_reply_is_in_progress_and_blocks_others_itself(
    client: TestClient, provider: FakeProvider
) -> None:
    chat = chat_with_reply(client, provider)
    provider.will_reply(TextDelta("Thinking"), Pause(5), Done())
    thread_body = {"content": "Why?", "quote": "Quoted.", "current_page": 1}

    with replying(client, chat["id"]) as response:
        assert next(sse_events(response)) == ("text", {"text": "Thinking"})
        refused = client.post(f"/api/chats/{chat['id']}/threads", json=thread_body)
        assert refused.status_code == 409
        assert refused.json()["detail"] == "Another reply is in progress. Wait for it or stop it."
        client.post("/api/replies/stop")
    assert client.get(f"/api/chats/{chat['id']}/threads").json() == []

    provider.will_reply(TextDelta("Thinking"), Pause(5), Done())
    with client.stream("POST", f"/api/chats/{chat['id']}/threads", json=thread_body) as response:
        events = sse_events(response)
        thread = next(events)[1]["id"]
        assert next(events) == ("text", {"text": "Thinking"})
        assert client.get("/api/status").json() == {"replying": True, "chat_id": thread}
        assert client.post(f"/api/chats/{chat['id']}/messages", json=QUESTION).status_code == 409
        assert client.post("/api/replies/stop", json={"chat_id": thread}).status_code == 204
    assert history(client, thread)[-1] == ("assistant", "Thinking", "stopped")


def test_deleting_a_thread_removes_it_and_its_messages_only(
    client: TestClient, provider: FakeProvider
) -> None:
    chat = chat_with_reply(client, provider)
    thread = thread_id(start_thread(client, chat["id"]))

    assert client.delete(f"/api/chats/{thread}").status_code == 204

    assert client.get(f"/api/chats/{chat['id']}/threads").json() == []
    assert client.get(f"/api/chats/{thread}/messages").status_code == 404
    assert len(history(client, chat["id"])) == 2


def test_deleting_the_chat_or_the_book_deletes_its_threads(
    client: TestClient, provider: FakeProvider
) -> None:
    chat = chat_with_reply(client, provider)
    by_chat = thread_id(start_thread(client, chat["id"]))
    other = new_chat(client, chat["book_id"])
    by_book = thread_id(start_thread(client, other["id"]))

    assert client.delete(f"/api/chats/{chat['id']}").status_code == 204
    assert client.get(f"/api/chats/{by_chat}/messages").status_code == 404
    assert client.get(f"/api/chats/{by_book}/messages").status_code == 200

    assert client.delete(f"/api/books/{chat['book_id']}").status_code == 204
    assert client.get(f"/api/chats/{by_book}/messages").status_code == 404


def test_text_quoted_from_the_chat_is_sent_from_main_without_a_page(
    client: TestClient, provider: FakeProvider
) -> None:
    chat = chat_with_reply(client, provider)

    created = client.post(
        f"/api/chats/{chat['id']}/artifacts",
        json={"kind": "chat_text", "text": "A gradient is a vector."},
    )
    assert created.status_code == 201, created.text
    assert (created.json()["kind"], created.json()["page"]) == ("chat_text", None)
    ask(client, chat["id"], "Explain this")

    prompt = user_text(provider)
    assert '<quote from="chat">\nA gradient is a vector.\n</quote>' in prompt
    assert "I quoted this from earlier in our conversation:" in prompt
    assert "side question" not in prompt
    sent = client.get(f"/api/chats/{chat['id']}/messages").json()[2]["artifacts"]
    assert [(a["kind"], a["text"], a["page"]) for a in sent] == [
        ("chat_text", "A gradient is a vector.", None)
    ]


def test_a_book_passage_still_needs_a_page_and_a_chat_quote_has_none(
    client: TestClient, provider: FakeProvider
) -> None:
    chat = chat_with_reply(client, provider)
    url = f"/api/chats/{chat['id']}/artifacts"

    assert client.post(url, json={"text": "No page"}).status_code == 422
    assert client.post(url, json={"kind": "chat_text", "text": "Hi", "page": 1}).status_code == 422
    assert client.post(url, json={"kind": "chat_text", "text": "  "}).status_code == 422
