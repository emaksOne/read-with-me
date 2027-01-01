// The button under the full-screen picture that adds it to the chat.

import { clearOnReturn, lost, onReturn, unreachable } from "./connection.js";

// A sleeping Mac doesn't refuse, it just never answers. Long enough for a page being converted.
const TIMEOUT_MS = 30_000;
// On a quick network the chat would open under the second tap of a double tap.
const MIN_ADDING_MS = 500;

const wait = (ms) => new Promise((resolve) => {
  setTimeout(resolve, ms);
});

/**
 * Puts the button into the picture view. onAdd(picture, signal) adds the picture; it resolves
 * when that is over, or rejects with an Error fit to show. onAdded() runs after the view
 * closed itself for that. If the reader closes it first, the picture is still added; nothing
 * opens over the book then, and only a failure is told, in a toast.
 *
 * Returns { update() }, to be called whenever the view opens a picture.
 */
export function createAddPicture({ view, onAdd, onAdded }) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "button";
  const errorBox = document.createElement("p");
  errorBox.className = "error";
  errorBox.setAttribute("role", "alert");
  view.actions.append(errorBox, button);
  const toast = document.createElement("p");
  toast.className = "error toast";
  toast.setAttribute("role", "alert");
  toast.hidden = true;
  toast.addEventListener("click", () => {
    toast.hidden = true;
  });
  document.body.append(toast);

  // The pictures on their way, by chatUrl, which no two pictures share.
  const adding = new Map(); // chatUrl → AbortController

  function showError(message, box = errorBox) {
    box.textContent = message;
    box.hidden = !message;
  }

  function showState() {
    const busy = adding.has(view.picture?.chatUrl);
    button.disabled = busy;
    button.textContent = busy ? "Adding…" : "Add to chat";
  }

  async function add() {
    const { picture } = view;
    if (!picture || adding.has(picture.chatUrl)) return;
    const request = new AbortController();
    adding.set(picture.chatUrl, request);
    showError("");
    showError("", toast);
    showState();
    const givenUp = new Promise((_, reject) => {
      request.signal.addEventListener("abort", () => reject(request.signal.reason));
    });
    const timer = setTimeout(() => giveUp(request), TIMEOUT_MS);
    let problem = null;
    try {
      await Promise.race([Promise.all([onAdd(picture, request.signal), wait(MIN_ADDING_MS)]), givenUp]);
    } catch (error) {
      const noAnswer = error instanceof TypeError;
      if (noAnswer || request.signal.aborted) lost();
      problem = noAnswer ? unreachable() : error.message;
    }
    clearTimeout(timer);
    adding.delete(picture.chatUrl);
    showState();
    const open = view.picture?.chatUrl === picture.chatUrl;
    if (problem) {
      showError(`Could not add the picture: ${problem}`, open ? errorBox : toast);
      return;
    }
    if (!open) return;
    view.close();
    onAdded();
  }

  function giveUp(request) {
    request.abort(new Error("the connection to your Mac was lost."));
  }

  button.addEventListener("click", add);
  clearOnReturn(errorBox);
  clearOnReturn(toast);
  onReturn(({ wasAway }) => {
    if (wasAway) for (const request of adding.values()) giveUp(request);
  });

  return {
    update() {
      showError("");
      showError("", toast); // it would cover the button
      showState();
    },
  };
}
