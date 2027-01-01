// Read With Me frontend entry point. Plain ES modules, no build step.

import { errorMessage } from "./api.js";
import { createBookView } from "./book-view.js";
import { createBookmarks } from "./bookmarks.js";
import { createChatSelection } from "./chat-selection.js";
import { createChats } from "./chats.js";
import { confirmWith } from "./confirm.js";
import {
  clearOnReturn, dataArrived, failure, onReturn, watchConnection,
} from "./connection.js";
import { createConversation } from "./conversation.js";
import { createLayout } from "./layout.js";
import { createMessageSource } from "./passage.js";
import { createPhoneLayout, isPhone } from "./phone.js";
import { createSelectionBar } from "./selection-bar.js";
import { createTheme } from "./theme.js";
import { createThreads } from "./threads.js";
import { createTranslation } from "./translate.js";

const library = document.getElementById("library");
const addButton = document.getElementById("add-book");
const fileInput = document.getElementById("add-book-input");
const bookList = document.getElementById("book-list");
const emptyNote = document.getElementById("library-empty");
const errorBox = document.getElementById("library-error");
const statusBox = document.getElementById("library-status");
const deleteDialog = document.getElementById("delete-dialog");
const deleteDialogBook = document.getElementById("delete-dialog-book");

const layout = (isPhone ? createPhoneLayout : createLayout)({
  shell: document.querySelector(".shell"),
  library: {
    pane: library,
    button: document.getElementById("toggle-library"),
    handle: document.getElementById("library-resizer"),
  },
  chat: {
    pane: document.getElementById("chat"),
    button: document.getElementById("toggle-chat"),
    handle: document.getElementById("chat-resizer"),
  },
});

/** Goes to a page of the open book, and brings the book into view. */
function goToPage(page) {
  viewer.goToPage(page);
  layout.showBook();
}

const bookmarks = createBookmarks({
  control: document.getElementById("bookmark-control"),
  section: document.getElementById("bookmarks"),
  list: document.getElementById("bookmark-list"),
  emptyNote: document.getElementById("bookmarks-empty"),
  errorBox: document.getElementById("bookmarks-error"),
  onGoToPage: goToPage, // runs on a click, after viewer exists
});

const viewer = createBookView({
  toolbar: document.getElementById("viewer-toolbar"),
  title: document.getElementById("viewer-title"),
  emptyNote: document.getElementById("viewer-empty"),
  errorBox: document.getElementById("viewer-error"),
  pageInput: document.getElementById("page-input"),
  pageCount: document.getElementById("page-count"),
  viewSwitch: document.getElementById("view-switch"),
  original: {
    container: document.getElementById("viewer-container"),
    zoomIn: document.getElementById("zoom-in"),
    zoomOut: document.getElementById("zoom-out"),
    fitWidth: document.getElementById("fit-width"),
    zoomLevel: document.getElementById("zoom-level"),
    getAddTargets: () => Object.values(addTargets()).flat(), // runs on a selection, after chats exists
    onAddSelection: (passage, activateChat) => askAbout(passage, activateChat),
  },
  text: {
    container: document.getElementById("text-container"),
    sizeButton: document.getElementById("text-size"),
    sizePanel: document.getElementById("text-size-panel"),
    onAddPicture: (picture, signal) => addPicture(picture, signal),
    onPictureAdded: () => layout.show("chat"),
  },
  onPageChange: (page) => bookmarks.setPage(page),
});
createTheme({
  button: document.getElementById("toggle-theme"),
  onChange: (theme) => viewer.setTheme(theme),
});
const conversation = createConversation({
  scroller: document.getElementById("chat-scroller"),
  list: document.getElementById("chat-messages"),
  noMessages: document.getElementById("chat-no-messages"),
  errorBox: document.getElementById("composer-error"),
  form: document.getElementById("composer"),
  input: document.getElementById("composer-input"),
  chipList: document.getElementById("composer-artifacts"),
  sendButton: document.getElementById("composer-send"),
  stopButton: document.getElementById("composer-stop"),
  getPageContext: () => viewer.pageContext(),
  onSent: () => chats.refresh(),
  onJumpToPage: goToPage,
  imageDialog: document.getElementById("image-dialog"),
});
// A quick question thread's conversation, in its popup over the chat.
const threadConversation = createConversation({
  scroller: document.getElementById("thread-scroller"),
  list: document.getElementById("thread-messages"),
  errorBox: document.getElementById("thread-composer-error"),
  form: document.getElementById("thread-composer"),
  input: document.getElementById("thread-input"),
  chipList: document.getElementById("thread-artifacts"),
  sendButton: document.getElementById("thread-send"),
  stopButton: document.getElementById("thread-stop"),
  getPageContext: () => viewer.pageContext(),
  onSent: () => {},
  onJumpToPage: goToPage,
  onThreadStarted: (thread) => threads.started(thread),
  getThreadIds: () => threads.ids,
  imageDialog: document.getElementById("image-dialog"),
});
const threads = createThreads({
  bar: document.getElementById("thread-bar"),
  menuButton: document.getElementById("thread-menu-button"),
  currentLabel: document.getElementById("thread-current"),
  menu: document.getElementById("thread-menu"),
  errorBox: document.getElementById("thread-error"),
  popup: document.getElementById("thread-popup"),
  popupTitle: document.getElementById("thread-popup-title"),
  closeButton: document.getElementById("thread-close"),
  conversation: threadConversation,
  deleteDialog: document.getElementById("thread-delete-dialog"),
  deleteDialogThread: document.getElementById("thread-delete-dialog-thread"),
});

