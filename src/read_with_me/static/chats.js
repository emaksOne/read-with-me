// The right panel's chat tabs: the open book's chats, one of them active.
// Create with "+", rename by double-clicking (or F2), delete after a confirmation,
// and pick a model per chat. The active chat is saved on the book.

import { errorMessage } from "./api.js";
import { confirmWith } from "./confirm.js";
import { clearOnReturn, lost, onReturn, unreachable } from "./connection.js";
import { isPhone } from "./phone.js";

/** fetch() that resolves to parsed JSON (null for 204) or throws an Error fit to show. */
async function request(url, options = {}) {
  let response;
  try {
    response = await fetch(url, {
      ...options,
      headers: options.body ? { "Content-Type": "application/json" } : undefined,
    });
  } catch {
    lost();
    throw new Error(unreachable());
  }
  if (!response.ok) {
    const error = new Error(await errorMessage(response));
    error.status = response.status;
    throw error;
  }
  return response.status === 204 ? null : response.json();
}

/**
 * Wires the chat tabs to their DOM. onActiveChange(chatId | null) runs whenever a
 * different chat (or none) becomes active. Returns { open(bookId), close(), refresh(),
 * ensureChat(), addChat(), activate(chatId), snapshot() }.
 */
export function createChats(elements) {
  const {
    bar, tabList, newButton, errorBox, emptyNote, panel, modelSelect, deleteDialog,
    deleteDialogChat, onActiveChange,
  } = elements;

  const NO_BOOK = emptyNote.textContent;
  const NO_CHATS = `No chats yet. ${isPhone ? "Tap" : "Click"} + to start one.`;
  const LOADING = "Loading chats…";

  let bookId = null;
  // Whether the open book's chats are loaded: until then "+" would race the load.
  let loaded = false;
  let chats = [];
  let activeId = null;
  // The chat last reported to onActiveChange; undefined until the first report.
  let reportedId;
  // Bumped on every open/close, so responses for a book no longer open are dropped.
  let generation = 0;

  function showError(message) {
    errorBox.textContent = message;
    errorBox.hidden = !message;
  }

  const activeChat = () => chats.find((chat) => chat.id === activeId) ?? null;

  /** Rebuilds the tabs, then shows the active chat. */
  function render() {
    bar.hidden = !loaded;
    tabList.replaceChildren(...chats.map(renderTab));
    showActive();
  }

  /**
   * Marks the active tab and shows its chat, updating the tabs in place: rebuilding
   * them between the two clicks of a double-click would lose the dblclick.
   */
  function showActive() {
    for (const tab of tabList.children) {
      const isActive = tab.dataset.chatId === String(activeId);
      tab.classList.toggle("active", isActive);
      const label = tab.querySelector(".chat-tab-label");
      if (!label) continue; // being renamed
      label.setAttribute("aria-selected", String(isActive));
      label.tabIndex = isActive ? 0 : -1;
    }
    const chat = activeChat();
    panel.hidden = chat === null;
    // After a failed load the error says it all: "No chats yet" would be untrue.
    emptyNote.hidden = chat !== null || (bookId !== null && !loaded && !errorBox.hidden);
    emptyNote.textContent = bookId === null ? NO_BOOK : loaded ? NO_CHATS : LOADING;
    if (chat) {
      modelSelect.value = chat.model;
      panel.setAttribute("aria-labelledby", `chat-tab-${chat.id}`);
    }
    const shownId = chat?.id ?? null;
    if (shownId !== reportedId) {
      reportedId = shownId;
      onActiveChange(shownId);
    }
  }

  function renderTab(chat) {
    const tab = document.createElement("div");
    tab.className = "chat-tab";
    tab.dataset.chatId = String(chat.id);

    const label = document.createElement("button");
    label.type = "button";
    label.className = "chat-tab-label";
    label.id = `chat-tab-${chat.id}`;
    label.setAttribute("role", "tab");
    label.setAttribute("aria-controls", panel.id);
    label.textContent = chat.title;
    label.title = isPhone ? chat.title : `${chat.title} (double-click to rename)`;
    label.addEventListener("click", () => select(chat.id));
    // Renaming is left to the Mac; phone.css hides the delete button there too.
    if (!isPhone) {
      label.addEventListener("dblclick", () => startRename(chat, tab));
      label.addEventListener("keydown", (event) => onTabKey(event, chat, tab));
    }

    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "chat-tab-delete";
    remove.textContent = "×";
    remove.title = "Delete chat";
    remove.setAttribute("aria-label", `Delete “${chat.title}”`);
    remove.addEventListener("click", () => deleteChat(chat));

    tab.append(label, remove);
    return tab;
  }

  function focusTab(chatId) {
    document.getElementById(`chat-tab-${chatId}`)?.focus();
  }

  function onTabKey(event, chat, tab) {
    if (event.key === "F2") {
      event.preventDefault();
      startRename(chat, tab);
      return;
    }
    const step = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
    if (step === undefined) return;
    event.preventDefault();
    const index = chats.findIndex((c) => c.id === chat.id);
    const next = chats[(index + step + chats.length) % chats.length];
    select(next.id);
    focusTab(next.id);
  }

  // Saves go out one at a time, so the last tab picked is the one that sticks.
  let saving = Promise.resolve();

  function saveActive(chatId) {
    const id = bookId;
    saving = saving.then(() =>
      request(`/api/books/${id}`, {
        method: "PATCH",
        body: JSON.stringify({ active_chat_id: chatId }),
      }).catch(() => {
        // Forgetting which tab was active is not worth interrupting the reader for.
      }),
    );
  }

  function select(chatId) {
    if (chatId === activeId) return;
    activeId = chatId;
    showActive();
    saveActive(chatId);
  }

  // The latest load of a book's chats, settled once it is done (or failed).
  let ready = Promise.resolve();
  // A chat being created by addChat(), which ensureChat() waits for: two quick calls
  // make only one.
  let creating = null;

  function open(id) {
    ready = load(id);
    return ready;
  }

  async function load(id) {
    const token = ++generation;
    creating = null;
    bookId = id;
    loaded = false;
    chats = [];
    activeId = null;
    showError("");
    render();
    let book;
    let bookChats;
    try {
      [book, bookChats] = await Promise.all([
        request(`/api/books/${id}`),
        request(`/api/books/${id}/chats`),
      ]);
    } catch (error) {
      if (token !== generation) return;
      showError(`Could not load the chats: ${error.message}`);
      render();
      return;
    }
    if (token !== generation) return;
    loaded = true;
    chats = bookChats;
    // The saved tab if it still exists, else the newest chat.
    const saved = chats.find((chat) => chat.id === book.active_chat_id);
    activeId = saved?.id ?? chats.at(-1)?.id ?? null;
    render();
  }

  function close() {
    generation += 1;
    creating = null;
    bookId = null;
    loaded = false;
    chats = [];
    activeId = null;
    showError("");
    render();
  }

  /** Creates a chat and makes it active. Resolves to its id, or null if that failed. */
  async function createChat({ focus = true } = {}) {
    const token = generation;
    showError("");
    newButton.disabled = true;
    let chat;
    try {
      chat = await request(`/api/books/${bookId}/chats`, { method: "POST" });
    } catch (error) {
      if (token === generation) showError(`Could not create a chat: ${error.message}`);
      return null;
    } finally {
      newButton.disabled = false;
    }
    if (token !== generation) return null;
    chats.push(chat);
    render();
    select(chat.id);
    if (focus) focusTab(chat.id);
    return chat.id;
  }

  /**
   * The active chat's id, once the book's chats are loaded and any chat being added is
   * there; if the book has none, a new chat is made active first. Resolves to null if no
   * book is open or that failed.
   */
  async function ensureChat() {
    const token = generation;
    await ready;
    await creating;
    if (token !== generation || bookId === null || !loaded) return null;
    if (activeId !== null) return activeId;
    return creating ?? addChat();
  }

  /**
   * Makes a new chat active without moving focus to its tab. Resolves to its id, or null
   * if that failed.
   */
  function addChat() {
    const added = createChat({ focus: false }).finally(() => {
      if (creating === added) creating = null;
    });
    creating = added;
    return added;
  }

  /** Makes the chat active. Returns its id, or null (and says so) if it is gone. */
  function activate(chatId) {
    if (!chats.some((chat) => chat.id === chatId)) {
      showError("That chat no longer exists.");
      return null;
    }
    select(chatId);
    return chatId;
  }

  /** The open book's chats in tab order, or null while they are not loaded. */
  function snapshot() {
    if (!loaded) return null;
    return { activeId, chats: chats.map(({ id, title }) => ({ id, title })) };
  }

  /**
   * Saves the changes and updates the chat's tab in place (rebuilding the tabs would
   * throw away a rename in progress on another tab). Throws an Error fit to show,
   * or null if the book was switched meanwhile and there is nothing to show.
   */
  async function updateChat(chat, changes) {
    const token = generation;
    let updated;
    try {
      updated = await request(`/api/chats/${chat.id}`, {
        method: "PATCH",
        body: JSON.stringify(changes),
      });
    } catch (error) {
      throw token === generation ? error : null;
    }
    if (token !== generation) return;
    const index = chats.findIndex((c) => c.id === updated.id);
    if (index === -1) return;
    chats[index] = updated;
    const tab = [...tabList.children].find((t) => t.dataset.chatId === String(updated.id));
    // A tab being renamed keeps its input; restoreLabel() rebuilds it when the rename ends.
    if (tab?.querySelector(".chat-tab-label")) tab.replaceWith(renderTab(updated));
    showActive();
  }

  /** Puts back a tab whose label is still a rename input, from the chat's current state. */
  function restoreLabel(chatId) {
    const tab = [...tabList.children].find((t) => t.dataset.chatId === String(chatId));
    const chat = chats.find((c) => c.id === chatId);
    if (!tab || !chat || tab.querySelector(".chat-tab-label")) return;
    tab.replaceWith(renderTab(chat));
    showActive();
  }

  function startRename(chat, tab) {
    const label = tab.querySelector(".chat-tab-label");
    const input = document.createElement("input");
    input.className = "chat-tab-input";
    input.value = chat.title;
    input.maxLength = 200;
    input.setAttribute("aria-label", "Chat name");
    let finished = false;

    async function finish(commit) {
      if (finished) return;
      finished = true;
      const title = input.value.trim();
      if (!commit || !title || title === chat.title) {
        restoreLabel(chat.id);
        focusTab(chat.id);
        return;
      }
      try {
        await updateChat(chat, { title });
        showError("");
      } catch (error) {
        if (!error) return;
        showError(`Could not rename the chat: ${error.message}`);
      }
      restoreLabel(chat.id);
      focusTab(chat.id);
    }

    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        finish(true);
      } else if (event.key === "Escape") {
        event.preventDefault();
        finish(false);
      }
    });
    input.addEventListener("blur", () => finish(true));
    label.replaceWith(input);
    input.focus();
    input.select();
  }

  async function deleteChat(chat) {
    deleteDialogChat.textContent = chat.title;
    if (!(await confirmWith(deleteDialog))) return;
    showError("");
    try {
      await request(`/api/chats/${chat.id}`, { method: "DELETE" });
    } catch (error) {
      // 404: already gone, which is what the reader wanted.
      if (error.status !== 404) {
        showError(`Could not delete “${chat.title}”: ${error.message}`);
        return;
      }
    }
    const index = chats.findIndex((c) => c.id === chat.id);
    if (index === -1) return; // the book was switched meanwhile
    chats.splice(index, 1);
    const wasActive = chat.id === activeId;
    if (wasActive) activeId = null;
    render();
    // The server already cleared the book's active chat; make the neighbour active instead.
    const neighbour = chats[Math.min(index, chats.length - 1)];
    if (wasActive && neighbour) select(neighbour.id);
  }

  /** Reloads the chats' titles, e.g. after the server auto-named one from its first message. */
  async function refresh() {
    const token = generation;
    if (!loaded) return;
    let fresh;
    try {
      fresh = await request(`/api/books/${bookId}/chats`);
    } catch {
      return; // a stale title is not worth interrupting the reader for
    }
    if (token !== generation) return;
    for (const chat of fresh) {
      const index = chats.findIndex((c) => c.id === chat.id);
      if (index === -1 || chats[index].title === chat.title) continue;
      chats[index] = chat;
      const tab = [...tabList.children].find((t) => t.dataset.chatId === String(chat.id));
      // A tab being renamed keeps its input; restoreLabel() rebuilds it when the rename ends.
      if (tab?.querySelector(".chat-tab-label")) tab.replaceWith(renderTab(chat));
    }
    showActive();
  }

  modelSelect.addEventListener("change", async () => {
    const chat = activeChat();
    if (!chat) return;
    try {
      await updateChat(chat, { model: modelSelect.value });
      showError("");
    } catch (error) {
      if (!error) return;
      showError(`Could not change the model: ${error.message}`);
      showActive(); // puts the dropdown back to the saved model
    }
  });

  newButton.addEventListener("click", () => createChat());

  clearOnReturn(errorBox);
  onReturn(() => {
    if (bookId !== null && !loaded) open(bookId);
  });

  render();
  return { open, close, refresh, ensureChat, addChat, activate, snapshot };
}
