---
title: "Drag-selecting text sometimes skips the first lines"
labels: [bug]
status: done
---

## Parent

000-spec.md (follow-up to 013 — Text selection becomes an artifact)

## What's wrong

When the reader clicks and drags the mouse to select text in the viewer, the selection sometimes skips the first several lines of the dragged range, so the selected text starts later than where the drag began. It is intermittent: often selection works correctly, sometimes it doesn't.

## How to reproduce

1. Open a book (PDF) in the viewer.
2. Press the mouse at the start of a paragraph and drag down across several lines.
3. Observe that the highlighted selection (and the text offered via "Add to chat") may begin several lines after the press point.
4. Repeat; the result varies between attempts.

Not yet known: whether it depends on the book, zoom level, text-layer vs scanned pages, drag direction, or whether the press starts on whitespace between lines.

## Suspects to check

- pdf.js text layer: gaps between text spans or the `endOfContent` element not being active when the drag starts, so the browser anchors the selection at the wrong node.
- Text layer not fully rendered / re-rendered (zoom, scroll, lazy page render) while the user is selecting.
- Our selection handling in `src/read_with_me/static/viewer.js` (range start resolved via `.closest(".textLayer")`) or the "Add to chat" popup interfering with the selection.
- CSS affecting the text layer (positioning, `user-select`, overlays such as the screenshot overlay capturing pointer events).

## Acceptance criteria

- [x] Root cause identified and reproduced reliably (document steps/conditions)
- [x] Drag-selecting from any point in a text line starts the selection at that point, consistently
- [x] Selected text passed to "Add to chat" matches what is visibly highlighted
- [x] Regression check added where feasible (or manual test steps noted)

## Resolution

Root cause: a press in the blank space between lines hit-tests the bare `.textLayer` div (the spans are absolutely positioned and leave gaps), so Chrome anchored the selection at an arbitrary, often much later, position or selected nothing. Presses on a text span were always fine. In headless Chrome 159 on `samples/01_introduction_and_overview.pdf`, 18 of 25 gap presses went wrong.

Fix: `fixGapSelection` in `viewer.js` handles presses that are not on a span: it snaps the anchor to the nearest text and extends the selection while dragging.

Manual check: open a book, press in the white space just under a line (not on a glyph) and drag down several lines; the highlight must start at that line. Repeat on a press on a glyph and on a double-click (word select, unchanged).

## Blocked by

None
