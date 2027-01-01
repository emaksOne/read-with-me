// Pinch zoom for the book's pages on a phone. pdf.js's viewer component leaves touch
// gestures to the app around it. While the fingers move, the drawn pages are only
// transformed, which is smooth and needs no new canvases; when they lift, pdf.js takes
// the new scale and draws the pages sharply, with the same spot still under the fingers.

const FIT_WIDTH = "page-width";
const MAX_ZOOM = 6; // times fit width
const SNAP = 1.03; // this close to fit width counts as fit width

/** The scale at which the current page fills the container's width. */
export function fitWidthScale(container, pdfViewer) {
  const page = pdfViewer.getPageView(pdfViewer.currentPageNumber - 1);
  return (container.clientWidth / page.width) * page.scale;
}

/** Wires pinch zoom into the viewer's container; fit width is the smallest zoom. */
export function enablePinchZoom(container, pdfViewer) {
  let pinch = null;

  /** The midpoint and distance of the first two fingers on the pages, or null. */
  function fingers(event) {
    const [a, b] = [...event.touches].filter((touch) => container.contains(touch.target));
    if (!b) return null;
    return {
      x: (a.clientX + b.clientX) / 2,
      y: (a.clientY + b.clientY) / 2,
      distance: Math.max(1, Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY)),
    };
  }

  function start(from) {
    const minScale = fitWidthScale(container, pdfViewer);
    const scale = pdfViewer.currentScale;
    const bounds = container.getBoundingClientRect();
    // Zooming out brings in pages from this far outside the screen.
    const reach = bounds.height * Math.max(1, scale / minScale);
    const pages = [];
    let anchor = null; // the page under the fingers, or the nearest one
    let nearest = Infinity;
    for (const div of container.querySelectorAll(".page[data-page-number]")) {
      const rect = div.getBoundingClientRect();
      if (rect.bottom < bounds.top - reach || rect.top > bounds.bottom + reach) continue;
      pages.push(div);
      div.style.transformOrigin = `${from.x - rect.left}px ${from.y - rect.top}px`;
      const distance = Math.max(rect.top - from.y, 0, from.y - rect.bottom);
      if (distance < nearest) {
        nearest = distance;
        anchor = {
          div,
          x: (from.x - rect.left) / rect.width,
          y: (from.y - rect.top) / rect.height,
        };
      }
    }
    pinch = {
      from, to: from, pages, anchor, startScale: scale, scale, minScale,
      scrollLeft: container.scrollLeft, scrollTop: container.scrollTop,
    };
  }

  function move(to) {
    const { from, startScale, minScale } = pinch;
    pinch.to = to;
    pinch.scale = Math.min(
      Math.max((startScale * to.distance) / from.distance, minScale),
      minScale * MAX_ZOOM,
    );
    // A scroll that began with the first finger may still be going on underneath.
    const x = to.x - from.x + container.scrollLeft - pinch.scrollLeft;
    const y = to.y - from.y + container.scrollTop - pinch.scrollTop;
    const transform = `translate(${x}px, ${y}px) scale(${pinch.scale / startScale})`;
    for (const div of pinch.pages) div.style.transform = transform;
  }

  function finish() {
    const { to, pages, anchor, startScale, scale, minScale } = pinch;
    pinch = null;
    for (const div of pages) {
      div.style.transform = "";
      div.style.transformOrigin = "";
    }
    if (!pdfViewer.pdfDocument || !anchor?.div.isConnected) return;
    if (scale <= minScale * SNAP) pdfViewer.currentScaleValue = FIT_WIDTH;
    else if (scale !== startScale) pdfViewer.currentScale = scale;
    const rect = anchor.div.getBoundingClientRect();
    container.scrollLeft += rect.left + anchor.x * rect.width - to.x;
    container.scrollTop += rect.top + anchor.y * rect.height - to.y;
  }

  container.addEventListener(
    "touchstart",
    (event) => {
      if (pinch || !pdfViewer.pdfDocument || !pdfViewer.pagesCount) return;
      const from = fingers(event);
      if (!from) return;
      if (event.cancelable) event.preventDefault();
      start(from);
    },
    { passive: false },
  );
  container.addEventListener(
    "touchmove",
    (event) => {
      if (!pinch) return;
      if (event.cancelable) event.preventDefault();
      const to = fingers(event);
      if (to) move(to);
    },
    { passive: false },
  );
  // On the document: a page redrawn meanwhile must not leave the gesture hanging.
  const lifted = (event) => {
    if (pinch && !fingers(event)) finish();
  };
  document.addEventListener("touchend", lifted);
  document.addEventListener("touchcancel", lifted);
}
