// The phone's counterpart of the selection popups: a bar at the bottom of the screen with what
// can be done with the selected text, and the sheet a translation is shown in. iOS shows its
// own menu next to the selection, and moving the selection handles sends no mouse or touch
// events, so the bar goes by selectionchange alone. The styles are in phone.css.

import { BUSY_NOTE } from "./chat-selection.js";
import { onReturn, unreachable } from "./connection.js";
import { onReplyStatus, replyInProgress } from "./conversation.js";
import { clearSelection } from "./phone.js";
import { createTranslator, LANGUAGES, lastTarget, rememberTarget } from "./translate.js";

// Dragging a handle fires selectionchange continuously: the selection is read once it
// has stayed the same for this long.
const SETTLE_MS = 250;
// How long after a finger lifts off the bar its click may still come.
const CLICK_WAIT_MS = 500;

function createButton(label, className, onClick) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = className;
  button.textContent = label;
  button.addEventListener("click", onClick);
  return button;
}

/**
 * The sheet with a translation, in host. Returns { open({ bookId, text, context }), close() }:
 * open() translates into the language last used, which can be changed in the sheet.
 */
function createTranslateSheet(host) {
  const sheet = document.createElement("section");
  sheet.className = "translate-sheet";
  sheet.hidden = true;
  sheet.setAttribute("role", "dialog");
  sheet.setAttribute("aria-label", "Translation");
  const languages = document.createElement("div");
  languages.className = "translate-languages";
  languages.setAttribute("role", "group");
  languages.setAttribute("aria-label", "Translate to");
  const languageButtons = LANGUAGES.map(({ code, label }) => {
    const button = createButton(label, "translate-language", () => {
      rememberTarget(code);
      translate();
    });
    button.dataset.code = code;
    return button;
  });
  languages.append(...languageButtons);
  const closeButton = createButton("✕", "icon-button", close);
  closeButton.setAttribute("aria-label", "Close translation");
  const header = document.createElement("header");
  header.className = "translate-sheet-header";
  header.append(languages, closeButton);
  const body = document.createElement("div");
  body.className = "translate-sheet-body";
  body.setAttribute("aria-live", "polite");
  sheet.append(header, body);
  host.append(sheet);

  let passage = null; // { bookId, text, context } while the sheet is open
  const translator = createTranslator({
    show(children) {
      body.replaceChildren(...children);
      body.scrollTop = 0;
    },
  });

  function translate() {
    const target = lastTarget();
    for (const button of languageButtons) {
      button.setAttribute("aria-pressed", String(button.dataset.code === target));
    }
    translator.translate({ ...passage, target });
  }

  function close() {
    sheet.hidden = true;
    passage = null;
    translator.cancel();
  }

  // A tap anywhere else closes it. Scrolling the text under it doesn't: that ends in a
  // pointercancel.
  document.addEventListener("pointerup", (event) => {
    if (!sheet.hidden && !host.contains(event.target)) close();
  });

  // The Mac is back: try again what it didn't answer.
  onReturn(() => {
    if (passage && body.textContent.includes(unreachable())) translate();
  });

  return {
    open(request) {
      passage = request;
      sheet.hidden = false;
      translate();
    },
    close,
  };
}

/**
 * Wires the bar to the passage sources (see passage.js), asked in turn. Its actions, each
 * run with the passage: onAsk for one from the book, onAddToChat for one from a chat or a
 * thread, onQuickQuestion for one from a chat. getBookId() is the book to translate for.
 */
export function createSelectionBar({ sources, onAsk, onAddToChat, onQuickQuestion, getBookId }) {
  // Covers the part of the screen the keyboard leaves visible; the bar and the sheet are
  // at its bottom.
  const host = document.createElement("div");
  host.className = "selection-host";
  const bar = document.createElement("div");
  bar.className = "selection-bar";
  bar.hidden = true;
  bar.setAttribute("role", "toolbar");
  bar.setAttribute("aria-label", "Selected text");
  const askButton = createButton("Ask", "selection-action", () => run(onAsk));
  const addButton = createButton("Add to chat", "selection-action", () => run(onAddToChat));
  const quickButton = createButton("Quick question", "selection-action", () => run(onQuickQuestion));
  const translateButton = createButton("Translate", "selection-action", () => run(translate));
  const busyNote = document.createElement("p");
  busyNote.className = "selection-note";
  busyNote.textContent = BUSY_NOTE;
  bar.append(busyNote, askButton, addButton, quickButton, translateButton);
  host.append(bar);
  document.body.append(host);
  const sheet = createTranslateSheet(host);

  let passage = null; // what the bar is shown for
  let settleTimer = 0;
  let pressed = false; // from a finger landing on the bar until its click

  function readPassage() {
    for (const source of sources) {
      const found = source.read();
      if (found) return found;
    }
    return null;
  }

  function updateQuickQuestion() {
    const busy = replyInProgress();
    quickButton.disabled = busy;
    busyNote.hidden = !busy || quickButton.hidden;
  }

  function show(found) {
    passage = found;
    sheet.close();
    askButton.hidden = found.from !== "book";
    addButton.hidden = found.from === "book";
    quickButton.hidden = found.from !== "chat";
    translateButton.hidden = found.from === "thread";
    updateQuickQuestion();
    bar.hidden = false;
  }

  function hide() {
    bar.hidden = true;
    passage = null;
  }

  /** Brings the bar in line with the selection as it is now. */
  function settle() {
    clearTimeout(settleTimer);
    pressed = false;
    const found = readPassage();
    if (found) show(found);
    else hide();
  }

  function settleIn(delay) {
    clearTimeout(settleTimer);
    settleTimer = setTimeout(settle, delay);
  }

  function run(action) {
    clearTimeout(settleTimer);
    pressed = false;
    const picked = passage;
    hide();
    clearSelection(); // also puts the system's menu away
    if (picked) action(picked);
  }

  function translate({ text, context }) {
    const bookId = getBookId();
    if (bookId === null) return;
    document.activeElement?.blur(); // the keyboard would leave the sheet little room
    sheet.open({ bookId, text, context });
  }

  document.addEventListener("selectionchange", () => {
    if (!pressed) settleIn(SETTLE_MS);
  });
  // iOS may clear the selection between the tap and its click. So the passage is taken when
  // the finger lands, and kept until the click has had its time.
  bar.addEventListener("pointerdown", () => {
    clearTimeout(settleTimer);
    pressed = true;
    passage = readPassage() ?? passage; // a handle may have moved since it was last read
  });
  for (const type of ["pointerup", "pointercancel"]) {
    document.addEventListener(type, () => {
      if (pressed) settleIn(CLICK_WAIT_MS);
    });
  }
  // Keeps the selection, and the focus with the keyboard, where the browser allows it.
  bar.addEventListener("mousedown", (event) => event.preventDefault());
  onReplyStatus(updateQuickQuestion);
}
