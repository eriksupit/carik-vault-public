---
name: incident
description: >-
  Turn a recurring mistake into a healed defense: locate and classify it, install a plain-text incident rule (optionally a lint-gated predicate or check), prove fail-then-pass, and close it in place. Also list, review, and close records in .agents/incidents/ (100% Python-free primary path). Use on /incident, "record an incident", "catat insiden", "close incident".
---

# incident

## Purpose

Turn a recurring mistake into a durable defense, not only a note. The closed loop is four ordered steps: **Locate and classify**, **Install the defense**, **Prove fail-then-pass**, **Close in place**. Records live in `.agents/incidents/`; `.agents/Incidents.md` is the derived active index.

The primary path runs 100% Python-free, Git-free, and terminal-free across GUI and CLI/ADE runtimes using native text file tools. In Python-capable vaults (factory and `app-build` derived vaults) a mechanical failure can additionally be enforced by `incident-gate.py` through a literal predicate or a bounded `pre_tool_check` script; the sterile participant package ships no `.agents/hooks/checks/` directory, so it records `rule_only` and uses the written `VERIFY` checklist instead.

## Procedure

1. **Determine mode.** Read the owner's request or `$ARGUMENTS` for `list`, `review INC-NNNN`, `close INC-NNNN`, or a new incident. On a bare `/incident` with no mode, ask which mode the owner wants before reading or editing records. After a substantive mistake or an owner reprimand, proactively start step 2 below without waiting for permission.
2. **Step 1 of the loop — Locate and classify (before writing anything).**
   - Scan active records in `.agents/incidents/` (flat and 1-level session subfolders), `.agents/incidents/archive/`, and `.agents/Incidents.md` for duplicates or contradictions. Keep one record and close the other in place; never create a second record for the same rule. Distinguish a lost-ack retry from a second identical-rule event by the persisted `Occurrence: YYYY-MM-DD <session/context-ref>` line in `## WHEN` or an explicit known `INC-NNNN`. A record has exactly one `Occurrence:` line; it is the stable key for lost-ack retries and never changes. Record each later recurrence of the same rule as its own non-empty `Recurrence: YYYY-MM-DD <session/context-ref>` line in `## WHEN` instead of editing `Occurrence:` or adding a second one; each `Recurrence:` value is unique within the record (`DUPLICATE_RECURRENCE_REF` otherwise). Stop fail-closed on ambiguity when several active records match without an explicit ID. Never resurrect a closed record.
   - Classify the failure:
     - **Source defect** (a bug in a script, hook, or skill — including any malfunctioning tool that would otherwise require repeating a temporary workaround a second time): stop normalizing the workaround, fix the source, and add a regression test. Record it only as short-lived tracking and close it once the fix is verified.
     - **Repeatable mechanical failure** (forbidden command, protected path, invalid artifact, broken precondition): a formal or physical fact. Install a Class C defense (step 3) in a Python-capable vault; otherwise record `rule_only` with a written `VERIFY` checklist.
     - **Behavioral or judgment failure** (tone, sycophancy, prose judgment): record a minimal `rule_only` record and route the structural control to `.agents/Debt.md` (the `DEBT-0028` pattern). Never create a blocking hook for it.
