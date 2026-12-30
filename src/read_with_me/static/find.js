// The in-book find bar: searches the open book's text with pdf.js's find controller,
// which highlights the matches in the text layer and scrolls to the selected one.

import { FindState } from "./vendor/pdfjs/pdf_viewer.mjs";

/** "3 of 12", "No matches", or nothing while there is no query or no search was made. */
function countLabel(query, { current, total }, state) {
  if (!query || state === null) return "";
  if (total > 0) return current > 0 ? `${current} of ${total}` : `${total} matches`;
  return state === FindState.PENDING ? "Searching…" : "No matches";
}

/** A 16px stroked-icon button; label is its accessible name and tooltip. */
export function iconButton(label, path) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "icon-button";
  button.setAttribute("aria-label", label);
  button.title = label;
  button.innerHTML =
    `<svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">` +
    `<path d="${path}" fill="none" stroke="currentColor" stroke-width="1.5"/></svg>`;
  return button;
}

/**
 * Builds the find bar into stage, over the pages, driving pdf.js through eventBus.
 * Returns { open(), close(), reset(), forgetMatches(), isOpen }: open() shows the bar and
 * focuses its input; close() hides it and clears the highlights; reset() also forgets the
 * query, forgetMatches() only what was found.
 */
export function createFindBar(stage, eventBus) {
  const bar = document.createElement("div");
  bar.className = "find-bar";
  bar.setAttribute("role", "search");
  bar.hidden = true;
  const input = document.createElement("input");
  input.type = "search";
  input.className = "find-input";
  input.placeholder = "Find in book";
  input.setAttribute("aria-label", "Find in book");
  const count = document.createElement("span");
  count.className = "find-count";
  count.setAttribute("aria-live", "polite");
  const previous = iconButton("Previous match (Shift+Enter)", "M4 10l4-4 4 4");
  const next = iconButton("Next match (Enter)", "M4 6l4 4 4-4");
  const closeButton = iconButton("Close (Esc)", "M4 4l8 8M12 4l-8 8");
  bar.append(input, count, previous, next, closeButton);
  stage.append(bar);

  let state; // of the last search; null if its result no longer holds
  let matches;

  /** Forgets the matches until pdf.js reports new ones. */
  function clearMatches(nextState) {
    state = nextState;
    matches = { current: 0, total: 0 };
  }
  clearMatches(FindState.FOUND);

  function render() {
    count.textContent = countLabel(input.value, matches, state);
    input.classList.toggle("not-found", count.textContent === "No matches");
    previous.disabled = next.disabled = matches.total === 0 && state !== null;
  }

  // type: "" for a new query (pdf.js waits for typing to settle), "again" to step to
  // the next or previous match, "highlightallchange" to redraw highlights in place.
  function find(type, findPrevious = false) {
    eventBus.dispatch("find", {
      source: bar,
      type,
      query: input.value,
      caseSensitive: false,
      entireWord: false,
      highlightAll: true,
      findPrevious,
      matchDiacritics: false,
    });
  }

  eventBus.on("updatefindcontrolstate", (event) => {
    if (bar.hidden) return; // closing also reports a state; keep the last count
    state = event.state;
    matches = event.matchesCount;
    render();
  });
  eventBus.on("updatefindmatchescount", (event) => {
    if (bar.hidden) return;
    matches = event.matchesCount;
    render();
  });

  input.addEventListener("input", () => {
    clearMatches(FindState.PENDING);
    render();
    find("");
  });
  input.addEventListener("keydown", (event) => {
    if (event.key !== "Enter") return;
    event.preventDefault();
    if (input.value) find("again", event.shiftKey);
  });
  previous.addEventListener("click", () => find("again", true));
  next.addEventListener("click", () => find("again", false));
  closeButton.addEventListener("click", () => close());

  function open() {
    const wasOpen = !bar.hidden;
    bar.hidden = false;
    input.focus();
    input.select();
    // Reopened with the last query: show its highlights again without moving.
    if (!wasOpen && input.value) find("highlightallchange");
  }

  function close() {
    if (bar.hidden) return;
    bar.hidden = true;
    eventBus.dispatch("findbarclose", { source: bar });
  }

  /** Forgets the query, e.g. when another book opens. */
  function reset() {
    close();
    input.value = "";
    clearMatches(FindState.FOUND);
    render();
  }

  /** After the book's text changed: the query stays, and the next step searches again. */
  function forgetMatches() {
    clearMatches(null);
    render();
  }

  return {
    open,
    close,
    reset,
    forgetMatches,
    get isOpen() {
      return !bar.hidden;
    },
  };
}
