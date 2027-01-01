// A long scroll of pages whose heights aren't known until they are filled. Only the pages
// near the screen are elements; empty space stands for the others. iOS Safari doesn't keep
// the text in place when something above it changes, so this does:
//
// - While the reader scrolls, a page that turns out taller or shorter above the screen only
//   changes the space above all pages. The scroll position isn't touched, which would stop
//   Safari's momentum. That space is then a bit wrong, and is put right when nothing moves.
// - Otherwise the place the reader is at (an item, such as a word, and where it is on the
//   screen) is looked up again after each change.
//
// A place is { page, item, offset, fraction, current }: item is an index into the page's
// items, or null for the top of the page. The item's top is offset px below the top of the
// screen, or the screen's top cuts it at the given fraction of its height. current is the
// page the reader is on, which may be a later one. A place is plain data that can be stored.

// Nothing has moved for this long: the scroll has come to rest.
const REST_MS = 160;
// In screens: pages this near are wanted, and pages further than that are dropped.
const WANTED = 2;
const KEPT = 4;
// Pages with selected text stay, unless that takes more pages than this.
const MAX_PAGES_FOR_SELECTION = 16;
// Closer to the start of the book than this (in screens), the space above has to be right.
const NEAR_START = 6;
// The reader has left a page they went to once they scroll further than this (px).
const LEFT_PAGE = 24;
const MIN_PAGE_HEIGHT = 200;

const isSelected = (element) => {
  const selection = document.getSelection();
  return !!selection && !selection.isCollapsed && selection.containsNode(element, true);
};

/**
 * Wires the window to its scroller. createPage(page) returns a page's element, still without
 * its content. onPageChange(page, { moved }) runs when the current page changes; onWindowChange() when
 * pages were added or dropped; onRest(place) when the scroll has come to rest.
 * Returns:
 *   open(pageCount, place), close()
 *   goTo(place)          without visiting the pages between; the page itself is enough of a place
 *   fill(page, render)   render(element) puts the content in and returns its items
 *                        ({ element }, in reading order). May run later, while the reader
 *                        scrolls; not at all if the page is dropped first
 *   reflow(change)       runs change(), which may lay the text out anew, keeping the place
 *   unfilled()           the pages waiting for content, nearest to the screen first
 *   has(page), elementOf(page), place, currentPage
 */
