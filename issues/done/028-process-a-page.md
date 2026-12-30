---
title: "Process a page: OCR, Claude correction, cleaned image, saved description"
labels: [ready-for-agent]
status: done
---

## Parent

026-portuguese-book-spec.md. Branch `portuguese-book` only, never `main`. Read the spec first: its decisions, testing rules and out-of-scope list apply here.

## What to build

User stories 11-34 on the server side: the processing pipeline of the spec as an API. The approved algorithm is `data/portuguese-prototype/scripts/redraw.py` (pixels) and `correct.py` (prompt, request), in the main checkout. It is prototype code: port the behaviour into clean, typed, readable modules, don't paste it. Keep the approved look: the result must match `data/portuguese-prototype/portuguese-p*-before-after.png`.

- The line finder (macOS Vision) is passed into `create_app` like the provider; tests use a fake. Importing the app must work where Vision is not installed.
- Rendering: pypdfium2. Dependencies needed only on macOS get an environment marker.
- Heavy work runs off the event loop. pdfium is not thread-safe.
- Correction of the prototype: a redrawn line with old ink left around it is restored to its original pixels and becomes hard.
- Text of hard lines is saved too, so it can be selected.
- Saved in the book's directory, all at once: a failure or crash leaves the previous result whole. `book.txt` is updated for that page only, also atomically, in reading order.
- Badges: "A 25/26" is tracks [25, 26]; "B ..." is dropped; anything else malformed fails the whole request.

### API contract

All under `/api/books/{id}/processed-pages`. 404 for other books and pages out of range.

- `GET` → `{"pages": [18, 22]}`
- `POST /{page}` → the description. 409 while the page is being processed. 502 with `{kind, message, reset_at}` as in translate.
- `GET /{page}` → the description, 404 if not processed
- `GET /{page}/image` → the cleaned page image (PNG). With `?v=<version>`, 404 if that is not the current version

```json
{
  "page": 18,
  "version": "changes on every processing; used to refresh the cached image",
  "lines": [
    {
      "text": "Rui: Chove muito, leva o ___?",
      "box": [0.13, 0.29, 0.48, 0.30],
      "plain": true,
      "runs": [
        {"text": "Rui:", "x0": 0.13, "x1": 0.17, "baseline": 0.299, "size": 0.0095,
         "color": "#191919", "bold": true, "italic": false}
      ]
    }
  ],
  "badges": [{"box": [0.13, 0.20, 0.17, 0.23], "tracks": [7]}]
}
```

Boxes are [left, top, right, bottom]. x values are fractions of the page width, y values, `baseline` and `size` (font size) of the page height. `x0`/`x1` are the edges of the ink. A hard line has `"runs": []`. Lines are in reading order; `text` has no style tags and shows blanks as `___`.

## Acceptance criteria

- [x] All processing cases of the spec's testing section pass through the HTTP API with FakeProvider and a fake line finder
- [x] A stylistic mix (bold name, red number) comes back as separate runs
- [x] Text that does not fit the ink on the page is hard and its pixels are untouched
- [x] A live test (off by default) processes a generated page with real OCR and Claude
- [x] Pages 18, 22, 27, 40, 84 and 115 of the real book look like the approved images

## Blocked by

027
