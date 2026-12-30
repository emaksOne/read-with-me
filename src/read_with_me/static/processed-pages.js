// Processed pages of the bundled book: the scan's text recognized and redrawn. This module
// makes pdf.js show them, and owns their controls: Process, Original / Processed, and the
// notices about pages that are being processed or failed.

import { resetTime } from "./api.js";
import { renderProcessedPage, textContentOf } from "./processed-page.js";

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

async function getJson(url, options) {
  const response = await fetch(url, options);
  if (response.ok) return response.json();
  const body = await response.json().catch(() => null);
  throw Object.assign(new Error(`HTTP ${response.status}`), {
    status: response.status,
    detail: body?.detail,
  });
}

async function loadImage(url) {
  const image = new Image();
  image.src = url;
  await image.decode();
  return image;
}

function describeError(error) {
  if (error instanceof TypeError) return "The app is not reachable.";
  const { detail } = error;
  const message = detail?.message ?? "Something went wrong. Please try again.";
  const resets = detail?.reset_at ? resetTime(detail.reset_at) : null;
  return resets ? `${message} It resets at ${resets}.` : message;
}

function createButton(label, onClick) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "button";
  button.textContent = label;
  button.addEventListener("click", onClick);
  return button;
}

/**
 * controls holds viewSwitch (buttons with the values "original" and "processed") and
 * processButton; notices go into stage. onError(message) reports a page that can't be
 * shown; onTextChange() runs when a page of the open book got another text.
 *
 * Returns { open(bookId, pdfDocument), close(), onPageDrawn(listener) }. open() makes
 * pdfDocument serve the processed pages, so await it before giving the document to pdf.js.
 *
 * onPageDrawn is for layers over a processed page, such as players on its badges.
 * listener({ description, pageView }) runs in both views each time pdf.js has drawn the
 * page: when it comes into view, after a zoom, a switch, a theme change or processing.
 * pageView.div is the page's element. pdf.js mostly removes foreign children from it
 * before drawing, but not always: add the layer again, replacing one that is still there.
 */
export function createProcessedPages({
  eventBus, pdfViewer, controls, viewSwitch, processButton, stage, onError, onTextChange,
}) {
  let book = null; // the open bundled book: { id, pages }, or null
  let generation = 0; // bumped by open() and close()
  // Pages being processed or failed: { error } by page number. There is one bundled book,
  // and its jobs go on while another book is open.
  const jobs = new Map();
  const drawnListeners = [];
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
  // they are needed (and again after a failure).

  function descriptionOf(page) {
    const { id, pages } = book;
    const entry = pages.get(page);
    entry.description ??= getJson(pageUrl(id, page)).catch((error) => {
      entry.description = null;
      console.error(error);
      onError(`The text of page ${page} could not be loaded.`);
      throw error;
    });
    return entry.description;
  }

  /** What it takes to draw the page: { description, image }. */
  async function pictureOf(page) {
    const { id, pages } = book;
    const entry = pages.get(page);
    const description = await descriptionOf(page);
    entry.image ??= loadImage(`${pageUrl(id, page)}/image?v=${description.version}`).catch(
      (error) => {
        entry.image = null;
        console.error(error);
        onError(`The processed page ${page} could not be loaded. This is the original.`);
        throw error;
      },
    );
    // Last in the map is the latest used; the images of the others are let go.
    pages.delete(page);
    pages.set(page, entry);
    const withImage = [...pages.values()].filter((other) => other.image);
    for (const old of withImage.slice(0, -IMAGES_KEPT)) old.image = null;
    return { description, image: await entry.image };
  }

  // pdf.js ----------------------------------------------------------------------------

  /** Makes a pdf.js page serve the processed text and picture while there are any. */
  function dress(pdfPage, ofBook) {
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
    const dressed = new Map(); // pdf.js returns the same page object every time
    pdfDocument.getPage = (page) => {
      if (!dressed.has(page)) {
        dressed.set(page, getPage(page).then((pdfPage) => dress(pdfPage, ofBook)));
      }
      return dressed.get(page);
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
    if (!description || book?.pages.get(pageNumber) !== entry) return;
    for (const listener of drawnListeners) listener({ description, pageView });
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
    viewSwitch.hidden = !isProcessed;
    const view = showsOriginal(page) ? "original" : "processed";
    for (const button of viewSwitch.querySelectorAll("button")) {
      button.setAttribute("aria-pressed", String(button.value === view));
    }
  }

  eventBus.on("pagesinit", showControls);
  eventBus.on("pagechanging", showControls);

  viewSwitch.addEventListener("click", (event) => {
    const view = event.target.closest("button")?.value;
    const page = pdfViewer.currentPageNumber;
    if (!view || !book?.pages.has(page)) return;
    const original = view === "original";
    if (original === showsOriginal(page)) return;
    rememberView(viewKey(page), original);
    showControls();
    redraw(page, { newText: false });
  });

  // Processing ----------------------------------------------------------------------------

  /** Waits for a page that is already being processed, from another tab or before a reload.
   * Resolves to its new description, or null if none appears. */
  async function waitForOther(bookId, page, oldVersion) {
    const deadline = Date.now() + CHECK_FOR_MS;
    while (Date.now() < deadline) {
      await new Promise((resolve) => setTimeout(resolve, CHECK_EVERY_MS));
      const { pages } = await getJson(`/api/books/${bookId}/processed-pages`);
      if (!pages.includes(page)) continue;
      const description = await getJson(pageUrl(bookId, page));
      if (description.version !== oldVersion) return description;
    }
    return null;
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
      if (description) showResult(page, description);
    } catch (error) {
      console.error(error);
      jobs.set(page, { error: describeError(error) });
    }
    showControls();
  }

  /** Without an open book there is nothing to do: opening it loads the new result. */
  function showResult(page, description) {
    if (!book) return;
    book.pages.set(page, { description: Promise.resolve(description), image: null });
    redraw(page, { newText: true });
    onTextChange();
  }

  processButton.addEventListener("click", () => process(pdfViewer.currentPageNumber));

  // ------------------------------------------------------------------------------------------

  async function open(bookId, pdfDocument) {
    const current = ++generation;
    let processed = [];
    try {
      processed = (await getJson(`/api/books/${bookId}/processed-pages`)).pages;
    } catch (error) {
      // The scan can still be read.
      console.error(error);
      if (current === generation) onError("The processed pages could not be loaded.");
    }
    if (current !== generation) return;
    book = {
      id: bookId,
      pages: new Map(processed.map((page) => [page, { description: null, image: null }])),
    };
    serveFrom(pdfDocument, book);
  }

  function close() {
    generation++;
    book = null;
    showControls();
  }

  return { open, close, onPageDrawn: (listener) => drawnListeners.push(listener) };
}
