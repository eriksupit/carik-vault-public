---
name: pdf-read
description: >-
  Convert a registered raw-kb/ PDF into a provenance-bearing Markdown derivative before reading or citing it, verifying page coverage with optional fail-open scripts and never installing software without approval. Use when the owner says "baca PDF ini", "ubah PDF ke markdown", "ekstrak PDF", or "proses PDF di raw-kb".
---

# pdf-read

## Purpose

Serve as the mandatory first step whenever a PDF under `raw-kb/` must be read, quoted, or cited as evidence. Ensures the PDF is registered in `raw-kb/SOURCES.md`, converted into a provenance-bearing Markdown derivative (`.md`), verified for complete page coverage, and cited exclusively through that `.md` derivative thereafter.

## Procedure

1. **Verify registration prerequisite.** Confirm the working directory is the vault root and the PDF is registered in `raw-kb/SOURCES.md`. Never read, quote, or cite a raw `.pdf` before its `.md` derivative is generated and verified.
2. **Check extraction tool readiness (optional fail-open).** If `python3` is available, run:
   ```bash
   python3 .agents/skills/pdf-read/scripts/pdf_ingest.py doctor --vault "$PWD"
   ```
   - If the result is `tool_unavailable` or `tool_version_mismatch` (or `python3` is absent), **stop and report the `install_proposal` or missing tool to the owner**. Never install packages or upgrade binaries without explicit owner permission.
3. **Convert PDF to Markdown.** Once tool checks pass, run with explicit paths (never overwrite an existing derivative):
   ```bash
   python3 .agents/skills/pdf-read/scripts/pdf_ingest.py ingest \
     --vault "$PWD" \
     --source raw-kb/<provenance>/<source>.pdf \
     --output raw-kb/<provenance>/<source>.md \
     --source-id <registered-source-id>
   ```
   - If status is `ocr_required` or `partial_extraction` (scanned/image PDF or blank text pages), do not use it as evidence and route to `pdf-ocr`.
   - Only `converted` status may proceed.
4. **Register the derivative in `raw-kb/SOURCES.md`.** Update the existing source entry's `derived_files` list with the adapter JSON fields (`path`, `sha256`, `kind: faithful-format-conversion`, `tool`, `tool_version`, `source_sha256`, `page_count`, `extraction_options`). Read back both the entry and `.md` file to confirm `<!-- Page N -->` markers cover all pages `1..page_count`.
5. **Remove the source PDF only for native extraction when all three conditions hold.** Only for `kind: faithful-format-conversion` (never scanned/`pdf-ocr` `kind: ocr-derivative`), after (a) full page coverage is verified in `.md`, (b) `derived_files` is recorded with `source_sha256`, and (c) the `.pdf` is Git-tracked so it remains recoverable via `git show`, remove it via `git rm "raw-kb/<provenance>/<source>.pdf"` (never plain `rm`) while keeping the `SOURCES.md` entry intact.

## Rules & Boundaries

- Never cite or rely on a raw `.pdf` under `raw-kb/` before its `.md` derivative is verified and registered.
- Never install software (`pdf2md`, `poppler`, Cargo, etc.) without explicit owner approval.
- Never delete or move a scanned/`pdf-ocr` (`kind: ocr-derivative`) PDF—even after OCR succeeds and is registered—nor delete any PDF that is untracked in Git, fails page verification, or has status `ocr_required` / `partial_extraction`.
- Never store package caches, binaries, or PDF passwords inside the vault.

## Output & Verification

1. Derivative `raw-kb/<provenance>/<source>.md` exists, all `<!-- Page N -->` markers match `page_count`, and `derived_files` is updated in `raw-kb/SOURCES.md`.
2. If the source PDF was removed, removal used `git rm` only after all three safety conditions passed.
3. Report the `.md` path, verified page count, extraction tool, and next step (or `install_proposal` / `pdf-ocr` handoff if halted).
