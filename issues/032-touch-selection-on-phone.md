---
title: "Phone: ask, translate and quick question from selected text"
labels: [ready-for-agent]
status: open
---

## Parent

027-spec-read-on-iphone.md

## Problem

The selection popups open on `mouseup`, which iOS selection handles don't reliably trigger, and they appear next to the selection, where iOS shows its own menu.

## What to build

On a phone, selecting text shows an **action bar at the bottom** of the screen instead of the popup:

- **Text in the book**: Ask, Translate
- **Text in a chat message**: Add to chat, Quick question, Translate
- **Text in a thread**: Add to chat (to the thread's input), as on the desktop

Behaviour:

- **Ask** adds the passage with its page to the active chat, creating one if the book has none, and opens the chat sheet.
- **Quick question** opens a new thread in the chat sheet with the passage as a chip, following 023.
- **Translate** uses the last chosen language, which can be changed there, and shows the result in a sheet at the bottom.

## Implementation notes

- Drive the bar from `selectionchange` once the selection settles. It follows later handle drags and hides when the selection clears.
- Tapping a button can clear the iOS selection before the click arrives, so keep a copy of the passage.
- Reuse the actions behind the existing popups; only how they are triggered and shown differs.
- Keep the source of the passage behind a small interface: 033 adds a second one besides the pdf.js text layer.

## Acceptance criteria

- [ ] Selecting by long press and adjusting with the handles shows the bar with the final selection
- [ ] The iOS menu doesn't cover the bar, and still works
- [ ] Ask adds a chip with the right text and page, also when the book has no chat
- [ ] Quick question works from a main chat message and is unavailable during a reply, as on the desktop
- [ ] Translate shows the result and remembers the language
- [ ] Selecting inside a thread offers only Add to chat
- [ ] Desktop popups are unchanged

## Blocked by

031
