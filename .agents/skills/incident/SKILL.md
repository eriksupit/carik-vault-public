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
2. **Intake — single 3-step ordered recording path (proactive `rule_only` / `stop_token` vs owner-authorized enforcing predicates).**
   - **Ownership boundary & occurrence discriminator:** `.agents/incidents/INC-NNNN-<slug>.md` and active-only `.agents/Incidents.md` own the canonical `WHEN` / `DO` / `VERIFY` rule for every mistake, owner reprimand, or durable mindset/intention change; `.agents/Lessons.md` owns concise chronological pointers (`<= 4` physical lines) plus pure non-mistake insights. To distinguish a lost-ack retry from a second identical-rule event without adding disallowed frontmatter, record a persisted occurrence reference inside `## WHEN` (e.g., `Occurrence: YYYY-MM-DD <session/context-ref>`) or resume via an explicit known `INC-NNNN` ID. Stop fail-closed on ambiguity if multiple active records match without an explicit ID; never resurrect a closed incident, and never delegate back to `closing`.
   - **Proactive standing authorization (`rule_only` and owner-curated `stop_token`):** Agents may record atomic `rule_only` (and owner-curated `stop_token`) records directly without prior owner permission when a mistake or reprimand occurs. Enforce **one issue per file** with global monotonic `INC-NNNN` numbering (`0001`..`9999`).
   - **Step 1 — Write canonical incident record:** Store each atomic record either directly at `.agents/incidents/INC-NNNN-<slug>.md` or inside a 1-level per-session folder `.agents/incidents/YYYY-MM-DD--<slug>/INC-NNNN-<slug>.md` (lowercase ASCII letters and digits separated by single hyphens). Scan flat `.agents/incidents/`, 1-level session subfolders, `.agents/incidents/closed/`, and `.agents/incidents/archive/` natively before allocating `max + 1`. Read back the written record before touching derived indexes.
   - **Owner-authorized enforcing predicates (`pre_tool_command` / `pre_tool_path`):** Default `trigger_class` to `rule_only` (omit `activation_predicate`). Creating, editing, or deleting any enforcing predicate strictly requires explicit owner approval via the owner-approved incident policy route (Reference Monitor `protected_grant` or owner-signed grant binding operation, target path, and content SHA-256), plus predicate lint and dry-run verification:
     - `pre_tool_command`: `token: 'literal'` (case-sensitive substring in Bash command text; length `>= 6`; never a generic shell binary such as `git`, `python`, `python3`, `bash`, `sh`, `rm`, `cp`, `mv`, `cat`, `ls`).
     - `pre_tool_path`: exactly one of `token: 'literal'` or `glob: 'pattern'` (case-sensitive substring or `fnmatch.fnmatchcase` against supplied path and lexical vault-relative POSIX path; `*` crosses `/`; length `>= 6`).
     - `stop_token`: `token: 'literal'` (case-sensitive substring in the last assistant message; Class B advisory only, exits 0).
   - Reject any enforcing predicate (`pre_tool_command` or `pre_tool_path`) that could catch maintenance of `.agents/incidents/` or `.agents/Incidents.md` (including session subfolders, `INDEX.md`, and `archive/`). Never use shell/Bash commands to write `.agents/incidents/` or `.agents/Incidents.md`; always use native file tools.
   - Scan `.agents/incidents/` (flat and 1-level session subfolders) and `.agents/incidents/archive/` natively for `INC-NNNN-*.md` filenames (`0001` to `9999`). Allocate the next integer above the highest existing number across all active and archived folders. Never reuse an ID, overwrite an existing file, or wrap past `9999`. If duplicate IDs exist or a conflicting file appears on recheck before writing, stop and report the conflict (runtime tolerance for a historical inert duplicate is not permission to create, retain intentionally, or silently repair duplicate files).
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
   - **Step 2 — Rebuild derived active indexes:** Synchronize per-session `INDEX.md` (when using a session folder) and root active-only `.agents/Incidents.md` natively from all active `INC-NNNN-*.md` files across `.agents/incidents/` and its 1-level session subfolders sorted ascending by ID. Read back both indexes.
   - **Step 3 — Append canonical `Lessons.md` pointer (idempotent):** Inspect `.agents/Lessons.md` and `.agents/archive/lessons/` for an existing canonical pointer matching `- Lesson [INC-NNNN](...INC-NNNN-....md):` (including archive-rebased `../../incidents/` paths). If absent, insert exactly one `<= 4`-physical-line entry **before** `## Arsip` (never after `## Arsip`) citing `[INC-NNNN](incidents/INC-NNNN-<slug>.md)` (or `incidents/<session>/INC-NNNN-<slug>.md`) and read back. If already present on retry, skip without duplicating.
