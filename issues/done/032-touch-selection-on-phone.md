---
title: "Phone: ask, translate and quick question from selected text"
labels: [ready-for-agent]
status: done
---

## Parent

027-spec-read-on-iphone.md

## Problem

The selection popups open on `mouseup`, which iOS selection handles don't reliably trigger, and they appear next to the selection, where iOS shows its own menu.

## What to build

On a phone, selecting text shows an **action bar at the bottom** of the screen instead of the popup:

- **Text in the book**: Add to current chat, Add to new chat, Add to specific chat, Translate (036 replaced a single Ask button)
- **Text in a chat message**: Add to chat, Quick question, Translate
- **Text in a thread**: Add to chat (to the thread's input), as on the desktop

Behaviour:

- **Add to current chat**, **new chat** or **specific chat** adds the passage with its page there and opens the chat sheet. The last one opens a list of the book's other chats. A book without chats offers only a new one.
- **Quick question** opens a new thread in the chat sheet with the passage as a chip, following 023.
- **Translate** asks for the language first, marking the last used one, and shows the result in a sheet at the bottom, where another language can be picked (changed in 036).

## Implementation notes

- Drive the bar from `selectionchange` once the selection settles. It follows later handle drags and hides when the selection clears.
- Tapping a button can clear the iOS selection before the click arrives, so keep a copy of the passage.
- Reuse the actions behind the existing popups; only how they are triggered and shown differs.
- Keep the source of the passage behind a small interface: 033 adds a second one besides the pdf.js text layer.

## Acceptance criteria

- [ ] Selecting by long press and adjusting with the handles shows the bar with the final selection
- [ ] The iOS menu doesn't cover the bar, and still works
- [x] Adding to a chat makes a chip with the right text and page, also when the book has no chat
- [x] Quick question works from a main chat message and is unavailable during a reply, as on the desktop
- [x] Translate shows the result and marks the last used language
- [x] Selecting inside a thread offers only Add to chat
- [x] Desktop popups are unchanged

## Blocked by

031

## To check on the iPhone

Ticked items were checked in headless Chrome emulating the phone (440×956 and 956×440, 3x, touch), not in iOS Safari. Selections were mostly made by script, the keyboard, home bar and a tap that clears the selection were simulated, and Chrome has no iOS selection menu. Start with `uv run read-with-me --phone` and open the app on the phone.

1. **Long press and handles.** Long press a word on a page: the "Add to … chat" buttons and Translate appear at the bottom. Drag each handle a few lines, also onto the next page. The bar stays while you drag. Tap **Add to current chat** right after letting go: the chip has exactly the final selection and the page it starts on.
2. **The iOS menu.** With text selected near the top, the middle and the bottom of the screen, the iOS menu (Copy, Look Up…) doesn't cover the bar, and Copy works. If the bar covers the end of the selection, scrolling the page brings it out without losing the selection.
3. **Each button.** Tap each "Add to … chat" button, Add to chat, Quick question and Translate once. Every one works on the first tap, and the selection and the iOS menu go away. Tap elsewhere with text selected: the bar goes away.
4. **Translation sheet.** Pick a language, change it in the sheet, close it, translate something else: the language is asked for again, with the last one marked. Scrolling the page leaves the sheet open, a tap on the page closes it.
5. **Keyboard and home bar.** Open the keyboard in the chat, then select text in a message: the bar is just above the keyboard, or at the bottom if the keyboard closed. Without the keyboard the buttons are clear of the home bar. Repeat in landscape, and in a thread.
6. **During a reply.** Ask for a long answer and select text in it while it streams. The selection stays, the new text waits until you deselect, and Quick question is greyed out until the reply ends.
