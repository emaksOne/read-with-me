// The book's highlights in text mode, read-only: colours the words and pictures of the pages
// shown. Highlights are made on the PDF page; the Mac finds the words they are on
// (text_mode_api.py). Only colours change here, never the size of anything, so the text
// stays where it is, also when the highlights change on the Mac meanwhile.

import { errorMessage } from "./api.js";
import { lost, onReturn } from "./connection.js";

// Black lines stay easy to see on a colour at least this light (relative luminance).
const LIGHT_ENOUGH = 0.3;

const channels = (color) => [1, 3, 5].map((at) => Number.parseInt(color.slice(at, at + 2), 16));

function luminance(rgb) {
  const [r, g, b] = rgb.map((value) => {
    const part = value / 255;
    return part <= 0.04045 ? part / 12.92 : ((part + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

/** Black or white, whichever is easier to read on the colour. */
const inkOn = (color) => (luminance(channels(color)) > 0.179 ? "#000" : "#fff");

/** The colour for a picture, whose ink stays black: a dark one is made lighter. */
function pictureColor(color) {
  const rgb = channels(color);
  let mixed = rgb;
  for (let white = 0.05; luminance(mixed) < LIGHT_ENOUGH; white += 0.05) {
    mixed = rgb.map((value) => Math.round(value + (255 - value) * white));
  }
  return `rgb(${mixed.join(" ")})`;
}

function paint(element, color) {
  element.classList.toggle("highlighted", !!color);
  element.style.setProperty("--mark", color ?? "");
  element.style.setProperty("--mark-ink", color ? inkOn(color) : "");
}

/** The element around the space between two items next to each other, or null if they have
 *  none: they are glued, or a line of code or a block ends there. */
function gapBetween(element, next, { create }) {
  const between = element?.nextSibling;
  if (!between || between.nextSibling !== next) return null;
  if (between.nodeType === Node.ELEMENT_NODE) {
    return between.classList.contains("gap") ? between : null;
  }
  if (!create || between.data.includes("\n")) return null;
  const gap = document.createElement("span");
  gap.className = "gap";
  between.replaceWith(gap);
  gap.append(between);
  return gap;
}

/** Draws marks, [{ color, boxes }] with boxes in fractions of the picture, into a layer of
 *  the picture's size that lies over it. Later ones cover earlier ones. */
export function drawMarks(layer, marks) {
  layer.replaceChildren(
    ...marks.flatMap(({ color, boxes }) =>
      boxes.map(([x, y, width, height]) => {
        const mark = document.createElement("span");
        mark.style.left = `${x * 100}%`;
        mark.style.top = `${y * 100}%`;
        mark.style.width = `${width * 100}%`;
        mark.style.height = `${height * 100}%`;
        mark.style.background = pictureColor(color);
        return mark;
      }),
    ),
  );
}

/** Colours a page's items. Where highlights overlap the newest one shows, which is the one
 *  a click finds on the Mac. */
function paintPage(items, highlights) {
  const colors = new Map(); // item → colour
  const gaps = new Map(); // item before the gap → colour
  const marks = new Map(); // item → [{ color, boxes }]
  for (const { color, runs, pictures } of highlights) { // the newest comes last
    for (const [first, last] of runs) {
      for (let item = first; item <= last; item++) {
        colors.set(item, color);
        if (item < last) gaps.set(item, color);
      }
    }
    for (const { item, boxes } of pictures) {
      marks.set(item, [...(marks.get(item) ?? []), { color, boxes }]);
    }
  }
  items.forEach(({ element, kind, layer }, index) => {
    const color = colors.get(index);
    if (kind === "word") {
      if (color || element.classList.contains("highlighted")) paint(element, color);
    } else {
      drawMarks(layer, color ? [{ color, boxes: [[0, 0, 1, 1]] }] : marks.get(index) ?? []);
    }
    const gapColor = gaps.get(index);
    // A picture inside a line is in a frame, which is what stands next to the gap.
    const outer = (item) => item?.layer?.parentElement ?? item?.element;
    const gap = gapBetween(outer(items[index]), outer(items[index + 1]), { create: !!gapColor });
    if (gap) paint(gap, gapColor);
  });
}

/**
 * Creates the highlights of the open book. onChange(page) runs when a page got other ones.
 * Returns:
 *   show(bookId, { page, element, items, version })
 *                    colours a page that was just built, from now until it is off the document
 *   refreshVisible() asks the Mac whether the highlights on the screen have changed
 *   marksOn(page, pictureId)  what is on a large picture, for drawMarks()
 *   clear()          forgets the book
 */
export function createTextHighlights({ onChange }) {
  let bookId = null;
  const known = new Map(); // page → its highlights as the Mac last gave them: { version, … }
  const shown = new Map(); // page → what show() was given
  const asking = new Map(); // page → AbortController

  function apply(page) {
    const built = shown.get(page);
    const answer = known.get(page);
    if (!built || !answer) return;
    // Numbers that are for another conversion would colour the wrong words.
    const fits = answer.version === null || answer.version === built.version;
    paintPage(built.items, fits ? answer.highlights : []);
  }

  async function ask(page) {
    const request = new AbortController();
    asking.get(page)?.abort();
    asking.set(page, request);
    try {
      const response = await fetch(`/api/books/${bookId}/text-mode/pages/${page}/highlights`, {
        signal: request.signal,
      });
      if (!response.ok) throw new Error(await errorMessage(response));
      const answer = await response.json();
      if (request.signal.aborted) return;
      if (JSON.stringify(answer) === JSON.stringify(known.get(page))) return;
      known.set(page, answer);
      apply(page);
      onChange(page);
    } catch (error) {
      if (request.signal.aborted) return;
      // The book stays readable without them, and the next refresh tries again.
      if (error instanceof TypeError) lost();
      else console.error(error);
    } finally {
      if (asking.get(page) === request) asking.delete(page);
    }
  }

  function forgetDropped() {
    for (const [page, { element }] of shown) if (!element.isConnected) shown.delete(page);
  }

  function refreshAll() {
    forgetDropped();
    for (const page of shown.keys()) ask(page);
  }
  // Coming back to the app. What was asked before iOS put it to sleep may never be answered,
  // so it is asked again, and once more if the Mac was away.
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) refreshAll();
  });
  onReturn(refreshAll);

  return {
    show(forBook, built) {
      bookId = forBook;
      forgetDropped();
      shown.set(built.page, built);
      apply(built.page); // at once, as far as they are known
      ask(built.page);
    },
    refreshVisible() {
      for (const [page, { element }] of shown) {
        const { top, bottom } = element.getBoundingClientRect();
        if (bottom > 0 && top < window.innerHeight && !asking.has(page)) ask(page);
      }
    },
    marksOn(page, pictureId) {
      const index = shown.get(page)?.items.findIndex(({ id }) => id === pictureId) ?? -1;
      const answer = known.get(page);
      if (index < 0 || !answer || answer.version !== shown.get(page).version) return [];
      return answer.highlights.flatMap(({ color, runs, pictures }) => {
        // Inside a line, a picture is coloured as a whole, like a word.
        if (runs.some(([first, last]) => first <= index && index <= last)) {
          return [{ color, boxes: [[0, 0, 1, 1]] }];
        }
        return pictures.filter(({ item }) => item === index).map(({ boxes }) => ({ color, boxes }));
      });
    },
    clear() {
      for (const request of asking.values()) request.abort();
      asking.clear();
      known.clear();
      shown.clear();
      bookId = null;
    },
  };
}
