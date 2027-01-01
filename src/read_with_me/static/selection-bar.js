// The phone's counterpart of the selection popups: a bar at the bottom of the screen with what
// can be done with the selected text, and the sheets that take its place: a list to choose a
// chat or a language from, and a translation. iOS shows its own menu next to the selection,
// and moving the selection handles sends no mouse or touch events, so the bar goes by
// selectionchange alone. The styles are in phone.css.

import { BUSY_NOTE } from "./chat-selection.js";
import { onReturn, unreachable } from "./connection.js";
import { onReplyStatus, replyInProgress } from "./conversation.js";
import { clearSelection, DOUBLE_TAP_MS } from "./phone.js";
import { createTranslator, LANGUAGES, rememberedTarget, rememberTarget } from "./translate.js";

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
 * A sheet at the bottom of host, called label, with heading (an element) next to its close
 * button. A tap outside host closes it; onClose() runs whenever it closes.
 * Returns { body, open(), close(), setLabel(label) }; what it shows goes into body.
 */
function createSheet(host, { label = "", heading, onClose }) {
  const sheet = document.createElement("section");
  sheet.className = "bottom-sheet";
  sheet.hidden = true;
  sheet.setAttribute("role", "dialog");
  sheet.setAttribute("aria-label", label);
  const closeButton = createButton("✕", "icon-button", close);
  closeButton.setAttribute("aria-label", "Close");
  const header = document.createElement("header");
  header.className = "bottom-sheet-header";
  header.append(heading, closeButton);
  const body = document.createElement("div");
  sheet.append(header, body);
  host.append(sheet);
  let openedAt = 0;
  const justOpened = () => performance.now() - openedAt < DOUBLE_TAP_MS;

  function close() {
    if (sheet.hidden) return;
    sheet.hidden = true;
    onClose();
  }

  // Scrolling the text under the sheet doesn't close it: that ends in a pointercancel.
  document.addEventListener("pointerup", (event) => {
    if (!sheet.hidden && !justOpened() && !host.contains(event.target)) close();
  });
  sheet.addEventListener(
    "click",
    (event) => {
      if (justOpened()) event.stopPropagation();
    },
    true,
  );

  return {
    body,
    open() {
      sheet.hidden = false;
      openedAt = performance.now();
    },
    close,
    setLabel: (text) => sheet.setAttribute("aria-label", text),
  };
}

/**
 * The sheet with a list to choose from, in host. Returns { open({ title, options, onPick }),
 * close() }: options are { label, value, note? }, and onPick(value) runs with the one picked.
 */
function createChoiceSheet(host) {
  const heading = document.createElement("h2");
  const sheet = createSheet(host, { heading, onClose: () => sheet.body.replaceChildren() });
  sheet.body.className = "choice-list";

  return {
    open({ title, options, onPick }) {
      heading.textContent = title;
      sheet.setLabel(title);
      sheet.body.replaceChildren(
        ...options.map(({ label, value, note }) => {
          const button = createButton("", "choice", () => {
            sheet.close();
            onPick(value);
          });
          const name = document.createElement("span");
          name.className = "choice-label";
          name.textContent = label;
          button.append(name);
          if (note) {
            const noteElement = document.createElement("span");
            noteElement.className = "choice-note";
            noteElement.textContent = note;
            button.append(" ", noteElement);
          }
          return button;
        }),
      );
      sheet.open();
      sheet.body.scrollTop = 0;
    },
    close: sheet.close,
  };
}

/**
 * The sheet with the selected text and its translation, in host. Returns { open({ bookId, text, context, target }),
 * close() }; another language can be picked in the sheet.
 */
