// Light/dark theme. Follows the system until the reader picks one; the pick is remembered.

// index.html reads it too, before the first paint.
const STORAGE_KEY = "read-with-me.theme";
const query = window.matchMedia("(prefers-color-scheme: dark)");

/** Colors for PDF text pages in dark mode: soft dark gray paper, warm off-white
 *  ink. The background must match --pdf-page-bg in app.css (the page before it renders). */
export const DARK_PAGE_COLORS = { background: "#2a2a2e", foreground: "#e8d9b0" };

function savedTheme() {
  try {
    const value = localStorage.getItem(STORAGE_KEY);
    return value === "light" || value === "dark" ? value : null;
  } catch {
    return null;
  }
}

/** The theme in effect: the saved choice, else the system's. */
export const currentTheme = () => savedTheme() ?? (query.matches ? "dark" : "light");

function apply() {
  const theme = currentTheme();
  const root = document.documentElement;
  root.dataset.theme = theme;
  for (const link of document.querySelectorAll("link[data-hljs-theme]")) {
    link.disabled = link.dataset.hljsTheme !== theme;
  }
  // Safari's bars on the iPhone. From the Home Screen it is .status-bar-color in phone.css.
  document.querySelector('meta[name="theme-color"]').content =
    getComputedStyle(root).getPropertyValue("--bg").trim();
  return theme;
}

/**
 * Applies the theme now and keeps it applied. onChange(theme) runs after every later
 * change (the toggle, or the system setting while nothing is saved).
 */
export function createTheme({ button, onChange }) {
  function refresh() {
    const theme = apply();
    const next = theme === "dark" ? "light" : "dark";
    button.setAttribute("aria-label", `Switch to ${next} mode`);
    button.title = `Switch to ${next} mode (now ${theme})`;
    button.dataset.theme = theme;
    return theme;
  }
  refresh();
  const changed = () => onChange?.(refresh());
  button.addEventListener("click", () => {
    try {
      localStorage.setItem(STORAGE_KEY, currentTheme() === "dark" ? "light" : "dark");
    } catch {
      // Not remembered, but the toggle still works for this session.
    }
    changed();
  });
  query.addEventListener("change", () => {
    if (!savedTheme()) changed();
  });
  return { current: currentTheme };
}
