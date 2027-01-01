// The book as original pages: continuous vertical scroll, zoom, find and a selectable text
// layer, built on pdf.js's PDFViewer component. One of the views in book-view.js, which
// loads this file, and pdf.js with it, only when this view is needed.

// pdf.min.mjs must evaluate first: it defines globalThis.pdfjsLib, which
// pdf_viewer.mjs reads at load time. Sibling imports evaluate in source order.
import "./vendor/pdfjs/pdf.min.mjs";
import {
  EventBus, LinkTarget, PDFFindController, PDFLinkService, PDFViewer, RenderingStates,
} from "./vendor/pdfjs/pdf_viewer.mjs";
import { dataArrived } from "./connection.js";
import { createFindBar } from "./find.js";
import { createColorPicker, createHighlights, lastColor, placePopup } from "./highlights.js";
import { createChoiceMenu } from "./menu.js";
import { createTranslateMenu, createTranslation } from "./translate.js";
import { isMac } from "./layout.js";
import { createTextLayerSource } from "./passage.js";
import { isPhone } from "./phone.js";
import { enablePinchZoom, fitWidthScale } from "./pinch.js";
import { currentTheme, DARK_PAGE_COLORS } from "./theme.js";

const { getDocument, GlobalWorkerOptions } = globalThis.pdfjsLib;

const PDFJS_BASE = "/vendor/pdfjs/";
GlobalWorkerOptions.workerSrc = `${PDFJS_BASE}pdf.worker.min.mjs`;

const FIT_WIDTH = "page-width";
// On a phone, how many pages stay drawn on each side of the visible ones. pdf.js itself
// keeps 10 pages, too much for Safari at 3x density. It draws one page ahead, so not less.
const PHONE_DRAWN_MARGIN = 2;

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
 * source.read() gives the selected passage (see passage.js).
 * getAddTargets() returns the "Add to" options, { label, value, title? }, default first; it
 * runs each time the popup opens. onAdd(passage, value) gets the passage and the value of
 * the target chosen; onHighlight(range, color) the selection's range and the chosen color;
 * onTranslate(passage, { rect, target }) the passage, where the popup hung and the target
 * language code.
 * Returns { hide() }.
 */
