// The active chat's conversation: its message history, and the composer that sends a
// question and streams the reply in as Server-Sent Events. One reply at a time.

import { errorMessage } from "./api.js";
import { renderMarkdown } from "./markdown.js";

const ERROR_NOTES = {
  not_logged_in: "Claude is not logged in. Run `claude` in a terminal and log in, then try again.",
  usage_limit: "Your Claude usage limit is reached.",
  other: "The reply failed.",
};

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
 * (it may have renamed the chat). Returns { show(chatId | null) }.
 */
export function createConversation(elements) {
  const { scroller, list, noMessages, errorBox, form, input, sendButton, getPageContext, onSent } =
    elements;

  let chatId = null;
  // Bumped by show(), so a history that arrives for a chat no longer shown is dropped.
  let generation = 0;
  // The reply being streamed: { chatId, bubble }, kept so switching tabs and back shows it.
  let streaming = null;

  function showError(message) {
    errorBox.textContent = message;
    errorBox.hidden = !message;
  }

  function updateControls() {
    sendButton.disabled = chatId === null || streaming !== null;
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
    if (streaming?.chatId === id) list.append(streaming.bubble);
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
    streaming = { chatId: id, bubble: assistant };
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
      return;
    }

    // Accepted: the message is saved, so it leaves the composer.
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
          addNote(assistant, "error", data.message || ERROR_NOTES[data.kind] || ERROR_NOTES.other);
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
      updateControls();
    }
  }

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    send();
  });

  input.addEventListener("keydown", (event) => {
    // Shift+Enter inserts a newline; Enter while an IME is composing confirms the text.
    if (event.key !== "Enter" || event.shiftKey || event.isComposing) return;
    event.preventDefault();
    if (!sendButton.disabled) form.requestSubmit();
  });

  updateControls();
  return { show };
}
