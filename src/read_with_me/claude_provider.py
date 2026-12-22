"""ClaudeProvider: the ChatProvider built on claude-agent-sdk.

The SDK runs the bundled Claude Code CLI, which uses the reader's existing
subscription login. Never pass --bare: bare mode ignores that login.
"""

import base64
import logging
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import aclosing
from datetime import UTC, datetime
from typing import Any, cast

from claude_agent_sdk import (
    AssistantMessage,
    Message,
    ClaudeAgentOptions,
    ClaudeSDKError,
    CLINotFoundError,
    RateLimitEvent,
    ResultError,
    ResultMessage,
    StreamEvent,
    SystemMessage,
    query,
)

from read_with_me.provider import (
    ChatRequest,
    Done,
    ErrorKind,
    ImagePart,
    ProviderError,
    ProviderEvent,
    SessionNotFound,
    SessionStarted,
    TextDelta,
    TextPart,
)

log = logging.getLogger(__name__)

# Tools that could run code, change files or reach beyond the book. Only the request's
# allowed tools are made available at all; this list is a second line of defence.
DISALLOWED_TOOLS = (
    "Bash",
    "BashOutput",
    "KillShell",
    "Write",
    "Edit",
    "MultiEdit",
    "NotebookEdit",
    "Task",
    "Agent",
    "Skill",
    "TodoWrite",
)

NOT_LOGGED_IN_MESSAGE = (
    "Claude is not logged in. Run `claude` in a terminal, log in with your "
    "subscription, then try again."
)
USAGE_LIMIT_MESSAGE = "You have reached your Claude subscription's usage limit."


# Tools pre-approved everywhere. Read, Grep and Glob must NOT be listed: a plain
# "Read" rule approves reading any file on the machine. Unlisted, they are allowed only
# inside the working directory (the book's folder) and denied elsewhere.
PRE_APPROVED_TOOLS = ("WebSearch", "WebFetch")


def claude_options(request: ChatRequest) -> ClaudeAgentOptions:
    return ClaudeAgentOptions(
        system_prompt=request.system_prompt,
        model=request.model,
        cwd=request.working_directory,
        resume=request.resume_session_id,
        fork_session=request.fork_session,
        # Only these tools exist for the model...
        tools=list(request.allowed_tools),
        allowed_tools=[t for t in request.allowed_tools if t in PRE_APPROVED_TOOLS],
        disallowed_tools=list(DISALLOWED_TOOLS),
        # ...and whatever needs permission is denied instead of waiting for a prompt
        # nobody sees: book tools outside the book's folder, and every other tool.
        permission_mode="dontAsk",
        # Settings and MCP servers from ~/.claude or a project could allow more tools
        # or run hooks; load none of them. (The login is not a setting: it still applies.)
        setting_sources=[],
        strict_mcp_config=True,
        # Page text comes from the PDF: an "@/path" in it must not make Claude read a file.
        verbatim_prompts=True,
        include_partial_messages=True,
    )


def _content_blocks(request: ChatRequest) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    for part in request.user_content:
        match part:
            case TextPart(text):
                blocks.append({"type": "text", "text": text})
            case ImagePart(media_type, data):
                blocks.append(
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": media_type,
                            "data": base64.b64encode(data).decode("ascii"),
                        },
                    }
                )
    return blocks


class ClaudeProvider:
    async def stream(self, request: ChatRequest) -> AsyncGenerator[ProviderEvent]:
        async def prompt() -> AsyncIterator[dict[str, Any]]:
            yield {
                "type": "user",
                "message": {"role": "user", "content": _content_blocks(request)},
                "parent_tool_use_id": None,
            }

        session_id: str | None = None
        reset_at: str | None = None
        error_kind: ErrorKind | None = None
        # Whether any reply text was streamed yet: separate text blocks with a blank line.
        wrote_text = False
        try:
            # aclosing: returning early must shut the CLI down now, not at garbage collection.
            # query() is an async generator, though typed as an AsyncIterator.
            messages = cast(
                AsyncGenerator[Message], query(prompt=prompt(), options=claude_options(request))
            )
            async with aclosing(messages):
                async for message in messages:
                    if session_id is None and (new_id := _session_id(message)):
                        session_id = new_id
                        yield SessionStarted(session_id)
                    match message:
                        case StreamEvent(event=event, parent_tool_use_id=None):
                            if event.get("type") == "content_block_start":
                                block = event.get("content_block", {})
                                if block.get("type") == "text" and wrote_text:
                                    yield TextDelta("\n\n")
                            elif event.get("type") == "content_block_delta":
                                delta = event.get("delta", {})
                                if delta.get("type") == "text_delta" and delta.get("text"):
                                    wrote_text = True
                                    yield TextDelta(delta["text"])
                        case RateLimitEvent(rate_limit_info=info) if info.status == "rejected":
                            if info.resets_at is not None:
                                reset_at = datetime.fromtimestamp(info.resets_at, UTC).isoformat()
                        case AssistantMessage(error=error) if error is not None:
                            error_kind = _error_kind(error)
                        case ResultMessage(is_error=True) as result:
                            yield _error(error_kind, result, reset_at)
                            return
                        case ResultMessage():
                            yield Done()
                            return
        except CLINotFoundError as error:
            log.error("Claude Code CLI not found: %s", error)
            yield ProviderError("other", "The Claude Code CLI could not be found.")
            return
        except ClaudeSDKError as error:
            # Lost before anything was streamed, as the CLI checks the session on startup.
            started = session_id is not None or wrote_text
            if request.resume_session_id and not started and _is_session_not_found(error):
                log.info("Claude has no session %s to resume", request.resume_session_id)
                yield SessionNotFound()
                return
            log.error("Claude failed: %s", error)
            if error_kind is not None:
                yield _error(error_kind, None, reset_at)
            else:
                yield ProviderError("other", f"Claude failed: {error}")
            return
        yield ProviderError("other", "Claude stopped without finishing the reply.")


def _session_id(message: object) -> str | None:
    if isinstance(message, SystemMessage) and message.subtype == "init":
        value = message.data.get("session_id")
        return value if isinstance(value, str) else None
    value = getattr(message, "session_id", None)
    return value if isinstance(value, str) and value else None


def _is_session_not_found(error: ClaudeSDKError) -> bool:
    """Whether the CLI refused to start because the session to resume does not exist."""
    return (
        isinstance(error, ResultError)
        and error.data.get("startup_failure_reason") == "resume_target_not_found"
    )


def _error_kind(error: str) -> ErrorKind:
    if error == "authentication_failed":
        return "not_logged_in"
    if error == "rate_limit":
        return "usage_limit"
    return "other"


def _error(
    kind: ErrorKind | None, result: ResultMessage | None, reset_at: str | None
) -> ProviderError:
    if kind == "not_logged_in":
        return ProviderError("not_logged_in", NOT_LOGGED_IN_MESSAGE)
    if kind == "usage_limit":
        return ProviderError("usage_limit", USAGE_LIMIT_MESSAGE, reset_at)
    details = ""
    if result is not None:
        details = "; ".join(result.errors or []) or (result.result or "")
    return ProviderError("other", f"Claude could not answer: {details or 'unknown error'}")
