---
title: "Bundled Portuguese book: unpack from the archive, protect from deletion, serve audio"
labels: [ready-for-agent]
status: open
---

## Parent

026-portuguese-book-spec.md. Branch `portuguese-book` only, never `main`. Read the spec first: its decisions, testing rules and out-of-scope list apply here.

## What to build

User stories 1-10. On start, before requests are accepted, the app makes sure the book in `data/portuguese-book.zip` (`book.pdf`, `audio/01.mp3` ... `audio/72.mp3`) is in the library and its audio is unpacked.

- The unpacked audio and a small marker file live in the book's own directory. The marker is how later starts recognize the book without hashing 220 MB again; no database change.
- Without a marker, an existing book whose PDF is identical to the archive's is adopted (compare sizes first, then hashes). Otherwise the book is added. If the reader deleted it while on `main`, it is added again.
- An interrupted first start must be repaired by the next one: write files under a temporary name, then rename; write the marker last.
- Only the expected entries are read; anything else (`__MACOSX`, `._*`, `..` paths) is ignored. Entry names never decide where a file is written.
- Missing archive: start normally, silently or with an info log line. Damaged or incomplete archive: a clear log message, start normally. If the book is already set up, a missing or damaged archive changes nothing.

### API contract

- Book JSON gets `bundled: bool`.
- `DELETE /api/books/{id}` of the bundled book: 409 with a readable message.
- `GET /api/books/{id}/audio/{track}`: `audio/mpeg`, range requests work (206). 404 for another book or an unknown track.

### Frontend

For the bundled book the library shows no delete button and no "no text layer" notice.

## Acceptance criteria

- [x] First start adds the book; the second start adds nothing and does not read the PDF again
- [x] An identical existing copy is adopted with its chats, bookmarks and reading position
- [x] Missing, damaged and incomplete archives do not stop the app
- [x] The bundled book cannot be deleted; others can
- [x] Audio: full request, range request, unknown track, other book
- [x] No database schema change

## Blocked by

None
