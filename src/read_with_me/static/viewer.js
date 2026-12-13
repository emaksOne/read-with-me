// The center PDF viewer: one book at a time, continuous vertical scroll, zoom,
// go-to-page and a selectable text layer, built on pdf.js's PDFViewer component.

// pdf.min.mjs must evaluate first: it defines globalThis.pdfjsLib, which
// pdf_viewer.mjs reads at load time. Sibling imports evaluate in source order.
import "./vendor/pdfjs/pdf.min.mjs";
import { EventBus, LinkTarget, PDFLinkService, PDFViewer } from "./vendor/pdfjs/pdf_viewer.mjs";

const { getDocument, GlobalWorkerOptions } = globalThis.pdfjsLib;

const PDFJS_BASE = "/vendor/pdfjs/";
GlobalWorkerOptions.workerSrc = `${PDFJS_BASE}pdf.worker.min.mjs`;

const FIT_WIDTH = "page-width";
// Wait this long after the last page change before telling the backend.
const SAVE_DELAY_MS = 800;

/**
 * Persists the reader's current page, debounced: only the last page within
 * SAVE_DELAY_MS is sent. flush() sends a pending save right away.
 */
function createPageSaver() {
  let pending = null; // { bookId, page }
  let timer = null;

  function send({ bookId, page }, { keepalive = false } = {}) {
    return fetch(`/api/books/${bookId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ last_page: page }),
      keepalive,
    }).catch(() => {
      // Losing a reading position is not worth interrupting the reader for.
    });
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

/**
 * The "Add to chat" popup: shown on mouseup over the text layer while text is
 * selected, hidden once the selection clears or the reader clicks elsewhere.
 * onAdd({ text, page }) gets the passage and the page its selection starts on.
 * Returns { hide() }.
 */
function createSelectionPopup(container, onAdd) {
  const popup = document.createElement("button");
  popup.type = "button";
  popup.className = "button primary selection-popup";
  popup.textContent = "Add to chat";
  popup.hidden = true;
  // After the viewer div: pdf.js needs that to stay the container's first child.
  container.append(popup);
  let passage = null;
  // Whether the selection changed since the last mousedown: only a press that selected
  // something shows the popup, not a click that left an old selection in place.
  let selectedSincePress = false;

  function hide() {
    popup.hidden = true;
    passage = null;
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
    passage = { text: found.text, page: found.page };
    // Just below where the selection ends, kept inside the visible width.
    const rects = found.range.getClientRects();
    const rect = rects.length ? rects[rects.length - 1] : found.range.getBoundingClientRect();
    const bounds = container.getBoundingClientRect();
    popup.hidden = false;
    const maxLeft = container.scrollLeft + container.clientWidth - popup.offsetWidth - 8;
    const left = rect.right - bounds.left + container.scrollLeft - popup.offsetWidth / 2;
    popup.style.left = `${Math.max(container.scrollLeft + 8, Math.min(left, maxLeft))}px`;
    popup.style.top = `${rect.bottom - bounds.top + container.scrollTop + 6}px`;
  }

  // The selection settles only after mouseup (a click inside it collapses it then).
  container.addEventListener("mouseup", (event) => {
    if (event.button !== 0 || event.target === popup) return;
    setTimeout(() => {
      if (selectedSincePress) show();
    });
  });
  document.addEventListener("selectionchange", () => {
    selectedSincePress = true;
    if (!popup.hidden && !selectedPassage()) hide();
  });
  document.addEventListener("mousedown", (event) => {
    if (event.target === popup) return;
    selectedSincePress = false;
    hide();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") hide();
  });
  // Clicking the popup must not clear the selection before the click lands.
  popup.addEventListener("mousedown", (event) => event.preventDefault());
  popup.addEventListener("click", () => {
    const picked = passage;
    hide();
    document.getSelection()?.removeAllRanges();
    if (picked) onAdd(picked);
  });

  return { hide };
}

/**
 * Wires the viewer to its DOM. onAddSelection({ text, page }) runs when the reader
 * adds selected text to the chat. Returns { open(bookId), close(), pageContext(),
 * goToPage(page) }: pageContext() resolves to { page, text } for the page the reader
 * is on, or null while no book is open.
 */
export function createViewer(elements) {
  const {
    container, toolbar, title, emptyNote, errorBox,
    pageInput, pageCount, zoomIn, zoomOut, fitWidth, zoomLevel, onAddSelection,
  } = elements;

  const eventBus = new EventBus();
  const linkService = new PDFLinkService({ eventBus, externalLinkTarget: LinkTarget.BLANK });
  const pdfViewer = new PDFViewer({ container, eventBus, linkService });
  linkService.setViewer(pdfViewer);

  const saver = createPageSaver();
  const selectionPopup = createSelectionPopup(container, onAddSelection);
  let openBookId = null;
  let loadingTask = null;
  // The page to reopen at, until pdf.js has laid the pages out.
  let pageToRestore = 1;
  // Page changes are the reader's own (and saved) only once the book is at its restored page.
  let readerOwnsPage = false;

  function showError(message) {
    errorBox.textContent = message ?? "";
    errorBox.hidden = !message;
  }

  function showPage(page) {
    pageInput.value = String(page);
  }

  eventBus.on("pagesinit", () => {
    pdfViewer.currentScaleValue = FIT_WIDTH;
    pdfViewer.currentPageNumber = pageToRestore;
    showPage(pdfViewer.currentPageNumber);
    readerOwnsPage = true;
  });

  eventBus.on("pagechanging", ({ pageNumber }) => {
    showPage(pageNumber);
    if (readerOwnsPage && openBookId !== null) saver.save(openBookId, pageNumber);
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
    if (pdfViewer.pdfDocument && pdfViewer.currentScaleValue === FIT_WIDTH) {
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
    if (event.key === "Enter") goToTypedPage();
  });

  // Closing the tab or the app must not lose the last page.
  window.addEventListener("pagehide", () => saver.flush({ keepalive: true }));

  async function fetchBook(bookId) {
    const response = await fetch(`/api/books/${bookId}`);
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return response.json();
  }

  // Each open() bumps this; an open that finds it changed was superseded by a newer click.
  let generation = 0;

  // Drops the open document, even if it is still loading.
  function unload() {
    readerOwnsPage = false;
    selectionPopup.hide();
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
    unload();
    showError(null);
    toolbar.hidden = true;
    container.hidden = true;
    emptyNote.hidden = false;
    title.textContent = "";
    title.title = "";
  }

  async function open(bookId) {
    if (bookId === openBookId) return;
    const current = ++generation;
    openBookId = bookId;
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
      const pdfDocument = await loadingTask.promise;
      if (current !== generation) return;

      pageInput.max = String(pdfDocument.numPages);
      pageCount.textContent = `/ ${pdfDocument.numPages}`;
      pageToRestore = Math.min(Math.max(book.last_page, 1), pdfDocument.numPages);
      pdfViewer.setDocument(pdfDocument);
      linkService.setDocument(pdfDocument);
    } catch (error) {
      if (current !== generation) return;
      console.error(error);
      openBookId = null; // clicking the book again retries
      container.hidden = true;
      showError("This book could not be opened. The file may be missing or damaged.");
    }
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

  return { open, close, pageContext, goToPage };
}
