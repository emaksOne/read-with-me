# Spec: Read With Me — local PDF reader with AI chat

## Problem Statement

When I read technical books and papers as PDFs, I constantly want to ask questions about what I'm reading: "what does this formula mean?", "how does this relate to chapter 2?", "explain this diagram". Today that means copying text or taking screenshots, switching to a separate chat app, pasting, re-explaining which book and page I'm on, and losing that conversation context the next time I open the book. I already pay for a Claude subscription and don't want to pay again for API tokens just to get an assistant next to my reader. I want something simple that runs on my own machine.

## Solution

A local, single-user web app, started with one command, that opens in the browser:

- **Left sidebar** — my library of uploaded PDF books. Add (button or drag-and-drop), switch, delete. Hideable.
- **Center** — a PDF viewer (continuous scroll, zoom, go-to-page, in-book search) for the currently open book, reopening at the page where I left off.
- **Right panel** — an AI chat about the current book, with multiple chats as tabs (create, rename, delete). Hideable.

While reading I can select text and click **"Add to chat"**, or click a screenshot button and drag a region over the page. Each becomes a removable **artifact** chip in the chat input; I can attach several, then ask my question. The assistant (Claude, running through my own Claude subscription via the Claude Agent SDK) sees the book title, the page I'm on, my artifacts, and can itself search and read the whole book and the web to answer. Replies stream in with Markdown, code and math rendered. Everything persists across restarts.

## User Stories

### Starting the app
1. As a reader, I want to start the app with a single command, so that I don't have to manage multiple processes.
2. As a reader, I want the browser to open automatically when the app starts, so that I can begin reading immediately.
3. As a reader, I want the app to run inside its own Python virtual environment managed by uv, so that it never touches or depends on my system Python.
4. As a reader, I want the app to listen only on localhost, so that no one else on my network can use my subscription or see my books.
5. As a reader, I want the app to refuse to start if an Anthropic API key is present in the environment, so that I am never silently billed for API tokens instead of using my subscription.
6. As a reader, I want a clear startup message explaining why it refused to start, so that I know to unset the API key.
7. As a reader, I want an explicit, off-by-default configuration option to allow API-key billing, so that I can opt in deliberately if I ever choose to.

### Library (left sidebar)
8. As a reader, I want to add a PDF via an "Add book" button with a file picker, so that I can bring books into the app.
9. As a reader, I want to drag and drop a PDF onto the sidebar, so that adding books is quick.
10. As a reader, I want uploaded books to be copied into the app's own data folder, so that they remain available even if I move or delete the original file.
11. As a reader, I want non-PDF files to be rejected with a clear message, so that I don't end up with broken entries.
12. As a reader, I want to see a list of all my books by title, so that I can pick what to read.
13. As a reader, I want the book title taken from the PDF's metadata, falling back to the file name, so that the list is readable.
14. As a reader, I want to click a book to open it in the viewer, so that I can switch between books.
15. As a reader, I want the currently open book highlighted in the list, so that I know what I'm reading.
16. As a reader, I want to delete a book from the sidebar, so that I can keep my library tidy.
17. As a reader, I want a confirmation dialog before a book is deleted, so that I don't lose it (and its chats) by accident.
18. As a reader, I want deleting a book to also delete its chats, messages, artifacts and stored files, so that nothing orphaned is left behind.
19. As a reader, I want to hide and show the sidebar with a button and with Cmd/Ctrl+B, so that I can maximize reading space.
20. As a reader, I want to resize the sidebar by dragging its edge, so that long titles fit.
21. As a reader, I want a notice on books that have no text layer (scanned PDFs), so that I understand why text selection and AI book search don't work for them.

### Viewer (center)
22. As a reader, I want only one book open at a time in the viewer, so that the interface stays simple.
23. As a reader, I want continuous vertical scrolling through pages, so that reading feels natural.
24. As a reader, I want zoom in, zoom out and fit-to-width controls, so that I can read comfortably on any screen.
25. As a reader, I want to see the current page number and total pages, so that I know where I am.
26. As a reader, I want to type a page number to jump to it, so that I can navigate quickly.
27. As a reader, I want Cmd/Ctrl+F to search text inside the book with next/previous navigation, so that I can find passages.
28. As a reader, I want a book to reopen at the page I was last on, so that I can resume reading after switching books or restarting the app.
29. As a reader, I want to select text on a page as in a normal document, so that I can pick passages to discuss.
30. As a reader, I want PDF pages to keep their original colors regardless of the app theme, so that figures look correct.

