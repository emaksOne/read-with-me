---
title: "Chat scroll jumps while a reply is generated; it should stay where the reader left it"
labels: [bug]
status: open
---

## Parent

000-spec.md (follow-up to 008 — Ask and stream reply, 009 — Rich reply rendering, 010 — Single reply and stop)

## What's wrong

While a reply is being generated, the chat scrolls on its own. When the reader scrolls up to re-read earlier messages (or the reader's own question) during generation, the view is pulled down again as new text arrives, so the reader cannot read anything else until the reply finishes.

## How to reproduce

1. Open a book and ask a question that produces a long reply.
2. While the reply streams, scroll up in the chat.
3. Observe that the chat keeps moving (or snaps back down) as new text arrives.

## Expected behavior

- Generating a reply never changes the chat's scroll position on its own. Whatever position the reader has stays exactly as it is while text streams in, and when the reply finishes.
- This holds for every part of the reply, including re-rendering of markdown, code blocks and math as text arrives.
- Sending a message may still bring the reader's new message into view (that is the reader's own action, not the generation); the position must not change after that.

## Suspects to check

- `renderReply` in `src/read_with_me/static/conversation.js`: re-renders the whole reply and calls `scrollToBottom()` when the reader was near the bottom ("follow" behaviour).
- The `scrollToBottom()` calls after a reply is saved or the list is re-rendered (end of the chat render and `send()`), which may also move the view when a reply completes.
- Re-rendering the reply bubble (`innerHTML` replacement) can shift the scroll position by itself when content above the viewport changes height; check whether scroll anchoring needs to be preserved.

## Acceptance criteria

- [ ] While a reply streams, the chat's scroll position does not change unless the reader scrolls
- [ ] Scrolling up during generation is not undone by incoming text
- [ ] The position is unchanged when the reply completes, is stopped, or fails
- [ ] A reply streaming in another chat tab or after a reload does not move the visible chat's scroll
- [ ] Sending a message, switching chat tabs, and opening a book still behave as before
- [ ] Regression check added where feasible (or manual test steps noted)

## Blocked by

None

## Manual test steps

No frontend test harness exists, so verify by hand: ask for a long reply and scroll up mid-stream (view stays put); stop the reply (view stays put); let a reply finish while scrolled up (view stays put); switch tabs during streaming and back.
