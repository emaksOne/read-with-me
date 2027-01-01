---
title: "Phone layout: book, library and chat one at a time"
labels: [ready-for-agent]
status: open
---

## Parent

027-spec-read-on-iphone.md

## Problem

The three side-by-side panes don't fit a phone: the chat pane alone is at least 280px wide.

## What to build

On a phone, one thing at a time:

- **Book**: fills the screen, with a compact bar: library, page number (go to page), bookmark, theme, chat. Original pages at fit width, with pinch zoom.
- **Library**: a full-screen list of books and the open book's bookmarks. Picking one opens it and returns to the book.
- **Chat**: a sheet sliding up from the bottom over the book, with chat tabs, new chat, model choice, messages, input and Stop. Closing it returns to the same place in the book and does not stop a reply.
- **Quick question threads**: the Threads dropdown works, and a thread fills the chat sheet.

Hidden on the phone: adding and deleting books, renaming and deleting chats and threads, search, the Screenshot button, pane resizers and keyboard hints.

The desktop layout does not change, including in a narrow desktop window.

## Implementation notes

- Detect a phone by touch input plus a small screen side, so landscape (about 956×440) also counts and a narrow desktop window doesn't.
- Use `dvh` and safe-area insets. Inputs need a font size of at least 16px, or iOS zooms in on focus. The input must stay visible above the keyboard.
- On a phone, Enter inserts a new line and the Send button sends.
- Saved desktop pane state (`read-with-me.layout`) doesn't apply to the phone.
- Hiding an action is a layout choice, not security; the API stays the same.
- Check memory on long books: pdf.js canvases at 3x pixel density are heavy for Safari.

## Acceptance criteria

- [ ] On the iPhone, in portrait and landscape, nothing overflows sideways or hides under the notch, home bar or keyboard
- [ ] A book opens at the page last read on the Mac, and the Mac later opens at the page last read on the phone
- [ ] Bookmarks can be opened and added; go to page works
- [ ] Pinch zoom zooms the page, not the whole interface
- [ ] Chat works end to end: switch, create, choose model, send, stream, stop; formulas and code render, and wide ones scroll inside the message
- [ ] An existing thread can be opened, continued and closed
- [ ] Locking the phone during a reply and returning shows the finished reply
- [ ] The listed Mac-only actions are absent on the phone
- [ ] Reading 50 pages in a row in books 7 and 9 doesn't reload the tab
- [ ] The desktop looks and works as before; light and dark themes look right on both

## Blocked by

029 (to test on the iPhone)
