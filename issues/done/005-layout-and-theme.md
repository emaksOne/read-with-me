---
title: "Layout and theme"
labels: [ready-for-agent]
status: done
---

## Parent

000-spec.md

## What to build

The three-pane layout becomes adjustable: sidebar and chat panel can be hidden/shown with buttons and with Cmd/Ctrl+B (sidebar) and Cmd/Ctrl+J (chat), and resized by dragging their edges. Visibility and widths are saved in localStorage and restored on load. The app follows the system light/dark theme via `prefers-color-scheme`. Clean, minimal styling.

Frontend only; verified by hand.

## Acceptance criteria

- [ ] Sidebar toggles via button and Cmd/Ctrl+B
- [ ] Chat panel toggles via button and Cmd/Ctrl+J
- [ ] Both panels resize by dragging their edge
- [ ] Visibility and widths persist across reloads/restarts
- [ ] Light/dark follows the system theme; PDF canvases are not affected

## Blocked by

- 001 — Walking skeleton
