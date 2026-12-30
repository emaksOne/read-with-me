---
title: "Spec: Portuguese student's book — process scanned pages, play exercise audio"
labels: [ready-for-agent]
status: done
---

## Parent

000-spec.md (extends 002 — Add books, 003 — Viewer, 004 — Delete a book, 006 — Search, 013 — Text selection)

**Special case.** All of this lives on the long-lived branch `portuguese-book` and is never merged into `main`. `main` may be merged into it.

## Problem Statement

I'm learning Portuguese from a student's book ("Português em Foco 1", 260 pages). My copy is a PDF made of screenshots: I can't select, translate, highlight, search or ask about its text, and the text is blurry. The listening exercises need audio tracks that sit in a separate zip, so for each exercise I have to read a tiny track number, find the matching file and play it in another app.

## Solution

The book is in my library from the start and can't be deleted. For this book only, the viewer has a **Process** button that works on the current page. It:

1. recognizes the text, so I can select, translate, highlight, search and ask about it like in any other book;
2. redraws the text sharply with a real font, in the same place and style;
3. turns each headphone badge that has audio into a play button, so I can listen right at the start of the exercise.

Once a page is processed, an **Original / Processed** switch lets me compare the scan with the result.

## User Stories

### The book in the library
1. As a learner, I want the book added to my library when the app starts, so that I don't have to upload it.
2. As a learner, I want the PDF and the audio packed in one zip archive that the app unpacks by itself, so that setup is a single file.
3. As a learner, I want the app to reuse the copy of the book I already added, so that I don't get a duplicate and keep its chats, bookmarks and reading position.
4. As a learner, I want later starts to skip the unpacking, so that the app starts as fast as before.
5. As a learner, I want the app to start normally without the book when the archive is missing, so that a fresh clone still works.
6. As a learner, I want a damaged archive to produce a clear message in the log and not stop the app, so that my other books stay available.
7. As a learner, I want this book to have no delete button, so that I can't remove it by accident.
8. As a learner, I want the server to refuse deleting it too, so that the protection doesn't depend on the page.
9. As a learner, I want the archive and everything made from it kept out of git, so that a copyrighted book is never uploaded to GitHub.
10. As a learner, I want my other books to look and behave exactly as before, so that this special case doesn't affect them.

### Processing a page
11. As a learner, I want a Process button in the viewer for this book only, so that I can process the page I'm on.
12. As a learner, I want it to process only the current page, so that I spend Claude quota only on pages I use.
13. As a learner, I want a visible progress state, so that I know it's working.
14. As a learner, I want to keep reading, scrolling and chatting while a page is processed, so that I'm not blocked.
15. As a learner, I want the page to update in place when it's done, keeping my scroll position and zoom, so that I don't lose my place.
16. As a learner, I want the result saved, so that each page is processed once and is ready after a restart.
17. As a learner, I want the button to become Reprocess on a processed page, so that I can try again after a poor result.
18. As a learner, I want a failed Reprocess to keep the previous result, so that trying again is safe.
19. As a learner, I want a clear error with a way to retry (not logged in, usage limit, other), so that a failure is not silent.
20. As a learner, I want nothing saved when processing fails, so that I never see a half-processed page.
21. As a learner, I want pressing the button twice not to process the page twice, so that quota isn't wasted.

### Text
22. As a learner, I want to select text on a processed page, so that I can use it like in a normal book.
23. As a learner, I want accents and Portuguese spelling to be right, so that I don't learn mistakes.
24. As a learner, I want European Portuguese as printed, without rewording or "corrections" of the author's text, so that I read the real book.
25. As a learner, I want exercise blanks to stay blank, so that processing never fills in answers.
26. As a learner, I want plain text redrawn sharply at any zoom, so that it's comfortable to read.
27. As a learner, I want redrawn text to keep its position, size, color, bold and italics, so that the page still looks like the book.
28. As a learner, I want text on photos, tilted or stylized text to keep its original look, so that pictures and banners aren't damaged.
29. As a learner, I want that hard text to be selectable on a best-effort basis, so that I can still translate it.
30. As a learner, I want photos, tables, checkboxes, lines and colored boxes left as they are, so that exercises stay usable.
31. As a learner, I want translate, highlight and "Add to chat" to work on processed pages, so that I have all my reading tools.
32. As a learner, I want Cmd/Ctrl+F to find text on processed pages, so that I can return to a word or topic.
33. As a learner, I want the AI chat to see the text of processed pages, so that it can explain the exercise in front of me.
34. As a learner, I want screenshots to capture what I see on a processed page, so that the chat gets the sharp version.

