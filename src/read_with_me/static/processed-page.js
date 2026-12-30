// One processed page: its text and its picture, in the form pdf.js works with.
// description is what GET /api/books/{id}/processed-pages/{page} returns.

import "./vendor/pdfjs/pdf.min.mjs"; // defines globalThis.pdfjsLib

const { RenderingCancelledException } = globalThis.pdfjsLib;

const FONT_FAMILY = '"Avenir Next"';
const REGULAR_WEIGHT = 500; // the regular weight is too thin next to the scan
const BOLD_WEIGHT = 700;

// A line that is not redrawn has only a box around its letters. These relate the box to
// the font size, as measured on lines that have both.
const BOX_HEIGHT = 1.2;
const BOX_BELOW_BASELINE = 0.25;

/**
 * A line as consecutive parts { text, x0, x1, bold, baseline, size }: its runs, and between
 * them the spaces and blanks, which are not drawn but belong to the text. aspect is the
 * page's height / width.
 */
function partsOf(line, aspect) {
  const [left, top, right, bottom] = line.box;
  if (line.runs.length === 0) {
    const size = (bottom - top) / BOX_HEIGHT;
    const baseline = bottom - size * BOX_BELOW_BASELINE;
    return [{ text: line.text, x0: left, x1: right, bold: false, baseline, size }];
  }
  const parts = [];
  let end = 0; // of the text covered so far
  for (const run of line.runs) {
    const start = line.text.indexOf(run.text, end);
    if (start > end) {
      const text = line.text.slice(end, start);
      // A blank before the first run may be outside of the line's box.
      const x0 = parts.at(-1)?.x1 ?? Math.min(left, run.x0 - roomFor(text, run, aspect));
      parts.push({ ...run, text, x0, x1: Math.max(x0, run.x0), bold: false });
    }
    if (start >= 0) end = start + run.text.length;
    parts.push(run);
  }
  if (end < line.text.length) {
    const last = parts.at(-1);
    const text = line.text.slice(end);
    const x1 = Math.max(right, last.x1 + roomFor(text, last, aspect));
    parts.push({ ...last, text, x0: last.x1, x1, bold: false });
  }
  return parts;
}

/** About how wide a blank is, as a fraction of the page width. */
const roomFor = (text, { size }, aspect) => text.length * 0.5 * size * aspect;

/** The page's lines as pdf.js text content. view is the page's [left, bottom, right, top]. */
export function textContentOf(description, view) {
  const [left, bottom, right, top] = view;
  const width = right - left;
  const height = top - bottom;
  const items = description.lines.flatMap((line) => {
    const parts = partsOf(line, height / width);
    // Not every reader of the text layer sees line breaks: a space keeps the words apart.
    const last = parts.at(-1);
    if (!line.text.endsWith("-")) parts.push({ ...last, text: " ", x0: last.x1 });
    return parts.map((part, index) => {
      const size = part.size * height;
      return {
        str: part.text,
        dir: "ltr",
        width: (part.x1 - part.x0) * width,
        height: size,
        transform: [size, 0, 0, size, left + part.x0 * width, top - part.baseline * height],
        fontName: part.bold ? "bold" : "regular",
        hasEOL: index === parts.length - 1,
      };
    });
  });
  const style = { ascent: 1, descent: -0.366, vertical: false };
  return {
    items,
    // Names of single faces, so that a letter in the text layer is as wide as the drawn one.
    styles: {
      regular: { ...style, fontFamily: '"AvenirNext-Medium", "Avenir Next"' },
      bold: { ...style, fontFamily: '"AvenirNext-Bold", "Avenir Next"' },
    },
    lang: "pt-PT",
  };
}

function drawRun(context, run, width, height) {
  const weight = run.bold ? BOLD_WEIGHT : REGULAR_WEIGHT;
  context.font = `${run.italic ? "italic " : ""}${weight} ${run.size * height}px ${FONT_FAMILY}`;
  const ink = context.measureText(run.text);
  const inkWidth = ink.actualBoundingBoxLeft + ink.actualBoundingBoxRight;
  if (!(inkWidth > 0)) return;
  context.save();
  context.translate(run.x0 * width, run.baseline * height);
  context.scale(((run.x1 - run.x0) * width) / inkWidth, 1);
  context.fillStyle = run.color;
  context.fillText(run.text, ink.actualBoundingBoxLeft, 0);
  context.restore();
}

/** Draws the page for the options of PDFPageProxy.render(): the whole of it, or the part
 * that a detail canvas shows. */
function drawPage({ canvas, transform, viewport, pageColors }, { description, image }, pdfPage) {
  const { width, height } = viewport;
  const context = canvas.getContext("2d", { alpha: false });
  context.save();
  context.setTransform(...(transform ?? [1, 0, 0, 1, 0, 0]));
  context.imageSmoothingQuality = "high";
  context.textRendering = "geometricPrecision"; // letter widths don't depend on the zoom
  context.drawImage(image, 0, 0, width, height);
  for (const line of description.lines) {
    for (const run of line.runs) drawRun(context, run, width, height);
  }
  context.restore();
  if (pageColors) {
    // What pdf.js does to a page in the dark theme, so both views get the same colors.
    context.save();
    context.filter = pdfPage.filterFactory.addHCMFilter(
      pageColors.foreground, pageColors.background,
    );
    context.drawImage(canvas, 0, 0);
    context.restore();
  }
}

/**
 * Draws a processed page in place of pdfPage.render(options), and returns the same kind of
 * task. loading resolves to { description, image }; if it fails, renderScan(options), the
 * page's own render, draws the scan.
 */
export function renderProcessedPage(pdfPage, options, loading, renderScan) {
  const { promise, resolve, reject } = Promise.withResolvers();
  let scanTask = null;
  let settled = false;
  const task = {
    promise,
    onContinue: null,
    onFrame: null,
    onError: null,
    cancel(extraDelay = 0) {
      if (settled) return;
      settled = true;
      scanTask?.cancel(extraDelay);
      const error = new RenderingCancelledException("Rendering cancelled", extraDelay);
      reject(error);
      task.onError?.(error);
    },
  };
  async function draw() {
    const page = await loading.catch(() => null);
    if (settled) return;
    if (page) {
      drawPage(options, page, pdfPage);
    } else {
      scanTask = renderScan(options);
      await scanTask.promise;
    }
  }
  draw().then(
    () => {
      settled = true;
      resolve();
    },
    (error) => {
      settled = true;
      reject(error);
    },
  );
  return task;
}
