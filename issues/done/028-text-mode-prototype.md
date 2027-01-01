---
title: "Prototype: text mode on hard pages"
labels: [ready-for-agent]
status: done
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

- [x] The pages above can be opened on the iPhone, each next to its original for comparison
- [x] No text is lost or reordered without notice; every failure is listed
- [x] Conversion time per page is measured, with an estimate for the 527-page book
- [x] The reader has judged it on the iPhone: go, go with changes, or stop
- [x] The decision, library and rules worth keeping are written here, and 033 is updated

## Blocked by

None

## Findings

**Decision (2027-01-01): go, with the changes listed under "Changes for 033".** The reader judged `text-mode-preview.html` on the iPhone: "looks good". That file shows the same 17 pages without scripts, because the iPhone's Files preview doesn't run them.

- Library: `pypdfium2`, with `pillow` for the pictures. Both are permissive; 033 checks the bundled licences before adding them.
- The reader didn't comment on lost callout colours, coloured text, underlines and links. The first version leaves them out, as in the prototype; *Original* shows them.

Pages are written `book:page`.

**Recommendation: go, with changes.** On all 17 pages in the output the text was complete and in reading order when compared with the original. The changes needed are listed under "Changes for 033".

**Output**: `data/text-mode-prototype/text-mode.html` in the main checkout (git-ignored, 4 MB, one file, no network). AirDrop it to the iPhone. The menu picks a page, *Original* / *Text* switches the view, *A-* / *A+* change the size. Code and commands: `README.md` in the same folder.

**Not done**: the switch, text size and sideways scrolling were checked only in headless Chrome at 440x956 with touch, not in Safari; the reader saw the version without scripts. The second criterion is ticked for the 17 pages in the file, not for every page of the books.

### Pages

- Named above: 7:40, 7:120, 9:150, 9:300, 12:40, 12:88, 12:150, 2:6, 2:12, 2:19
- Picked: 7:208 (formulas), 9:82 (figure and code)
- Extra: 7:24 (fraction inside a line), 7:250 (aligned formulas), 9:122 (long code), 12:11 (columns without lines), 6:9 (table)

### Library and licence

- `pypdfium2` 5.16.1 did everything: text with positions, vector shapes and page pictures. Package metadata: BSD-3-Clause, Apache-2.0, plus the licences of bundled dependencies (permissive-style; the list was not audited). PyMuPDF was not used and is not needed.
- `pillow` encodes the pictures as WebP. It would be a second new dependency.
- The high-level text API is not enough. The rules need the raw API: character boxes, text objects, fonts and clip paths.

### Time

Apple M3 Pro, one process, includes encoding the pictures:

| Book | Pages | Text rules per page (mean / max) | Pictures per page (mean) | Whole book | Pictures |
|---|---|---|---|---|---|
| 9 | 527 | 17 / 47 ms | 7 ms | **13 s** | 5 MB |
| 7 | 307 | 79 / 209 ms | 29 ms | 37 s | 10 MB |
| 12 | 226 | 21 / 63 ms | 12 ms | 8 s | 6 MB |
| 2, 6 | 21, 29 | 4 / 7 ms | 19 ms | 1 s each | 1 MB each |

The 527-page book was measured, not estimated. Book 7 is slow because each page also carries its chapter's text outside the visible area.

### Checks

- All 1,110 pages of the five books: no crash, no word lost, no word placed twice, every visible character accounted for. Each word is in a text block, in a picture, or listed as removed header/footer.
- This check proves that a word is somewhere, not that it is in the right kind of block. About 100 pages were also compared by eye, some of them before the last rule changes; the rest were not.
- Block order follows the page from top to bottom. It differs from the PDF's internal order on 7:129, 7:276 and about 105 pages of book 12. Every such page that was looked at read correctly; the others were not looked at.

### Rules worth keeping

S is the body text size. Numbers were tuned on these five books.

**Reading the page**

1. Walk text and shapes including nested form objects, and intersect their clip rectangles. Keep a character only if its centre is inside its clip. Without this, book 7 yields millions of hidden characters.
2. Ignore the spaces PDFium invents. A word ends at a real space character or a gap over 0.16 of the font size; in monospaced text, at a step over 0.9 of the size.
3. Recombine surrogate pairs. Show a character without Unicode as a small picture.
4. Detect code by font name or the fixed-pitch flag, and mathematics by font name (KaTeX, Math, CMMI, Symbol). Book 12 has nameless Type 3 fonts: treat one as bold if its letters average over 1.05 times the width of the main one.

