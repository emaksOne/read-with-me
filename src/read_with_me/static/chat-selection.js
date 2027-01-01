// The popup next to text selected in a chat message, like the one for the book's pages.
// In the main chat it offers "Add to chat", "Quick question" and "Translate to"; inside
// a thread's popup only "Add to chat" (to the thread), so threads do not nest.

import { onReplyStatus, replyInProgress } from "./conversation.js";
import { placePopup } from "./highlights.js";
import { createTranslateMenu } from "./translate.js";

export const BUSY_NOTE = "Wait for the reply in progress to finish.";

function menuItem(label) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "menu-item";
  button.textContent = label;
  return button;
}

/**
 * Wires the popup for selections in the message lists mainList and threadList; it hangs
 * in container (the chat pane). source.read() gives the selected passage (see passage.js).
 * onAdd(passage) adds it to the input of the conversation it is from;
 * onQuickQuestion(passage) starts a thread about it;
 * onTranslate(passage, { rect, target }) translates it. Returns { hide() }.
 */
export function createChatSelection({
  container, mainList, threadList, source, onAdd, onQuickQuestion, onTranslate,
}) {
  const popup = document.createElement("div");
  popup.className = "selection-popup";
  popup.hidden = true;
  const actions = document.createElement("div");
  actions.className = "selection-actions";
  const addButton = menuItem("Add to chat");
  const quickButton = menuItem("Quick question");
  const busyNote = document.createElement("p");
  busyNote.className = "selection-note";
  busyNote.textContent = BUSY_NOTE;
  const translateMenu = createTranslateMenu({
    onTranslate: (target) => translate(target),
    onResize: () => place(),
  });
  actions.append(addButton, quickButton, busyNote, translateMenu.row, translateMenu.list);
  popup.append(actions);
  container.append(popup);

  let passage = null; // while the popup is shown
  let selectionRect = null;
  // Only a press that selected something shows the popup, not a click that left an old
  // selection in place.
  let selectedSincePress = false;

  const place = () => {
    if (selectionRect) placePopup(container, popup, selectionRect);
  };

  function updateQuickQuestion() {
    const busy = replyInProgress();
    quickButton.disabled = busy;
    quickButton.title = busy ? BUSY_NOTE : "Ask about this in a side thread";
    busyNote.hidden = !busy || quickButton.hidden;
  }

  function hide() {
    popup.hidden = true;
    passage = null;
    translateMenu.reset();
  }

  function show() {
    const found = source.read();
    if (!found) {
      hide();
      return;
    }
    passage = found;
    const inThread = found.from === "thread";
    quickButton.hidden = inThread;
    translateMenu.row.hidden = inThread;
    translateMenu.list.hidden = true;
    updateQuickQuestion();
    const rects = found.range.getClientRects();
    selectionRect = rects.length ? rects[rects.length - 1] : found.range.getBoundingClientRect();
    popup.hidden = false;
    place();
  }

  /** Hides the popup and clears the selection; resolves to the passage it showed. */
  function take() {
    const picked = passage;
    hide();
    document.getSelection()?.removeAllRanges();
    return picked;
  }

  function translate(target) {
    const rect = selectionRect;
    const picked = passage;
    hide();
    if (picked) onTranslate(picked, { rect, target });
  }

  for (const list of [mainList, threadList]) {
    // The selection settles only after mouseup (a click inside it collapses it then).
    list.addEventListener("mouseup", (event) => {
      if (event.button !== 0) return;
      setTimeout(() => {
        if (selectedSincePress) show();
      });
    });
  }
  document.addEventListener("selectionchange", () => {
    selectedSincePress = true;
    if (!popup.hidden && !source.read()) hide();
  });
  document.addEventListener("mousedown", (event) => {
    if (popup.contains(event.target)) return;
    selectedSincePress = false;
    hide();
  });
  // Captured, so it runs before the thread popup's own Esc and can keep it open.
  document.addEventListener(
    "keydown",
    (event) => {
      if (event.key !== "Escape" || popup.hidden) return;
      event.preventDefault();
      hide();
    },
    true,
  );
  // Clicking the popup must not clear the selection before the click lands.
  popup.addEventListener("mousedown", (event) => event.preventDefault());

  addButton.addEventListener("click", () => {
    const picked = take();
    if (picked) onAdd(picked);
  });
  quickButton.addEventListener("click", () => {
    if (replyInProgress()) return;
    const picked = take();
    if (picked) onQuickQuestion(picked);
  });
  onReplyStatus(() => {
    if (!popup.hidden) updateQuickQuestion();
  });

  return { hide };
}