### Text selection → artifact
31. As a reader, I want a small popup with an "Add to chat" button to appear next to my selection, so that I can send the passage to the chat in one click.
32. As a reader, I want the popup to disappear when I clear the selection or click elsewhere, so that it doesn't get in the way.
33. As a reader, I want "Add to chat" to create a text artifact chip in the chat input and focus the input, so that I can immediately type my question.
34. As a reader, I want the text artifact to record the page number it came from, so that both I and the assistant know its location.
35. As a reader, I want the chat panel to open automatically if it is hidden when I add an artifact, so that I can see what I added.
36. As a reader, I want "Add to chat" to target the currently active chat tab, creating a chat if the book has none, so that it always works.

### Screenshot → artifact
37. As a reader, I want a screenshot button in the chat panel, so that I can capture figures, tables and formulas that don't select well as text.
38. As a reader, I want clicking the screenshot button to let me drag a rectangle over the PDF viewer, so that I capture exactly the region I care about.
39. As a reader, I want to cancel screenshot mode with Escape, so that I can back out.
40. As a reader, I want the captured region to be taken from the rendered page in the browser, so that no OS screen-recording permission is needed.
41. As a reader, I want a screenshot to become an image artifact chip with a thumbnail, so that I can see what I captured.
42. As a reader, I want the screenshot artifact to record the page number it came from, so that its location is known.
43. As a reader, I want screenshot capture to work on scanned books too, so that I can still ask about pages without a text layer.

### Artifacts in the chat input
44. As a reader, I want to attach multiple artifacts (any mix of text and screenshots) before sending, so that I can ask about several passages at once.
45. As a reader, I want each pending artifact chip to have a ✕ button, so that I can remove ones I added by mistake.
46. As a reader, I want pending artifacts to be kept per chat, so that switching tabs doesn't mix them up.
47. As a reader, I want to be able to send artifacts with an empty or short question, so that "explain this" style requests are quick.

### Chats (right panel)
48. As a reader, I want each chat to belong to one book, so that conversations stay focused on that book.
49. As a reader, I want the chat panel to show only the current book's chats as tabs, so that I'm not distracted by other books.
50. As a reader, I want a "+" button to create a new chat tab, so that I can start a fresh topic.
51. As a reader, I want new chats named "New chat" and auto-renamed from the first ~40 characters of my first message, so that tabs are identifiable without effort.
52. As a reader, I want to rename a chat by double-clicking its tab, so that I can give it a meaningful name.
53. As a reader, I want to delete a chat tab, with a confirmation, so that I can remove conversations I no longer need without accidents.
54. As a reader, I want the active chat tab per book to be remembered, so that I return to where I was.
55. As a reader, I want to hide and show the chat panel with a button and with Cmd/Ctrl+J, so that I can read distraction-free.
56. As a reader, I want to resize the chat panel by dragging its edge, so that I can give long answers more room.
57. As a reader, I want panel sizes and visibility remembered between sessions, so that my layout persists.
58. As a reader, I want a model dropdown (Sonnet / Opus / Haiku) per chat, defaulting to Sonnet, so that I can trade speed for depth.

