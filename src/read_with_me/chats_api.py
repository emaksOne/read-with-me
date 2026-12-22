"""HTTP routes for chats: each chat belongs to one book."""

import json
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, StringConstraints, field_validator

from read_with_me import screenshots
from read_with_me.artifacts_api import MAX_ARTIFACT_TEXT_LENGTH, ArtifactOut
from read_with_me.chat_service import (
    NEW_CHAT_TITLE,
    ChatNotFoundError,
    ChatService,
    ReplyEvent,
    ReplyInProgressError,
    Stopped,
)
from read_with_me.config import Model
from read_with_me.provider import Done, ProviderError, SessionStarted, TextDelta
from read_with_me.storage import (
    Chat,
    EmptyMessageError,
    Message,
    MessageStatus,
    PageOutOfRangeError,
    Role,
    Storage,
    ThreadOfThreadError,
)

router = APIRouter(prefix="/api")

MAX_TITLE_LENGTH = 200
MAX_MESSAGE_LENGTH = 50_000
MAX_PAGE_TEXT_LENGTH = 200_000

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_TITLE_LENGTH)]


class ChatOut(BaseModel):
    id: int
    book_id: int
    title: str
    model: Model
    created_at: str

    @classmethod
    def of(cls, chat: Chat) -> "ChatOut":
        return cls.model_validate(chat, from_attributes=True)


def _storage(request: Request) -> Storage:
    storage: Storage = request.app.state.storage
    return storage


def _book_not_found() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, "Book not found.")


@router.get("/books/{book_id}/chats")
def list_chats(request: Request, book_id: int) -> list[ChatOut]:
    chats = _storage(request).list_chats(book_id)
    if chats is None:
        raise _book_not_found()
    return [ChatOut.of(chat) for chat in chats]


@router.post("/books/{book_id}/chats", status_code=status.HTTP_201_CREATED)
def create_chat(request: Request, book_id: int) -> ChatOut:
    model: Model = request.app.state.default_model
    chat = _storage(request).add_chat(book_id, title=NEW_CHAT_TITLE, model=model)
    if chat is None:
        raise _book_not_found()
    return ChatOut.of(chat)


class ChatPatch(BaseModel):
    """Omitted fields are left as they are; neither may be set to null."""

    title: Title | None = None
    model: Model | None = None

    # Validators skip defaults, so this only rejects an explicit null.
    @field_validator("title", "model")
    @classmethod
    def _not_null(cls, value: str | None) -> str:
        if value is None:
            raise ValueError("must not be null")
        return value


@router.patch("/chats/{chat_id}")
def update_chat(request: Request, chat_id: int, patch: ChatPatch) -> ChatOut:
    chat = _storage(request).update_chat(chat_id, title=patch.title, model=patch.model)
    if chat is None:
        raise _chat_not_found()
    return ChatOut.of(chat)


@router.delete("/chats/{chat_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_chat(request: Request, chat_id: int) -> None:
    books_dir: Path = request.app.state.books_dir
    if not screenshots.delete_chat(_storage(request), books_dir, chat_id):
        raise _chat_not_found()


def _chat_not_found() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, "Chat not found.")


class MessageOut(BaseModel):
    id: int
    chat_id: int
    role: Role
    content: str
    status: MessageStatus
    error_kind: str | None
    created_at: str
    artifacts: list[ArtifactOut]

    @classmethod
    def of(cls, message: Message) -> "MessageOut":
        return cls(
            id=message.id,
            chat_id=message.chat_id,
            role=message.role,
            content=message.content,
            status=message.status,
            error_kind=message.error_kind,
            created_at=message.created_at,
            artifacts=[ArtifactOut.of(artifact) for artifact in message.artifacts],
        )


@router.get("/chats/{chat_id}/messages")
def list_messages(request: Request, chat_id: int) -> list[MessageOut]:
    messages = _storage(request).list_messages(chat_id)
    if messages is None:
        raise _chat_not_found()
    return [MessageOut.of(message) for message in messages]


