---
title: "Add books to the library"
labels: [ready-for-agent]
status: done
---

## Parent

000-spec.md

## What to build

The reader adds PDFs via an "Add book" button (file picker) or drag-and-drop onto the sidebar, and sees their library listed by title.

Ingestion: validate the upload is a PDF, copy it into the book's own directory under the data folder, read the title from PDF metadata (fallback: file name) and the page count, and extract text page by page into a text file with an explicit `=== Page N ===` header per page. If extraction yields (almost) no text, flag `has_text_layer = false`. Pure-Python PDF library, no OCR.

The sidebar shows a notice on books without a text layer.

API: `POST /api/books` (multipart), `GET /api/books`, `GET /api/books/{id}`, `GET /api/books/{id}/file`.

## Acceptance criteria

- [ ] Uploading a PDF stores it in its book directory; original file can be moved/deleted afterwards
- [ ] Title comes from metadata, falling back to the file name
- [ ] Page count is recorded
- [ ] Extracted text file contains a `=== Page N ===` marker per page
- [ ] Image-only PDF is flagged `has_text_layer = false` and shows a notice in the sidebar
- [ ] Non-PDF upload is rejected with a clear error message shown in the UI
- [ ] Sidebar lists all books by title; "Add book" button and drag-and-drop both work
- [ ] Tests use generated fixture PDFs (text and image-only) and one realistic ingestion test with a `samples/` PDF

## Blocked by

- 001 — Walking skeleton
