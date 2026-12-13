"""Helpers for tests that talk to the chat API as the browser does."""

import json
from typing import Any

from fastapi.testclient import TestClient

from read_with_me.provider import TextPart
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


def history(client: TestClient, chat_id: int) -> list[tuple[str, str, str]]:
    response = client.get(f"/api/chats/{chat_id}/messages")
    assert response.status_code == 200
    return [(m["role"], m["content"], m["status"]) for m in response.json()]


def history_with_errors(
    client: TestClient, chat_id: int
) -> list[tuple[str, str, str, str | None]]:
    """The chat's messages as (role, content, status, error_kind)."""
    response = client.get(f"/api/chats/{chat_id}/messages")
    assert response.status_code == 200
    return [(m["role"], m["content"], m["status"], m["error_kind"]) for m in response.json()]


def user_text(provider: FakeProvider, request_index: int = -1) -> str:
    """The text the provider was asked, all parts joined."""
    content = provider.requests[request_index].user_content
    return "\n".join(part.text for part in content if isinstance(part, TextPart))
