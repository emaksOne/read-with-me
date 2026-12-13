---
title: "Search inside the book"
labels: [ready-for-agent]
status: done
---

## Parent

000-spec.md

## What to build

Cmd/Ctrl+F (when the viewer is active) opens a find bar that searches the open book's text using pdf.js find, highlights matches, and navigates next/previous, scrolling to each match. Escape closes the bar.

Frontend only; verified by hand.

## Acceptance criteria

- [ ] Cmd/Ctrl+F opens the in-book find bar instead of the browser's
- [ ] Matches are highlighted; next/previous navigation scrolls to each
- [ ] Match count / position is shown
- [ ] Escape closes the find bar and clears highlights
- [ ] Books without a text layer yield no matches without errors

## Blocked by

- 003 — Read a book in the viewer
