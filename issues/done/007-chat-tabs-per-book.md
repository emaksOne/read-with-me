---
title: "Chat tabs per book"
labels: [ready-for-agent]
status: done
---

## Parent

000-spec.md

## What to build

The right panel shows the current book's chats as tabs. "+" creates a chat named "New chat". Double-clicking a tab renames it. Each tab can be deleted after a confirmation. Each chat has a model dropdown (Sonnet / Opus / Haiku, default Sonnet). The active tab per book is remembered (`active_chat_id` on the book) and restored when returning to the book. Switching books swaps the tab set.

Chats belong to one book; deleting a book now also deletes its chats.

API: `GET /api/books/{id}/chats`, `POST /api/books/{id}/chats`, `PATCH /api/chats/{id}` (title, model), `DELETE /api/chats/{id}`, `PATCH /api/books/{id}` (`active_chat_id`).

## Acceptance criteria

- [ ] Only the current book's chats appear as tabs
- [ ] "+" creates "New chat" with default model Sonnet
- [ ] Double-click renames a tab (persisted)
- [ ] Delete with confirmation removes the chat
- [ ] Model dropdown per chat persists
- [ ] Active chat per book is remembered across book switches and restarts
- [ ] Deleting a book removes its chats (API test)
- [ ] Chat CRUD, rename and model are covered by API tests

## Blocked by

- 003 — Read a book in the viewer
