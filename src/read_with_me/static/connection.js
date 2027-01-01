// The phone's link to the Mac. While the page is visible on a phone it sends a heartbeat,
// which keeps the Mac awake, and it owns the bar at the top of the page: the message that
// the Mac can't be reached, or the notice that it may go to sleep soon. When the Mac is
// back, every part of the page that lost something loads it again (onReturn).
// The server says whether this is a phone. In the Mac's own browser all of this is off.

const HEARTBEAT_MS = 15_000;
const TIMEOUT_MS = 4_000; // a sleeping Mac doesn't refuse, it just never answers
const RETRY_MS = 3_000;
const RECHECK_MS = 1_000;
// Between two rounds of loading again, in case one request fails while the Mac answers.
const RETURN_GAP_MS = 5_000;
// One failure can be an aborted request or a connection iOS dropped while locked.
const FAILURES_TO_SAY_SO = 2;
// Hidden for longer than this, iOS may have cut whatever was loading.
const LONG_HIDDEN_MS = 5_000;
const NOTICE_SECONDS = 10 * 60;
const DISMISSED_KEY = "read-with-me.dismissed-sleep-notice";

const APP_UNREACHABLE = "the app is not reachable.";
const MAC_UNREACHABLE = "your Mac is asleep or phone mode is off.";
const UNPAIRED = "This phone is no longer paired. Close this page and open it again to pair it.";

let started = false;
let isPhone = null; // null until the server has said
let problem = null; // null, "unreachable" or "unpaired"
let failures = 0;
// Something may have failed to load since the last time the listeners were told.
let missed = false;
// Requests sent before this may never be answered: the phone was locked, or got no answer.
let lostBefore = -Infinity;
let awakeUntil = null; // set while the notice is due
let dismissed = null;
let timer = 0;
let due = Infinity; // when the next heartbeat goes out
let beating = null; // the AbortController of the heartbeat on its way
let hiddenSince = null;
let lastReturn = -Infinity;
let lastData = -Infinity;
const listeners = new Set();
const errorBoxes = new Set();

/** The end of a "Could not …: " message about a request that got no answer. */
export const unreachable = () => (isPhone ? MAC_UNREACHABLE : APP_UNREACHABLE);

/**
 * Whether a request failed because no answer came. fetch() reports that as a TypeError, and as
 * an AbortError if it was given up: Safari drops the reason given to abort().
 */
export const gotNoAnswer = (error) => error instanceof TypeError || error.name === "AbortError";

/** Why a request failed, fit to show. Without an answer, it also has the Mac checked soon. */
export function failure(error) {
  if (!gotNoAnswer(error)) return error.message;
  lost();
  return unreachable();
}

/** A signal that ends a request like one without an answer, if it takes longer than this. */
export function noAnswerAfter(ms) {
  const controller = new AbortController();
  setTimeout(() => controller.abort(), ms);
  return controller.signal;
}

/** The message for a request refused because this phone isn't paired (HTTP 403). */
export const unpaired = () => UNPAIRED;

/** Tells that a request got no answer, or was refused as unpaired: checks the Mac soon. */
export function lost() {
  if (isPhone === false) return;
  missed = true;
  if (!started || document.hidden || problem || beating) return;
  failures = Math.max(failures, 1);
  const wait = Math.max(RECHECK_MS, lastReturn + RETURN_GAP_MS - performance.now());
  if (performance.now() + wait < due) schedule(wait);
}

/**
 * Tells that data from the Mac is arriving. Browsers open few connections at once, so
 * while a large book loads the heartbeat may have to wait for its turn.
 */
export function dataArrived() {
  lastData = performance.now();
}

/**
 * Runs listener({ wasAway, lostBefore }) when the Mac answers again after something may have
 * failed. wasAway: the Mac was away for sure, so requests still waiting are lost. lostBefore:
 * requests sent before this time (of performance.now()) may be lost, also if it wasn't away.
 */
export function onReturn(listener) {
  listeners.add(listener);
}

/** A message about the Mac being unreachable leaves this box when the Mac is back. */
export function clearOnReturn(box) {
  errorBoxes.add(box);
}

function clearErrorBoxes() {
  for (const box of errorBoxes) {
    const stale = [APP_UNREACHABLE, MAC_UNREACHABLE, UNPAIRED].some((text) =>
      box.textContent.includes(text),
    );
    if (!stale) continue;
    box.textContent = "";
    box.hidden = true;
  }
}

// The bar -------------------------------------------------------------------

