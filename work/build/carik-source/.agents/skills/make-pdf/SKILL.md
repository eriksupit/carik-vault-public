---
name: make-pdf
description: >-
  Turn a vault note, report, or result into a print-ready A4 PDF by building a self-contained HTML page via show-visual, getting owner approval, and guiding Save as PDF or optional headless export. Use when the owner says "jadikan PDF", "buat PDF", "simpan sebagai PDF", or "cetak ke PDF".
---

# make-pdf

## Purpose

Turn a note, meeting minutes, report, or deliverable in Carik Vault into one clean A4 PDF ready to share or print. The primary path is terminal-free and Python-free: build a print-ready HTML page via `show-visual`, get owner approval, and guide browser Save as PDF (or export automatically when a headless browser is available).

## Procedure

1. **Select the source content.** Choose the vault file or conversation section to convert. If the owner did not specify a file, use the most recent active document and state that choice explicitly. Every fact must come directly from vault files or the active conversation.
2. **Build a print-ready HTML page via `show-visual`.** Follow `.agents/skills/show-visual/SKILL.md` to produce one offline `.html` file with `@page { size: A4; margin: 15mm; }`. Save it where the owner requests (`work/drafts/`, `work/canon/`, or `notes/`); otherwise save the draft at `work/drafts/YYYY-MM-DD--<topic-slug>.html`.
3. **Hold PDF export until the owner approves the HTML layout.** Share the `.html` path so the owner can preview it via double-click, and state declaratively that PDF generation is held pending owner approval.
4. **Export to PDF inside the vault workspace** (e.g., `work/canon/YYYY-MM-DD--<topic-slug>.pdf` for final output, or alongside the HTML in `work/drafts/` or `notes/`):
   - **Primary Path (Terminal-Free, for All Users):** guide the owner in three short steps: (1) double-click the `.html` file to open it in a browser; (2) press `Cmd+P` on Mac or `Ctrl+P` on Windows; (3) choose **Save as PDF** with paper size **A4** and save into `work/canon/` (or the same folder as the HTML).
   - **Optional Automated Path (CLI when a headless browser is available, fail-open):** detect local Chrome or Edge without installing anything:
     ```bash
     for b in google-chrome chromium chromium-browser microsoft-edge \
       "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \
       "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"; do
       command -v "$b" >/dev/null 2>&1 && { echo "$b"; break; }
     done
     ```
     If found, print directly to the target path inside the vault:
     ```bash
     "<browser>" --headless --disable-gpu --no-pdf-header-footer \
       --print-to-pdf="<output-path>.pdf" "file://$PWD/<file>.html"
     ```
     If no browser is found or the command fails, fall back cleanly to the Primary Path without hard failure.
5. **Verify the PDF file exists** before declaring completion.

## Rules & Boundaries

- Never claim a PDF exists without direct file verification. On the manual Primary Path, state that the print guide is ready and the PDF is saved only after the owner saves it.
- Keep all `.html` and `.pdf` files inside the vault's public workspace folders (`work/drafts/`, `work/canon/`, or `notes/`), and follow the explicit chat permission rule in `AGENTS.md` if the owner asks to copy the output outside the vault.
- Never install additional software or PDF libraries without explicit owner authorization.
- Never export unapproved content; merge multiple source notes into one HTML page first when a single combined PDF is requested.

## Output & Verification

1. The `.html` file meets all offline and A4 print requirements from `show-visual`.
2. On the automated CLI path, verify `<output-path>.pdf` is non-empty and begins with `%PDF-` (`ls -l "<output-path>.pdf" && head -c 5 "<output-path>.pdf"`). On the manual GUI path, confirm the `.pdf` exists once the owner saves it.
3. Report declaratively the `.html` and `.pdf` paths and method used; if the PDF is awaiting manual save, state the remaining save step clearly.