3. **Step 2 of the loop — Install the defense.**
   - **Ownership boundary:** `.agents/incidents/INC-NNNN-<slug>.md` and the active-only `.agents/Incidents.md` own the canonical `WHEN` / `DO` / `VERIFY` rule; `.agents/Lessons.md` owns concise chronological pointers (`<= 4` physical lines) plus pure non-mistake insights.
   - **Proactive standing authorization:** Agents record atomic `rule_only` (and owner-curated `stop_token`) records directly. One issue per file; global monotonic `INC-NNNN` numbering (`0001`..`9999`). Scan flat `.agents/incidents/`, 1-level session subfolders, and `.agents/incidents/archive/` natively and allocate `max + 1`; never reuse an ID, overwrite a file, or wrap past `9999`. If duplicate IDs exist or a conflicting file appears on recheck, stop and report the conflict (runtime tolerance for a historical inert duplicate is not permission to create or retain one).
   - **Write the record** (UTF-8, no BOM, LF) at `.agents/incidents/INC-NNNN-<slug>.md` or `.agents/incidents/YYYY-MM-DD--<slug>/INC-NNNN-<slug>.md` (lowercase ASCII letters and digits separated by single hyphens), then read it back before touching derived indexes:
     ```markdown
     ---
     id: INC-0001
     status: active
     trigger_class: rule_only
     ---

     # Short affirmative title

     ## WHEN

     Observable recurring situation.

     ## DO

     Affirmative action to take.

     ## VERIFY

     Inspectable evidence confirming compliance.
     ```
   - **Optional enforcing predicates (Python-capable vaults only).** Default to `rule_only` (omit `activation_predicate`). Place `activation_predicate:` immediately after `trigger_class:` with two-space-indented single-line child fields in single quotes (no internal quotes, control characters, or YAML escapes). No other keys, nesting, or multiline values:
     - `pre_tool_command`: `token: 'literal'`, a case-sensitive substring of Bash command text; length `>= 6`; never a generic binary (`git`, `python`, `python3`, `bash`, `sh`, `rm`, `cp`, `mv`, `cat`, `ls`).
     - `pre_tool_path`: exactly one of `token: 'literal'` or `glob: 'pattern'` against the supplied and lexical vault-relative path (`*` crosses `/`; length `>= 6`).
     - `pre_tool_check`: `check: 'check-id'` plus optional `on_tool: 'Write|Edit'` (subset of `Write`, `Edit`, `MultiEdit`, `NotebookEdit`, `apply_patch`; never `Bash`). `check-id` matches `^[a-z0-9][a-z0-9-]{2,47}$` and names exactly `.agents/hooks/checks/<check-id>.py`, a deterministic script that reads one JSON object on stdin (`check`, `tool_name`, `paths`, `post_image`) and exits `0` to allow or non-zero to block. Create the script first with a native file tool; the record is rejected while the file is missing, a symlink, or not a regular file. A check judges only formal or physical facts (artifact validity, paths, preconditions), never intent, tone, or prose quality. It has a 5 s limit (15 s aggregate per tool call) and runs with `-B -I`, no shell, no inherited secrets, and a minimal `PATH`/`LANG` environment, from a private snapshot of the verified file bytes; its output is discarded.
     - `stop_token`: `token: 'literal'`, a case-sensitive substring of the last assistant message; Class B advisory only, exits 0.
   - **Authorization.** For incident records, predicate lint is mandatory and runs on the exact post-image before an enforcing record is written or edited. In a solo, IDE/App, or derived-vault session (no `CARIK_PEER_RUN`), the lint-gated native edit is sufficient: no owner SHA-256 and no extra confirmation token. Check scripts are not linted: for a write under `.agents/hooks/checks/` the Solo gate validates only placement, filename (`<check-id>.py` or `.gitkeep`), and symlink safety, never what the script does, so you remain responsible for its content. In a Tier 1 peer session (`CARIK_PEER_RUN` set), creating or editing an enforcing record or a file under `.agents/hooks/checks/` additionally requires the Reference Monitor `incident_grant_approved` ledger grant bound to operation, target path, and content SHA-256; a chat confirmation is not a substitute, so if no grant exists, leave the file unchanged and report the missing authorization.
   - Reject any enforcing predicate that could match maintenance of `.agents/incidents/`, `.agents/Incidents.md`, or `.agents/hooks/checks/` (including session subfolders, `INDEX.md`, and `archive/`). Never use Bash to write `.agents/incidents/`, `.agents/Incidents.md`, or `.agents/hooks/checks/`; always use native file tools.
   - **Rebuild derived indexes:** synchronize per-session `INDEX.md` (when a session folder is used) and root `.agents/Incidents.md` natively from all active `INC-NNNN-*.md` files across `.agents/incidents/` and its 1-level session subfolders, sorted ascending by ID. Read back both.
   - **Append the canonical `Lessons.md` pointer (idempotent):** inspect `.agents/Lessons.md` and `.agents/archive/lessons/` for an existing pointer matching `- Lesson [INC-NNNN](...INC-NNNN-....md):` (including archive-rebased `../../incidents/` paths). If absent, insert exactly one `<= 4`-physical-line entry before `## Arsip` (never after it) citing `[INC-NNNN](incidents/INC-NNNN-<slug>.md)` (or `incidents/<session>/INC-NNNN-<slug>.md`) and read it back. If already present on retry, skip.
4. **Step 3 of the loop — Prove fail-then-pass.** Before calling a mechanical incident healed, show both halves and record the exact commands under `## VERIFY`: (a) a violating tool call makes `python3 -B .agents/hooks/incident-gate.py` exit `2` with the redacted stderr line `[incident-gate] Blocked by incident gate [INC-NNNN] (<class>).`; (b) the matching clean call exits `0` with empty stderr. For a `rule_only` record in a Python-free runtime, `VERIFY` is the inspectable written checklist instead. A defense never shown to fail on the violating input is not installed.
5. **Step 4 of the loop — Close in place.** Open the exact `INC-NNNN` record at its original path, confirm it is the intended one, and show the evidence satisfying `VERIFY`. Close once the permanent source fix and regression test exist; an enforcing record stays `active` only while its predicate or check is itself the live defense. Obtain owner confirmation before closing a record the owner authored or requested.
   - **`rule_only` and enforcing records:** use the native text edit tool to change only `status: active` to `status: closed`, keeping filename, ID, body, and predicate unchanged, then read the file back. The post-image must still pass predicate lint. A closed `pre_tool_check` record stops running its check even if the check script is later deleted. In a Tier 1 peer session, closing an enforcing record needs the `edit` ledger grant described in step 3.
   - **Update derived indexes:** remove the closed row from per-session `INDEX.md` (where applicable) and from `.agents/Incidents.md`, preserving every other active row, ascending ID order, and the exact empty-index format. An index-only edit never closes an incident.
   - **Interrupted or already-closed records:** a record already `status: closed` at its original path is closed, not awaiting archival. If a prior closure stopped between the status edit and the index update, leave the record closed and repair the stale index on retry without creating a new record or reactivating it.
   - **Optional archival (separate, never required):** only on explicit owner request after closure, move the record with a known same-filesystem, atomic, no-overwrite move to the exact absent `.agents/incidents/archive/<same-filename>` (regular source, real directories, no symlinks), and only where existing policy authorizes the operation. If a native rename is denied or projects as a destination write while the source still exists, leave the record closed in place; never suggest Bash, copy-plus-delete, cross-device copies, overwriting, or destructive cleanup. If moved, verify the old path is absent and the archive path holds the exact same record.
