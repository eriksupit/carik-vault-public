---
name: notulen
description: >-
  Turn a meeting or discussion into structured minutes that separate final decisions from pending proposals, saved to notes/meeting-minutes/YYYY-MM-DD--topic.md. Use when the owner says "catat rapat", "buat notulen", "rangkum diskusi tadi", or "simpan hasil meeting".
---

# notulen

## Purpose

Turn meeting notes, transcripts, or discussion records into structured minutes that strictly separate final decisions, unresolved proposals, and follow-up actions. Uses pure Markdown editing with zero Python or external software dependency.

## Procedure

1. **Collect source input.** Use only conversation text, pasted transcripts, or owner-provided notes. If input is empty or too sparse to identify topics and points, do not write a file; ask directly for the meeting topic and discussion points.
2. **Record context and key arguments.** Write **Problem & context** (meeting background) and **Key arguments** (main positions with speaker attribution). Never declare a "winner" unless the source explicitly states one.
3. **Partition outcomes into three strict categories.** Place every outcome into exactly one bucket:
   - **Decisions:** explicitly approved by the authorized party; record who approved or a brief approval quote.
   - **Pending proposals:** discussed but not yet approved or only conditionally approved. Any ambiguous point belongs here, never under Decisions.
   - **Follow-up actions:** concrete tasks stated in the source, with owner and deadline (`unassigned` / `TBD` if omitted). Never promote a conditional proposal's prerequisite into a task unless stated as one—keep it only under Pending Proposals (`reason undecided`).
4. **Write the minutes file.** Save to `notes/meeting-minutes/YYYY-MM-DD--<topic-slug>.md` (create the folder if missing). Append `-2`, `-3` if the filename already exists rather than overwriting older minutes. Follow this template:
   ```markdown
   ---
   title: Minutes — <topic>
   date: YYYY-MM-DD
   updated: YYYY-MM-DD
   type: meeting-minutes
   status: active
   tags:
     - notulen
   ---

   # Minutes — <topic>

   - Date: YYYY-MM-DD
   - Participants: <names, or "not specified">
   - Source: <conversation / transcript / owner notes>

   ## Problem & Context
   - <meeting background>

   ## Key Arguments
   - <main position> — raised by <name>

   ## Decisions
   - <final decision> — approved by <name>

   ## Pending Proposals
   - <proposal> — reason undecided: <reason>

   ## Follow-Up Actions
   - [ ] <task> — owner: <name>, due: <date>
   ```
   Keep empty sections with `- None.` rather than deleting headings.
5. **Read back the file** before reporting to the owner.

## Rules & Boundaries

- Never invent participant names, numbers, decisions, deadlines, or follow-up tasks (including from a proposal's prerequisite).
- Never place doubtful or tentative points under **Decisions**.
- Never overwrite existing minutes in `notes/meeting-minutes/`.
- Never leak machine jargon (confidence percentages, model names, tool names) into meeting minutes or owner summaries.

## Output & Verification

1. `notes/meeting-minutes/YYYY-MM-DD--<topic-slug>.md` exists with complete frontmatter and all five body sections (`Problem & Context`, `Key Arguments`, `Decisions`, `Pending Proposals`, `Follow-Up Actions`).
2. Every claim in the minutes matches the source with zero fabricated additions.
3. Report declaratively in the owner's active language: file path and counts of recorded decisions, pending proposals, and follow-up actions.
