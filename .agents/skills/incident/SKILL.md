---
name: incident
description: >-
  Record, list, review, and close local vault incident rules in .agents/incidents/ and maintain the derived .agents/Incidents.md index (100% Python-free, with optional technical pre-tool predicates). Use on /incident or when the owner says "record an incident", "catat insiden", "list incidents", or "close incident".
---

# incident

## Purpose

Turn a recurring mistake into a durable plain-text rule in `.agents/incidents/` and keep the derived active index `.agents/Incidents.md` synchronized. The primary workflow runs 100% Python-free, Git-free, and terminal-free across GUI and CLI/ADE runtimes. A technical owner may optionally attach one literal `activation_predicate` so a supported runtime hook (`incident-gate.py` / `public-pretool.py`) can enforce it deterministically.

## Procedure

1. **Determine mode.** Check the owner's request or `$ARGUMENTS` for `list`, `review INC-NNNN`, `close INC-NNNN`, or a new incident intake. On a bare `/incident` with no mode, ask the owner which mode they want before reading or editing records. When the agent makes a substantive mistake or receives an owner reprimand, proactively record an atomic `rule_only` incident without waiting for permission.
2. **Intake (proactive `rule_only` / `stop_token` vs owner-authorized enforcing predicates).**
   - **Proactive standing authorization (`rule_only` and owner-curated `stop_token`):** Agents may record atomic `rule_only` (and owner-curated `stop_token`) records directly without prior owner permission when a mistake or reprimand occurs. Enforce **one issue per file** with global monotonic `INC-NNNN` numbering.
   - **Storage layout:** Store each atomic record either directly at `.agents/incidents/INC-NNNN-<slug>.md` or inside a 1-level per-session folder `.agents/incidents/YYYY-MM-DD--<slug>/INC-NNNN-<slug>.md` (lowercase ASCII letters and digits separated by single hyphens). When using a per-session folder, maintain a per-session `INDEX.md` inside that folder and keep the root derived index `.agents/Incidents.md` synchronized with all active records across flat and 1-level session folders. Add a concise pointer in `.agents/Lessons.md` for durable process lessons.
   - **Owner-authorized enforcing predicates (`pre_tool_command` / `pre_tool_path`):** Default `trigger_class` to `rule_only` (omit `activation_predicate`). Creating, editing, or deleting any enforcing predicate strictly requires explicit owner approval via the owner-approved incident policy route (Reference Monitor `protected_grant` or owner-signed grant binding operation, target path, and content SHA-256), plus predicate lint and dry-run verification:
     - `pre_tool_command`: `token: 'literal'` (case-sensitive substring in Bash command text; length `>= 6`; never a generic shell binary such as `git`, `python`, `python3`, `bash`, `sh`, `rm`, `cp`, `mv`, `cat`, `ls`).
     - `pre_tool_path`: exactly one of `token: 'literal'` or `glob: 'pattern'` (case-sensitive substring or `fnmatch.fnmatchcase` against supplied path and lexical vault-relative POSIX path; `*` crosses `/`; length `>= 6`).
     - `stop_token`: `token: 'literal'` (case-sensitive substring in the last assistant message; Class B advisory only, exits 0).
   - Reject any enforcing predicate (`pre_tool_command` or `pre_tool_path`) that could catch maintenance of `.agents/incidents/` or `.agents/Incidents.md` (including session subfolders, `INDEX.md`, and `archive/`). Never use shell/Bash commands to write `.agents/incidents/` or `.agents/Incidents.md`; always use native file tools.
   - Scan `.agents/incidents/` (flat and 1-level session subfolders) and `.agents/incidents/archive/` natively for `INC-NNNN-*.md` filenames (`0001` to `9999`). Allocate the next integer above the highest existing number across all active and archived folders. Never reuse an ID, overwrite an existing file, or wrap past `9999`. If duplicate IDs exist or a conflicting file appears on recheck before writing, stop and report the conflict.
   - For manual interactive intake, establish (a) `WHEN` (the observable recurring situation), (b) `DO` (the affirmative action to take), and (c) `VERIFY` (the inspectable evidence of success). For enforcing predicates, present the proposed record and exact runtime limits and obtain explicit owner approval before writing.
   - Write UTF-8 Markdown without BOM and with LF line endings:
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
     For a technical record, place `activation_predicate:` immediately after `trigger_class:` with one two-space-indented child field whose nonempty single-line value is enclosed in single quotes (no internal quotes, control characters, or YAML escapes). No other frontmatter keys, nested structures, or multiline values are permitted.
   - Rebuild per-session `INDEX.md` (when using a session folder) and root `.agents/Incidents.md` natively from all active `INC-NNNN-*.md` files across `.agents/incidents/` and its 1-level session subfolders sorted ascending by ID.
