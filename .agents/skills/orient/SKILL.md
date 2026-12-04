---
name: orient
description: >-
  Run first-contact vault orientation when no Orientation completed marker exists in .agents/Context.md, or on /orient: read canonical files in order, pass a file:line comprehension check, and log the marker (100% Python-free). Use when the owner says "orient", "pahami vault ini", "onboard", or "kenali vault ini".
---

# orient

## Purpose

Establish complete comprehension of the vault's structure and governance on **first contact** (when no `Orientation completed` marker exists in `.agents/Context.md`) or when invoked via `/orient` after major governance changes. Operates as a **100% Python-free router**: points to canonical files and verifies comprehension via `file:line` citations without duplicating rules into a competing source of truth.

## Procedure

1. **Detect vault environment.** Check whether `work/WORKFLOW.md` exists at the vault root (`generated` if present, `harness` if absent) and capture short Git HEAD (`git rev-parse --short HEAD`) when Git is available (or `no-git` otherwise).
2. **Read canonical files in order.** Never skip files or guess from model recall:
   - Core governance: `SCOPE.md` → `README.md` → `WORKFLOW.md` → `AGENTS.md`.
   - Session continuity: `.agents/Memory.md`, plus heading index (`## `) and newest entries of `.agents/Context.md` and `.agents/Lessons.md` (open `.agents/memory/*.md` fact files only when relevant), and `.agents/Incidents.md` (plus any applicable active records under `.agents/incidents/`, never `archive/`).
   - Domain layer: `work/WORKFLOW.md` and `docs/design/README.md` (for `generated`) or `profiles/*/profile.json` (for `harness`).
   - If resuming a prior session, also read the highest-priority active pair in `handoff/`.
3. **Pass the `file:line`-cited comprehension check (mandatory gate).** Prove direct reading of live files for all 11 items — if any item lacks a valid `file:line` citation, re-read the source file before continuing:
   1. Canonical cross-agent instruction source and ban on competing sources of truth.
   2. Bootstrap reading order before substantive work.
   3. Required `.obsidian` identity files that must remain valid JSON.
   4. Isolated Git rules, banned staging forms, and their enforcing hook.
   5. Required YAML frontmatter properties for agent-created Markdown notes.
   6. Mandatory owner-approved gate between research and implementation planning.
   7. Raw source registry location (`raw-kb/SOURCES.md`) and separation of raw evidence from synthesis.
   8. Distinct roles of `.agents/Context.md`, `.agents/Lessons.md`, and `.agents/Memory.md`.
   9. Active environment type (`generated` vs `harness`) plus its pipeline stages or profiles.
   10. Three-tier language policy and prose style guide location.
   11. Purpose of the portable `.agents/skills/` store and authority hierarchy across governance files.
4. **Log the completion marker in `.agents/Context.md`.** Once all 11 items pass with valid citations, append one concise entry at the bottom of `.agents/Context.md`:
   ```markdown
   ## [YYYY-MM-DD] Orientation completed
   - orient passed for env=<harness|generated>, HEAD <sha>.
   ```
   If `.agents/Context.md` is absent in a non-standard vault, report it rather than creating an unmanaged file.

## Rules & Boundaries

- Never answer the comprehension check from model memory or from this skill's own prose; every answer must cite live `file:line` locations.
- Never duplicate governance rules into a separate note as a competing authority.
- Skip full orientation for routine mid-session re-grounding when `Orientation completed` already exists; use `bootstrap` or `session-log` instead.
- Entire procedure is 100% Python-free and works across all harnesses and plain-text editors.

## Output & Verification

1. All 11 comprehension items are answered with verified `file:line` citations matching current disk files.
2. `## [YYYY-MM-DD] Orientation completed` is recorded at the bottom of `.agents/Context.md` (verified by reading back the tail of the file).
3. Report orientation completion, active environment type, and readiness to proceed per `SCOPE.md` declaratively in the owner's active language.
