---
title: "Spec: read on the iPhone over home Wi-Fi"
labels: [ready-for-agent]
status: done
---

> Extends 000-spec.md. Build this through its slices, 028–035, in the order given under Further Notes. Don't implement this file as one piece of work.

## Problem Statement

I like to read a bit before I sleep, and in bed I have my iPhone, not my MacBook. Read With Me doesn't work there. It accepts connections only from the Mac itself, it stops responding when the Mac goes to sleep after one idle minute, and its three side-by-side panes don't fit a phone. Even if the page opened, a full PDF page at phone width has tiny text. I don't want to rent or run a separate server just to read at home.

## Solution

In the evening I start **phone mode** on the Mac with one command and put the Mac aside: lid open, on the charger, screen off or locked. My iPhone, paired once with a QR code, opens the app over the home Wi-Fi at the page where I stopped. The Mac stays awake while I read and is allowed to sleep soon after I do.

On the phone the book fills the screen. **Text mode** reflows the page to a comfortable size. Code, formulas and tables scroll sideways, and a diagram opens full screen with a tap, so I can zoom it as I want. I can still ask Claude, translate, and open quick question threads.

Target: iPhone 16 Pro Max, iOS 27.3.1, Safari.

## User Stories

### Starting and pairing
1. As a reader, I want to start phone mode with one explicit command, so that my books are never on the network by accident.
2. As a reader, I want the normal start to stay private to the Mac, so that nothing changes when I read at my desk.
3. As a reader, I want to pair my iPhone by scanning a QR code, so that I don't type a password in bed.
4. As a reader, I want the pairing to last across restarts, so that I scan only once.
5. As a reader, I want the same address every evening, so that a bookmark or Home Screen icon keeps working.
6. As a reader, I want a fallback link with the Mac's IP address, so that I can connect if my router doesn't resolve the Mac's name.
7. As a reader, I want to reset the pairing with a command, so that a lost phone loses access.
8. As a reader, I want unpaired devices to see nothing of my books or chats, so that other people on the Wi-Fi can't read or delete them or use my Claude subscription.
9. As a reader, I want an unpaired device to get a short explanation of how to pair, so that I know what to do on a new phone.
10. As a reader, I want the Mac's own browser to keep working without pairing in phone mode, so that I can use both.

### Keeping the Mac awake
11. As a reader, I want the Mac to stay awake while I read on the phone, so that pages and answers keep loading.
12. As a reader, I want the Mac's screen to be off or locked meanwhile, so that it doesn't light the bedroom.
13. As a reader, I want the Mac to be allowed to sleep after 30 minutes without phone activity, so that it doesn't run all night when I fall asleep.
14. As a reader, I want a hard limit of 2 hours after the start, so that the Mac sleeps whatever happens.
15. As a reader, I want locking the phone to count as inactivity, so that the countdown starts by itself when I fall asleep.
16. As a reader, I want a reply in progress to count as activity, so that a long answer isn't cut off within the limit.
17. As a reader, I want coming back within the limits to keep the Mac awake again, so that a short break costs nothing.
18. As a reader, I want a notice 10 minutes before the limit, so that the end isn't a surprise.
19. As a reader, I want a clear "Your Mac is asleep or phone mode is off" message, so that I don't have to interpret a network error.
20. As a reader, I want the phone to recover by itself when the Mac is back, so that I don't reload by hand.
21. As a reader, I want my Mac's sleep settings left untouched, even after a crash, so that I have nothing to restore.

### Phone layout
22. As a reader, I want the book to fill the phone screen, so that I can concentrate on reading.
23. As a reader, I want the library as a full-screen list, so that I can switch books with a thumb.
24. As a reader, I want to open and add bookmarks on the phone, so that I can mark what to return to.
25. As a reader, I want to go to a page by number, so that I can follow a page reference.
26. As a reader, I want the chat to slide up over the book, so that closing it returns me to the same place.
27. As a reader, I want to switch chats, start a new one and choose the model, so that asking works as on the Mac.
28. As a reader, I want replies to stream, and to stop them, so that I'm not left waiting for a long answer.
29. As a reader, I want formulas and code in replies to render and scroll inside the message, so that they don't break the layout.
30. As a reader, I want to open, continue and close quick question threads, so that side questions stay out of the main chat.
31. As a reader, I want the keyboard never to cover the input, so that I see what I type.
32. As a reader, I want portrait and landscape to work, so that I can hold the phone either way.
33. As a reader, I want the light/dark switch on the phone, so that I can read in the dark.
34. As a reader, I want rarely needed and destructive actions left off the phone, so that I don't delete something half asleep.
35. As a reader, I want the desktop layout unchanged, so that the phone costs me nothing there.

