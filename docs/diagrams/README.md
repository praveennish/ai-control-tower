# Diagrams

| Folder | Content | Use it for |
|---|---|---|
| `src/` | Mermaid source (`.mmd`), the editable truth | Changing a diagram |
| `svg/` | Vector render, sharp at any zoom | Docs (linked from markdown), browser viewing |
| `png/` | 3x raster render (3,000 to 5,000 px wide) | Slides, chat, documents that cannot take SVG |

Re-render after editing a source file:

```bash
cd tools/diagrams && npm ci && node render.cjs
```

Style rules (learned the hard way):

- Short arrow labels: a step number plus a few words. Details go in the step table of the HLD doc.
- At most about 8 nodes per diagram; split rather than cram.
- Never start a label with `1. ` (Mermaid parses it as a markdown list). Use `(1)`.
