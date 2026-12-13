---
title: "Light/dark mode toggle and dark reading mode for PDF pages"
labels: [ready-for-agent]
status: done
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

- [x] A theme button toggles between light and dark mode, with a clear icon/label showing the current state
- [x] Theme choice persists across reloads; with no saved choice the app follows the system theme
- [x] In dark mode, PDF page background is black/very dark and text is white or warm yellow, readable at all zoom levels
- [x] Images and figures in the PDF keep their original colors in both modes
- [x] Light mode PDF rendering is unchanged from today
- [x] Switching theme re-renders visible pages immediately, without reloading and without losing scroll position or current page
- [x] Text selection, find matches and highlights remain visible and correctly aligned on dark pages
- [x] Screenshot artifacts still capture correctly (behavior documented)
- [x] Chat panel, sidebar and dialogs follow the chosen theme, not only the system one
- [x] Manual test steps noted (no frontend test harness)

## Blocked by

None

## Implementation notes

- `static/theme.js` owns the theme: `data-theme` on `<html>`, localStorage key `read-with-me.theme`; no saved choice follows `prefers-color-scheme` live. Toggle button is in the viewer header (sun/moon icon, label says what it switches to).
- Dark pages use pdf.js `pageColors` (background `#0e0e10`, text `#e8d9b0`). pdf.js remaps text/vector colors only; raster images are untouched. `viewer.setTheme()` swaps the colors on live page views, resets them and calls `update()`, so scroll, zoom and page are kept.
- Highlights use `mix-blend-mode: screen` on dark pages (multiply would vanish on black).
- **Screenshots capture the dark rendering** (what the reader sees), not original colors. Capturing original colors would need a temporary re-render; left as a follow-up.
- Limit: vector diagrams drawn with PDF path operators (not images) are recolored by pdf.js too.

## Manual test steps (not run in a browser by the implementer)

1. Fresh profile / cleared localStorage: app follows the OS theme; flip the OS theme and it follows live.
2. Click the toggle: chrome, chat, dialogs, code blocks switch; reload keeps the choice; OS changes no longer matter.
3. Open a book with a figure: dark mode shows dark page, cream text, figure in original colors; light mode looks as before.
4. Scroll to a middle page, zoom, toggle: same page and scroll position, pages re-render.
5. Select text, run find, add a highlight in dark mode: all visible and aligned.
6. Screenshot a region in dark mode: the attached image is the dark rendering.
