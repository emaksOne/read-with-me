// Adjustable side panes: show/hide (button and Cmd/Ctrl shortcut) and resize by
// dragging the inner edge. Visibility and widths persist in localStorage.

const STORAGE_KEY = "read-with-me.layout";
const KEYBOARD_STEP = 16; // px per arrow key press on a divider

/**
 * Per pane: widthVar is the CSS custom property on the shell that sizes its grid
 * column (its value in app.css is the default width); grows is +1 when dragging
 * the divider right widens the pane, -1 when it narrows it; code is the shortcut
 * key; min/max bound the width in px, and maxShare caps it as a share of the window.
 */
const PANES = {
  library: { widthVar: "--library-width", grows: 1, code: "KeyB", min: 180, max: 520, maxShare: 0.4 },
  chat: { widthVar: "--chat-width", grows: -1, code: "KeyJ", min: 280, max: 800, maxShare: 0.5 },
};

const platform = navigator.userAgentData?.platform ?? navigator.platform;
/** Whether shortcuts use Cmd (macOS) rather than Ctrl. */
export const isMac = /mac|iphone|ipad/i.test(platform);

/** The widest the pane may be right now: its own max, or its share of the window. */
const maxWidth = (spec) => Math.max(spec.min, Math.min(spec.max, Math.floor(window.innerWidth * spec.maxShare)));
const clamp = (value, spec) => Math.round(Math.min(maxWidth(spec), Math.max(spec.min, value)));

function loadState(defaultWidth) {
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
      width: Number.isFinite(entry.width)
        ? Math.min(spec.max, Math.max(spec.min, entry.width))
        : defaultWidth(spec),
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

/**
 * elements: { shell, library: { pane, button, handle }, chat: { pane, button, handle } }.
 * Returns { show(name), showBook() }.
 */
export function createLayout(elements) {
  const { shell } = elements;
  const defaultWidth = (spec) => Number.parseFloat(getComputedStyle(shell).getPropertyValue(spec.widthVar));
  const state = loadState(defaultWidth);

  function apply(name) {
    const spec = PANES[name];
    const { pane, button, handle } = elements[name];
    const { visible, width } = state[name];
    pane.hidden = !visible;
    // The CSS cap keeps a saved width from crowding the viewer if the window is now narrower.
    shell.style.setProperty(spec.widthVar, visible ? `min(${width}px, ${spec.maxShare * 100}vw)` : "0px");
    button.setAttribute("aria-expanded", String(visible));
    button.classList.toggle("active", visible);
    handle.setAttribute("aria-valuemax", String(maxWidth(spec)));
    handle.setAttribute("aria-valuenow", String(Math.min(width, maxWidth(spec))));
  }

  function toggle(name) {
    const { pane, button } = elements[name];
    const hiding = state[name].visible;
    // Don't leave keyboard focus inside a pane that is about to disappear.
    if (hiding && pane.contains(document.activeElement)) button.focus();
    state[name].visible = !hiding;
    apply(name);
    saveState(state);
  }

  function resize(name, width) {
    state[name].width = clamp(width, PANES[name]);
    apply(name);
  }

  for (const [name, spec] of Object.entries(PANES)) {
    const { button, handle } = elements[name];
    handle.setAttribute("aria-valuemin", String(spec.min));
    apply(name);

    button.addEventListener("click", () => toggle(name));
    const letter = spec.code.slice(-1);
    button.title = `Show/hide ${name} (${isMac ? "⌘" : "Ctrl+"}${letter})`;

    // Drag: the pane's width follows the pointer's distance from the pane's window edge.
    handle.addEventListener("pointerdown", (event) => {
      if (event.button !== 0) return;
      event.preventDefault();
      handle.setPointerCapture(event.pointerId);
      document.body.classList.add("resizing");
      const bounds = shell.getBoundingClientRect();
      const onMove = (move) => {
        resize(name, spec.grows > 0 ? move.clientX - bounds.left : bounds.right - move.clientX);
      };
      const onEnd = () => {
        handle.removeEventListener("pointermove", onMove);
        document.body.classList.remove("resizing");
        saveState(state);
      };
      handle.addEventListener("pointermove", onMove);
      handle.addEventListener("lostpointercapture", onEnd, { once: true });
    });

    // Keyboard: arrows move the divider the way they point; Home/End jump to the limits.
    handle.addEventListener("keydown", (event) => {
      const current = Math.min(state[name].width, maxWidth(spec));
      const target = {
        ArrowLeft: current - spec.grows * KEYBOARD_STEP,
        ArrowRight: current + spec.grows * KEYBOARD_STEP,
        Home: spec.min,
        End: maxWidth(spec),
      }[event.key];
      if (target === undefined) return;
      event.preventDefault();
      resize(name, target);
      saveState(state);
    });
  }

  // Cmd+B / Cmd+J on macOS, Ctrl+B / Ctrl+J elsewhere. event.code keeps the
  // shortcut on the same physical key whatever the keyboard layout.
  window.addEventListener("keydown", (event) => {
    const modifier = isMac ? event.metaKey && !event.ctrlKey : event.ctrlKey && !event.metaKey;
    if (!modifier || event.altKey || event.shiftKey || event.repeat) return;
    const name = Object.keys(PANES).find((pane) => PANES[pane].code === event.code);
    if (!name) return;
    event.preventDefault();
    toggle(name);
  });

  return {
    /** The book is always in view here; on a phone (phone.js) it may be covered. */
    showBook() {},
    /** Shows the pane if it is hidden. */
    show(name) {
      if (!state[name].visible) toggle(name);
    },
  };
}