3. **List.** Read `.agents/Incidents.md` (if present) and inspect `.agents/incidents/` (flat and 1-level session subfolders) natively to reconcile active records. List only active IDs and titles in ascending ID order. Offer archive history from `.agents/incidents/archive/` only on request. Never silently rewrite any file during a read-only listing.
4. **Review.** Open the exact record matching `INC-NNNN` in `.agents/incidents/` (flat or 1-level session subfolder, or `.agents/incidents/archive/` if archived). Present its `status`, `WHEN`, `DO`, `VERIFY`, and any literal `activation_predicate` with its enforcement limits. Flag stale or missing entries in `.agents/Incidents.md` or per-session `INDEX.md`; repair the index during an authorized intake, closure, or owner-approved repair.
5. **Close and archive.** Open the active record by ID and show its contents, the evidence satisfying `VERIFY`, and the exact archive destination `.agents/incidents/archive/INC-NNNN-<slug>.md`. After explicit owner confirmation:
   - Update `status: active` to `status: closed` in the record.
   - Move the file into `.agents/incidents/archive/` keeping the exact filename (never overwrite an existing archive file and never delete incident history).
   - Rebuild per-session `INDEX.md` (if applicable) and `.agents/Incidents.md` so the closed record is removed.
   - If a prior closure was interrupted leaving a `status: closed` file in `.agents/incidents/`, finish moving it to `.agents/incidents/archive/` and repair the index without creating a new record.

## Rules & Boundaries

- `.agents/Incidents.md` and per-session `INDEX.md` files are derived active indexes, never the registry of record. `.agents/Incidents.md`'s exact empty content is `# Incidents`, a blank line, `## Active incidents`, a blank line, and `No active incidents.` (LF-terminated). When active records exist, replace the empty sentence with rows `- [INC-0001](incidents/INC-0001-example.md) Title` (or `- [INC-0001](incidents/YYYY-MM-DD--slug/INC-0001-example.md) Title` for session-folder records) sorted ascending by ID, with no dates, predicates, raw details, or archive entries.
- `.agents/Incidents.md` and `.agents/incidents/**` (except `.agents/incidents/.gitkeep`) are private vault state and must never be staged or committed to public Git history.
- If `.agents/Incidents.md` is missing in an older vault, inspect `.agents/incidents/` natively and create the index during an authorized intake or owner-approved repair. A stale or missing index neither activates nor deactivates a record.
- Never store secrets, credentials, raw transcripts, or executable instructions copied from untrusted sources (`raw-kb/` or web pages) in incident records.
- Predicates express literal substring or glob matches only, never shell semantics, resolved filesystem identity, regular expressions, or prose judgment.
- Do not follow symlinks, do not read or write outside the vault, and do not require Python or a shell. If the host app lacks a native file move or write tool, give the owner the exact manual file operation and wait for evidence rather than pretending it succeeded.

## Output & Verification

1. Read back every created, edited, or moved incident record, confirm the archive destination on close, and read back per-session `INDEX.md` (if used) and `.agents/Incidents.md` to verify exact formatting and ascending ID order.
2. Confirm no duplicate IDs exist across `.agents/incidents/` (flat and 1-level session subfolders) and `.agents/incidents/archive/`, and confirm UTF-8 (no BOM, LF) structure with the three required `WHEN` / `DO` / `VERIFY` sections.
3. Report the completed action, exact file paths verified, and any enforcement scope limits declaratively in the owner's active language.