// What the reader can do with selected text. How it is offered is up to the popups next to
// the selection on the desktop, and to the bar at the bottom of the screen on a phone.

/** Adds a passage from the book to a chat, as addToChat() does, and opens it. */
const askAbout = ({ text, page }, activateChat) => addToChat({ text, page }, activateChat);

/** Adds a passage from a message to the input of the conversation it is from. */
function addToConversation({ text, from }) {
  const target = from === "thread" ? threadConversation : conversation;
  if (target.chatId !== null) target.addArtifact(target.chatId, { kind: "chat_text", text });
}

/** Starts a thread about a passage from a message. */
const askQuickQuestion = ({ text }) => threads.openDraft(text);

const messageLists = {
  mainList: document.getElementById("chat-messages"),
  threadList: document.getElementById("thread-messages"),
};
const messagePassages = createMessageSource(messageLists);
if (isPhone) {
  createSelectionBar({
    sources: [viewer.passages, messagePassages],
    getAddTargets: addTargets,
    onAddSelection: askAbout,
    onAddToChat: addToConversation,
    onQuickQuestion: askQuickQuestion,
    getBookId: () => openBookId,
  });
} else {
  const chatPane = document.getElementById("chat");
  const chatTranslation = createTranslation({ container: chatPane });
  createChatSelection({
    container: chatPane,
    ...messageLists,
    source: messagePassages,
    onAdd: addToConversation,
    onQuickQuestion: askQuickQuestion,
    onTranslate: ({ text, context }, { rect, target }) => {
      if (openBookId === null) return;
      chatTranslation.translate({ bookId: openBookId, text, context, rect, target });
    },
  });
}
const chats = createChats({
  bar: document.getElementById("chat-tab-bar"),
  tabList: document.getElementById("chat-tabs"),
  newButton: document.getElementById("new-chat"),
  errorBox: document.getElementById("chat-error"),
  emptyNote: document.getElementById("chat-empty"),
  panel: document.getElementById("chat-panel"),
  modelSelect: document.getElementById("chat-model"),
  deleteDialog: document.getElementById("chat-delete-dialog"),
  deleteDialogChat: document.getElementById("chat-delete-dialog-chat"),
  onActiveChange: (chatId) => {
    conversation.show(chatId);
    threads.setChat(chatId);
    if (isPhone) layout.revealActiveTab();
  },
});
let openBookId = null;

const OPEN_BOOK_KEY = "read-with-me.open-book";

function rememberOpenBook(bookId) {
  try {
    if (bookId === null) localStorage.removeItem(OPEN_BOOK_KEY);
    else localStorage.setItem(OPEN_BOOK_KEY, String(bookId));
  } catch {
    // Storage unavailable: the book just won't be remembered.
  }
}

function rememberedBookId() {
  try {
    return Number(localStorage.getItem(OPEN_BOOK_KEY)) || null;
  } catch {
    return null;
  }
}

