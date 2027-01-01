"""One reply at a time across the app: the busy lock, its status, and Stop."""

import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import httpx2 as httpx
import pytest
from fastapi.testclient import TestClient

from read_with_me.app import create_app
from read_with_me.config import Config
from read_with_me.provider import Done, ProviderError, ProviderEvent, TextDelta
from tests.clients import mac_client
from tests.fake_provider import FakeProvider, Pause
from tests.chat_helpers import add_book, ask, history, new_chat, parse_sse

QUESTION = {"content": "What is a gradient?", "current_page": 1, "current_page_text": ""}


@contextmanager
def replying(client: TestClient, chat_id: int, **change: Any) -> Iterator[httpx.Response]:
    """Sends a message and stays inside its open reply stream."""
    with client.stream(
        "POST", f"/api/chats/{chat_id}/messages", json=QUESTION | change
    ) as response:
        assert response.status_code == 200, response.read()
        yield response


def sse_events(response: httpx.Response) -> Iterator[tuple[str, Any]]:
    """The reply stream's events, each as soon as it arrives."""
    block = ""
    for line in response.iter_lines():
        if line:
            block += line + "\n"
        elif block:
            yield parse_sse(block)[0]
            block = ""


def status(client: TestClient) -> Any:
    response = client.get("/api/status")
    assert response.status_code == 200
    return response.json()


def test_a_second_send_while_a_reply_streams_is_refused_in_any_chat(
    client: TestClient, provider: FakeProvider
) -> None:
    book = add_book(client)
    streaming, other = new_chat(client, book["id"]), new_chat(client, book["id"])
    provider.will_reply(TextDelta("Thinking"), Pause(5), Done())

    with replying(client, streaming["id"]) as response:
        assert next(sse_events(response)) == ("text", {"text": "Thinking"})
        for chat in (streaming, other):
            refused = client.post(f"/api/chats/{chat['id']}/messages", json=QUESTION)
            assert refused.status_code == 409
        client.post("/api/replies/stop")

    assert history(client, other["id"]) == []
    assert len(provider.requests) == 1


def test_the_status_says_which_chat_is_replying(
    client: TestClient, provider: FakeProvider
) -> None:
    chat = new_chat(client, add_book(client)["id"])
    provider.will_reply(TextDelta("Thinking"), Pause(5), Done())
    assert status(client) == {"replying": False, "chat_id": None}

    with replying(client, chat["id"]) as response:
        next(sse_events(response))
        assert status(client) == {"replying": True, "chat_id": chat["id"]}
        client.post("/api/replies/stop")

    assert status(client) == {"replying": False, "chat_id": None}


def test_stop_ends_the_reply_and_keeps_its_partial_text_as_stopped(
    client: TestClient, provider: FakeProvider
) -> None:
    chat = new_chat(client, add_book(client)["id"])
    provider.will_reply(
        TextDelta("A gradient "), TextDelta("is"), Pause(5), TextDelta(" never sent"), Done()
    )

    with replying(client, chat["id"]) as response:
        events = sse_events(response)
        assert next(events) == ("text", {"text": "A gradient "})
        assert client.post("/api/replies/stop").status_code == 204
        rest = list(events)

    assert rest == [("text", {"text": "is"}), ("stopped", {})]
    assert history(client, chat["id"]) == [
        ("user", "What is a gradient?", "complete"),
        ("assistant", "A gradient is", "stopped"),
    ]
    assert status(client)["replying"] is False
    # The app is free again: the next message gets a reply.
    assert ask(client, chat["id"])[-1] == ("done", {})


def test_stop_with_no_reply_in_progress_does_nothing(client: TestClient) -> None:
    assert client.post("/api/replies/stop").status_code == 204
    assert status(client)["replying"] is False


@pytest.mark.parametrize(
    "reply",
    [
        (TextDelta("Done."), Done()),
        (TextDelta("Partial"), ProviderError("other", "It broke.")),
        (TextDelta("Cut off"),),
    ],
    ids=["done", "error", "no-ending"],
)
def test_the_app_is_free_again_however_a_reply_ends(
    client: TestClient, provider: FakeProvider, reply: tuple[ProviderEvent, ...]
) -> None:
    chat = new_chat(client, add_book(client)["id"])
    provider.will_reply(*reply)

    ask(client, chat["id"])

    assert status(client)["replying"] is False
    assert ask(client, chat["id"])[-1] == ("done", {})


def test_a_reply_goes_on_and_is_saved_when_the_browser_disconnects(
    client: TestClient, provider: FakeProvider
) -> None:
    chat = new_chat(client, add_book(client)["id"])
    provider.will_reply(TextDelta("A gradient "), Pause(0.2), TextDelta("is a vector."), Done())

    with replying(client, chat["id"]) as response:
        next(sse_events(response))
    # The page was reloaded: the reply is still in progress for every tab to see.
    assert status(client) == {"replying": True, "chat_id": chat["id"]}

    deadline = time.monotonic() + 5
    while status(client)["replying"] and time.monotonic() < deadline:
        time.sleep(0.02)
    assert history(client, chat["id"])[-1] == ("assistant", "A gradient is a vector.", "complete")


def test_a_reply_in_progress_at_shutdown_is_kept_as_stopped(config: Config) -> None:
    provider = FakeProvider()
    provider.will_reply(TextDelta("Halfway"), Pause(5), Done())
    with mac_client(create_app(config, provider=provider)) as client:
        chat = new_chat(client, add_book(client)["id"])
        with replying(client, chat["id"]) as response:
            next(sse_events(response))

    with mac_client(create_app(config, provider=FakeProvider())) as restarted:
        assert history(restarted, chat["id"])[-1] == ("assistant", "Halfway", "stopped")
        assert status(restarted)["replying"] is False


def test_stop_for_a_chat_that_is_no_longer_replying_stops_nothing(
    client: TestClient, provider: FakeProvider
) -> None:
    book = add_book(client)
    finished, streaming = new_chat(client, book["id"]), new_chat(client, book["id"])
    ask(client, finished["id"])
    provider.will_reply(TextDelta("Thinking"), Pause(5), Done())

    with replying(client, streaming["id"]) as response:
        next(sse_events(response))
        # A page still showing the finished chat's reply as in progress asks to stop it.
        stale = client.post("/api/replies/stop", json={"chat_id": finished["id"]})
        assert stale.status_code == 409
        assert status(client)["chat_id"] == streaming["id"]
        assert client.post("/api/replies/stop", json={"chat_id": streaming["id"]}).status_code == 204

    assert history(client, streaming["id"])[-1] == ("assistant", "Thinking", "stopped")
