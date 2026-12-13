---
title: "Read a book in the viewer"
labels: [ready-for-agent]
status: open
---

## Parent

000-spec.md

## What to build

Clicking a book in the sidebar opens it in the center viewer (pdf.js, with text layer), one book at a time. Continuous vertical scroll, zoom in / zoom out / fit-to-width, current page and total pages, and a page-number input to jump. The open book is highlighted in the sidebar. Text on pages is selectable as in a normal document. PDF canvases keep their original colors regardless of theme.

The viewer reports the current page to the backend (debounced) via `PATCH /api/books/{id}` (`last_page`), and a book reopens at its last page — after switching books or restarting the app.

## Acceptance criteria

- [ ] Clicking a book opens it; only one book is open at a time; it is highlighted in the list
- [ ] Continuous vertical scrolling through pages
- [ ] Zoom in, zoom out and fit-to-width work
- [ ] Current page / total pages shown; typing a page number jumps to it
- [ ] Text is selectable via the text layer
- [ ] `last_page` is persisted (debounced) and the book reopens there after switching or restart
- [ ] `PATCH /api/books/{id}` with `last_page` is covered by an API test
- [ ] PDF pages are never recolored by the theme

## Blocked by

- 002 — Add books to the library
