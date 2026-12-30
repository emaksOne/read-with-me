---
title: "Viewer: Process button, redrawn pages, selectable text, Original / Processed switch"
labels: [ready-for-agent]
status: open
---

## Parent

026-portuguese-book-spec.md. Branch `portuguese-book` only, never `main`. Read the spec first: its decisions, testing rules and out-of-scope list apply here.

## What to build

User stories 11-39 in the viewer, on the API of 028. For the bundled book only.

- Toolbar: **Process** (becomes **Reprocess** on a processed page) acts on the current page, shows progress per page, keeps running while the reader scrolls, chats or opens another book, and shows a clear error with a way to retry. A 409 is not shown as a failure.
- **Original / Processed** switch, only on processed pages. Default Processed; the choice per page is kept in local storage.
- Processed view: the cleaned image, then the runs as real text in Avenir Next (500, bold 700) on the page's canvas at screen resolution, so it is sharp at any zoom, including the extra detail canvas pdf.js adds at high zoom, and captured by screenshots. Each run is scaled horizontally to fit `x0`..`x1`.
- Text: supply the lines as pdf.js text content for the page (the text layer uses `streamTextContent`, find and the chat context use `getTextContent`). Selection, find, highlights, translation and chat context then use their existing code. Both views have the same text layer.
- Finishing a page updates it in place: scroll position, zoom and current page stay.
- Dark theme: a processed page must be readable and must not flash white. See the notes in done/024.

## Acceptance criteria

- [ ] Checked in Chrome on the real book: process, reprocess, error and retry, switch, reload, zoom in and out, dark and light
- [ ] Selection, translate popup, highlight (same place in both views), find, "Add to chat", screenshot work on a processed page
- [ ] Other books: no new control, unchanged behaviour and no extra requests

## Blocked by

028