export function createPageWindow({ scroller, createPage, onPageChange, onWindowChange, onRest }) {
  const spaceAbove = document.createElement("div");
  const spaceBelow = document.createElement("div");

  let count = 0;
  let heights = []; // by page, at the current width and text size; missing until filled
  let guess = 0; // the height of a page that hasn't been filled
  const shown = new Map(); // page → { element, items }, items being null until it is filled
  let first = 1;
  let last = 0;
  let above = 0; // the height of spaceAbove
  let waiting = new Map(); // page → render, for when nothing moves

  let place = null;
  let pinned = false; // whether the screen is exactly at the place, not scrolled since
  let pinnedTop = 0;
  let current = null;
  let expectedTop = 0; // where the scroller was left: anywhere else, the reader scrolled it
  let dirty = false; // scrolled, and not dealt with yet
  let goingUp = false;
  let movedAt = -Infinity;
  let touching = false;
  let restTimer = 0;
  let frame = 0;
  let width = 0;

  // Geometry --------------------------------------------------------------

  const heightOf = (page) => heights[page] ?? guess;
  const screenHeight = () => scroller.clientHeight;
  const screenTop = () => scroller.getBoundingClientRect().top;

  function heightBetween(from, to) {
    let sum = 0;
    for (let page = from; page <= to; page++) sum += heightOf(page);
    return sum;
  }

  const setHeight = (element, height) => {
    element.style.height = `${height}px`;
  };

  /** Notes where the scroller was left after a change made here. */
  function settleTop() {
    expectedTop = scroller.scrollTop;
  }

  function scrollBy(distance) {
    if (Math.abs(distance) < 0.5) return;
    scroller.scrollTop += distance;
    settleTop();
  }

  /** Changes the space above without moving the text. It can't be negative. */
  function setAbove(height) {
    above = Math.max(0, height);
    setHeight(spaceAbove, above);
    if (height < 0) scrollBy(-height);
  }

  function updateBelow() {
    setHeight(spaceBelow, heightBetween(last + 1, count));
    settleTop();
  }

  // Movement --------------------------------------------------------------

  const atRest = () => !touching && performance.now() - movedAt > REST_MS;

  function restSoon() {
    clearTimeout(restTimer);
    restTimer = setTimeout(rest, REST_MS + 20);
  }

  /** Takes in a scroll by the reader, if there was one since the last change made here. */
  function noticeScroll() {
    const top = scroller.scrollTop;
    if (Math.abs(top - expectedTop) <= 1) return false;
    goingUp = top < expectedTop;
    expectedTop = top;
    movedAt = performance.now();
    pinned = false;
    dirty = true;
    restSoon();
    return true;
  }

  function onScroll() {
    frame = 0;
    // Turned sideways: the size observer is about to restore the place from before.
    if (!count || scroller.clientWidth !== width) return;
    noticeScroll();
    if (!dirty) return;
    dirty = false;
    updateWindow();
    capture();
    updateCurrent();
  }

  function rest() {
    if (!count || !scroller.clientWidth || scroller.clientWidth !== width) return;
    if (noticeScroll() || !atRest()) {
      restSoon();
      return;
    }
    dirty = false;
    if (pinned) align();
    else straighten();
    const renders = waiting;
    waiting = new Map();
    for (const [page, render] of renders) fill(page, render);
    updateWindow();
    capture();
    updateCurrent();
    onRest(place);
  }

  /** Makes the space above right again, moving the scroll position with it. */
  function straighten() {
    const exact = heightBetween(1, first - 1);
    const distance = exact - above;
    if (Math.abs(distance) < 0.5) return;
    if (Math.min(exact, above) > NEAR_START * screenHeight()) return;
    setAbove(exact);
    scrollBy(distance);
    pinnedTop += distance;
  }

  // The place -------------------------------------------------------------

  /** Notes the first item on the screen and where it is. */
  function capture() {
    if (pinned) return;
    const top = screenTop();
    const on = place?.current; // until updateCurrent() finds that it is another page
    for (let page = first; page <= last; page++) {
      const { element, items } = shown.get(page);
      const bounds = element.getBoundingClientRect();
      if (bounds.bottom <= top + 1) continue;
      if (bounds.top >= top || !items?.length) {
        place = { page, item: null, offset: bounds.top - top, fraction: 0, current: on };
        return;
      }
      // Items come in reading order, so nearly in the order of their bottoms.
      let low = 0;
      let high = items.length;
      while (low < high) {
        const middle = (low + high) >> 1;
        if (items[middle].element.getBoundingClientRect().bottom > top + 1) high = middle;
        else low = middle + 1;
      }
      if (low === items.length) continue; // only the space after the last line
      const item = items[low].element.getBoundingClientRect();
      const cut = Math.max(0, top - item.top);
      place = {
        page, item: low, offset: Math.max(0, item.top - top),
        fraction: item.height ? cut / item.height : 0, current: on,
      };
      return;
    }
  }

  /** Scrolls to the place, as well as it is known until its page is filled. */
  function align() {
    if (!shown.has(place.page)) startAt(place.page, heightBetween(1, place.page - 1));
    else setAbove(heightBetween(1, first - 1));
    updateBelow();
    const { element, items } = shown.get(place.page);
    const item = items?.[place.item]?.element;
    const bounds = (item ?? element).getBoundingClientRect();
    const target = place.item !== null && !item
      ? bounds.top // the page is still empty: its top will do
      : bounds.top + place.fraction * bounds.height - place.offset;
    scrollBy(target - screenTop());
    pinnedTop = scroller.scrollTop;
    pinned = true;
  }

  /** The page most of the screen shows, unless the reader just went to another one. */
  function visiblePage() {
    if (place.current && Math.abs(scroller.scrollTop - pinnedTop) < LEFT_PAGE) return place.current;
    const top = screenTop();
    const bottom = top + screenHeight();
    let best = place.page;
    let most = 0;
    for (const [page, { element }] of [...shown].sort(([a], [b]) => a - b)) {
      const bounds = element.getBoundingClientRect();
      const visible = Math.min(bounds.bottom, bottom) - Math.max(bounds.top, top);
      if (visible > most + 1) {
        most = visible;
        best = page;
      }
    }
    return best;
  }

  function updateCurrent() {
    const page = visiblePage();
    place.current = page;
    if (page === current) return;
    current = page;
    onPageChange(page, { moved: true });
  }

  // The pages -------------------------------------------------------------

  function show(page) {
    const element = createPage(page);
    element.dataset.pageNumber = String(page);
    setHeight(element, heightOf(page));
    shown.set(page, { element, items: null });
    return element;
  }

  function drop(page) {
    const { element } = shown.get(page);
    // Else a selection is left that selects nothing, and what is shown for it stays.
    if (isSelected(element)) document.getSelection().removeAllRanges();
    element.remove();
    shown.delete(page);
    waiting.delete(page);
  }

  /** Starts over with one page, at the given distance from the start of the text. */
  function startAt(page, distance) {
    for (const old of [...shown.keys()]) drop(old);
    first = page;
    last = page;
    spaceAbove.after(show(page));
    setAbove(distance);
    updateBelow();
  }

  /** The page at a distance from the start of the text, going by the pages shown. */
  function pageAt(distance) {
    let page = first;
    let start = above;
    while (page > 1 && start > distance) start -= heightOf(--page);
    while (page < count && start + heightOf(page) <= distance) start += heightOf(page++);
    return { page, start };
  }

  /** Adds the pages near the screen and drops the ones far from it. Moves nothing. */
  function updateWindow() {
    const screen = screenHeight();
    if (!count || !screen) return;
    let top = scroller.scrollTop;
    let bottom = top + screen;
    let changed = false;

    const end = above + heightBetween(first, last);
    if (above > bottom + WANTED * screen || end < top - WANTED * screen) {
      const { page, start } = pageAt(top);
      startAt(page, Math.max(0, start));
      changed = true;
    }

    while (first > 1 && above > top - WANTED * screen) {
      const height = heightOf(first - 1);
      if (above < height) {
        // More pages above than there is space for. Made right once nothing moves.
        if (!atRest()) break;
        straighten();
        if (above < height) break;
        top = scroller.scrollTop;
        bottom = top + screen;
      }
      first -= 1;
      spaceAbove.after(show(first));
      setAbove(above - height);
      changed = true;
    }
    let windowEnd = above + heightBetween(first, last);
    while (last < count && windowEnd < bottom + WANTED * screen) {
      last += 1;
      spaceBelow.before(show(last));
      windowEnd += heightOf(last);
      changed = true;
    }

    const canDrop = (page) =>
      page !== place?.page &&
      (shown.size > MAX_PAGES_FOR_SELECTION || !isSelected(shown.get(page).element));
    while (first < last && above + heightOf(first) < top - KEPT * screen && canDrop(first)) {
      const height = heightOf(first);
      drop(first);
      first += 1;
      setAbove(above + height);
      changed = true;
    }
    while (last > first && windowEnd - heightOf(last) > bottom + KEPT * screen && canDrop(last)) {
      windowEnd -= heightOf(last);
      drop(last);
      last -= 1;
      changed = true;
    }
    if (!changed) return;
    updateBelow();
    onWindowChange();
  }

  function measure(page) {
    heights[page] = shown.get(page).element.getBoundingClientRect().height;
  }

  /** Takes the average of the known heights for all others. Moves the text: align() after. */
  function improveGuess() {
    const known = heights.filter((height) => height !== undefined);
    const sum = known.reduce((total, height) => total + height, 0);
    if (known.length) guess = Math.max(MIN_PAGE_HEIGHT, sum / known.length);
    for (const [page, { element, items }] of shown) if (!items) setHeight(element, heightOf(page));
  }

  function fill(page, render) {
    const entry = shown.get(page);
    if (!entry || entry.items) return;
    noticeScroll();
    const before = heightOf(page);
    const start = above + heightBetween(first, page - 1);
    const top = scroller.scrollTop;
    const still = atRest();
    // What stays where it is: the text after the page or the text before it, whichever the
    // reader sees, or is coming from if it is both.
    const end = start + before;
    const endInView = end <= top + screenHeight();
    const growsUp = end <= top || (goingUp ? start < top || endInView : start < top && endInView);
    if (growsUp && !still && above < KEPT * screenHeight()) {
      waiting.set(page, render); // the space above might not be enough
      return;
    }
    entry.items = render(entry.element);
    entry.element.style.height = "";
    measure(page);
    if (pinned && still) {
      improveGuess();
      align();
    } else {
      if (growsUp) setAbove(above - (heights[page] - before));
      updateBelow();
      restSoon();
    }
    updateWindow();
  }

  function reflow(change = () => {}) {
    if (!count) {
      change();
      return;
    }
    if (scroller.clientWidth === width) {
      noticeScroll();
      capture();
    }
    const scale = scroller.clientWidth && width ? width / scroller.clientWidth : 1;
    change();
    if (!scroller.clientWidth) return; // hidden: done when it is shown again
    width = scroller.clientWidth;
    heights = [];
    for (const [page, { items }] of shown) if (items) measure(page);
    guess *= scale; // for when no page is filled yet
    improveGuess();
    align();
    dirty = false;
    updateWindow();
    restSoon();
  }

  // Wiring ----------------------------------------------------------------

  scroller.addEventListener("scroll", () => {
    frame ||= requestAnimationFrame(onScroll);
  }, { passive: true });

  const lifted = (event) => {
    touching = event.touches.length > 0;
    if (!touching) restSoon();
  };
  scroller.addEventListener("touchstart", (event) => {
    touching = true;
    // On the target itself too: if its page is dropped meanwhile, nothing else hears of it.
    for (const type of ["touchend", "touchcancel"]) {
      event.target.addEventListener(type, lifted, { once: true });
    }
  }, { passive: true });
  document.addEventListener("touchend", lifted, { passive: true });
  document.addEventListener("touchcancel", lifted, { passive: true });

  new ResizeObserver(() => {
    if (!count || !scroller.clientWidth) return;
    if (scroller.clientWidth !== width) reflow();
    else updateWindow();
  }).observe(scroller);

  function goTo({ page, item = null, offset = 0, fraction = 0, current: on = page }) {
    place = { page, item, offset, fraction, current: on };
    waiting = new Map();
    movedAt = -Infinity; // this ends any scroll still going on
    if (!shown.get(page)) startAt(page, heightBetween(1, page - 1));
    align();
    dirty = false;
    updateWindow();
    onWindowChange();
    restSoon();
  }

  function close() {
    for (const page of [...shown.keys()]) drop(page);
    clearTimeout(restTimer);
    waiting = new Map();
    count = 0;
    heights = [];
    place = null;
    current = null;
    pinned = false;
    dirty = false;
    touching = false;
    scroller.replaceChildren();
  }

  return {
    open(pageCount, at) {
      close();
      count = pageCount;
      width = scroller.clientWidth;
      guess = 1.5 * screenHeight();
      first = 1;
      last = 0;
      scroller.append(spaceAbove, spaceBelow);
      goTo(at);
      current = place.current;
      onPageChange(current, { moved: false });
    },
    close,
    goTo(at) {
      if (!count) return;
      goTo(at);
      updateCurrent();
    },
    fill,
    reflow,
    unfilled() {
      const middle = scroller.scrollTop + screenHeight() / 2;
      const distance = (page) => {
        const start = above + heightBetween(first, page - 1);
        return Math.max(start - middle, middle - start - heightOf(page), 0);
      };
      return [...shown]
        .filter(([page, { items }]) => !items && !waiting.has(page))
        .map(([page]) => ({ page, distance: page === place.page && pinned ? -1 : distance(page) }))
        .sort((a, b) => a.distance - b.distance || a.page - b.page)
        .map(({ page }) => page);
    },
    has: (page) => shown.has(page),
    elementOf: (page) => shown.get(page)?.element ?? null,
    get place() {
      return place;
    },
    get currentPage() {
      return current;
    },
  };
}
