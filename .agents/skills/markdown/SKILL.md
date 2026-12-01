---
name: markdown
description: >-
  Create and edit Obsidian Flavored Markdown notes with YAML frontmatter, wikilinks, embeds, callouts, and tags using pure Python-free text editing. Use when the owner says "buat catatan markdown", "rapikan format obsidian", "tambah wikilink", or "pasang callout".
---

# markdown

## Purpose

Create and format Obsidian Flavored Markdown (OFM) notes — including YAML frontmatter, `[[wikilinks]]`, `![[embeds]]`, callouts, and tags — directly as open plain-text files 100% Python-free so they remain readable in both Obsidian and any plain-text editor.

## Procedure

1. **Add YAML frontmatter at the top** (following the vault's 6-field contract for project notes: `title`, `date`, `updated`, `type`, `status`, `tags`, plus `aliases` if needed):
   ```yaml
   ---
   title: Note Title
   date: YYYY-MM-DD
   updated: YYYY-MM-DD
   type: note
   status: active
   tags:
     - topic
   ---
   ```
   Property type details live in `references/PROPERTIES.md`.
2. **Author structured content using standard Markdown plus Obsidian syntax:**
   - **Internal links (wikilinks):** `[[Note Name]]`, `[[Note Name|Display Text]]`, `[[Note Name#Heading]]`, or `[[Note Name#^block-id]]`. Use standard Markdown links `[label](https://...)` exclusively for external URLs.
   - **Embeds:** prefix a wikilink with `!`, such as `![[Note Name#Section]]`, `![[image.png|500]]`, or `![[document.pdf#page=2]]` (see `references/EMBEDS.md`).
   - **Callouts:** use blockquote syntax `> [!note]`, `> [!warning] Title`, or `> [!info]-` (collapsed by default); full type list in `references/CALLOUTS.md`.
   - **Tags, highlights, and comments:** `#tag`, `#parent/child`, `==highlighted text==`, `%%hidden comment%%`, plus `mermaid` diagrams or LaTeX math (`$...$`, `$$...$$`) when needed.
3. **Check raw plain-text readability.** Verify every internal link targets an accurate note name and heading levels descend cleanly (`#`, `##`, `###`).

## Rules & Boundaries

- Perform all authoring via pure Python-free text editing without depending on Obsidian desktop as a runtime.
- Use `[[wikilink]]` for internal vault references and `[label](url)` only for external URLs.
- Avoid piling on Obsidian-specific syntax when plain Markdown is clearer to read.
- Notes governed by vault contracts must include all 6 required YAML frontmatter fields.

## Output & Verification

1. Read back the created or edited `.md` file: confirm opening/closing `---` YAML delimiters are valid, dates use `YYYY-MM-DD`, and zero code fences, callouts, or wikilinks are unclosed.
2. Confirm every `[[...]]` link and `![[...]]` embed points to an existing file or heading (or is explicitly marked as a planned link).
3. Report the file path and a concise structural summary in the owner's active language.