### Asking and answering
59. As a reader, I want to send a message with Enter (Shift+Enter for newline), so that chatting is fast.
60. As a reader, I want the assistant to automatically know the book title and the text of the page I'm currently on, so that I don't have to explain context.
61. As a reader, I want the assistant to be able to search and read the entire book on its own, so that it can answer questions that span chapters.
62. As a reader, I want the assistant to cite page numbers when it uses material from the book, so that I can verify answers.
63. As a reader, I want the assistant to be able to search the web (on by default), so that it can bring in background knowledge and up-to-date sources.
64. As a reader, I want the assistant to be strictly read-only — no shell, no writing files, no access outside the book's folder (apart from web search) — so that it can't damage my machine.
65. As a reader, I want the assistant to see my screenshots as images, so that it can explain figures and formulas.
66. As a reader, I want replies to stream token by token, so that I can start reading right away.
67. As a reader, I want replies rendered as Markdown with code highlighting and LaTeX math, so that technical answers are readable.
68. As a reader, I want a Stop button to cancel a reply in progress, so that I don't wait for an answer I no longer need.
69. As a reader, I want the partial text of a stopped reply kept in the chat, so that I don't lose what was already written.
70. As a reader, I want only one reply in progress across the whole app, with Send disabled everywhere while it streams, so that behavior is simple and predictable.
71. As a reader, I want each chat to remember the whole conversation, so that I can ask follow-up questions.
72. As a reader, I want follow-ups to keep working even if the underlying Claude session is lost (e.g. after cleanup), so that old chats never become unusable.

### Sent messages and history
73. As a reader, I want sent artifacts to appear inside my message bubble — text as a quote block, screenshots as thumbnails — so that the history shows exactly what I asked about.
74. As a reader, I want sent artifacts to be non-deletable, so that the conversation history stays accurate.
75. As a reader, I want each artifact to show its page number, and clicking it to jump the viewer to that page, so that I can return to the source.
76. As a reader, I want to click a screenshot thumbnail to view it larger, so that I can inspect it.
77. As a reader, I want all chats, messages and artifacts to persist across app restarts, so that my study history is never lost.

### Errors
78. As a reader, I want a clear inline error in the chat if Claude is not logged in, telling me to run `claude` and log in, so that I know how to fix it.
79. As a reader, I want a clear inline error if my subscription usage limit is reached (with the reset time if available), so that I understand why there's no answer.
80. As a reader, I want any other assistant failure shown inline in the chat without breaking the app, so that I can retry.
81. As a reader, I want a failed message to stay in the history with my artifacts, so that I can resend without re-collecting them.

### Look and feel
82. As a reader, I want the app to follow my system's light/dark theme, so that it's comfortable at night.
83. As a reader, I want a clean, minimal UI, so that the focus stays on reading.

## Implementation Decisions

### Architecture
- **Backend:** Python 3.12, FastAPI, run via uv in a project virtual environment. System Python is never used. One process serves both the JSON/streaming API and the static frontend. Binds to `127.0.0.1:8000` and opens the browser on startup.
- **Frontend:** plain HTML/CSS/JavaScript with pdf.js (viewer, text layer, find), a Markdown renderer, a syntax highlighter and KaTeX — vendored or loaded as static assets. **No build step, no framework.**
- **Storage:** SQLite database plus a git-ignored `data/` directory in the repo. Each book has its own directory holding the original PDF, an extracted text file, and its screenshot images.
- **Single user, no auth.** Localhost binding is the only access control.

