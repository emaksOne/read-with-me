// Bookmarks: one named marker per book page, stored on the server. This module owns the
// corner control over the page area, the Rename/Delete menu (shared with the sidebar
// rows; default bookmarks, which the app creates, are shown without it) and the sidebar
// list. It follows the viewer's current page (setPage) and
// navigates with the viewer's own go-to-page (onGoToPage).

import { errorMessage } from "./api.js";
import { clearOnReturn, lost, onReturn, unreachable } from "./connection.js";

const MAX_NAME_LENGTH = 60;

/**
 * control: the corner button's host; list/emptyNote/errorBox/section: the sidebar parts.
 * Returns { setBook(bookId | null), setPage(page) }.
 */
export function createBookmarks({ control, section, list, emptyNote, errorBox, onGoToPage }) {
  let bookId = null;
  let page = null; // the viewer's current page; null until a book has laid out
  let items = [];
  let loaded = false; // whether items are the open book's
  let renamingId = null;
  let menu = null; // { element, anchor }

  function showError(message) {
    errorBox.textContent = message ?? "";
    errorBox.hidden = !message;
  }

  const byPage = (pageNumber) => items.find((item) => item.page === pageNumber);

  async function request(url, options) {
    try {
      return await fetch(url, options);
    } catch {
      showError(`Could not load or save the bookmarks: ${unreachable()}`);
      lost();
      return null;
    }
  }

  async function load() {
    const forBook = bookId;
    if (forBook === null) return;
    const response = await request(`/api/books/${forBook}/bookmarks`);
    if (forBook !== bookId) return; // switched books meanwhile
    if (!response) return;
    if (!response.ok) {
      showError(await errorMessage(response));
      return;
    }
    items = await response.json();
    loaded = true;
    if (forBook === bookId) render();
  }

  async function create(forPage) {
    showError(null);
    const forBook = bookId;
    if (forBook === null) return;
    const response = await request(`/api/books/${forBook}/bookmarks`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ page: forPage }),
    });
    if (!response || forBook !== bookId) return;
    if (response.ok) {
      items = [...items, await response.json()].sort((a, b) => a.page - b.page);
      render();
    } else if (response.status === 409) {
      await load(); // marked elsewhere meanwhile: show what is there
    } else {
      showError(await errorMessage(response));
    }
  }

  async function rename(bookmark, name) {
    showError(null);
    const response = await request(`/api/bookmarks/${bookmark.id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name }),
    });
    if (!response) return false;
    if (response.ok) {
      const updated = await response.json();
      items = items.map((item) => (item.id === updated.id ? updated : item));
      renamingId = null;
      render();
      return true;
    }
    if (response.status === 404) {
      await load(); // already gone
      renamingId = null;
      render();
    }
    showError(await errorMessage(response));
    return false;
  }

  async function remove(bookmark) {
    showError(null);
    const response = await request(`/api/bookmarks/${bookmark.id}`, { method: "DELETE" });
    if (!response) return;
    // 404: already gone, which is what the reader wanted.
    if (!response.ok && response.status !== 404) {
      showError(await errorMessage(response));
      return;
    }
    items = items.filter((item) => item.id !== bookmark.id);
    render();
  }

  function closeMenu() {
    if (!menu) return;
    menu.element.remove();
    menu.anchor.setAttribute("aria-expanded", "false");
    menu = null;
  }

  function openMenu(anchor, bookmark) {
    const alreadyOpenHere = menu?.anchor === anchor;
    closeMenu();
    if (alreadyOpenHere) return;
    const element = document.createElement("div");
    element.className = "bookmark-menu";
    element.setAttribute("role", "menu");
    const entries = [
      { text: "Rename", action: () => startRename(bookmark, anchor), danger: false },
      { text: "Delete", action: () => remove(bookmark), danger: true },
    ];
    for (const { text, action, danger } of entries) {
      const entry = document.createElement("button");
      entry.type = "button";
      entry.className = danger ? "bookmark-menu-item danger" : "bookmark-menu-item";
      entry.setAttribute("role", "menuitem");
      entry.textContent = text;
      entry.addEventListener("click", () => {
        closeMenu();
        action();
      });
      element.append(entry);
    }
    document.body.append(element);
    const rect = anchor.getBoundingClientRect();
    // A row near the bottom of a small screen: the menu moves up to stay on it.
    element.style.top = `${Math.min(rect.bottom + 4, window.innerHeight - element.offsetHeight - 8)}px`;
    element.style.left = `${Math.max(8, Math.min(rect.left, window.innerWidth - element.offsetWidth - 8))}px`;
    anchor.setAttribute("aria-expanded", "true");
    menu = { element, anchor };
    element.querySelector("button").focus();
  }

  document.addEventListener("pointerdown", (event) => {
    if (menu && !menu.element.contains(event.target) && !menu.anchor.contains(event.target)) {
      closeMenu();
    }
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && menu) {
      const anchor = menu.anchor;
      closeMenu();
      anchor.focus();
    }
  });

  // The editor inputs of the last render, by where they sit; startRename focuses the one
  // next to the menu that was used.
  let editors = { control: null, list: null };

  function startRename(bookmark, anchor) {
    renamingId = bookmark.id;
    render();
    const input = control.contains(anchor) ? editors.control : editors.list;
    input?.focus();
    input?.select();
  }

  /** The inline editor: the name part in a field, the fixed page suffix beside it. */
  function renameEditor(bookmark, where) {
    const form = document.createElement("form");
    form.className = "bookmark-rename";
    const input = document.createElement("input");
    input.className = "bookmark-rename-input";
    input.type = "text";
    input.maxLength = MAX_NAME_LENGTH;
    input.value = bookmark.name;
    input.setAttribute("aria-label", "Bookmark name");
    const suffix = document.createElement("span");
    suffix.className = "bookmark-suffix";
    suffix.textContent = ` | page ${bookmark.page}`;
    form.append(input, suffix);
    editors[where] = input;
    input.addEventListener("input", () => input.classList.remove("invalid"));
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const name = input.value.trim();
      if (!name) {
        input.classList.add("invalid"); // never an unnamed bookmark
        return;
      }
      await rename(bookmark, name);
    });
    input.addEventListener("keydown", (event) => {
      if (event.key !== "Escape") return;
      event.stopPropagation();
      renamingId = null;
      render();
    });
    return form;
  }

  function menuButton(bookmark, className, label) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = className;
    button.setAttribute("aria-haspopup", "menu");
    button.setAttribute("aria-expanded", "false");
    button.title = label;
    button.addEventListener("click", () => openMenu(button, bookmark));
    return button;
  }

  const BOOKMARK_ICON =
    '<svg class="bookmark-icon" viewBox="0 0 24 24" width="28" height="28" aria-hidden="true"><path d="M6 3h12v18l-6-4.5L6 21z" fill="currentColor"/></svg>';

  function renderControl() {
    closeMenu();
    control.hidden = bookId === null || page === null;
    if (control.hidden) {
      control.replaceChildren();
      return;
    }
    const bookmark = byPage(page);
    if (!bookmark) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "bookmark-create";
      button.title = "Create a bookmark";
      button.insertAdjacentHTML("afterbegin", BOOKMARK_ICON);
      const text = document.createElement("span");
      text.className = "bookmark-current-label";
      text.textContent = "add bookmark";
      button.append(text);
      button.addEventListener("click", () => create(page));
      control.replaceChildren(button);
    } else if (bookmark.default) {
      // Built in: plain text, no menu to open.
      const badge = document.createElement("div");
      badge.className = "bookmark-current bookmark-default";
      badge.title = `${bookmark.label} (default bookmark)`;
      badge.insertAdjacentHTML("afterbegin", BOOKMARK_ICON);
      const text = document.createElement("span");
      text.className = "bookmark-current-label";
      text.textContent = bookmark.label;
      badge.append(text);
      control.replaceChildren(badge);
    } else if (renamingId === bookmark.id) {
      control.replaceChildren(renameEditor(bookmark, "control"));
    } else {
      const button = menuButton(bookmark, "bookmark-current", "Rename or delete this bookmark");
      const text = document.createElement("span");
      text.className = "bookmark-current-label";
      text.textContent = bookmark.label;
      button.title = bookmark.label;
      button.insertAdjacentHTML("afterbegin", BOOKMARK_ICON);
      button.append(text);
      control.replaceChildren(button);
    }
  }

  function renderList() {
    section.hidden = bookId === null;
    emptyNote.hidden = items.length > 0;
    list.replaceChildren(
      ...items.map((bookmark) => {
        const row = document.createElement("li");
        row.className = "bookmark-row";
        if (bookmark.page === page) row.classList.add("current");
        if (renamingId === bookmark.id) {
          row.append(renameEditor(bookmark, "list"));
          return row;
        }
        const jump = document.createElement("button");
        jump.type = "button";
        jump.className = "bookmark-jump";
        jump.textContent = bookmark.label;
        jump.title = bookmark.label;
        jump.addEventListener("click", () => onGoToPage(bookmark.page));
        if (bookmark.default) {
          const tag = document.createElement("span");
          tag.className = "bookmark-default-tag";
          tag.textContent = "default";
          tag.title = "Default bookmark: it cannot be renamed or deleted";
          row.append(jump, tag);
          return row;
        }
        const more = menuButton(bookmark, "bookmark-more", "Rename or delete");
        more.textContent = "⋯";
        more.setAttribute("aria-label", `Options for ${bookmark.label}`);
        row.append(jump, more);
        return row;
      }),
    );
  }

  function render() {
    closeMenu();
    editors = { control: null, list: null };
    renderControl();
    renderList();
  }

  render();

  clearOnReturn(errorBox);
  onReturn(() => {
    if (!loaded) load();
  });

  return {
    setBook(newBookId) {
      if (newBookId === bookId) return;
      bookId = newBookId;
      page = null;
      items = [];
      loaded = false;
      renamingId = null;
      showError(null);
      render();
      if (bookId !== null) load();
    },
    setPage(newPage) {
      if (newPage === page) return;
      page = newPage;
      renamingId = null;
      render();
    },
  };
}
