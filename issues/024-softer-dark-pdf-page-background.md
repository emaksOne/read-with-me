---
title: "Softer PDF page background in dark mode"
labels: [ready-for-agent]
status: open
---

## Parent

000-spec.md (follow-up to 018 — Dark mode toggle and dark PDF pages)

## What's wrong

In dark mode the PDF page is near-black (`#0e0e10`), much darker than the rest of the app. Next to the chat panel (`#232326`) it looks like a black slab, and cream text on it is harsh to read for long.

## What to build

In dark mode, make the PDF page background much softer: about as light as the chat panel background (`--bg-pane`, `#232326`), or a bit lighter.

Suggested starting value: `#2a2a2e`. It is slightly lighter than the chat panel, so the page still stands out from the area around it. Tune by eye if needed, but do not go darker than `#232326`.

The color is defined in two places that must stay the same:

- `DARK_PAGE_COLORS.background` in `src/read_with_me/static/theme.js` (what pdf.js paints; also update the "near-black paper" comment)
- `--pdf-page-bg` under `:root[data-theme="dark"]` in `src/read_with_me/static/app.css` (the page before it has rendered)

Highlights need a check: on dark pages they use `mix-blend-mode: difference`, so their colors depend on the page background and will shift when it gets lighter. Adjust them if any color becomes hard to see or makes the text under it hard to read.

Out of scope: text color (stays `#e8d9b0`), light mode, other app colors, a palette picker.

## Acceptance criteria

- [x] In dark mode the PDF page background is at least as light as the chat panel background (`#232326`)
- [x] The page edge can still be told apart from the area around it
- [x] A page shows the same background before and after it renders (no dark flash while scrolling)
- [x] Every highlight color, text selection and find matches stay visible, with readable text, on the new background
- [ ] Images and figures keep their original colors
- [x] Light mode is unchanged

## Blocked by

None

## Manual test steps

No frontend test harness exists, so verify by hand in dark mode: compare the page with the chat panel; scroll quickly through a long book and watch for flashes; add a highlight in each color; select text; run find; open a page with a figure; switch to light mode and back.

## Implementation notes

- Page background is `#2a2a2e`; a test in `tests/test_shell.py` keeps `theme.js` and `app.css` equal.
- Highlights are brightened before blending so text on blue and pink stays readable. Find matches got stronger tints in dark mode.
- Checked in Chrome: all five highlight colors, selection, find, scrolling, light/dark switch.
- **Images are not in their original colors in dark mode.** pdf.js recolors the whole page canvas, photos included (e.g. p. 26 of `samples/01_introduction_and_overview.pdf`). This was already so before this ticket and contradicts the notes in 018; it needs its own fix.
- Find marks sit slightly right of and below their words. Also there before this ticket.
