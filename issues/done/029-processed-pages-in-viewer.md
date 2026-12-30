---
title: "Viewer: Process button, redrawn pages, selectable text, Original / Processed switch"
labels: [ready-for-agent]
status: done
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

- [x] Checked in Chrome on the real book: process, reprocess, error and retry, switch, reload, zoom in and out, dark and light
- [x] Selection, translate popup, highlight (same place in both views), find, "Add to chat", screenshot work on a processed page
- [x] Other books: no new control, unchanged behaviour and no extra requests

## Blocked by

028

## Implementation notes

- `static/processed-page.js` turns a description into pdf.js text content and draws it. `static/processed-pages.js` owns the state, the requests and the controls. Pages of the bundled book get their own `render` and `streamTextContent`, so the detail canvas, find, selection, highlights and chat context need no special code. Other books' documents are not touched.
- `createProcessedPages()` calls `onPageDrawn({ description, pageView })` after each drawing, in both views. The audio player (030) is built on it.
- `box-sizing: border-box` made every page of every book 18 px narrower than pdf.js expects: the picture was rescaled (a bit blurry) and the text layer and find marks drifted right and down (noted in done/024). Pages now use `content-box`.
- If the find bar is open when a page finishes, its count is cleared; Enter searches again. Searching at once would scroll away from the reader's place.
- In the dark theme a processed page gets the same recoloring as any other page, so photos lose their colors (known since 024).
- A 409 shows as "Processing…" and the page is checked every 3 s until the new result appears. After 3 minutes without one there is an error with Retry.
- If the page was processed again in another tab, the image of the old version is a 404. The tab then loads the new description, and draws the picture and the text again.
