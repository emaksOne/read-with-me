---
title: "Newly added book is not shown, and no book is open after reload"
labels: [bug]
status: done
---

## Parent

000-spec.md (follow-up to 002 — Add books to the library, 003 — Read a book in the viewer)

## What's wrong

Two related problems with which book is displayed in the viewer:

1. **Adding a book does not show it.** After the reader adds a new book to the library, the viewer does not switch to it. The new book appears in the side panel, but the reader has to click it to see its content.
2. **Reload loses the open book.** After a page reload the viewer is empty, and the reader has to select a book from the side panel again to see its content.

## How to reproduce

1. Open the app with at least one book in the library.
2. Add a new book (upload a PDF).
3. Observe that the viewer keeps showing the previous book (or nothing) instead of the new one.
4. Open a book, then reload the page.
5. Observe that no book is open; the viewer stays empty until a book is picked in the side panel.

## Expected behavior

- Right after a book is added (and ingested), it becomes the active book and its content is shown in the viewer, with its chat tab.
- After a reload, the app reopens the book that was active before the reload (e.g. remembered client-side), falling back to the first book in the library, or the empty state if the library is empty or the remembered book no longer exists (e.g. it was deleted).

## Suspects to check

- Upload handler in `src/read_with_me/static/app.js` / `api.js`: it refreshes the book list but does not select the new book.
- Startup code in `app.js`: the active book is only held in memory and never restored on load.
- Ingestion not finished when the upload response arrives (the book must be selectable/shown once it is ready, and failures from 012 — Clear errors must still show).

## Acceptance criteria

- [x] Adding a book makes it the active book and shows its content in the viewer
- [x] If adding fails or is rejected, the currently open book is unchanged and the error is shown as before
- [x] After reload, the previously active book is opened automatically with its chat tab
- [x] If the remembered book no longer exists (deleted), the app falls back to the first book, or the empty state when the library is empty
- [x] Switching books, deleting a book, search, highlights and chat tabs still behave as before
- [x] Regression check added where feasible (or manual test steps noted)

## Blocked by

None

## Manual test steps

No frontend test harness exists, so verify by hand: add a PDF (it opens at once); add an invalid file (open book unchanged, error shown); reload (same book reopens); delete the open book and reload (first book, or empty state).
