"""Find a book's table-of-contents page in its extracted page texts."""

import math
import re

TOC_BOOKMARK_NAME = "table-content"
# Only the start of the book is scanned: the first 20 pages or 10 % of the book, whichever is larger.
MIN_SCANNED_PAGES = 20
SCANNED_FRACTION = 0.10
# The heading must be one of the first few non-empty lines of the page.
_HEADING_WINDOW = 5
_MIN_ENTRIES = 3

_HEADING = re.compile(r"(table\s+of\s+)?contents", re.IGNORECASE)
# An entry is either some words ending in a page number (optionally after dot leaders), or,
# for ebooks whose entries are links without page numbers, words led by a section number
# ("1.1.2 Roots of ..."), or by "Part"/"Chapter"/"Appendix" and a number or letter.
_ENDS_IN_PAGE = re.compile(r"(?=.*[^\W\d_]).*\S[\s.·…]*\s\d{1,4}")
_LEADS_WITH_SECTION = re.compile(
    r"(\d+(\.\d+)*\.?|(part|chapter|appendix)\s+[\dA-Z]+)\s+(?=.*[^\W\d_])\S.*", re.IGNORECASE
)


def find_toc_page(page_texts: list[str]) -> int | None:
    """The 1-based number of the first page that is a table of contents, or None."""
    scanned = max(MIN_SCANNED_PAGES, math.ceil(len(page_texts) * SCANNED_FRACTION))
    for number, text in enumerate(page_texts[:scanned], 1):
        if _is_toc_page(text):
            return number
    return None


def _is_toc_page(text: str) -> bool:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    heading_at = next(
        (
            index
            for index, line in enumerate(lines[:_HEADING_WINDOW])
            if _HEADING.fullmatch(line.strip(" :.-—–"))
        ),
        None,
    )
    if heading_at is None:
        return False
    entries = [line for line in lines[heading_at + 1 :] if _is_entry(line)]
    return len(entries) >= _MIN_ENTRIES


def _is_entry(line: str) -> bool:
    return bool(_ENDS_IN_PAGE.fullmatch(line) or _LEADS_WITH_SECTION.fullmatch(line))
