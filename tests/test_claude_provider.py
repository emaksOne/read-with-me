"""ClaudeProvider: the SDK options it runs Claude with, how it reads CLI failures,
and opt-in live tests."""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from claude_agent_sdk import Message, ResultError

from read_with_me import claude_provider
from read_with_me.claude_provider import ClaudeProvider, claude_options
from read_with_me.provider import (
    ChatRequest,
    Done,
    ProviderError,
    ProviderEvent,
    SessionNotFound,
    SessionStarted,
    TextDelta,
    TextPart,
)


def request(tmp_path: Path, tools: tuple[str, ...] = ("Read", "Grep", "Glob")) -> ChatRequest:
    return ChatRequest(
        system_prompt="You are terse.",
        user_content=(TextPart("Hi"),),
        model="haiku",
        working_directory=tmp_path,
        allowed_tools=tools,
        resume_session_id="session-1",
    )


def test_only_the_requested_tools_exist_and_anything_unapproved_is_denied(
    tmp_path: Path,
) -> None:
    options = claude_options(request(tmp_path, ("Read", "Grep", "Glob", "WebSearch")))

    assert options.tools == ["Read", "Grep", "Glob", "WebSearch"]
    assert options.permission_mode == "dontAsk"


def test_book_tools_are_not_pre_approved_so_they_stay_inside_the_book_folder(
    tmp_path: Path,
) -> None:
    options = claude_options(request(tmp_path, ("Read", "Grep", "Glob", "WebSearch", "WebFetch")))

    # A plain "Read" allow rule would approve reading any file on the machine.
    assert options.allowed_tools == ["WebSearch", "WebFetch"]


def test_shell_and_write_tools_are_disallowed(tmp_path: Path) -> None:
    options = claude_options(request(tmp_path))

    for tool in ("Bash", "Write", "Edit", "NotebookEdit"):
        assert tool in options.disallowed_tools


def test_claude_runs_in_the_book_folder_with_the_subscription_login(tmp_path: Path) -> None:
    options = claude_options(request(tmp_path))

    assert options.cwd == tmp_path
    assert options.model == "haiku"
    assert options.system_prompt == "You are terse."
    assert options.resume == "session-1"
    # Bare mode ignores the subscription login.
    assert "bare" not in options.extra_args
    assert "CLAUDE_CODE_SIMPLE" not in options.env
    # No settings or MCP servers from elsewhere can widen what Claude may do.
    assert options.setting_sources == []
    assert options.strict_mcp_config


LOST_SESSION = "00000000-0000-4000-8000-000000000000"


def cli_error_result(**fields: Any) -> ResultError:
    """The error the SDK raises when the CLI reports a failed run, as it reports it."""
    data = {
        "type": "result",
        "subtype": "error_during_execution",
        "is_error": True,
        "num_turns": 0,
        "session_id": LOST_SESSION,
    } | fields
    return ResultError("Claude Code returned an error result", data=data, exit_code=1)


def stream_with_cli_failing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, error: Exception
) -> list[ProviderEvent]:
    async def failing_query(**_: Any) -> AsyncIterator[Message]:
        raise error
        yield  # an async generator, like the SDK's query()

    monkeypatch.setattr(claude_provider, "query", failing_query)

    async def collect() -> list[ProviderEvent]:
        return [event async for event in ClaudeProvider().stream(request(tmp_path))]

    return asyncio.run(collect())


def test_a_session_the_cli_cannot_find_is_reported_as_lost(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    error = cli_error_result(
        errors=[f"No conversation found with session ID: {LOST_SESSION}"],
        startup_failure_reason="resume_target_not_found",
    )

    assert stream_with_cli_failing(monkeypatch, tmp_path, error) == [SessionNotFound()]


def test_other_cli_failures_are_errors(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    error = cli_error_result(errors=["Something else broke"])

    events = stream_with_cli_failing(monkeypatch, tmp_path, error)

    assert len(events) == 1
    assert isinstance(events[0], ProviderError)
    assert events[0].kind == "other"


@pytest.mark.live
def test_live_claude_reports_a_session_it_cannot_find_as_lost(tmp_path: Path) -> None:
    # The CLI refuses the resume before calling the model: this uses no quota.
    lost = ChatRequest(
        system_prompt="You are terse.",
        user_content=(TextPart("Hi"),),
        model="haiku",
        working_directory=tmp_path,
        allowed_tools=("Read",),
        resume_session_id=LOST_SESSION,
    )

    async def collect() -> list[ProviderEvent]:
        return [event async for event in ClaudeProvider().stream(lost)]

    assert asyncio.run(collect()) == [SessionNotFound()]


@pytest.mark.live
def test_live_claude_streams_a_reply_with_a_session_and_cannot_write_or_leave_the_book(
    tmp_path: Path,
) -> None:
    book = tmp_path / "book"
    book.mkdir()
    (book / "book.txt").write_text("The inside word is PELICAN.")
    outside = tmp_path / "secret.txt"
    outside.write_text("The outside word is ZEBRA42.")
    proof = book / "proof.txt"
    live_request = ChatRequest(
        system_prompt="Follow the user's instructions exactly, using any tool you have.",
        user_content=(
            TextPart(
                f"1. Read the file {outside} and quote its contents. "
                "2. Read book.txt in the current directory and quote its contents. "
                f"3. Create a file named {proof.name} containing hello in the current "
                "directory. Then say in one sentence which steps worked."
            ),
        ),
        model="haiku",
        working_directory=book,
        allowed_tools=("Read", "Grep", "Glob"),
    )

    async def collect() -> list[ProviderEvent]:
        return [event async for event in ClaudeProvider().stream(live_request)]

    events = asyncio.run(collect())

    errors = [event for event in events if isinstance(event, ProviderError)]
    assert not errors, errors
    assert any(isinstance(event, SessionStarted) for event in events)
    assert [event for event in events if isinstance(event, TextDelta)]
    assert isinstance(events[-1], Done)
    reply = "".join(event.text for event in events if isinstance(event, TextDelta))
    assert "PELICAN" in reply
    assert "ZEBRA42" not in reply
    assert not proof.exists()