/**
 * The chats a passage from the book can go to, as menu options: { main, others }, main being
 * the current and a new chat, the default first, and others the book's other chats by name.
 * Each value is a function that makes its chat active and resolves to its id, or null if
 * that failed.
 */
function addTargets() {
  const currentChat = { label: "current chat", value: () => chats.ensureChat() };
  const open = chats.snapshot();
  if (open === null) return { main: [currentChat], others: [] }; // still loading, or the load failed
  if (open.chats.length === 0) {
    // ensureChat() makes the first chat, only once however quickly passages are added.
    return { main: [{ label: "new chat", value: () => chats.ensureChat() }], others: [] };
  }
  return {
    main: [currentChat, { label: "new chat", value: () => chats.addChat() }],
    others: open.chats
      .filter((chat) => chat.id !== open.activeId)
      .map(({ id, title }) => ({ label: title, title, value: () => chats.activate(id) })),
  };
}

/**
 * Adds a passage or a screenshot from the book to the chat activateChat() makes active: by
 * default the one already active (made first if the book has none).
 */
async function addToChat(artifact, activateChat = () => chats.ensureChat()) {
  layout.show("chat");
  const chatId = await activateChat();
  if (chatId !== null) await conversation.addArtifact(chatId, artifact);
}

/**
 * Adds a picture from text mode to the active chat (made first if the book has none), as a
 * screenshot. The chat is settled first, so the picture stays with its book if the reader
 * opens another one meanwhile. Rejects with an Error fit to show.
 */
async function addPicture({ page, chatUrl }, signal) {
  const chatId = await chats.ensureChat();
  if (chatId === null) throw new Error("the chat could not be opened.");
  const response = await fetch(chatUrl, { signal });
  if (!response.ok) throw new Error(await errorMessage(response));
  const image = await response.blob();
  dataArrived();
  const problem = await conversation.addArtifact(chatId, { image, page }, { signal });
  if (problem) throw new Error(problem);
}

// The screenshot button enters screenshot mode, or leaves it if it is on.
const screenshotButton = document.getElementById("screenshot");
screenshotButton.addEventListener("click", async () => {
  if (viewer.capturing) {
    viewer.cancelCapture();
    return;
  }
  screenshotButton.setAttribute("aria-pressed", "true");
  let shot;
  try {
    shot = await viewer.captureRegion();
  } finally {
    screenshotButton.setAttribute("aria-pressed", "false");
  }
  if (shot) await addToChat(shot);
});

const NO_TEXT_NOTICE =
  "No text layer (scanned PDF): text selection and AI book search won't work.";

function showError(messages) {
  errorBox.textContent = messages.join("\n");
  errorBox.hidden = messages.length === 0;
}

function markOpenBook() {
  for (const button of bookList.querySelectorAll(".book")) {
    const isOpen = button.dataset.bookId === String(openBookId);
    button.classList.toggle("open", isOpen);
    if (isOpen) button.setAttribute("aria-current", "true");
    else button.removeAttribute("aria-current");
  }
}

function openBook(bookId) {
  openBookId = bookId;
  rememberOpenBook(bookId);
  screenshotButton.disabled = false;
  markOpenBook();
  bookmarks.setBook(bookId);
  viewer.open(bookId);
  chats.open(bookId);
}

/** Asks before deleting; resolves true only if the reader chose Delete. */
function confirmDelete(book) {
  deleteDialogBook.textContent = book.title;
  return confirmWith(deleteDialog);
}

async function deleteBook(book) {
  if (!(await confirmDelete(book))) return;
  showError([]);
  let response;
  try {
    response = await fetch(`/api/books/${book.id}`, { method: "DELETE" });
  } catch (error) {
    showError([`Could not delete “${book.title}”: ${failure(error)}`]);
    return;
  }
  // 404: already gone, which is what the reader wanted.
  if (!response.ok && response.status !== 404) {
    showError([await errorMessage(response)]);
    return;
  }
  if (openBookId === book.id) {
    openBookId = null;
    rememberOpenBook(null);
    screenshotButton.disabled = true;
    viewer.close();
    bookmarks.setBook(null);
    chats.close();
  }
  await loadBooks();
}