function createSelectionPopup(container, source, getAddTargets, onAdd, onHighlight, onTranslate) {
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

  function show() {
    const found = source.read();
    if (!found) {
      hide();
      return;
    }
    passage = found;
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
    if (picked) onAdd(picked, target);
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
    if (picked) onTranslate(picked, { rect, target });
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
    if (!popup.hidden && picker.element.hidden && !source.read()) hide();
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
 * Wires the original pages to their DOM: a view as book-view.js describes it, with a few
 * things only these pages have. onAddSelection(passage, target) runs when the reader adds
 * selected text to a chat, with the value of the one of getAddTargets()'s options
 * ({ label, value, title? }, the default first) that was chosen. captureRegion() enters
 * screenshot mode and resolves to { image, page }, or null if it is cancelled or no book is
 * open. A place may have a scale as well as a page.
 */
export function createOriginalView(elements) {
  const {
    container, zoomIn, zoomOut, fitWidth, zoomLevel,
    getAddTargets, onAddSelection, onPageChange, onError: showError,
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

  const stage = container.parentElement;
  const findBar = createFindBar(stage, eventBus);
  if (isPhone) {
    enablePinchZoom(container, pdfViewer);
    eventBus.on("pagerendered", dropDistantPages);
  } else {
    fixGapSelection(container); // it is about dragging with a mouse
  }
  const highlights = createHighlights({ container, onError: showError });
  const passages = createTextLayerSource(container);
  // A phone has the bar in selection-bar.js instead, where the system's menu isn't in the way.
  const translation = isPhone ? null : createTranslation({ container });
  const selectionPopup = isPhone ? null : createSelectionPopup(
    container,
    passages,
    getAddTargets,
    onAddSelection,
    (range, color) => highlights.add(highlights.partsOf(range), color),
    ({ text, context }, { rect, target }) => {
      if (openBookId === null) return;
      translation.translate({ bookId: openBookId, text, context, rect, target });
    },
  );

  /** Closes the popup of the selection and the one with its translation. */
  function hideSelectionPopups() {
    selectionPopup?.hide();
    translation?.hide();
  }

  const regionCapture = createRegionCapture(stage, container, showError);
  let openBookId = null;
  let loadingTask = null;
  // The page to reopen at, until pdf.js has laid the pages out.
  let pageToRestore = 1;
  // Page changes are the reader's own (and saved) only once the book is at its restored page.
  let readerOwnsPage = false;
  // The zoom to open at, when not the full width.
  let scaleToRestore = FIT_WIDTH;
  // What the Mac's return has to repair: a book whose file stopped arriving or whose pages
  // could not be drawn.
  let fileComplete = false;
  let drawingFailed = false;

  /**
   * Frees the canvases of pages far from the visible ones; scrolling back redraws them.
   * Pages with selected text stay: dropping their text would take the selection with it.
   */
  function dropDistantPages() {
    const { first, last } = pdfViewer._getVisiblePages();
    if (!first) return;
    const selection = document.getSelection();
    const isSelected = ({ div }) => !selection.isCollapsed && selection.containsNode(div, true);
    for (const pageView of pdfViewer._pages) {
      const distance = Math.max(first.id - pageView.id, pageView.id - last.id);
      if (distance <= PHONE_DRAWN_MARGIN || pageView.renderingState === RenderingStates.INITIAL) continue;
      if (!isSelected(pageView)) pageView.destroy();
    }
  }

  eventBus.on("pagesinit", () => {
    pdfViewer.currentScaleValue = scaleToRestore;
    pdfViewer.currentPageNumber = pageToRestore;
    readerOwnsPage = true;
    onPageChange(pdfViewer.currentPageNumber, { moved: false });
  });

  eventBus.on("pagechanging", ({ pageNumber }) => {
    if (readerOwnsPage) onPageChange(pageNumber, { moved: true });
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
      hideSelectionPopups();
      findBar.open();
    } else if (event.key === "Escape" && findBar.isOpen) {
      findBar.close();
    }
  });

  /** Drops the open document, even if it is still loading. */
  function close() {
    openBookId = null;
    readerOwnsPage = false;
    hideSelectionPopups();
    highlights.clear();
    findBar.reset();
    regionCapture.cancel();
    loadingTask?.destroy();
    loadingTask = null;
    pdfViewer.setDocument(null);
    linkService.setDocument(null);
  }

  async function open(book, place) {
    close();
    openBookId = book.id;
    fileComplete = false;
    drawingFailed = false;
    // Assigned synchronously, so that close() always finds this task and destroys it.
    const task = getDocument({
      url: `/api/books/${book.id}/file`,
      cMapUrl: `${PDFJS_BASE}cmaps/`,
      standardFontDataUrl: `${PDFJS_BASE}standard_fonts/`,
      wasmUrl: `${PDFJS_BASE}wasm/`,
      iccUrl: `${PDFJS_BASE}iccs/`,
    });
    loadingTask = task;
    task.onProgress = dataArrived;
    const pdfDocument = await task.promise;
    if (loadingTask !== task) return; // closed meanwhile

    pageToRestore = Math.min(Math.max(place.page, 1), pdfDocument.numPages);
    scaleToRestore = place.scale ?? FIT_WIDTH;
    pdfDocument.getDownloadInfo().then(() => {
      if (loadingTask === task) fileComplete = true;
    });
    pdfViewer.setDocument(pdfDocument);
    linkService.setDocument(pdfDocument);
    highlights.load(book.id);
  }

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
    hideSelectionPopups();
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
    element: container,
    passages,
    open,
    close,
    setTheme,
    pageContext,
    goToPage,
    /** The page the reader is on, or null while no book is laid out. */
    get currentPage() {
      return readerOwnsPage ? pdfViewer.currentPageNumber : null;
    },
    get pageCount() {
      return pdfViewer.pdfDocument?.numPages ?? 0;
    },
    get place() {
      return readerOwnsPage
        ? { page: pdfViewer.currentPageNumber, scale: pdfViewer.currentScaleValue }
        : null;
    },
    get damaged() {
      return openBookId !== null && (!fileComplete || drawingFailed);
    },
    captureRegion,
    cancelCapture: () => regionCapture.cancel(),
    get capturing() {
      return regionCapture.active;
    },
  };
}
