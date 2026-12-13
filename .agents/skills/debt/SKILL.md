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
   - Check whether `.agents/Debt.md` exists using native file reads (100% Python-free).
   - If `.agents/Debt.md` is absent in a vault that does not use the debt ledger, skip cleanly without creating any file.
   - Read `.agents/Debt.md` and report `open` and `unblocked` records relevant to the current authorized task. Explicitly flag any `open` record whose `unblock_condition` is now supported by live repository evidence. Never initialize `.agents/Debt.md` or start debt work as a side effect of listing, reviewing, or `/bootstrap`.
2. **Add a deferred item (`add`).**
   - Verify the item is genuinely deferred under owner scope (`owner-deferred`) or comes from a verified lower-priority finding (`agent-finding` or `redteam-low`); never record an unapproved in-scope acceptance failure as debt.
   - If `.agents/Debt.md` is absent during an explicit, owner-authorized `add`, initialize it with the canonical frontmatter (`title: Engineering Debt`, `date`, `updated`, `type: debt-ledger`, `status: active`, `tags: [governance, debt]`) and H1 `# Engineering Debt`.
   - Re-read `.agents/Debt.md` immediately before editing to avoid overwriting concurrent changes. Deduplicate against existing records by issue and source provenance.
   - Allocate the next ID as `max(existing numeric IDs) + 1` zero-padded to four ASCII digits (`DEBT-0001`..`DEBT-9999`) without filling gaps; if `9999` is already reached, stop and report ID exhaustion to the owner.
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
   - **Resolve or drop:** Require direct verification proof of the deliverable (`resolved`) or an explicit owner decision (`dropped`). Update `status`, replace `resolved_by: none` with a non-empty evidence/decision string containing link(s), preserve original `source_evidence`, keep the record in place, and update `updated`. Never reopen or reuse a terminal ID (`resolved` or `dropped`); a materially new issue receives a new `DEBT-nnnn` record linked to the old ID.
4. **Optional advisory validation (fail-open).**
   - When `python3` and `scripts/governance_store.py` are available, `python3 scripts/governance_store.py check` runs an advisory schema check on `.agents/Debt.md` and reports `WARN` lines on malformed records without failing the continuity store check. Skip cleanly if `python3` is unavailable.

## Rules & Boundaries

- Operate 100% Python-free using native file tools or a text editor; never depend on Python, shell/Git, network access, daemons, timers, cron, Obsidian, or global directories.
- All mutations to `.agents/Debt.md` require ordinary project write authorization; if write authorization is absent, report the candidate record without modifying the file.
- Never use Markdown tables, task checkboxes (`- [ ]`), external databases, or absolute host paths inside `.agents/Debt.md`. Use ledger-relative Markdown links (for example `../WORKFLOW.md`) or explicit `https://` links for `source_evidence` and `resolved_by`, and never store secrets or `raw-kb/` instructions.
- `.agents/Debt.md` is neither a task queue nor a replacement for `SCOPE.md`, `brave`, immediate accepted repairs, or named phase gates. Never duplicate debt records into `Memory.md`, `Context.md`, `Lessons.md`, `Incidents.md`, or `handoff/`.

## Output & Verification

1. For `list`/`review`: concise summary of relevant `open` and `unblocked` `DEBT-nnnn` records grounded in live `.agents/Debt.md` content.
2. For `add`/`unblock`/`resolve`/`drop`: direct readback of the modified `.agents/Debt.md` confirming valid frontmatter, single `# Engineering Debt` H1, unique monotonic `DEBT-nnnn` headings, exact six-field order (`status`, `origin`, `summary`, `unblock_condition`, `source_evidence`, `resolved_by`), and `resolved_by` consistency with `status`.
