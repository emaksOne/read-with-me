---
title: "Rich reply rendering"
labels: [ready-for-agent]
status: open
---

## Parent

000-spec.md

## What to build

Assistant replies render as Markdown with syntax-highlighted code blocks and LaTeX math (KaTeX), both while streaming and when history is reloaded. Libraries are vendored/loaded as static assets — no build step. Rendered HTML is sanitized.

Frontend only; verified by hand.

## Acceptance criteria

- [ ] Markdown (headings, lists, tables, links, quotes) renders in assistant messages
- [ ] Fenced code blocks are syntax highlighted
- [ ] Inline and display LaTeX render via KaTeX
- [ ] Rendering works incrementally during streaming without flicker-breaking layout
- [ ] Output is sanitized (no script injection from model output)
- [ ] Styles work in both light and dark themes

## Blocked by

- 008 — Ask a question and get a streamed reply