class MessageIn(BaseModel):
    # May be empty when the chat has pending artifacts: they are the question.
    content: Annotated[
        str, StringConstraints(strip_whitespace=True, max_length=MAX_MESSAGE_LENGTH)
    ]
    current_page: Annotated[int, Field(ge=1)]
    # From pdf.js in the browser, so it matches exactly what the reader sees.
    current_page_text: Annotated[str, Field(max_length=MAX_PAGE_TEXT_LENGTH)] = ""


def _sse(event: ReplyEvent) -> str:
    name: str
    data: dict[str, Any]
    match event:
        case TextDelta(text):
            name, data = "text", {"text": text}
        case SessionStarted(session_id):
            name, data = "session", {"session_id": session_id}
        case Done():
            name, data = "done", {}
        case Stopped():
            name, data = "stopped", {}
        case ProviderError(kind, message, reset_at):
            name, data = "error", {"kind": kind, "message": message, "reset_at": reset_at}
    return f"event: {name}\ndata: {json.dumps(data)}\n\n"


def _stream(events: AsyncIterator[ReplyEvent], first: str = "") -> StreamingResponse:
    async def body() -> AsyncIterator[str]:
        if first:
            yield first
        async for event in events:
            yield _sse(event)

    return StreamingResponse(
        body(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"}
    )


@contextmanager
def _refusals() -> Iterator[None]:
    """Turns the reasons a message is refused before it is saved into HTTP errors."""
    try:
        yield
    except ReplyInProgressError:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Another reply is in progress. Wait for it or stop it."
        ) from None
    except ChatNotFoundError:
        raise _chat_not_found() from None
    except (PageOutOfRangeError, EmptyMessageError, ThreadOfThreadError) as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None


@router.post("/chats/{chat_id}/messages")
async def send_message(request: Request, chat_id: int, message: MessageIn) -> StreamingResponse:
    """Sends the reader's message; the reply streams back as Server-Sent Events:
    text, session, then done, error or stopped. Refused with 409 while any reply is in progress."""
    service: ChatService = request.app.state.chat_service
    with _refusals():
        events = service.send(
            chat_id,
            message.content,
            current_page=message.current_page,
            current_page_text=message.current_page_text,
        )
    return _stream(events)


class ThreadOut(BaseModel):
    id: int
    parent_chat_id: int
    title: str
    created_at: str

    @classmethod
    def of(cls, chat: Chat) -> "ThreadOut":
        assert chat.parent_chat_id is not None
        return cls(
            id=chat.id,
            parent_chat_id=chat.parent_chat_id,
            title=chat.title,
            created_at=chat.created_at,
        )


class ThreadIn(MessageIn):
    # The passage from the chat the quick question is about; may be left out.
    quote: (
        Annotated[
            str,
            StringConstraints(
                strip_whitespace=True, min_length=1, max_length=MAX_ARTIFACT_TEXT_LENGTH
            ),
        ]
        | None
    ) = None


@router.get("/chats/{chat_id}/threads")
def list_threads(request: Request, chat_id: int) -> list[ThreadOut]:
    """The chat's threads, newest first."""
    threads = _storage(request).list_threads(chat_id)
    if threads is None:
        raise _chat_not_found()
    return [ThreadOut.of(thread) for thread in threads]


@router.post("/chats/{chat_id}/threads")
async def start_thread(request: Request, chat_id: int, message: ThreadIn) -> StreamingResponse:
    """Starts a thread off the chat with its first message. Streams as send_message
    does, after a first "thread" event with the new thread (as listed). Its follow-ups,
    stop and deletion use the chat routes with the thread's id."""
    service: ChatService = request.app.state.chat_service
    with _refusals():
        thread, events = service.start_thread(
            chat_id,
            message.content,
            quote=message.quote,
            current_page=message.current_page,
            current_page_text=message.current_page_text,
        )
    first = f"event: thread\ndata: {ThreadOut.of(thread).model_dump_json()}\n\n"
    return _stream(events, first)
