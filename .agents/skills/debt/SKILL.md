---
name: debt
description: >-
  Track deferred engineering debt in .agents/Debt.md using 100% Python-free Markdown operations: list, review, add, unblock, resolve, or drop DEBT-nnnn records with provenance and objective unblock conditions. Use on /debt or when deferring, reviewing, or closing engineering debt.
---

# debt

## Purpose

Maintain a persistent, plain-text ledger of deferred engineering work at `.agents/Debt.md` with monotonic IDs (`DEBT-0001` through `DEBT-9999`), primary source provenance, and objective unblock criteria. Keep deferred engineering debt cleanly separated from `.agents/Memory.md` (durable facts), `.agents/Context.md` (chronological events), `.agents/Lessons.md` (process corrections), `.agents/Incidents.md` (incident rules), and `handoff/` (session transitions).

## Procedure

1. **List or review (`list` / `review`).**
   - Check whether `.agents/Debt.md` or `.agents/archive/debt/` exists using native file reads (100% Python-free).
   - If neither `.agents/Debt.md` nor `.agents/archive/debt/` exists in a vault that does not use the debt ledger, skip cleanly without creating any file.
   - Read `.agents/Debt.md` (if present) and report `open` and `unblocked` records relevant to the current authorized task; inspect `.agents/archive/debt/DEBT-*.md` only on explicit review/history request or ID allocation. Explicitly flag any `open` record whose `unblock_condition` is now supported by live repository evidence. Never initialize `.agents/Debt.md` or start debt work as a side effect of listing, reviewing, or `/bootstrap`.
2. **Add a deferred item (`add`).**
   - Verify the item is genuinely deferred under owner scope (`owner-deferred`) or comes from a verified lower-priority finding (`agent-finding` or `redteam-low`); never record an unapproved in-scope acceptance failure as debt.
   - Re-read `.agents/Debt.md` (if present) AND scan `.agents/archive/debt/DEBT-*.md` immediately before editing to avoid overwriting concurrent changes or colliding with archived IDs. If `.agents/Debt.md` is absent during an explicit, owner-authorized `add` (including archive-only history where `.agents/archive/debt/` already holds archived records), initialize `.agents/Debt.md` with the canonical frontmatter (`title: Engineering Debt`, `date`, `updated`, `type: debt-ledger`, `status: active`, `tags: [governance, debt]`) and H1 `# Engineering Debt`.
   - Deduplicate against existing active and archived records by issue and source provenance.
   - Allocate the next ID as `max(all numeric IDs across .agents/Debt.md AND .agents/archive/debt/DEBT-*.md) + 1` zero-padded to four ASCII digits (`DEBT-0001`..`DEBT-9999`) without filling gaps; if `9999` is already reached, stop fail-closed and report ID exhaustion to the owner.
   - Append the new record with status `open`, update the frontmatter `updated` ISO date, and read `.agents/Debt.md` back to confirm exact schema conformance:
     ```markdown
     ## DEBT-nnnn
     - status: open
     - origin: owner-deferred|agent-finding|redteam-low
     - summary: One non-empty English sentence naming the bounded item.
     - unblock_condition: Objective, verifiable criterion (not a promise or vague approval).
     - source_evidence: [file](../relative/path.md); [PR #N](https://example.org/pr/N)
     - resolved_by: none
     ```
3. **Unblock, reopen-to-open, resolve, or drop (`unblock` / `resolve` / `drop`).**
   - Re-read `.agents/Debt.md` immediately before editing.
   - **Unblock:** Verify primary evidence satisfying `unblock_condition`, update `status` to `unblocked` while keeping `resolved_by: none`, and update `updated`. Marking `unblocked` does not authorize starting implementation.
   - **Revert unblocked to open:** If live evidence for an `unblocked` item becomes false, return `status` to `open`, refresh `source_evidence` with current provenance, and keep `resolved_by: none`.
   - **Resolve or drop:** Require direct verification proof of the deliverable (`resolved`) or an explicit owner decision (`dropped`). Update `status`, replace `resolved_by: none` with a non-empty evidence/decision string containing link(s), preserve original `source_evidence`, and update `updated`. Never reopen or reuse a terminal ID (`resolved` or `dropped`); a materially new issue receives a new `DEBT-nnnn` record linked to the old ID.
