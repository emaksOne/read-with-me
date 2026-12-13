"""HTTP routes for chats: each chat belongs to one book."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, StringConstraints, field_validator

from read_with_me.config import Model
from read_with_me.storage import Chat, Storage

router = APIRouter(prefix="/api")

NEW_CHAT_TITLE = "New chat"
MAX_TITLE_LENGTH = 200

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
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Chat not found.")
    return ChatOut.of(chat)


@router.delete("/chats/{chat_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_chat(request: Request, chat_id: int) -> None:
    if not _storage(request).delete_chat(chat_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Chat not found.")
