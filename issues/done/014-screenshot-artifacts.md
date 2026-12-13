---
title: "Screenshots become artifacts"
labels: [ready-for-agent]
status: done
---

## Parent

000-spec.md

## What to build

A screenshot button in the chat panel enters screenshot mode: an overlay over the viewer lets the reader drag a rectangle; Escape cancels. On release, the region is cropped from the rendered page canvas(es) at device pixel ratio (no OS screen-recording permission), encoded as PNG and uploaded as a screenshot artifact with the page number under the rectangle. It appears as a thumbnail chip among pending artifacts and is sent to the provider as an image content block.

In history, sent screenshots appear as thumbnails in the message bubble with their page number (click jumps to page); clicking the thumbnail opens a larger view. Works on scanned books. Screenshot images are stored in the book's directory and removed when the book is deleted.

API: `POST /api/chats/{id}/artifacts` (multipart PNG + page), `GET /api/artifacts/{id}/image`.

## Acceptance criteria

- [ ] Screenshot button enters drag-to-select mode over the viewer; Escape cancels
- [ ] Captured region is cropped from the canvas at device pixel ratio and uploaded as PNG with the correct page number
- [ ] Thumbnail chip appears in the input, removable while pending
- [ ] Screenshot is passed to the provider as an image content block (asserted on FakeProvider)
- [ ] Sent screenshots show as thumbnails with page number; click thumbnail to enlarge, click page to jump
- [ ] Works on books without a text layer
- [ ] Image files are deleted with the book (tested)
- [ ] Mixed text + screenshot artifacts in one message work

## Blocked by

- 013 — Text selection becomes an artifact
