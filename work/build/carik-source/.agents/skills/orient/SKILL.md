---
name: orient
description: >-
  Run first-contact vault orientation when no Orientation completed marker exists in .agents/Context.md, or on /orient, verifying core governance files internally, logging the marker, and greeting the owner briefly (100% Python-free). Use when the owner says "orient", "pahami vault ini", "onboard", or "kenali vault ini".
---

# orient

## Purpose

Build complete understanding of Carik Vault's structure and working rules on **first contact** (when no `Orientation completed` marker exists in `.agents/Context.md`) or when the owner invokes `/orient`. This skill runs 100% Python-free: verify the 9 core files internally, log the completion marker in `.agents/Context.md`, and greet the owner briefly without flooding chat with a technical audit wall.

## Procedure

1. **Read the 9 core files in order internally.** Never skip files or rely on model recall:
   - Core governance: `SCOPE.md`, `README.md`, `WORKFLOW.md`, and `AGENTS.md` (plus `ATURAN-LOKAL.md` if present at the vault root).
   - Memory and session logs: `.agents/Memory.md`, `.agents/Context.md`, `.agents/Lessons.md`, and `.agents/Incidents.md` (open `.agents/memory/*.md` and active `.agents/incidents/*.md` files only when relevant to the active task; never load `.agents/incidents/archive/`).
   - Style guide and source registry: `writing-style/prose-writing-style.md` and `raw-kb/SOURCES.md`.
   - If resuming prior work, also read the highest-priority active pair in `handoff/`.
2. **Verify 9 governance points internally (do not dump them into chat):** confirm directly from the files (1) `AGENTS.md` as the single cross-app instruction source, (2) mandatory pre-work reading order, (3) **Daily Work Zone** vs **Support Zone**, (4) 5-folder spatial flow under `work/` (`inbox`, `concept`, `drafts`, `canon`, `archive`), (5) *File-Over-App* and *Progressive Enhancement*, (6) `raw-kb/SOURCES.md` provenance and PDF conversion rules, (7) roles of `.agents/{Context,Lessons,Memory,Incidents}.md`, (8) direct prose without option menus or validation questions, and (9) the 32 public skills under `CARIK-SKILLS-FORMAT.md`. Show `file:line` citations in chat **only** when the owner explicitly asks.
3. **Append the completion marker concisely to `.agents/Context.md`.** Add one entry at the bottom of `.agents/Context.md`:
   ```markdown
   ## [YYYY-MM-DD] Orientation completed
   - First-contact orientation complete (9 core files and 5-folder Carik Vault workflow verified).
   ```
   If `.agents/Context.md` does not exist yet, inform the owner before creating it.
4. **Greet the owner in 2–3 clear, friendly sentences** in the owner's active language: confirm you have read the vault rules and structure, mention the current focus in `SCOPE.md` (or invite the owner to share their first task if `SCOPE.md` is still blank), and close declaratively.

## Rules & Boundaries

- Never dump a 9-point `file:line` technical audit wall onto a lay user during first-contact greeting unless explicitly requested.
- Never skip reading the actual files or log `Orientation completed` before all 9 core files have been read.
- Never duplicate governance rules into a new note as a competing source of truth.
- Skip full orientation on later sessions once `Orientation completed` is recorded in `.agents/Context.md`; run light reads or `bootstrap` instead.
- Entire procedure is 100% Python-free, Git-free, and terminal-free.

## Output & Verification

1. All 9 core files have been read directly and verified internally.
2. `## [YYYY-MM-DD] Orientation completed` is recorded cleanly at the bottom of `.agents/Context.md` (verified by reading back the end of the file).
3. Reply to the owner in 2–3 clear sentences referencing `SCOPE.md` with a declarative closer and zero technical audit wall.
