// A picture from the book on the whole screen of a phone, to zoom and pan. It lies over
// everything else, so closing it leaves the book exactly as it was.

import { dataArrived, lost, onReturn } from "./connection.js";
import { drawMarks } from "./text-highlights.js";

const MAX_ZOOM = 8; // times the size at which it fits the screen
const DOUBLE_TAP_ZOOM = 3;
const SNAP = 1.03; // this close to fitting counts as fitting
const DOUBLE_TAP_MS = 320;
const DOUBLE_TAP_REACH = 32; // px between the two taps
const TAP_REACH = 10; // px a finger may move in a tap

const clamp = (value, low, high) => Math.min(Math.max(value, low), high);

/**
 * Creates the view, closed. Returns { open(picture), mark(marks), close(), picture, actions }:
 * mark() shows highlights on the open picture (see drawMarks) in place of earlier ones; picture is
 * what open() was given, or null while closed: { page, label, width, height, screenUrl,
 * zoomUrl, … }. actions is an element beside the picture, never over it, for buttons about
 * it. onOpen() runs when a picture was opened.
 */
export function createPictureView({ onOpen }) {
  const view = document.createElement("div");
  view.className = "picture-view";
  view.hidden = true;
  view.setAttribute("role", "dialog");
  view.setAttribute("aria-modal", "true");
  const header = document.createElement("header");
  header.className = "picture-view-header";
  const title = document.createElement("h2");
  title.id = "picture-view-title";
  view.setAttribute("aria-labelledby", title.id);
  const closeButton = document.createElement("button");
  closeButton.type = "button";
  closeButton.className = "icon-button";
  closeButton.textContent = "✕";
  closeButton.setAttribute("aria-label", "Close picture");
  header.append(title, closeButton);
  const stage = document.createElement("div");
  stage.className = "picture-view-stage";
  const image = document.createElement("img");
  image.draggable = false;
  const marks = document.createElement("div");
  marks.className = "picture-marks";
  stage.append(image, marks);
  const actions = document.createElement("div");
  actions.className = "picture-view-actions";
  view.append(header, stage, actions);
  document.body.append(view);

  const shell = document.querySelector(".shell");
  let picture = null;
  let sharp = null; // the zoom picture while it loads
  let openedBy = null;
  let zoom = 1;
  // The middle of the screen, as a fraction of the picture.
  let center = { x: 0.5, y: 0.5 };
  const fingers = new Map(); // pointer id → { x, y }
  let moved = false; // whether the fingers on the screen did more than tap
  let pressedAt = null;
  let lastTap = null; // { x, y, time }

  // The picture's size when it just fits, in CSS px.
  function fitted() {
    const width = stage.clientWidth;
    const height = stage.clientHeight;
    const scale = Math.min(width / picture.width, height / picture.height);
    return { width: picture.width * scale, height: picture.height * scale };
  }

  // Sized rather than transformed: that way Safari always draws it sharply.
  function draw() {
    if (!picture || !stage.clientWidth) return;
    const fit = fitted();
    const along = (size, room, at) => {
      if (size <= room) return { start: (room - size) / 2, at: 0.5 };
      const start = clamp(room / 2 - at * size, room - size, 0);
      return { start, at: (room / 2 - start) / size };
    };
    const width = fit.width * zoom;
    const height = fit.height * zoom;
    const x = along(width, stage.clientWidth, center.x);
    const y = along(height, stage.clientHeight, center.y);
    center = { x: x.at, y: y.at };
    for (const { style } of [image, marks]) {
      style.width = `${width}px`;
      style.height = `${height}px`;
      style.left = `${x.start}px`;
      style.top = `${y.start}px`;
    }
  }

  /** Changes the zoom, moving what is at one point of the stage to another. */
  function zoomTo(next, from, to = from) {
    const fit = fitted();
    const bounds = stage.getBoundingClientRect();
    const fraction = (position, size, room, at) => at + (position - room / 2) / size;
    const point = {
      x: fraction(from.x - bounds.left, fit.width * zoom, bounds.width, center.x),
      y: fraction(from.y - bounds.top, fit.height * zoom, bounds.height, center.y),
    };
    zoom = clamp(next, 1, MAX_ZOOM);
    center = {
      x: point.x - (to.x - bounds.left - bounds.width / 2) / (fit.width * zoom),
      y: point.y - (to.y - bounds.top - bounds.height / 2) / (fit.height * zoom),
    };
    draw();
  }

  /** The middle of the fingers and how far apart they are. */
  function grip() {
    const [a, b = a] = [...fingers.values()];
    return {
      x: (a.x + b.x) / 2, y: (a.y + b.y) / 2, spread: Math.max(1, Math.hypot(a.x - b.x, a.y - b.y)),
    };
  }

  stage.addEventListener("pointerdown", (event) => {
    if (fingers.size === 2) return;
    event.preventDefault();
    stage.setPointerCapture(event.pointerId);
    if (fingers.size === 0) {
      moved = false;
      pressedAt = { x: event.clientX, y: event.clientY };
    } else {
      moved = true;
    }
    fingers.set(event.pointerId, { x: event.clientX, y: event.clientY });
  });

  stage.addEventListener("pointermove", (event) => {
    if (!fingers.has(event.pointerId)) return;
    const point = { x: event.clientX, y: event.clientY };
    if (!moved && Math.hypot(point.x - pressedAt.x, point.y - pressedAt.y) < TAP_REACH) return;
    moved = true;
    const before = grip();
    fingers.set(event.pointerId, point);
    const after = grip();
    zoomTo(fingers.size === 2 ? (zoom * after.spread) / before.spread : zoom, before, after);
  });

  function lift(event) {
    if (!fingers.delete(event.pointerId) || fingers.size > 0) return;
    if (zoom < SNAP && zoom !== 1) {
      zoom = 1;
      draw();
    }
    if (event.type !== "pointerup" || moved) {
      lastTap = null;
      return;
    }
    const tap = { x: event.clientX, y: event.clientY, time: event.timeStamp };
    const isSecond =
      lastTap !== null && tap.time - lastTap.time < DOUBLE_TAP_MS &&
      Math.hypot(tap.x - lastTap.x, tap.y - lastTap.y) < DOUBLE_TAP_REACH;
    lastTap = isSecond ? null : tap;
    if (isSecond) zoomTo(zoom > 1 ? 1 : DOUBLE_TAP_ZOOM, tap);
  }
  stage.addEventListener("pointerup", lift);
  stage.addEventListener("pointercancel", lift);

  new ResizeObserver(draw).observe(stage); // also when the phone is turned

  /** Replaces the picture from the page, which is there at once, with a sharper one. */
  function sharpen() {
    const shown = picture;
    const next = new Image();
    sharp = next;
    next.onload = () => {
      dataArrived();
      if (picture !== shown || sharp !== next) return;
      sharp = null;
      image.src = next.src;
    };
    next.onerror = () => {
      if (picture === shown) lost(); // the one from the page stays
    };
    next.src = shown.zoomUrl;
  }
  onReturn(() => {
    if (picture && sharp) sharpen();
  });

  function open(opened) {
    picture = opened;
    openedBy = document.activeElement;
    title.textContent = `${picture.label}, page ${picture.page}`;
    image.alt = picture.label;
    image.src = picture.screenUrl;
    zoom = 1;
    center = { x: 0.5, y: 0.5 };
    fingers.clear();
    lastTap = null;
    view.hidden = false;
    shell.inert = true;
    closeButton.focus({ preventScroll: true });
    onOpen();
    draw();
    sharpen();
  }

  function close() {
    if (!picture) return;
    picture = null;
    sharp = null;
    view.hidden = true;
    shell.inert = false;
    image.removeAttribute("src"); // frees a large picture
    marks.replaceChildren();
    if (openedBy?.isConnected) openedBy.focus({ preventScroll: true });
    openedBy = null;
  }

  closeButton.addEventListener("click", close);
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") close();
  });

  return {
    open,
    mark: (shown) => drawMarks(marks, shown),
    close,
    actions,
    get picture() {
      return picture;
    },
  };
}
