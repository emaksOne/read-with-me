---
title: "Spec: Bookmarks — one named bookmark per PDF page"
labels: [ready-for-agent]
status: open
---

## Parent

000-spec.md (extends 003 — Read book in viewer, 005 — Layout and theme)

## Problem Statement

When I read a long book I keep wanting to mark places I'll come back to: a key definition, a diagram, the start of a chapter. Today the only thing the app remembers is the last page I was on, so everything else is found again by scrolling or searching. I want to drop a named marker on a page, see all my markers for the book in one list, and jump to any of them.

## Solution

A bookmark belongs to one page of one book, and a page holds at most one bookmark.

- **Corner control** — at the top-left corner of the viewer's page area, a single control follows the current page (the page number shown in the toolbar). If the page has no bookmark it reads **"Create a bookmark"**; clicking it creates one immediately. If the page has a bookmark it shows that bookmark's name; clicking it opens a small menu with **Rename** and **Delete**.
- **Naming** — a new bookmark is named `bookmark N | page P`, where P is the page and N is one more than the highest default number already used in that book. The displayed name is always `<name> | page P`. Renaming edits only the `<name>` part; the ` | page P` suffix is fixed.
- **Bookmarks list** — in the left sidebar, below the book list, a **Bookmarks** section lists the open book's bookmarks sorted by page. Clicking a row jumps to that page. Each row offers the same Rename / Delete menu. The section is hidden when no book is open and says "No bookmarks yet" when the open book has none.
- Bookmarks are stored on the server, so they survive reloads and restarts, and deleting a book deletes its bookmarks.

## User Stories

### Creating
1. As a reader, I want a "Create a bookmark" control in the corner of the page area, so that I can mark the page I'm on without leaving the page.
2. As a reader, I want one click to create the bookmark, so that marking a page is instant.
3. As a reader, I want the new bookmark named `bookmark N | page P` automatically, so that I don't have to think of a name.
4. As a reader, I want N to be the highest default number in this book plus one, so that default names are unique and don't collide after deletions.
5. As a reader, I want only one bookmark per page, so that a page is never marked twice.
6. As a reader, I want the control to follow the page I'm currently on while I scroll, so that it always refers to what I'm looking at.
7. As a reader, I want the control to show the existing bookmark's name when the current page already has one, so that I can see at a glance the page is marked.
8. As a reader, I want the control to go back to "Create a bookmark" when I scroll to an unmarked page, so that I can mark it.

### Managing
9. As a reader, I want to click the bookmark name in the corner to get Rename and Delete, so that I can manage it where I see it.
10. As a reader, I want to rename a bookmark, so that its name says what it marks.
11. As a reader, I want the ` | page P` suffix to stay fixed when I rename, so that I always know which page a bookmark is on.
12. As a reader, I want the rename field to hold only the name part, so that I don't retype or break the suffix.
13. As a reader, I want an empty or whitespace-only name to be rejected, so that a bookmark never ends up unnamed.
14. As a reader, I want surrounding spaces trimmed and the name capped at 60 characters, so that the list stays tidy.
15. As a reader, I want to delete a bookmark without a confirmation dialog, so that cleaning up is quick, knowing I can recreate it with one click.
16. As a reader, I want a deleted bookmark's number to be reusable only if it was the highest, so that I'm not surprised by numbering.
17. As a reader, I want to be able to close the menu by clicking elsewhere or pressing Escape, so that I can back out.

### Listing and navigating
18. As a reader, I want a Bookmarks section in the left sidebar under the book list, so that all my bookmarks for this book are in one place.
19. As a reader, I want the list sorted by page, so that it reads like a table of contents.
20. As a reader, I want to click a bookmark in the list to jump to its page, so that I can return to marked places quickly.
21. As a reader, I want to rename or delete from the list rows with the same menu, so that I don't need to navigate to the page first.
22. As a reader, I want the list to show only the open book's bookmarks, so that other books don't clutter it.
23. As a reader, I want the list to update immediately when I create, rename or delete a bookmark, so that it never shows stale data.
24. As a reader, I want the list to show "No bookmarks yet" for a book without any, so that the empty state is clear.
25. As a reader, I want the Bookmarks section hidden when no book is open, so that the sidebar stays clean.
26. As a reader, I want long bookmark names truncated with an ellipsis in the list, so that the sidebar layout doesn't break.

### Persistence
27. As a reader, I want bookmarks to survive reloads and restarts, so that I never lose them.
28. As a reader, I want switching books to show that book's bookmarks, so that each book keeps its own set.
29. As a reader, I want deleting a book to delete its bookmarks, so that no orphans remain.

### Appearance
30. As a reader, I want the control and list to look right in light and dark themes, so that they're readable in both.
31. As a reader, I want the corner control not to cover the page text, so that reading isn't obstructed.
32. As a reader, I want the control hidden when no book is open, so that the empty viewer stays clean.

