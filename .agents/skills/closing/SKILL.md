---
name: closing
description: >-
  Close a working session cleanly without coding workflows: write a mandatory session recap in notes/, update durable memory via remember, log events and lessons via session-log, refresh SCOPE.md if changed, and create a handoff pair when continuing. Use when the owner says "closing", "tutup sesi", "akhiri sesi", or "selesai hari ini".
---

# closing

## Purpose

Provide one clean session-closure entry point for non-coding workflows so all deliverables, durable memory, and vault governance stay current across sessions. Orchestrates `remember`, `session-log`, `SCOPE.md` refresh, mandatory session recap in `notes/`, and `handoff` 100% Python-free across all 12 harnesses.

## Procedure

1. **Gather live session evidence.** Inventory completed work, key decisions, created/modified files, and whether work continues in a follow-up session. Inspect actual files directly; never fabricate accomplishments or file lists from memory.
   - **Conditional debt reconciliation:** Only when the local `debt` skill (`.agents/skills/debt/SKILL.md`) is installed and authorized, reconcile genuinely deferred items and verified debt closures against `.agents/Debt.md` via `/debt`. Update only changed `DEBT-nnnn` entries and optionally link their IDs in the session recap; never duplicate debt text into `Memory.md`, `Context.md`, `Lessons.md`, or `handoff/`.
2. **Write the mandatory session recap to `notes/`.** Create `notes/rekap-sesi-YYYY-MM-DD--<topic>.md` with standard YAML frontmatter (`title`, `date`, `updated`, `type: session-recap`, `status: active`, `tags`), containing achievements, key decisions, changed files, and follow-ups (if any). Append `-HHMM` if the filename already exists so older recaps are never overwritten.
3. **Save new durable facts via `remember`.** Record lasting decisions, terminology, or preferences into `.agents/memory/<fact>.md` and refresh `.agents/Memory.md`. Skip if no new durable facts emerged.
4. **Log final position and lessons via `session-log`.** Insert the closing position before `## Arsip` in `.agents/Context.md`. For mistakes, owner reprimands, or durable mindset/intention changes, ensure they followed the single ordered `incident -> Incidents.md -> Lessons.md` path (do not invoke `incident` recursively from `session-log` or delegate back from `incident` to `closing`); append pure non-mistake insights directly before `## Arsip` in `.agents/Lessons.md`. Run non-destructive lossless `ARCHIVE` rotation to `.agents/archive/<kind>/` if thresholds or 4-line limits are exceeded.
5. **Refresh `SCOPE.md` if focus changed.** Update `SCOPE.md` only when active goals, boundaries, or artifact lists changed during the session.
6. **Create a paired handoff via `handoff` when continuing.** If work continues next session (or the owner requests a next-session prompt), run `handoff` to write `handoff/HANDOFF-<suffix>.md` and `handoff/INITIAL-PROMPT-<suffix>.txt` with identical `## Goal` blocks. If the session is fully finished with no continuation, do **not** write `INITIAL-PROMPT-*.txt` so `bootstrap` does not pull finished work next session.
7. **Run optional checks (fail-open).** If `python3` and `scripts/governance_store.py` exist, run `python3 scripts/governance_store.py check`. If Git is present, inspect `git status --short` read-only to report it without running `git commit` or `git push`; otherwise state `Git: unavailable in this environment`.

## Rules & Boundaries

- **Never copy owner persona.** If the vault's `AGENTS.md` defines an owner-persona rule (`PERSONA-PEMILIK.md`), never copy, quote, or paraphrase profile contents into `notes/` recaps, `.agents/Context.md`, `.agents/Lessons.md`, `.agents/Memory.md`, `.agents/memory/`, handoffs, scratchpads, archives, indexes, external memory mirrors, or shareable outputs.
- Execute all non-destructive steps (writing the new `notes/` recap, appending to `Context.md`/`Lessons.md`, saving new durable facts, updating `SCOPE.md` if changed, creating `handoff` when continuing) directly without waiting for per-step permission.
- Hold potentially destructive or external-state actions — overwriting existing files, purging logs/archives, `git commit`, or `git push` — until explicit owner approval.
- Non-coding session closure only: never force code diff audits, software test suites, or Git branch management.
- Ground every claim in direct file evidence per `anti-sycophancy` and `confidence`, with zero global-directory, installer, or Obsidian runtime dependencies.

## Output & Verification

1. New session recap exists and is read back at `notes/rekap-sesi-YYYY-MM-DD--<topic>.md` with valid YAML frontmatter and accurate file/decision lists.
2. `.agents/Context.md` carries the closing entry (plus `.agents/Lessons.md`, `.agents/Memory.md`, `SCOPE.md`, and `handoff/` as applicable).
3. If `python3` and `scripts/governance_store.py` exist, `python3 scripts/governance_store.py check` exits `0`; otherwise report `script check: unavailable`.
4. Report declaratively in the owner's active language: recap path in `notes/`, updated governance/memory files, `handoff` status, and Git status (if any).
