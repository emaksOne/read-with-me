// The active chat's conversation: its message history, and the composer that sends a
// question and streams the reply in as Server-Sent Events. Only one reply is in
// progress across the whole app: every tab polls GET /api/status, so Send stays
// disabled everywhere (also after a reload) and the replying chat offers Stop.
// Passages and screenshots the reader adds from the book wait as chips in the composer
// (kept on the server, per chat) until the next message takes them along.
// The same module drives a quick question thread's popup: its conversation can start as
// a draft (a passage quoted from the main chat, kept only here) that becomes a thread
// when its first message is sent.

import { errorMessage } from "./api.js";
import {
  clearOnReturn, dataArrived, failure, gotNoAnswer, lost, noAnswerAfter, onReturn,
} from "./connection.js";
import { renderMarkdown } from "./markdown.js";
import { isPhone } from "./phone.js";

const STATUS_POLL_MS = 1500;
const STATUS_TIMEOUT_MS = 4_000; // a request cut off by the device sleeping may never settle
// A reply's stream that goes on this many polls after the reply ended is a dead connection.
// A single poll may only be ahead of the stream's last event.
const POLLS_TO_GIVE_UP = 2;
// A request cut off without notice, as by locking the phone, would be waited for for ever.
const ANSWER_TIMEOUT_MS = 10_000;
// A message sent before the phone was locked may still be answered this long after that.
const LATE_ANSWER_MS = 3_000;
const NOT_SENT = "The message was not sent. Please try again.";
const IDLE = { replying: false, chat_id: null };
const CHIP_TEXT_LENGTH = 80;

const ERROR_NOTES = {
  not_logged_in: "Claude is not logged in. Run `claude` in a terminal and log in, then try again.",
  usage_limit: "Your Claude usage limit is reached.",
  other: "The reply failed.",
};

/** When a usage limit resets, in the reader's time zone: the time alone if it is today. */
function resetTime(iso) {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return null;
  const time = date.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  if (date.toDateString() === new Date().toDateString()) return time;
  return `${date.toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" })}, ${time}`;
}

/** The note for an SSE error event: its message, and when a usage limit resets. */
function errorNote({ kind, message, reset_at }) {
  const note = message || ERROR_NOTES[kind] || ERROR_NOTES.other;
  const resets = reset_at ? resetTime(reset_at) : null;
  return resets ? `${note} It resets at ${resets}.` : note;
}

/**
 * The reply in progress anywhere in the app, shared by the conversations on this page
 * (the main chat and a thread's popup). It is polled from GET /api/status, and set
 * first-hand when a conversation of this page starts or ends a reply. Listeners get
 * (before, next, polled).
 */
const replyStatus = {
  current: IDLE,
  // Bumped whenever this page learns the status first-hand, so a poll already in flight
  // cannot bring back what it knew before.
  epoch: 0,
  // Conversations streaming a reply of this page's, accepted by the server or not yet.
  streams: new Set(),
  listeners: new Set(),
  polling: false,
  timer: 0,

  notify(before, polled) {
    for (const listener of this.listeners) listener(before, this.current, polled);
  },

  set(next) {
    const before = this.current;
    this.current = next;
    this.epoch++;
    this.notify(before, false);
  },

  async poll() {
    if (this.polling) return;
    this.polling = true;
    const epoch = this.epoch;
    let next;
    try {
      const response = await fetch("/api/status", { signal: AbortSignal.timeout(STATUS_TIMEOUT_MS) });
      if (!response.ok) return;
      next = await response.json();
    } catch {
      lost();
      return; // offline: keep the last known status and try again on the next tick
    } finally {
      this.polling = false;
    }
    if (epoch !== this.epoch) return;
    const before = this.current;
    this.current = next;
    this.notify(before, true);
  },

  start() {
    if (this.timer) return;
    this.timer = setInterval(() => this.poll(), STATUS_POLL_MS);
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) this.poll();
    });
    this.poll();
  },
};

/** Whether a reply is in progress anywhere in the app, as far as this page knows. */
export const replyInProgress = () => replyStatus.current.replying || replyStatus.streams.size > 0;

/** Runs listener() whenever replyInProgress() may have changed. */
export function onReplyStatus(listener) {
  replyStatus.listeners.add(() => listener());
}

