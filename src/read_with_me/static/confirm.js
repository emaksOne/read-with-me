// Confirmation dialogs: a <dialog> whose form submits "cancel" or "delete".

/**
 * Shows the dialog modally. Resolves true only if the reader chose the button
 * whose value is "delete"; Cancel and Escape resolve false.
 */
export function confirmWith(dialog) {
  dialog.returnValue = "";
  dialog.showModal();
  return new Promise((resolve) => {
    dialog.addEventListener("close", () => resolve(dialog.returnValue === "delete"), {
      once: true,
    });
  });
}
