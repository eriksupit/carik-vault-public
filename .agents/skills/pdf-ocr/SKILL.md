---
name: pdf-ocr
description: >-
  Convert a registered scanned or image-based raw-kb/ PDF rejected by pdf-read into a provenance-bearing Markdown derivative using optional Tesseract and Poppler tools only with owner authorization. Use when the owner says "OCR PDF ini", "baca PDF hasil scan", "ekstrak teks gambar PDF", or "konversi PDF scan".
---

# pdf-ocr

## Purpose

Convert a scanned or image-based PDF under `raw-kb/` previously rejected by `pdf-read` with `ocr_required` or `partial_extraction` into a provenance-bearing Markdown derivative. Uses local tools (`pdftotext`, `pdftoppm`, `tesseract`) optionally and fail-open without making them mandatory vault dependencies.

## Procedure

1. **Verify prerequisites.** Confirm `pdf-read` already ran and rejected the file with `ocr_required` or `partial_extraction`, and confirm the source PDF is registered in `raw-kb/SOURCES.md`.
2. **Check OCR tool availability (optional fail-open).** If `python3` is available, run:
   ```bash
   python3 .agents/skills/pdf-ocr/scripts/pdf_ocr.py doctor --vault "$PWD"
   ```
   - If the output is `tool_unavailable` (or `python3`/Tesseract/Poppler is missing), **stop and present the `install_proposal` to the owner for explicit authorization**. Never install packages without owner approval.
3. **Run OCR conversion.** Once tool checks pass, run with explicit paths without overwriting existing derivatives:
   ```bash
   python3 .agents/skills/pdf-ocr/scripts/pdf_ocr.py ingest \
     --vault "$PWD" \
     --source raw-kb/<provenance>/<source>.pdf \
     --output raw-kb/<provenance>/<source>.md \
     --source-id <registered-source-id>
   ```
   The adapter extracts text with `pdftotext -layout` and renders image pages (<100 non-whitespace chars) at 150 DPI via `pdftoppm` followed by `tesseract`. Only `converted` status is valid to register.
4. **Register the OCR derivative in `raw-kb/SOURCES.md`.** Add the `derived_files` entry from the adapter JSON output (`path`, `sha256`, `kind: ocr-derivative`, `tool: pdftotext+pdftoppm+tesseract`, `source_sha256`, `page_count`, `ocr_pages`). Read back the registry entry and output `.md`.
5. **Run regression tests if modifying the adapter.** Run `python3 .agents/skills/pdf-ocr/scripts/test_pdf_ocr.py`.

## Rules & Boundaries

- Never delete, move, or overwrite the source PDF; OCR success never authorizes deleting the source PDF.
- OCR output carries lower fidelity than native text extraction (marked `pdf_type: scanned` in frontmatter); do not treat it as byte-identical without page verification.
- Never install Tesseract, Poppler, or other software without explicit owner authorization.
- Never commit binaries, package caches, or PDF passwords into the vault.

## Output & Verification

1. Derivative `raw-kb/<provenance>/<source>.md` exists (`converted` status), carries `pdf_type: scanned`, and is registered under `derived_files` in `raw-kb/SOURCES.md`.
2. Source PDF remains untouched at its original path.
3. Report derivative `.md` path, total page count, `ocr_pages`, and check status (or `install_proposal` if tools are unavailable).
