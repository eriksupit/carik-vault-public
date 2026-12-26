---
name: bootstrap
description: >-
  Resume a session from the highest-priority active handoff pair, reconcile queue and completed handoffs against live disk state, and load SCOPE.md, Memory.md, Context.md, and Lessons.md (with 100% Python-free fallback). Use when the owner says "lanjutkan sesi", "bootstrap", or "resume session".
---

# bootstrap

## Purpose

Restore session context accurately from the highest-priority actionable handoff pair (`handoff/INITIAL-PROMPT-*.txt` and `handoff/HANDOFF-*.md`), reconcile any queued or already-completed handoffs against live repository evidence, and load active governance anchors (`SCOPE.md`, `.agents/Memory.md`, `.agents/Context.md`, `.agents/Lessons.md`). The primary workflow supports 100% Python-free manual reads; `resolve_handoff.py` and `governance_store.py` provide deterministic verification whenever `python3` is available.

## Procedure

1. **Resolve active handoff, queue, and pending archives.**
   - **Deterministic path (when `python3` is available):** Run:
     ```bash
     python3 .agents/skills/bootstrap/scripts/resolve_handoff.py --root "$PWD"
     python3 scripts/governance_store.py check
     ```
     Read the JSON output: selected `initial_prompt`, `handoff`, `status`, `priority`, remaining actionable pairs in `queue`, and terminal pairs in `completed_pending_archive`. If the resolver reports a broken pair, invalid `priority`, or an untimed same-day tie at the top rank, stop and report the exact error to the owner; never silently fall back to an older handoff.
     - **Branch blocker:** `BRANCH_MISMATCH:` means the handoff's `**Branch:**` differs from the checked-out branch (or HEAD is detached); stop, report it, and recover with `git checkout <expected>`, or `cd` into the worktree that already has it (the resolver names it), before resuming (the check is skipped for a missing, empty, `n/a`, or `<placeholder>` value, without Git, or outside a Git work tree).
     - **Branch metadata blocker:** `HANDOFF_BRANCH_MALFORMED:` means the `**Branch:**` value still holds whitespace, parentheses, or a backtick after one pair of surrounding quotes or backticks is removed; stop and fix the handoff to the exact branch name, or `n/a` for a detached or branchless session. An unquoted value ends at the first `|`, so wrap a branch name that contains `|` in backticks.
   - **100% Python-free manual fallback:** List every top-level `handoff/INITIAL-PROMPT-*.txt` and its paired `handoff/HANDOFF-*.md` (via the single `Paired handoff:` line or matching suffix). Read each `.md` YAML frontmatter `status` and `priority` (`high > normal > low`, default `normal`):
     - Exclude terminal pairs (`status: completed`, `superseded`, or `archived`) from active selection and note them as pending archive.
     - Rank remaining actionable pairs (`active`, `queued`) by `(priority, YYYY-MM-DD, HHMMSS)`. If two actionable pairs share the top `(priority, YYYY-MM-DD)` without distinct `HHMMSS` timestamps, stop and ask the owner which pair to resume.
     - Validate that the selected pair has matching suffixes, valid YAML frontmatter on `.md`, plain text on `.txt`, and identical literal `## Goal` blocks (`Session Goal`, `Ultimate Goal`, `Linkage`).
2. **Read active governance and session anchors.** Read `SCOPE.md` and `.agents/Memory.md` (open individual `.agents/memory/*.md` fact files only when relevant to the active task). Read the heading index (`## `) and newest complete entries of `.agents/Context.md` and `.agents/Lessons.md`, then read `.agents/Incidents.md` (and any applicable active records under `.agents/incidents/`; if the index is missing or stale, inspect `.agents/incidents/` directly, never `archive/`).
   - **Conditional read-only debt review:** Only when the local `debt` skill (`.agents/skills/debt/SKILL.md`) is installed and `.agents/Debt.md` exists, read `.agents/Debt.md` and surface only `open`/`unblocked` items relevant to the active task. Never create `.agents/Debt.md`, select a handoff by debt, or start debt work during bootstrap.
3. **Reconcile every actionable handoff against live disk truth.**
   - Inspect the selected handoff and every entry in `queue` against `.agents/Context.md`, recent Git history (`git log --oneline -n 15` when Git is available), and actual files on disk.
   - If an actionable handoff's Session Goal and acceptance criteria are already satisfied on disk, update its frontmatter to `status: completed` (recording the completion evidence) and archive terminal pairs via `python3 scripts/governance_store.py archive-handoff` (or move them manually to `handoff/archived/` without Python) before starting the next unfinished task.
   - Whenever claims in a handoff conflict with `.agents/Context.md` or live disk files, physical files and `.agents/Context.md` win for completed facts, while the handoff guides planned next steps.
4. **Apply local owner-persona rules (if configured).** If the vault's `AGENTS.md` defines a `PERSONA-PEMILIK.md` rule, follow it strictly (`.gitignore` check, single read at vault root, authority bounds, zero copying or paraphrasing into reports). Skip if `AGENTS.md` defines no such rule.
5. **Read mandatory bootstrap files** listed in the selected initial prompt in order, then proceed with the first owner-authorized task.

## Rules & Boundaries

- A handoff package provides context and constraints, **not fresh authorization** for destructive mutations, commits, pushes, or unapproved scope changes.
- Current owner instructions and active project governance always outrank stale handoff prose.
- Never silently skip a broken top-ranked handoff to resume an older one.
- Do not rotate anchors (`Context.md` / `Lessons.md`) during bootstrap; anchor rotation belongs to session closure. Archiving terminal handoff pairs detected during reconciliation is permitted only after confirming their completion against primary disk evidence.

## Output & Verification

1. The selected handoff pair is validated (matching suffixes, valid frontmatter, identical `## Goal` blocks) and any `queue` / `completed_pending_archive` items have been inspected.
2. Live repository state (`SCOPE.md`, `.agents/Memory.md`, newest `.agents/Context.md` & `.agents/Lessons.md`, and read-only checks) is reconciled against all actionable handoffs.
3. Report concisely in the owner's active language: active handoff pair (`status` and `priority`), verified `## Goal` summary, any queued or archived pairs, any reconciled state deltas, and the first task being executed.
