// The phone: whether this is one, and its layout. One thing at a time: the book fills the
// screen, the library covers it, and the chat is a sheet over it. The styles are in phone.css.

/**
 * Whether this device is a phone: touch input and a small screen side, so a phone held
 * sideways counts and a narrow desktop window doesn't. Decided once, before the first
 * paint, by the inline script in index.html; CSS sees it as html.phone.
 */
export const isPhone = document.documentElement.classList.contains("phone");

// What opens appears under the finger: a tap this soon is the second of a double tap, not meant
// for it.
export const DOUBLE_TAP_MS = 400;

// Less of the screen than this missing is a toolbar moving, not the keyboard (CSS px).
const MIN_KEYBOARD_HEIGHT = 120;

/**
 * Tells phone.css which part of the screen is visible, as --visible-top and --visible-height,
 * and whether the keyboard is open (html.keyboard). Safari lays the page out as if the
 * keyboard weren't there, and dvh ignores it; only the visual viewport knows.
 */
function trackVisibleArea() {
  const root = document.documentElement;
  const viewport = window.visualViewport;
  function update() {
    // Undo any zoom of the whole page (an accessibility setting can force one).
    const height = viewport.height * viewport.scale;
    const top = viewport.scale > 1.01 ? 0 : viewport.offsetTop;
    root.style.setProperty("--visible-top", `${top}px`);
    root.style.setProperty("--visible-height", `${height}px`);
    root.classList.toggle("keyboard", root.clientHeight - height > MIN_KEYBOARD_HEIGHT);
  }
  viewport.addEventListener("resize", update);
  viewport.addEventListener("scroll", update);
  update();
}

/** Deselects any selected text. */
export function clearSelection() {
  const selection = document.getSelection();
  if (selection && !selection.isCollapsed) selection.removeAllRanges();
}

/** Pinching zooms the book (see pinch.js), never the interface. */
function preventInterfaceZoom() {
  // Safari's own gesture events; touch-action in phone.css covers the rest.
  for (const type of ["gesturestart", "gesturechange"]) {
    document.addEventListener(type, (event) => event.preventDefault(), { passive: false });
  }
}

/** Keeps the last lines of a scroller in view when its height changes, as for the keyboard. */
function keepBottomInView(scroller) {
  let height = 0;
  new ResizeObserver(() => {
    const before = height;
    height = scroller.clientHeight;
    if (before && height) scroller.scrollTop += before - height;
  }).observe(scroller);
}

/**
 * The phone's counterpart of createLayout() in layout.js, with the same interface:
 * show("library" | "chat") opens one over the book, showBook() closes whichever is open.
 * Neither moves the book or touches a reply in progress. Here also revealActiveTab(), which
 * scrolls the chat tabs to the active one.
 */
export function createPhoneLayout({ shell, library, chat }) {
  const panes = { library, chat };
  const viewer = document.getElementById("viewer");
  let shown = null; // "library", "chat" or null for the book
  let chatOpenedAt = -Infinity;

  const backdrop = document.createElement("div");
  backdrop.className = "sheet-backdrop";
  shell.append(backdrop);

  function show(name) {
    if (shown && shown !== name && panes[shown].pane.contains(document.activeElement)) {
      document.activeElement.blur();
    }
    if (shown !== name) clearSelection(); // it is about to be covered
    if (name === "chat" && shown !== "chat") chatOpenedAt = performance.now();
    shown = name;
    for (const [key, { pane, button }] of Object.entries(panes)) {
      const open = key === shown;
      pane.classList.toggle("open", open);
      pane.inert = !open;
      button.setAttribute("aria-expanded", String(open));
    }
    backdrop.classList.toggle("open", shown === "chat");
    viewer.inert = shown !== null;
    if (shown === "chat") revealActiveTab();
  }
  const showBook = () => show(null);

  /** Scrolls the tab bar alone: scrollIntoView() would also move what is around it. */
  function revealActiveTab() {
    const tabs = document.getElementById("chat-tabs");
    const active = tabs.querySelector(".chat-tab.active");
    if (!active) return;
    const bounds = tabs.getBoundingClientRect();
    const tab = active.getBoundingClientRect();
    if (tab.left < bounds.left || tab.right > bounds.right) tabs.scrollLeft += tab.left - bounds.left;
  }

  for (const [name, { button }] of Object.entries(panes)) {
    button.addEventListener("click", () => show(name));
  }
  backdrop.addEventListener("click", showBook);
  const ignoreSecondTap = (event) => {
    if (performance.now() - chatOpenedAt >= DOUBLE_TAP_MS) return;
    event.stopPropagation();
    event.preventDefault();
  };
  for (const part of [backdrop, chat.pane]) part.addEventListener("click", ignoreSecondTap, true);
  for (const button of document.querySelectorAll(".pane-close")) {
    button.addEventListener("click", showBook);
  }

  // The bookmark button sits in the bar instead of over the page's corner.
  document.querySelector(".viewer-controls").append(document.getElementById("bookmark-control"));
  // A failed bookmark must be seen over the book too, not only in the library.
  const bookmarkError = document.getElementById("bookmarks-error");
  bookmarkError.classList.add("toast");
  bookmarkError.addEventListener("click", () => {
    bookmarkError.hidden = true;
  });
  document.body.append(bookmarkError);

  for (const scroller of document.querySelectorAll(".messages-scroller")) keepBottomInView(scroller);
  trackVisibleArea();
  preventInterfaceZoom();
  showBook();
  return { show, showBook, revealActiveTab };
}