// The phone layout is fixed to the screen: phone.css makes room by --message-bar.
const bar = document.createElement("div");
bar.className = "connection-bar";
bar.hidden = true;
const barText = document.createElement("p");
barText.setAttribute("role", "status");
const closeButton = document.createElement("button");
closeButton.type = "button";
closeButton.className = "icon-button";
closeButton.textContent = "✕";
closeButton.setAttribute("aria-label", "Dismiss");
closeButton.addEventListener("click", () => {
  dismissed = awakeUntil;
  try {
    sessionStorage.setItem(DISMISSED_KEY, dismissed);
  } catch {
    // Storage unavailable: a reload just shows the notice again.
  }
  render();
});
bar.append(barText, closeButton);

function barMessage() {
  if (problem === "unpaired") return UNPAIRED;
  if (problem === "unreachable") return "Your Mac is asleep or phone mode is off.";
  if (awakeUntil === null || awakeUntil === dismissed) return "";
  const time = new Date(awakeUntil).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  return `Your Mac may go to sleep after ${time}.`;
}

function render() {
  const message = barMessage();
  if (barText.textContent !== message) barText.textContent = message;
  bar.classList.toggle("problem", problem !== null);
  closeButton.hidden = problem !== null;
  bar.hidden = !message;
  document.documentElement.classList.toggle("has-message-bar", !!message);
}

new ResizeObserver(() => {
  document.documentElement.style.setProperty("--message-bar", `${bar.offsetHeight}px`);
}).observe(bar);

// The heartbeat -------------------------------------------------------------

function schedule(delay) {
  clearTimeout(timer);
  due = performance.now() + delay;
  timer = setTimeout(beat, delay);
}

/** Forgets the heartbeat on its way, if any: how it ends says nothing any more. */
function pause() {
  clearTimeout(timer);
  due = Infinity;
  beating?.abort();
  beating = null;
  failures = 0;
}

async function beat() {
  if (isPhone === false || document.hidden) return;
  clearTimeout(timer);
  beating?.abort();
  const mine = new AbortController();
  beating = mine;
  const timeout = setTimeout(() => mine.abort(), TIMEOUT_MS);
  let response = null;
  let answer = null;
  try {
    response = await fetch("/api/phone/heartbeat", {
      method: "POST", priority: "high", signal: mine.signal,
    });
    if (response.ok) answer = await response.json();
  } catch {
    response = null;
  }
  clearTimeout(timeout);
  if (beating !== mine) return; // replaced, or the page was hidden meanwhile
  beating = null;

  if (response === null && performance.now() - lastData < TIMEOUT_MS) {
    failures = 0;
    schedule(RECHECK_MS);
  } else if (response === null) {
    failures += 1;
    missed = true;
    lostBefore = performance.now();
    if (isPhone && failures >= FAILURES_TO_SAY_SO) problem = "unreachable";
    schedule(problem ? RETRY_MS : RECHECK_MS);
  } else if (response.status === 403) {
    isPhone = true; // the Mac itself is never refused
    failures = 0;
    missed = true;
    problem = "unpaired";
    schedule(RETRY_MS);
  } else {
    reached(answer);
  }
  render();
}

function reached(answer) {
  failures = 0;
  if (answer) {
    isPhone = answer.phone;
    awakeUntil =
      answer.phone && answer.seconds_left <= NOTICE_SECONDS ? answer.awake_until : null;
  }
  const wasAway = problem !== null;
  problem = null;
  if (isPhone !== false) schedule(HEARTBEAT_MS);
  if (!missed) return;
  missed = false;
  lastReturn = performance.now();
  clearErrorBoxes();
  const event = { wasAway, lostBefore };
  lostBefore = -Infinity;
  for (const listener of listeners) listener(event);
}

/** Puts the bar on the page and starts the heartbeat. */
export function watchConnection() {
  started = true;
  try {
    dismissed = sessionStorage.getItem(DISMISSED_KEY);
  } catch {
    // Storage unavailable: nothing was dismissed.
  }
  document.body.prepend(bar);
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) {
      hiddenSince = Date.now();
      pause();
      return;
    }
    if (hiddenSince !== null && Date.now() - hiddenSince > LONG_HIDDEN_MS) {
      missed = true;
      lostBefore = performance.now();
    }
    hiddenSince = null;
    beat();
  });
  // Leaving the page aborts its requests; coming back to it from the history starts again.
  window.addEventListener("pagehide", pause);
  window.addEventListener("pageshow", (event) => {
    if (event.persisted) beat();
  });
  window.addEventListener("online", beat);
  beat();
}
