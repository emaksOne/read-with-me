---
title: "Check phone mode on the iPhone"
labels: [ready-for-human]
status: open
---

## Parent

027-spec-read-on-iphone.md. That spec is done when this list is.

## Why

Tickets 029-038 are built, and were checked in Chrome and WebKit imitating the phone. These points need the real iPhone or a real evening. Their acceptance criteria are still unticked in `issues/done/`, where "To check on the iPhone" gives the full steps.

## To check

- [ ] **Home Screen icon** (038): delete the old icon, add it again, type the code once. It opens the app, also after closing it
- [ ] **Selection** (032, 036): long press and the handles work, and the iOS menu doesn't cover the bar
- [ ] **Chat tabs** (036): they scroll only sideways
- [ ] **Scrolling in text mode** (033): fast flings up and down don't stop early, and the text doesn't jump
- [ ] **Pictures** (033, 034): pinch, drag and double-tap work; "Add to chat" works, and Claude's answer shows that it saw the picture
- [ ] **Original pages** (031): pinch zooms only the page
- [ ] **Keyboard and edges** (031): the chat input stays above the keyboard; nothing is under the notch or home bar, upright and sideways
- [ ] **Lock during a reply** (031): after unlocking, the whole reply is there and Send works
- [ ] **Long reading** (031): 50 original pages in a row in books 7 and 9 don't reload the tab
- [ ] **Mac asleep** (030): the phone says so, and recovers by itself when the Mac wakes
- [ ] **Evening session** (030): the Mac stays awake with its screen off, and sleeps about 30 minutes after the phone is locked, or after 2 hours
- [ ] **Next evening** (029, 038): Safari's bookmark and the icon open without pairing again