### Selecting text
36. As a reader, I want actions for selected text in a bar at the bottom, so that they don't collide with the iOS menu.
37. As a reader, I want the bar to follow changes made with the selection handles, so that the final selection is used.
38. As a reader, I want to add a book passage to the current chat, a new one or one I pick from a list, and have it open, so that I can ask about what I'm reading in the right chat.
39. As a reader, I want only "Add to new chat" offered when the book has no chats, so that the first question needs no setup.
40. As a reader, I want "Translate" to ask for the language before it sends anything, with the last used one marked, and to show my selected text above the translation, so that I don't wait for a translation I didn't want and can compare the two.
41. As a reader, I want "Quick question" on text selected in a chat message, so that I can clarify an answer in a thread.

### Text mode
42. As a reader, I want prose, headings and lists wrapped to the screen, so that I never scroll sideways to read a line.
43. As a reader, I want code kept as text with its line breaks and indentation, so that it stays correct.
44. As a reader, I want code, separate-line formulas and tables to scroll sideways in their own area, so that they stay legible.
45. As a reader, I want diagrams shown as pictures fitted to the width, so that I see the whole of each one.
46. As a reader, I want to tap a picture to open it full screen, zoom and pan, so that I can read small labels.
47. As a reader, I want closing a picture to return me to the same place, so that I don't lose the line.
48. As a reader, I want a picture of the original wherever the app is unsure, so that I never read garbled text unknowingly.
49. As a reader, I want a button to switch to the original page, so that I can check anything that looks wrong.
50. As a reader, I want repeated headers and footers removed, so that they don't interrupt the text.
51. As a reader, I want small page number markers, so that bookmarks and Claude's page references still make sense.
52. As a reader, I want to change the text size and have it remembered, so that reading is comfortable every night.
53. As a reader, I want one continuous scroll, so that reading feels natural.
54. As a reader, I want a long book to open at my page without waiting for the whole book to be converted.
55. As a reader, I want a page that fails to convert shown as a picture, so that one bad page doesn't stop me.
56. As a reader, I want adding to a chat and Translate to work in text mode as on original pages.
57. As a reader, I want to add a picture to the chat, so that I can ask Claude about a diagram.
58. As a reader, I want to see highlights I made on the Mac, so that my marks are there in bed too.
59. As a reader, I want pictures to keep their original colours in dark mode, so that diagrams stay as the author drew them.

### Continuing between devices
60. As a reader, I want the phone to open at the page I last read on the Mac, and the other way round, so that I can move between them.
61. As a reader, I want chats and threads from the phone to be there on the Mac, so that I can continue the next day.

## Implementation Decisions

**Phone mode and access**
- Phone mode is a command-line flag, and resetting the pairing is another. Only the flag relaxes the loopback rule; the host setting still refuses other addresses.
- Access control is one gate in front of every route, including book files and the frontend, so new routes are protected by default.
- Pairing: a random secret, kept in the data directory and readable only by the user. The QR link carries it once; the server exchanges it for a long-lived `HttpOnly`, `SameSite=Strict` cookie and redirects to a clean URL. The secret never reaches the logs.
- The Mac itself is recognised by the connection's peer address, never by a request header. Requests with an unknown `Host` are refused.
- The address is `read-with-me.local`, a name the app announces itself, with the IP address as a fallback. The Mac's own `.local` name proved unreliable (037). Traffic is plain HTTP; this is an accepted risk on the home Wi-Fi.

**Keeping awake**
- Idle sleep is prevented with the macOS `caffeinate` tool tied to the app's process, so any exit releases it. System power settings are never changed.
- A keep-awake module decides when to hold and release. It gets its clock and its hold/release action from outside.
- The phone reports activity with a heartbeat while its page is visible. Requests from the Mac's browser don't count. Limits use wall-clock time.

**Frontend**
- The phone layout is chosen by touch input plus a small screen side, so landscape counts and a narrow desktop window doesn't. There is one frontend and no separate mobile site.
- Actions on a selection (ask, translate, quick question) are separated from how they are triggered and shown, so the desktop popups and the phone's bar share them.
- The source of a selected passage sits behind a small interface with two implementations: the PDF text layer and text mode.

