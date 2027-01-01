// Highlights: colored marks painted over the book's text. Stored on the server per
// book as boxes (one per line) in fractions of the page size, so they hold at any
// zoom. They live in their own layer between the page image and the text layer and
// never touch the text, so selection, find and "Add to" work through them.

import { lost, onReturn, unreachable } from "./connection.js";
import { isMac } from "./layout.js";
import { isPhone } from "./phone.js";

export const PRESET_COLORS = [
  { name: "Yellow", value: "#ffe94d" },
  { name: "Green", value: "#8ef0a0" },
  { name: "Blue", value: "#8cc8ff" },
  { name: "Pink", value: "#ff9fcf" },
  { name: "Orange", value: "#ffb866" },
];

// How long the "Undo" bar stays after a change.
const UNDO_BAR_MS = 8000;
const COLOR_KEY = "read-with-me.highlight-color";
const isColor = (value) => /^#[0-9a-f]{6}$/i.test(value ?? "");

/** The color last used for a highlight (the first preset until one is used). */
export function lastColor() {
  try {
    const saved = localStorage.getItem(COLOR_KEY);
    if (isColor(saved)) return saved.toLowerCase();
  } catch {
    // Storage blocked: fall back to the default.
  }
  return PRESET_COLORS[0].value;
}

function rememberColor(color) {
  try {
    localStorage.setItem(COLOR_KEY, color);
  } catch {
    // Not remembering a color is not worth interrupting the reader for.
  }
}

/**
 * A row of color swatches, the last used color first, and a custom color input.
 * onPick(color) runs when one is chosen. With onRemove, a Remove button follows.
 * Returns { element, update(selected) } where update re-sorts the swatches and marks
 * the selected one.
 */
export function createColorPicker({ onPick, onRemove }) {
  const element = document.createElement("div");
  element.className = "color-picker";
  element.setAttribute("role", "group");
  element.setAttribute("aria-label", "Highlight color");
  const swatches = document.createElement("span");
  swatches.className = "color-swatches";
  const custom = document.createElement("label");
  custom.className = "color-custom";
  custom.title = "Custom color";
  const input = document.createElement("input");
  input.type = "color";
  input.setAttribute("aria-label", "Custom color");
  custom.append(input);
  // The native picker has no confirm button of its own: a color chosen in it waits
  // for "Set", which applies it.
  const set = document.createElement("button");
  set.type = "button";
  set.className = "button primary color-set";
  set.textContent = "Set";
  set.hidden = true;
  const dot = document.createElement("span");
  dot.className = "color-set-dot";
  set.prepend(dot);
  input.addEventListener("input", () => {
    dot.style.background = input.value;
    set.hidden = false;
  });
  set.addEventListener("click", () => onPick(input.value.toLowerCase()));
  element.append(swatches, custom, set);
  if (onRemove) {
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "button danger color-remove";
    remove.textContent = "Remove";
    remove.addEventListener("click", onRemove);
    element.append(remove);
  }

  function update(selected) {
    const first = lastColor();
    const ordered = [
      ...(PRESET_COLORS.some((c) => c.value === first)
        ? []
        : [{ name: "Last used color", value: first }]),
      ...PRESET_COLORS,
    ].sort((a, b) => (b.value === first) - (a.value === first));
    swatches.replaceChildren(
      ...ordered.map(({ name, value }) => {
        const swatch = document.createElement("button");
        swatch.type = "button";
        swatch.className = "color-swatch";
        swatch.style.background = value;
        swatch.title = name;
        swatch.setAttribute("aria-label", name);
        swatch.setAttribute("aria-pressed", String(value === selected));
        swatch.addEventListener("click", () => onPick(value));
        return swatch;
      }),
    );
    input.value = selected ?? first;
    set.hidden = true; // until a custom color is chosen
  }
  update(null);
  return { element, update };
}

/** Places a popup (absolutely positioned in the scrolling container) just below a
 * viewport rect, centered on its right edge and kept inside the visible width. With
 * keepInHeight, a popup that would run past the visible bottom goes above the rect
 * instead or, if it doesn't fit there either, as low as it stays visible. */
