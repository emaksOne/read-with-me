// A converted page (see text_mode/page_model.py for its JSON) as elements, and as plain text.
// Book text is untrusted: it only ever goes in as text, never as HTML.

const PICTURE_NAMES = {
  figure: "Figure", table: "Table", formula: "Formula", unsure: "Part of the original page",
  page: "Original page",
};
const STYLE_CLASSES = { b: "bold", i: "italic", c: "mono" };
// Code up to this many characters, such as --force, is kept on one line: that fits a narrow
// phone even in a heading at the largest text size. Longer code may break anywhere.
const SHORT_CODE = 14;

function create(tag, className, ...children) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  element.append(...children); // strings become text nodes
  return element;
}

/**
 * Builds the page's blocks. pictureUrl(id) is where a picture is; onOpenPicture(picture) runs
 * when the reader taps one, with { id, box, width, height, text, label }.
 * Returns { blocks, items }: the elements in order, and every word and picture in reading
 * order as { element, box, kind }, box being [x, y, width, height] in fractions of the page
 * and kind "word" or "picture". highlight_items.py counts them in the same order. A picture's
 * item also has its id and its layer, an element over the picture to draw on; the two are in
 * a frame of their own.
 */
export function buildBlocks(page, { pictureUrl, onOpenPicture }) {
  const items = [];

  function word({ text, box, style = "", script }) {
    const classes = [...style].map((letter) => STYLE_CLASSES[letter]);
    if (style.includes("c") && text.length <= SHORT_CODE) classes.push("unbroken");
    const element = create("span", [...classes, script].filter(Boolean).join(" "), text);
    items.push({ element, box, kind: "word" });
    return element;
  }

  /** The picture's frame, which has the size; the picture fills it. */
  function picture(data, label) {
    const image = document.createElement("img");
    // Before src: the picture's place is kept while it loads.
    image.width = data.width;
    image.height = data.height;
    image.decoding = "async";
    image.draggable = false;
    image.alt = label;
    image.tabIndex = 0;
    image.setAttribute("role", "button");
    image.setAttribute("aria-haspopup", "dialog");
    const open = () => onOpenPicture({ ...data, label });
    image.addEventListener("click", open);
    image.addEventListener("keydown", (event) => {
      if (event.key !== "Enter" && event.key !== " ") return;
      event.preventDefault();
      open();
    });
    image.src = pictureUrl(data.id);
    const layer = create("span", "picture-marks");
    items.push({ element: image, box: data.box, kind: "picture", id: data.id, layer });
    return create("span", "picture-frame", image, layer);
  }

  function inlinePicture(data) {
    const frame = picture(data, data.text || "Formula");
    frame.classList.add("inline-picture");
    frame.dataset.text = data.text;
    frame.style.width = `${(data.height_em * data.width) / data.height}em`;
    frame.style.height = `${data.height_em}em`;
    frame.style.verticalAlign = `${-data.drop_em}em`;
    return frame;
  }

  /** Appends the spans to the element, with a space before each one that isn't glued. */
  function appendSpans(element, spans) {
    spans.forEach((span, index) => {
      if (index > 0 && !span.glued) element.append(" ");
      element.append(span.picture ? inlinePicture(span.picture) : word(span));
    });
    return element;
  }

  const textClass = (block) =>
    ["text-block", block.boxed && "boxed", block.indented && "indented", block.small && "small"]
      .filter(Boolean)
      .join(" ");

  function listItem(block) {
    const element = create("div", `${textClass(block)} list-item`);
    element.style.setProperty("--level", block.level);
    // A plain bullet is drawn by the styles, so that it isn't part of selected text.
    if (block.marker) element.append(create("div", "marker", word(block.marker)), " ");
    else element.classList.add("bulleted");
    element.append(appendSpans(create("div", "list-text"), block.spans));
    return element;
  }

  function code(block) {
    const element = create("pre", textClass(block));
    block.lines.forEach((line, index) => {
      if (index > 0) element.append("\n");
      for (const part of line) {
        if (part.spaces) element.append(" ".repeat(part.spaces));
        element.append(word(part));
      }
    });
    return element;
  }

  function pictureBlock(block) {
    const element = create("figure", `text-picture ${block.kind}`);
    element.style.setProperty("--width", `${block.picture.width_em}em`);
    const caption = () =>
      appendSpans(create("figcaption", "text-block"), block.caption);
    const above = block.caption && block.caption_above;
    if (above) element.append(caption());
    const frame = picture(block.picture, PICTURE_NAMES[block.kind] ?? "Picture");
    element.append(create("div", "picture-scroller", frame));
    if (block.caption && !above) element.append(caption());
    return element;
  }

  const build = {
    heading: (block) => appendSpans(create(`h${block.level + 1}`, textClass(block)), block.spans),
    paragraph: (block) => appendSpans(create("p", textClass(block)), block.spans),
    list_item: listItem,
    code,
    picture: pictureBlock,
  };
  const blocks = page.blocks.map((block) => build[block.type](block));
  return { blocks, items };
}

const plain = (text) => text.replace(/\s+/g, " ").trim();
/** Code without the blank lines and spaces around it; indentation stays. */
const plainCode = (text) => text.replace(/[ \t]+$/gm, "").replace(/^\n+|\n+$/g, "");

/**
 * The text of a range over pages built here, as { text, page }, page being the one it starts
 * on, or null if it holds no text. Blocks are lines of their own, code keeps its lines, and
 * page markers and the words in large pictures are left out.
 */
export function selectedText(container, range) {
  const lines = [];
  let page = null;
  for (const block of container.querySelectorAll(".text-block")) {
    if (!range.intersectsNode(block)) continue;
    const walker = document.createTreeWalker(block, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
    let text = "";
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      if (!range.intersectsNode(node)) continue;
      if (node.nodeType === Node.ELEMENT_NODE) {
        if (node.classList.contains("inline-picture")) text += node.dataset.text;
        continue;
      }
      const start = node === range.startContainer ? range.startOffset : 0;
      const end = node === range.endContainer ? range.endOffset : node.length;
      text += node.data.slice(start, end);
    }
    const clean = block.tagName === "PRE" ? plainCode(text) : plain(text);
    if (!clean.trim()) continue;
    lines.push(clean);
    page ??= Number(block.closest("[data-page-number]").dataset.pageNumber);
  }
  return lines.length ? { text: lines.join("\n"), page } : null;
}

/** All the text of a converted page, for telling Claude what the reader is looking at. */
export function pageText({ blocks }) {
  const join = (spans) =>
    spans.map((span, index) => (index && !span.glued ? " " : "") + (span.picture?.text ?? span.text)).join("");
  const textOf = (block) => {
    if (block.type === "code") {
      return block.lines
        .map((line) => line.map(({ text, spaces = 0 }) => " ".repeat(spaces) + text).join(""))
        .join("\n");
    }
    if (block.type === "picture") {
      const caption = block.caption ? join(block.caption) : "";
      const parts = [block.picture.text, caption];
      return (block.caption_above ? parts.reverse() : parts).filter(Boolean).join("\n");
    }
    return (block.marker ? `${block.marker.text} ` : "") + join(block.spans);
  };
  return blocks.map(textOf).join("\n");
}