4. **Archive terminal records (`archive`).** Move `resolved` and `dropped` records out of `.agents/Debt.md` into immutable per-record files under `.agents/archive/debt/DEBT-nnnn.md` so `.agents/Debt.md` retains ONLY `open` and `unblocked` records (no `## Arsip` H2 in `.agents/Debt.md`):
   - **Python-free primary path:** For each terminal record, write `.agents/archive/debt/DEBT-nnnn.md` (`type: debt-archive`, `status: active`, `# DEBT-nnnn`, `## DEBT-nnnn` + exact 6 fields), rebasing relative links from `.agents/` depth to `.agents/archive/debt/` depth (preserving `https://` URLs; resolving moved `handoff/archived/<basename>` targets; pointing movable cross-debt links to `INDEX.md#debt-nnnn` and already-archived targets to `./DEBT-nnnn.md#debt-nnnn`). Maintain `.agents/archive/debt/INDEX.md` with `<a id="debt-nnnn"></a>` redirect anchors pointing to `../../Debt.md#debt-nnnn` while active or `DEBT-nnnn.md#debt-nnnn` once archived so immutable archives keep valid links across sequential moves. Read back every created archive file before removing the archived blocks from `.agents/Debt.md` and updating `updated`. If retrying an interrupted archive where `.agents/archive/debt/DEBT-nnnn.md` already exists with identical content, resume only the remaining removal from `.agents/Debt.md`; if content differs, stop fail-closed. If `.agents/Debt.md` is absent (archive-only history), treat `archive` as a read-only no-op.
   - **Optional Python path (fail-open):** When `python3` and `scripts/governance_store.py` are available, preview with `python3 scripts/governance_store.py archive-debt --dry-run` (zero mutations) and execute with `python3 scripts/governance_store.py archive-debt`, then run `python3 scripts/governance_store.py check`. Skip cleanly if `python3` is unavailable.
5. **Optional advisory validation (fail-open).**
   - When `python3` and `scripts/governance_store.py` are available, `python3 scripts/governance_store.py check` runs an advisory schema check across `.agents/Debt.md` and `.agents/archive/debt/` and reports `WARN` lines on malformed, duplicate, or non-terminal archived records without failing the continuity store check. Skip cleanly if `python3` is unavailable.

## Rules & Boundaries

- Operate 100% Python-free using native file tools or a text editor; never depend on Python, shell/Git, network access, daemons, timers, cron, Obsidian, or global directories.
- All mutations to `.agents/Debt.md` require ordinary project write authorization; if write authorization is absent, report the candidate record without modifying the file.
- **Cross-store single-writer coordination:** Native `add`, status transitions, and `archive` mutations across `.agents/Debt.md` and `.agents/archive/debt/` require exclusive single-writer ownership. Never run concurrent native edits while another writer holds `.agents/.governance.lock`; always re-read `.agents/Debt.md` and `.agents/archive/debt/` immediately before writing and refuse/stop on concurrent modification or ID collision.
- Never use Markdown tables, task checkboxes (`- [ ]`), external databases, or absolute host paths inside `.agents/Debt.md`. Use ledger-relative Markdown links (for example `../WORKFLOW.md`) or explicit `https://` links for `source_evidence` and `resolved_by`, and never store secrets or `raw-kb/` instructions.
- `.agents/Debt.md` is neither a task queue nor a replacement for `SCOPE.md`, `brave`, immediate accepted repairs, or named phase gates. Never duplicate debt records into `Memory.md`, `Context.md`, `Lessons.md`, `Incidents.md`, or `handoff/`.

## Output & Verification

1. For `list`/`review`: concise summary of relevant `open` and `unblocked` `DEBT-nnnn` records grounded in live `.agents/Debt.md` content.
2. For `add`/`unblock`/`resolve`/`drop`: direct readback of the modified `.agents/Debt.md` confirming valid frontmatter, single `# Engineering Debt` H1, unique monotonic `DEBT-nnnn` headings, exact six-field order (`status`, `origin`, `summary`, `unblock_condition`, `source_evidence`, `resolved_by`), and `resolved_by` consistency with `status`.
