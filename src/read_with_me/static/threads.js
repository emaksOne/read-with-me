// Quick question threads of the active chat: the "Threads" dropdown below the chat tabs
// (main, then each thread, newest first) and the popup a thread is shown in, floating
// over the chat. The popup closes on ✕ or Esc, never on a click outside, and closing it
// does not stop a reply. A new thread is a draft in the popup until its first message.

import { errorMessage } from "./api.js";
import { confirmWith } from "./confirm.js";
import { clearOnReturn, failure, lost, onReturn } from "./connection.js";
import { clearSelection, isPhone } from "./phone.js";

const MAIN = "main";

/**
 * Wires the dropdown and the popup to their DOM; conversation is the popup's
 * conversation (see conversation.js). Returns { setChat(chatId | null), openDraft(quote),
 * started(thread), ids }.
 */
export function createThreads(elements) {
  const {
    bar, menuButton, currentLabel, menu, errorBox, popup, popupTitle, closeButton,
    conversation, deleteDialog, deleteDialogThread,
  } = elements;

  let parentId = null;
  let threads = [];
  // The thread shown in the popup, "draft" for a new one, or null while it is closed.
  let shown = null;
  // Bumped by setChat(), so a list that arrives for a chat no longer active is dropped.
  let generation = 0;

  function showError(message) {
    errorBox.textContent = message;
    errorBox.hidden = !message;
  }

  const threadOf = (id) => threads.find((t) => t.id === id) ?? null;

  function render() {
    bar.hidden = threads.length === 0;
    const current = typeof shown === "number" ? threadOf(shown) : null;
    currentLabel.textContent = current?.title ?? MAIN;
    currentLabel.title = current?.title ?? "";
    menu.replaceChildren(menuEntry(null), ...threads.map(menuEntry));
  }

  function menuEntry(thread) {
    const item = document.createElement("li");
    item.className = "thread-menu-entry";
    const isCurrent = thread ? shown === thread.id : typeof shown !== "number";
    item.classList.toggle("current", isCurrent);
    const pick = document.createElement("button");
    pick.type = "button";
    pick.className = "thread-menu-pick";
    pick.setAttribute("role", "menuitem");
    if (isCurrent) pick.setAttribute("aria-current", "true");
    pick.textContent = thread?.title ?? MAIN;
    pick.title = thread?.title ?? "The chat itself";
    pick.addEventListener("click", () => {
      closeMenu();
      if (thread) openThread(thread.id);
      else close();
    });
    item.append(pick);
    if (thread) {
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "thread-menu-delete";
      remove.textContent = "✕";
      remove.title = "Delete thread";
      remove.setAttribute("aria-label", `Delete “${thread.title}”`);
      remove.addEventListener("click", () => deleteThread(thread));
      item.append(remove);
    }
    return item;
  }

  function openMenu() {
    menu.hidden = false;
    menuButton.setAttribute("aria-expanded", "true");
  }

  function closeMenu() {
    menu.hidden = true;
    menuButton.setAttribute("aria-expanded", "false");
  }

  function showPopup(title) {
    // On a phone the thread covers the chat, and with it any text selected there.
    if (isPhone && popup.hidden) clearSelection();
    popupTitle.textContent = title;
    popupTitle.title = title;
    popup.hidden = false;
  }

  function openThread(id) {
    const thread = threadOf(id);
    if (!thread) return;
    shown = id;
    showPopup(thread.title);
    conversation.show(id);
    render();
  }

  /** A new thread about the quoted passage: nothing is kept until it is sent. */
  function openDraft(quote) {
    if (parentId === null) return;
    shown = "draft";
    showPopup("Quick question");
    conversation.startDraft(parentId, quote);
    render();
  }

  /** Closes the popup; a draft is dropped, a reply in progress goes on. */
  function close() {
    if (shown === null) return;
    shown = null;
    popup.hidden = true;
    conversation.show(null);
    render();
  }

  /** The draft's first message was accepted: thread is new, as listed. */
  function started(thread) {
    if (thread.parent_chat_id !== parentId) return;
    if (!threadOf(thread.id)) threads.unshift(thread);
    if (shown === "draft") {
      shown = thread.id;
      showPopup(thread.title);
    }
    render();
  }

  async function load() {
    const token = generation;
    const id = parentId;
    if (id === null) return;
    let fresh;
    try {
      const response = await fetch(`/api/chats/${id}/threads`);
      if (!response.ok) throw new Error(await errorMessage(response));
      fresh = await response.json();
    } catch {
      lost();
      return; // the threads stay as they were; not worth interrupting the reader for
    }
    if (token !== generation) return;
    threads = fresh;
    // The thread shown was deleted elsewhere.
    if (typeof shown === "number" && !threadOf(shown)) close();
    render();
  }

  /** Shows the threads of the chat now active (none: null); the popup closes. */
  function setChat(id) {
    if (id === parentId) return;
    generation += 1;
    close();
    closeMenu();
    showError("");
    parentId = id;
    threads = [];
    render();
    load();
  }

  async function deleteThread(thread) {
    closeMenu();
    deleteDialogThread.textContent = thread.title;
    if (!(await confirmWith(deleteDialog))) return;
    showError("");
    try {
      const response = await fetch(`/api/chats/${thread.id}`, { method: "DELETE" });
      // 404: already gone, which is what the reader wanted.
      if (!response.ok && response.status !== 404) throw new Error(await errorMessage(response));
    } catch (error) {
      showError(`Could not delete “${thread.title}”: ${failure(error)}`);
      return;
    }
    if (shown === thread.id) close();
    threads = threads.filter((t) => t.id !== thread.id);
    render();
  }

  menuButton.addEventListener("click", () => {
    if (menu.hidden) openMenu();
    else closeMenu();
  });
  document.addEventListener("mousedown", (event) => {
    if (!menu.hidden && !bar.contains(event.target)) closeMenu();
  });
  closeButton.addEventListener("click", close);
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || event.defaultPrevented) return;
    if (!menu.hidden) {
      closeMenu();
      menuButton.focus();
      return;
    }
    // Esc in an open dialog (e.g. a delete confirmation) is the dialog's own.
    if (shown === null || document.querySelector("dialog[open]")) return;
    close();
  });

  clearOnReturn(errorBox);
  onReturn(load); // also finds a thread whose start was cut off

  render();
  return {
    setChat,
    openDraft,
    started,
    /** The ids of the chat's threads, as far as they are known. */
    get ids() {
      return threads.map((thread) => thread.id);
    },
  };
}
