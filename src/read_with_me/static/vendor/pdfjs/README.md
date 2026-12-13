# pdf.js (vendored)

`pdfjs-dist` 6.5.438 from npm, Apache-2.0 (see `LICENSE`). No build step: these files are served as-is.

- `pdf.min.mjs`, `pdf.worker.min.mjs` — from `build/`
- `pdf_viewer.mjs`, `pdf_viewer.css`, `images/` — from `web/` (the viewer component: continuous scroll, text layer, find)
- `cmaps/`, `standard_fonts/`, `wasm/`, `iccs/` — data pdf.js fetches to render CJK text, non-embedded fonts, JBIG2/JPEG 2000 images and ICC colors

To upgrade: `npm pack pdfjs-dist@<version>`, copy the same files, and drop the `sourceMappingURL` comments.
