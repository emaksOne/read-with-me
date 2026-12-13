---
title: "Ask a question and get a streamed reply (tracer bullet)"
labels: [ready-for-agent]
status: done
---

## Parent

000-spec.md

## What to build

The reader types a question in the active chat and presses Enter (Shift+Enter for newline); the assistant's reply streams in token by token, and the conversation persists.

End-to-end path:
- **ChatProvider interface**: `stream(request)` → async iterator of events `text_delta`, `session`, `done`, `error(kind, message, reset_at?)`; request carries system prompt, user content (text + images), model, working directory, allowed tools, optional resume session id; cancellation via task cancellation.
- **FakeProvider** (test-only): records requests, replays scripted events (deltas, session id, errors, slow streams).
- **ClaudeProvider** on `claude-agent-sdk` using the subscription login: working directory = book's folder; allowed tools Read, Grep, Glob, plus WebSearch/WebFetch when web search is on; Bash/Write/Edit etc. disallowed; non-interactive permission mode; never "bare" mode.
- **Prompt builder**: system prompt with role, book title, where the book files are (PDF + page-marked text file), "cite page numbers", read-only context; user turn with the current page text and the question.
- **Chat service**: persists user message, builds prompt, streams provider events to the client as SSE, persists the assistant message, auto-names a "New chat" from the first ~40 characters of the first message.
- `POST /api/chats/{id}/messages` with `{content, current_page, current_page_text}` → SSE `text`, `session`, `done`, `error`. Current page text comes from pdf.js in the browser.
- `GET /api/chats/{id}/messages` returns history; chat panel renders it (plain text for now).
- Opt-in `live` pytest smoke test for ClaudeProvider, skipped by default.

## Acceptance criteria

- [ ] Enter sends, Shift+Enter inserts a newline
- [ ] Reply streams into the chat as SSE `text` events and ends with `done`
- [ ] User and assistant messages persist and reload with the chat
- [ ] First message auto-renames "New chat" to its first ~40 characters (renamed chats are untouched)
- [ ] FakeProvider-based tests assert the request contains: book title, current page text, the question, chosen model, book folder as working directory
- [ ] Allowed tools are Read/Grep/Glob + WebSearch/WebFetch with web search on, and exclude web tools with it off (tested)
- [ ] ClaudeProvider uses subscription auth (no bare mode) and disallows shell/write tools
- [ ] `live`-marked smoke test checks streaming, a returned session id, and that a disallowed tool is not used; skipped by default

## Blocked by

- 007 — Chat tabs per book
