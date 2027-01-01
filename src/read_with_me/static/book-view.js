// The open book: which one it is, which of its views shows it, the page the reader is on
// (saved on the Mac, followed when another device moves on) and the bar above the book.
// The rest of the app asks this module and never needs to know which view is showing.
//
// A view shows the pages of one book at a time. There are two: the original pages
// (viewer.js) and, on a phone, text mode (text-mode.js). Both are:
//   element           the scroller it shows the book in; this module hides and shows it
//   passages          the source of passages selected in it (see passage.js)
//   open(book, place) shows the book at place.page. Resolves once its pages are known, rejects
//                     if it can't be shown
//   close()           drops the book, even while it is still opening
//   currentPage       the page the reader is on, or null while the book is opening
//   pageCount         0 while the book is opening
//   goToPage(page)
//   pageContext()     resolves to { page, text } for the current page, or null while opening
//   place             where the reader is, for opening it there again; null while opening
//   damaged           whether the book has to be opened again once the Mac is back
//   setTheme(theme)
// They report with onPageChange(page, { moved }), moved being false when the book opens at the
// page, and with onError(message), null to take the message away.

import {
  clearOnReturn, gotNoAnswer, lost, noAnswerAfter, onReturn, unpaired, unreachable,
} from "./connection.js";
import { isPhone } from "./phone.js";
import { store, stored } from "./stored.js";
import { createTextView } from "./text-mode.js";

// Wait this long after the last page change before telling the backend.
const SAVE_DELAY_MS = 800;
// A request cut off without notice, as by locking the phone, would be waited for for ever.
const ANSWER_TIMEOUT_MS = 4_000;
const OPENING_TIMEOUT_MS = 10_000;
// Without input for this long, the reader may have been reading on another device. It only
// matters if the book was in fact read there meanwhile.
const AWAY_MS = 5_000;
// Who came back and has been reading for this long before the Mac answered stays there.
const SETTLED_IN_MS = 3_000;
const INPUT_EVENTS = [
  "pointerdown", "pointermove", "touchstart", "touchmove", "wheel", "keydown",
];

const loadOriginalView = () => import("./viewer.js");
// The desktop has no other view. A phone loads pdf.js when the reader asks for it.
if (!isPhone) await loadOriginalView();

/**
 * Persists the reader's current page, debounced: only the last page within SAVE_DELAY_MS is
 * sent, once ready() resolves. flush() sends a pending save right away. A save that got no
 * answer stays pending, for the next flush(). The Mac refuses a page from a device that missed
 * another one's: onRefused(bookId) runs then. settled() waits for the saves on their way.
 */
