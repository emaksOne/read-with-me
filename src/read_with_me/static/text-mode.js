// Text mode: the book's pages as text that wraps to the phone's screen, with pictures for
// what isn't text. One of the views in book-view.js, which also describes what a view is.
// The Mac converts the pages (text_mode_api.py); page-window.js keeps the few near the
// screen and the reader's place, text-blocks.js turns a page into elements,
// text-highlights.js colours what is highlighted, and picture-view.js shows a picture on the
// whole screen.

import { createAddPicture } from "./add-picture.js";
import { errorMessage } from "./api.js";
import { dataArrived, failure, gotNoAnswer, lost, onReturn } from "./connection.js";
import { createPageWindow } from "./page-window.js";
import { createTextModeSource } from "./passage.js";
import { clearSelection } from "./phone.js";
import { createPictureView } from "./picture-view.js";
import { store, stored } from "./stored.js";
import { buildBlocks, pageText } from "./text-blocks.js";
import { createTextHighlights } from "./text-highlights.js";

const TEXT_SIZES = [14, 15, 16, 17, 18, 19, 20, 21, 22, 24, 26, 28, 30]; // px
const DEFAULT_TEXT_SIZE = 19;
const TEXT_SIZE_KEY = "read-with-me.text-size";
const placeKey = (bookId) => `read-with-me.text-place.${bookId}`;

// Few enough to leave connections for pictures, chats and the heartbeat.
const MAX_LOADING = 3;
// While the reader scrolls fast, pages flying past aren't worth asking for.
const LOAD_DELAY_MS = 80;
// Converted pages kept in memory, so that scrolling back needs no Mac.
const MAX_KEPT_PAGES = 40;

/** The place the reader left in this book, if the book is being opened at that page. */
function rememberedPlace(bookId, page) {
  try {
    const place = JSON.parse(stored(placeKey(bookId)));
    return place?.current === page && Number.isInteger(place.page) ? place : null;
  } catch {
    return null;
  }
}

/** The smaller and larger buttons, in a panel under their button in the bar. */
function createTextSize({ button, panel, onChange }) {
  const value = panel.querySelector("output");
  const steps = [...panel.querySelectorAll("button")];
  const remembered = Number(stored(TEXT_SIZE_KEY));
  let size = TEXT_SIZES.includes(remembered) ? remembered : DEFAULT_TEXT_SIZE;

  function update() {
    value.textContent = String(size);
    for (const step of steps) {
      step.disabled = !TEXT_SIZES[TEXT_SIZES.indexOf(size) + Number(step.dataset.step)];
    }
  }

  function toggle(open) {
    panel.hidden = !open;
    button.setAttribute("aria-expanded", String(open));
  }

  for (const step of steps) {
    step.addEventListener("click", () => {
      size = TEXT_SIZES[TEXT_SIZES.indexOf(size) + Number(step.dataset.step)] ?? size;
      store(TEXT_SIZE_KEY, size);
      update();
      onChange(size);
    });
  }
  button.addEventListener("click", () => toggle(panel.hidden));
  document.addEventListener("pointerdown", (event) => {
    if (!panel.contains(event.target) && !button.contains(event.target)) toggle(false);
  });
  update();
  return {
    get size() {
      return size;
    },
    close: () => toggle(false),
  };
}

/**
 * Wires text mode to its DOM. onShowOriginal() runs when the reader asks for the original of a
 * page that has no text; onNoText() if the whole book turns out to have none.
 * onAddPicture(picture, signal) and onPictureAdded() are for the picture on the whole screen
 * (see createAddPicture).
 */