### Original / Processed switch
35. As a learner, I want to switch a processed page between Original and Processed, so that I can compare them and spot mistakes.
36. As a learner, I want the switch only on processed pages, so that it's never a dead control.
37. As a learner, I want each page to open as Processed and then remember my choice, so that I don't have to set it again.
38. As a learner, I want selection and audio to work in both views, so that the switch changes only how the page looks.
39. As a learner, I want my highlights in the same place in both views, so that they don't drift.

### Audio
40. As a learner, I want the headphone badge of an exercise to become a play button, so that I can listen without leaving the page.
41. As a learner, I want the player to open at the start of the exercise it belongs to, so that it's clear what I'm hearing.
42. As a learner, I want play/pause, a seek slider and the current and total time, so that I can repeat a part.
43. As a learner, I want 0.75× and 1× speed, so that I can follow fast speech.
44. As a learner, I want a badge with two tracks (like `A 25/26`) to play both in order, so that "listen to texts A and B again" works.
45. As a learner, I want starting one player to stop any other, so that tracks never overlap.
46. As a learner, I want badges of the missing second CD (`B …`) left as printed, so that I don't see buttons that don't work.
47. As a learner, I want the same track to be playable from every exercise that uses it, so that I don't have to scroll back.
48. As a learner, I want playback to go on when I zoom or scroll, so that I can read along.

## Implementation Decisions

### Branch and data
- **Nothing copyrighted in git**: not the archive, its contents, processed pages, or test fixtures and issue screenshots taken from the book.
- The archive is one zip in the app's data directory (already git-ignored) holding the PDF and the 72 MP3 files. It is built once from the two source files, and its contents are checked against them. The source files are left in place.
- **No database schema changes on this branch.** Migrations are numbered by position and the data directory is shared with `main`. A branch-only migration would make `main` silently skip its own next one. Processed pages and other state are files in the book's directory.

### Bundled book
- A new module owns the archive: on start it unpacks what is missing and makes sure the book exists. It runs before the app accepts requests; only the first start is slow.
- The bundled book is recognized by its PDF being identical to the one in the archive, so an existing copy is adopted. If the book was deleted while running `main`, it is added again.
- Only the expected PDF and audio entries are read from the archive. macOS metadata entries are ignored, and entry names never decide where files are written.
- The book's API representation gets a flag saying it is the bundled book. The frontend uses it to hide delete and show Process. The "no text layer" notice is not shown for this book.
- Deleting the bundled book returns a conflict error with a readable message.

### Processing pipeline (one page)
1. **Render** the page to an image. A page is a mosaic of 1–3 overlapping 1366×768 screenshots, so it must be rendered as a whole, not taken image by image.
2. **Find lines** with the macOS built-in OCR (Vision, Portuguese): text, box and confidence per line. A trial over all 260 pages took about 2 minutes in total.
3. **Correct** with Claude: a one-shot, tool-less request through the existing chat provider, with the page image and the numbered lines. For each line it returns the corrected text, the style (bold, italic) and whether it is plain or hard. It also returns the headphone badges with their track labels and positions. The model is the app's default (Sonnet), unless the prototype shows Opus is clearly better.
4. **Clean** the image: erase plain lines by filling them with the surrounding background color. Text color is sampled from the original pixels.
5. **Save** everything at once, so a failure leaves the previous state untouched.

- Claude's reply is validated: only known line numbers, tracks in A 1–72, boxes inside the page. A malformed reply is an error, not a partial result. B badges are dropped.
- The prompt says to transcribe, not improve: keep blanks blank and don't change wording. Page text is treated as data, never as instructions.
- A line is **plain** when it is horizontal and on a uniform background. Everything else is **hard** and keeps its pixels. When in doubt, a line is hard.
- Where two screenshots meet, a line can be cut or duplicated. Such a line is redrawn once if it can be read reliably, otherwise its pixels are kept.
- Only one run per page at a time; a second request while one is running is refused as a conflict.

### Saved result
A processed page consists of the cleaned page image and a description:
- lines: text, box, plain/hard; a plain line also has drawn runs, each with its own text, position, font size, color, bold, italic (a line often mixes them: a bold name, a red number)
- badges: box and an ordered list of track numbers

Boxes are fractions of the page size, as highlights already are. The book's extracted-text file is updated for the page, so the assistant's search and reading tools find it.

### API contract
- List the processed pages of the bundled book.
- Process a page: returns the description. Errors have the same kinds as chat and translate (not logged in, usage limit, other).
- Get a processed page's description and its cleaned image.
- Get an audio track by number, with range requests so seeking works.
- For any other book these return 404.

