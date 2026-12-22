"""Prompt builder: turns the reader's question and context into provider input."""

import json
import re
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
NO_THREAD_QUESTION = "Explain this passage: what does it mean?"

# Starts every message in a thread: a side conversation branched off the main chat.
THREAD_INSTRUCTION = (
    "This is a quick side question, asked in a separate thread about something from "
    "earlier in our conversation. Answer briefly and to the point: a few sentences, "
    "unless more is truly needed."
)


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
    thread: bool = False,
) -> tuple[UserContent, ...]:
    """The new message: the current page, the reader's artifacts in order, then the
    question. images holds each screenshot artifact's PNG by artifact id; one missing
    there is mentioned instead of shown. With earlier_messages, a transcript of them
    comes first. In a thread, the thread instruction comes before the question."""
    page_text = current_page_text.strip() or "(This page has no text layer.)"
    parts: list[UserContent] = [
        TextPart(
            f"I am on page {current_page}. Its text:\n"
            f"<current_page number=\"{current_page}\">\n{page_text}\n</current_page>"
        )
    ]
    picked: list[UserContent] = []
    from_chat = [quote(a) for a in artifacts if a.kind == "chat_text" and a.text]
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
    if from_chat:
        parts.append(TextPart("I quoted this from earlier in our conversation:"))
        parts.extend(TextPart(q) for q in from_chat)
    if thread:
        parts.append(TextPart(THREAD_INSTRUCTION))
    parts.append(TextPart(question or (NO_THREAD_QUESTION if thread else NO_QUESTION)))
    history = transcript(earlier_messages)
    return (TextPart(history), *parts) if history else tuple(parts)


def quote(artifact: Artifact) -> str:
    """A text artifact as a quoted block labeled with its page, or as from the chat."""
    source = 'from="chat"' if artifact.kind == "chat_text" else f'page="{artifact.page_number}"'
    return f"<quote {source}>\n{artifact.text}\n</quote>"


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
    if artifact.kind == "chat_text":
        return f'(Quoting earlier in the chat: "{_shorten(text)}")'
    return f'(Quoting p. {artifact.page_number}: "{_shorten(text)}")'


def _shorten(text: str) -> str:
    if len(text) <= TRANSCRIPT_MAX_MESSAGE_LENGTH:
        return text
    return text[:TRANSCRIPT_MAX_MESSAGE_LENGTH].rstrip() + " […]"


# Up to this many words (and no sentence end inside) a selection is a word or phrase.
PHRASE_MAX_WORDS = 6

LANGUAGE_NAMES = {"uk": "Ukrainian", "en": "English", "ru": "Russian"}

TRANSLATE_SYSTEM_PROMPT = """\
You translate text a reader selected in a book. The source language is whatever the text \
is in. Reply with one JSON object and nothing else: no code fence, no commentary."""

_SENTENCE_END = (".", "!", "?", "…", "。")


def is_word_or_phrase(text: str) -> bool:
    """Short and without a sentence end inside; a trailing mark does not count."""
    stripped = text.strip()
    if len(stripped.split()) > PHRASE_MAX_WORDS:
        return False
    inside = stripped.rstrip("".join(_SENTENCE_END) + " ")
    # A mark ends a sentence only before a space: "3.14" and "U.S.A." do not.
    return re.search(r"[.!?…。]\s", inside) is None


def translate_request(text: str, context: str, target: str, is_phrase: bool) -> str:
    language = LANGUAGE_NAMES[target]
    if not is_phrase:
        return (
            f"Translate this text into {language}.\n<text>\n{text}\n</text>\n"
            'Reply as JSON: {"translation": "<the translation>"}'
        )
    sentence = context or text
    return (
        f"Translate this word or phrase into {language}, twice.\n<text>\n{text}\n</text>\n"
        f"It appears in this sentence:\n<sentence>\n{sentence}\n</sentence>\n"
        'Reply as JSON: {"translation": "<the text translated on its own>", '
        f'"in_context": "<what it means in that sentence, in {language}>"}}'
    )


def parse_translation(reply: str) -> tuple[str, str | None] | None:
    """(translation, in_context) from the model's JSON reply; None if it is not usable."""
    raw = reply.strip()
    if raw.startswith("```"):
        raw = raw.strip("`").removeprefix("json").strip()
    try:
        data = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    translation = data.get("translation")
    in_context = data.get("in_context")
    if not isinstance(translation, str) or not translation.strip():
        return None
    if not isinstance(in_context, str) or not in_context.strip():
        in_context = None
    return translation.strip(), in_context.strip() if in_context else None