function createPageSaver({ ready, onRefused }) {
  let pending = null; // { bookId, page }
  let timer = null;
  // What the Mac has: { bookId, page, sent }. sent are the pages sent since, in order, while
  // it isn't known whether they arrived.
  let known = null;
  let sending = Promise.resolve();

  async function send(save, { keepalive = false } = {}) {
    const { bookId, page } = save;
    const before = known?.bookId === bookId ? known : null;
    const body = { last_page: page, expected_last_page: before?.sent.at(-1) ?? before?.page };
    before?.sent.push(page);
    try {
      const response = await fetch(`/api/books/${bookId}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
        keepalive,
        signal: noAnswerAfter(ANSWER_TIMEOUT_MS),
      });
      if (response.ok && before) {
        before.page = page;
        before.sent.splice(0, before.sent.indexOf(page) + 1);
      } else if (response.status === 409) onRefused(bookId);
    } catch {
      // Losing a reading position is not worth interrupting the reader for.
      lost();
      pending ??= save;
    }
  }

  function flush(options) {
    clearTimeout(timer);
    timer = null;
    if (!pending) return Promise.resolve();
    const save = pending;
    pending = null;
    const sent = send(save, options);
    sending = Promise.all([sending, sent]);
    return sent;
  }

  /** Drops a pending save for this book without sending it. */
  function discard(bookId) {
    if (pending?.bookId !== bookId) return;
    clearTimeout(timer);
    timer = null;
    pending = null;
  }

  return {
    save(bookId, page) {
      if (pending && pending.bookId !== bookId) flush();
      if (known?.bookId === bookId && known.page === page && known.sent.length === 0) {
        discard(bookId); // the reader went back to where they were
        return;
      }
      pending = { bookId, page };
      clearTimeout(timer);
      timer = setTimeout(async () => {
        await ready();
        flush();
      }, SAVE_DELAY_MS);
    },
    flush,
    discard,
    settled: () => sending,
    /** Notes the page the server reported. */
    noteSaved(bookId, page) {
      known = { bookId, page, sent: [] };
    },
    /** Whether the page the server reports can be one from here. */
    isOwn: (bookId, page) =>
      known?.bookId === bookId && (known.page === page || known.sent.includes(page)),
  };
}

const viewKey = (bookId) => `read-with-me.view.${bookId}`;

/** The view the reader chose for a book with text: "text" until they choose "original". */
const rememberedView = (bookId) =>
  stored(viewKey(bookId)) === "original" ? "original" : "text";

/**
 * Wires the open book to its DOM. original and text are the elements and callbacks of the two
 * views; onPageChange(page) runs when the current page is known or changes.
 * Returns { passages, open(bookId), close(), setTheme(theme), pageContext(), goToPage(page),
 * currentPage, captureRegion(), cancelCapture(), capturing }; see the views for what they do.
 */
export function createBookView(elements) {
  const {
    toolbar, title, emptyNote, errorBox, pageInput, pageCount, viewSwitch, original, text,
    onPageChange,
  } = elements;

  const saver = createPageSaver({
    ready: () => following,
    onRefused(bookId) {
      if (bookId === openBookId) followOtherDevice();
    },
  });
  const views = {}; // by name, each made when it is first needed
  let view = null; // the one showing
  let openBookId = null;
  let failedBookId = null; // a book that didn't open, for trying again
  // Where the book was asked to open, if not at the page the Mac remembers.
  let requestedPlace = null;
  // Each opening bumps this; one that finds it changed was superseded by a newer one.
  let generation = 0;

  function showError(message) {
    errorBox.textContent = message ?? "";
    errorBox.hidden = !message;
  }

  const callbacks = {
    onError: showError,
    onPageChange(page, { moved }) {
      pageInput.value = String(page);
      onPageChange(page);
      if (moved && openBookId !== null) saver.save(openBookId, page);
    },
  };

  const makers = {
    async original() {
      const { createOriginalView } = await loadOriginalView();
      return createOriginalView({ ...original, ...callbacks });
    },
    async text() {
      return createTextView({
        ...text,
        ...callbacks,
        onShowOriginal: () => switchTo("original"),
        onNoText: () => load(openBookId, { view: "original", place: view.place }),
      });
    },
  };

  function getView(name) {
    views[name] ??= makers[name]().catch((error) => {
      delete views[name]; // not loaded: the next opening tries again
      throw error;
    });
    return views[name];
  }

  function showView(next) {
    if (view && view !== next) {
      view.close();
      view.element.hidden = true;
    }
    view = next;
    if (view) view.element.hidden = false;
  }

  if (!isPhone) {
    getView("original").then((only) => {
      view = only;
    });
  }

  /** What the switch offers, the view not showing now, or null to take it away. */
  function offerView(name) {
    viewSwitch.hidden = name === null;
    viewSwitch.textContent = name === "original" ? "Original" : "Text";
    viewSwitch.dataset.view = name ?? "";
    viewSwitch.setAttribute("aria-label", `Show the book as ${name === "original" ? "original pages" : "text"}`);
  }

  /** Shows the other view at the same page, and from now on for this book. */
  function switchTo(name) {
    const bookId = openBookId ?? failedBookId;
    if (bookId === null) return;
    store(viewKey(bookId), name);
    offerView(name === "original" ? "text" : "original"); // also if the Mac doesn't answer now
    const page = view?.currentPage;
    load(bookId, { place: page ? { page } : requestedPlace });
  }
  viewSwitch.addEventListener("click", () => switchTo(viewSwitch.dataset.view));

  function goToTypedPage() {
    const page = Number.parseInt(pageInput.value, 10);
    if (view && Number.isInteger(page) && page >= 1 && page <= view.pageCount) choosePage(page);
    pageInput.value = String(view?.currentPage ?? ""); // undo anything that isn't a page
  }
  pageInput.addEventListener("change", goToTypedPage);
  pageInput.addEventListener("keydown", (event) => {
    if (event.key !== "Enter") return;
    goToTypedPage();
    if (isPhone) pageInput.blur(); // puts the keyboard away
  });
  // No mouse to clear the field with.
  if (isPhone) pageInput.addEventListener("focus", () => pageInput.select());

  // Closing the tab or the app must not lose the last page.
  window.addEventListener("pagehide", () => saver.flush({ keepalive: true }));

  // Reading on two devices ---------------------------------------------------
  // The book may have been read on another device while this page stayed open. When the reader
  // comes back here, it goes to the page last read there. Who is reading here isn't moved.

  let lastInput = performance.now();
  // Set when the reader came back, until the Mac has said where the book is: { page, at }.
  let cameBack = null;
  // The newest look at the Mac's page; no page is saved before it is over.
  let following = Promise.resolve();
  let looks = 0;

  function comeBack() {
    if (openBookId === null || !view?.currentPage) return; // an opening book is up to date
    cameBack = { page: view.currentPage, at: performance.now() };
    followOtherDevice();
  }

  /** The reader chose a page here, which settles where they are. */
  function choosePage(page) {
    cameBack = null;
    lastInput = performance.now();
    view?.goToPage(page);
  }

  function followOtherDevice() {
    following = look();
    return following;
  }

  async function look() {
    const bookId = openBookId;
    const current = generation;
    const mine = ++looks;
    if (bookId === null || !view?.currentPage || document.hidden) return;
    await saver.settled();
    const book = await fetchBook(bookId, ANSWER_TIMEOUT_MS).catch(() => null);
    if (mine !== looks || current !== generation || !view.currentPage) return;
    if (!book) {
      lost();
      return;
    }
    const now = performance.now();
    const page = view.currentPage;
    const isReadingHere = cameBack
      ? page !== cameBack.page && now - cameBack.at > SETTLED_IN_MS
      : now - lastInput < AWAY_MS;
    const readElsewhere = !saver.isOwn(bookId, book.last_page);
    cameBack = null;
    saver.noteSaved(bookId, book.last_page);
    if (book.last_page === page || (readElsewhere && !isReadingHere)) {
      saver.discard(bookId); // it is older than the Mac's
      if (book.last_page !== page) view.goToPage(book.last_page);
    } else saver.save(bookId, page); // the last one did not get through, or is newer
  }

  for (const type of INPUT_EVENTS) {
    window.addEventListener(type, () => {
      const isBack = performance.now() - lastInput > AWAY_MS;
      lastInput = performance.now();
      if (isBack) comeBack();
    }, { capture: true, passive: true });
  }
  window.addEventListener("focus", comeBack);
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) saver.flush({ keepalive: true });
    else comeBack();
  });

  async function fetchBook(bookId, timeout) {
    const response = await fetch(`/api/books/${bookId}`, { signal: noAnswerAfter(timeout) });
    if (!response.ok) {
      throw Object.assign(new Error(`HTTP ${response.status}`), { status: response.status });
    }
    return response.json();
  }

  /** Why the book did not open. pdf.js reports a request without an answer as unknown. */
  function openingError(error) {
    if (error.status === 403) return unpaired();
    const noAnswer = gotNoAnswer(error) || error.name === "UnknownErrorException";
    return noAnswer
      ? `This book could not be opened: ${unreachable()}`
      : "This book could not be opened. The file may be missing or damaged.";
  }

  /** Clears everything back to the empty state, e.g. after the open book was deleted. */
  function close() {
    generation++; // any opening still in flight is superseded
    if (openBookId !== null) saver.discard(openBookId); // the book is gone; nothing to save
    openBookId = null;
    failedBookId = null;
    requestedPlace = null;
    view?.close();
    if (view) view.element.hidden = true;
    showError(null);
    toolbar.hidden = true;
    emptyNote.hidden = false;
    title.textContent = "";
    title.title = "";
  }

  /** Opens the book where the reader left it. */
  function open(bookId) {
    if (bookId === openBookId) return;
    offerView(null); // until it is known whether this one has text
    load(bookId);
  }

  /** Opens the book, also if it is open already. A view named here isn't remembered. */
  async function load(bookId, { place = null, view: name = null } = {}) {
    const current = ++generation;
    openBookId = bookId;
    failedBookId = null;
    requestedPlace = place;
    view?.close(); // only one book at a time

    showError(null);
    emptyNote.hidden = true;
    toolbar.hidden = false;
    if (view) view.element.hidden = false;
    title.textContent = "";
    pageCount.textContent = "";
    pageInput.value = "";

    try {
      // Send the previous book's pending page first, so reopening it is exact.
      await saver.flush();
      const book = await fetchBook(bookId, OPENING_TIMEOUT_MS);
      if (current !== generation) return;
      saver.noteSaved(bookId, book.last_page);
      title.textContent = book.title;
      title.title = book.title;

      const hasText = isPhone && book.has_text_layer && name === null;
      const chosen = hasText ? rememberedView(bookId) : "original";
      offerView(!hasText ? null : chosen === "text" ? "original" : "text");
      const next = await getView(chosen);
      if (current !== generation) return;
      showView(next);
      await view.open(book, place ?? { page: book.last_page });
      if (current !== generation) return;
      pageInput.max = String(view.pageCount);
      pageCount.textContent = `/ ${view.pageCount}`;
    } catch (error) {
      if (current !== generation) return;
      console.error(error);
      openBookId = null; // clicking the book again retries
      failedBookId = bookId;
      view?.close();
      if (view) view.element.hidden = true;
      showError(openingError(error));
      lost();
    }
  }

  clearOnReturn(errorBox);
  onReturn(() => {
    if (failedBookId !== null) load(failedBookId, { place: requestedPlace });
    else if (openBookId !== null && view?.damaged) {
      load(openBookId, { place: view.place ?? requestedPlace });
    } else followOtherDevice(); // also saves the page, if that failed
  });

  return {
    passages: { read: () => view?.passages.read() ?? null },
    open,
    close,
    goToPage: choosePage,
    setTheme: (theme) => view?.setTheme(theme),
    pageContext: async () => view?.pageContext() ?? null,
    get currentPage() {
      return view?.currentPage ?? null;
    },
    // Screenshot mode, which only the desktop offers.
    captureRegion: () => view.captureRegion(),
    cancelCapture: () => view.cancelCapture(),
    get capturing() {
      return view.capturing;
    },
  };
}
