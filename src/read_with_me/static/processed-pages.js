// Processed pages of the bundled book: the scan's text recognized and redrawn. This module
// makes pdf.js show them, and owns their controls: Process, Original / Processed, and the
// notices about pages that are being processed or failed.

import { withResetTime } from "./api.js";
import { renderProcessedPage, textContentOf } from "./processed-page.js";
import { createButton, segmentedControl } from "./ui.js";

const ORIGINALS_KEY = "read-with-me.original-pages";
// Page images kept in memory, as many as pages that pdf.js keeps drawn.
const IMAGES_KEPT = 10;
// A page that another tab is processing is checked this often, for this long.
const CHECK_EVERY_MS = 3000;
const CHECK_FOR_MS = 180_000;

// The reader's choice of view ---------------------------------------------------

/** The pages, as "book:page", that the reader switched to Original. */
function originalPages() {
  try {
    const saved = JSON.parse(localStorage.getItem(ORIGINALS_KEY) ?? "[]");
    return Array.isArray(saved) ? saved : [];
  } catch {
    return [];
  }
}

function rememberView(key, original) {
  const others = originalPages().filter((saved) => saved !== key);
  try {
    localStorage.setItem(ORIGINALS_KEY, JSON.stringify(original ? [...others, key] : others));
  } catch {
    // Storage blocked: the switch works, the choice just isn't kept after a reload.
  }
}

// Requests ------------------------------------------------------------------------

/** fetch(), with an error that has { status, detail } if the server refuses. */
async function request(url, options) {
  const response = await fetch(url, options);
  if (response.ok) return response;
  const body = await response.json().catch(() => null);
  throw Object.assign(new Error(`HTTP ${response.status}`), {
    status: response.status,
    detail: body?.detail,
  });
}

const getJson = async (url, options) => (await request(url, options)).json();

async function loadImage(url) {
  // Not image.src = url: its error doesn't tell that the version is outdated.
  const source = URL.createObjectURL(await (await request(url)).blob());
  try {
    const image = new Image();
    image.src = source;
    await image.decode();
    return image;
  } finally {
    URL.revokeObjectURL(source);
  }
}

function describeError(error) {
  if (error instanceof TypeError) return "The app is not reachable.";
  const { detail } = error;
  const message = detail?.message ?? "Something went wrong. Please try again.";
  return withResetTime(message, detail?.reset_at);
}

/**
 * controls holds processButton and gets the view switch; notices go into stage.
 * onError(message) reports a page that can't be shown; onTextChange() runs when a page of
 * the open book got another text.
 *
 * onPageDrawn({ description, pageView }) is for layers over a processed page. It runs in
 * both views each time pdf.js has drawn the page: when it comes into view, after a zoom, a
 * switch, a theme change or processing. pageView.div is the page's element; pdf.js mostly
 * removes foreign children from it before drawing, but not always.
 *
 * Returns { open(bookId, pdfDocument), close() }. open() makes pdfDocument serve the
 * processed pages, so await it before giving the document to pdf.js.
 */