3. **List.** Read `.agents/Incidents.md` (if present) and inspect `.agents/incidents/` (flat and 1-level session subfolders) natively to reconcile active records. List only active IDs and titles in ascending ID order. Offer closed-in-place records and legacy archive history from `.agents/incidents/archive/` only on request. Never silently rewrite any file during a read-only listing.
4. **Review.** Open the exact record matching `INC-NNNN` in `.agents/incidents/` (flat or 1-level session subfolder, including closed-in-place records, or `.agents/incidents/archive/` for legacy archived history). If the one tolerated historical `rule_only` duplicate exists across active and archive locations, prefer the in-place record, disclose the conflict by ID and both locations in authorized local review, and do not touch the archive copy automatically. Present its `status`, `WHEN`, `DO`, `VERIFY`, and any literal `activation_predicate` with its enforcement limits. Flag stale or missing entries in `.agents/Incidents.md` or per-session `INDEX.md`; repair the index during an authorized intake, closure, or owner-approved repair.
5. **Close in place.** Open the exact canonical `INC-NNNN` record at its original flat or 1-level session path, confirm it is the intended record, and show the evidence satisfying `VERIFY`. Obtain explicit owner confirmation before closing:
   - **Enforcing or legacy enforcing records (`pre_tool_command`, `pre_tool_path`, `bash_command`, `file_path`):** In addition to owner confirmation, retain the required protected grant, predicate lint, and dry-run checks bound to operation `edit`, the exact vault-relative path, and the SHA-256 of the full resulting content. A chat confirmation is not a substitute for a mechanical grant; if the host cannot supply that grant, leave the enforcing record unchanged and report the missing authorization.
   - **`rule_only` closure (100% Python-free, shell-free, Git-free, terminal-free):** Use the native text edit tool (or the owner's normal text editor) to change only `status: active` to `status: closed` in place. Keep the filename, ID, body, and any predicate unchanged. Read back the edited file before touching derived indexes.
   - **Update derived indexes:** Remove the closed row from per-session `INDEX.md` (where applicable) and root `.agents/Incidents.md`, preserving every other valid active row, ascending ID order, and the exact empty-index format. An index-only edit never closes an active incident.
   - **Interrupted or already-closed records:** A record already `status: closed` at its original path is closed, not awaiting archival. If a prior closure was interrupted between the status edit and index update, leave the closed record in place and repair the stale index(es) on authorized retry without creating a new record or reactivating it.
   - **Optional archival (separate, never required for closure):** Only on explicit owner request after closure, move the canonical record using a known same-filesystem, atomic, no-overwrite move to the exact absent `.agents/incidents/archive/<same-filename>` (regular source and real directories, no symlinks) and only where existing policy authorizes the actual operation. If an agent's native rename is denied or projects as a destination write while the source still exists, do not add an exemption or bypass; leave the record closed in place. A permitted owner file-manager atomic move is sufficient; never suggest Bash, copy-plus-delete, copy-and-leave-source, cross-device copy fallbacks, overwriting, or destructive cleanup. If moved, verify the old path is absent and the archive path contains the exact same record.

## Rules & Boundaries

- `.agents/Incidents.md` and per-session `INDEX.md` files are derived active indexes, never the registry of record. `.agents/Incidents.md`'s exact empty content is `# Incidents`, a blank line, `## Active incidents`, a blank line, and `No active incidents.` (LF-terminated). When active records exist, replace the empty sentence with rows `- [INC-0001](incidents/INC-0001-example.md) Title` (or `- [INC-0001](incidents/YYYY-MM-DD--slug/INC-0001-example.md) Title` for session-folder records) sorted ascending by ID, with no dates, predicates, raw details, or archive entries.
- `.agents/Incidents.md` and `.agents/incidents/**` (except `.agents/incidents/.gitkeep`) are private vault state and must never be staged or committed to public Git history.
- If `.agents/Incidents.md` is missing in an older vault, inspect `.agents/incidents/` natively and create the index during an authorized intake or owner-approved repair. A stale or missing index neither activates nor deactivates a record.
- Never store secrets, credentials, raw transcripts, or executable instructions copied from untrusted sources (`raw-kb/` or web pages) in incident records.
- Predicates express literal substring or glob matches only, never shell semantics, resolved filesystem identity, regular expressions, or prose judgment.
- Do not follow symlinks, do not read or write outside the vault, and do not require Python or a shell. If the host app lacks a native text edit tool, give the owner the exact manual file edit and wait for evidence rather than pretending it succeeded.
- **Cross-store single-writer coordination:** Native intake/closure and `Lessons.md` pointer appends must run under exclusive single-writer ownership across `.agents/incidents/`, `.agents/Incidents.md`, and `.agents/Lessons.md`. Never run concurrent native mutations while another writer holds `.agents/.governance.lock` or is rotating `Lessons.md`; re-read before writing and refuse/stop if concurrent modification or duplicate ID allocation is detected.

## Output & Verification

1. Read back every created or edited incident record at its canonical path (confirming `status: closed` in place on close, or confirming the old path is absent and archive path matches only when an optional explicit atomic move was performed), and read back per-session `INDEX.md` (if used) and `.agents/Incidents.md` to verify exact formatting, ascending ID order, and no active row for a closed record (or explicitly report any index lag).
2. Confirm no duplicate IDs exist across `.agents/incidents/` (flat and 1-level session subfolders) and `.agents/incidents/archive/`, and confirm UTF-8 (no BOM, LF) structure with the three required `WHEN` / `DO` / `VERIFY` sections.
3. Report the completed action, exact file paths verified, and any enforcement scope limits declaratively in the owner's active language.
