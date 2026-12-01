---
name: session-log
description: >-
  Manage append-only .agents/Context.md (events and position) and .agents/Lessons.md (corrections and insights) via native Python-free READ, APPEND, INIT, and ARCHIVE to .agents/archive/. Use when the owner says "tarik anchor", "refresh konteks", "catat ke log sesi", or "arsipkan anchor".
---

# session-log

## Purpose

Maintain the two append-only session anchor ledgers that prevent context loss and repeated mistakes: `.agents/Context.md` (chronological events and current working position) and `.agents/Lessons.md` (owner corrections and durable process lessons). Primary path uses native Python-free text reads and edits; Python scripts are optional and fail-open.

## Procedure

1. **READ — Refresh context without burning the context window.**
   - Read the heading index (`## `) and last ~20 lines of `.agents/Context.md` to capture the timeline and latest `Current position`.
   - Read the heading index (`## `) of `.agents/Lessons.md` to review active lessons.
   - Open older entries or archives linked under `## Arsip` only when relevant to the active task. Perform a full read only if the owner reports drift/hallucination and the heading index is insufficient to diagnose why.
2. **APPEND — Record meaningful work units.** Append new entries at the very bottom (never rewrite older entries):
   - To `.agents/Context.md` (after milestones, major decisions, significant feedback, or resolved blockers):
     ```markdown
     ## [YYYY-MM-DD HH:MM] <self-contained heading naming the main event>
     - What happened: <one line>
     - Result: <one line>
     - Current position: <one line>
     ```
   - To `.agents/Lessons.md` (after owner corrections, self-caught mistakes, or durable insights):
     ```markdown
     ## [YYYY-MM-DD HH:MM] <self-contained heading naming the core lesson>
     - Lesson: <one-line actionable rule to follow>
     - Why: <one-line evidence or trigger>
     ```
3. **INIT — Create missing anchor files.** If `.agents/Context.md` or `.agents/Lessons.md` is absent, create it with standard frontmatter, heading, append-only rule, and entry format. If content already exists, never overwrite silently; recommend `ARCHIVE` before `INIT`.
4. **ARCHIVE — Non-destructive partial rotation to `.agents/archive/`.** Run only on owner request or at session closure when an anchor exceeds thresholds (>64 KiB or >100 entries):
   - **Python-free primary path:** move older entries into `.agents/archive/<Context|Lessons>-YYYY-MM-DD-HHMM.md` while retaining the newest ~30 entries in the parent file, then record the archive link, entry count, and date range under `## Arsip` near the top of the parent file (never fabricate SHA-256 checksums).
   - **Optional Python path (fail-open):** when `python3` and `scripts/governance_store.py` are available, run `python3 scripts/governance_store.py rotate-anchors && python3 scripts/governance_store.py check`.
5. **PURGE — Reset to template (destructive, explicit command only).** Hold execution until unambiguous explicit owner confirmation (e.g., typing `confirm purge` or `--confirm`); a bare "yes" or "ok" is insufficient.

## Rules & Boundaries

- Anchors are strictly **append-only** during active sessions: never edit or delete prior entries outside `ARCHIVE` or confirmed `PURGE`.
- Keep roles separate: `Context.md` logs events and current position only; `Lessons.md` logs corrections and lessons only.
- Write self-contained headings naming the concrete event or rule (never generic labels like `Session notes`), and keep each entry concise (≤4 lines).
- Do not `APPEND` on every minor tool call; keep signal-to-noise high.
- Never fabricate checksums when archiving manually without hash tooling.

## Output & Verification

1. For `APPEND`: read the tail of `.agents/Context.md` or `.agents/Lessons.md` to confirm the new entry landed cleanly without corrupting prior entries.
2. For `ARCHIVE`: confirm the new archive file exists under `.agents/archive/`, the parent retains the newest entries, and the `## Arsip` link matches.
3. Report concisely which operation ran (`READ`, `APPEND`, `INIT`, `ARCHIVE`, or `PURGE`) and which files were updated.
