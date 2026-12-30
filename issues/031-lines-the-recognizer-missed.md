---
title: "Processed pages: also draw lines the text recognition missed"
labels: [ready-for-agent]
status: open
---

## Parent

026-portuguese-book-spec.md, follow-up to 028. Branch `portuguese-book` only.

## What's wrong

Vision sometimes misses a short line completely, usually the second line of a sentence. On page 47 it misses two: the end of an exclamation and the last word of a question. They stay blurry and cannot be selected. Claude may also add the missed words to the line above, whose text then no longer fits its ink, so that line stays blurry too.

## What to build

- Claude also reports printed text that no given line covers, with its text, style, plain/hard and box, separately from the numbered lines. It must not add that text to another line.
- Such a line goes through the same checks as every line: it is drawn only if it fits its ink, and is otherwise hard. Its box is Claude's estimate, a few points off, so look for the ink near it. It must never take ink that belongs to another line.
- A missed line that repeats a given line is dropped. It takes its place in the reading order.
- A malformed entry fails the request like any other malformed part. A reply without the new part is accepted as having none.
- The API contract of 028 does not change.
- Single letters in table headers ("S", "Z" on page 84) are part of this.

## Acceptance criteria

- [x] Through the HTTP API: a missed line is drawn, takes its place in the text, a repeated one is dropped, a malformed one is refused, one that doesn't fit its ink is hard
- [x] Page 47: both lines, and the question above one of them, are sharp and selectable; page 84: "S" and "Z"
- [x] Pages 18, 22 and 52 are not worse than before

## Blocked by

028
