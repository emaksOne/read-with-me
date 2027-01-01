---
title: "Phone: choose the chat and the language, and keep chat tabs from scrolling vertically"
labels: [ready-for-agent]
status: done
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

- [x] Each of the three options puts the passage, with its page, in the right chat and opens it
- [x] A long chat list scrolls inside itself, in portrait and landscape
- [x] With no chats, only "Add to new chat" is offered, and it works
- [x] Translate sends nothing until a language is picked; another language can be picked afterwards
- [x] The chat tabs scroll sideways and don't move vertically
- [x] Desktop popups and chat tabs are unchanged

## Blocked by

None

## To check on the iPhone

Ticked items were checked in headless Chrome and in WebKit (Playwright) emulating the phone (440×956 and 956×440, 3x), with a fake Claude, not in iOS Safari. Selections were made by script. The keyboard, the home bar and a tap that clears the selection were simulated. Touch drags were possible only in Chrome. Start with `uv run read-with-me --phone` and open the app on the phone.

1. **Chat tabs.** Open the chat and drag the row of tabs up and down, slowly and with a flick: nothing moves. Drag it sideways: it scrolls. Try it in portrait and landscape.
2. **Each option.** Long press a word in the book and tap **Add to current chat**, then the same with **new chat** and **specific chat**. Every one works on the first tap, and the chip has the selected text and its page. The chosen chat's tab is in view.
3. **The list.** In a book with many chats, scroll the list to its end in portrait and landscape: the page under it stays still, and the last chat is clear of the home bar.
4. **The iOS menu.** The bar is taller than before. With text selected low on the screen, the iOS menu doesn't cover it, and the page can still be scrolled to bring the selection out.
5. **Translate.** Tap **Translate** for text in the book and in a chat message: the languages appear, and nothing is translated until you tap one.
6. **Code in the text.** Around page 89 of the book in the screenshots, `--force` stays on one line.