**Book profile**, from about 40 sampled pages: body font and size, left and right margin for odd and even pages, line pitch, whether captions are numbered, and word counts from `book.txt`.

**Headers and footers**: a line in the top or bottom 9% of the page whose text, with digits masked, is at the same height (1 pt) on a page within 4 pages. It must contain a digit, a 4-letter word or a roman numeral, otherwise a diagram label can be removed.

**Prose**

1. New paragraph: gap over 1.25 line pitches, an indent, a box change, a bold "Name:" after a finished sentence, or a previous line that ended clearly short. Measure size from the line's non-code words.
2. Remove a line-end hyphen only if the joined word is commoner in the book than the hyphenated one. Always remove soft hyphens. Join split web addresses without a space.
3. Bullets may be small drawn squares or circles left of a line, not characters. A number that starts a line in mid-sentence is not a list item.
4. In a reference list, `[n]` starts an entry; the lines after it continue it.

**Code**: indentation is the character origin divided by the character width, measured from the code box's edge. Learn the box's padding from nearby pages, so that code continued from the previous page keeps its indentation. Blank lines come from line gaps. A line of code names within a paragraph, without its own box, is prose.

**Pictures**

1. First discard decoration: page backgrounds, grey panels, code boxes, highlights, underlines, rules, callout bars and icons. Panels and callouts mark their text as boxed.
2. Cluster the remaining shapes within 6 pt. Merge clusters in the same vertical band if no prose lies between.
3. Take in whole lines touched by the region, labels beside it, and rotated text within 2.5 S. Between a caption and the body text above it, small text belongs to the drawing.
4. Captions: `Figure|Table|Listing N`, or in a book without numbered captions, a small centred or full-width line in the body font. Later lines of the same size and font continue it.
5. A fraction or root inside a body line becomes a small inline picture with its words attached. Mathematics on its own line becomes a formula picture.
6. Table: a Table caption, or at least three rows spanning the region.
7. Column gaps over 3.5 S, or lines in an unknown font: an "unsure" picture. Books 2, 6 and 9 have none, book 7 has 10 and book 12 has 12.
8. Crop with a 4 pt margin that stops before neighbouring text. Render formulas and tables at 3.2x with their own horizontal scroll, figures at 2.2x to 4x fitted to the width.

**Output**: every word keeps its page and a box as fractions of the page, including words in pictures and captions. This is what 035 needs.

### Known failures

Wrong or misleading:

- 9:120: one prose line beside an embedded picture is shown in the picture. 9:120 also keeps its picture formulas on a grey panel.
- 7:129: a figure made only of text becomes ordinary paragraphs, its caption included.
- 7:276: a formula written in words is indented text, not a picture.
- 7:231: a hat over a letter is shown after it.
- 12:12, 12:173: a short left-aligned caption becomes body text, split into two paragraphs.
- 9:351: a picture formula inside a list item is shown below the item.
- 7:24, 7:208, 7:250: inline formulas have extra spaces, for example before commas and brackets.
- 9:5, 9:510: nesting in the contents and the index is flattened.
- 7:53, 7:59: some text is garbled. It is already garbled in the PDF, so the rules cannot detect it.

Shown as a picture although text would do:

- 7:2 (title page) and 12:1 (contents).
- 12:11, 12:12, 12:126, 12:148, 12:172, 12:173: whiteboard lists.
- 7:56, 7:86, 7:176: a small piece of a figure cut by the page edge is separated from the rest.
- 7:4, 7:99, 7:152, 7:224, 12:127, 12:149, 12:202, 12:203 also contain "unsure" pictures; these were not looked at.

By design or from the source:

- Paragraphs, code, figures and captions that cross a page stay split.
- Colour is lost in text: highlights and underlines (book 6), callout colours and icons (book 12), code colouring, links.
- Code lines already wrapped in the PDF stay wrapped (9:122). Code cut off at its box in the PDF stays cut off (12:72).
- Wide diagrams have tiny labels at phone width (2:6, 7:120, 2:19).
- Rotated pages and pages with an offset origin are refused, for a whole-page picture. True multi-column prose is not handled. None of the five books has rotated or offset pages.

### Changes for 033

1. Tap to zoom is required, not optional: wide diagrams cannot be read without it.
2. Keep the automatic check for lost or repeated words in the converter. If it fails, show the page as a picture.
3. Keep *Original* one tap away, for the failures above that no check detects.
4. Decide whether callout colours and links should be kept.
5. Port the rules with tests on generated PDFs. The prototype's code is not fit to copy.