export function placePopup(container, popup, rect, { keepInHeight = false } = {}) {
  const bounds = container.getBoundingClientRect();
  const maxLeft = container.scrollLeft + container.clientWidth - popup.offsetWidth - 8;
  const left = rect.right - bounds.left + container.scrollLeft - popup.offsetWidth / 2;
  popup.style.left = `${Math.max(container.scrollLeft + 8, Math.min(left, maxLeft))}px`;
  let top = rect.bottom - bounds.top + 6;
  const maxTop = container.clientHeight - popup.offsetHeight - 8;
  if (keepInHeight && top > maxTop) {
    const above = rect.top - bounds.top - popup.offsetHeight - 6;
    top = above >= 8 ? Math.min(above, maxTop) : Math.max(8, maxTop);
  }
  popup.style.top = `${top + container.scrollTop}px`;
}

/** Selected text as one passage: runs of spaces collapsed, line breaks kept, trimmed. */
const cleanText = (text) => text.replace(/[ \t ]+/g, " ").replace(/ *\n\s*/g, "\n").trim();

/** The boxes of a range's text (viewport coordinates), merged into one per line. */
function lineBoxes(range, layer) {
  const boxes = [];
  const walker = document.createTreeWalker(layer, NodeFilter.SHOW_TEXT);
  const piece = document.createRange();
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    if (!range.intersectsNode(node)) continue;
    const start = node === range.startContainer ? range.startOffset : 0;
    const end = node === range.endContainer ? range.endOffset : node.length;
    if (end <= start || !node.data.slice(start, end).trim()) continue;
    piece.setStart(node, start);
    piece.setEnd(node, end);
    for (const rect of piece.getClientRects()) {
      if (rect.width > 0.5 && rect.height > 0.5) boxes.push(rect);
    }
  }
  const lines = [];
  for (const rect of boxes) {
    const line = lines.find((l) => {
      const overlap = Math.min(l.bottom, rect.bottom) - Math.max(l.top, rect.top);
      const gap = Math.max(l.left - rect.right, rect.left - l.right);
      return overlap > Math.min(l.height, rect.height) / 2 && gap < rect.height;
    });
    if (line) {
      line.left = Math.min(line.left, rect.left);
      line.top = Math.min(line.top, rect.top);
      line.right = Math.max(line.right, rect.right);
      line.bottom = Math.max(line.bottom, rect.bottom);
      line.height = line.bottom - line.top;
    } else {
      lines.push({
        left: rect.left, top: rect.top, right: rect.right, bottom: rect.bottom, height: rect.height,
      });
    }
  }
  return lines;
}

const pageOf = (pageDiv) => Number.parseInt(pageDiv.dataset.pageNumber, 10);
const clamp01 = (value) => Math.min(Math.max(value, 0), 1);

/**
 * Wires highlights into the viewer's container. onError(message) reports a failed
 * request. Returns { load(bookId), clear(), partsOf(range), add(parts, color) }:
 * partsOf turns a selection range into [{ page, rects, text }], one per page it
 * covers; add() saves them with a color.
 */
