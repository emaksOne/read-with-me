---
title: "Light/dark mode toggle and dark reading mode for PDF pages"
labels: [ready-for-agent]
status: open
---

## Parent

000-spec.md (extends 005 — Layout and theme; changes story 82 "follow system theme" and story 30 "PDF pages keep original colors")

## What to build

1. **Theme toggle button.** Add a button (e.g. in the viewer toolbar or sidebar header) that switches the app between light and dark mode. The choice is remembered across reloads (localStorage). Before the reader ever clicks it, the app keeps following the system `prefers-color-scheme` as today; once chosen, the explicit choice wins over the system setting.

2. **Dark mode for the PDF text pages.** Currently in dark mode the app chrome is dark but the PDF page stays bright white (see screenshot: white page in a dark app). In dark mode the page background should become black (or very dark) and the text white or a warm yellow/cream (pick whichever reads best; a warm off-white such as `#e8d9b0`-ish is preferred over pure white to reduce glare). In light mode pages look exactly as today.

3. **Images stay as they are.** Figures, diagrams and other raster/vector images inside the PDF keep their original colors in both modes (e.g. the white-background pipeline diagram must not be inverted). Only text and the page background are recolored.

Suggested approach (implementer may choose another): render the page canvas as today, but in dark mode recolor text/background in the pdf.js render step (or an equivalent canvas technique) so that image content is untouched; alternatively draw pages normally and apply a blend/filter only to text regions. A plain `filter: invert()` on the whole canvas is NOT acceptable because it inverts images. If exact text-vs-image separation proves hard, report the limits back before shipping a compromise.

Existing overlays must keep working in dark mode: text selection, search matches, highlights (016) stay readable on a dark page, and screenshot artifacts (014) capture what the reader sees (decide and document whether screenshots are taken in the dark rendering or the original colors; original colors preferred for the assistant).

Out of scope: more than two themes, per-book theme, a sepia/other palette picker, scheduling theme by time of day.

## Acceptance criteria

- [ ] A theme button toggles between light and dark mode, with a clear icon/label showing the current state
- [ ] Theme choice persists across reloads; with no saved choice the app follows the system theme
- [ ] In dark mode, PDF page background is black/very dark and text is white or warm yellow, readable at all zoom levels
- [ ] Images and figures in the PDF keep their original colors in both modes
- [ ] Light mode PDF rendering is unchanged from today
- [ ] Switching theme re-renders visible pages immediately, without reloading and without losing scroll position or current page
- [ ] Text selection, find matches and highlights remain visible and correctly aligned on dark pages
- [ ] Screenshot artifacts still capture correctly (behavior documented)
- [ ] Chat panel, sidebar and dialogs follow the chosen theme, not only the system one
- [ ] Manual test steps noted (no frontend test harness)

## Blocked by

None
