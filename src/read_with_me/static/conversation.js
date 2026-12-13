// The active chat's conversation: its message history, and the composer that sends a
// question and streams the reply in as Server-Sent Events. Only one reply is in
// progress across the whole app: every tab polls GET /api/status, so Send stays
// disabled everywhere (also after a reload) and the replying chat offers Stop.

import { errorMessage } from "./api.js";
import { renderMarkdown } from "./markdown.js";

const STATUS_POLL_MS = 1500;
const IDLE = { replying: false, chat_id: null };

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

/** An Error's message fit to show; fetch() itself fails with a TypeError when offline. */
const describe = (error) =>
  error instanceof TypeError ? "the app is not reachable." : error.message;

/** Yields { event, data } for each Server-Sent Event in a fetch response body. */
async function* readEvents(response) {
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) return;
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

/**
 * Wires the conversation to its DOM. getPageContext() resolves to { page, text } for
 * the page the reader is on; onSent(chatId) runs once the server accepted a message
 * (it may have renamed the chat), also when the message was sent from another tab.
 * Returns { show(chatId | null) }.
 */
export function createConversation(elements) {
  const {
    scroller,
    list,
    noMessages,
    errorBox,
    form,
    input,
    sendButton,
    stopButton,
    getPageContext,
    onSent,
  } = elements;

  let chatId = null;
  // Bumped by show(), so a history that arrives for a chat no longer shown is dropped.
  let generation = 0;
  // The reply this tab is streaming: { chatId, bubble, accepted }, kept so switching
  // tabs and back shows it. accepted: the server took the message, so Stop applies to it.
  let streaming = null;
  // The reply in progress anywhere in the app, as GET /api/status last reported it.
  let remote = IDLE;
  // Bumped whenever this tab learns the status first-hand, so a poll already in flight
  // cannot bring back what it knew before.
  let statusEpoch = 0;

  function showError(message) {
    errorBox.textContent = message;
    errorBox.hidden = !message;
  }

  function updateControls() {
    const stoppable =
      chatId !== null &&
      (streaming ? streaming.accepted && streaming.chatId === chatId : remote.chat_id === chatId);
    sendButton.disabled = chatId === null || streaming !== null || remote.replying;
    sendButton.hidden = stoppable;
    stopButton.hidden = !stoppable;
    noMessages.hidden = list.children.length > 0;
  }

  const nearBottom = () =>
    scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < 40;

  function scrollToBottom() {
    scroller.scrollTop = scroller.scrollHeight;
  }

  // A user's message is shown as typed; an assistant reply is rendered from Markdown.
  function bubble(role, text) {
    const item = document.createElement("li");
    item.className = `message message-${role}`;
    const body = document.createElement("div");
    if (role === "assistant") {
      body.className = "message-text markdown";
      body.innerHTML = renderMarkdown(text);
    } else {
      body.className = "message-text";
      body.textContent = text;
    }
    item.append(body);
    return item;
  }

  function addNote(item, status, text) {
    const note = document.createElement("span");
    note.className = `message-note ${status}`;
    note.textContent = text;
    item.append(note);
  }

  function renderMessage(message) {
    const item = bubble(message.role, message.content);
    if (message.status === "error") {
      addNote(item, "error", ERROR_NOTES[message.error_kind] ?? ERROR_NOTES.other);
    } else if (message.status === "stopped") {
      addNote(item, "stopped", "Stopped.");
    }
    return item;
  }

  async function show(id) {
    const token = ++generation;
    chatId = id;
    list.replaceChildren();
    showError("");
    updateControls();
    if (id === null) return;
    let messages;
    try {
      const response = await fetch(`/api/chats/${id}/messages`);
      if (!response.ok) throw new Error(await errorMessage(response));
      messages = await response.json();
    } catch (error) {
      if (token !== generation) return;
      showError(`Could not load the messages: ${describe(error)}`);
      return;
    }
    if (token !== generation) return;
    list.replaceChildren(...messages.map(renderMessage));
    if (streaming?.chatId === id) {
      list.append(streaming.bubble);
    } else if (remote.chat_id === id) {
      // Another tab (or this one before a reload) is streaming here: its text is not
      // ours to show, so a placeholder stands in until it is saved.
      const placeholder = bubble("assistant", "");
      placeholder.classList.add("streaming");
      list.append(placeholder);
    }
    updateControls();
    scrollToBottom();
  }

  async function send() {
    const content = input.value.trim();
    if (!content || chatId === null || streaming !== null) return;
    const id = chatId;
    const assistant = bubble("assistant", "");
    assistant.classList.add("streaming");
    const replyBody = assistant.querySelector(".message-text");
    let replyText = "";
    // The reply is re-rendered whole as text arrives, at most once per frame.
    let pendingFrame = 0;
    const renderReply = () => {
      pendingFrame = 0;
      const follow = nearBottom();
      replyBody.innerHTML = renderMarkdown(replyText);
      if (follow && chatId === id) scrollToBottom();
    };
    // Claimed before any await, so a second Enter meanwhile cannot send twice.
    streaming = { chatId: id, bubble: assistant, accepted: false };
    updateControls();
    showError("");
    const context = await getPageContext();
    if (!context) {
      streaming = null;
      updateControls();
      showError("Wait for the book to open, then try again.");
      return;
    }

    let response;
    try {
      response = await fetch(`/api/chats/${id}/messages`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          content,
          current_page: context.page,
          current_page_text: context.text,
        }),
      });
      if (!response.ok) throw new Error(await errorMessage(response));
    } catch (error) {
      streaming = null;
      updateControls();
      if (chatId === id) {
        showError(`Could not send the message: ${describe(error)}`);
      }
      // A 409 means another tab's reply is in progress: learn about it now.
      pollStatus();
      return;
    }

    // Accepted: the message is saved, so it leaves the composer.
    streaming.accepted = true;
    remote = { replying: true, chat_id: id };
    statusEpoch++;
    input.value = "";
    if (chatId === id) {
      list.append(bubble("user", content), assistant);
      updateControls();
      scrollToBottom();
    }
    onSent(id);

    let finished = false;
    try {
      for await (const { event, data } of readEvents(response)) {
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
      addNote(assistant, "error", "The connection to the app was lost.");
    } finally {
      // Frames don't run in a hidden tab, so the last text is rendered here, not left pending.
      if (pendingFrame) {
        cancelAnimationFrame(pendingFrame);
        renderReply();
      }
      assistant.classList.remove("streaming");
      streaming = null;
      // The stream ends only once the reply is saved, so the app is free again.
      if (remote.chat_id === id) {
        remote = IDLE;
        statusEpoch++;
      }
      updateControls();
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
      });
      if (!response.ok) throw new Error(await errorMessage(response));
    } catch (error) {
      showError(`Could not stop the reply: ${describe(error)}`);
    } finally {
      stopButton.disabled = false;
      // This tab's own stream ends with a "stopped" event; another tab's reply is
      // picked up from the status.
      pollStatus();
    }
  }

  let polling = false;
  async function pollStatus() {
    if (polling) return;
    polling = true;
    const epoch = statusEpoch;
    let next;
    try {
      const response = await fetch("/api/status");
      if (!response.ok) return;
      next = await response.json();
    } catch {
      return; // offline: keep the last known status and try again on the next tick
    } finally {
      polling = false;
    }
    if (epoch !== statusEpoch) return;
    const before = remote;
    remote = next;
    if (next.chat_id !== before.chat_id && streaming === null) {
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
    // Shift+Enter inserts a newline; Enter while an IME is composing confirms the text.
    if (event.key !== "Enter" || event.shiftKey || event.isComposing) return;
    event.preventDefault();
    if (!sendButton.disabled) form.requestSubmit();
  });

  setInterval(pollStatus, STATUS_POLL_MS);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) pollStatus();
  });
  pollStatus();
  updateControls();
  return { show };
}
