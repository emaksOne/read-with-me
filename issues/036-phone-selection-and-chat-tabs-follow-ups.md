---
title: "Phone: choose the chat and the language, and keep chat tabs from scrolling vertically"
labels: [ready-for-agent]
status: open
---

## Parent

027-spec-read-on-iphone.md (changes 031 and 032 after the reader tried them on the iPhone)

## What to build

1. **Choose the chat for a book passage.** In the bar for text selected in the book, replace **Ask** with these options, stacked vertically:
   - **Add to current chat**
   - **Add to new chat**
   - **Add to specific chat**: opens a list of the book's chats, which scrolls if it is long. Picking one adds the passage there.

   If the book has no chats, show only **Add to new chat**. Every option ends with the chat sheet open at the chosen chat, as Ask did.
2. **Choose the language first.** Tapping **Translate** shows the available languages and sends nothing. Picking one shows the translation. Today it translates into the last used language at once.
3. **Chat tabs scroll only sideways.** In the chat sheet, the row of chat tabs can also be dragged up and down. It must not move vertically.

## Notes

- This replaces "Ask" in 032 and user stories 38-40 of 027: one more tap, in exchange for choosing first.
- Reuse the desktop's "Add to [chat]" actions from 026.
- Translate changes wherever the phone offers it, including for chat messages. The other buttons for chat messages and threads stay as they are.
- The desktop does not change.

## Acceptance criteria

- [ ] Each of the three options puts the passage, with its page, in the right chat and opens it
- [ ] A long chat list scrolls inside itself, in portrait and landscape
- [ ] With no chats, only "Add to new chat" is offered, and it works
- [ ] Translate sends nothing until a language is picked; another language can be picked afterwards
- [ ] The chat tabs scroll sideways and don't move vertically
- [ ] Desktop popups and chat tabs are unchanged

## Blocked by

None
