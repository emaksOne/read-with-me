"""ClaudeProvider: the SDK options it runs Claude with, and an opt-in live smoke test."""

import asyncio
from pathlib import Path

import pytest

from read_with_me.claude_provider import ClaudeProvider, claude_options
from read_with_me.provider import (
    ChatRequest,
    Done,
    ProviderError,
    ProviderEvent,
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
