---
title: "Show highlights in text mode"
labels: [ready-for-agent]
status: open
---

## Parent

027-spec-read-on-iphone.md (extends 016 — Highlight text)

## Problem

Highlights are stored as boxes on the PDF page, so text mode, which has no page layout, doesn't show them.

## What to build

Text mode shows the book's existing highlights, in their colours, on the same words as on the Mac. They are read-only on the phone.

## Implementation notes

- Match a highlight's boxes with the word boxes kept by 033; a word counts when most of it is covered.
- Don't change stored highlights.
- A highlight inside a region shown as a picture is drawn over the picture, using the same boxes.

## Out of scope

Creating, recolouring or deleting highlights on the phone. This is a possible follow-up.

## How it works

- **`GET /api/books/{id}/text-mode/pages/{page}/highlights`**: the Mac finds the words (`text_mode/highlight_items.py`), so the mapping is tested over HTTP. Oldest highlight first: `{version, highlights: [{id, color, runs: [[first, last]], pictures: [{item, boxes}]}]}`. Numbers count the page's words and pictures in reading order; `boxes` are fractions of the picture.
- A word counts when at least half of its width is covered by boxes on its line. A formula inside a line is coloured as a whole.
- Where highlights overlap, the newest one shows, which is also the one a click finds on the Mac.
- The colour is the one on white paper, in both themes, with black or white text, whichever is easier to read. Over a picture, whose ink stays black, a dark colour is made lighter.
- The phone asks again when a page is built, when scrolling stops, and when it returns to the app or the Mac is back. Only colours change, so the text stays in place.
- Text that the PDF hides, and headers and footers, aren't in text mode, so neither are their highlights.

## Acceptance criteria

- [x] Highlights made on the Mac appear on the same words in text mode, also across lines and pages
- [x] A highlight over a formula, table or diagram shows on its picture
- [x] Highlighted text is readable in light and dark theme
- [x] Changing text size keeps them in place
- [x] The mapping is tested

## Blocked by

033

## To check on the iPhone

Ticked items were checked in headless Chrome and in WebKit (Playwright) emulating the phone, not in iOS Safari.

1. On the Mac, highlight a few lines of text, some code and words in a diagram, in several colours. Open the same page on the phone: the same words are coloured, without thin lines between them, in both themes.
2. Tap the diagram, pinch and drag. The colours stay on their words and zooming stays smooth.
3. Lock the phone in the middle of a page, recolour or remove a highlight on the Mac, unlock. The change appears and the text doesn't move.
4. Fling through highlighted pages. The momentum doesn't stop and nothing jumps.
