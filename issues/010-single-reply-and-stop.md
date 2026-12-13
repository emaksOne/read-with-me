---
title: "One reply at a time, with a Stop button"
labels: [ready-for-agent]
status: open
---

## Parent

000-spec.md

## What to build

Only one reply may be in progress across the whole app. The chat service holds a global single-flight lock; a second send while one is streaming gets 409. `GET /api/status` reports whether a reply is in progress so the UI can disable Send in every chat, across tabs and after reloads. In the streaming chat a Stop button replaces Send; `POST /api/replies/stop` cancels the reply and the partial text is kept as an assistant message with status `stopped`.

## Acceptance criteria

- [ ] Concurrent send returns 409 while a reply is streaming (tested with a slow FakeProvider stream)
- [ ] `GET /api/status` reflects in-progress state (tested)
- [ ] Send is disabled in all chats while a reply streams, including after a page reload
- [ ] Stop button replaces Send in the streaming chat
- [ ] Stop cancels the provider stream; partial text is persisted with status `stopped` (tested)
- [ ] Lock is always released after done, error or stop

## Blocked by

- 008 — Ask a question and get a streamed reply
