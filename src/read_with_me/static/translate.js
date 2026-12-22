// Translate: turns the selected text into another language in a pop-up next to the
// selection. A word or short phrase also gets its meaning in the sentence it sits in.
// The last few results are kept in local storage, so repeating a selection costs no call.

import { placePopup } from "./highlights.js";

export const LANGUAGES = [
  { code: "uk", label: "Ukrainian" },
  { code: "en", label: "English" },
  { code: "ru", label: "Russian" },
];
export const DEFAULT_TARGET = "uk";

const TARGET_KEY = "read-with-me.translate-target";

/** The language last chosen for "Translate to" (Ukrainian until one is chosen). */
export function lastTarget() {
  try {
    const saved = localStorage.getItem(TARGET_KEY);
    if (LANGUAGES.some((l) => l.code === saved)) return saved;
  } catch {
    // Storage blocked: fall back to the default.
  }
  return DEFAULT_TARGET;
}

export function rememberTarget(code) {
  try {
    localStorage.setItem(TARGET_KEY, code);
  } catch {
    // Not remembering the language is not worth interrupting the reader for.
  }
}

const CACHE_KEY = "read-with-me.translations";
export const CACHE_SIZE = 5;
// The sentence sent as context is cut to this many characters around the selection.
const CONTEXT_MAX = 400;
const SENTENCE_END = /[.!?…。]["'”’)\]]*\s/g;

const normalize = (text) => text.replace(/\s+/g, " ").trim();
const labelOf = (code) => LANGUAGES.find((l) => l.code === code)?.label ?? code;

// Cache ----------------------------------------------------------------------

function readCache() {
  try {
    const saved = JSON.parse(localStorage.getItem(CACHE_KEY) ?? "[]");
    return Array.isArray(saved) ? saved : [];
  } catch {
    return [];
  }
}

function writeCache(entries) {
  try {
    localStorage.setItem(CACHE_KEY, JSON.stringify(entries.slice(0, CACHE_SIZE)));
  } catch {
    // Storage blocked or full: translating still works, it just is not remembered.
  }
}

/** The stored result for this text and language, or null. Using one makes it the newest. */
export function cachedTranslation(text, target, context = "") {
  const key = normalize(text);
  const entries = readCache();
  // A meaning in context belongs to its sentence: the same words in another sentence miss.
  const found = entries.find(
    (e) =>
      e.key === key &&
      e.target === target &&
      (!e.result.in_context || e.context === normalize(context)),
  );
  if (!found) return null;
  writeCache([found, ...entries.filter((e) => e !== found)]);
  return found.result;
}

/** Stores a result as the newest; the oldest beyond CACHE_SIZE is dropped. */
export function storeTranslation(text, target, result, context = "") {
  const key = normalize(text);
  const others = readCache().filter(
    (e) => !(e.key === key && e.target === target && (e.context ?? "") === normalize(context)),
  );
  writeCache([{ key, target, context: normalize(context), result }, ...others]);
}

// Context ---------------------------------------------------------------------

/** The sentence a selected passage sits in, from the page's text layer (or the chat
 * message's text): the text between the previous and the next sentence end, cut to
 * CONTEXT_MAX. Falls back to the passage. */
export function sentenceAround(range, selectedText) {
  const layer = (range.startContainer.parentElement ?? range.startContainer)?.closest?.(
    ".textLayer, .message-text",
  );
  if (!layer || !layer.contains(range.endContainer)) return selectedText;
  const before = document.createRange();
  before.setStart(layer, 0);
  before.setEnd(range.startContainer, range.startOffset);
  const after = document.createRange();
  after.setStart(range.endContainer, range.endOffset);
  after.setEnd(layer, layer.childNodes.length);
  const head = normalize(before.toString());
  const tail = normalize(after.toString());
  let start = 0;
  for (const match of head.matchAll(SENTENCE_END)) start = match.index + match[0].length;
  const ending = /[.!?…。]["'”’)\]]*(?=\s|$)/.exec(tail);
  const rest = ending ? tail.slice(0, ending.index + ending[0].length) : tail;
  const sentence = normalize(`${head.slice(start)} ${normalize(selectedText)} ${rest}`);
  return sentence.length <= CONTEXT_MAX ? sentence : selectedText;
}

// Menu ------------------------------------------------------------------------

/**
 * The "Translate to [Ukrainian ▾]" row of a selection popup: the row translates into
 * the chosen language at once; the language button opens the list of the others.
 * onTranslate(code) runs with the language picked; onResize() when the list opens or
 * closes. Returns { row, list, reset() }: put both elements in the popup, and reset()
 * when it hides.
 */
export function createTranslateMenu({ onTranslate, onResize = () => {} }) {
  const row = document.createElement("div");
  row.className = "menu-row";
  const translateTo = document.createElement("button");
  translateTo.type = "button";
  translateTo.className = "menu-item";
  translateTo.textContent = "Translate to";
  const languageButton = document.createElement("button");
  languageButton.type = "button";
  languageButton.className = "language-button";
  languageButton.setAttribute("aria-haspopup", "true");
  languageButton.setAttribute("aria-expanded", "false");
  let target = lastTarget();
  const showTarget = () => {
    languageButton.textContent = labelOf(target);
  };
  showTarget();
  row.append(translateTo, languageButton);

  const list = document.createElement("div");
  list.className = "language-list";
  list.setAttribute("role", "group");
  list.setAttribute("aria-label", "Translate to");
  list.hidden = true;
  for (const { code, label } of LANGUAGES) {
    const option = document.createElement("button");
    option.type = "button";
    option.className = "menu-item";
    option.textContent = label;
    option.addEventListener("click", () => {
      target = code;
      rememberTarget(code);
      onTranslate(code);
    });
    list.append(option);
  }

  translateTo.addEventListener("click", () => onTranslate(target));
  languageButton.addEventListener("click", () => {
    list.hidden = !list.hidden;
    languageButton.setAttribute("aria-expanded", String(!list.hidden));
    onResize();
  });

  function reset() {
    list.hidden = true;
    languageButton.setAttribute("aria-expanded", "false");
    showTarget();
  }

  return { row, list, reset };
}

// Pop-up ----------------------------------------------------------------------

function describeError(detail) {
  if (detail?.kind === "not_logged_in") return detail.message;
  if (detail?.kind === "usage_limit") return detail.message;
  return detail?.message ?? "The translation failed. Please try again.";
}

/**
 * Creates the result pop-up in the viewer's container.
 * Returns { translate({ bookId, text, context, target, rect }), hide() }.
 */
export function createTranslation({ container }) {
  const popup = document.createElement("div");
  popup.className = "translate-popup";
  popup.hidden = true;
  popup.setAttribute("role", "dialog");
  popup.setAttribute("aria-label", "Translation");
  // After the viewer div: pdf.js needs that to stay the container's first child.
  container.append(popup);
  let latest = 0; // a response for an earlier request is dropped

  function hide() {
    popup.hidden = true;
    latest += 1;
  }

  function line(className, text) {
    const element = document.createElement("div");
    element.className = className;
    element.textContent = text;
    return element;
  }

  function show(children, rect) {
    popup.replaceChildren(...children);
    popup.hidden = false;
    placePopup(container, popup, rect);
  }

  function showResult(request, result) {
    const children = [
      line("translate-label", `${labelOf(request.target)}`),
      line("translate-text", result.translation),
    ];
    if (result.in_context) {
      children.push(
        line("translate-label", "In this sentence"),
        line("translate-sentence", request.context),
        line("translate-text", result.in_context),
      );
    }
    show(children, request.rect);
  }

  async function translate(request) {
    const mine = ++latest;
    const stored = cachedTranslation(request.text, request.target, request.context);
    if (stored) {
      showResult(request, stored);
      return;
    }
    show([line("translate-status", "Translating…")], request.rect);
    try {
      const response = await fetch("/api/translate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          book_id: request.bookId,
          text: request.text,
          context: request.context,
          target: request.target,
        }),
      });
      if (mine !== latest) return;
      if (!response.ok) {
        const body = await response.json().catch(() => null);
        throw Object.assign(new Error(`HTTP ${response.status}`), { detail: body?.detail });
      }
      const result = await response.json();
      if (mine !== latest) return;
      storeTranslation(request.text, request.target, result, request.context);
      showResult(request, result);
    } catch (error) {
      if (mine !== latest) return;
      console.error(error);
      const retry = document.createElement("button");
      retry.type = "button";
      retry.className = "button";
      retry.textContent = "Retry";
      retry.addEventListener("click", () => translate(request));
      show(
        [line("translate-error", describeError(error.detail)), retry],
        request.rect,
      );
    }
  }

  // Captured and marked handled while shown, so Esc closes only this, not a thread popup under it.
  document.addEventListener(
    "keydown",
    (event) => {
      if (event.key !== "Escape") return;
      if (!popup.hidden) event.preventDefault();
      hide();
    },
    true,
  );
  // A press anywhere else (including the start of a new selection) closes it.
  document.addEventListener("mousedown", (event) => {
    if (!popup.hidden && !popup.contains(event.target)) hide();
  });

  return { translate, hide };
}
