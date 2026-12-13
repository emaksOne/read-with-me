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

/**
 * Wires the viewer to its DOM. Returns { open(bookId), close(), pageContext() }:
 * pageContext() resolves to { page, text } for the page the reader is on, or null
 * while no book is open.
 */
export function createViewer(elements) {
  const {
    container, toolbar, title, emptyNote, errorBox,
    pageInput, pageCount, zoomIn, zoomOut, fitWidth, zoomLevel,
  } = elements;

  const eventBus = new EventBus();
  const linkService = new PDFLinkService({ eventBus, externalLinkTarget: LinkTarget.BLANK });
  const pdfViewer = new PDFViewer({ container, eventBus, linkService });
  linkService.setViewer(pdfViewer);

  const saver = createPageSaver();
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

  return { open, close, pageContext };
}
