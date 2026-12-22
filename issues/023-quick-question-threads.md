---
title: "Select text in the chat: Add to chat, Quick question threads"
labels: [ready-for-agent]
status: open
---

## Parent

000-spec.md (extends 013 — Text selection becomes an artifact, 022 — Translate selected text)

## Problem Statement

When I read a long answer in the chat and want to ask a small clarifying question about something in the middle of it, I have to ask it in the same chat. A new answer is generated below, I haven't finished the old one, and it becomes scrolling hell to find the place where I was.

## Solution

Selecting text inside a chat message shows a selection popup, like the one for PDF text:

1. **Add to chat** — adds the selected text as an artifact to the active chat's input, as for PDF text.
2. **Quick question** — opens a floating **thread popup** over the chat panel. Its input already holds the selection as a chip; the reader asks about it there. The thread has the full context of the chat so far, but from then on it is a **branch**: the main chat never sees it, and it never sees what the main chat says later.
3. **Translate** / **Translate to** — as in 022.

Once a chat has threads, a **Threads** dropdown appears below the chat tabs: **main** (the chat itself) and one entry per thread. Picking a thread reopens it in the popup; picking main closes the popup.

## User Stories

### Selecting chat text
1. As a reader, I want a selection popup when I select text in any chat message (mine or the assistant's), so that I can act on part of an answer.
2. As a reader, I want the popup to offer Add to chat, Quick question, Translate and Translate to (no Highlight), stacked vertically like the PDF popup.
3. As a reader, I want "Add to chat" to put the selection into the main chat's input as a chip marked "from chat", so that I can quote part of an earlier answer in my next message.
4. As a reader, I want inside a thread popup only "Add to chat" (to the thread's input), so that threads do not nest.

### Quick question
5. As a reader, I want "Quick question" to open a popup over the chat panel with an input holding the selection as a chip and nothing else, so that I can ask about it without leaving my place in main.
6. As a reader, I want the popup to show only the thread's own messages, never the main chat's history, so that it stays small.
7. As a reader, I want the thread to know everything the main chat said up to its last finished message, so that I don't have to re-explain.
8. As a reader, I want to send the chip alone with no question, and get the passage explained, so that "what does this mean?" is one click.
9. As a reader, I want short, to-the-point answers in a thread, so that it stays a quick side question.
10. As a reader, I want to ask follow-ups in the thread, so that a clarification can take a few turns.
11. As a reader, I want main to stay exactly where I was reading while the popup is open, so that I can go back to it.
12. As a reader, I want the popup to close on ✕ or Esc but not on a click outside, so that a stray click does not lose the answer.
13. As a reader, I want closing the popup during a reply not to stop it, so that I can come back to a finished answer; the popup has its own Stop button.
14. As a reader, I want Quick question unavailable while a reply is in progress anywhere (as for chat), with a short note why.
15. As a reader, I want closing the popup before sending to leave nothing behind.

### Threads dropdown
16. As a reader, I want a "Threads" dropdown below the chat tabs once the active chat has a thread, so that I can find my side questions.
17. As a reader, I want it to list "main" and each thread, newest first, named from its first question (like chat auto-titles), so that I can tell them apart.
18. As a reader, I want picking a thread to reopen it in the popup, and picking "main" to close the popup.
19. As a reader, I want to delete a thread with ✕ in the dropdown.
20. As a reader, I want threads kept across reloads (the popup starts closed), and deleted with their chat.

## Implementation Decisions

- **A thread is a child chat**: new columns on `chats`: `parent_chat_id` (references chats, `ON DELETE CASCADE`) and `forked_after_message_id` (the parent's last finished message when the thread was created). Threads reuse messages, artifacts, streaming, stop and error handling. Thread rows are never listed as chat tabs and cannot become the book's active chat. Threads are one level deep: a thread cannot have threads.
- **Created on first send**: the thread row is created when the first quick question is sent, not when the popup opens. Before that the chip lives only in the popup (frontend state); on send it becomes the thread's artifact and attaches to the first message.
- **Forked session**: the thread's first request resumes the parent's `session_id` with `fork_session=True` (claude-agent-sdk), so it starts with the parent's full context and leaves the parent's session unchanged. Add a `fork_session` flag to `ChatRequest`; `ClaudeProvider` passes it through. The new session id is saved on the thread; later thread messages resume it normally. If the parent has no session yet, the thread starts a new session with the parent's transcript up to the fork point.
- **Session lost**: the existing fallback rebuilds a thread with a transcript of the parent's messages up to `forked_after_message_id` plus the thread's own earlier messages. The transcript is sent to the model only, never shown.
- **Thread prompt**: a thread's user content carries a short instruction: this is a side question about the quoted passage; answer briefly and to the point. With no question text, the model is asked to explain the passage. The main chat's system prompt is unchanged.
- **Single flight**: unchanged: one reply across the app, main or thread.
- **New artifact kind `chat_text`**: text quoted from a chat message, with no page number (`page_number` becomes nullable for this kind only, via a migration). The chip and the sent quote show "from chat" instead of "p. N"; the prompt labels it as a quote from earlier in the conversation, not from a book page.
- **API** (suggested): `POST /api/chats/{id}/threads` with the first message (question + selected text) starts the thread and streams its reply like the send endpoint; `GET /api/chats/{id}/threads` lists threads (id, title, created_at); a thread's messages, follow-up sends, stop and `DELETE /api/chats/{thread_id}` reuse the chat endpoints. Chat listing for tabs excludes threads.
- **Frontend**: the chat panel's message list gets a selection popup (reusing the PDF popup's look and the translate module). A new thread popup module renders a small conversation view (reusing the message rendering and input from `conversation.js` where possible) floating over the chat panel, resizable, not draggable. The Threads dropdown sits below the chat tabs and is hidden while the chat has no threads.

## Testing Decisions

- **Seam**: the HTTP API through the FastAPI test client with FakeProvider, as in the chat tests. Popup, dropdown and selection behaviour are verified by running the app.
- **Cases to cover**:
  - starting a thread creates a child chat linked to its parent and fork point; the first request resumes the parent's session with fork on; later thread messages resume the thread's own session without fork
  - the parent's session id and messages are unchanged by a thread
  - threads are not listed as chat tabs and cannot be made active; they are listed under their parent, newest first, auto-titled
  - a thread of a thread is refused
  - sending the chip alone works and the prompt asks to explain the passage; the prompt carries the "brief side question" instruction and the quote
  - session lost in a thread → transcript holds parent messages up to the fork point plus the thread's own, and nothing after the fork point in main
  - a thread cannot start while another reply is in progress (same error as chat)
  - deleting a thread removes it and its messages; deleting the parent chat or the book removes its threads
  - `chat_text` artifact: created without a page, labeled as a chat quote in the prompt, returned with messages

## Out of Scope

- A marker in main on the passage a thread came from (follow-up)
- Threads within threads
- Merging a thread back into main, or main seeing thread content
- Renaming threads
- Dragging the popup; remembering an open popup across reloads
- Highlighting chat text

## Acceptance criteria

- [ ] Selecting text in a chat message shows Add to chat, Quick question, Translate, Translate to, stacked vertically
- [ ] Add to chat adds a "from chat" chip to the main chat's input; it is sent as a quote labeled as from the chat
- [ ] Quick question opens a floating popup with only the selection chip in its input and no main history
- [ ] The thread answers with the main chat's context up to the fork point (forked session) and briefly; the chip alone is explained
- [ ] Follow-ups work in the thread; the main chat is unaffected and stays at its scroll position
- [ ] The popup closes on ✕/Esc, not on outside click; closing does not stop the reply; it has a Stop button
- [ ] Quick question is unavailable while any reply is in progress
- [ ] Closing before sending creates nothing
- [ ] Threads dropdown appears below the chat tabs once the chat has a thread: main + threads, newest first, auto-titled, deletable
- [ ] Picking a thread reopens it in the popup; picking main closes it
- [ ] Inside a thread, selection offers only Add to chat (no nested threads)
- [ ] Threads survive reload and are deleted with their chat or book
- [ ] API cases above are tested
- [ ] Looks right in light and dark theme