export function createProcessedPages({
  eventBus, pdfViewer, controls, processButton, stage, onError, onTextChange, onPageDrawn,
}) {
  let book = null; // the open bundled book: { id, pages }, or null
  let generation = 0; // bumped by open() and close()
  // Pages being processed or failed: { error } by page number. There is one bundled book,
  // and its jobs go on while another book is open.
  const jobs = new Map();
  // Pages whose processing ended while a book was being opened: its list may lack them.
  const processedMeanwhile = new Set();
  const viewSwitch = segmentedControl(
    "Page view",
    [{ value: "original", text: "Original" }, { value: "processed", text: "Processed" }],
    switchView,
  );
  viewSwitch.element.id = "page-view";
  controls.prepend(viewSwitch.element);
  const notices = document.createElement("div");
  notices.className = "process-notices";
  notices.setAttribute("role", "status");
  notices.hidden = true;
  stage.append(notices);

  const pageUrl = (bookId, page) => `/api/books/${bookId}/processed-pages/${page}`;
  const viewKey = (page) => `${book.id}:${page}`;
  const showsOriginal = (page) => originalPages().includes(viewKey(page));

  // Loading -------------------------------------------------------------------------

  // book.pages has { description, image } for each processed page: promises, or null until
  // they are needed (and again after a failure). A new result comes as a new entry, so what
  // was loaded for an older one is never mixed with it.

  /** Whether the entry is still the page's own: false after an await if the page was
   * processed again, or the book closed. */
  const isCurrent = (page, entry) => book?.pages.get(page) === entry;

  function descriptionOf(page) {
    const { id, pages } = book;
    const entry = pages.get(page);
    entry.description ??= getJson(pageUrl(id, page)).catch((error) => {
      entry.description = null;
      console.error(error);
      if (isCurrent(page, entry)) onError(`The text of page ${page} could not be loaded.`);
      throw error;
    });
    return entry.description;
  }

  /** What it takes to draw the page: { description, image }. */
  async function pictureOf(page) {
    const { id, pages } = book;
    const entry = pages.get(page);
    const description = await descriptionOf(page);
    if (!isCurrent(page, entry)) throw new Error("This drawing was cancelled.");
    entry.image ??= loadImage(`${pageUrl(id, page)}/image?v=${description.version}`).then(
      (image) => {
        entry.reloaded = false;
        return image;
      },
      (error) => {
        entry.image = null;
        if (isCurrent(page, entry)) {
          if (error.status === 404 && !entry.reloaded) {
            // Processed again in another tab. Only once in a row: this can't go on forever.
            replace(page, { description: null, image: null, reloaded: true });
          } else {
            onError(`The processed page ${page} could not be loaded. This is the original.`);
          }
        }
        console.error(error);
        throw error;
      },
    );
    const { image } = entry;
    // Last in the map is the latest used; the images of the others are let go.
    pages.delete(page);
    pages.set(page, entry);
    const withImage = [...pages.values()].filter((other) => other.image);
    for (const old of withImage.slice(0, -IMAGES_KEPT)) old.image = null;
    return { description, image: await image };
  }

  /** Shows another result of the page in place of the one there is. */
  function replace(page, entry) {
    book.pages.set(page, entry);
    redraw(page, { newText: true });
    onTextChange();
  }

  // pdf.js ----------------------------------------------------------------------------

  /** Makes a pdf.js page serve the processed text and picture while there are any. */
  function serveProcessed(pdfPage, ofBook) {
    const page = pdfPage.pageNumber;
    const isProcessed = () => book === ofBook && ofBook.pages.has(page);
    const streamScanText = pdfPage.streamTextContent.bind(pdfPage);
    const renderScan = pdfPage.render.bind(pdfPage);
    // The text layer reads this stream; so does getTextContent(), for find and the chat.
    pdfPage.streamTextContent = (options) => {
      if (!isProcessed()) return streamScanText(options);
      const description = descriptionOf(page);
      return new ReadableStream({
        async start(controller) {
          try {
            controller.enqueue(textContentOf(await description, pdfPage.view));
          } catch {
            // Reported already. The page is shown without text, like an unprocessed one.
          }
          controller.close();
        },
      });
    };
    pdfPage.render = (options) =>
      isProcessed() && !showsOriginal(page)
        ? renderProcessedPage(pdfPage, options, pictureOf(page), renderScan)
        : renderScan(options);
    return pdfPage;
  }

  function serveFrom(pdfDocument, ofBook) {
    const getPage = pdfDocument.getPage.bind(pdfDocument);
    const changed = new Map(); // pdf.js returns the same page object every time
    pdfDocument.getPage = (page) => {
      if (!changed.has(page)) {
        changed.set(page, getPage(page).then((pdfPage) => serveProcessed(pdfPage, ofBook)));
      }
      return changed.get(page);
    };
  }

  /** Draws the page again in place: what is on screen stays until the new picture is ready. */
  function redraw(page, { newText }) {
    pdfViewer.getPageView(page - 1)?.reset({
      keepAnnotationLayer: true,
      keepAnnotationEditorLayer: true,
      keepCanvasWrapper: true,
      keepTextLayer: !newText,
    });
    pdfViewer.update();
  }

  eventBus.on("pagerendered", async ({ source: pageView, pageNumber, isDetailView }) => {
    if (isDetailView || !book?.pages.has(pageNumber)) return;
    const entry = book.pages.get(pageNumber);
    const description = await descriptionOf(pageNumber).catch(() => null);
    // Closed or processed again in the meantime: this drawing is history.
    if (description && isCurrent(pageNumber, entry)) onPageDrawn({ description, pageView });
  });

  // Controls ----------------------------------------------------------------------------

  function noticeAbout(page, { error }) {
    const notice = document.createElement("div");
    notice.className = "process-notice";
    const text = document.createElement("span");
    notice.append(text);
    if (error) {
      notice.classList.add("failed");
      text.textContent = `Page ${page} was not processed. ${error}`;
      notice.append(
        createButton("Retry", () => process(page)),
        createButton("Dismiss", () => {
          jobs.delete(page);
          showControls();
        }),
      );
    } else {
      text.className = "working";
      text.textContent = `Processing page ${page}…`;
    }
    return notice;
  }

  function showControls() {
    controls.hidden = !book;
    const page = pdfViewer.currentPageNumber;
    // The button already tells about the current page.
    const worthNotice = [...jobs].filter(([number, job]) => job.error || number !== page);
    notices.hidden = !book || worthNotice.length === 0;
    notices.replaceChildren(...worthNotice.map(([number, job]) => noticeAbout(number, job)));
    if (!book) return;
    const isProcessed = book.pages.has(page);
    const working = jobs.has(page) && !jobs.get(page).error;
    processButton.disabled = working;
    processButton.classList.toggle("working", working);
    processButton.textContent = working ? "Processing…" : isProcessed ? "Reprocess" : "Process";
    processButton.title = isProcessed
      ? "Recognize and redraw the text of this page again"
      : "Recognize and redraw the text of this page";
    viewSwitch.element.hidden = !isProcessed;
    viewSwitch.select(showsOriginal(page) ? "original" : "processed");
  }

  eventBus.on("pagesinit", showControls);
  eventBus.on("pagechanging", showControls);

  function switchView(view) {
    const page = pdfViewer.currentPageNumber;
    if (!book?.pages.has(page)) return;
    const original = view === "original";
    if (original === showsOriginal(page)) return;
    rememberView(viewKey(page), original);
    showControls();
    redraw(page, { newText: false });
  }

  // Processing ----------------------------------------------------------------------------

  /** Waits for a page that is already being processed, from another tab or before a reload.
   * Resolves to its new description. The server doesn't tell when the other run failed. */
  async function waitForOther(bookId, page, oldVersion) {
    const deadline = Date.now() + CHECK_FOR_MS;
    while (Date.now() < deadline) {
      await new Promise((resolve) => setTimeout(resolve, CHECK_EVERY_MS));
      const { pages } = await getJson(`/api/books/${bookId}/processed-pages`);
      if (!pages.includes(page)) continue;
      const description = await getJson(pageUrl(bookId, page));
      if (description.version !== oldVersion) return description;
    }
    const message = "It was already being processed, but no result came.";
    throw Object.assign(new Error(message), { detail: { message } });
  }

  async function process(page) {
    if (!book || (jobs.has(page) && !jobs.get(page).error)) return;
    const { id, pages } = book;
    jobs.set(page, { error: null });
    showControls();
    try {
      // An unknown old version only means that waiting may end with the old result.
      const old = await pages.get(page)?.description?.catch(() => null);
      const description = await getJson(pageUrl(id, page), { method: "POST" }).catch((error) => {
        if (error.status !== 409) throw error;
        return waitForOther(id, page, old?.version);
      });
      jobs.delete(page);
      processedMeanwhile.add(page);
      // Without an open book there is nothing to show: opening it loads the new result.
      if (book) replace(page, { description: Promise.resolve(description), image: null });
    } catch (error) {
      console.error(error);
      jobs.set(page, { error: describeError(error) });
    }
    showControls();
  }

  processButton.addEventListener("click", () => process(pdfViewer.currentPageNumber));

  // ------------------------------------------------------------------------------------------

  async function open(bookId, pdfDocument) {
    const current = ++generation;
    let processed = [];
    processedMeanwhile.clear();
    try {
      processed = (await getJson(`/api/books/${bookId}/processed-pages`)).pages;
    } catch (error) {
      // The scan can still be read.
      console.error(error);
      if (current === generation) onError("The processed pages could not be loaded.");
    }
    if (current !== generation) return;
    const pages = new Set([...processed, ...processedMeanwhile]);
    book = {
      id: bookId,
      pages: new Map([...pages].map((page) => [page, { description: null, image: null }])),
    };
    serveFrom(pdfDocument, book);
  }

  function close() {
    generation++;
    book = null;
    showControls();
  }

  return { open, close };
}
