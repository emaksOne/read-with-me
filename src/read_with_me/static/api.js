// Helpers for talking to the backend's JSON API.

/** The error message in a failed response's body, or a generic one. */
export async function errorMessage(response) {
  try {
    const body = await response.json();
    if (typeof body.detail === "string") return body.detail;
  } catch {
    // fall through to the generic message
  }
  return `Something went wrong (HTTP ${response.status}).`;
}

/** message, and when the usage limit resets if resetAt says so. */
export function withResetTime(message, resetAt) {
  const resets = resetAt ? resetTime(resetAt) : null;
  return resets ? `${message} It resets at ${resets}.` : message;
}

/** The moment in the reader's time zone: the time alone if it is today. */
function resetTime(iso) {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return null;
  const time = date.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  if (date.toDateString() === new Date().toDateString()) return time;
  return `${date.toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" })}, ${time}`;
}
