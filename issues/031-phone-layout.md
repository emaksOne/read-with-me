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
- [x] A book opens at the page last read on the Mac, and the Mac later opens at the page last read on the phone
- [x] Bookmarks can be opened and added; go to page works
- [ ] Pinch zoom zooms the page, not the whole interface
- [x] Chat works end to end: switch, create, choose model, send, stream, stop; formulas and code render, and wide ones scroll inside the message
- [x] An existing thread can be opened, continued and closed
- [ ] Locking the phone during a reply and returning shows the finished reply
- [x] The listed Mac-only actions are absent on the phone
- [ ] Reading 50 pages in a row in books 7 and 9 doesn't reload the tab
- [x] The desktop looks and works as before; light and dark themes look right on both

## Blocked by

029 (to test on the iPhone)

## To check on the iPhone

Ticked items were checked in headless Chrome emulating the phone (440×956 and 956×440, 3x, touch), not in iOS Safari. The keyboard and a lock during a reply were only simulated. Start with `uv run read-with-me --phone` and open the app on the phone.

1. **Notch, home bar, rotation.** Look at the book, library and chat in portrait and both landscape directions. Nothing is cut off or scrolls sideways, and rotating keeps your place in the book.
2. **Keyboard.** In the chat, tap the input in portrait, then in landscape, and type several lines. The input and Send stay above the keyboard, and the page doesn't zoom in. Close the keyboard: no gap remains. Repeat in a thread, with the page number, and when renaming a bookmark.
3. **Pinch.** Zoom a page in and out, also right after starting to scroll with one finger. Only the page zooms, the spot between your fingers stays put, and the text turns sharp within a second. Then pinch the bar, the library and the chat: nothing zooms.
4. **Lock during a reply.** Ask for a long answer, lock the phone for about a minute, unlock. Within a few seconds the whole reply is there and Send works again. Try it once locking just after Send, and once near the end.
5. **Between devices.** Read to another page, lock the phone, open the book on the Mac: same page. Move on there, unlock the phone: it goes to the Mac's page.
6. **Memory, books 7 and 9.** In each: open it, swipe through 50 pages in a row without stopping for long, then zoom to about 3x and swipe through 10 more. The tab must not reload (a blank page, the loading bar, or "A problem repeatedly occurred"), and pages must not stay blank. If it reloads, note the book, the page and whether you were zoomed in.
