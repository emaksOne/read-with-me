// Selecting a region of the open book's pages by dragging over them: for a screenshot, and
// for the area of a processed page to fix.

import { createButton } from "./ui.js";

// A drag shorter than this (in CSS px, either way) is a click, not a region.
const MIN_REGION = 4;
// An area of a page must be at least this wide and high, as a fraction of the page. The
// server refuses smaller ones.
const MIN_AREA_SIDE = 0.005;

/** The overlap of two DOMRect-likes, or null if they don't overlap. */
function intersect(a, b) {
  const left = Math.max(a.left, b.left);
  const top = Math.max(a.top, b.top);
  const right = Math.min(a.right, b.right);
  const bottom = Math.min(a.bottom, b.bottom);
  return right > left && bottom > top
    ? { left, top, right, bottom, width: right - left, height: bottom - top }
    : null;
}

/** The pages that the region (in viewport coordinates) touches, as { pageDiv, page, overlap },
 * and the one with the largest part of it. */
function pagesIn(container, region) {
  const pages = [];
  for (const pageDiv of container.querySelectorAll(".page[data-page-number]")) {
    const overlap = intersect(pageDiv.getBoundingClientRect(), region);
    if (!overlap) continue;
    pages.push({ pageDiv, page: Number.parseInt(pageDiv.dataset.pageNumber, 10), overlap });
  }
  const size = ({ overlap }) => overlap.width * overlap.height;
  const largest = pages.reduce((a, b) => (a && size(a) >= size(b) ? a : b), null);
  return { pages, largest };
}

/**
 * Crops the region (in viewport coordinates) from the rendered page canvases at device
 * pixel ratio. Resolves to { image: PNG Blob, page } with the page that covers most of
 * the region, or null if it covers no page.
 */
export async function cropRegion(container, region) {
  const { pages, largest } = pagesIn(container, region);
  if (!largest) return null;
  const scale = window.devicePixelRatio || 1;
  const out = document.createElement("canvas");
  out.width = Math.max(1, Math.round(region.width * scale));
  out.height = Math.max(1, Math.round(region.height * scale));
  const context = out.getContext("2d");
  // Shows between pages, and wherever a page is not drawn yet.
  context.fillStyle = "#ffffff";
  context.fillRect(0, 0, out.width, out.height);
  for (const { pageDiv } of pages) {
    // In DOM order: a sharper detail canvas pdf.js adds at high zoom is drawn last, on top.
    for (const canvas of pageDiv.querySelectorAll(".canvasWrapper canvas")) {
      const bounds = canvas.getBoundingClientRect();
      const part = canvas.width && canvas.height && bounds.width ? intersect(bounds, region) : null;
      if (!part) continue;
      const toCanvasX = canvas.width / bounds.width;
      const toCanvasY = canvas.height / bounds.height;
      context.drawImage(
        canvas,
        (part.left - bounds.left) * toCanvasX,
        (part.top - bounds.top) * toCanvasY,
        part.width * toCanvasX,
        part.height * toCanvasY,
        (part.left - region.left) * scale,
        (part.top - region.top) * scale,
        part.width * scale,
        part.height * scale,
      );
    }
  }
  const image = await new Promise((resolve) => out.toBlob(resolve, "image/png"));
  if (!image) throw new Error("The browser could not encode the screenshot.");
  return { image, page: largest.page };
}

/** Where the page itself is in the viewport: its element without the border. */
function paperOf(pageDiv) {
  const rect = pageDiv.getBoundingClientRect();
  const left = rect.left + pageDiv.clientLeft;
  const top = rect.top + pageDiv.clientTop;
  const width = rect.width - 2 * pageDiv.clientLeft;
  const height = rect.height - 2 * pageDiv.clientTop;
  return { left, top, width, height, right: left + width, bottom: top + height };
}

/**
 * The region as an area of one page, the one with the larger part of it: { pageDiv, page, box }.
 * box is [left, top, right, bottom] in fractions of the page, cut at its edge. null if
 * the region is on no page, or hardly.
 */
export function areaOfPage(container, region) {
  const { largest } = pagesIn(container, region);
  if (!largest) return null;
  const { pageDiv, page } = largest;
  const paper = paperOf(pageDiv);
  const part = intersect(paper, region);
  if (!part) return null;
  // Rounding must not put an edge outside of the page.
  const fraction = (value) => Math.min(Math.max(value, 0), 1);
  const box = [
    fraction((part.left - paper.left) / paper.width),
    fraction((part.top - paper.top) / paper.height),
    fraction((part.right - paper.left) / paper.width),
    fraction((part.bottom - paper.top) / paper.height),
  ];
  const isLargeEnough = Math.min(box[2] - box[0], box[3] - box[1]) >= MIN_AREA_SIDE;
  return isLargeEnough ? { pageDiv, page, box } : null;
}

/**
 * An overlay over the viewer (stage) where the reader drags a rectangle. The pages still
 * scroll under it. There is one selection at a time.
 *
 * start({ hint, onRegion }) resolves to what the selection ends with, or to null if it is
 * cancelled: by Escape, cancel() or another start(). onRegion(region) runs after each drag,
 * with the region in viewport coordinates. The selection ends with what it returns or
 * resolves to; with null it goes on. If it fails, so does start().
 *
 * Meanwhile mark({ pageDiv, box, confirmLabel, value }) keeps an area of a page marked, until
 * the reader drags again, with a button to end the selection with value and one to cancel.
 * setHint(text) changes the hint.
 */
