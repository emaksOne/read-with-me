// The center PDF viewer: one book at a time, continuous vertical scroll, zoom,
// go-to-page, find and a selectable text layer, built on pdf.js's PDFViewer component.

// pdf.min.mjs must evaluate first: it defines globalThis.pdfjsLib, which
// pdf_viewer.mjs reads at load time. Sibling imports evaluate in source order.
import "./vendor/pdfjs/pdf.min.mjs";
import {
  EventBus, LinkTarget, PDFFindController, PDFLinkService, PDFViewer, RenderingStates,
} from "./vendor/pdfjs/pdf_viewer.mjs";
import {
  clearOnReturn, dataArrived, lost, onReturn, unpaired, unreachable,
} from "./connection.js";
import { createFindBar } from "./find.js";
import { createColorPicker, createHighlights, lastColor, placePopup } from "./highlights.js";
import { createChoiceMenu } from "./menu.js";
import { createTranslateMenu, createTranslation, sentenceAround } from "./translate.js";
import { isMac } from "./layout.js";
import { isPhone } from "./phone.js";
import { enablePinchZoom, fitWidthScale } from "./pinch.js";
import { currentTheme, DARK_PAGE_COLORS } from "./theme.js";

const { getDocument, GlobalWorkerOptions } = globalThis.pdfjsLib;

const PDFJS_BASE = "/vendor/pdfjs/";
GlobalWorkerOptions.workerSrc = `${PDFJS_BASE}pdf.worker.min.mjs`;

const FIT_WIDTH = "page-width";
// Wait this long after the last page change before telling the backend.
const SAVE_DELAY_MS = 800;
// On a phone, how many pages stay drawn on each side of the visible ones. pdf.js itself
// keeps 10 pages, too much for Safari at 3x density. It draws one page ahead, so not less.
const PHONE_DRAWN_MARGIN = 2;

/**
 * Persists the reader's current page, debounced: only the last page within
 * SAVE_DELAY_MS is sent. flush() sends a pending save right away. A save that got no
 * answer stays pending, for the next flush(). saved is the last page the server is known
 * to have, as { bookId, page }, for telling whether another device moved on since;
 * settled() waits for the save on its way.
 */
