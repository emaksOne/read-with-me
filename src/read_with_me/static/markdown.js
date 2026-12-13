// Turns an assistant reply's Markdown into sanitized HTML: GFM via marked, fenced code
// highlighted by highlight.js, and LaTeX math typeset by KaTeX. Safe to call on a partial
// reply while it streams in: unclosed code fences render as code so far, unclosed math
// stays as plain text until its closing delimiter arrives.

import { Marked } from "./vendor/marked/marked.esm.js";
import DOMPurify from "./vendor/dompurify/purify.es.mjs";
import katex from "./vendor/katex/katex.mjs";
import hljs from "./vendor/highlight/highlight.min.js";

const escapeHtml = (text) =>
  text.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);

function typeset(tex, displayMode) {
  // throwOnError: false shows a bad formula in red with its source instead of failing.
  return katex.renderToString(tex, { displayMode, throwOnError: false, output: "htmlAndMathml" });
}

// Math delimiters, tried in order at each inline position. `$…$` follows Pandoc's rule so
// prices don't turn into math: no space just inside the dollars, no digit right after.
const MATH = [
  { re: /^\$\$([\s\S]+?)\$\$/, display: true },
  { re: /^\\\[([\s\S]+?)\\\]/, display: true },
  { re: /^\\\(([\s\S]+?)\\\)/, display: false },
  { re: /^\$(?![\s$])((?:\\.|[^\\$])+?)(?<!\s)\$(?!\d)/, display: false },
];

// Display math on lines of its own, as a block, so a blank line inside it (common in
// aligned environments) doesn't split it into paragraphs.
const displayMath = {
  name: "displayMath",
  level: "block",
  start(src) {
    const match = /^ {0,3}(?:\$\$|\\\[)/m.exec(src);
    return match ? match.index : undefined;
  },
  tokenizer(src) {
    const match = /^ {0,3}(?:\$\$([\s\S]+?)\$\$|\\\[([\s\S]+?)\\\]) *(?:\n+|$)/.exec(src);
    if (match) return { type: "displayMath", raw: match[0], text: (match[1] ?? match[2]).trim() };
    return undefined;
  },
  renderer: ({ text }) => `${typeset(text, true)}\n`,
};

const math = {
  name: "math",
  level: "inline",
  start(src) {
    const match = /\$|\\[([]/.exec(src);
    return match ? match.index : undefined;
  },
  tokenizer(src) {
    for (const { re, display } of MATH) {
      const match = re.exec(src);
      if (match) return { type: "math", raw: match[0], text: match[1].trim(), display };
    }
    return undefined;
  },
  renderer: ({ text, display }) => typeset(text, display),
};

function highlight(code, language) {
  if (language && hljs.getLanguage(language)) {
    return hljs.highlight(code, { language, ignoreIllegals: true }).value;
  }
  return hljs.highlightAuto(code).value;
}

const marked = new Marked({
  gfm: true,
  extensions: [displayMath, math],
  renderer: {
    code({ text, lang }) {
      const language = (lang ?? "").match(/^\S*/)[0].toLowerCase();
      // GitHub's convention: a ```math fence is a formula; ```latex stays highlighted source.
      if (language === "math") {
        return typeset(text, true);
      }
      const label = language ? ` language-${escapeHtml(language)}` : "";
      return `<pre><code class="hljs${label}">${highlight(text, language)}</code></pre>\n`;
    },
  },
});

// Links from a reply open outside the app, never in place of it.
DOMPurify.addHook("afterSanitizeAttributes", (node) => {
  if (node.tagName === "A" && node.hasAttribute("href")) {
    node.setAttribute("target", "_blank");
    node.setAttribute("rel", "noopener noreferrer");
  }
});

/** Markdown → HTML that is safe to assign to innerHTML. */
export function renderMarkdown(text) {
  const html = marked.parse(text);
  return DOMPurify.sanitize(html, {
    // Nothing a reply shows may fetch on its own or restyle the app: an image URL could
    // carry data out, and model output can be steered by the book or a web page it read.
    FORBID_TAGS: ["img", "style", "form", "input", "button", "textarea", "select"],
    // KaTeX's screen-reader MathML wraps its tree in these; annotation holds the TeX source.
    ADD_TAGS: ["semantics", "annotation"],
    ADD_ATTR: ["target", "encoding"],
  });
}
