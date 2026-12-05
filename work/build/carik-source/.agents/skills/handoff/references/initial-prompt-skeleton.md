# Initial-Prompt Skeleton (Python-Free & Universal)

Use this template to author `handoff/INITIAL-PROMPT-YYYY-MM-DD--<topic>.txt` (or `<slug>-YYYY-MM-DD-HHMMSS.txt`) ready to paste directly into a fresh AI session (GUI app, CLI, or IDE) with zero Python, shell, or external plugin dependency.

```text
Paired handoff: handoff/HANDOFF-<same-suffix>.md

## Initial Working Rules

1. Read this entire prompt in full before taking any action.
2. Read AGENTS.md and SCOPE.md to confirm task boundaries and the active user language.
3. Verify every claim directly against live files in the vault before agreeing, reporting, or writing changes (follow anti-sycophancy, confidence, and brave).

## Successor Session Context

<Summarize the prior session briefly, state what is already completed on disk, and define the concrete mandate for this session.>

## Goal

- **Session Goal:** <One measurable completion condition verifiable directly at the end of this session.>
- **Ultimate Goal:** <The owner's larger project goal; if unstated, the agent's inference marked "(inferred from <source>; correct me if wrong)". Never a placeholder.>
- **Linkage:** <One sentence explaining how the Session Goal advances the Ultimate Goal.>

## Mandatory Reading Order

1. Read the paired handoff in full: `handoff/HANDOFF-<same-suffix>.md`.
2. Read `SCOPE.md` and `.agents/Memory.md`.
3. Read the heading index (`## `) and newest entries of `.agents/Context.md` and `.agents/Lessons.md`, then read `.agents/Incidents.md` (and any applicable active records under `.agents/incidents/`; if the index is missing or stale, inspect `.agents/incidents/` directly, never `archive/`).
4. Read the active work artifacts relevant to this task: `<list specific paths under work/ or raw-kb/>`.

## Queue & State Reconciliation (Read-Only)

- Confirm that the latest files referenced in the handoff exist at their recorded paths.
- Inspect any other top-level `handoff/HANDOFF-*.md` files (via `resolve_handoff.py --root .` when Python is available, or by reading frontmatter `status` and `priority` manually):
  - Reconcile actionable pairs (`active`, `queued`) against `.agents/Context.md`, `git log` (if Git is used), and live disk files.
  - If an older actionable handoff is already completed on disk, mark it `status: completed` and archive terminal pairs before starting new work.
- Whenever the handoff conflicts with `.agents/Context.md` or live files, live files and `.agents/Context.md` are authoritative for completed facts.

## Directive After Reading Context

<Pick one: "START IMMEDIATELY on the first owner-authorized step" or "STANDBY — present a concise status summary and wait for owner confirmation before modifying files".>

## Key Constraints & Guardrails

- <List 2–4 concrete pitfalls or out-of-scope boundaries that must not be touched without owner approval.>
- Never fabricate file contents, dates, test results, commit hashes, or completion statuses without direct verification.

## End-of-Session Closure Deliverables

Before closing the next session, produce a new paired handoff in `handoff/`:
1. `handoff/HANDOFF-YYYY-MM-DD--<new-topic>.md` (with `status: active`, `priority: high|normal|low`, and the identical `## Goal` block).
2. `handoff/INITIAL-PROMPT-YYYY-MM-DD--<new-topic>.txt` (with the identical `## Goal` block and exactly one `Paired handoff:` line pointing to its new companion).
3. Run default-mode `resolve_handoff.py --root .` (without `--initial-prompt`) if Python is available, or verify manually that no untimed same-day priority tie exists.
4. Record the final session position in `.agents/Context.md` via `session-log`.
```

## Quick Writing Rules

- The `Paired handoff: handoff/HANDOFF-<same-suffix>.md` line must appear exactly once at the top of the `.txt` file.
- The `## Goal` block (`Session Goal`, `Ultimate Goal`, `Linkage`) must match `handoff/HANDOFF-<same-suffix>.md` verbatim.
- Write the `.txt` file as plain text without YAML frontmatter so it pastes cleanly into any AI chat interface.