export function createTextView({
  container, sizeButton, sizePanel, onPageChange, onError, onShowOriginal, onNoText,
  onAddPicture, onPictureAdded,
}) {
  let book = null;
  let loadTimer = 0;
  const loading = new Map(); // page → { request: AbortController, since }
  const converted = new Map(); // page → its JSON, used last comes last
  const failed = new Set(); // pages that wait for the Mac's return or a tap on Try again

  const pictureView = createPictureView({ onOpen: () => addPicture.update() });
  const addPicture = createAddPicture({
    view: pictureView, onAdd: onAddPicture, onAdded: onPictureAdded,
  });
  const highlights = createTextHighlights({
    onChange(page) {
      const open = pictureView.picture;
      if (open?.page === page) pictureView.mark(highlights.marksOn(page, open.id));
    },
  });
  const textSize = createTextSize({
    button: sizeButton,
    panel: sizePanel,
    onChange: (size) => pages.reflow(() => applySize(size)),
  });
  const applySize = (size) => container.style.setProperty("--text-size", `${size}px`);
  applySize(textSize.size);

  const pages = createPageWindow({
    scroller: container,
    createPage,
    onPageChange,
    onWindowChange() {
      for (const [page, { request }] of loading) if (!pages.has(page)) request.abort();
      for (const page of failed) if (!pages.has(page)) failed.delete(page);
      // What is in memory goes in at once; the rest is asked for.
      for (const page of pages.unfilled()) if (converted.has(page)) fill(page);
      loadSoon();
    },
    onRest(place) {
      if (!book) return;
      store(placeKey(book.id), JSON.stringify(place));
      // The Mac may have changed them since the page was built.
      highlights.refreshVisible();
    },
  });

  // Pages -----------------------------------------------------------------

  function createPage(page) {
    const element = document.createElement("section");
    element.className = "text-page";
    element.setAttribute("aria-label", `Page ${page}`);
    const marker = document.createElement("div");
    marker.className = "page-marker";
    marker.textContent = `Page ${page}`;
    const note = document.createElement("p");
    note.className = "page-note loading";
    note.textContent = "Loading…";
    element.append(marker, note);
    return element;
  }

  function fill(page) {
    const content = converted.get(page);
    converted.delete(page);
    converted.set(page, content); // now the one used last
    pages.fill(page, (element) => {
      const { blocks, items } = buildBlocks(content, {
        pictureUrl: (id) => pictureUrl(content, id, "screen"),
        onOpenPicture: (picture) => openPicture(content, picture),
      });
      element.querySelector(".page-note").remove();
      if (blocks.length) element.append(...blocks);
      else element.append(createNote("Nothing on this page."));
      for (const image of element.querySelectorAll("img")) {
        image.addEventListener("load", dataArrived);
        image.addEventListener("error", () => {
          image.dataset.failed = "";
          lost();
        });
      }
      highlights.show(book.id, { page, element, items, version: content.version });
      return items;
    });
  }

  function createNote(text, action) {
    const note = document.createElement("div");
    note.className = "page-note";
    note.append(text);
    if (action) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "button";
      button.textContent = action.label;
      button.addEventListener("click", action.run);
      note.append(button);
    }
    return note;
  }

  const pageUrl = (page) => `/api/books/${book.id}/text-mode/pages/${page}`;
  const pictureUrl = ({ page, version }, id, size) =>
    `${pageUrl(page)}/pictures/${id}?v=${version}&size=${size}`;

  function openPicture(content, picture) {
    clearSelection();
    pictureView.open({
      ...picture,
      bookId: book.id,
      page: content.page,
      screenUrl: pictureUrl(content, picture.id, "screen"),
      zoomUrl: pictureUrl(content, picture.id, "zoom"),
      chatUrl: pictureUrl(content, picture.id, "chat"),
    });
    pictureView.mark(highlights.marksOn(content.page, picture.id));
  }

  // Loading ---------------------------------------------------------------

  function loadSoon() {
    clearTimeout(loadTimer);
    loadTimer = setTimeout(loadNext, LOAD_DELAY_MS);
  }

  function loadNext() {
    if (!book) return;
    for (const page of pages.unfilled()) {
      if (loading.size >= MAX_LOADING) return;
      if (!loading.has(page) && !failed.has(page)) load(page);
    }
  }

  /** Gets a page's JSON; throws { status, message } for an answer that isn't one. */
  async function fetchPage(page, signal) {
    const response = await fetch(pageUrl(page), { signal });
    if (!response.ok) {
      throw Object.assign(new Error(await errorMessage(response)), { status: response.status });
    }
    const content = await response.json();
    dataArrived();
    return content;
  }

  async function load(page) {
    const forBook = book;
    const request = new AbortController();
    loading.set(page, { request, since: performance.now() });
    let error = null;
    try {
      const content = await fetchPage(page, request.signal);
      if (book !== forBook) return;
      keep(page, content);
    } catch (reason) {
      error = reason;
    }
    if (loading.get(page)?.request === request) loading.delete(page);
    if (book !== forBook) return;
    if (!request.signal.aborted) {
      if (error) fail(page, error);
      else if (pages.has(page)) fill(page);
    }
    loadNext();
  }

  function keep(page, content) {
    converted.set(page, content);
    for (const old of converted.keys()) {
      if (converted.size <= MAX_KEPT_PAGES) break;
      converted.delete(old);
    }
  }

  function fail(page, error) {
    if (error.status === 409) {
      onNoText();
      return;
    }
    failed.add(page);
    const noAnswer = gotNoAnswer(error);
    if (!noAnswer && error.status !== 403) console.error(error);
    const original = error.status === 503;
    const reason = failure(error);
    const message = noAnswer ? `This page could not be loaded: ${reason}` : reason;
    showNote(page, createNote(message, original
      ? { label: "Show original", run: () => {
        pages.goTo({ page });
        onShowOriginal();
      } }
      : { label: "Try again", run: () => retry(page) }));
  }

  /** Puts a note in place of the page's text. The page keeps its height. */
  function showNote(page, note) {
    pages.elementOf(page)?.querySelector(".page-note")?.replaceWith(note);
  }

  function retry(page) {
    failed.delete(page);
    const note = createNote("Loading…");
    note.classList.add("loading");
    showNote(page, note);
    loadSoon();
  }

  // The Mac is back. What may be lost is asked for again, or it could keep new pages waiting
  // for ever; the Mac converts a page once however often it is asked. What failed is due too.
  onReturn(({ lostBefore }) => {
    if (!book) return;
    for (const [page, { request, since }] of loading) {
      if (since >= lostBefore) continue;
      request.abort();
      loading.delete(page);
    }
    const imagesToo = lostBefore > -Infinity;
    for (const page of [...failed]) retry(page);
    for (const image of container.querySelectorAll("img")) {
      if (!("failed" in image.dataset) && !(imagesToo && !image.complete)) continue;
      delete image.dataset.failed;
      const url = image.src;
      image.src = "";
      image.src = url;
    }
    loadSoon();
  });

  // The view --------------------------------------------------------------

  function close() {
    book = null;
    clearTimeout(loadTimer);
    for (const { request } of loading.values()) request.abort();
    loading.clear();
    converted.clear();
    failed.clear();
    highlights.clear();
    pictureView.close();
    textSize.close();
    sizeButton.hidden = true;
    pages.close();
  }

  async function pageContext() {
    const page = pages.currentPage;
    if (page === null) return null;
    let text = "";
    try {
      text = pageText(converted.get(page) ?? (await fetchPage(page)));
    } catch (error) {
      // The question still goes out, just without the page's text.
      console.error(error);
    }
    return { page, text };
  }

  return {
    element: container,
    passages: createTextModeSource(container),
    async open(opened, { page }) {
      close();
      onError(null);
      book = opened;
      sizeButton.hidden = false;
      const at = Math.min(Math.max(page, 1), book.page_count);
      const place = rememberedPlace(book.id, at);
      pages.open(book.page_count, place && place.page <= book.page_count ? place : { page: at });
    },
    close,
    goToPage(page) {
      if (book && page >= 1 && page <= book.page_count) pages.goTo({ page });
    },
    pageContext,
    setTheme() {}, // the styles do it
    get currentPage() {
      return pages.currentPage;
    },
    get pageCount() {
      return book?.page_count ?? 0;
    },
    get place() {
      return book && { page: pages.currentPage };
    },
    damaged: false, // every page repairs itself
  };
}
