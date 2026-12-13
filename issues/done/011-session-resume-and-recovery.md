---
title: "Follow-ups that survive a lost session"
labels: [ready-for-agent]
status: done
---

## Parent

000-spec.md

## What to build

Each chat remembers the whole conversation. The provider's session id (from the `session` event) is stored on the chat and passed as the resume id on the next message. If resuming fails (e.g. the session was cleaned up), the chat service retries once without a resume id, prepending a compact transcript of the chat's prior messages to the prompt, and stores the new session id. Old chats never become unusable.

## Acceptance criteria

- [ ] Session id from the provider is stored on the chat (tested via observable behaviour)
- [ ] Next message passes the stored id as resume (asserted on FakeProvider requests)
- [ ] When resume fails, exactly one retry happens without resume, with a transcript of prior messages in the prompt (tested)
- [ ] The new session id replaces the old one after recovery
- [ ] The user sees one normal reply; the failed resume attempt is not surfaced as an error

## Blocked by

- 008 — Ask a question and get a streamed reply