**Text mode**
- Conversion uses rules on the Mac, not Claude: it is free, private and repeatable, and can't reword the book.
- A conversion module turns one PDF page into an ordered list of blocks: prose, heading, list, code, or picture, where a picture is a formula, table, diagram or unsure region. Each word keeps its page and its box as fractions of the page size, as highlights do.
- Results are saved per book with a converter version, starting with the page being read, and are deleted with the book.
- Results stay out of the assistant's reach. Its tools work in the book's directory, and its view of the book must not change.
- Book text is untrusted and is inserted as text, never as HTML.
- The PDF library is chosen in the prototype. A restrictive licence needs the reader's approval.

**Data and API**
- No change to the existing tables is expected. Reading position stays the page number; text size and the chosen view live in the phone's browser.
- An open page goes to the page last read on another device when the reader comes back to it: the tab is shown or focused again, or is used after 5 seconds without input. Who is reading there isn't moved. With `expected_last_page`, saving a page is refused (409) if another device moved on meanwhile, so an old position never replaces a newer one.
- New API: pairing, heartbeat with the remaining time, converted pages and their pictures. Artifacts, threads, translation, bookmarks and highlights reuse today's API.

## Testing Decisions

- **Good tests check external behaviour only**, as in 000-spec: what a device gets back over HTTP and what a later request shows, not internal functions.
- **Primary seam: the HTTP API (existing).** FastAPI's test client with a real temporary data directory, real SQLite and the FakeProvider. The client's peer address, host and cookies can be set, so "the Mac", "a paired phone" and "a stranger" are three clients of the same app.
  - Access: a stranger gets nothing from any route, checked over the app's full route list so a new route can't be missed; pairing, clean redirect, persistence across restart, reset, unknown host.
  - Keeping awake: a fake clock and a recording hold/release are injected where the app is created, like the FakeProvider. Heartbeats go through the API; the tests assert when the Mac is held and released.
  - Text mode: the process that converts pages is injected in the same way. It is an accepted injection point, because a page that hangs, one that crashes the converter, the order of conversion and a newer converter version can't be brought about by uploading a PDF. The injected process runs the real converter; results are still judged over HTTP, except for two facts that no request can show: nothing stays on disk of a deleted book, and nothing is added to the directory the assistant works in.
  - Text mode: generated PDFs are uploaded and their converted pages requested: reading order, joined hyphens, code line breaks, pictures for drawn regions, headers and footers removed, a failing page, a scanned book, deletion with the book.
- **Secondary seam: the entry point (existing).** The run function with a recording server: the flags, the refused host setting, the reset command.
- **No new seam** is introduced, and there are still no automated frontend tests. Layout, touch selection, zoom and real sleep behaviour are checked by hand on the iPhone, as listed in each slice.
- **Prior art:** the entry point, artifact, thread and highlight tests, and the PDF fixtures, which need to grow to draw lines, several fonts and columns of text.
- My own books are never used in tests; they are judged by eye in the prototype.

## Out of Scope

- Scanned books: no OCR and no special work. They open as original pages. "Português em Foco 1" doesn't need to work well on the phone.
- Offline reading, access from outside the home network, HTTPS.
- Starting or waking the Mac from the phone, keeping it awake with the lid closed, extending the 2 hours.
- On the phone: adding and deleting books, renaming and deleting chats and threads, search inside the book, drag-to-capture screenshots, creating highlights.
- Text mode on the desktop.
- Font, line spacing and margin settings.
- Recolouring pictures for dark mode.
- Other phones, tablets and browsers; they may work but aren't checked.

## Further Notes

**Slices, in order**
1. 028 — text mode prototype, first because it's the riskiest part
2. 029 — phone access and pairing; 030 — keep the Mac awake
3. 031 — phone layout; 032 — touch selection
4. 033 — text mode; 034 — ask about a picture; 035 — show highlights

029–032 are useful without text mode and don't wait for 028. If the prototype fails, they still give original pages with pinch zoom on the phone.

**Findings about the current books**
- 8 of 9 have a text layer. The pages viewed from the four main technical books are single-column, which suits reflow.
- Most diagrams are drawn from lines and small text rather than stored as images, so finding their edges is the main difficulty.

**Open risks**
- A Home Screen icon may not share Safari's cookie and may need its own pairing. To be tested in 029.
- Long books may use too much memory in Safari on original pages. To be tested in 031.
