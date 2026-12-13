"""Prompt builder: turns the reader's question and context into provider input."""

from collections.abc import Mapping, Sequence

from read_with_me.ingestion import PDF_FILENAME, TEXT_FILENAME
from read_with_me.provider import ImagePart, TextPart, UserContent
from read_with_me.screenshots import PNG_MEDIA_TYPE
from read_with_me.storage import Artifact, Message

# Keeps a recovery transcript compact: only the latest messages, each cut short.
TRANSCRIPT_MAX_MESSAGES = 40
TRANSCRIPT_MAX_MESSAGE_LENGTH = 2000

# Stands in for the question when the reader sent only artifacts.
NO_QUESTION = "Explain what I selected."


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
    artifacts: Sequence[Artifact] = (),
    images: Mapping[int, bytes] | None = None,
    earlier_messages: Sequence[Message] = (),
) -> tuple[UserContent, ...]:
    """The new message: the current page, the reader's artifacts in order, then the
    question. images holds each screenshot artifact's PNG by artifact id; one missing
    there is mentioned instead of shown. With earlier_messages, a transcript of them
    comes first."""
    page_text = current_page_text.strip() or "(This page has no text layer.)"
    parts: list[UserContent] = [
        TextPart(
            f"I am on page {current_page}. Its text:\n"
            f"<current_page number=\"{current_page}\">\n{page_text}\n</current_page>"
        )
    ]
    picked: list[UserContent] = []
    for artifact in artifacts:
        if artifact.kind == "text" and artifact.text:
            picked.append(TextPart(quote(artifact)))
        elif artifact.kind == "screenshot":
            page = artifact.page_number
            image = (images or {}).get(artifact.id)
            if image is None:
                picked.append(TextPart(f"(My screenshot from page {page} could not be loaded.)"))
            else:
                picked.append(TextPart(f"A screenshot from page {page}:"))
                picked.append(ImagePart(PNG_MEDIA_TYPE, image))
    if picked:
        parts.append(TextPart("I selected these from the book:"))
        parts.extend(picked)
    parts.append(TextPart(question or NO_QUESTION))
    history = transcript(earlier_messages)
    return (TextPart(history), *parts) if history else tuple(parts)


def quote(artifact: Artifact) -> str:
    """A text artifact as a quoted block labeled with its page."""
    return f'<quote page="{artifact.page_number}">\n{artifact.text}\n</quote>'


def transcript(messages: Sequence[Message]) -> str:
    """A compact transcript of earlier messages, for when the provider lost them.

    Empty if there is nothing to tell.
    """
    lines = []
    for message in messages[-TRANSCRIPT_MAX_MESSAGES:]:
        quoted = [_transcript_artifact(a) for a in message.artifacts]
        text = "\n".join([*quoted, _shorten(message.content.strip())]).strip()
        if not text:
            continue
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


def _transcript_artifact(artifact: Artifact) -> str:
    if artifact.kind == "screenshot":
        return f"(Showing a screenshot of p. {artifact.page_number}; the image is not repeated here.)"
    text = " ".join((artifact.text or "").split())
    return f'(Quoting p. {artifact.page_number}: "{_shorten(text)}")'


def _shorten(text: str) -> str:
    if len(text) <= TRANSCRIPT_MAX_MESSAGE_LENGTH:
        return text
    return text[:TRANSCRIPT_MAX_MESSAGE_LENGTH].rstrip() + " […]"
