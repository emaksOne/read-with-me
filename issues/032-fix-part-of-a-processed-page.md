---
title: "Fix processed: process a selected area of a page again"
labels: [ready-for-agent]
status: open
---

## Parent

done/026-portuguese-book-spec.md, follow-up to 028, 029 and 031. Branch `portuguese-book` only, never `main`. The spec's decisions, testing rules and out-of-scope list apply here.

## Problem

On a processed page most lines are sharp, but a few stay blurry. Today the only remedy is Reprocess, which does the whole page again and can fail on the same line, or on another one.

Example, page 8: the line before the last one of Texto B stays blurry. Checked on the saved page:

- On the whole page the text recognition misses the last two lines of the dialogue. Claude reported this one, and its text is right, but the position Claude estimated is slightly too high, so the line doesn't fit its ink.
- When only a small area around it is read, the recognition finds the line in the right place, and it passes all existing checks. This worked with a tight selection around the one line and with a roomy one around four lines.

So the fix is to read only the selected area. Loosening the checks is not needed.

## What to build

### For the reader

1. A **Process region** button next to **Reprocess page** (was Reprocess; Process is now **Process page**), only on pages that are processed. It is there in both views, Original and Processed.
2. It starts selecting an area, like the present screenshot: drag over the page, Esc cancels. The hint says what the selection is for.
3. After the drag the selected area stays marked, with **Process** and **Cancel** beside it. Dragging again selects another area. Nothing is sent before Process is pressed.
4. While it runs, the page stays readable and shows that it is being processed, the same way as for Reprocess. Process region and Reprocess page are disabled for that page.
5. The result appears in place: same scroll position, zoom and view.
6. If nothing changed (no line became sharp, was added, or got another text), a message says so and the page stays as it was. Errors are shown like those of Reprocess, and Retry uses the same area.

The selection belongs to one page. If it touches two, the page with the larger part counts and the area is cut at its edge.

### Reading the area

- The client sends the area, not a picture: what is on screen can be zoomed, dark, or already redrawn. The server renders the area from the scan.
- The recognizer and Claude get only this area, enlarged, with a little room around it. The positions are converted back to the page.
- After that the same steps and checks as for a whole page apply. The font sizes already known on the page help to match the new lines.

### Merging into the page

- A line belongs to the area if its middle is inside. Lines that are only touched at the edge stay as they are, and their ink can't be used by a new line.
- New lines replace the old ones they cover. **A sharp line never becomes blurry:** if the new reading of it can't be drawn, the old line stays.
- A line that stays blurry may still get the new text.
- The same words must not appear twice, for example if the recognition splits a line that was one before. New lines get their place in the reading order.
- Everything outside the area stays exactly the same: lines, badges, and the pixels of the image. No old ink of a kept line comes back inside the area.
- Badges are not changed by a fix.
- The result is saved like that of a whole page: new version, the page's text in `book.txt` updated, all or nothing.
- Reprocess still does the whole page from the start, and replaces earlier fixes.

### API

`POST /api/books/{id}/processed-pages/{page}/fix` with `{"box": [x0, y0, x1, y1]}`, fractions of the page counted from the top left.

- 200: the page's description, as from the other routes. If nothing changed, it has the old version.
- 404: not the bundled book, no such page, or the page is not processed.
- 409: the page is being processed or fixed.
- 422: the box is empty, too small or outside the page.
- 502 `{kind, message, reset_at}`: as for processing a page. Nothing changes.

## Out of scope

- Correcting the text by hand
- Undoing a fix (Reprocess starts over)
- Fixing several areas in one go
- Text that is never redrawn: tilted text and lines with raised characters

## Acceptance criteria

- [x] Through the HTTP API, on generated pages: a blurry line in the area becomes sharp; a line the first run missed is added in its place; a sharp line whose new reading can't be drawn stays sharp; no text appears twice
- [x] Through the HTTP API: lines, badges and pixels outside the area are unchanged, and lines cut by its edge too
- [x] Through the HTTP API: the page's text in `book.txt` is updated; 404, 409, 422 and 502 as above; a failure changes nothing
- [x] Page 8 of the real book: the blurry line is sharp after a fix, with a tight and with a roomy selection, and the rest of the page is the same
- [ ] In Chrome: select, change the selection, cancel with Esc and with the button, fix, error and Retry; both views, light and dark, small and high zoom; scroll position kept
- [ ] The screenshot for the chat works as before. Other books show no new control

## Blocked by

None
