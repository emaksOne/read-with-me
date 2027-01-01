---
title: "Show highlights in text mode"
labels: [ready-for-agent]
status: open
---

## Parent

027-spec-read-on-iphone.md (extends 016 — Highlight text)

## Problem

Highlights are stored as boxes on the PDF page, so text mode, which has no page layout, doesn't show them.

## What to build

Text mode shows the book's existing highlights, in their colours, on the same words as on the Mac. They are read-only on the phone.

## Implementation notes

- Match a highlight's boxes with the word boxes kept by 033; a word counts when most of it is covered.
- Don't change stored highlights.
- A highlight inside a region shown as a picture is drawn over the picture, using the same boxes.

## Out of scope

Creating, recolouring or deleting highlights on the phone. This is a possible follow-up.

## Acceptance criteria

- [ ] Highlights made on the Mac appear on the same words in text mode, also across lines and pages
- [ ] A highlight over a formula, table or diagram shows on its picture
- [ ] Highlighted text is readable in light and dark theme
- [ ] Changing text size keeps them in place
- [ ] The mapping is tested

## Blocked by

033
