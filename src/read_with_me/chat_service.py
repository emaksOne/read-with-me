"""Chat service: sends the reader's message and streams the assistant's reply.

It persists the user message (auto-naming a new chat from it), builds the prompt,
streams the provider's events to the caller, keeps the provider session id on the
chat for the next message, and persists the reply however it ends.
"""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import aclosing
from pathlib import Path

from read_with_me import prompt
from read_with_me.ingestion import book_dir
from read_with_me.provider import (
    ChatProvider,
    ChatRequest,
    Done,
    ProviderError,
    ProviderEvent,
    SessionStarted,
    TextDelta,
)
from read_with_me.storage import Chat, MessageStatus, PageOutOfRangeError, Storage

NEW_CHAT_TITLE = "New chat"
AUTO_TITLE_LENGTH = 40

BOOK_TOOLS = ("Read", "Grep", "Glob")
WEB_TOOLS = ("WebSearch", "WebFetch")


log = logging.getLogger(__name__)


class ChatNotFoundError(LookupError):
    pass


def auto_title(content: str) -> str:
    """The first ~AUTO_TITLE_LENGTH characters of a message, on one line."""
    text = " ".join(content.split())
    if len(text) <= AUTO_TITLE_LENGTH:
        return text
    cut = text[:AUTO_TITLE_LENGTH]
    # Prefer ending on a word boundary, unless that throws away most of the title.
    space = cut.rfind(" ")
    if space >= AUTO_TITLE_LENGTH // 2:
        cut = cut[:space]
    return cut.rstrip() + "…"


class ChatService:
    def __init__(
        self, storage: Storage, provider: ChatProvider, books_dir: Path, *, web_search: bool
    ) -> None:
        self._storage = storage
        self._provider = provider
        self._books_dir = books_dir
        self._allowed_tools = BOOK_TOOLS + WEB_TOOLS if web_search else BOOK_TOOLS

    def send(
        self, chat_id: int, content: str, *, current_page: int, current_page_text: str
    ) -> AsyncIterator[ProviderEvent]:
        """Persists the reader's message and returns the reply's event stream.

        Raises ChatNotFoundError, or PageOutOfRangeError if the book has no such page,
        before anything is persisted.
        """
        chat = self._storage.get_chat(chat_id)
        book = None if chat is None else self._storage.get_book(chat.book_id)
        if chat is None or book is None:
            raise ChatNotFoundError(chat_id)
        if not 1 <= current_page <= book.page_count:
            raise PageOutOfRangeError(
                f"Page {current_page} is not in this book (pages 1–{book.page_count})."
            )
        if self._storage.add_user_message(
            chat_id, content, rename=(NEW_CHAT_TITLE, auto_title(content))
        ) is None:
            raise ChatNotFoundError(chat_id)
        request = ChatRequest(
            system_prompt=prompt.system_prompt(book.title),
            user_content=prompt.user_content(current_page, current_page_text, content),
            model=chat.model,
            working_directory=book_dir(self._books_dir, book.id).resolve(),
            allowed_tools=self._allowed_tools,
            resume_session_id=chat.session_id,
        )
        return self._reply(chat, request)

    async def _reply(self, chat: Chat, request: ChatRequest) -> AsyncIterator[ProviderEvent]:
        text: list[str] = []
        status: MessageStatus = "stopped"
        error_kind: str | None = None
        try:
            # aclosing: a cancelled reply must stop the provider now, not at garbage collection.
            async with aclosing(self._provider.stream(request)) as events:
                async for event in events:
                    match event:
                        case TextDelta(delta):
                            text.append(delta)
                        case SessionStarted(session_id):
                            self._storage.set_chat_session(chat.id, session_id)
                        case Done():
                            status = "complete"
                        case ProviderError(kind):
                            status, error_kind = "error", kind
                    yield event
                    if isinstance(event, Done | ProviderError):
                        return
            # The provider stopped without saying how the reply ended.
            status, error_kind = "error", "other"
            yield ProviderError("other", "The reply ended unexpectedly. Please try again.")
        except (asyncio.CancelledError, GeneratorExit):
            status = "stopped"
            raise
        except Exception:
            log.exception("The chat provider failed")
            status, error_kind = "error", "other"
            yield ProviderError("other", "Something went wrong while answering. Please try again.")
        finally:
            self._storage.add_assistant_message(
                chat.id, "".join(text), status=status, error_kind=error_kind
            )
