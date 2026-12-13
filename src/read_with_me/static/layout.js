// Adjustable side panes: show/hide (button and Cmd/Ctrl shortcut) and resize by
// dragging the inner edge. Visibility and widths persist in localStorage.

const STORAGE_KEY = "read-with-me.layout";
const KEYBOARD_STEP = 16; // px per arrow key press on a divider

/**
 * pane: the <aside>; toggle: its show/hide button; handle: its divider;
 * side: which edge of the window the pane sits on; widthVar: the CSS custom
 * property on the shell that sizes its grid column.
 */
const PANES = {
  library: { side: "left", widthVar: "--library-width", key: "KeyB", width: 260, min: 180, max: 520 },
  chat: { side: "right", widthVar: "--chat-width", key: "KeyJ", width: 380, min: 280, max: 800 },
};

const isMac = /Mac|iPhone|iPad/.test(navigator.platform);
const clamp = (value, { min, max }) => Math.round(Math.min(max, Math.max(min, value)));

function loadState() {
  let saved = {};
  try {
    saved = JSON.parse(localStorage.getItem(STORAGE_KEY)) ?? {};
  } catch {
    // corrupt or unavailable storage: fall back to defaults
  }
  const state = {};
  for (const [name, spec] of Object.entries(PANES)) {
    const entry = saved[name] ?? {};
    state[name] = {
      visible: typeof entry.visible === "boolean" ? entry.visible : true,
      width: Number.isFinite(entry.width) ? clamp(entry.width, spec) : spec.width,
    };
  }
  return state;
}

function saveState(state) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
  } catch {
    // storage full or disabled: the layout just won't be remembered
  }
}

/** elements: { shell, library: { pane, toggle, handle }, chat: { pane, toggle, handle } } */
export function createLayout(elements) {
  const { shell } = elements;
  const state = loadState();

  function apply(name) {
    const spec = PANES[name];
    const { pane, toggle, handle } = elements[name];
    const { visible, width } = state[name];
    pane.hidden = !visible;
    shell.style.setProperty(spec.widthVar, visible ? `${width}px` : "0px");
    toggle.setAttribute("aria-expanded", String(visible));
    toggle.classList.toggle("active", visible);
    handle.setAttribute("aria-valuenow", String(width));
  }

  function toggle(name) {
    const { pane } = elements[name];
    const hiding = state[name].visible;
    // Don't leave keyboard focus inside a pane that is about to disappear.
    if (hiding && pane.contains(document.activeElement)) elements[name].toggle.focus();
    state[name].visible = !hiding;
    apply(name);
    saveState(state);
  }

  function resize(name, width) {
    state[name].width = clamp(width, PANES[name]);
    apply(name);
  }

  for (const [name, spec] of Object.entries(PANES)) {
    const { toggle: button, handle } = elements[name];
    handle.setAttribute("aria-valuemin", String(spec.min));
    handle.setAttribute("aria-valuemax", String(spec.max));
    apply(name);

    button.addEventListener("click", () => toggle(name));

    // Drag: the pane's width is the distance from its window edge to the pointer.
    handle.addEventListener("pointerdown", (event) => {
      if (event.button !== 0) return;
      event.preventDefault();
      handle.setPointerCapture(event.pointerId);
      document.body.classList.add("resizing");
      const bounds = shell.getBoundingClientRect();
      const onMove = (move) => {
        const width = spec.side === "left" ? move.clientX - bounds.left : bounds.right - move.clientX;
        resize(name, width);
      };
      const onEnd = () => {
        handle.removeEventListener("pointermove", onMove);
        document.body.classList.remove("resizing");
        saveState(state);
      };
      handle.addEventListener("pointermove", onMove);
      handle.addEventListener("lostpointercapture", onEnd, { once: true });
    });

    // Keyboard: arrows move the divider the way they point.
    handle.addEventListener("keydown", (event) => {
      const direction = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
      if (!direction) return;
      event.preventDefault();
      const grow = spec.side === "left" ? direction : -direction;
      resize(name, state[name].width + grow * KEYBOARD_STEP);
      saveState(state);
    });
  }

  // Cmd+B / Cmd+J on macOS, Ctrl+B / Ctrl+J elsewhere. event.code keeps the
  // shortcut on the same physical key whatever the keyboard layout.
  window.addEventListener("keydown", (event) => {
    const modifier = isMac ? event.metaKey && !event.ctrlKey : event.ctrlKey && !event.metaKey;
    if (!modifier || event.altKey || event.shiftKey || event.repeat) return;
    const name = Object.keys(PANES).find((pane) => PANES[pane].key === event.code);
    if (!name) return;
    event.preventDefault();
    toggle(name);
  });

  // Tooltips show the platform's shortcut.
  const mod = isMac ? "⌘" : "Ctrl+";
  for (const [name, label] of [["library", "library"], ["chat", "chat"]]) {
    const letter = PANES[name].key.slice(-1);
    elements[name].toggle.title = `Show/hide ${label} (${mod}${letter})`;
  }

  return { toggle };
}