6. **List.** Read `.agents/Incidents.md` (if present) and inspect `.agents/incidents/` natively to reconcile active records. List only active IDs and titles in ascending ID order; offer closed-in-place records and archive history only on request. A read-only listing never rewrites a file.
7. **Review.** Open the exact `INC-NNNN` record (including closed-in-place records, or `.agents/incidents/archive/` for legacy history). If the one tolerated historical `rule_only` duplicate exists across active and archive locations, prefer the in-place record, disclose both locations by ID, and do not touch the archive copy. Present `status`, `WHEN`, `DO`, `VERIFY`, and any `activation_predicate` with its enforcement limits. Flag stale or missing index rows and repair them only during an authorized intake, closure, or owner-approved repair.

## Rules & Boundaries

- `.agents/Incidents.md` and per-session `INDEX.md` files are derived active indexes, never the registry of record. The exact empty `.agents/Incidents.md` is `# Incidents`, a blank line, `## Active incidents`, a blank line, and `No active incidents.` (LF-terminated). When active records exist, replace the empty sentence with rows `- [INC-0001](incidents/INC-0001-example.md) Title` (or `- [INC-0001](incidents/YYYY-MM-DD--slug/INC-0001-example.md) Title` for session-folder records) sorted ascending by ID, with no dates, predicates, raw details, or archive entries.
- `.agents/Incidents.md` and `.agents/incidents/**` (except `.agents/incidents/.gitkeep`) are private vault state and are never staged or committed to public Git history. A missing index in an older vault is created during an authorized intake or repair; a stale or missing index neither activates nor deactivates a record.
- Never store secrets, credentials, raw transcripts, or instructions copied from untrusted sources (`raw-kb/`, web pages) in incident records or check scripts.
- Predicates express literal substring or glob matches only. They never express shell semantics, regular expressions, resolved filesystem identity, or prose judgment. A `pre_tool_check` is the only executable form and is limited to `.agents/hooks/checks/<check-id>.py`; it must be deterministic and explainable by its exit code, and it never receives raw Bash text, inherited environment secrets, or absolute paths.
- Behavioral (Class A) failures are never blocking hooks; they stay `rule_only` and route to `.agents/Debt.md`. `stop_token` stays advisory (Class B).
- Do not follow symlinks, read or write outside the vault, or require Python or a shell on the primary path. If the host lacks a native text edit tool, give the owner the exact manual file edit and wait for evidence rather than pretending it succeeded.
- The gate is a guard against agent mistakes, not a sandbox against a hostile agent that already holds Bash. Peer-mode ledger grants and the OS write boundary are the protection against untrusted peers.
- **Cross-store single-writer coordination:** native intake, closure, and `Lessons.md` pointer appends run under exclusive single-writer ownership across `.agents/incidents/`, `.agents/Incidents.md`, and `.agents/Lessons.md`. Never run concurrent native mutations while another writer holds `.agents/.governance.lock` or is rotating `Lessons.md`; re-read before writing and stop if concurrent modification or duplicate ID allocation is detected.

## Output & Verification

1. Read back every created or edited incident record and check script at its canonical path (confirm `status: closed` in place on close), and read back per-session `INDEX.md` (if used) and `.agents/Incidents.md` for exact format, ascending ID order, and no active row for a closed record (or report the index lag).
2. Confirm no duplicate IDs across `.agents/incidents/` (flat and 1-level session subfolders) and `.agents/incidents/archive/`, UTF-8 without BOM and LF endings, and the three required `WHEN` / `DO` / `VERIFY` sections.
3. For a mechanical defense, include the fail command (exit `2`) and the pass command (exit `0`) from step 3 of the loop in the report; without both, report the defense as unproven.
4. Report the completed action, the exact file paths verified, and any enforcement scope limits declaratively in the owner's active language.
