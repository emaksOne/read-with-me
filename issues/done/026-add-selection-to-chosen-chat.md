---
title: "Add to <chat>: choose which chat a PDF selection goes to"
labels: [ready-for-agent]
status: done
---

## Parent

000-spec.md (extends 013 — Text selection becomes an artifact; follows the "Translate to" pattern of 022)

## Problem

"Add to chat" in the PDF selection popup always adds to the active chat. To send a passage to another chat, or to a new one, I have to switch or create the chat first and then select the text again.

## What to build

In the popup for text selected **in the PDF**, replace "Add to chat" with an **"Add to [current chat ▾]"** row that works like "Translate to [Ukrainian ▾]":

- Clicking **Add to** adds the passage to the chat named on the button, in one click.
- Clicking the **button** opens the list of targets inline in the popup. Picking one adds the passage there at once.

Targets, in this order:

1. **current chat**: the active chat tab. The default.
2. **new chat**: creates a chat and adds the passage to it.
3. **The book's other chats**, by title, in tab order. The active chat is not repeated here, as it is already "current chat".

If the book has no chats, **new chat** is the only target, and the button shows it.

Whichever chat receives the passage becomes the active tab. So the next time the popup opens, that chat is "current chat", and the button shows "current chat" again. There is no separate remembered target.

The popup for text selected **in the chat** (`chat-selection.js`) does not change: it keeps its plain "Add to chat".

## Implementation notes

- **Popup** (`viewer.js`, `createSelectionPopup`): replace `addButton` with a row and list like those from `createTranslateMenu` in `translate.js`, reusing `.menu-row`, `.language-button` and `.language-list`. Share the row/list code if it stays simple; rename the classes if they become shared.
- **Fresh targets**: chats can be created, renamed, deleted or switched between selections, so build the list each time the popup opens, not once at startup.
- **Chats** (`chats.js`): expose the chat list with the active id, plus ways to activate a given chat and to create one without moving focus to its tab (`createChat({ focus: false })` exists but is private). Use the existing `select()`, so the active tab is also saved on the book.
- **Wiring** (`app.js`, `addToChat`): make the chosen chat active first, then call `conversation.addArtifact(chatId, …)`, which expects the chat to be the shown one. It opens the chat panel and focuses the input, as today.
- **Chats still loading or failed to load**: show only "current chat" and keep today's `ensureChat()` path. "No chats" must mean loaded and empty.
- **Long lists and titles**: cut long titles with an ellipsis (full title in the tooltip) and make the list scroll, so the popup stays inside the viewer. Re-place the popup when the list opens or closes.
- Screenshots keep going to the active chat through `ensureChat()`.
- No backend change is expected.

## Out of scope

- The selection popup in chat messages and in threads
- Choosing a target for screenshots
- Adding to a quick question thread, or to another book's chat
- Adding one passage to several chats at once

## Acceptance criteria

- [x] The PDF selection popup shows "Add to [current chat ▾]" instead of "Add to chat"; Highlight and Translate to are unchanged
- [x] Clicking "Add to" with "current chat" adds the passage to the active chat
- [x] The list shows "current chat", "new chat", then the book's other chats by title, without repeating the active one
- [x] "new chat" creates one chat, makes it active and adds the passage to it
- [x] Picking another chat makes it the active tab and adds the passage to it; chips already waiting in either chat are kept
- [x] After either, the next selection shows "current chat", meaning the chat just used
- [x] With no chats in the book, "new chat" is the only target and "Add to" uses it
- [x] The list is up to date after creating, renaming, deleting or switching chats, and after opening another book
- [x] In every case the chat panel opens, the input is focused, and the chip shows the right page number
- [x] If creating the chat or adding the passage fails, a clear error is shown
- [x] With many chats and long titles the popup stays inside the viewer and the list scrolls
- [x] "Add to chat" on a selection in the chat, and the screenshot button, behave as before
- [x] Looks right in light and dark theme

## Blocked by

None

## Manual test steps

No frontend test harness exists, so verify by hand. In a book with no chats, select text and use "Add to". Then add to the current chat, to a new chat and to an older chat, checking the active tab and the button label after each. Rename and delete a chat and check the list. Reload and check the active tab was kept. Repeat with a dozen chats, one with a very long title, in both themes. Select text in a chat message and check its popup is unchanged.
