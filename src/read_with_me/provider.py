"""The ChatProvider interface: the seam between the app and any LLM.

A provider takes one ChatRequest and streams back events. The caller cancels a
reply by cancelling the task that iterates the stream.
"""

from collections.abc import AsyncGenerator
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

ErrorKind = Literal["not_logged_in", "usage_limit", "other"]


@dataclass(frozen=True)
class TextPart:
    text: str


@dataclass(frozen=True)
class ImagePart:
    media_type: str  # e.g. "image/png"
    data: bytes


UserContent = TextPart | ImagePart


@dataclass(frozen=True)
class ChatRequest:
    system_prompt: str
    user_content: tuple[UserContent, ...]
    model: str
    # The book's folder: the only place the assistant may read files.
    working_directory: Path
    allowed_tools: tuple[str, ...]
    resume_session_id: str | None = None
    # Resume a copy of resume_session_id under a new id, leaving that session as it was.
    fork_session: bool = False


@dataclass(frozen=True)
class TextDelta:
    text: str


@dataclass(frozen=True)
class SessionStarted:
    session_id: str


@dataclass(frozen=True)
class SessionNotFound:
    """The session to resume no longer exists, so nothing was answered.

    Comes first and alone: the stream ends after it.
    """


@dataclass(frozen=True)
class Done:
    pass


@dataclass(frozen=True)
class ProviderError:
    kind: ErrorKind
    message: str
    # ISO 8601 time the usage limit resets, when known.
    reset_at: str | None = None


ProviderEvent = TextDelta | SessionStarted | SessionNotFound | Done | ProviderError


class ChatProvider(Protocol):
    def stream(self, request: ChatRequest) -> AsyncGenerator[ProviderEvent]:
        """Streams the reply. Ends after Done, ProviderError or SessionNotFound."""
        ...
