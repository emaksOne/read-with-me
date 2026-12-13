---
title: "Delete a book"
labels: [ready-for-agent]
status: done
---

## Parent

000-spec.md

## What to build

Each book in the sidebar has a delete action. A confirmation dialog warns that the book and its chats will be removed. Deleting removes the book record and its whole directory (PDF, text file, and later screenshots). Cascade to chats, messages and artifacts is extended by tickets 007, 013 and 014 as those exist.

If the deleted book was open, the viewer clears.

API: `DELETE /api/books/{id}`.

## Acceptance criteria

- [ ] Delete action with a confirmation dialog; cancelling keeps the book
- [ ] After delete, the book is gone from `GET /api/books` and `GET /api/books/{id}` returns 404
- [ ] The book's directory is removed from disk
- [ ] Deleting the open book clears the viewer
- [ ] Storage enforces cascading deletes via foreign keys so later tables are covered automatically

## Blocked by

- 002 — Add books to the library
