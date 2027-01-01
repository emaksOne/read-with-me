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

- [ ] The picture appears as a chip with the right page number and is sent with the next message
- [ ] Claude's reply shows that it saw the picture
- [ ] It works with no chat in the book
- [ ] A very large picture is scaled down, not rejected
- [ ] The chip looks and behaves like a desktop screenshot when the chat is opened on the Mac

## Blocked by

033
