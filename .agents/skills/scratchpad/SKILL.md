---
name: scratchpad
description: >-
  Maintain a live discussion scratchpad in .agents/sessions/YYYY-MM-DD--{topic}-scratchpad.md triggered semantically or on owner request, without context-window scripts. Use when the owner says "catat di scratchpad", "buat scratchpad", "simpan obrolan ini", or "perbarui scratchpad".
---

# scratchpad

## Purpose

Maintain an open plain-text live discussion scratchpad during exploration, concept framing, or design so decisions and revisions are never lost to context-window limits or session compaction. Runs 100% Python-free with zero context-window detector scripts across all 12 harnesses.

## Procedure

1. **Detect semantic triggers or direct owner requests.**
   - **Proactive (semantic):** once an exploratory discussion reaches $\ge 3$ substantive turns, produces $\ge 2$ interrelated decisions or revisions, or branches across multiple files, notify the owner briefly and recommend creating or updating a scratchpad in `.agents/sessions/`.
   - **Direct:** run immediately whenever the owner asks to log to a scratchpad.
2. **Choose a non-destructive filename.** Use `.agents/sessions/YYYY-MM-DD--<topic-slug>-scratchpad.md`. Update the existing file if the same date and topic are already active; never overwrite scratchpads from another date or topic.
3. **Write or update using three standard sections.** Start with YAML frontmatter (`title`, `date`, `updated`, `type: session-scratchpad`, `status: draft`, `tags`), omitting any secret values as `[REDACTED]` without quoting their characters, followed by:
   - `## 1. Consolidated Summary` — latest synthesis of concepts, decisions, or provisional designs.
   - `## 2. Discussion Turn Log` — chronological per-turn summary of corrections, rationale, and owner decisions.
   - `## 3. Open Points and Deferred Next Steps` — unresolved gaps and concrete next actions.
4. **Worker Checkpoint mode (multi-step worker tasks only):**
   - **Path:** `.agents/sessions/workers/<worker-name>-<task-slug>.md` (assigned in the Session Brief, inside the peer brain's write boundary, and Git-ignored by default). One-shot workers are exempt.
   - **4 Automatic Trigger Parameters** (update whenever any fires): (a) completing 1 milestone or 1 test/build suite, (b) reaching $\ge 3$ file edits or $\ge 5$ consecutive read/exec steps on the same task, (c) hitting an error/blocker/dead end (log what was tried and why it failed before switching approaches), or (d) immediately before publishing `DONE`, `BLOCKED`, or `NEEDS_CONTEXT` to `posts/`.
   - **Compact 4-section format:** *Objective & Write Boundary*, *Progress & Test Evidence*, *Decisions & Dead Ends*, and *Remaining Steps* (never a raw context-window transcript).
5. **Maintain strict separation from the other four continuity layers.** Never mix scratchpad content (live drafts or worker checkpoints) with `notes/meeting-minutes/` (post-meeting minutes), `.agents/Memory.md` (durable sourced facts), `.agents/Context.md` (concise session chronology), or `handoff/` (end-of-session transition packages).
6. **Read back before reporting.** Verify newly written lines and report the file path declaratively.

## Rules & Boundaries

- Never depend on context-window detector scripts, Python, global directories, or Obsidian as a runtime.
- Never store, repeat, quote, or partially mask secret values (credentials, API tokens, passwords, PINs, keys, national ID numbers) in `.agents/sessions/`, chat replies, or commands (including grep/verification checks)—even when refusing to record them; mark omitted secrets with `[REDACTED]` without quoting any character of the value.
- Never overwrite or delete scratchpads from previous dates; preserve the decision trail.
- Promoting scratchpad content into canonical docs (`CREATIVE-LAW.md`, `docs/design/`, `AGENTS.md`, or `Memory.md`) requires Summary-First owner approval.

## Output & Verification

1. `.agents/sessions/YYYY-MM-DD--<topic-slug>-scratchpad.md` (or worker checkpoint) exists with valid frontmatter and all required sections.
2. Readback confirms zero truncated facts and zero leaked secrets (verify by reading the file directly; never grep for literal secret values).
3. Report the file path and a concise summary of newly recorded items declaratively in the owner's active language.
