---
title: "Phone: add a diagram to the chat"
labels: [ready-for-agent]
status: open
---

## Parent

027-spec-read-on-iphone.md (reuses 014 — Screenshot artifacts)

## Problem

On the phone there is no drag-to-capture, so I can't ask Claude about a diagram.

## What to build

An **Add to chat** button in the full-screen picture view from 033. It attaches the whole picture, with its page number, to the active chat as a screenshot artifact, then opens the chat sheet. It works for diagrams, formulas, tables and regions shown as a picture.

## Implementation notes

- Reuse the screenshot endpoint and its limits; it accepts PNG only, so convert or scale down if needed.
- If the book has no chat, create one, as Ask does.

## Acceptance criteria

- [x] The picture appears as a chip with the right page number and is sent with the next message
- [ ] Claude's reply shows that it saw the picture
- [x] It works with no chat in the book
- [x] A very large picture is scaled down, not rejected
- [x] The chip looks and behaves like a desktop screenshot when the chat is opened on the Mac

## Blocked by

033

## To check on the iPhone

Ticked items were checked in headless Chrome and in WebKit (Playwright) emulating the phone (440×956 and 956×440, 3x), with a fake Claude, not in iOS Safari. That the picture reaches Claude was checked up to the provider. Start with `uv run read-with-me --phone` and open the app on the phone.

1. **Claude sees it.** Tap the diagram on page 6 of book 2, then **Add to chat**. The chat opens with a chip "p. 6". Ask "What does this diagram show?": the answer names things that are only in the picture.
2. **Edges.** In portrait and both landscape directions, the button is clear of the home bar and the notch and doesn't cover the picture.
3. **Double tap.** Double-tap **Add to chat**: one chip appears, and nothing in the chat gets tapped.
4. **On the Mac.** Open the same chat there: the chip, or the sent picture, looks like a screenshot, opens larger and can be removed while it waits.
