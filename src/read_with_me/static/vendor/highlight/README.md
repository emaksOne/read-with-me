# highlight.js (vendored)

`@highlightjs/cdn-assets` 11.12.0 from npm, BSD-3-Clause (see `LICENSE`). No build step: served as-is.

- `highlight.min.js` — from `es/`: the ES module build with the common languages registered
- `github.min.css`, `github-dark.min.css` — from `styles/`, picked by `prefers-color-scheme` in `index.html`

To upgrade: `npm pack @highlightjs/cdn-assets@<version>`, copy the same files, and drop the `sourceMappingURL` comment.
