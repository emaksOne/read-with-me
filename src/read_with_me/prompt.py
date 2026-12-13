"""Prompt builder: turns the reader's question and context into provider input."""

from collections.abc import Sequence

from read_with_me.ingestion import PDF_FILENAME, TEXT_FILENAME
from read_with_me.provider import TextPart, UserContent
from read_with_me.storage import Message

# Keeps a recovery transcript compact: only the latest messages, each cut short.
TRANSCRIPT_MAX_MESSAGES = 40
TRANSCRIPT_MAX_MESSAGE_LENGTH = 2000


def system_prompt(book_title: str) -> str:
    return f"""\
You are a reading companion. The reader is reading the book "{book_title}" and asks you \
questions about it.

The book's files are in your current working directory:
- {PDF_FILENAME}: the original PDF.
- {TEXT_FILENAME}: its text, page by page. Each page starts with a "=== Page N ===" line, \
so search results in it tell you the page they come from.

Search and read the book whenever the answer needs more than the page the reader is on, \
for example to connect ideas across chapters. When you use material from the book, cite \
the page numbers (e.g. "p. 42") so the reader can check them.

You only have read-only access: you can read and search the book's files, and the web if \
it is available to you. You cannot run commands or change files, and you have no access \
outside the book's folder. Answer in the language of the question."""


def user_content(
    current_page: int,
    current_page_text: str,
    question: str,
    *,
    earlier_messages: Sequence[Message] = (),
) -> tuple[UserContent, ...]:
    """The new message; with earlier_messages, a transcript of them comes first."""
    page_text = current_page_text.strip() or "(This page has no text layer.)"
    parts = (
        TextPart(
            f"I am on page {current_page}. Its text:\n"
            f"<current_page number=\"{current_page}\">\n{page_text}\n</current_page>"
        ),
        TextPart(question),
    )
    history = transcript(earlier_messages)
    return (TextPart(history), *parts) if history else parts


def transcript(messages: Sequence[Message]) -> str:
    """A compact transcript of earlier messages, for when the provider lost them.

    Empty if there is nothing to tell.
    """
    lines = []
    for message in messages[-TRANSCRIPT_MAX_MESSAGES:]:
        text = message.content.strip()
        if not text:
            continue
        if len(text) > TRANSCRIPT_MAX_MESSAGE_LENGTH:
            text = text[:TRANSCRIPT_MAX_MESSAGE_LENGTH].rstrip() + " […]"
        speaker = "Reader" if message.role == "user" else "You"
        if message.status != "complete":
            speaker += " (cut off)"
        lines.append(f"{speaker}: {text}")
    if not lines:
        return ""
    omitted = "Earlier messages are left out. " if len(messages) > TRANSCRIPT_MAX_MESSAGES else ""
    return (
        "We talked before in this chat, but that conversation is no longer available to "
        f"you. {omitted}Here is a transcript of it, for context:\n"
        "<transcript>\n" + "\n\n".join(lines) + "\n</transcript>"
    )
