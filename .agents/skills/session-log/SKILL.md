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
2. **APPEND — Record meaningful work units.** Insert new entries **before** `## Arsip` (`## Arsip` is always the final footer; never append entries after `## Arsip` and never rewrite older entries):
   - To `.agents/Context.md` (after milestones, major decisions, significant feedback, or resolved blockers):
     ```markdown
     ## [YYYY-MM-DD HH:MM] <self-contained heading naming the main event>
     - What happened: <one line>
     - Result: <one line>
     - Current position: <one line>
     ```
   - To `.agents/Lessons.md`:
     - **Mistakes, owner reprimands, or durable mindset/intention changes:** Route through `incident` first (single 3-step ordered path: canonical `INC-NNNN` record -> `Incidents.md` index -> one canonical `<= 4`-line pointer here citing `- Lesson [INC-NNNN](incidents/INC-NNNN-<slug>.md): ...`). Never invoke `incident` recursively from inside Step 3.
     - **Pure non-mistake insights:** Append directly before `## Arsip`:
       ```markdown
       ## [YYYY-MM-DD HH:MM] <self-contained heading naming the core lesson>
       - Lesson: <one-line actionable rule to follow>
       - Why: <one-line evidence or trigger>
       ```
3. **INIT — Create missing anchor files.** If `.agents/Context.md` or `.agents/Lessons.md` is absent, create it with standard frontmatter, heading, append-only rule, and entry format. If content already exists, never overwrite silently; recommend `ARCHIVE` before `INIT`.
4. **ARCHIVE — Non-destructive lossless rotation to `.agents/archive/<kind>/`.** Run on owner request or at session closure when an anchor exceeds thresholds (`> 64 KiB` or `> 100` entries) or carries retained entries above 4 physical lines:
   - **Python-free primary path:** Copy moved entries AND every retained `> 4`-line entry verbatim into `.agents/archive/<context|lessons>/<Context|Lessons>-YYYY-MM-DD-HHMM.md` first, read back the archive file to verify lossless capture, then condense each oversized retained entry in the parent to `<= 4` non-blank physical lines with a standard resolvable Markdown link (`[archive](archive/<kind>/<file>.md#<heading-slug>)`), keep `## Arsip` as the final footer with the archive link, and verify both files by readback without requiring or fabricating SHA-256 checksums.
   - **Optional Python path (fail-open):** When `python3` and `scripts/governance_store.py` are available, run `python3 scripts/governance_store.py rotate-anchors` (add `--trim-oversized` to losslessly archive and condense `> 4`-line entries even below size threshold) followed by `python3 scripts/governance_store.py check` (or `--strict-entry-length`).
5. **PURGE — Reset to template (destructive, explicit command only).** Hold execution until unambiguous explicit owner confirmation (e.g., typing `confirm purge` or `--confirm`); a bare "yes" or "ok" is insufficient.

## Rules & Boundaries

- Anchors are strictly **append-only** during active sessions: never edit or delete prior entries outside `ARCHIVE` or confirmed `PURGE`.
- Keep roles separate: `Context.md` logs events and current position only; `Lessons.md` logs corrections and lessons only.
- Write self-contained headings naming the concrete event or rule (never generic labels like `Session notes`), and keep each entry concise (≤4 lines).
- Do not `APPEND` on every minor tool call; keep signal-to-noise high.
- Never fabricate checksums when archiving manually without hash tooling.
- **Cross-store single-writer coordination:** Native `APPEND` and `ARCHIVE` mutations on `.agents/Context.md` and `.agents/Lessons.md` require exclusive single-writer ownership across `.agents/incidents/`, `.agents/Incidents.md`, and `.agents/Lessons.md`. Never run concurrent native appends or rotations while another writer holds `.agents/.governance.lock`; re-read before writing and refuse/stop if concurrent modification is detected.

## Output & Verification

1. For `APPEND`: read the tail of `.agents/Context.md` or `.agents/Lessons.md` to confirm the new entry landed cleanly without corrupting prior entries.
2. For `ARCHIVE`: confirm the new archive file exists under `.agents/archive/`, the parent retains the newest entries, and the `## Arsip` link matches.
3. Report concisely which operation ran (`READ`, `APPEND`, `INIT`, `ARCHIVE`, or `PURGE`) and which files were updated.