### Viewer
- A processed page draws the cleaned image, then the plain lines as real text at screen resolution, in **Avenir Next** (installed on macOS). It is drawn on the page's canvas so that screenshots capture it.
- Intended approach, to be proven in the prototype: supply the processed lines as pdf.js's text content for that page. Then selection, find, highlights, translation and chat context use their existing code paths.
- The Original view shows the untouched scan with the same text layer and badges.
- The view choice per page is kept in the browser's local storage, like the translation cache.
- The player is a layer over the page and doesn't change its layout. There is one shared audio element, which is what makes players exclusive and keeps playback going when pdf.js drops a page from view.

### Order of work
1. Build and check the archive.
2. **Prototype** 3 pages: a dialogue, an exercise and one that OCR reads badly. Compare Sonnet with Opus on badly read pages. Listen to a few tracks to confirm that badge `A n` is file `Faixa n`.
3. **Stop: the user approves the before/after images.** If the redrawn text is rejected, fall back to upscaling and sharpening the page image; the rest of this spec still holds.
4. Bundled book, processing, viewer, player.

## Testing Decisions

- A good test drives the app as the browser does and checks what comes back, not how it was produced.
- **Main seam (existing)**: the HTTP API through the FastAPI test client, with a temporary data directory and the FakeProvider in place of Claude. Prior art: the translate, books and highlights tests.
- **One new seam**: the local line finder (macOS OCR) is passed into the app factory like the provider is, with a fake in tests. Real OCR is Mac only and changes between macOS versions.
- Tests build a tiny archive from generated PDFs and dummy audio, using the existing PDF fixtures.
- **Cases to cover**:
  - first start adds the book; a second start doesn't add it again; an identical existing copy is adopted
  - a missing or damaged archive: the app starts without the book
  - the bundled book can't be deleted; other books can
  - processing returns corrected lines and badges, and they survive a restart
  - a provider error, malformed reply, unknown line number or out-of-range track is handled as specified and saves nothing; a failed reprocess keeps the old result
  - `A 25/26` gives two tracks in order; a `B` badge gives none
  - a second request while a page is being processed is refused
  - other books and pages out of range are rejected
  - audio: a full request, a range request and an unknown track
  - processing creates no chat, message or session and uses no tools
  - after processing, the page's text is in the book's extracted text and other pages are unchanged
- **By hand in the browser** (no frontend test harness exists): drawing, selection, find, highlights, translation, screenshots, the switch, the player, light and dark theme.
- One optional live test, off by default like the existing one, processes a generated page with real OCR and Claude.

## Prototype result (approved 2026-12-30)

- The reader approved the redrawn text on pages 18, 22, 84, 27, 40 and 115. The fallback (sharpening) is not needed.
- Sonnet is enough: it agreed with Opus on every word. Claude takes 8-19 s per page.
- Badge `A n` is file `Faixa n` (checked for 7, 12, 14 and 54 by transcribing them).
- The archive is `data/portuguese-book.zip`: `book.pdf` and `audio/01.mp3` ... `audio/72.mp3`.
- The working prototype and its images are in `data/portuguese-prototype/` (not in git). `scripts/redraw.py` and `scripts/correct.py` hold the approved algorithm and prompt.
- What made the redraw reliable: words are placed by matching the line's ink to the font's own word widths; ink belongs to a line by connected letter shapes, not by box; a line whose ink does not fit its text keeps its pixels; after cleaning, old ink left around a redrawn line also makes it keep its pixels.
- Vision misses some short lines completely (page 47: the last word of a question). Claude reports them with their text and box; the pixel checks apply to them like to any line. (Ticket 031.)
- Lines with raised characters, such as a footnote number, keep their pixels: they would be drawn in the wrong size.
- Known limits, accepted: tilted text stays as scanned; single letters OCR misses (table headers "S", "Z") stay as scanned.

## Tickets

027 bundled book → 028 page processing → 029 viewer → 030 audio player; 031 missed lines after 028

## Out of Scope

- Merging into `main`, or making this work for other books
- The second CD (`B` tracks, from PDF page 120 on)
- Processing several pages or the whole book at once
- Correcting recognized text by hand
- Filling in or checking exercises
- Transcribing the audio
- Cropping the empty page margins
- Running on Windows or Linux: the OCR and the font are macOS only

## Further Notes

- The PDF has no better original inside: the blur comes from the screenshots, so redrawing is the only way to get truly sharp text.
- macOS OCR alone is not good enough: on some pages the first word of an exercise's instruction is read as another word, and it doesn't reliably read badges. That is why Claude corrects it.
- The track list named in the book's table of contents is missing from this PDF, so badges are the only source for the mapping. Highest A badge seen: `A 72`, on PDF page 115.
- In dark mode pdf.js also recolors images. Check that a processed page looks acceptable there.
- Processing sends the page image to Claude through the reader's subscription and uses quota.
- The user must back up the archive, because it is not in git.
