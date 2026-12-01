---
name: show-visual
description: >-
  Render any artifact, discussion result, analysis, search, or process into one offline browser-ready and A4-printable .html file with zero internet or Python dependency. Use when the owner says "buat laporan visual", "jadikan halaman yang enak dibaca", "bikin ringkasan bergambar", or "laporan untuk dicetak".
---

# show-visual

## Purpose

Render any vault artifact, discussion outcome, analysis, research result, or workflow into one self-contained `.html` file that opens cleanly in any browser via double-click and prints neatly on A4 paper. Built purely with inline HTML and CSS — zero internet, zero CDN, zero Python.

## Procedure

1. **Select source and destination path.** Draw content strictly from vault files or the active conversation. Save where the owner requests; if unspecified, use `work/review/YYYY-MM-DD--<topic-slug>.html`.
2. **Choose the best layout pattern:**

   | Pattern | Best for | Structure |
   | --- | --- | --- |
   | Summary | status, progress, discussion outcomes | 3–6 metric cards followed by concise paragraphs |
   | Comparison | options, before vs after, research findings | one table with the recommended row highlighted |
   | Timeline | history, plans, ordered workflows | vertical ordered list with dates and statuses |
   | Findings | audits, analyses, defect reviews | findings grouped by severity with evidence and next steps |

3. **Write one self-contained `.html` file.** Place all CSS inline inside one `<style>` block, render simple charts with inline SVG or CSS bars, and cite source files in the footer:
   ```html
   <!doctype html>
   <html lang="en"><head><meta charset="utf-8">
   <meta name="viewport" content="width=device-width,initial-scale=1">
   <title>{title}</title>
   <style>
   body{font:16px/1.5 system-ui,sans-serif;max-width:860px;margin:2rem auto;padding:0 1rem;color:#1a1a1a;background:#fff}
   .cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px}
   .card{border:1px solid #ccc;border-radius:8px;padding:12px}
   table{border-collapse:collapse;width:100%}td,th{border:1px solid #ccc;padding:6px 8px;text-align:left}
   .src{font-size:12px;color:#555}
   @media print{@page{size:A4;margin:15mm}body{margin:0;max-width:none;color:#000}.card,table,figure,li{break-inside:avoid}}
   </style></head>
   <body><h1>{title}</h1><p class="src">Generated {date} · Source: {source}</p>
   <!-- pattern content -->
   </body></html>
   ```
4. **Verify offline independence and A4 print layout** before reporting to the owner.

## Rules & Boundaries

- Never embed CDNs, web fonts, external images, `<script>`, `<link>`, `@import`, or `http://` / `https://` URLs in HTML or CSS.
- Always include `@media print` with `@page { size: A4; margin: 15mm; }`, black text on white background, and `break-inside: avoid` on cards, tables, figures, and list items.
- Write reader-facing text in the owner's active language; place file paths in the footer rather than section titles.
- Never invent figures, claims, or facts absent from vault files or conversation.

## Output & Verification

1. Confirm 100% offline independence (must produce empty output):
   ```bash
   grep -nE 'https?://|@import|<script|<link' "<file>.html"
   ```
2. Confirm the file exists, is non-empty, and includes `@page{size:A4;margin:15mm}` (or equivalent).
3. Report declaratively in the owner's active language: `.html` path, layout pattern used, and that the file opens offline via double-click and prints cleanly to A4.
