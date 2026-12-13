"""Follow-ups survive a lost provider session: one retry, with a transcript of the chat."""

from fastapi.testclient import TestClient

from read_with_me.provider import Done, ProviderError, SessionNotFound, SessionStarted, TextDelta
from tests.chat_helpers import add_book, ask, history, new_chat, user_text
from tests.fake_provider import FakeProvider


def test_a_lost_session_is_retried_once_with_a_transcript_and_the_reader_sees_one_reply(
    client: TestClient, provider: FakeProvider
) -> None:
    chat = new_chat(client, add_book(client)["id"])
    provider.will_reply(SessionStarted("session-1"), TextDelta("A gradient is a vector."), Done())
    ask(client, chat["id"], "What is a gradient?")
    provider.will_reply(SessionNotFound())
    provider.will_reply(SessionStarted("session-2"), TextDelta("It points uphill."), Done())

    events = ask(client, chat["id"], "Which way does it point?")

    assert events == [
        ("session", {"session_id": "session-2"}),
        ("text", {"text": "It points uphill."}),
        ("done", {}),
    ]
    lost, retry = provider.requests[1], provider.requests[2]
    assert lost.resume_session_id == "session-1"
    assert retry.resume_session_id is None
    transcript = user_text(provider, 2)
    assert "What is a gradient?" in transcript
    assert "A gradient is a vector." in transcript
    # The new question is asked once, after the transcript, not as part of it.
    assert transcript.count("Which way does it point?") == 1
    assert transcript.index("A gradient is a vector.") < transcript.index("Which way does it point?")
    assert history(client, chat["id"]) == [
        ("user", "What is a gradient?", "complete"),
        ("assistant", "A gradient is a vector.", "complete"),
        ("user", "Which way does it point?", "complete"),
        ("assistant", "It points uphill.", "complete"),
    ]


def test_after_recovery_the_next_message_resumes_the_new_session(
    client: TestClient, provider: FakeProvider
) -> None:
    chat = new_chat(client, add_book(client)["id"])
    provider.will_reply(SessionStarted("session-1"), Done())
    ask(client, chat["id"])
    provider.will_reply(SessionNotFound())
    provider.will_reply(SessionStarted("session-2"), Done())
    ask(client, chat["id"])

    ask(client, chat["id"])

    assert provider.last_request.resume_session_id == "session-2"
    assert len(provider.requests) == 4


def test_recovery_is_tried_once_only(client: TestClient, provider: FakeProvider) -> None:
    chat = new_chat(client, add_book(client)["id"])
    provider.will_reply(SessionStarted("session-1"), Done())
    ask(client, chat["id"])
    provider.will_reply(SessionNotFound())
    provider.will_reply(SessionNotFound())

    events = ask(client, chat["id"])

    assert [name for name, _ in events] == ["error"]
    assert events[0][1]["kind"] == "other"
    assert len(provider.requests) == 3
    assert history(client, chat["id"])[-1] == ("assistant", "", "error")


def test_the_transcript_says_which_replies_were_cut_off(
    client: TestClient, provider: FakeProvider
) -> None:
    chat = new_chat(client, add_book(client)["id"])
    provider.will_reply(
        SessionStarted("session-1"), TextDelta("A gradient is"), ProviderError("other", "Broke.")
    )
    ask(client, chat["id"], "What is a gradient?")
    provider.will_reply(SessionNotFound())

    ask(client, chat["id"], "Go on")

    assert "You (cut off): A gradient is" in user_text(provider)
