"""Chat service: sends the reader's message and streams the assistant's reply.

It persists the user message (auto-naming a new chat from it), builds the prompt,
streams the provider's events to the caller, keeps the provider session id on the
chat for the next message, and persists the reply however it ends.

If the provider has lost the session to resume, the message is sent once more in a
new session, with a transcript of the chat so far; the reader sees one reply.

Only one reply is in progress across the app. It runs as its own task, so it keeps
going (and is saved) if the browser that asked drops the connection; stop() cancels it.
"""

import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import aclosing
from dataclasses import dataclass, replace
from pathlib import Path

from read_with_me import prompt
from read_with_me.ingestion import book_dir
from read_with_me.provider import (
    ChatProvider,
    ChatRequest,
    Done,
    ProviderError,
    SessionNotFound,
    SessionStarted,
    TextDelta,
    UserContent,
)
from read_with_me.screenshots import read_images
from read_with_me.storage import (
    Artifact,
    Book,
    Chat,
    Message,
    MessageStatus,
    Storage,
    check_page,
)

NEW_CHAT_TITLE = "New chat"
AUTO_TITLE_LENGTH = 40

BOOK_TOOLS = ("Read", "Grep", "Glob")
WEB_TOOLS = ("WebSearch", "WebFetch")


log = logging.getLogger(__name__)


class ChatNotFoundError(LookupError):
    pass


@dataclass(frozen=True)
class Stopped:
    """The reply was stopped by the reader; its partial text is kept."""


ReplyEvent = TextDelta | SessionStarted | Done | ProviderError | Stopped


@dataclass(frozen=True)
class _Reply:
    """The latest reply; while its task runs, it is the app-wide single-flight lock."""

    chat_id: int
    task: "asyncio.Task[None]"


class ReplyInProgressError(RuntimeError):
    """Another reply is still in progress; only one runs at a time."""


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


def _artifact_title(artifact: Artifact) -> str:
    if artifact.kind == "screenshot":
        return f"Screenshot of p. {artifact.page_number}"
    return auto_title(artifact.text or "") or NEW_CHAT_TITLE


