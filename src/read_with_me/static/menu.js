// The "<Action> [choice ▾]" row of a selection popup: "Translate to" and "Add to".

/**
 * Creates the row: the action button runs with the current choice at once; the choice
 * button opens the list of options inline, and picking one runs the action with it.
 * onAction() and onPick(value) run on those clicks; onResize() when the list opens or
 * closes. Returns { row, list, setOptions(options), setChoice(label), close() }: put
 * both elements in the popup, and close() when it hides. Options are
 * { label, value, title? }, title being the tooltip.
 */
export function createChoiceMenu({ action, onAction, onPick, onResize = () => {} }) {
  const row = document.createElement("div");
  row.className = "menu-row";
  const actionButton = document.createElement("button");
  actionButton.type = "button";
  actionButton.className = "menu-item";
  actionButton.textContent = action;
  const choiceButton = document.createElement("button");
  choiceButton.type = "button";
  choiceButton.className = "menu-choice";
  choiceButton.setAttribute("aria-haspopup", "true");
  choiceButton.setAttribute("aria-expanded", "false");
  row.append(actionButton, choiceButton);

  const list = document.createElement("div");
  list.className = "menu-list";
  list.setAttribute("role", "group");
  list.setAttribute("aria-label", action);
  list.hidden = true;

  function setOpen(open) {
    list.hidden = !open;
    choiceButton.setAttribute("aria-expanded", String(open));
  }

  actionButton.addEventListener("click", () => onAction());
  choiceButton.addEventListener("click", () => {
    setOpen(list.hidden);
    onResize();
  });

  return {
    row,
    list,
    setOptions(options) {
      list.replaceChildren(
        ...options.map(({ label, value, title = "" }) => {
          const option = document.createElement("button");
          option.type = "button";
          option.className = "menu-item";
          option.textContent = label;
          option.title = title;
          option.addEventListener("click", () => onPick(value));
          return option;
        }),
      );
    },
    setChoice(label) {
      choiceButton.textContent = label;
    },
    close: () => setOpen(false),
  };
}
