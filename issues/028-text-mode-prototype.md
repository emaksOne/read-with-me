---
title: "Prototype: text mode on hard pages"
labels: [ready-for-agent]
status: open
---

## Parent

027-spec-read-on-iphone.md

## Question to answer

Can rules running on the Mac turn my books' pages into reflowed text that is good enough to read on the iPhone? This is throwaway code: its result is a decision, not a feature.

## What to build

A script that converts about 10 hard pages into one static HTML page sized for the phone.

Elements:

- **Prose, headings, lists**: reflowed text, with line-end hyphens joined and bold/italic kept
- **Code**: real text, original line breaks, horizontal scroll
- **Separate-line formulas and tables**: a sharp picture cut from the page, horizontal scroll
- **Diagrams**: a picture fitted to the width, with its caption
- **Inline formulas**: text, possibly imperfect
- **Unsure**: a picture of that region, never garbled text
- Repeated headers and footers removed

Each word must be traceable to its page and box: 035 needs it.

## Pages to include (PDF page numbers)

- Generative AI System Design Interview (book 7): 40, 120, and a page with formulas
- Machine Learning System Design (book 9): 150 (bullets), 300 (grey box), and a page with a figure or code
- Agentic System Design (book 12): 40 (code), 88 (code cut by the page end), 150 (callout, printed header and footer)
- Ad Click Prediction (book 2): 6, 12 (diagrams), 19 (formula and diagram)

## Notes

- Most diagrams are vector lines plus small text, not embedded images. Finding their bounds, and keeping their labels out of the prose, is the main difficulty.
- pypdf, used today, extracts text but cannot render pages. `pypdfium2` is a candidate for both; PyMuPDF is AGPL, so check that before choosing it. Ask before settling on a dependency with a restrictive licence.
- Keep the prototype and its output out of git: they contain book content. Write the findings into this issue.

## Acceptance criteria

- [ ] The pages above can be opened on the iPhone, each next to its original for comparison
- [ ] No text is lost or reordered without notice; every failure is listed
- [ ] Conversion time per page is measured, with an estimate for the 527-page book
- [ ] The reader has judged it on the iPhone: go, go with changes, or stop
- [ ] The decision, library and rules worth keeping are written here, and 033 is updated

## Blocked by

None
