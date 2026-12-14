---
title: "Spec: Default table-of-contents bookmark created when a book is added"
labels: [ready-for-agent]
status: open
---

## Parent

000-spec.md (extends 002 — Add books to library, 019 — Bookmarks)

## Problem Statement

Every book I read has a table of contents, and it is the page I return to most: to see the structure, or to jump to a chapter. Today I have to scroll back to it or search for it by hand, or remember to bookmark it myself after every upload. The same is true for the books already in my library.

## Solution

When a book is added, the app looks for its table-of-contents page. If it finds one, it creates a bookmark on that page automatically, named **`table-content`**. If it finds none, nothing is created — no bookmark, no error, no warning; adding the book behaves exactly as it does today.

This bookmark is a *default bookmark*: it appears in the corner control and the sidebar Bookmarks list like any other (displayed `table-content | page P`, sorted by page, click to jump), but it **cannot be renamed or deleted**. Its Rename and Delete actions are not offered.

Books **already in the library** get the same bookmark through a one-time back-fill (see below), so old and new books behave alike.

## User Stories

### Creation on add
1. As a reader, I want a `table-content` bookmark created automatically when I add a book that has a table of contents, so that I can jump to it right away.
2. As a reader, I want a book without a recognisable table of contents to be added normally, so that a missing contents page never blocks or complicates adding a book.
3. As a reader, I want no empty, placeholder or guessed bookmark when no table of contents is found, so that the list only holds real places.
4. As a reader, I want the bookmark to sit on the page where the table of contents starts, so that jumping lands on the first contents page.
5. As a reader, I want at most one `table-content` bookmark per book, so that the list is not cluttered.

### Protection
6. As a reader, I want the `table-content` bookmark to be non-deletable, so that I can always count on it being there.
7. As a reader, I want it to be non-renameable, so that its name always says what it is.
8. As a reader, I want the Rename and Delete actions hidden for it in both the corner control and the sidebar list, so that I am not offered actions that fail.
9. As a reader, I want it to still be shown, clickable and sorted by page like other bookmarks, so that it feels like part of the same list.
10. As a reader, I want it to be visually distinguishable as a built-in bookmark (e.g. a small lock or "default" marker), so that I understand why it has no menu.
11. As a reader, I want the server to refuse to rename or delete it even if called directly, so that the protection does not depend on the UI.

### Interaction with other bookmarks
12. As a reader, I want the corner control on the table-of-contents page to show `table-content` with no "Create a bookmark" option, since a page holds at most one bookmark.
13. As a reader, I want my own bookmarks' default numbering (`bookmark N`) to be unaffected by `table-content`, so that numbering stays as in 019.
14. As a reader, I want deleting the book to delete this bookmark too, so that no orphans remain.

### Back-fill of existing books
15. As a reader, I want books I added before this change to get their `table-content` bookmark too, so that my whole library behaves the same.
16. As a reader, I want the back-fill to run on its own (no button, no manual step), so that I don't have to do anything after updating.
17. As a reader, I want the back-fill to run only once per book, so that a bookmark is never recreated after the book is processed.
18. As a reader, I want a book that already has a bookmark on the contents page (one I made myself) to keep it untouched, so that the back-fill never overwrites or renames my data.
19. As a reader, I want a book with no detectable contents page to be skipped silently, so that the back-fill never produces errors or placeholders.
20. As a reader, I want one broken or unreadable book not to stop the back-fill for the others, so that a single bad file doesn't block the library.
21. As a reader, I want the back-fill not to delay app start noticeably, so that opening the app stays fast.

## Implementation Decisions