### Modules (backend)
- **Config** — data directory, host/port, default model, web search toggle (default on), `allow_api_key` (default off). Startup guard: if `ANTHROPIC_API_KEY` is set and `allow_api_key` is off, exit with an explanatory message.
- **Storage** — the SQLite repository. The only module that touches the database. Exposes operations on books, chats, messages and artifacts; enforces cascading deletes.
- **Book ingestion** — given an uploaded PDF: validate it, copy it into the book directory, read title metadata and page count, and extract text page by page into a text file with explicit page markers (e.g. a `=== Page N ===` header per page) so the agent's grep/read results carry page numbers. Flag the book as `has_text_layer = false` when extraction yields (almost) no text. Use a pure-Python PDF library (pypdf or PyMuPDF). No OCR.
- **Prompt builder** — turns (book, current page number, current page text, artifacts, user question) into the provider input: a system prompt (role, book title, where the book files are, "cite page numbers", read-only context) and a user turn with the current page text, text artifacts as quoted blocks labeled with page numbers, screenshot artifacts as image content blocks, then the question.
- **ChatProvider interface** — the seam between the app and any LLM. Shape:
  - `stream(request) -> async iterator of events`, where the request carries the system prompt, user content (text + images), model, the working directory (the book's folder), the allowed tools, and an optional resume session id.
  - Events: `text_delta(text)`, `session(session_id)`, `done`, `error(kind, message, reset_at?)` with `kind ∈ {not_logged_in, usage_limit, other}`.
  - Cancellation through task cancellation by the caller.
- **ClaudeProvider** — the `ChatProvider` implementation built on `claude-agent-sdk`, which uses the bundled Claude Code CLI and its existing subscription login. Working directory = the book's folder; allowed tools = Read, Grep, Glob, plus WebSearch (and WebFetch) when web search is enabled; everything else (Bash, Write, Edit, etc.) disallowed; permission mode non-interactive. Must not use "bare" mode (which ignores subscription login). Maps SDK errors to the event error kinds. Resumes the chat's session when a session id is given.
- **FakeProvider** — a test-only `ChatProvider` that records the requests it receives and replays scripted events (text deltas, session id, errors, slow streams for cancellation tests).
- **Chat service** — orchestrates sending a message: holds the **global single-flight lock** (one reply at a time across the app; a second send is rejected with a "busy" response), persists the user message and its artifacts, builds the prompt, calls the provider, streams events to the client, persists the assistant message (including partial text on stop or error), stores the provider session id on the chat, auto-names the chat from the first message, and handles stop requests.
- **Session recovery** — if resuming a stored session fails, the chat service retries once without a resume id, prepending a compact transcript of the chat's prior messages to the prompt, and stores the new session id.
- **API routes** — thin HTTP layer over the above.

### Data model (SQLite)
- **books**: id, title, filename, page_count, has_text_layer, last_page, active_chat_id (nullable), created_at.
- **chats**: id, book_id → books (cascade), title, model, session_id (nullable), created_at.
- **messages**: id, chat_id → chats (cascade), role (`user` | `assistant`), content, status (`complete` | `stopped` | `error`), error_kind (nullable), created_at.
- **artifacts**: id, chat_id → chats (cascade), message_id → messages (nullable while pending; set on send), kind (`text` | `screenshot`), text (for text kind), image file name (for screenshot kind), page_number, created_at.
- Pending artifacts (message_id null) are stored on the server, so they survive reloads and are scoped per chat.

### API contract (JSON over HTTP; streaming over Server-Sent Events)
- `GET /api/books`, `POST /api/books` (multipart upload), `GET /api/books/{id}`, `PATCH /api/books/{id}` (last_page, active_chat_id), `DELETE /api/books/{id}`, `GET /api/books/{id}/file` (the PDF).
- `GET /api/books/{id}/chats`, `POST /api/books/{id}/chats`, `PATCH /api/chats/{id}` (title, model), `DELETE /api/chats/{id}`, `GET /api/chats/{id}/messages` (with their artifacts).
- `POST /api/chats/{id}/artifacts` (text: JSON with text + page; screenshot: multipart PNG + page), `GET /api/chats/{id}/artifacts?pending=true`, `DELETE /api/artifacts/{id}` (only while pending; sent artifacts return 409), `GET /api/artifacts/{id}/image`.
- `POST /api/chats/{id}/messages` with `{content, current_page, current_page_text}` → SSE stream of `text`, `session`, `error`, `done`, `stopped` events. Attaches all of the chat's pending artifacts to the new user message. Returns 409 if another reply is in progress.
- `POST /api/replies/stop` with optional `{chat_id}` — cancels the reply in progress (409 if it belongs to another chat than the one named); the reply keeps running if the browser that sent it disconnects.
- `GET /api/status` → `{replying, chat_id}` — whether a reply is in progress, and in which chat (so the UI can disable Send across tabs and reloads, and offer Stop in that chat).
- The current page text is sent by the browser (from pdf.js) rather than recomputed on the server, so it matches exactly what the reader sees.

### Frontend behaviors
- Three-pane layout with draggable dividers; sidebar and chat visibility and widths saved in localStorage; Cmd/Ctrl+B and Cmd/Ctrl+J toggles.
- The viewer reports the current page to the backend (debounced) to persist last_page.
- The selection popup appears on mouseup over the text layer with a non-empty selection.
- Screenshot mode: an overlay over the viewer; on drag-release, crop from the rendered page canvas(es) at device pixel ratio, encode as PNG and upload as a screenshot artifact with the page number under the rectangle. Escape cancels.
- While a reply streams, Send is disabled in all chats; a Stop button replaces Send in the streaming chat.
- Theme via `prefers-color-scheme`; the PDF canvas is never recolored.

## Testing Decisions

- **Good tests check external behavior only**, through the same HTTP API the browser uses. They assert on responses, SSE event sequences, what the provider was asked, and observable state via subsequent API calls — never on internal functions, SQL or private module structure. The internals (storage, ingestion, prompt builder, chat service) can then be refactored freely.
- **Primary seam: the HTTP API.** pytest with FastAPI's test client, a real temporary data directory, a real SQLite file, and the **FakeProvider** injected in place of Claude. Small sample PDFs are generated in fixtures (one with text, one image-only) and the repo's `samples/` PDFs are used for one realistic ingestion test. Covered behaviors:
  - Book upload: stored, title and page count, text file with page markers, the no-text-layer flag, non-PDF rejection.
  - Book update and delete (last_page persistence, cascade removes chats, messages, artifacts and files).
  - Chat CRUD, auto-naming from the first message, rename, model per chat.
  - Artifacts: create text and screenshot, list pending, delete pending, deleting a sent artifact is refused, artifacts attach to the message on send.
  - Prompt contents as seen by FakeProvider: book title, current page text, text artifacts with page numbers, screenshots as images, the question, model, working directory, allowed tools (with and without web search).
  - Sessions: session id stored and passed as resume on the next message; recovery path when resume fails (retry with a transcript).
  - The global single-flight lock (a concurrent send gets 409; status endpoint), stop (partial text saved as `stopped`).
  - Error mapping (not_logged_in, usage_limit with reset time, other) into SSE error events and persisted message status.
  - Startup guard with `ANTHROPIC_API_KEY` set.
- **Secondary, opt-in: a ClaudeProvider smoke test.** A single pytest marked (e.g. `live`) and skipped by default. It sends one tiny prompt through the real `claude-agent-sdk` using the subscription and checks that streaming works, a session id comes back, and a disallowed tool is not used. Run manually only, so normal runs consume no subscription usage.
- **No frontend automated tests in v1.** The frontend is verified by hand.
- **Prior art:** none — new repository. These tests set the pattern.

## Out of Scope

- Docker / docker-compose packaging (planned follow-up using a `CLAUDE_CODE_OAUTH_TOKEN` from `claude setup-token`).
- Codex (or any non-Claude) provider — the `ChatProvider` interface leaves room for it.
- OCR for scanned PDFs.
- PDF outline / table-of-contents navigation.
- Preset popup actions ("Explain", "Translate", …).
- Chat export.
- Highlights or annotations stored in the PDF.
- Concurrent replies (more than one in progress).
- Multi-user support, authentication, remote access.
- Frontend automated tests.
- Non-PDF formats (EPUB, etc.).

## Further Notes

- **Subscription usage and Anthropic policy.** `claude-agent-sdk` uses the Claude Code CLI's existing login (or `CLAUDE_CODE_OAUTH_TOKEN`), so usage counts against the user's Pro/Max subscription limits. Anthropic's docs prohibit *third-party developers* from offering claude.ai login or routing requests through subscription credentials on behalf of their users, and they note that plan limits "assume ordinary, individual usage of Claude Code and the Agent SDK". The Consumer Terms contain a general clause against automated access without an API key. A personal, localhost-only, single-user tool is not explicitly addressed. This app must stay personal: never distributed as a hosted service, never shared with other users. Sources: the Agent SDK overview, Claude Code Authentication, and Legal & compliance pages; Anthropic Consumer Terms.
- `ANTHROPIC_API_KEY` takes precedence over subscription login in Claude Code's auth order — hence the startup guard.
- Long conversations rely on Claude Code's own context compaction within a resumed session.
- The design keeps one seam (HTTP API + ChatProvider fake), so a future Codex provider only needs a new `ChatProvider` implementation plus its own opt-in smoke test.
