---
title: "Text selection becomes an artifact"
labels: [ready-for-agent]
status: open
---

## Parent

000-spec.md

## What to build

While reading, the reader selects text and a small "Add to chat" popup appears next to the selection (it disappears when the selection clears or they click elsewhere). Clicking it creates a pending text artifact (with page number) in the active chat — creating a chat if the book has none — opens the chat panel if hidden, and focuses the input.

Pending artifacts are stored server-side, scoped per chat, shown as removable chips (✕) in the chat input, and survive reloads and tab switches. Several can be attached; sending with an empty or short question is allowed. On send, all of the chat's pending artifacts attach to the new user message and go into the prompt as quoted blocks labeled with page numbers.

Sent artifacts appear inside the user's message bubble as quote blocks with their page number; clicking the page number jumps the viewer there. Sent artifacts cannot be deleted. A failed message keeps its artifacts. Deleting a book removes its artifacts.

API: `POST /api/chats/{id}/artifacts` (JSON text + page), `GET /api/chats/{id}/artifacts?pending=true`, `DELETE /api/artifacts/{id}` (409 once sent); messages endpoint returns artifacts with each message.

## Acceptance criteria

- [ ] Popup appears on mouseup over the text layer with a non-empty selection, and hides otherwise
- [ ] "Add to chat" creates a text artifact with page number in the active chat (creating a chat if none), opens the chat panel, focuses the input
- [ ] Pending chips are per chat, removable with ✕, persist across reloads
- [ ] Sending with only artifacts (empty question) works
- [ ] On send, pending artifacts attach to the message (tested); prompt contains them as quoted blocks with page numbers (asserted on FakeProvider)
- [ ] Deleting a sent artifact returns 409 (tested)
- [ ] Sent artifacts render in the bubble with page number; clicking jumps the viewer
- [ ] Failed message keeps its artifacts
- [ ] Deleting a book removes its artifacts (tested)

## Blocked by

- 008 — Ask a question and get a streamed reply