export function createRegionSelect(stage, container) {
  const overlay = document.createElement("div");
  overlay.className = "capture-overlay";
  overlay.hidden = true;
  const hint = document.createElement("p");
  hint.className = "capture-hint";
  const dragBox = document.createElement("div");
  dragBox.className = "capture-box";
  dragBox.hidden = true;
  const markBox = document.createElement("div");
  markBox.className = "capture-box";
  const actions = document.createElement("div");
  actions.className = "capture-actions";
  overlay.append(hint, dragBox, markBox, actions);
  stage.append(overlay);

  let selection = null; // the one in progress: { onRegion, resolve, reject }
  let origin = null; // where the drag started
  let marked = null; // { pageDiv, box }

  // Marking ---------------------------------------------------------------------------------

  /** Keeps the mark on its place of the page, and its buttons beside it and in sight. */
  function placeMark() {
    // Not while the reader drags another region.
    const isShown = marked !== null && dragBox.hidden;
    markBox.hidden = !isShown;
    actions.hidden = !isShown;
    if (!isShown) return;
    const bounds = overlay.getBoundingClientRect();
    const paper = paperOf(marked.pageDiv);
    const [x0, y0, x1, y1] = marked.box;
    const left = paper.left + x0 * paper.width - bounds.left;
    const top = paper.top + y0 * paper.height - bounds.top;
    const right = paper.left + x1 * paper.width - bounds.left;
    const bottom = paper.top + y1 * paper.height - bounds.top;
    showBox(markBox, { left, top, width: right - left, height: bottom - top });
    const within = (value, size, room) => Math.max(8, Math.min(value, room - size - 8));
    const { offsetWidth, offsetHeight } = actions;
    const below = bottom + 6;
    const fitsBelow = below + offsetHeight + 8 <= bounds.height;
    const y = fitsBelow ? below : top - offsetHeight - 6;
    actions.style.left = `${within(right - offsetWidth, offsetWidth, bounds.width)}px`;
    actions.style.top = `${within(y, offsetHeight, bounds.height)}px`;
  }

  function showBox(element, { left, top, width, height }) {
    element.style.left = `${left}px`;
    element.style.top = `${top}px`;
    element.style.width = `${width}px`;
    element.style.height = `${height}px`;
  }

  // Zooming resizes the page; it also changes when the panes around the viewer are resized.
  const sizes = new ResizeObserver(placeMark);
  container.addEventListener("scroll", placeMark);

  function clearMark() {
    marked = null;
    sizes.disconnect();
    placeMark();
  }

  function mark({ pageDiv, box, confirmLabel, value }) {
    if (!selection) return;
    clearMark();
    marked = { pageDiv, box };
    sizes.observe(pageDiv);
    sizes.observe(overlay);
    const confirm = createButton(confirmLabel, () => end(value));
    confirm.classList.add("primary");
    actions.replaceChildren(confirm, createButton("Cancel", () => end(null)));
    placeMark();
    confirm.focus({ preventScroll: true });
  }

  // The selection -------------------------------------------------------------------------

  /** Leaves the selection; returns it if there was one. */
  function leave() {
    const left = selection;
    selection = null;
    origin = null;
    overlay.hidden = true;
    dragBox.hidden = true;
    clearMark();
    document.removeEventListener("keydown", onKeyDown, true);
    return left;
  }

  const end = (result) => leave()?.resolve(result);

  function onKeyDown(event) {
    if (event.key !== "Escape") return;
    // Escape here only leaves the selection.
    event.preventDefault();
    event.stopPropagation();
    end(null);
  }

  function regionTo(event) {
    const left = Math.min(origin.x, event.clientX);
    const top = Math.min(origin.y, event.clientY);
    const right = Math.max(origin.x, event.clientX);
    const bottom = Math.max(origin.y, event.clientY);
    return { left, top, right, bottom, width: right - left, height: bottom - top };
  }

  const isClick = (region) => region.width < MIN_REGION || region.height < MIN_REGION;

  overlay.addEventListener("pointerdown", (event) => {
    if (event.button !== 0 || actions.contains(event.target)) return;
    event.preventDefault();
    overlay.setPointerCapture(event.pointerId);
    origin = { x: event.clientX, y: event.clientY };
  });
  overlay.addEventListener("pointermove", (event) => {
    if (!origin) return;
    const region = regionTo(event);
    const bounds = overlay.getBoundingClientRect();
    const { width, height } = region;
    dragBox.hidden = isClick(region);
    showBox(dragBox, {
      left: region.left - bounds.left, top: region.top - bounds.top, width, height,
    });
    placeMark();
  });
  overlay.addEventListener("pointerup", async (event) => {
    if (!origin) return;
    const region = regionTo(event);
    origin = null;
    dragBox.hidden = true;
    if (isClick(region)) {
      placeMark(); // a click: keep what there is
      return;
    }
    clearMark();
    const current = selection;
    try {
      const result = await current.onRegion(region);
      if (selection === current && result != null) end(result);
    } catch (error) {
      if (selection === current) leave();
      current.reject(error);
    }
  });
  overlay.addEventListener("pointercancel", () => {
    origin = null;
    dragBox.hidden = true;
    placeMark();
  });
  // The pages still scroll under the overlay.
  overlay.addEventListener(
    "wheel",
    (event) => {
      event.preventDefault();
      container.scrollBy(event.deltaX, event.deltaY);
    },
    { passive: false },
  );

  return {
    start({ hint: text, onRegion }) {
      end(null);
      hint.textContent = text;
      overlay.hidden = false;
      document.addEventListener("keydown", onKeyDown, true);
      return new Promise((resolve, reject) => {
        selection = { onRegion, resolve, reject };
      });
    },
    mark,
    setHint(text) {
      hint.textContent = text;
    },
    cancel: () => end(null),
  };
}
