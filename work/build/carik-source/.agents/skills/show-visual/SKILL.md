---
name: show-visual
description: >-
  Render any vault note, discussion result, analysis, search, or workflow into one offline browser-ready and A4-printable .html file with zero internet or Python dependency. Use when the owner says "buat laporan visual", "jadikan halaman yang enak dibaca", "bikin ringkasan bergambar", or "laporan untuk dicetak".
---

# show-visual

## Purpose

Render any vault note, discussion result, analysis, comparison, or workflow into one self-contained `.html` file that opens cleanly in any browser via double-click and prints neatly on A4 paper. Built purely with inline HTML and CSS — zero internet, zero CDN, zero Python.

## Procedure

1. **Select source and save location inside the 5 public folders.** Pull all content strictly from vault files or the active conversation. Save where the owner requests (`notes/`, `work/drafts/`, or `work/canon/`); if unspecified, save drafts at `work/drafts/YYYY-MM-DD--<topic-slug>.html` (and move to `work/canon/` once approved as final).
2. **Choose the best layout pattern for the content:**

   | Pattern | Best for | Structure |
   | --- | --- | --- |
   | Summary | project status, progress, discussion outcomes | 3–6 concise cards followed by explanatory paragraphs |
   | Comparison | decision options, before vs after, research findings | one clean table with the recommended row highlighted |
   | Timeline | activity history, schedules, ordered workflows | top-to-bottom ordered list with dates and statuses |
   | Findings | evaluations, audits, document reviews | severity-grouped items with evidence and next steps |

3. **Write one self-contained `.html` file.** Inline all CSS inside one `<style>` block, build simple charts with inline SVG or CSS bars, and cite source files in the footer:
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
4. **Verify offline independence and A4 print readiness** before delivering to the owner.

## Rules & Boundaries

- Never embed CDNs, web fonts, external images, `<script>`, `<link>`, `@import`, or `http://` / `https://` URLs inside HTML or CSS so the page works 100% offline.
- Always include `@media print` with `@page { size: A4; margin: 15mm; }`, black text on white background, and `break-inside: avoid` on cards, tables, figures, and list items.
- Save files strictly inside vault workspace folders (`work/drafts/`, `work/canon/`, or `notes/`).
- Write page content in the owner's active language and never invent numbers or claims absent from source files or conversation.

## Output & Verification

1. Read back the `.html` file to confirm it is non-empty, includes `@page{size:A4;margin:15mm}` (or equivalent), and contains zero `<script`, `<link`, `@import`, `http://`, or `https://` tokens (optional fail-open CLI check: `grep -nE 'https?://|@import|<script|<link' "<file>.html"` returns empty).
2. Report declaratively the `.html` file path, layout pattern used, and how to open it offline by double-clicking in Finder or File Explorer.
