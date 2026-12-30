---
title: "Play exercise audio from the headphone badges"
labels: [ready-for-agent]
status: open
---

## Parent

026-portuguese-book-spec.md. Branch `portuguese-book` only, never `main`. Read the spec first: its decisions, testing rules and out-of-scope list apply here.

## What to build

User stories 40-48. On a processed page every badge with tracks becomes a play button exactly over the printed badge, in both views.

- Pressing it opens a small player at the badge: play/pause, seek slider, current and total time, 0.75x / 1x speed, close. It is a layer over the page and doesn't move anything.
- Two tracks play in order as one exercise; it is visible which one is playing.
- One shared audio element for the app: starting one player stops any other. Playback and the player's state survive zoom, scroll, and pdf.js dropping and redrawing the page. Opening another book stops it.
- Buttons work with the keyboard and have labels. Dragging the slider must not select page text or start a highlight.
- A track that cannot be loaded shows a short message in the player.

## Acceptance criteria

- [ ] Checked in Chrome on the real book: page 18 (tracks 7 and 12) and a badge with two tracks
- [ ] Seeking, speed, exclusivity, zoom and scroll while playing
- [ ] Both views, light and dark

## Blocked by

029
