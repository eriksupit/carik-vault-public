---
name: handoff
description: >-
  Write a paired session-transition package (handoff/HANDOFF-<suffix>.md and handoff/INITIAL-PROMPT-<suffix>.txt) with status/priority queue metadata, identical ## Goal blocks, default-mode collision verification, and Python-free fallback. Use when the owner says "buat handoff", "write handoff", or "create initial prompt".
---

# handoff

## Purpose

Produce a paired session-transition package consisting of **two mandatory companion files** — the reference document `handoff/HANDOFF-<suffix>.md` and the paste-ready prompt `handoff/INITIAL-PROMPT-<suffix>.txt` — with explicit completion-state (`status`) and priority-queue (`priority`) metadata so the next session resumes deterministically without same-day collisions or guesswork. The primary path is native Python-free text editing; Python verification is optional and fail-open.

## Procedure

1. **Confirm required inputs in one pass.** Establish four items (ask once with sensible defaults if any are missing): target directory (`handoff/`), one shared suffix (`YYYY-MM-DD--<topic>` or `<slug>-YYYY-MM-DD-HHMMSS`), session scope, and both `Session Goal` and `Ultimate Goal`. Decide `Ultimate Goal` yourself, never as a placeholder: the owner's words; else the prior handoff, `SCOPE.md`, `.agents/Context.md`, or README/PRD (skipping placeholder values); else infer the objective one level above the Session Goal and mark it `(inferred from <source>; correct me if wrong)`.
2. **Check overwrite safety and same-day coexistence.**
   - Inspect `handoff/` for existing pairs. Never overwrite an existing handoff file without explicit owner confirmation.
   - Check every existing top-level `HANDOFF-*.md` frontmatter `status` (`active | queued | completed | superseded | archived`) and `priority` (`high | normal | low`, default `normal`):
     - If an older pair's work is already finished, update its frontmatter to `status: completed` (or `status: superseded` if replaced by this new handoff) and archive it via `python3 scripts/governance_store.py archive-handoff` (or move both files to `handoff/archived/` manually when Python is unavailable).
     - If multiple unfinished handoffs must coexist in `handoff/`, mark backlog items `status: queued` and differentiate them cleanly using `priority: high | normal | low` and/or distinct `HHMMSS` clock suffixes so two actionable pairs on the same date never tie at the top rank.
3. **Gather live session evidence.** Read `SCOPE.md`, `.agents/Context.md`, `.agents/Lessons.md`, and any prior handoff. If Git is available, collect `git log`, `git status`, and `git diff --stat`; otherwise record `Git: unavailable in this environment` and list changed files from direct inspection. Never fabricate commit SHAs, test results, or file contents; state `not run in this session` explicitly for unexecuted checks.
4. **Author one identical `## Goal` block for both files:**
   ```markdown
   ## Goal

   - **Session Goal:** <one measurable completion condition for the next session>
   - **Ultimate Goal:** <project-level goal, always decided per step 1>
   - **Linkage:** <one sentence linking Session Goal to Ultimate Goal>
   ```
5. **Write both paired files (primary Python-free path).**
   - Write `handoff/HANDOFF-<suffix>.md` with valid YAML frontmatter (`title`, `date`, `updated`, `type: handoff`, `status: active` or `status: queued`, `priority: high | normal | low`, `tags`), following `references/handoff-skeleton.md` and embedding the exact `## Goal` block.
   - Write `handoff/INITIAL-PROMPT-<suffix>.txt` as plain text with no YAML frontmatter, following `references/initial-prompt-skeleton.md`, containing the exact `## Goal` block, exactly one `Paired handoff: handoff/HANDOFF-<suffix>.md` metadata line outside `## Goal`, and a closing section requiring the successor session to produce the next handoff.
   - Without Python/hash tooling, never invent SHA-256 checksums; record `checksum: manual / not computed`.
6. **Run mandatory default-mode verification (fail-open when Python is absent).**
   - If `python3` is available, run **default-mode** resolution (do **not** pass `--initial-prompt`, because explicit selection bypasses live same-day collision checks):
     ```bash
     python3 .agents/skills/bootstrap/scripts/resolve_handoff.py --root "$PWD"
     ```
     Confirm exit code `0`, `"goal_match": true`, expected `timestamp_suffix`, `status`, `priority`, and inspect `queue` and `completed_pending_archive`. If `scripts/governance_store.py` is available, run `rotate-anchors`, `refresh-memory`, `archive-handoff`, and `check-retention`.
   - **100% Python-free manual fallback:** List all top-level `handoff/INITIAL-PROMPT-*.txt` and `handoff/HANDOFF-*.md` pairs, verify every pair has matching suffixes and identical `## Goal` blocks, verify `Paired handoff:` appears once in `.txt`, verify `status` and `priority` are valid YAML strings (`high | normal | low`), and confirm that the intended top actionable pair strictly outranks all other actionable pairs by `(priority, YYYY-MM-DD, HHMMSS)` with no untimed same-day tie.

## Rules & Boundaries

- **Never copy owner persona.** If the vault's `AGENTS.md` declares an owner-persona rule (`PERSONA-PEMILIK.md`), never copy, quote, or paraphrase its contents into `HANDOFF-*.md`, `INITIAL-PROMPT-*.txt`, archives, scratchpads, or reports.
- Both paired files (`.md` and `.txt`) are mandatory; a single file is an incomplete package.
- Never overwrite existing handoff files without explicit owner approval.
- Never fabricate SHA-256 checksums, commit hashes, or test results.
- `Paired handoff:` may appear only once in `.txt`, pointing to its active companion; historical references in prose must never use that label.
- `priority` must be a plain string enum (`high`, `normal`, or `low`) — never a raw integer.
- All state claims must satisfy primary-evidence verification per `confidence` and `brave`.

## Output & Verification

1. Both `handoff/HANDOFF-<suffix>.md` and `handoff/INITIAL-PROMPT-<suffix>.txt` exist with matching suffixes, valid `.md` frontmatter (`status` and `priority`), and identical `## Goal` blocks.
2. When `python3` and `.agents/skills/bootstrap/scripts/resolve_handoff.py` are present, default-mode verification (`resolve_handoff.py --root "$PWD"` without `--initial-prompt`) exits `0` with `"goal_match": true`; otherwise report `script verification: unavailable, verified manually` with the manual step-6 results.
3. Report both file paths, sizes/line counts, `status`/`priority`, `## Goal` parity, queue/pending-archive summary, and verification status without dumping the full file contents.