- **Domain**: a Bookmark gains a *default* flag (system-created, protected). Only the table-of-contents bookmark uses it for now; the flag is generic so later default bookmarks can reuse it. The stored name is `table-content`; the displayed label stays `<name> | page P`.
- **Storage**: add a boolean column to the existing bookmarks table (migration for existing databases, defaulting to false so existing bookmarks stay user bookmarks). The unique (book, page) constraint and cascade-on-book-delete from 019 are unchanged.
- **Detection (assumption to confirm in grilling)**: detection runs inside ingestion, on the already extracted page texts, so no new parsing pass or dependency is needed. A page counts as the table of contents when its text has a contents heading ("Contents", "Table of Contents", case-insensitive, as a heading line near the top of the page) and looks like a list of entries with page numbers. Only the first pages of the book are scanned (bounded, e.g. the first 20 pages or 10 % of the book, whichever is larger). The first matching page wins. The PDF's embedded outline/bookmarks tree is *not* used because it lists chapters, not the contents page itself. Books with no text layer (scanned) never match — they are skipped silently.
- **Creation point**: ingestion, right after the book record and files are stored. Bookmark creation failing must not fail the upload: log a warning and return the book without the bookmark. Detection errors are treated the same as "not found".
- **Protection (server-enforced)**: rename and delete of a default bookmark return a clear 4xx error (409 or 403 — pick one and use it for both) and leave it unchanged. A user create on the TOC page still returns 409 as in 019. Responses carry a `default` (or `protected`) field so the frontend can hide the menu.
- **Frontend**: the bookmarks module hides Rename/Delete for default bookmarks in the corner control and sidebar rows; the corner control shows the name as plain text (no menu opens). Clicking a sidebar row still jumps to the page. Styled with existing theme variables for light and dark.
- **Back-fill**: reuses the same detection function as ingestion, run over the stored extracted text (`book.txt`, split on the `=== Page N ===` headers) — the PDF is not re-parsed. It runs once at app start, after the schema migration, in the background so start-up is not blocked.
  - *Run once per book*: record that a book has been checked (a boolean "toc checked" marker on the book row, defaulting to unchecked for existing rows; newly ingested books are marked checked at ingestion). Books marked checked are skipped on later starts, so a bookmark is never recreated, and books without a contents page aren't rescanned every start.
  - *Conflicts*: if the detected page already holds a user bookmark, leave it as is and just mark the book checked (one bookmark per page wins; the user's bookmark is not converted into a default one).
  - *Failures*: a missing/unreadable text file or any error for one book is logged as a warning, and that book is left unchecked so it is retried on the next start; other books continue.
  - *Idempotent*: running it twice produces the same result.

## Testing Decisions

- **Seam**: the HTTP API through the existing FastAPI test client — add a book, then list its bookmarks. Frontend behaviour is verified by running the app, as in 019.
- **Back-fill seam**: start the app (test client lifespan) against a storage/books directory that already holds books added before the migration, then list their bookmarks. Test setup writes the book rows and `book.txt` directly to simulate pre-existing books.
- **Test fixtures**: the shared helpers build PDFs; add a helper that builds a small PDF whose early page has a "Contents" heading with entries and page numbers, and use the existing no-contents PDFs for the negative case.
- **Cases to cover**:
  - adding a book with a contents page yields exactly one bookmark, `table-content | page P`, with P the contents page
  - adding a book without a contents page yields no bookmarks and still succeeds
  - a scanned (no text layer) book yields no bookmarks and still succeeds
  - a heading "Contents" appearing only deep in the book (outside the scanned range) is ignored
  - rename and delete of the default bookmark are rejected and the bookmark is unchanged
  - creating a user bookmark on the contents page returns 409
  - the next user bookmark is still `bookmark 1 | page P` (default does not affect numbering)
  - the bookmark persists across an app restart and is removed with its book
  - a failure while creating the bookmark does not fail the upload
  - back-fill: an existing book with a contents page gets `table-content | page P` after app start; one without gets nothing
  - back-fill runs once: a second app start does not duplicate the bookmark, and a book checked with no result is not rescanned
  - back-fill leaves a user bookmark on the contents page untouched
  - back-fill skips a book with a missing/unreadable text file without affecting other books, and retries it on the next start
  - an app start with no existing books or only checked books changes nothing
- **Prior art**: the bookmarks API tests from 019 and the ingestion tests from 002.

## Out of Scope

- Parsing the contents page into clickable chapter entries
- Using the PDF's embedded outline tree
- OCR for scanned books
- A manual "re-scan" or "re-run back-fill" action
- Letting the user rename, delete, or re-point the default bookmark
- Other default bookmarks (cover, index, …)
- Manual "find table of contents" action

## Further Notes

- Detection is heuristic and will miss some books; a miss is by design silent. If it proves too weak, a follow-up can add the outline-tree fallback.
- Story 12 is deliberately a consequence of the one-bookmark-per-page rule from 019, not new behaviour.

## Acceptance criteria

- [ ] Adding a book with a table of contents creates exactly one `table-content | page P` bookmark on the first contents page
- [ ] Adding a book without one (or a scanned book) creates no bookmark and succeeds
- [ ] Books already in the library get the same bookmark automatically on the next app start (tested)
- [ ] Back-fill runs once per book, never overwrites a user bookmark, and one failing book doesn't stop the rest (tested)
- [ ] The default bookmark shows in the corner control and sidebar list, sorted by page, and jumps on click
- [ ] Rename and Delete are not offered for it in the corner control or the sidebar
- [ ] Rename/delete of it via the API is rejected and leaves it unchanged (tested)
- [ ] User numbering (`bookmark N`) is unaffected (tested)
- [ ] It persists across restart and is removed with its book (tested)
- [ ] A bookmark-creation failure never fails the upload (tested)
- [ ] Looks right in light and dark theme