/** Yields { event, data } for each Server-Sent Event in a fetch response body. */
async function* readEvents(response) {
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) return;
    dataArrived();
    buffer += value;
    let end;
    while ((end = buffer.indexOf("\n\n")) !== -1) {
      const block = buffer.slice(0, end);
      buffer = buffer.slice(end + 2);
      let event = "message";
      let data = "";
      for (const line of block.split("\n")) {
        if (line.startsWith("event: ")) event = line.slice(7);
        else if (line.startsWith("data: ")) data += line.slice(6);
      }
      yield { event, data: data ? JSON.parse(data) : {} };
    }
  }
}

/** Whether any of the element's text is selected. */
function isSelected(element) {
  const selection = document.getSelection();
  return !selection.isCollapsed && selection.containsNode(element, true);
}

const imageUrl = (artifact) => `/api/artifacts/${artifact.id}/image`;
const isScreenshot = (artifact) => artifact.kind === "screenshot";
const isChatText = (artifact) => artifact.kind === "chat_text";
const FROM_CHAT = "from chat";
const describeArtifact = (artifact) =>
  isChatText(artifact)
    ? "passage from the chat"
    : `${isScreenshot(artifact) ? "screenshot" : "passage"} from page ${artifact.page}`;

/** A screenshot's thumbnail image. */
function thumbnail(artifact, className) {
  const image = document.createElement("img");
  image.className = className;
  image.src = imageUrl(artifact);
  image.alt = `Screenshot from page ${artifact.page}`;
  image.loading = "lazy";
  return image;
}

/** A passage cut short for a chip, on one line. */
function chipText(text) {
  const line = text.split(/\s+/).join(" ");
  return line.length > CHIP_TEXT_LENGTH ? `${line.slice(0, CHIP_TEXT_LENGTH).trimEnd()}…` : line;
}

/**
 * Wires the conversation to its DOM. getPageContext() resolves to { page, text } for
 * the page the reader is on; onSent(chatId) runs once the server accepted a message
 * (it may have renamed the chat), also when the message was sent from another tab;
 * onJumpToPage(page) runs when the reader clicks a sent artifact's page number;
 * onThreadStarted(thread) runs when a draft's first message started a thread, and
 * getThreadIds() returns the threads known so far of the chat a draft is for.
 * imageDialog shows a sent screenshot larger; noMessages is optional. Returns
 * { show(chatId | null), startDraft(parentChatId, quote), addArtifact(chatId,
 * { text, page } | { image: Blob, page } | { kind: "chat_text", text }, { signal }), get chatId }.
 */
