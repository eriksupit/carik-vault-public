---
name: remember
description: >-
  Save one durable sourced fact to .agents/memory/{fact}.md and refresh .agents/Memory.md with native file edits (optional Python check), or look up saved facts honestly. Use when the owner says "ingat ini", "tolong catat bahwa", "simpan sebagai fakta", or "kamu ingat soal X?".
---

# remember

## Purpose

Save one durable sourced fact, decision, term, or preference to `.agents/memory/<fact>.md` and refresh the `.agents/Memory.md` index, or answer memory lookups honestly from existing records. Primary path uses native Markdown file edits with zero mandatory Python dependency.

## Procedure

1. **Choose mode: lookup or save.**
   - **Lookup mode ("do you remember X?"):** inspect `.agents/Memory.md` and matching files in `.agents/memory/`. Answer strictly from `status: active` entries with their effective dates. If absent, reply honestly that no record exists for X and offer to save it if the owner provides it now.
   - **Save mode:** continue to step 2.
2. **Filter eligibility and security.** Admit only durable facts not cheaply recovered from canonical artifacts (one fact per file). Reject secrets and sensitive PII (passwords, PINs, card numbers, bank credentials, API keys, tokens, private keys, OTPs, national ID numbers); never repeat, quote, partially mask, or offer masked storage of their values in replies, files, or commands—even when refusing. Refer to the item only generically (e.g., "the PIN" or `[REDACTED]`) and offer only a non-secret pointer if helpful.
3. **Establish source and slot.** State the fact in one clear sentence and attach its source: existing vault path, URL, `source_id:<id>` from `raw-kb/SOURCES.md`, or this session's `.agents/Context.md` entry for spoken owner statements. Choose `scope` (e.g., `project`) and `fact_key` (concise `kebab-case`), and check `.agents/Memory.md` for an existing active fact in the same `scope + fact_key` slot.
4. **Write `.agents/memory/<fact_key>.md`** (append date suffix if filename already exists):
   ```markdown
   ---
   title: <short fact title>
   date: YYYY-MM-DD
   updated: YYYY-MM-DD
   type: memory-fact
   status: active
   tags:
     - memory
   fact_id: <fact_key>-YYYYMMDD
   scope: <scope>
   stage: <stage or "general">
   fact_key: <fact_key>
   effective: YYYY-MM-DD
   source:
     - <path | URL | source_id:...>
   supersedes: []
   superseded_by:
   ---

   <Fact statement in one or two clear sentences.>
   ```
5. **Handle supersession (when the same slot already has an active fact).** Update the older file to `status: superseded` with `superseded_by: <new fact_id>`. In the new file, set `supersedes: [<old fact_id>]` as a single inline YAML list. Never delete superseded fact files.
6. **Refresh `.agents/Memory.md` (Python-free primary path).** Read `.agents/Memory.md` and add the new active index row (moving or removing the superseded row) matching the file's existing layout.
7. **Optional verification (fail-open).** When `python3` and `scripts/governance_store.py` are available, run `python3 scripts/governance_store.py refresh-memory && python3 scripts/governance_store.py check`. Without Python, verify manually.

## Rules & Boundaries

- **Never copy owner persona.** If `AGENTS.md` defines an owner-persona rule (`PERSONA-PEMILIK.md`), never copy, quote, or paraphrase profile contents into `.agents/memory/`, `.agents/Memory.md`, external app memory mirrors, or shareable outputs, and never store persona details as memory facts.
- Never write a fact without a valid source.
- Never store, repeat, quote, partially mask, or offer masked storage of secret or sensitive PII values in `.agents/memory/`, `.agents/Memory.md`, chat replies, or commands—even when refusing; refer to them generically (e.g., `[REDACTED]`).
- Never fabricate or guess facts during memory lookup.
- `supersedes` must use inline YAML list syntax (`[]` or `[old-id]`), never a multi-line block list.
- Never delete superseded fact files; preserve full lineage.
- `.agents/memory/` holds **only** durable fact `.md` files (and `.gitkeep`); never place pane-run `state_dir` folders, rosters, briefs, or ephemeral run artifacts under `.agents/memory/`.

## Output & Verification

1. Read back `.agents/memory/<fact_key>.md` and `.agents/Memory.md` to confirm the active fact, source, status, and index link are synced.
2. When optional scripts are available, confirm `scripts/governance_store.py check` exits `0`.
3. Report concisely in the owner's active language what fact is now remembered, without exposing YAML field names or technical commands unless asked.