function createPageSaver() {
  let pending = null; // { bookId, page }
  let timer = null;
  let saved = null;
  let sending = Promise.resolve();

  function send(save, { keepalive = false } = {}) {
    const { bookId, page } = save;
    sending = fetch(`/api/books/${bookId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ last_page: page }),
      keepalive,
    })
      .then((response) => {
        if (response.ok) saved = { bookId, page };
      })
      .catch(() => {
        // Losing a reading position is not worth interrupting the reader for.
        lost();
        pending ??= save;
      });
    return sending;
  }

  function flush(options) {
    clearTimeout(timer);
    timer = null;
    if (!pending) return Promise.resolve();
    const save = pending;
    pending = null;
    return send(save, options);
  }

  return {
    save(bookId, page) {
      if (pending && pending.bookId !== bookId) flush();
      pending = { bookId, page };
      clearTimeout(timer);
      timer = setTimeout(flush, SAVE_DELAY_MS);
    },
    flush,
    settled: () => sending,
    get saved() {
      return saved;
    },
    /** Notes the page the server reported. */
    noteSaved(bookId, page) {
      saved = { bookId, page };
    },
    /** Drops a pending save for this book without sending it. */
    discard(bookId) {
      if (pending?.bookId !== bookId) return;
      clearTimeout(timer);
      timer = null;
      pending = null;
    },
  };
}

/** The element a DOM position is in: the node itself, or a text node's parent. */
const elementOf = (node) => (node.nodeType === Node.ELEMENT_NODE ? node : node.parentElement);

/** Selected text as one passage: runs of spaces collapsed, line breaks kept, trimmed. */
const cleanSelection = (text) =>
  text.replace(/[ \t\u00a0]+/g, " ").replace(/ *\n\s*/g, "\n").trim();

/** The DOM position under a point: { node, offset } or null. */
function caretAt(x, y) {
  if (document.caretPositionFromPoint) {
    const pos = document.caretPositionFromPoint(x, y);
    return pos ? { node: pos.offsetNode, offset: pos.offset } : null;
  }
  const range = document.caretRangeFromPoint?.(x, y);
  return range ? { node: range.startContainer, offset: range.startOffset } : null;
}

/** Whether an element is a span holding text (not a marked-content wrapper). */
const isTextSpan = (el) => el?.tagName === "SPAN" && !el.classList.contains("markedContent");

/** The point in a text layer's text nearest to (x, y): the caret at the closest span. */
function nearestTextCaret(layer, x, y) {
  let best = null;
  let bestDistance = Infinity;
  for (const span of layer.querySelectorAll("span")) {
    if (span.firstElementChild || !span.textContent.trim()) continue;
    const rect = span.getBoundingClientRect();
    const dx = Math.max(rect.left - x, 0, x - rect.right);
    const dy = Math.max(rect.top - y, 0, y - rect.bottom);
    const distance = dy * dy * 4 + dx * dx; // lines matter more than columns
    if (distance < bestDistance) {
      bestDistance = distance;
      best = rect;
    }
  }
  if (!best) return null;
  const rect = best;
  return caretAt(Math.min(Math.max(x, rect.left + 1), rect.right - 1), rect.top + rect.height / 2);
}

/**
 * Makes drag-selecting start where the reader pressed even when that is the blank
 * space between lines. There the browser hit-tests the bare text layer and anchors
 * the selection at an arbitrary, often much later, position, so the first lines
 * are skipped. A press that isn't on a text span is handled here: the anchor snaps
 * to the nearest text and the drag extends the selection from it.
 */
function fixGapSelection(container) {
  container.addEventListener("mousedown", (event) => {
    if (event.button !== 0 || event.shiftKey || event.detail > 1) return;
    const target = event.target;
    const layer = target.closest?.(".textLayer");
    if (!layer || isTextSpan(target)) return;
    const anchor = nearestTextCaret(layer, event.clientX, event.clientY);
    if (!anchor) return;
    event.preventDefault();
    const selection = document.getSelection();
    selection.setBaseAndExtent(anchor.node, anchor.offset, anchor.node, anchor.offset);
    const extend = (move) => {
      const under = document.elementFromPoint(move.clientX, move.clientY);
      const layerNow = under?.closest?.(".textLayer") ?? layer;
      const focus = isTextSpan(under)
        ? caretAt(move.clientX, move.clientY)
        : nearestTextCaret(layerNow, move.clientX, move.clientY);
      if (focus) {
        selection.setBaseAndExtent(anchor.node, anchor.offset, focus.node, focus.offset);
      }
    };
    const stop = () => {
      document.removeEventListener("mousemove", extend);
      document.removeEventListener("mouseup", stop);
      window.removeEventListener("blur", stop);
    };
    document.addEventListener("mousemove", extend);
    document.addEventListener("mouseup", stop);
    window.addEventListener("blur", stop); // a mouseup outside the window never arrives
  });
}

/**
 * The popup next to a text selection, its options stacked: "Add to" (a dropdown of
 * chats), "Highlight" (which opens a color choice) and "Translate to" (a dropdown of
 * languages): shown on mouseup over the text layer while text is selected, hidden once
 * the selection clears or the reader clicks elsewhere.
 * getAddTargets() returns the "Add to" options, { label, value, title? }, default first; it
 * runs each time the popup opens. onAdd({ text, page }, value) gets the passage, the
 * page its selection starts on and the value of the target chosen;
 * onHighlight(range, color) the selection's range and the chosen color;
 * onTranslate({ text, range, rect, target }) the passage, its range, where the popup
 * hung and the target language code.
 * Returns { hide() }.
 */
function createSelectionPopup(container, getAddTargets, onAdd, onHighlight, onTranslate) {
  const popup = document.createElement("div");
  popup.className = "selection-popup";
  popup.hidden = true;
  const actions = document.createElement("div");
  actions.className = "selection-actions";
  let defaultTarget = null; // the value of the target "Add to" uses
  const addMenu = createChoiceMenu({
    action: "Add to",
    onAction: () => add(defaultTarget),
    onPick: (target) => add(target),
    onResize: () => place(),
  });
  const highlightButton = document.createElement("button");
  highlightButton.type = "button";
  highlightButton.className = "menu-item";
  highlightButton.textContent = "Highlight";
  const translateMenu = createTranslateMenu({
    onTranslate: (code) => translate(code),
    onResize: () => place(),
  });
  actions.append(
    addMenu.row, addMenu.list, highlightButton, translateMenu.row, translateMenu.list,
  );
  const picker = createColorPicker({ onPick: (color) => highlight(color) });
  picker.element.hidden = true;
  popup.append(actions, picker.element);
  // After the viewer div: pdf.js needs that to stay the container's first child.
  container.append(popup);
  let passage = null;
  let selectionRect = null; // where the popup hangs, for placing it again once it resizes
  // Whether the selection changed since the last mousedown: only a press that selected
  // something shows the popup, not a click that left an old selection in place.
  let selectedSincePress = false;

  function place() {
    if (selectionRect) placePopup(container, popup, selectionRect, { keepInHeight: true });
  }

  function hide() {
    popup.hidden = true;
    passage = null;
    actions.hidden = false;
    picker.element.hidden = true;
    addMenu.close();
    translateMenu.reset();
  }

  /** The selection as { text, page, range } if it starts in the text layer and stays
   * in the viewer, else null. */
  function selectedPassage() {
    const selection = document.getSelection();
    if (!selection || selection.isCollapsed || selection.rangeCount === 0) return null;
    const range = selection.getRangeAt(0);
    const start = elementOf(range.startContainer)?.closest(".textLayer");
    // The end may fall in a margin or between pages: only text layers are selectable.
    const end = elementOf(range.endContainer);
    if (!start || !end || !container.contains(start) || !container.contains(end)) return null;
    const page = Number.parseInt(start.closest(".page")?.dataset.pageNumber ?? "", 10);
    const text = cleanSelection(selection.toString());
    if (!text || !Number.isInteger(page)) return null;
    return { text, page, range };
  }

  function show() {
    const found = selectedPassage();
    if (!found) {
      hide();
      return;
    }
    // The range is cloned: the selection may be gone by the time a color is picked.
    passage = { text: found.text, page: found.page, range: found.range.cloneRange() };
    // By where the selection ends: just below it, or above it if there is no room.
    const rects = found.range.getClientRects();
    selectionRect = rects.length ? rects[rects.length - 1] : found.range.getBoundingClientRect();
    const targets = getAddTargets();
    addMenu.setOptions(targets);
    addMenu.setChoice(targets[0].label);
    defaultTarget = targets[0].value;
    popup.hidden = false;
    place();
  }

  function add(target) {
    const picked = passage;
    hide();
    document.getSelection()?.removeAllRanges();
    if (picked) onAdd({ text: picked.text, page: picked.page }, target);
  }

  function highlight(color) {
    const picked = passage;
    hide();
    document.getSelection()?.removeAllRanges();
    if (picked) onHighlight(picked.range, color);
  }

  function translate(target) {
    const picked = passage;
    const rect = selectionRect;
    hide();
    if (picked) onTranslate({ text: picked.text, range: picked.range, rect, target });
  }

  // The selection settles only after mouseup (a click inside it collapses it then).
  container.addEventListener("mouseup", (event) => {
    if (event.button !== 0 || popup.contains(event.target)) return;
    setTimeout(() => {
      if (selectedSincePress) show();
    });
  });
  document.addEventListener("selectionchange", () => {
    selectedSincePress = true;
    // While colors are shown the range is already copied; focusing the color input may
    // collapse the selection and must not close the popup under the reader.
    if (!popup.hidden && picker.element.hidden && !selectedPassage()) hide();
  });
  document.addEventListener("mousedown", (event) => {
    if (popup.contains(event.target)) return;
    selectedSincePress = false;
    hide();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") hide();
  });
  // Clicking the popup must not clear the selection before the click lands. The
  // color input is left alone so it can open; the range was copied for that.
  popup.addEventListener("mousedown", (event) => {
    if (event.target.type !== "color") event.preventDefault();
  });
  highlightButton.addEventListener("click", () => {
    actions.hidden = true;
    picker.update(lastColor());
    picker.element.hidden = false;
    place();
  });

  return { hide };
}

// A drag shorter than this (in CSS px, either way) is a click, not a region.
const MIN_REGION = 4;

/** The overlap of two DOMRect-likes, or null if they don't overlap. */
function intersect(a, b) {
  const left = Math.max(a.left, b.left);
  const top = Math.max(a.top, b.top);
  const right = Math.min(a.right, b.right);
  const bottom = Math.min(a.bottom, b.bottom);
  return right > left && bottom > top
    ? { left, top, right, bottom, width: right - left, height: bottom - top }
    : null;
}

/**
 * Crops the region (in viewport coordinates) from the rendered page canvases at device
 * pixel ratio. Resolves to { image: PNG Blob, page } with the page that covers most of
 * the region, or null if it covers no page.
 */
async function cropRegion(container, region) {
  const scale = window.devicePixelRatio || 1;
  const out = document.createElement("canvas");
  out.width = Math.max(1, Math.round(region.width * scale));
  out.height = Math.max(1, Math.round(region.height * scale));
  const context = out.getContext("2d");
  // Shows between pages, and wherever a page is not drawn yet.
  context.fillStyle = "#ffffff";
  context.fillRect(0, 0, out.width, out.height);
  let page = null;
  let largest = 0;
  for (const pageDiv of container.querySelectorAll(".page[data-page-number]")) {
    const overlap = intersect(pageDiv.getBoundingClientRect(), region);
    if (!overlap) continue;
    if (overlap.width * overlap.height > largest) {
      largest = overlap.width * overlap.height;
      page = Number.parseInt(pageDiv.dataset.pageNumber, 10);
    }
    // In DOM order: a sharper detail canvas pdf.js adds at high zoom is drawn last, on top.
    for (const canvas of pageDiv.querySelectorAll(".canvasWrapper canvas")) {
      const bounds = canvas.getBoundingClientRect();
      const part = canvas.width && canvas.height && bounds.width ? intersect(bounds, region) : null;
      if (!part) continue;
      const toCanvasX = canvas.width / bounds.width;
      const toCanvasY = canvas.height / bounds.height;
      context.drawImage(
        canvas,
        (part.left - bounds.left) * toCanvasX,
        (part.top - bounds.top) * toCanvasY,
        part.width * toCanvasX,
        part.height * toCanvasY,
        (part.left - region.left) * scale,
        (part.top - region.top) * scale,
        part.width * scale,
        part.height * scale,
      );
    }
  }
  if (!Number.isInteger(page)) return null;
  const image = await new Promise((resolve) => out.toBlob(resolve, "image/png"));
  if (!image) throw new Error("The browser could not encode the screenshot.");
  return { image, page };
}

/**
 * Screenshot mode: an overlay over the viewer where the reader drags a rectangle.
 * Returns { start(), cancel(), active }: start() resolves to { image, page } once a
 * region is captured, or null if the mode is cancelled (Escape or cancel()) or the
 * capture fails (onError(message) says so).
 */
function createRegionCapture(stage, container, onError) {
  const overlay = document.createElement("div");
  overlay.className = "capture-overlay";
  overlay.hidden = true;
  const hint = document.createElement("p");
  hint.className = "capture-hint";
  hint.textContent = "Drag over the page to capture a region. Esc to cancel.";
  const box = document.createElement("div");
  box.className = "capture-box";
  box.hidden = true;
  overlay.append(hint, box);
  stage.append(overlay);

  let finish = null; // resolves the capture in progress
  let origin = null; // where the drag started

  function end(result) {
    overlay.hidden = true;
    box.hidden = true;
    origin = null;
    document.removeEventListener("keydown", onKeyDown, true);
    const done = finish;
    finish = null;
    done?.(result);
  }

  function onKeyDown(event) {
    if (event.key !== "Escape") return;
    // Escape here only leaves screenshot mode.
    event.preventDefault();
    event.stopPropagation();
    end(null);
  }

  function regionTo(point) {
    return {
      left: Math.min(origin.x, point.x),
      top: Math.min(origin.y, point.y),
      right: Math.max(origin.x, point.x),
      bottom: Math.max(origin.y, point.y),
      get width() { return this.right - this.left; },
      get height() { return this.bottom - this.top; },
    };
  }

  overlay.addEventListener("pointerdown", (event) => {
    if (event.button !== 0) return;
    event.preventDefault();
    overlay.setPointerCapture(event.pointerId);
    origin = { x: event.clientX, y: event.clientY };
  });
  overlay.addEventListener("pointermove", (event) => {
    if (!origin) return;
    const region = regionTo({ x: event.clientX, y: event.clientY });
    const bounds = overlay.getBoundingClientRect();
    box.hidden = false;
    box.style.left = `${region.left - bounds.left}px`;
    box.style.top = `${region.top - bounds.top}px`;
    box.style.width = `${region.width}px`;
    box.style.height = `${region.height}px`;
  });
  overlay.addEventListener("pointerup", async (event) => {
    if (!origin) return;
    const region = regionTo({ x: event.clientX, y: event.clientY });
    origin = null;
    box.hidden = true;
    if (region.width < MIN_REGION || region.height < MIN_REGION) return; // a click: keep waiting
    let shot;
    try {
      shot = await cropRegion(container, region);
    } catch (error) {
      console.error(error);
      onError("The screenshot could not be captured. Please try again.");
      end(null);
      return;
    }
    // Outside every page: keep waiting for a region that is on one.
    if (shot) end(shot);
  });
  overlay.addEventListener("pointercancel", () => {
    origin = null;
    box.hidden = true;
  });
  // The pages still scroll under the overlay.
  overlay.addEventListener(
    "wheel",
    (event) => {
      event.preventDefault();
      container.scrollBy(event.deltaX, event.deltaY);
    },
    { passive: false },
  );

  return {
    start() {
      end(null); // only one capture at a time
      overlay.hidden = false;
      document.addEventListener("keydown", onKeyDown, true);
      return new Promise((resolve) => {
        finish = resolve;
      });
    },
    cancel() {
      end(null);
    },
    get active() {
      return finish !== null;
    },
  };
}

/**
 * Wires the viewer to its DOM. onAddSelection({ text, page }, target) runs when the
 * reader adds selected text to a chat, with the value of the one of getAddTargets()'s
 * options ({ label, value, title? }, the default first) that was chosen;
 * onPageChange(page) runs when the current page is known or changes.
 * Returns { open(bookId), close(), pageContext(), goToPage(page), currentPage, captureRegion(),
 * cancelCapture(), capturing }: pageContext()
 * resolves to { page, text } for the page the reader is on, or null while no book is
 * open; captureRegion() enters screenshot mode and resolves to { image, page }, or
 * null if it is cancelled or no book is open.
 */
export function createViewer(elements) {
  const {
    container, toolbar, title, emptyNote, errorBox,
    pageInput, pageCount, zoomIn, zoomOut, fitWidth, zoomLevel,
    getAddTargets, onAddSelection, onPageChange,
  } = elements;

  const eventBus = new EventBus();
  const linkService = new PDFLinkService({ eventBus, externalLinkTarget: LinkTarget.BLANK });
  const findController = new PDFFindController({ eventBus, linkService });
  const pageColorsFor = (theme) => (theme === "dark" ? DARK_PAGE_COLORS : null);
  const pdfViewer = new PDFViewer({
    container, eventBus, linkService, findController, pageColors: pageColorsFor(currentTheme()),
    // Every pixel of width counts on a phone.
    removePageBorders: isPhone,
  });
  linkService.setViewer(pdfViewer);

  const saver = createPageSaver();
  const stage = container.parentElement;
  const findBar = createFindBar(stage, eventBus);
  if (isPhone) {
    enablePinchZoom(container, pdfViewer);
    eventBus.on("pagerendered", dropDistantPages);
  } else {
    fixGapSelection(container); // it is about dragging with a mouse
  }
  const highlights = createHighlights({ container, onError: (message) => showError(message) });
  const translation = createTranslation({ container });
  const selectionPopup = createSelectionPopup(
    container,
    getAddTargets,
    onAddSelection,
    (range, color) => highlights.add(highlights.partsOf(range), color),
    ({ text, range, rect, target }) => {
      if (openBookId === null) return;
      translation.translate({
        bookId: openBookId, text, rect, target, context: sentenceAround(range, text),
      });
    },
  );
  const regionCapture = createRegionCapture(stage, container, (message) =>
    showError(message),
  );
  let openBookId = null;
  let loadingTask = null;
  // The page to reopen at, until pdf.js has laid the pages out.
  let pageToRestore = 1;
  // Page changes are the reader's own (and saved) only once the book is at its restored page.
  let readerOwnsPage = false;
  // The zoom to open at, when not the full width.
  let scaleToRestore = FIT_WIDTH;
  // What the Mac's return has to repair: a book that didn't open, or one whose file
  // stopped arriving or whose pages could not be drawn.
  let failedBookId = null;
  let fileComplete = false;
  let drawingFailed = false;

  function showError(message) {
    errorBox.textContent = message ?? "";
    errorBox.hidden = !message;
  }

  /** Frees the canvases of pages far from the visible ones; scrolling back redraws them. */
  function dropDistantPages() {
    const { first, last } = pdfViewer._getVisiblePages();
    if (!first) return;
    for (const pageView of pdfViewer._pages) {
      const distance = Math.max(first.id - pageView.id, pageView.id - last.id);
      if (distance > PHONE_DRAWN_MARGIN && pageView.renderingState !== RenderingStates.INITIAL) {
        pageView.destroy();
      }
    }
  }

  function showPage(page) {
    pageInput.value = String(page);
  }

  eventBus.on("pagesinit", () => {
    pdfViewer.currentScaleValue = scaleToRestore;
    pdfViewer.currentPageNumber = pageToRestore;
    showPage(pdfViewer.currentPageNumber);
    readerOwnsPage = true;
    onPageChange(pdfViewer.currentPageNumber);
  });

  eventBus.on("pagechanging", ({ pageNumber }) => {
    showPage(pageNumber);
    if (readerOwnsPage) onPageChange(pageNumber);
    if (readerOwnsPage && openBookId !== null) saver.save(openBookId, pageNumber);
  });

  eventBus.on("pagerendered", ({ error }) => {
    if (error && error.name !== "RenderingCancelledException") drawingFailed = true;
  });

  eventBus.on("scalechanging", ({ scale }) => {
    zoomLevel.textContent = `${Math.round(scale * 100)}%`;
  });

  // Keep "fit to width" fitting when the pane resizes (window or side panes).
  let lastWidth = 0;
  new ResizeObserver(([entry]) => {
    const width = entry.contentRect.width;
    if (width === lastWidth) return;
    lastWidth = width;
    if (!pdfViewer.pdfDocument) return;
    // A zoomed page that no longer fills a phone turned sideways goes back to fitting.
    const tooNarrow =
      isPhone && pdfViewer.pagesCount && pdfViewer.currentScale < fitWidthScale(container, pdfViewer);
    if (pdfViewer.currentScaleValue === FIT_WIDTH || tooNarrow) {
      pdfViewer.currentScaleValue = FIT_WIDTH;
    }
  }).observe(container);

  zoomIn.addEventListener("click", () => pdfViewer.increaseScale());
  zoomOut.addEventListener("click", () => pdfViewer.decreaseScale());
  fitWidth.addEventListener("click", () => {
    pdfViewer.currentScaleValue = FIT_WIDTH;
  });

  function goToTypedPage() {
    const page = Number.parseInt(pageInput.value, 10);
    if (Number.isInteger(page) && page >= 1 && page <= pdfViewer.pagesCount) {
      pdfViewer.currentPageNumber = page;
    }
    showPage(pdfViewer.currentPageNumber); // undo anything that isn't a page
  }
  pageInput.addEventListener("change", goToTypedPage);
  pageInput.addEventListener("keydown", (event) => {
    if (event.key !== "Enter") return;
    goToTypedPage();
    if (isPhone) pageInput.blur(); // puts the keyboard away
  });
  // No mouse to clear the field with.
  if (isPhone) pageInput.addEventListener("focus", () => pageInput.select());

  // Cmd+F on macOS, Ctrl+F elsewhere, opens the find bar instead of the browser's while
  // a book is open (or loading) and the reader is in the viewer or nowhere in
  // particular; Escape there closes it. event.code, as in layout.js, keeps the key
  // the same whatever the keyboard layout.
  const viewerPane = container.closest(".viewer");
  const inViewer = (target) =>
    target === document.body || target === document.documentElement || viewerPane.contains(target);
  document.addEventListener("keydown", (event) => {
    if (isPhone || !inViewer(event.target)) return; // search is left to the Mac
    const modifier = isMac ? event.metaKey && !event.ctrlKey : event.ctrlKey && !event.metaKey;
    const findKey = modifier && !event.altKey && !event.shiftKey && event.code === "KeyF";
    if (findKey && openBookId !== null && !container.hidden) {
      event.preventDefault();
      selectionPopup.hide();
      translation.hide();
      findBar.open();
    } else if (event.key === "Escape" && findBar.isOpen) {
      findBar.close();
    }
  });

  // Closing the tab or the app must not lose the last page.
  window.addEventListener("pagehide", () => saver.flush({ keepalive: true }));

  // A phone's tab stays open for days and is rarely closed: leaving it saves the page, and
  // coming back follows the Mac if the book was read there meanwhile.
  if (isPhone) {
    document.addEventListener("visibilitychange", () => {
      if (document.hidden) saver.flush({ keepalive: true });
      else followOtherDevice();
    });
  }

  async function followOtherDevice() {
    const bookId = openBookId;
    const current = generation;
    if (bookId === null || !readerOwnsPage) return;
    await saver.settled();
    const book = await fetchBook(bookId).catch(() => null);
    if (!book || current !== generation) return;
    const page = pdfViewer.currentPageNumber;
    const movedElsewhere = saver.saved?.bookId === bookId && saver.saved.page !== book.last_page;
    saver.noteSaved(bookId, book.last_page);
    if (book.last_page === page) return;
    if (movedElsewhere) goToPage(book.last_page);
    else saver.save(bookId, page); // the save on leaving did not get through
  }

  async function fetchBook(bookId) {
    const response = await fetch(`/api/books/${bookId}`);
    if (!response.ok) {
      throw Object.assign(new Error(`HTTP ${response.status}`), { status: response.status });
    }
    return response.json();
  }

  /** Why the book did not open. pdf.js reports a request without an answer as unknown. */
  function openingError(error) {
    if (error.status === 403) return unpaired();
    const noAnswer = error instanceof TypeError || error.name === "UnknownErrorException";
    return noAnswer
      ? `This book could not be opened: ${unreachable()}`
      : "This book could not be opened. The file may be missing or damaged.";
  }

  // Each open() bumps this; an open that finds it changed was superseded by a newer click.
  let generation = 0;

  // Drops the open document, even if it is still loading.
  function unload() {
    readerOwnsPage = false;
    selectionPopup.hide();
    translation.hide();
    highlights.clear();
    findBar.reset();
    regionCapture.cancel();
    loadingTask?.destroy();
    loadingTask = null;
    pdfViewer.setDocument(null);
    linkService.setDocument(null);
  }

  /** Clears the viewer back to its empty state, e.g. after the open book was deleted. */
  function close() {
    generation++; // any open() still in flight is superseded
    if (openBookId !== null) saver.discard(openBookId); // the book is gone; nothing to save
    openBookId = null;
    failedBookId = null;
    unload();
    showError(null);
    toolbar.hidden = true;
    container.hidden = true;
    emptyNote.hidden = false;
    title.textContent = "";
    title.title = "";
  }

  /** Opens the book where the reader left it, or at the given place ({ page, scale }). */
  async function open(bookId, place = null) {
    if (bookId === openBookId) return;
    const current = ++generation;
    openBookId = bookId;
    failedBookId = null;
    fileComplete = false;
    drawingFailed = false;
    // Only one book at a time.
    unload();

    showError(null);
    emptyNote.hidden = true;
    toolbar.hidden = false;
    container.hidden = false;
    title.textContent = "";
    pageCount.textContent = "";
    pageInput.value = "";

    try {
      // Send the previous book's pending page first, so reopening it is exact.
      await saver.flush();
      const book = await fetchBook(bookId);
      if (current !== generation) return;
      saver.noteSaved(bookId, book.last_page);
      title.textContent = book.title;
      title.title = book.title;

      // Assigned synchronously after the generation check, so a newer open() always
      // finds this task in loadingTask and destroys it.
      loadingTask = getDocument({
        url: `/api/books/${bookId}/file`,
        cMapUrl: `${PDFJS_BASE}cmaps/`,
        standardFontDataUrl: `${PDFJS_BASE}standard_fonts/`,
        wasmUrl: `${PDFJS_BASE}wasm/`,
        iccUrl: `${PDFJS_BASE}iccs/`,
      });
      loadingTask.onProgress = dataArrived;
      const pdfDocument = await loadingTask.promise;
      if (current !== generation) return;

      pageInput.max = String(pdfDocument.numPages);
      pageCount.textContent = `/ ${pdfDocument.numPages}`;
      pageToRestore = Math.min(Math.max(place?.page ?? book.last_page, 1), pdfDocument.numPages);
      scaleToRestore = place?.scale ?? FIT_WIDTH;
      pdfDocument.getDownloadInfo().then(() => {
        if (current === generation) fileComplete = true;
      });
      pdfViewer.setDocument(pdfDocument);
      linkService.setDocument(pdfDocument);
      highlights.load(bookId);
    } catch (error) {
      if (current !== generation) return;
      console.error(error);
      openBookId = null; // clicking the book again retries
      failedBookId = bookId;
      container.hidden = true;
      showError(openingError(error));
      lost();
    }
  }

  clearOnReturn(errorBox);
  onReturn(() => {
    if (failedBookId !== null) {
      open(failedBookId);
    } else if (openBookId !== null && (!fileComplete || drawingFailed)) {
      const bookId = openBookId;
      const place = readerOwnsPage
        ? { page: pdfViewer.currentPageNumber, scale: pdfViewer.currentScaleValue }
        : null;
      openBookId = null;
      open(bookId, place);
    } else {
      followOtherDevice(); // also saves the page, if that failed
    }
  });

  async function pageContext() {
    const pdfDocument = pdfViewer.pdfDocument;
    if (!pdfDocument) return null;
    const page = readerOwnsPage ? pdfViewer.currentPageNumber : pageToRestore;
    let text = "";
    try {
      const content = await (await pdfDocument.getPage(page)).getTextContent();
      text = content.items.map((item) => (item.str ?? "") + (item.hasEOL ? "\n" : "")).join("");
    } catch (error) {
      // The question still goes out, just without the page's text.
      console.error(error);
    }
    return { page, text };
  }

  /** Scrolls to the page, if the open book has it. */
  function goToPage(page) {
    if (!pdfViewer.pdfDocument || !(page >= 1 && page <= pdfViewer.pagesCount)) return;
    pdfViewer.currentPageNumber = page;
  }

  /** Screenshot mode over the open book's pages. Works without a text layer: it
   * crops what pdf.js drew. */
  function captureRegion() {
    if (!pdfViewer.pdfDocument || container.hidden) return Promise.resolve(null);
    selectionPopup.hide();
    translation.hide();
    showError(null);
    return regionCapture.start();
  }

  /**
   * Recolors the open book's pages for the theme. pdf.js remaps text and vector colors
   * (images are untouched) when given pageColors; each page view reads them when it
   * draws, so swapping them and redrawing keeps scroll position, zoom and page.
   */
  function setTheme(theme) {
    const colors = pageColorsFor(theme);
    pdfViewer.pageColors = colors;
    for (const pageView of pdfViewer._pages ?? []) {
      pageView.pageColors = colors;
      pageView.reset();
    }
    if (pdfViewer.pdfDocument) pdfViewer.update();
  }

  return {
    open,
    close,
    setTheme,
    pageContext,
    goToPage,
    /** The page the reader is on, or null while no book is laid out. */
    get currentPage() {
      return readerOwnsPage ? pdfViewer.currentPageNumber : null;
    },
    captureRegion,
    cancelCapture: () => regionCapture.cancel(),
    get capturing() {
      return regionCapture.active;
    },
  };
}