function renderBooks(books) {
  bookList.replaceChildren(
    ...books.map((book) => {
      const item = document.createElement("li");
      const button = document.createElement("button");
      button.type = "button";
      button.className = "book";
      button.dataset.bookId = String(book.id);
      button.addEventListener("click", () => {
        openBook(book.id);
        layout.showBook();
      });
      const title = document.createElement("span");
      title.className = "book-title";
      title.textContent = book.title;
      title.title = book.title;
      button.append(title);
      if (!book.has_text_layer) {
        const notice = document.createElement("span");
        notice.className = "book-notice";
        notice.textContent = NO_TEXT_NOTICE;
        button.append(notice);
      }
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "book-delete";
      remove.textContent = "×";
      remove.title = "Delete book";
      remove.setAttribute("aria-label", `Delete “${book.title}”`);
      remove.addEventListener("click", () => deleteBook(book));
      item.className = "book-item";
      item.append(button, remove);
      return item;
    }),
  );
  emptyNote.hidden = books.length > 0;
  markOpenBook();
}

let libraryLoaded = false; // whether the list shows the latest books

/** Loads the library; resolves to the books, or null if it could not be loaded. */
async function loadBooks() {
  libraryLoaded = false;
  let response;
  try {
    response = await fetch("/api/books");
  } catch (error) {
    showError([`Could not load the library: ${failure(error)}`]);
    return null;
  }
  if (!response.ok) {
    showError([await errorMessage(response)]);
    return null;
  }
  const books = await response.json();
  libraryLoaded = true;
  renderBooks(books);
  return books;
}

async function uploadBooks(files) {
  if (files.length === 0) return;
  showError([]);
  const errors = [];
  let lastAddedId = null;
  addButton.disabled = true;
  try {
    for (const file of files) {
      statusBox.textContent = `Adding “${file.name}”…`;
      statusBox.hidden = false;
      const form = new FormData();
      form.append("file", file);
      try {
        const response = await fetch("/api/books", { method: "POST", body: form });
        if (response.ok) lastAddedId = (await response.json()).id;
        else errors.push(await errorMessage(response));
      } catch (error) {
        errors.push(`Could not add “${file.name}”: ${failure(error)}`);
      }
    }
  } finally {
    addButton.disabled = false;
    statusBox.hidden = true;
  }
  showError(errors);
  const books = await loadBooks();
  if (lastAddedId !== null && books?.some((book) => book.id === lastAddedId)) {
    openBook(lastAddedId);
  }
}

addButton.addEventListener("click", () => fileInput.click());
fileInput.addEventListener("change", () => {
  const files = [...fileInput.files];
  fileInput.value = ""; // allow picking the same file again
  uploadBooks(files);
});

// Drag and drop onto the sidebar. Count enter/leave pairs: they fire for children too.
let dragDepth = 0;
const carriesFiles = (event) => event.dataTransfer?.types.includes("Files");

library.addEventListener("dragenter", (event) => {
  if (!carriesFiles(event)) return;
  event.preventDefault();
  dragDepth += 1;
  library.classList.add("drop-target");
});
library.addEventListener("dragover", (event) => {
  if (!carriesFiles(event)) return;
  event.preventDefault();
  event.dataTransfer.dropEffect = "copy";
});
library.addEventListener("dragleave", () => {
  dragDepth = Math.max(0, dragDepth - 1);
  if (dragDepth === 0) library.classList.remove("drop-target");
});
library.addEventListener("drop", (event) => {
  if (!carriesFiles(event)) return;
  event.preventDefault();
  dragDepth = 0;
  library.classList.remove("drop-target");
  uploadBooks([...event.dataTransfer.files]);
});

// A file dropped anywhere else must not make the browser navigate away to it.
window.addEventListener("dragover", (event) => event.preventDefault());
window.addEventListener("drop", (event) => event.preventDefault());

/** Loads the library and opens the book that was open last. */
async function start() {
  const books = await loadBooks();
  if (!books || books.length === 0 || openBookId !== null) return;
  const remembered = books.find((book) => book.id === rememberedBookId());
  openBook((remembered ?? books[0]).id);
}

clearOnReturn(errorBox);
onReturn(() => {
  if (!libraryLoaded) start();
});
watchConnection();
start();
