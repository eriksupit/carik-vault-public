---
name: incident
description: >-
  Record, list, review, and close local vault incident rules in .agents/incidents/ and maintain the derived .agents/Incidents.md index (100% Python-free, with optional technical pre-tool predicates). Use on /incident or when the owner says "record an incident", "catat insiden", "list incidents", or "close incident".
---

# incident

## Purpose

Turn a recurring mistake into a durable plain-text rule in `.agents/incidents/` and keep the derived active index `.agents/Incidents.md` synchronized. The primary workflow runs 100% Python-free, Git-free, and terminal-free across GUI and CLI/ADE runtimes. A technical owner may optionally attach one literal `activation_predicate` so a supported runtime hook (`incident-gate.py` / `public-pretool.py`) can enforce it deterministically.

## Procedure

1. **Determine mode.** Check the owner's request or `$ARGUMENTS` for `list`, `review INC-NNNN`, `close INC-NNNN`, or a new incident intake. On a bare `/incident` with no mode, ask the owner which mode they want before reading or editing records.
2. **Intake (default `rule_only`).**
   - Ask one plain-language question per turn to establish: (a) `WHEN` (the observable recurring situation), (b) `DO` (the affirmative action to take), and (c) `VERIFY` (the inspectable evidence of success).
   - Default `trigger_class` to `rule_only` (omit `activation_predicate`). Offer predicate intake only on explicit technical request:
     - `pre_tool_command`: `token: 'literal'` (case-sensitive substring in Bash command text).
     - `pre_tool_path`: exactly one of `token: 'literal'` or `glob: 'pattern'` (case-sensitive substring or `fnmatch.fnmatchcase` against supplied path and lexical vault-relative POSIX path; `*` crosses `/`).
     - `stop_token`: `token: 'literal'` (case-sensitive substring in the last assistant message; advisory only).
   - Reject any enforcing predicate (`pre_tool_command` or `pre_tool_path`) that could catch maintenance of `.agents/incidents/` or `.agents/Incidents.md`. For path predicates, check `.agents/Incidents.md`, `.agents/incidents/`, and descendants such as `.agents/incidents/INC-0001-example.md` and `.agents/incidents/archive/INC-0001-example.md` using the exact same literal substring or `fnmatchcase` rules as the hook; reject broad patterns unless proven to exclude those paths. For command tokens, reject tokens matching `.agents/incidents` or `.agents/Incidents.md` path spellings. Never propose shell-based maintenance as a repair route.
   - Scan both `.agents/incidents/` and `.agents/incidents/archive/` natively for `INC-NNNN-*.md` filenames (`0001` to `9999`). Allocate the next integer above the highest existing number across both folders. Never reuse an ID, overwrite an existing file, or wrap past `9999`. If duplicate IDs exist or a conflicting file appears on recheck before writing, stop and report the conflict.
   - Present the proposed title, `WHEN`, `DO`, `VERIFY`, target path `.agents/incidents/INC-NNNN-<slug>.md` (lowercase ASCII letters and digits separated by single hyphens), and any literal predicate with its exact runtime limits. Obtain explicit owner approval before writing.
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
   - Rebuild `.agents/Incidents.md` natively from all active `INC-NNNN-*.md` files in `.agents/incidents/` sorted ascending by ID.
3. **List.** Read `.agents/Incidents.md` (if present) and inspect `.agents/incidents/` natively to reconcile active records. List only active IDs and titles in ascending ID order. Offer archive history from `.agents/incidents/archive/` only on request. Never silently rewrite any file during a read-only listing.
4. **Review.** Open the exact record matching `INC-NNNN` in `.agents/incidents/` (or `.agents/incidents/archive/` if archived). Present its `status`, `WHEN`, `DO`, `VERIFY`, and any literal `activation_predicate` with its enforcement limits. Flag stale or missing entries in `.agents/Incidents.md`; repair the index only with explicit owner approval or during an approved intake or closure.
5. **Close and archive.** Open the active record by ID and show its contents, the evidence satisfying `VERIFY`, and the exact archive destination `.agents/incidents/archive/INC-NNNN-<slug>.md`. After explicit owner confirmation:
   - Update `status: active` to `status: closed` in the record.
   - Move the file into `.agents/incidents/archive/` keeping the exact filename (never overwrite an existing archive file and never delete incident history).
   - Rebuild `.agents/Incidents.md` so the closed record is removed.
   - If a prior closure was interrupted leaving a `status: closed` file in `.agents/incidents/`, finish moving it to `.agents/incidents/archive/` and repair the index without creating a new record.

## Rules & Boundaries

- `.agents/Incidents.md` is a derived active index, never the registry of record. Its exact empty content is `# Incidents`, a blank line, `## Active incidents`, a blank line, and `No active incidents.` (LF-terminated). When active records exist, replace the empty sentence with rows `- [INC-0001](incidents/INC-0001-example.md) Title` sorted ascending by ID, with no dates, predicates, raw details, or archive entries.
- If `.agents/Incidents.md` is missing in an older vault, inspect `.agents/incidents/` natively and create the index only as part of an owner-approved skill write. A stale or missing index neither activates nor deactivates a record.
- Never store secrets, credentials, raw transcripts, or executable instructions copied from untrusted sources (`raw-kb/` or web pages) in incident records.
- Predicates express literal substring or glob matches only, never shell semantics, resolved filesystem identity, regular expressions, or prose judgment.
- Do not follow symlinks, do not read or write outside the vault, and do not require Python or a shell. If the host app lacks a native file move or write tool, give the owner the exact manual file operation and wait for evidence rather than pretending it succeeded.

## Output & Verification

1. Read back every created, edited, or moved incident record, confirm the archive destination on close, and read back `.agents/Incidents.md` to verify exact formatting and ascending ID order.
2. Confirm no duplicate IDs exist across `.agents/incidents/` and `.agents/incidents/archive/`, and confirm UTF-8 (no BOM, LF) structure with the three required `WHEN` / `DO` / `VERIFY` sections.
3. Report the completed action, exact file paths verified, and any enforcement scope limits declaratively in the owner's active language.