export function createHighlights({ container, onError }) {
  let bookId = null;
  let highlights = []; // of the open book: { id, page, rects, text, color }
  let loaded = false; // whether highlights are the open book's saved ones
  // Bumped on load() and clear(): requests that finish after see it changed and drop.
  let generation = 0;

  const popup = document.createElement("div");
  popup.className = "highlight-popup";
  popup.hidden = true;
  const picker = createColorPicker({
    onPick: (color) => {
      if (editing) changeColor(editing, color);
    },
    onRemove: () => {
      if (editing) remove(editing);
    },
  });
  popup.append(picker.element);
  // After the viewer div: pdf.js needs that to stay the container's first child.
  container.append(popup);
  let editing = null; // the highlight the popup is for

  function hide() {
    popup.hidden = true;
    editing = null;
  }

  async function request(url, options) {
    try {
      const response = await fetch(url, options);
      if (!response.ok && response.status !== 404) throw new Error(`HTTP ${response.status}`);
      return response;
    } catch (error) {
      console.error(error);
      if (error instanceof TypeError) {
        lost();
        onError(`The highlight could not be saved: ${unreachable()}`);
      } else {
        onError("The highlight could not be saved. Please try again.");
      }
      return null;
    }
  }

  // Rendering ---------------------------------------------------------------

  function renderPage(pageDiv, { force = false } = {}) {
    const textLayer = pageDiv.querySelector(".textLayer");
    if (!textLayer) return; // not drawn yet; its arrival triggers another pass
    let layer = pageDiv.querySelector(".highlight-layer");
    if (layer && !force) return;
    if (!layer) {
      layer = document.createElement("div");
      layer.className = "highlight-layer";
      layer.setAttribute("aria-hidden", "true");
      textLayer.before(layer);
    }
    const page = pageOf(pageDiv);
    layer.replaceChildren(
      ...highlights
        .filter((h) => h.page === page)
        .flatMap((h) =>
          h.rects.map(({ x, y, w, h: height }) => {
            const box = document.createElement("div");
            box.className = "highlight-rect";
            box.style.left = `${x * 100}%`;
            box.style.top = `${y * 100}%`;
            box.style.width = `${w * 100}%`;
            box.style.height = `${height * 100}%`;
            box.style.background = h.color;
            return box;
          }),
        ),
    );
  }

  const pageDivs = () => container.querySelectorAll(".page[data-page-number]");
  const renderAll = () => pageDivs().forEach((pageDiv) => renderPage(pageDiv, { force: true }));
  const renderPageNumber = (page) =>
    pageDivs().forEach((div) => {
      if (pageOf(div) === page) renderPage(div, { force: true });
    });

  // pdf.js drops and redraws a page's layers when it re-renders (zoom, scrolling back);
  // a page getting a text layer, or losing mine, is a change to the page's children.
  new MutationObserver((records) => {
    for (const record of records) {
      if (record.target.classList?.contains("page")) renderPage(record.target);
    }
  }).observe(container, { childList: true, subtree: true });

  // Selection → highlights ----------------------------------------------------

  function partsOf(range) {
    const parts = [];
    for (const pageDiv of pageDivs()) {
      const layer = pageDiv.querySelector(".textLayer");
      if (!layer || !range.intersectsNode(layer)) continue;
      const clipped = range.cloneRange();
      if (!layer.contains(range.startContainer)) clipped.setStart(layer, 0);
      if (!layer.contains(range.endContainer)) clipped.setEnd(layer, layer.childNodes.length);
      const area = layer.getBoundingClientRect();
      if (!area.width || !area.height) continue;
      const rects = lineBoxes(clipped, layer)
        .map((line) => {
          const x = clamp01((line.left - area.left) / area.width);
          const y = clamp01((line.top - area.top) / area.height);
          return {
            x,
            y,
            w: clamp01((line.right - area.left) / area.width) - x,
            h: clamp01((line.bottom - area.top) / area.height) - y,
          };
        })
        .filter((rect) => rect.w > 0 && rect.h > 0);
      const text = cleanText(clipped.toString());
      const page = pageOf(pageDiv);
      if (rects.length && text && Number.isInteger(page)) parts.push({ page, rects, text });
    }
    return parts;
  }

  const toLocal = ({ id, page, rects, text, color }) => ({ id, page, rects, text, color });

  // Undo ----------------------------------------------------------------------

  // What the reader can take back, newest last: { label, run() }. Per open book.
  let undoStack = [];
  let barTimer = null;
  const bar = document.createElement("div");
  bar.className = "undo-bar";
  bar.hidden = true;
  const barLabel = document.createElement("span");
  const undoButton = document.createElement("button");
  undoButton.type = "button";
  undoButton.className = "button";
  undoButton.textContent = "Undo";
  undoButton.addEventListener("click", () => undo());
  bar.append(barLabel, undoButton);
  container.parentElement.append(bar);

  function record(label, run) {
    undoStack.push({ label, run });
    barLabel.textContent = label;
    bar.hidden = false;
    clearTimeout(barTimer);
    barTimer = setTimeout(() => {
      bar.hidden = true;
    }, UNDO_BAR_MS);
  }

  function resetUndo() {
    undoStack = [];
    clearTimeout(barTimer);
    bar.hidden = true;
  }

  /** Takes back the reader's latest highlight change. Returns whether there was one. */
  async function undo() {
    const step = undoStack.pop();
    clearTimeout(barTimer);
    bar.hidden = true;
    if (!step) return false;
    await step.run();
    return true;
  }

  // Creating --------------------------------------------------------------------

  async function create(forBook, part, color) {
    const response = await request(`/api/books/${forBook}/highlights`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...part, color }),
    });
    if (!response?.ok) return null;
    return toLocal(await response.json());
  }

  async function add(parts, color) {
    rememberColor(color);
    const current = generation;
    const forBook = bookId;
    if (forBook === null) return;
    // One highlight per page, saved together; a failure leaves the others in place.
    const created = (
      await Promise.all(
        parts.map(async (part) => {
          const highlight = await create(forBook, part, color);
          if (!highlight || current !== generation) return null;
          highlights.push(highlight);
          renderPageNumber(highlight.page);
          return highlight;
        }),
      )
    ).filter(Boolean);
    if (created.length) {
      record("Highlight added", () => Promise.all(created.map((h) => destroy(h))));
    }
  }

  // Editing an existing highlight ---------------------------------------------

  async function setColor(highlight, color) {
    const response = await request(`/api/highlights/${highlight.id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ color }),
    });
    if (!response || !highlights.includes(highlight)) return;
    if (response.ok) highlight.color = color;
    else forget(highlight); // 404: it is gone already
    renderPageNumber(highlight.page);
  }

  async function changeColor(highlight, color) {
    hide();
    rememberColor(color);
    const before = highlight.color;
    if (before === color) return;
    await setColor(highlight, color);
    record("Color changed", () => setColor(highlight, before));
  }

  async function destroy(highlight) {
    const response = await request(`/api/highlights/${highlight.id}`, { method: "DELETE" });
    if (response) forget(highlight); // 404 too: gone is what the reader wanted
    return Boolean(response);
  }

  async function remove(highlight) {
    hide();
    if (!(await destroy(highlight))) return;
    const forBook = bookId;
    const current = generation;
    record("Highlight removed", async () => {
      if (current !== generation) return;
      const restored = await create(forBook, highlight, highlight.color);
      if (!restored || current !== generation) return;
      highlights.push(restored);
      renderPageNumber(restored.page);
    });
  }

  function forget(highlight) {
    highlights = highlights.filter((h) => h !== highlight);
    renderPageNumber(highlight.page);
  }

  /** The highlight under a viewport point, the newest if several overlap. */
  function highlightAt(x, y) {
    const pageDiv = [...pageDivs()].find((div) => {
      const rect = div.getBoundingClientRect();
      return x >= rect.left && x <= rect.right && y >= rect.top && y <= rect.bottom;
    });
    const area = pageDiv?.querySelector(".textLayer")?.getBoundingClientRect();
    if (!area?.width || !area.height) return null;
    const px = (x - area.left) / area.width;
    const py = (y - area.top) / area.height;
    const page = pageOf(pageDiv);
    return (
      highlights.findLast(
        (h) =>
          h.page === page &&
          h.rects.some((r) => px >= r.x && px <= r.x + r.w && py >= r.y && py <= r.y + r.h),
      ) ?? null
    );
  }

  // A plain click on a highlight (not the end of a drag-select, not a link) opens its popup.
  // Not on a phone, where the tap that clears a selection would open it too.
  container.addEventListener("click", (event) => {
    if (isPhone) return;
    if (event.button !== 0 || popup.contains(event.target)) return;
    if (event.target.closest?.("a, button, input")) return;
    if (!document.getSelection()?.isCollapsed) return;
    const found = highlightAt(event.clientX, event.clientY);
    if (!found) {
      hide();
      return;
    }
    editing = found;
    picker.update(found.color);
    popup.hidden = false;
    placePopup(container, popup, { right: event.clientX, bottom: event.clientY });
  });
  document.addEventListener("mousedown", (event) => {
    if (!popup.contains(event.target)) hide();
  });
  // Cmd+Z on macOS, Ctrl+Z elsewhere, undoes the latest highlight change while the
  // reader is in the viewer or nowhere in particular (not typing in the chat).
  const viewerPane = container.closest(".viewer");
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") hide();
    const modifier = isMac ? event.metaKey && !event.ctrlKey : event.ctrlKey && !event.metaKey;
    if (!modifier || event.altKey || event.shiftKey || event.code !== "KeyZ") return;
    const target = event.target;
    const inViewer =
      target === document.body || target === document.documentElement || viewerPane.contains(target);
    if (!inViewer || container.hidden || undoStack.length === 0) return;
    event.preventDefault();
    undo();
  });

  onReturn(() => {
    if (bookId !== null && !loaded) api.load(bookId);
  });

  const api = {
    async load(id) {
      const current = ++generation;
      bookId = id;
      loaded = false;
      highlights = [];
      hide();
      resetUndo();
      try {
        const response = await fetch(`/api/books/${id}/highlights`);
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const saved = (await response.json()).map(toLocal);
        if (current !== generation) return;
        highlights = saved;
        loaded = true;
        renderAll();
      } catch (error) {
        // The book stays readable without its highlights.
        console.error(error);
        if (current !== generation) return;
        if (error instanceof TypeError) {
          lost();
          onError(`The highlights could not be loaded: ${unreachable()}`);
        } else {
          onError("Highlights could not be loaded.");
        }
      }
    },
    clear() {
      generation++;
      bookId = null;
      highlights = [];
      hide();
      resetUndo();
      renderAll();
    },
    partsOf,
    add,
  };
  return api;
}
