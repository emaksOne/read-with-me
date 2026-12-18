---
title: "Translate selected text (Translate / Translate to) and a vertical selection popup"
labels: [ready-for-agent]
status: open
---

## Parent

000-spec.md (extends 013 — Text selection becomes an artifact, 016 — Highlight text)

## Problem Statement

While reading a book in a language I know less well, I often hit a word, a phrase or a whole sentence I don't fully understand. Today I have to copy it into a separate translator, lose my place, and a word-by-word translation often misses what it means *in this sentence*.

## Solution

The popup that appears next to a text selection gets two new options, beside "Add to chat" and "Highlight":

1. **Translate** — translates the selection into the default target language, **Ukrainian**.
2. **Translate to** — a dropdown with the target language to use: **Ukrainian, English, Russian**. Picking a language translates the selection into it.

The result appears in a **pop-up** next to the selection.

- **Word or short phrase selected**: the pop-up shows the translation of the selected text *and*, below it, how it is translated **in the context of the sentence** it sits in (the sentence is shown too, so the reader sees which meaning was picked).
- **Sentence (or longer) selected**: the pop-up shows the translation of the selected text only.

The **last 5 translations are stored**. Selecting the same text again with the same target language shows the stored result at once, with no new call to the assistant.

The selection popup now lays its options out **vertically** (one under another) instead of in a row.

## User Stories

### Translate
1. As a reader, I want a "Translate" option in the selection popup, so that I can translate a passage in one click.
2. As a reader, I want Ukrainian to be the target of "Translate" without choosing anything, so that the common case is one click.
3. As a reader, I want "Translate to" with a dropdown of Ukrainian, English and Russian, so that I can pick another target language.
4. As a reader, I want it to work for a single word, a phrase or a full sentence, so that I don't need different tools.

### Result
5. As a reader, I want the result in a pop-up near the selection, so that I stay on the page and keep my place.
6. As a reader, I want a word or phrase translation to come with its meaning in the sentence context, so that I get the right sense of ambiguous words.
7. As a reader, I want the sentence the word came from shown with that contextual translation, so that I can check it.
8. As a reader, I want a sentence translation to show just the translation, so that the pop-up stays short.
9. As a reader, I want a visible loading state while the translation is being produced, so that I know something is happening.
10. As a reader, I want a clear error in the pop-up (e.g. not logged in to Claude, usage limit) with a way to retry, so that a failure is not silent.
11. As a reader, I want the pop-up to close on Esc, a click elsewhere or a new selection, so that it doesn't get in the way.

### Cache of the last 5
12. As a reader, I want the last 5 translations remembered, so that selecting the same text again is instant and costs no extra call.
13. As a reader, I want the same text translated to a *different* language to be a separate entry, so that changing the language gives a fresh result.
14. As a reader, I want the oldest entry dropped when a sixth is added, so that the store stays small.
15. As a reader, I want re-using a stored entry to count as recent use, so that what I look at often stays in the last 5.
16. As a reader, I want a failed translation never stored, so that a retry really retries.

### Popup layout
17. As a reader, I want the options in the selection popup stacked vertically, so that the longer list stays compact and readable.
18. As a reader, I want "Add to chat" and "Highlight" to behave exactly as before, only laid out vertically.

## Implementation Decisions

- **Backend endpoint**: `POST /api/translate` with JSON `{book_id, text, context, target}`; `target` is one of `uk`, `en`, `ru` (anything else → 422). The reply is JSON `{translation, in_context}` where `in_context` is `null` for a sentence. Reuse the existing `ChatProvider` seam with a one-shot, **tool-less** request (no resume, no session saved, no chat message created) and a short dedicated prompt; keep the prompt next to the other prompts. Error mapping is the same as in chat (not logged in / usage limit / other).
- **Word/phrase vs sentence**: decided on the server so it is testable. Treat the selection as a word/phrase when it has no sentence-ending punctuation inside and is short (suggested: up to ~6 words); otherwise a sentence. Context is only used for word/phrase.
- **Context sentence**: the frontend takes the sentence around the selection from the text layer of the page (the text between the previous and the next sentence end, capped in length). If it can't be found, send the selection itself and the result simply has no contextual part.
- **Cache**: the last 5 results, keyed by normalized text (trimmed, whitespace collapsed) + target language. It lives in the frontend (local storage, survives reload) so repeat selections need no request at all. Backend stays stateless. (Assumption to confirm: per-browser storage is enough; no per-book scoping needed.)
- **Frontend**: a new module next to `highlights.js`, hooked into the selection popup in the same way "Highlight" is. "Translate to" opens the language list inline in the popup (same pattern as the highlight color picker). The popup container changes from a row to a column using existing theme variables; check the highlight color picker and the new language list still fit.
- **Languages** are a small constant list (code + label) so more can be added later.

## Testing Decisions

- **Seam**: the HTTP API through the FastAPI test client with the **FakeProvider** injected (as in the chat tests). Frontend behaviour (popup layout, pop-up, cache) is verified by running the app, as in 013/016.
- **Cases to cover**:
  - word with context → `translation` and `in_context` both present; the prompt sent to the provider contains the text, the context and the target language
  - sentence → `in_context` is `null`
  - unsupported target language → 422
  - empty text → 422
  - provider errors (not logged in, usage limit, other) → the same clear error kinds as in chat
  - translating creates no chat, message or session
  - the provider is called without tools

## Out of Scope

- More languages than Ukrainian, English, Russian (list is easy to extend later)
- Auto-detecting or choosing the source language (the model handles it)
- Translating the whole page or book
- Saving translations to a vocabulary list, notes or the chat
- Text-to-speech / pronunciation
- Translating text in scanned pages (no text layer)
- Changing the default target language in settings

## Acceptance criteria

- [ ] The selection popup shows "Add to chat", "Highlight", "Translate" and "Translate to", stacked vertically
- [ ] "Add to chat" and "Highlight" behave as before (including the color picker)
- [ ] "Translate" translates into Ukrainian
- [ ] "Translate to" offers Ukrainian, English, Russian and translates into the chosen one
- [ ] The result is shown in a pop-up near the selection, with a loading state and a clear error with retry
- [ ] A word or phrase shows its translation plus the translation in the sentence context, with that sentence
- [ ] A sentence shows only its translation
- [ ] The last 5 translations are stored; repeating the same text + language shows the stored result with no request
- [ ] Same text with another language is a separate entry; the oldest is dropped after 5; failed results are not stored
- [ ] The pop-up closes on Esc, outside click or new selection
- [ ] API cases above are tested (word, sentence, bad language, empty text, provider errors, no chat/session created, no tools)
- [ ] Looks right in light and dark theme
