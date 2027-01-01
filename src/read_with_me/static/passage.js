// Passages: what the reader's text selection holds, wherever it was made. The desktop's
// popups (viewer.js, chat-selection.js) and the phone's bar (selection-bar.js) read them.
//
// A passage source is { read() }, which returns the current selection as a passage, or null
// if there is none in its text. A passage is a copy, so it outlives the selection:
//   from     "book", "chat" (the main chat's messages) or "thread"
//   text     the selected text, cleaned up
//   context  the sentence around it, for translating a word or a short phrase
//   page     "book" only: the page it starts on, if it spans several
//   range    where it is in the DOM; only the desktop's popups need it

import { selectedText } from "./text-blocks.js";
import { sentenceAround } from "./translate.js";

/** The element a DOM position is in: the node itself, or a text node's parent. */
const elementOf = (node) => (node.nodeType === Node.ELEMENT_NODE ? node : node.parentElement);

/** Selected text as one passage: runs of spaces collapsed, line breaks kept, trimmed. */
export const cleanSelection = (text) =>
  text.replace(/[ \t\u00a0]+/g, " ").replace(/ *\n\s*/g, "\n").trim();

/** A copy of the selection's range, or null if nothing is selected. */
function currentRange() {
  const selection = document.getSelection();
  if (!selection || selection.isCollapsed || selection.rangeCount === 0) return null;
  return selection.getRangeAt(0).cloneRange();
}

/** The selected text and a copy of its range, or null if no text is selected. */
function currentSelection() {
  const range = currentRange();
  const text = range && cleanSelection(document.getSelection().toString());
  return text ? { text, range } : null;
}

/** The source for the pdf.js text layers in the viewer's container. */
export function createTextLayerSource(container) {
  return {
    read() {
      const selected = currentSelection();
      if (!selected) return null;
      const { text, range } = selected;
      const start = elementOf(range.startContainer)?.closest(".textLayer");
      // The end may fall in a margin or between pages: only text layers are selectable.
      const end = elementOf(range.endContainer);
      if (!start || !end || !container.contains(start) || !container.contains(end)) return null;
      const page = Number.parseInt(start.closest(".page")?.dataset.pageNumber ?? "", 10);
      if (!Number.isInteger(page)) return null;
      return { from: "book", text, context: sentenceAround(range, text), page, range };
    },
  };
}

/** The source for text mode's pages in its container. */
export function createTextModeSource(container) {
  return {
    read() {
      const range = currentRange();
      if (!range || !container.contains(range.commonAncestorContainer)) return null;
      const found = selectedText(container, range);
      if (!found) return null;
      const { text, page } = found;
      return { from: "book", text, context: sentenceAround(range, text), page, range };
    },
  };
}

/** The source for the messages of the main chat (mainList) and of a thread (threadList). */
export function createMessageSource({ mainList, threadList }) {
  return {
    read() {
      const selected = currentSelection();
      if (!selected) return null;
      const { text, range } = selected;
      const start = elementOf(range.startContainer)?.closest(".message");
      const end = elementOf(range.endContainer)?.closest(".message");
      if (!start || !end) return null;
      const list = start.parentElement;
      if (end.parentElement !== list || (list !== mainList && list !== threadList)) return null;
      const from = list === mainList ? "chat" : "thread";
      return { from, text, context: sentenceAround(range, text), range };
    },
  };
}