class ChatService:
    def __init__(
        self,
        storage: Storage,
        provider: ChatProvider,
        books_dir: Path,
        *,
        web_search: bool,
        on_reply_change: Callable[[bool], None],
    ) -> None:
        """on_reply_change is told True when a reply starts and False when it ends."""
        self._storage = storage
        self._provider = provider
        self._books_dir = books_dir
        self._allowed_tools = BOOK_TOOLS + WEB_TOOLS if web_search else BOOK_TOOLS
        self._on_reply_change = on_reply_change
        self._latest: _Reply | None = None

    def send(
        self, chat_id: int, content: str, *, current_page: int, current_page_text: str
    ) -> AsyncIterator[ReplyEvent]:
        """Persists the reader's message, starts the reply and returns its event stream.

        Raises ReplyInProgressError, ChatNotFoundError, PageOutOfRangeError if the book
        has no such page, or EmptyMessageError if there is neither content nor a pending
        artifact, before anything is persisted. Call it from the event loop.
        """
        if self.replying_chat_id is not None:
            raise ReplyInProgressError
        chat = self._storage.get_chat(chat_id)
        book = None if chat is None else self._storage.get_book(chat.book_id)
        if chat is None or book is None:
            raise ChatNotFoundError(chat_id)
        check_page(book, current_page)
        # A message of artifacts alone names the chat after the first of them.
        title = auto_title(content)
        if not title:
            pending = self._storage.list_artifacts(chat_id, pending_only=True) or []
            title = _artifact_title(pending[0]) if pending else NEW_CHAT_TITLE
        user_message = self._storage.add_user_message(
            chat_id, content, rename=(NEW_CHAT_TITLE, title)
        )
        if user_message is None:
            raise ChatNotFoundError(chat_id)
        return self._begin(chat, book, user_message, current_page, current_page_text)

    def start_thread(
        self,
        parent_chat_id: int,
        content: str,
        *,
        quote: str | None,
        current_page: int,
        current_page_text: str,
    ) -> tuple[Chat, AsyncIterator[ReplyEvent]]:
        """Starts a thread off the chat with the reader's first message (about the quote,
        if any) and returns the thread and its reply's event stream. The thread knows
        the chat up to its latest message, through a fork of the chat's session.

        Raises as send() does, and ThreadOfThreadError if the chat is itself a thread,
        before anything is persisted. Call it from the event loop.
        """
        if self.replying_chat_id is not None:
            raise ReplyInProgressError
        parent = self._storage.get_chat(parent_chat_id)
        book = None if parent is None else self._storage.get_book(parent.book_id)
        if parent is None or book is None:
            raise ChatNotFoundError(parent_chat_id)
        check_page(book, current_page)
        title = auto_title(content) or auto_title(quote or "") or NEW_CHAT_TITLE
        started = self._storage.start_thread(
            parent_chat_id, title=title, content=content, quote=quote
        )
        if started is None:
            raise ChatNotFoundError(parent_chat_id)
        thread, user_message = started
        events = self._begin(
            thread, book, user_message, current_page, current_page_text,
            fork_from=parent.session_id,
        )
        return thread, events

    def _history(self, chat: Chat, before_message_id: int) -> list[Message]:
        """What the chat knows before the message: for a thread, its parent's messages
        up to the fork point, then its own."""
        own = [
            m for m in self._storage.list_messages(chat.id) or [] if m.id < before_message_id
        ]
        if chat.parent_chat_id is None:
            return own
        fork_point = chat.forked_after_message_id
        inherited = [
            m
            for m in self._storage.list_messages(chat.parent_chat_id) or []
            if fork_point is not None and m.id <= fork_point
        ]
        return inherited + own

    def _begin(
        self,
        chat: Chat,
        book: Book,
        user_message: Message,
        current_page: int,
        current_page_text: str,
        *,
        fork_from: str | None = None,
    ) -> AsyncIterator[ReplyEvent]:
        """Starts the reply to the saved user message and returns its event stream.

        fork_from: a session to start from as a copy (a new thread's parent's).
        """
        images = read_images(self._books_dir, book.id, user_message.artifacts)

        def content(earlier: list[Message] | None = None) -> tuple[UserContent, ...]:
            return prompt.user_content(
                current_page,
                current_page_text,
                user_message.content,
                artifacts=user_message.artifacts,
                images=images,
                earlier_messages=earlier or (),
                thread=chat.is_thread,
            )

        def in_new_session() -> ChatRequest:
            """The request again, for a new session that is told the chat so far."""
            return replace(
                request,
                resume_session_id=None,
                fork_session=False,
                user_content=content(self._history(chat, user_message.id)),
            )

        request = ChatRequest(
            system_prompt=prompt.system_prompt(book.title),
            user_content=content(),
            model=chat.model,
            working_directory=book_dir(self._books_dir, book.id).resolve(),
            allowed_tools=self._allowed_tools,
            resume_session_id=chat.session_id or fork_from,
            fork_session=chat.session_id is None and fork_from is not None,
        )
        # A thread with no session of its own (and none to fork) is told what it knows.
        if chat.is_thread and request.resume_session_id is None:
            request = in_new_session()
        events: asyncio.Queue[ReplyEvent | None] = asyncio.Queue()
        started = False

        async def run() -> None:
            nonlocal started
            started = True
            async for event in self._reply(chat, request, in_new_session):
                events.put_nowait(event)

        # Ends the event stream however the task ends, even if it never got to run.
        def ended(task: asyncio.Task[None]) -> None:
            if task.cancelled():
                if not started:  # stopped before it began, so _reply did not save it
                    self._storage.add_assistant_message(
                        chat.id, "", status="stopped", error_kind=None
                    )
                events.put_nowait(Stopped())
            elif (error := task.exception()) is not None:
                log.error("The reply failed", exc_info=error)
                events.put_nowait(
                    ProviderError("other", "Something went wrong while answering. Please try again.")
                )
            events.put_nowait(None)
            self._on_reply_change(False)

        # No await since the busy check, so no other send can slip in between.
        task = asyncio.create_task(run(), name=f"reply-to-chat-{chat.id}")
        task.add_done_callback(ended)
        self._latest = _Reply(chat.id, task)
        self._on_reply_change(True)
        return _relay(events)

    @property
    def provider(self) -> ChatProvider:
        return self._provider

    @property
    def replying_chat_id(self) -> int | None:
        """The chat whose reply is in progress, or None when the app is free."""
        latest = self._latest
        return None if latest is None or latest.task.done() else latest.chat_id

    async def stop(self, chat_id: int | None = None) -> bool:
        """Cancels the reply in progress, if any, and returns once it is saved.

        Given a chat_id, stops only that chat's reply: returns False, stopping nothing,
        if the reply in progress belongs to another chat.
        """
        latest = self._latest
        if latest is None or latest.task.done():
            return True
        if chat_id is not None and chat_id != latest.chat_id:
            return False
        latest.task.cancel()
        # The task's done callback (which saves a reply stopped before it began) runs
        # before this wait returns: it was added first.
        await asyncio.wait([latest.task])
        return True

    async def _reply(
        self, chat: Chat, request: ChatRequest, in_new_session: Callable[[], ChatRequest]
    ) -> AsyncIterator[ReplyEvent]:
        text: list[str] = []
        status: MessageStatus = "stopped"
        error_kind: str | None = None
        try:
            while True:
                session_lost = False
                # aclosing: a cancelled reply must stop the provider now, not at garbage collection.
                async with aclosing(self._provider.stream(request)) as events:
                    async for event in events:
                        if isinstance(event, SessionNotFound):
                            # Only a resumed session can be lost, so this retries once at most.
                            if request.resume_session_id is None:
                                raise RuntimeError("The provider lost a session it was not given")
                            session_lost = True
                            break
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
                if not session_lost:
                    break
                log.info("Chat %s lost its session; asking again in a new one", chat.id)
                request = in_new_session()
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


async def _relay(events: "asyncio.Queue[ReplyEvent | None]") -> AsyncIterator[ReplyEvent]:
    """The reply's events as they come, until it ends."""
    while (event := await events.get()) is not None:
        yield event
