// Small controls that several parts of the app build.

/** A button with text. */
export function createButton(label, onClick) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "button";
  button.textContent = label;
  button.addEventListener("click", onClick);
  return button;
}

/** A 16px stroked-icon button; label is its accessible name and tooltip. */
export function iconButton(label, path) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "icon-button";
  button.setAttribute("aria-label", label);
  button.title = label;
  button.innerHTML =
    `<svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">` +
    `<path d="${path}" fill="none" stroke="currentColor" stroke-width="1.5"/></svg>`;
  return button;
}

/**
 * A row of joined buttons to pick one of several values. choices are { value, text, name },
 * where name is the accessible name if the text alone doesn't tell enough. onPick(value)
 * runs on a click. Returns { element, select(value) }: a click alone selects nothing.
 */
export function segmentedControl(label, choices, onPick) {
  const element = document.createElement("span");
  element.className = "segmented";
  element.setAttribute("role", "group");
  element.setAttribute("aria-label", label);
  const buttons = choices.map(({ value, text, name }) => {
    const button = createButton(text, () => onPick(value));
    if (name) button.setAttribute("aria-label", name);
    return { value, button };
  });
  element.append(...buttons.map(({ button }) => button));
  return {
    element,
    select(selected) {
      for (const { value, button } of buttons) {
        button.setAttribute("aria-pressed", String(value === selected));
      }
    },
  };
}
