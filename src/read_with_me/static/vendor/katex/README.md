# KaTeX (vendored)

`katex` 0.19.1 from npm, MIT (see `LICENSE`). No build step: served as-is.

- `katex.mjs`, `katex.min.css` — from `dist/`
- `fonts/` — only the `.woff2` files from `dist/fonts/`: every browser the app supports loads those first, so the `.woff`/`.ttf` fallbacks the CSS also names are never fetched

To upgrade: `npm pack katex@<version>`, copy the same files, and drop the `sourceMappingURL` comments.