function createTranslateSheet(host) {
  const languages = document.createElement("div");
  languages.className = "translate-languages";
  languages.setAttribute("role", "group");
  languages.setAttribute("aria-label", "Translate to");
  const languageButtons = LANGUAGES.map(({ code, label }) => {
    const button = createButton(label, "translate-language", () => translateTo(code));
    button.dataset.code = code;
    return button;
  });
  languages.append(...languageButtons);

  let request = null; // { bookId, text, context, target } while the sheet is open
  const sheet = createSheet(host, {
    label: "Translation",
    heading: languages,
    onClose() {
      request = null;
      translator.cancel();
    },
  });
  const { body } = sheet;
  body.className = "translate-sheet-body";
  const source = document.createElement("blockquote");
  source.className = "translate-source";
  source.setAttribute("aria-label", "Selected text");
  const result = document.createElement("div");
  result.className = "translate-result";
  result.setAttribute("aria-live", "polite");
  body.append(source, result);
  const translator = createTranslator({
    show(children) {
      result.replaceChildren(...children);
      body.scrollTop = 0;
    },
  });

  function translateTo(target) {
    rememberTarget(target);
    request = { ...request, target };
    for (const button of languageButtons) {
      button.setAttribute("aria-pressed", String(button.dataset.code === target));
    }
    translator.translate(request);
  }

  // The Mac is back: try again what it didn't answer.
  onReturn(() => {
    if (request && result.textContent.includes(unreachable())) translateTo(request.target);
  });

  return {
    open(opened) {
      request = opened;
      source.textContent = opened.text;
      sheet.open();
      source.scrollTop = 0;
      translateTo(opened.target);
    },
    close: sheet.close,
  };
}

/**
 * Wires the bar to the passage sources (see passage.js), asked in turn. Its actions, each
 * run with the passage: onAddSelection(passage, target) for one from the book, onAddToChat
 * for one from a chat or a thread, onQuickQuestion for one from a chat. getAddTargets() returns
 * the chats to offer for the book's, { main, others }, both lists of { label, value }: main
 * get a button each, others a list of their own, and target is the value of the one picked.
 * getBookId() is the book to translate for.
 */
export function createSelectionBar({
  sources, getAddTargets, onAddSelection, onAddToChat, onQuickQuestion, getBookId,
}) {
  // Covers the part of the screen the keyboard leaves visible; the bar and the sheets are
  // at its bottom.
  const host = document.createElement("div");
  host.className = "selection-host";
  const bar = document.createElement("div");
  bar.className = "selection-bar";
  bar.hidden = true;
  bar.setAttribute("role", "toolbar");
  bar.setAttribute("aria-label", "Selected text");
  const targetButtons = document.createElement("div");
  targetButtons.className = "selection-targets";
  const addButton = createButton("Add to chat", "selection-action", () => run(onAddToChat));
  const quickButton = createButton("Quick question", "selection-action", () => run(onQuickQuestion));
  const translateButton = createButton("Translate", "selection-action", () => run(translate));
  const busyNote = document.createElement("p");
  busyNote.className = "selection-note";
  busyNote.textContent = BUSY_NOTE;
  bar.append(busyNote, targetButtons, addButton, quickButton, translateButton);
  host.append(bar);
  document.body.append(host);
  const choices = createChoiceSheet(host);
  const translation = createTranslateSheet(host);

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

  function updateTargets() {
    const { main, others } = getAddTargets();
    const add = (target) => (picked) => onAddSelection(picked, target);
    const buttons = main.map(({ label, value }) =>
      createButton(`Add to ${label}`, "selection-action", () => run(add(value))),
    );
    if (others.length > 0) {
      const chooseChat = (picked) =>
        openChoices({
          title: "Add to chat",
          options: others,
          onPick: (target) => onAddSelection(picked, target),
        });
      buttons.push(
        createButton("Add to specific chat", "selection-action", () => run(chooseChat)),
      );
    }
    targetButtons.replaceChildren(...buttons);
  }

  function show(found) {
    passage = found;
    choices.close();
    translation.close();
    targetButtons.hidden = found.from !== "book";
    if (!targetButtons.hidden) updateTargets();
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
    const last = rememberedTarget();
    openChoices({
      title: "Translate to",
      options: LANGUAGES.map(({ code, label }) => ({
        label, value: code, note: code === last ? "Last used" : "",
      })),
      onPick: (target) => translation.open({ bookId, text, context, target }),
    });
  }

  function openChoices(options) {
    document.activeElement?.blur(); // the keyboard would leave the sheet little room
    choices.open(options);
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
