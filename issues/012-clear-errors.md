---
title: "Clear errors"
labels: [ready-for-agent]
status: open
---

## Parent

000-spec.md

## What to build

Assistant failures appear inline in the chat without breaking the app. ClaudeProvider maps SDK failures to error kinds: `not_logged_in` (message: run `claude` and log in), `usage_limit` (with reset time when available), `other`. The chat service emits an SSE `error` event and persists the assistant message with status `error` and its `error_kind` (keeping any partial text). The failed user message stays in history so the reader can resend.

## Acceptance criteria

- [ ] `not_logged_in` shows an inline message telling the reader to run `claude` and log in
- [ ] `usage_limit` shows an inline message including the reset time when provided
- [ ] Any other failure shows an inline error; the app keeps working and the lock is released
- [ ] SSE `error` events carry kind, message and optional reset time (tested with FakeProvider)
- [ ] Error status and kind are persisted and shown when history reloads (tested)
- [ ] The user message remains in history after a failure

## Blocked by

- 008 — Ask a question and get a streamed reply
