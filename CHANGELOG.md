# Changelog

## 0.2.0a0

Breaking change from 0.1.0a0. There is no compatibility layer.

- The public entry point is `Deck` and `Slide`. `Presentation` and `OutputFormat` are gone. Render with `Pptx()`, `Png()`, and `Html()`.
- Slide notes, transitions, charts, animations, raster fallbacks, and text-merge overrides are Python fields. Motion is CSS `@keyframes` plus `--dx-step` / `--dx-trigger`, or `Animate(...)`.
- Authoring attributes `data-chart`, `data-animate*`, `data-notes`, and `data-transition*` are not applied. Source HTML that still contains them produces a `legacy-attribute` warning. The HTML bundle writes notes and transitions as `data-domoxml-notes` and `data-domoxml-transition*`, which `Deck.from_html` reads.
- `Renderer` and `AsyncRenderer` keep one Chromium warm. `concurrency` limits how many captures run at once. A missing Playwright install raises `BackendUnavailableError`.
- `Backend` is a protocol (`capabilities`, `dpr`, `start`, `stop`, `capture`). `Snapshot` and slide IR JSON carry `schema_version`. Raster and backdrop PNG bytes are base64 in that JSON.
- `Deck.from_html` rejects an asset symlink that resolves outside the bundle, and caps each asset at 32 MiB and the assets together at 256 MiB.
- Every report row and diagnostic carries an output kind, including `native-chart`.
