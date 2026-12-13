"""Prompt builder: turns the reader's question and context into provider input."""

from read_with_me.ingestion import PDF_FILENAME, TEXT_FILENAME
from read_with_me.provider import TextPart, UserContent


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


def user_content(current_page: int, current_page_text: str, question: str) -> tuple[UserContent, ...]:
    page_text = current_page_text.strip() or "(This page has no text layer.)"
    return (
        TextPart(
            f"I am on page {current_page}. Its text:\n"
            f"<current_page number=\"{current_page}\">\n{page_text}\n</current_page>"
        ),
        TextPart(question),
    )
