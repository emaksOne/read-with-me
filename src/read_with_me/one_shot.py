"""One question to the assistant, answered as plain text: no chat, no session, no stream."""

import logging
from contextlib import aclosing

from read_with_me.provider import (
    ChatProvider,
    ChatRequest,
    Done,
    ErrorKind,
    ProviderError,
    SessionNotFound,
    TextDelta,
)

log = logging.getLogger(__name__)


class AssistantError(Exception):
    """The assistant gave no usable answer; the message is fit to show the reader."""

    def __init__(self, kind: ErrorKind, message: str, reset_at: str | None = None) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.reset_at = reset_at

    def detail(self) -> dict[str, str | None]:
        """The body of the error response."""
        return {"kind": self.kind, "message": self.message, "reset_at": self.reset_at}


async def ask_once(provider: ChatProvider, request: ChatRequest, doing: str) -> str:
    """The whole reply. Raises AssistantError when the assistant fails; `doing` names the
    work in its message, e.g. "translating"."""
    text: list[str] = []
    try:
        async with aclosing(provider.stream(request)) as events:
            async for event in events:
                match event:
                    case TextDelta(delta):
                        text.append(delta)
                    case ProviderError(kind, message, reset_at):
                        raise AssistantError(kind, message, reset_at)
                    case SessionNotFound():
                        raise AssistantError("other", "Something went wrong. Please try again.")
                    case Done():
                        break
    except AssistantError:
        raise
    except Exception:
        log.exception("The assistant failed while %s", doing)
        raise AssistantError(
            "other", f"Something went wrong while {doing}. Please try again."
        ) from None
    return "".join(text)
