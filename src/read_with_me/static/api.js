// Helpers for talking to the backend's JSON API.

import { lost, unpaired } from "./connection.js";

/** The error message in a failed response's body, or a generic one. */
export async function errorMessage(response) {
  // The only refusal of this kind: the phone is no longer paired.
  if (response.status === 403) {
    lost();
    return unpaired();
  }
  try {
    const body = await response.json();
    if (typeof body.detail === "string") return body.detail;
  } catch {
    // fall through to the generic message
  }
  return `Something went wrong (HTTP ${response.status}).`;
}