## Implementation Decisions

- **Domain**: a *Bookmark* has a book, a page number, a user-chosen name, and a creation time. The displayed label is derived: `<name> | page <page>`. The page suffix is never stored in the name.
- **Storage**: a new bookmarks table in the existing SQLite store, with a unique constraint on (book, page) to enforce one bookmark per page, and removal when its book is removed (same lifecycle as highlights). The page is validated against the book's page count using the existing page-range check.
- **Default naming**: the server picks the default name when the client creates a bookmark without a name. It scans the book's existing names that match the default pattern `bookmark <int>` and uses max + 1 (1 if none). User-chosen names that don't match the pattern are ignored for numbering.
- **Name rules (server-enforced)**: trimmed; must be non-empty after trimming; max 60 characters; a rename containing only the name part. Violations return a validation error and leave the bookmark unchanged.
- **API contract** (mirrors the highlights API):
  - create a bookmark for a book (body: page; optional name) → 201 with the bookmark; a second bookmark on the same page → 409; a page outside the book → the existing page-out-of-range error
  - list a book's bookmarks, sorted by page ascending
  - rename a bookmark (body: name) → updated bookmark; missing → 404
  - delete a bookmark → 204; missing → 404
  - A bookmark in responses carries id, book id, page, name, and the display label.
- **Frontend**: a new bookmarks module alongside the highlights module. It owns the corner control, the Rename/Delete menu (shared by control and list rows), and the sidebar list. It listens to the viewer's current-page changes, and calls the viewer's existing go-to-page for navigation. The sidebar list is rendered below the library list and re-rendered on create/rename/delete and on book switch.
- **Rename UX**: inline text field holding only the name part, with the fixed ` | page P` suffix displayed beside it; Enter saves, Escape cancels, empty input is not accepted.
- **Theming**: styled with the existing theme variables so it works in light and dark mode, following how the toolbar and highlight popups are styled.
- No confirmation dialog on bookmark delete.

## Testing Decisions

- **Seam**: the HTTP API through the existing FastAPI test client — the same seam as highlights, books and chats. This is the only seam. Frontend behaviour is not covered by automated tests, consistent with the rest of the app; it is verified by running the app.
- **What makes a good test**: assert on external behaviour only — request in, response and subsequent list out, including across an app restart. Don't assert on table layout or helper functions.
- **Cases to cover**:
  - create returns the default name `bookmark 1 | page P` label for the first bookmark and increments with later ones
  - numbering uses highest + 1 after a delete, ignores custom names, and is per book
  - a second bookmark on the same page is rejected (409) and the first is untouched
  - a page outside the book is rejected
  - list returns only that book's bookmarks, sorted by page
  - rename changes the name, keeps the page suffix in the label, trims whitespace, and rejects empty or over-60-character names
  - rename/delete of a missing bookmark returns 404
  - bookmarks persist across an app restart
  - deleting a book removes its bookmarks
- **Prior art**: the highlights API tests (create/list/update/delete, 404s, persistence across restart, cascade on book delete), using the shared helpers for adding a book and the fake provider.

## Out of Scope

- Notes or descriptions on bookmarks beyond the name
- More than one bookmark per page
- Bookmarking a position within a page
- Reordering bookmarks manually, folders, tags or colors
- Exporting or importing bookmarks
- Sending bookmarks to the chat or letting the assistant read them
- Keyboard shortcuts for creating bookmarks
- Confirmation on delete or undo

## Further Notes

- The corner control and the existing page indicator both depend on the viewer's current page; the bookmarks module should reuse that single source rather than computing its own.
- The sidebar currently shows only the book list; this adds the first section below it, so the sidebar's scrolling and resize behaviour should still work with the extra content.

## Acceptance criteria

- [ ] Corner control shows "Create a bookmark" on an unmarked page and the bookmark name on a marked one, following scroll
- [ ] Clicking "Create a bookmark" creates `bookmark N | page P` immediately
- [ ] Clicking an existing bookmark offers Rename and Delete; Escape or an outside click closes the menu
- [ ] Rename edits only the name part; suffix stays fixed; empty names are rejected; names are trimmed and capped at 60 characters
- [ ] Delete removes the bookmark at once with no confirm
- [ ] Sidebar Bookmarks section lists the open book's bookmarks by page, jumps on click, offers the same menu, shows an empty state, and is hidden with no book open
- [ ] One bookmark per page (second create on the same page → 409, tested)
- [ ] Default numbering is highest + 1 per book (tested)
- [ ] Bookmarks persist across restart (tested) and are removed with their book (tested)
- [ ] Rename/delete of a missing bookmark returns 404 (tested)
- [ ] Looks right in light and dark theme
