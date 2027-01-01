---
title: "Text mode: reflowed pages on the phone"
labels: [ready-for-agent]
status: open
---

## Parent

027-spec-read-on-iphone.md. The rules and library come from 028.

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

## Findings from 028

The reader decided: go, with changes. Details, rules and failures are in the Findings section of 028.

- Library: `pypdfium2`, plus `pillow` for the pictures. Check the licences bundled with `pypdfium2` before adding it.
- The 527-page book converts in 13 s on the Mac; the slowest book, 307 pages, takes 37 s.
- Full-screen zoom is required: labels in wide diagrams are too small at phone width.
- Check every page for lost or repeated words, and show the page as a picture if the check fails.
- Some failures pass that check, so the **Original** button must stay within reach.
- The first version leaves out callout colours, coloured text, underlines and links. **Original** shows them.

## Backend (done)

The conversion, its storage and the API are in place: `text_mode/` and `text_mode_api.py`. The frontend is left.

**Is there text mode?** `has_text_layer` and `page_count` of the book say so. A scanned book answers 409.

**`GET /api/books/{id}/text-mode/pages/{page}`** waits until the page is converted, before all other pages. The rest of the book follows in the background, from this page outwards. 404: no such book or page. 503: the page can't be read at all, so show its original.

```
{page, version, width, height (points), blocks: [
  {type: "heading", level: 1-3, spans}
  {type: "paragraph", indented?, small?, spans}
  {type: "list_item", level: 0.., marker: {text, box} or null for a plain bullet, spans}
  {type: "code", lines: [[{text, box, spaces?}]]}     an empty line is []
  {type: "picture", kind, picture, caption?: spans, caption_above?}
]}
kind: figure | table | formula | unsure | page (the whole page, when it couldn't be converted)
span: {text, box, glued?, style?, script?: "sub" | "sup"}  or  {picture, glued?} inside a line
picture: {id, box, width, height (pixels), text, width_em}   inside a line: height_em, drop_em
```

- Put a space before every span that isn't `glued`. `style` is any of the letters `b`, `i`, `c` (code). `spaces` come before the word. Flags that are false are left out; text blocks and code may be `boxed` (a panel or a callout).
- `box` is `[x, y, width, height]` in fractions of the page, like highlights. Words in a picture have no boxes of their own: 035 draws over the picture.
- `width_em` is the picture's width on paper, measured in body text. `drop_em` is how far an inline picture reaches below the baseline.

**`GET .../pages/{page}/pictures/{picture_id}?v={version}&size=`** `screen` (default, WebP with the announced pixels), `zoom` (sharp WebP for full screen), `chat` (PNG within the screenshot limits, for 034). With `v`, the browser keeps it.

**Checked** on all 1,110 pages of books 2, 6, 7, 9 and 12: no crash, no word lost or repeated, no page shown whole. The blocks equal the prototype's except for spaces beside punctuation in inline formulas on 17 pages, which is the one known failure of 028 fixed here (a few remain, such as before a colon). The other failures listed in 028 remain. `pypdfium2` and `pillow` bundle only permissively licensed libraries.

## Acceptance criteria

- [ ] Books 2, 6, 7, 9 and 12 are readable in text mode without sideways scrolling of prose
- [ ] The 028 pages look as agreed there
- [ ] Code keeps its line breaks and indentation
- [ ] Any picture opens full screen, zooms sharply and closes to the same place
- [ ] Switching views, and moving between phone and Mac, keeps the page
- [ ] Changing text size keeps the reader's place and is remembered
- [ ] Ask and Translate send the right text and page
- [ ] A failed page shows its picture; a scanned book opens as original pages
- [x] The result is reused on the next opening and removed with the book
- [x] Conversion rules and the API are tested with generated PDFs, not with my books

## Blocked by

031, 032 (028 decided "go")
