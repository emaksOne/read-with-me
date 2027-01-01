---
title: "Text mode: reflowed pages on the phone"
labels: [blocked]
status: open
---

## Parent

027-spec-read-on-iphone.md. The rules and library come from 028; update this issue with its findings before starting.

## Problem

A full PDF page at phone width has tiny text, and zooming means scrolling sideways on every line.

## What to build

On the phone, books with a text layer open in **text mode**:

- One continuous scroll, with a small page number marker where each PDF page starts
- **Prose, headings, lists**: text wrapped to the screen
- **Code**: selectable text, horizontal scroll
- **Separate-line formulas and tables**: a sharp picture, horizontal scroll
- **Diagrams**: a picture fitted to the width, with the caption
- **Regions the rules are unsure about**: a picture of the original
- Repeated headers and footers are left out
- **Tapping** any picture opens it full screen with pinch zoom and pan; closing returns to the same place
- **Text size**: smaller and larger, remembered on the phone
- **Text / Original** button: switches the view at the current page; the choice is remembered per book on the phone

Pictures keep their original colours in dark mode. Scanned books open as original pages, without the switch. Ask, Translate, bookmarks and go to page work in text mode.

## Implementation notes

- Convert on the Mac, once per book, when first opened in text mode, and save the result. Convert the page being read first, so a long book opens without waiting for all of it.
- Store a converter version with the result, so better rules can rebuild it. Delete the result with its book.
- Keep converted files outside the book's own directory, or otherwise invisible to the assistant, whose tools work in that directory. Claude's view of the book must not change.
- Keep each word's page and box in the result, for 035.
- A page that fails to convert is shown as a picture of the whole page; it never stops the book.
- A paragraph continuing on the next page may stay split at the page marker.
- Book text is untrusted: insert it as text, never as HTML.
- Load pages near the screen only. Give pictures their dimensions up front, so the text doesn't jump.

## Provisional findings from 028, pending the reader's decision

Not a decision: 028 still needs the reader's judgement on the iPhone. Details, rules and failures are in its Findings section.

- Recommendation: go, with changes. Library: `pypdfium2` (permissive), plus `pillow` for the pictures.
- The 527-page book converts in 13 s on the Mac; the slowest book, 307 pages, takes 37 s.
- Full-screen zoom is required: labels in wide diagrams are too small at phone width.
- Check every page for lost or repeated words, and show the page as a picture if the check fails.
- Some failures pass that check, so the **Original** button must stay within reach.
- Callout colours, highlights and links are lost in text unless this issue adds them.

## Acceptance criteria

- [ ] Books 2, 6, 7, 9 and 12 are readable in text mode without sideways scrolling of prose
- [ ] The 028 pages look as agreed there
- [ ] Code keeps its line breaks and indentation
- [ ] Any picture opens full screen, zooms sharply and closes to the same place
- [ ] Switching views, and moving between phone and Mac, keeps the page
- [ ] Changing text size keeps the reader's place and is remembered
- [ ] Ask and Translate send the right text and page
- [ ] A failed page shows its picture; a scanned book opens as original pages
- [ ] The result is reused on the next opening and removed with the book
- [ ] Conversion rules and the API are tested with generated PDFs, not with my books

## Blocked by

028 (a "go" decision), 031, 032