export function createConversation(elements) {
  const {
    scroller,
    list,
    noMessages,
    errorBox,
    form,
    input,
    chipList,
    sendButton,
    stopButton,
    getPageContext,
    onSent,
    onJumpToPage,
    onThreadStarted = () => {},
    getThreadIds = () => [],
    imageDialog,
  } = elements;
  const dialogImage = imageDialog.querySelector("img");
  const dialogCaption = imageDialog.querySelector(".image-dialog-caption");

  let chatId = null;
  // While a thread is only a draft: { parentId }. chatId is null meanwhile, and the
  // quoted passage is the one pending artifact, kept here ({ local: true }).
  let draft = null;
  // Bumped by show(), so a history that arrives for a chat no longer shown is dropped.
  let generation = 0;
  // The shown chat's pending artifacts, and the load of them (with its messages) by show().
  let pending = [];
  let loading = Promise.resolve();
  let loadRequest = null; // the AbortController of that load
  // Settles once a send in progress is accepted or refused: until then the server may
  // or may not attach a passage added meanwhile, so adding one waits for it.
  let sending = Promise.resolve();
  // The reply this tab is streaming: { chatId, bubble, accepted, connection, since }, kept
  // so switching tabs and back shows it. accepted: the server took the message, so Stop
  // applies to it. connection aborts the stream. since: when the message was sent.
  let streaming = null;
  // Polls in a row that said the reply being streamed here is over.
  let pollsPastEnd = 0;
  // The chat whose messages the list shows; not chatId while they load or if that failed.
  let loadedId = null;
  // A message that may or may not have reached the Mac: { chatId, content, count }, count
  // being how many messages the chat had before. For a draft { draft, content, quote, known },
  // known being the ids of the threads there were before.
  let unconfirmed = null;
  let confirming = null; // the promise of confirmSent() while it runs
  const remote = () => replyStatus.current;

  function showError(message) {
    errorBox.textContent = message;
    errorBox.hidden = !message;
  }

  function updateControls() {
    const stoppable =
      chatId !== null &&
      (streaming ? streaming.accepted && streaming.chatId === chatId : remote().chat_id === chatId);
    sendButton.disabled =
      (chatId === null && draft === null) || replyInProgress() || confirming !== null;
    sendButton.hidden = stoppable;
    stopButton.hidden = !stoppable;
    if (noMessages) noMessages.hidden = list.children.length > 0;
  }

  /** Marks this conversation as streaming a reply (or no longer), for every conversation. */
  function setStreaming(next) {
    streaming = next;
    if (next) replyStatus.streams.add(api);
    else replyStatus.streams.delete(api);
    replyStatus.notify(replyStatus.current, false);
  }

  function scrollToBottom() {
    scroller.scrollTop = scroller.scrollHeight;
  }

  /** A sent artifact's page number: clicking it jumps the viewer there. */
  function pageLink(artifact) {
    const page = document.createElement("button");
    page.type = "button";
    page.className = "quote-page";
    page.textContent = `p. ${artifact.page}`;
    page.title = `Go to page ${artifact.page}`;
    page.addEventListener("click", () => onJumpToPage(artifact.page));
    return page;
  }

  function enlarge(artifact) {
    dialogImage.src = imageUrl(artifact);
    dialogImage.alt = `Screenshot from page ${artifact.page}`;
    dialogCaption.textContent = `Page ${artifact.page}`;
    imageDialog.showModal();
  }

  /** A sent screenshot: a thumbnail that opens larger, and its page number. */
  function screenshotBlock(artifact) {
    const figure = document.createElement("figure");
    figure.className = "message-shot";
    const open = document.createElement("button");
    open.type = "button";
    open.className = "shot-open";
    open.title = "View larger";
    open.append(thumbnail(artifact, "shot-thumb"));
    open.addEventListener("click", () => enlarge(artifact));
    const caption = document.createElement("figcaption");
    caption.append(pageLink(artifact));
    figure.append(open, caption);
    return figure;
  }

  /** Where a passage was quoted from, in its chip: "from chat" for the chat. */
  function fromChatLabel() {
    const label = document.createElement("span");
    label.className = "quote-source";
    label.textContent = FROM_CHAT;
    return label;
  }

  /** A sent passage: a quote block whose page number jumps the viewer there. */
  function quoteBlock(artifact) {
    const quote = document.createElement("blockquote");
    quote.className = "message-quote";
    const page = isChatText(artifact) ? fromChatLabel() : pageLink(artifact);
    const text = document.createElement("div");
    text.className = "quote-text";
    text.textContent = artifact.text ?? "";
    quote.append(page, text);
    return quote;
  }

  const artifactBlock = (artifact) =>
    isScreenshot(artifact) ? screenshotBlock(artifact) : quoteBlock(artifact);

  // A user's message is shown as typed, after its artifacts; an assistant reply is
  // rendered from Markdown.
  function bubble(role, text, artifacts = []) {
    const item = document.createElement("li");
    item.className = `message message-${role}`;
    item.append(...artifacts.map(artifactBlock));
    const body = document.createElement("div");
    if (role === "assistant") {
      body.className = "message-text markdown";
      body.innerHTML = renderMarkdown(text);
    } else {
      body.className = "message-text";
      body.textContent = text;
      body.hidden = !text; // a message of artifacts alone
    }
    item.append(body);
    return item;
  }

  function renderChips() {
    chipList.replaceChildren(
      ...pending.map((artifact) => {
        const chip = document.createElement("li");
        chip.className = "artifact-chip";
        const page = document.createElement("span");
        page.className = "artifact-page";
        page.textContent = isChatText(artifact) ? FROM_CHAT : `p. ${artifact.page}`;
        let content;
        if (isScreenshot(artifact)) {
          chip.classList.add("screenshot");
          content = thumbnail(artifact, "artifact-thumb");
        } else {
          chip.title = artifact.text;
          content = document.createElement("span");
          content.className = "artifact-text";
          content.textContent = chipText(artifact.text);
        }
        const remove = document.createElement("button");
        remove.type = "button";
        remove.className = "artifact-remove";
        remove.textContent = "✕";
        remove.title = "Remove";
        remove.setAttribute("aria-label", `Remove the ${describeArtifact(artifact)}`);
        remove.addEventListener("click", () => removeArtifact(artifact));
        chip.append(content, page, remove);
        return chip;
      }),
    );
    chipList.hidden = pending.length === 0;
  }

  async function removeArtifact(artifact) {
    if (artifact.local) {
      pending = pending.filter((a) => a !== artifact);
      renderChips();
      input.focus();
      return;
    }
    const id = chatId;
    showError("");
    let response;
    try {
      response = await fetch(`/api/artifacts/${artifact.id}`, { method: "DELETE" });
    } catch (error) {
      const reason = failure(error);
      if (chatId === id) showError(`Could not remove the ${describeArtifact(artifact)}: ${reason}`);
      return;
    }
    // 404: already gone, which is what the reader wanted.
    if (!response.ok && response.status !== 404) {
      const message = await errorMessage(response);
      if (chatId === id) showError(`Could not remove the ${describeArtifact(artifact)}: ${message}`);
      // 409: it was just sent, so it is no longer pending either.
      if (response.status !== 409) return;
    }
    if (chatId !== id) return;
    pending = pending.filter((a) => a.id !== artifact.id);
    renderChips();
  }

  /**
   * Adds a passage ({ text, page }) or a screenshot ({ image: PNG Blob, page }) from
   * the book, or a passage quoted from the chat ({ kind: "chat_text", text }), to the
   * chat's pending artifacts, then focuses the input. The chat should be the shown one
   * (or about to be: show() was called). signal can abort it, with an Error fit to show.
   * Resolves to null, or to why it failed, which the composer shows too.
   */
  async function addArtifact(id, { text, image, page, kind }, { signal } = {}) {
    // A show() in flight would otherwise replace the chips with a list fetched too early.
    await loading;
    await sending;
    showError("");
    let artifact;
    let request;
    if (image) {
      const form = new FormData();
      form.append("image", image, "screenshot.png");
      form.append("page", String(page));
      request = { method: "POST", body: form };
    } else {
      request = {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(kind === "chat_text" ? { kind, text } : { text, page }),
      };
    }
    try {
      const response = await fetch(`/api/chats/${id}/artifacts`, { ...request, signal });
      if (!response.ok) throw new Error(await errorMessage(response));
      artifact = await response.json();
    } catch (error) {
      const what = image ? "screenshot" : "passage";
      const reason = failure(error);
      if (chatId === id) showError(`Could not add the ${what}: ${reason}`);
      if (gotNoAnswer(error) || signal?.aborted) {
        if (loadedId === id) loadedId = null; // it may have arrived: look once the Mac is back
        lost();
      }
      return reason;
    }
    // A reply that just ended reloads the chat, maybe with a list from before this.
    await loading;
    if (chatId !== id) return null;
    if (!pending.some((a) => a.id === artifact.id)) pending.push(artifact);
    renderChips();
    input.focus();
    return null;
  }

  function addNote(item, status, text) {
    const note = document.createElement("span");
    note.className = `message-note ${status}`;
    note.textContent = text;
    item.append(note);
  }

  function renderMessage(message) {
    const item = bubble(message.role, message.content, message.artifacts);
    if (message.status === "error") {
      addNote(item, "error", ERROR_NOTES[message.error_kind] ?? ERROR_NOTES.other);
    } else if (message.status === "stopped") {
      addNote(item, "stopped", "Stopped.");
    }
    return item;
  }

  function show(id) {
    draft = null;
    loading = load(id);
    return loading;
  }

  /**
   * Shows a new, empty thread off the chat: nothing is saved until its first message is
   * sent, with the quoted passage as its one chip.
   */
  function startDraft(parentId, quote) {
    show(null);
    draft = { parentId };
    pending = [{ id: "draft", kind: "chat_text", text: quote, local: true }];
    renderChips();
    updateControls();
    input.value = "";
    input.focus();
  }

  async function getJson(url, signal) {
    const response = await fetch(url, { signal });
    if (!response.ok) throw new Error(await errorMessage(response));
    return response.json();
  }

  async function load(id) {
    const token = ++generation;
    loadRequest?.abort();
    const request = new AbortController();
    loadRequest = request;
    const sameChat = id === chatId;
    chatId = id;
    // Reloading the chat already shown must not move the reader's view, nor take its
    // messages away if the Mac doesn't answer.
    const reloading = sameChat && list.children.length > 0;
    loadedId = null;
    if (!reloading) list.replaceChildren();
    // Reloading the same chat (e.g. after a reply elsewhere) keeps its chips meanwhile.
    if (!sameChat) {
      pending = [];
      renderChips();
    }
    showError("");
    updateControls();
    if (id === null) return;
    let messages;
    let artifacts;
    const timer = setTimeout(() => request.abort(), ANSWER_TIMEOUT_MS);
    try {
      [messages, artifacts] = await Promise.all([
        getJson(`/api/chats/${id}/messages`, request.signal),
        getJson(`/api/chats/${id}/artifacts?pending=true`, request.signal),
      ]);
    } catch (error) {
      if (token !== generation) return;
      showError(`Could not load the messages: ${failure(error)}`);
      lost();
      return;
    } finally {
      clearTimeout(timer);
    }
    if (token !== generation) return;
    loadedId = id;
    pending = artifacts;
    renderChips();
    if (unconfirmed?.chatId === id) {
      // It did arrive, so it must not stay in the composer to be sent twice.
      const { content, count } = unconfirmed;
      const arrived = messages.slice(count).some((m) => m.role === "user" && m.content === content);
      if (!arrived) showError(NOT_SENT);
      else if (input.value.trim() === content) input.value = "";
      unconfirmed.arrived = arrived;
      unconfirmed = null;
    }
    const keptScroll = reloading ? scroller.scrollTop : null;
    list.replaceChildren(...messages.map(renderMessage));
    if (streaming?.chatId === id) {
      list.append(streaming.bubble);
    } else if (remote().chat_id === id) {
      // Another tab (or this one before a reload) is streaming here: its text is not
      // ours to show, so a placeholder stands in until it is saved.
      const placeholder = bubble("assistant", "");
      placeholder.classList.add("streaming");
      list.append(placeholder);
    }
    updateControls();
    if (keptScroll === null) scrollToBottom();
    else scroller.scrollTop = keptScroll;
  }

  /** Whether the unconfirmed message belongs to what is shown. */
  const unconfirmedHere = () =>
    unconfirmed !== null &&
    (unconfirmed.draft ? unconfirmed.draft === draft : unconfirmed.chatId === chatId);

  /**
   * Finds out whether the unconfirmed message arrived, and shows the conversation with it if so.
   * Resolves to true or false, or to null if that isn't known, or no longer matters here.
   */
  function confirmSent() {
    confirming ??= lookFor(unconfirmed).finally(() => {
      confirming = null;
      updateControls();
    });
    updateControls();
    return confirming;
  }

  async function lookFor(message) {
    if (!message.draft) {
      await show(message.chatId); // compares its messages
      return message.arrived ?? null;
    }
    let thread;
    try {
      thread = await findThread(message, noAnswerAfter(ANSWER_TIMEOUT_MS));
    } catch (error) {
      if (draft === message.draft) showError(`Could not send the message: ${failure(error)}`);
      lost();
      return null;
    }
    if (draft !== message.draft) return null;
    if (!thread) {
      unconfirmed = null;
      showError(NOT_SENT);
      return false;
    }
    const first = { chatId: thread.id, content: message.content, count: 0 };
    unconfirmed = first;
    const shown = show(thread.id);
    onThreadStarted(thread);
    await shown;
    return first.arrived ?? null;
  }

  /** The thread a draft's first message started, or null if there is none. */
  async function findThread({ draft: { parentId }, content, quote, known }, signal) {
    for (const thread of await getJson(`/api/chats/${parentId}/threads`, signal)) {
      if (known.includes(thread.id)) continue;
      const [first] = await getJson(`/api/chats/${thread.id}/messages`, signal);
      const about = first?.artifacts[0]?.text ?? null;
      if (first?.content === content && about === quote) return thread;
    }
    return null;
  }

  async function send() {
    const nothingToSend = () =>
      (!input.value.trim() && pending.length === 0) || (chatId === null && draft === null);
    if (nothingToSend() || streaming !== null) return;
    // Sent again without looking, a message that did arrive would be there twice.
    if (unconfirmedHere() && (await confirmSent()) !== false) return;
    if (nothingToSend() || streaming !== null) return;
    const content = input.value.trim();
    let id = chatId;
    const sentDraft = draft;
    // The server attaches all of the chat's pending artifacts: these, as shown now.
    const sent = pending;
    const assistant = bubble("assistant", "");
    assistant.classList.add("streaming");
    const replyBody = assistant.querySelector(".message-text");
    let replyText = "";
    // The reply is re-rendered whole as text arrives, at most once per frame.
    let pendingFrame = 0;
    const renderReply = () => {
      // Re-rendering would clear a selection in the reply. On a phone selecting takes a
      // while, so the text arriving meanwhile waits until it is over.
      if (isPhone && isSelected(replyBody)) {
        pendingFrame = requestAnimationFrame(renderReply);
        return;
      }
      pendingFrame = 0;
      // Generation never moves the view: the reader's position is put back after the re-render.
      const kept = scroller.scrollTop;
      replyBody.innerHTML = renderMarkdown(replyText);
      if (scroller.scrollTop !== kept) scroller.scrollTop = kept;
    };
    // Claimed before any await, so a second Enter meanwhile cannot send twice.
    const connection = new AbortController();
    setStreaming({
      chatId: id, bubble: assistant, accepted: false, connection, since: performance.now(),
    });
    pollsPastEnd = 0;
    const count = list.children.length;
    const known = getThreadIds();
    const quote = sent[0]?.text ?? null; // a draft's
    let settleSending;
    sending = new Promise((resolve) => {
      settleSending = resolve;
    });
    updateControls();
    showError("");
    const aborted = new Promise((resolve) => {
      connection.signal.addEventListener("abort", () => resolve(null));
    });
    const context = await Promise.race([getPageContext(), aborted]);
    if (!context) {
      settleSending();
      setStreaming(null);
      showError(
        connection.signal.aborted ? NOT_SENT : "Wait for the book to open, then try again.",
      );
      return;
    }

    const message = { content, current_page: context.page, current_page_text: context.text };
    let response;
    let events;
    try {
      const url = sentDraft
        ? `/api/chats/${sentDraft.parentId}/threads`
        : `/api/chats/${id}/messages`;
      const body = sentDraft ? { ...message, quote } : message;
      response = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
        signal: connection.signal,
      });
      if (!response.ok) throw new Error(await errorMessage(response));
      events = readEvents(response);
      if (sentDraft) {
        // The thread comes first: from now on this is its conversation.
        const first = await events.next();
        if (first.done || first.value.event !== "thread") throw new Error("the reply was cut off.");
        const thread = first.value.data;
        id = thread.id;
        streaming.chatId = id;
        if (draft === sentDraft) {
          draft = null;
          chatId = id;
        }
        onThreadStarted(thread);
      }
    } catch (error) {
      settleSending();
      setStreaming(null);
      const reason = failure(error);
      const shown = chatId === id && draft === sentDraft;
      // A 409 means another tab's reply is in progress: learn about it now.
      replyStatus.poll();
      const givenUp = connection.signal.aborted; // because the Mac is back
      if (shown && !givenUp) showError(`Could not send the message: ${reason}`);
      // Accepted or without an answer: it may have arrived.
      if (!response?.ok && !gotNoAnswer(error)) return;
      lost();
      unconfirmed =
        id === null ? { draft: sentDraft, content, quote, known } : { chatId: id, content, count };
      if (loadedId === id) loadedId = null; // look again once the Mac is back
      if (shown && givenUp) confirmSent();
      return;
    }

    // Accepted: the message is saved, so it leaves the composer.
    streaming.accepted = true;
    replyStatus.set({ replying: true, chat_id: id });
    input.value = "";
    if (chatId === id) {
      pending = [];
      renderChips();
      list.append(bubble("user", content, sent), assistant);
      updateControls();
      scrollToBottom();
    }
    // A passage added from now on stays pending for the next message.
    settleSending();
    onSent(id);

    let finished = false;
    try {
      for await (const { event, data } of events) {
        if (event === "text") {
          replyText += data.text;
          pendingFrame ||= requestAnimationFrame(renderReply);
        } else if (event === "error") {
          finished = true;
          addNote(assistant, "error", errorNote(data));
        } else if (event === "stopped") {
          finished = true;
          addNote(assistant, "stopped", "Stopped.");
        } else if (event === "done") {
          finished = true;
        }
      }
      if (!finished) addNote(assistant, "error", "The reply was cut off.");
    } catch {
      finished = false;
      addNote(assistant, "error", "The connection to the app was lost.");
    } finally {
      // Frames don't run in a hidden tab, so the last text is rendered here, not left pending.
      if (pendingFrame) {
        cancelAnimationFrame(pendingFrame);
        renderReply();
      }
      assistant.classList.remove("streaming");
      setStreaming(null);
      if (finished) {
        // The stream ends only once the reply is saved, so the app is free again.
        if (remote().chat_id === id) replyStatus.set(IDLE);
      } else {
        // The reply may be going on, or saved by now: show what the server has.
        lost();
        replyStatus.poll();
        if (chatId === id) show(id);
      }
    }
  }

  async function stop() {
    if (chatId === null) return;
    stopButton.disabled = true;
    try {
      const response = await fetch("/api/replies/stop", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ chat_id: chatId }),
        signal: noAnswerAfter(ANSWER_TIMEOUT_MS),
      });
      if (!response.ok) throw new Error(await errorMessage(response));
    } catch (error) {
      showError(`Could not stop the reply: ${failure(error)}`);
    } finally {
      stopButton.disabled = false;
      // This tab's own stream ends with a "stopped" event; another tab's reply is
      // picked up from the status.
      replyStatus.poll();
    }
  }

  /** Gives up the connection a request waits on: it fails like any other lost one. */
  function giveUp() {
    streaming.connection.abort();
  }

  /**
   * A device that slept during a reply may come back to a stream that never says it is
   * dead. The server finished the reply meanwhile, and says it is no longer replying.
   */
  function dropDeadStream(next) {
    const over = streaming?.accepted && next.chat_id !== streaming.chatId;
    pollsPastEnd = over ? pollsPastEnd + 1 : 0;
    if (pollsPastEnd >= POLLS_TO_GIVE_UP) giveUp();
  }

  function onStatus(before, next, polled) {
    if (polled) dropDeadStream(next);
    if (polled && next.chat_id !== before.chat_id && streaming === null) {
      // A reply started from another tab: its message may have renamed its chat.
      if (next.chat_id !== null) onSent(next.chat_id);
      // The shown chat gained a message from elsewhere, or its reply was saved.
      if (chatId !== null && (chatId === before.chat_id || chatId === next.chat_id)) {
        show(chatId);
        return;
      }
    }
    updateControls();
  }

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    send();
  });

  stopButton.addEventListener("click", stop);

  input.addEventListener("keydown", (event) => {
    // A phone's keyboard has no Shift+Enter: there Enter is a newline and Send sends.
    if (isPhone) return;
    // Shift+Enter inserts a newline; Enter while an IME is composing confirms the text.
    if (event.key !== "Enter" || event.shiftKey || event.isComposing) return;
    event.preventDefault();
    if (!sendButton.disabled) form.requestSubmit();
  });

  const api = {
    show,
    startDraft,
    addArtifact,
    get chatId() {
      return chatId;
    },
  };
  clearOnReturn(errorBox);
  onReturn(({ wasAway, lostBefore }) => {
    const sent = streaming;
    if (sent && !sent.accepted && sent.since < lostBefore) {
      if (wasAway) giveUp();
      else {
        setTimeout(() => {
          if (streaming === sent && !sent.accepted) giveUp();
        }, LATE_ANSWER_MS);
      }
    } else if (unconfirmedHere()) confirmSent();
    else if (chatId !== null && loadedId !== chatId) show(chatId);
  });
  replyStatus.listeners.add(onStatus);
  replyStatus.start();
  updateControls();
  return api;
}
