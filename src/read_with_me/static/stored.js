// What this browser remembers between visits. Storage can be unavailable: then nothing is
// remembered, and nothing breaks.

/** The remembered text, or null. */
export function stored(key) {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

export function store(key, value) {
  try {
    localStorage.setItem(key, value);
  } catch {
    // It just isn't remembered.
  }
}
