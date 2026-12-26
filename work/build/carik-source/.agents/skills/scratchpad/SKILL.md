---
name: scratchpad
description: >-
  Maintain a live discussion scratchpad in .agents/sessions/YYYY-MM-DD--{topic}-scratchpad.md triggered semantically or on owner request, without context-window scripts or Python. Use when the owner says "catat di scratchpad", "buat scratchpad", "simpan obrolan ini", or "perbarui scratchpad".
---

# scratchpad

## Purpose

Maintain an open plain-text live discussion scratchpad during extended exploration, brainstorming, or concept framing so key decisions and direction shifts are never lost as conversations grow. Runs 100% Python-free with zero context-window scripts across all GUI and CLI apps.

## Procedure

1. **Recognize when to open or update a scratchpad:**
   - **Proactive (semantic):** once an exploratory conversation reaches $\ge 3$ substantive turns, produces $\ge 2$ interrelated decisions or revisions, or spans multiple files, notify the owner briefly and recommend logging to `.agents/sessions/`.
   - **Direct request:** run immediately whenever the owner asks to save the discussion to a scratchpad.
2. **Choose a non-destructive filename.** Use `.agents/sessions/YYYY-MM-DD--<topic-slug>-scratchpad.md` (create `.agents/sessions/` if missing). Update the existing file if the same date and topic already exist; never overwrite scratchpads from another date or topic.
3. **Structure the file into three fixed sections.** Start with YAML frontmatter (`title`, `date`, `updated`, `type: session-scratchpad`, `status: draft`, `tags`) maintained automatically by the agent, omitting any secret values as `[REDACTED]` without quoting their characters, followed by:
   - `## 1. Consolidated Summary` — the most up-to-date synthesis of the concept, plan, or working agreement.
   - `## 2. Discussion Turn Log` — chronological per-turn record of proposals, corrections, rationale, and owner decisions.
   - `## 3. Open Points and Next Steps` — unresolved questions and concrete next actions (e.g., drafts ready to move into `work/concept/`, `work/drafts/`, `work/canon/`, or `notes/`).
4. **Preserve separation across memory layers.** Use scratchpads exclusively as working boards for active discussions; never mix them with `notes/meeting-minutes/` (`notulen`), `.agents/Memory.md` (`remember`), `.agents/Context.md` (`session-log`), or `handoff/` (session transition packages).
5. **Read back before reporting.** Verify `.agents/sessions/YYYY-MM-DD--<topic-slug>-scratchpad.md` directly and report its path declaratively.

## Rules & Boundaries

- Never depend on context-window detection scripts, Python, external global directories, or Obsidian as runtime prerequisites.
- Never store, repeat, quote, or partially mask secret values (credentials, API tokens, passwords, PINs, keys, national ID numbers) in `.agents/sessions/`, chat replies, or commands (including grep/verification checks)—even when refusing to record them; mark omitted secrets with `[REDACTED]` without quoting any character of the value.
- Never delete or overwrite scratchpads from previous dates or topics.
- Before promoting content from a scratchpad into `work/concept/`, `work/drafts/`, `work/canon/`, `notes/`, `AGENTS.md`, `CREATIVE-LAW.md`, or `.agents/Memory.md`, present a concise summary of purpose and key points for owner approval first.

## Output & Verification

1. `.agents/sessions/YYYY-MM-DD--<topic-slug>-scratchpad.md` exists with valid YAML frontmatter and all three standard sections (`Consolidated Summary`, `Discussion Turn Log`, `Open Points and Next Steps`).
2. Readback confirms no truncation and zero leaked secrets (verify by reading the file directly; never grep for literal secret values).
3. Report the file path and key recorded updates concisely in the owner's active language with a declarative closer.
