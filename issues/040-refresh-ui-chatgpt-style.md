---
title: "Refresh the UI in the style of ChatGPT, and center the translation popup on the phone"
labels: [ready-for-agent]
status: open
---

## Parent

000-spec.md (restyles 005 — Layout and theme, 018 — Dark mode toggle, 031 — Phone layout; changes the translation sheet of 032 and 036)

## Problem

The UI looks dated: small, bordered, slightly rounded buttons, boxed chat replies and many different corner sizes. On the phone, the translation opens in a sheet at the bottom of the screen, away from where I am reading.

## What to build

### 1. ChatGPT-like look, on desktop and phone

Take the shapes, spacing and calm look from ChatGPT, not its colors, logo or layout.

- **Buttons**: pill-shaped (fully rounded), a bit taller, with a soft hover fill instead of an accent border. Primary and danger buttons are filled pills.
- **Icon buttons**: no border, with a round or softly rounded hover fill.
- **Composer**: one large rounded box holding the chips, the text field and the actions. The text field has no border of its own. Send is a round button with an up arrow, and Stop is a round button with a square in the same place. The quick question thread gets the same composer.
- **Messages**: the reader's message is a rounded bubble on the right. Claude's reply is plain text on the panel, with no box or border.
- **Chat tabs**: rounded pills, with the active one filled, instead of folder tabs.
- **Lists** (books, bookmarks, threads): rounded rows with a soft fill for hover and for the current one.
- **Popups, menus and dialogs**: larger corners, a soft shadow, and rounded rows inside. This covers the selection popup, highlight colors, translation, threads, find, undo and the delete dialogs.
- **Fields and selects**: rounded to match the buttons.
- **Phone**: the same shapes in the header, chat sheet, selection bar, sheets and text size panel.

### 2. Translation popup in the center of the phone screen

- After **Translate** is tapped for selected text, both the language list and the translation appear in a popup in the center of the screen, instead of a sheet at the bottom.
- The popup has rounded corners on all sides and a margin from the screen edges. The page behind it is slightly dimmed.
- It keeps what the sheet has: the selected text above the translation, the language buttons, the loading state, the error with Retry, and ✕.
- Tapping outside closes it, without also acting on what is under the tap.
- A long passage or translation scrolls inside the popup. The language buttons and ✕ stay in view.

The selection bar and the "Add to specific chat" list stay at the bottom. The desktop translation popup stays next to the selection and only gets the new look.

## What must not change

- **Light and dark mode**: the toggle, following the system, the remembered choice, and the current color palettes. A new shade, such as a hover fill, is derived from the existing variables and works in both themes.
- PDF page colors and highlight colors.
- The three-pane layout, resizing, keyboard shortcuts, and what each button does.

## Implementation notes

- Styles are in `app.css` and `phone.css`, in `src/read_with_me/static/`. Corner sizes are written out in dozens of places: add a few shared variables (e.g. `--radius-control`, `--radius-card`, `--radius-pill`) and a hover fill variable to `:root`, and use those.
- Send and Stop become icons, so they need an `aria-label` and a tooltip. Keep their ids, which `conversation.js` uses.
- The phone's language list and translation are in `selection-bar.js`. Both use `createSheet`, and the language list shares `createChoiceSheet` with "Add to specific chat". Give the sheet a centered variant rather than copying it.
- `.selection-host` covers the part of the screen that the keyboard leaves visible, so center within it. It sits over the library and the chat, so the popup also works for text selected in a chat message.
- Keep the guards against a double tap and the late click on iOS (`DOUBLE_TAP_MS`, `CLICK_WAIT_MS`).
- Phone touch targets stay at least 44px, and text fields at least 16px, or iOS zooms in on focus.
- No backend change, and no new UI library or web font.

## Out of scope

- New colors or a theme picker
- Moving panes, or a ChatGPT-like chat sidebar
- New features, or changes to the translation itself

## Acceptance criteria

- [ ] All buttons, fields, tabs, menus, popups and dialogs share the new shapes, on desktop and phone, with no old-style control left
- [ ] The composer is one rounded box with a round Send, which becomes Stop while a reply streams, in the chat and in threads
- [ ] Claude's replies have no box; the reader's messages are rounded bubbles
- [ ] Code, tables, formulas, quotes and screenshots in messages still look right
- [ ] Hover, keyboard focus, disabled and pressed states are visible in both themes
- [ ] The light and dark palettes, the theme toggle and the remembered choice work as before
- [ ] On the phone, the language list and the translation open in the center of the screen, in portrait and landscape
- [ ] A long translation scrolls inside the popup, which never goes off the screen or under the notch or home bar
- [ ] The popup closes with ✕ or a tap outside, and that tap does nothing else
- [ ] The phone popup works for text selected on the original page, in text mode and in a chat message
- [ ] "Add to specific chat" still opens at the bottom, and the desktop translation still opens next to the selection
- [ ] The existing tests pass

## Blocked by

None

## Manual test steps

No frontend test harness exists, so verify by hand, in both themes.

1. **Desktop**: go through the library, bookmarks, viewer toolbar, find, selection popup, highlight colors, translation, chat tabs, threads, composer with chips, a streaming reply with Stop, and the delete dialogs. Repeat with the side panes at their narrowest.
2. **Phone**: go through the header, library, chat sheet with the keyboard open, selection bar and text size panel.
3. **Phone translation**: translate a word, a sentence and a long passage, from the book, text mode and a chat message, in portrait and landscape. Switch the language in the popup, then close it with ✕ and with a tap outside. Stop the Mac app and check the error and Retry.
