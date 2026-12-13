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
