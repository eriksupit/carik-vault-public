---
name: make-pdf
description: >-
  Turn a vault note, report, or result into a print-ready PDF: build an A4 HTML page via show-visual, get owner approval, then export with a headless browser or guide Save as PDF. Use when the owner says "jadikan PDF", "buat PDF", "simpan sebagai PDF", "ekspor ke PDF", or "cetak ke PDF". Never claims a PDF exists without file evidence.
---

# make-pdf

## Purpose

Turn vault content (notes, reports, deliverables) into one clean A4-printable PDF. The primary path requires zero Python: build an offline HTML page via `show-visual`, obtain owner approval, and print to PDF via a browser.

## Procedure

1. **Select the source.** Identify the vault file or conversation segment to export. If unspecified, pick the latest active artifact and state that choice in one sentence. Content must come strictly from vault files or the active conversation.
2. **Structure the artifact.** Confirm title, section order, and source of every figure. Never invent new facts.
3. **Build print-ready HTML via `show-visual`.** Follow `.agents/skills/show-visual/SKILL.md`: one self-contained offline `.html` file with `@page { size: A4; margin: 15mm; }`. Save to the owner-requested path, or default to `work/review/YYYY-MM-DD--<topic>.html`.
4. **Obtain owner approval.** Share the HTML path so the owner can open it by double-clicking. Hold PDF export declaratively until the owner confirms the content is accurate.
5. **Export to PDF.** Match the HTML basename with a `.pdf` extension:
   - **Automated path (when a headless browser is available):** detect Chrome or Edge:
     ```bash
     for b in google-chrome chromium chromium-browser microsoft-edge \
       "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \
       "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"; do
       command -v "$b" >/dev/null 2>&1 && { echo "$b"; break; }
     done
     ```
     Then print:
     ```bash
     "<browser>" --headless --disable-gpu --no-pdf-header-footer \
       --print-to-pdf="<output>.pdf" "file://$PWD/<file>.html"
     ```
   - **Manual path (lay users or no headless browser):** guide the owner in three steps: double-click the HTML file; press `Ctrl+P` (Windows/Linux) or `Cmd+P` (Mac); choose **Save as PDF**, A4 paper size, and save into the same folder as the HTML.
6. **Verify the output** before reporting completion.

## Rules & Boundaries

- Never claim a PDF exists without direct file evidence. On the manual path, the PDF counts as created only after the owner saves it and the file check succeeds.
- Keep HTML and PDF writes inside the vault; `.agents/hooks/vault-boundary-guard.py` blocks external writes.
- Never install software; fall back to the manual path if no headless browser is present.
- Never export unapproved content.
- One request produces one PDF; merge multiple sources into one HTML first when combining documents.

## Output & Verification

1. HTML passes `show-visual` offline verification: `grep -nE 'https?://|@import|<script|<link' <file>.html` produces empty output.
2. PDF exists and is valid:
   ```bash
   ls -l "<output>.pdf" && head -c 5 "<output>.pdf"
   ```
   Size > 0 bytes and first five bytes equal `%PDF-`.
3. Report PDF path, page count (if known), and export method concisely in the owner's active language; if verification fails, state plainly that the PDF is not ready and name the next step.
