---
title: "Highlight text in the book with colors"
labels: [ready-for-agent]
status: done
---

## Parent

000-spec.md (extends 013 — Text selection becomes an artifact)

## What to build

When the reader selects text, the popup next to the selection gets a second option, **Highlight**, beside "Add to chat". Clicking Highlight opens a small color picker in the popup with several predefined colors (e.g. yellow, green, blue, pink, orange) and a custom color option (native color input). Choosing a color paints the selected passage in that color and clears the selection.

Highlights are stored server-side, scoped per book, drawn over the text layer on the right page, and survive reloads, zoom changes, re-rendering of pages and switching books. The last used color is remembered and offered first. Clicking an existing highlight shows a small popup to change its color or remove it. A highlight never changes the underlying text, so selection, search and "Add to chat" keep working on highlighted text.

Highlights are stored as page number + text-layer ranges (normalized to page size, so they are zoom independent), as one rectangle set per line of the selection. A selection spanning several pages is split into one highlight per page.

API: `POST /api/books/{id}/highlights` (JSON page, rects, text, color), `GET /api/books/{id}/highlights`, `PATCH /api/highlights/{id}` (color), `DELETE /api/highlights/{id}`. Deleting a book removes its highlights.

Out of scope: notes on highlights, listing/exporting highlights, sending highlights to the chat, highlights on scanned pages (no text layer).

## Acceptance criteria

- [ ] Popup on a text selection shows "Add to chat" and "Highlight"; "Add to chat" behaves as before
- [ ] Highlight opens a color choice with several predefined colors and a custom color input
- [ ] Picking a color highlights the selection (all lines, correct page) and clears the selection
- [ ] Multi-line and multi-page selections highlight correctly
- [ ] Highlights persist across reloads and book switches (tested at API level)
- [ ] Highlights stay aligned when zooming and when pages re-render while scrolling
- [ ] Clicking a highlight lets the reader change its color or remove it
- [ ] Last used color is remembered
- [ ] Text selection, find and "Add to chat" still work over highlighted text
- [ ] Highlights are PDF-color-independent of the app theme and readable in light and dark theme
- [ ] Update/delete of a missing highlight returns 404 (tested)
- [ ] Deleting a book removes its highlights (tested)

## Blocked by

- 013 — Text selection becomes an artifact
- 015 — Drag-selecting text sometimes skips the first lines
