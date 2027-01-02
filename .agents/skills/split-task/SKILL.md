---
name: split-task
description: >-
  Split a compound request into small ordered tasks the owner can check off, saving to work/TODO.txt only when asked. Use when the owner says "pecah jadi langkah", "urai tugas ini", "apa saja yang harus dikerjakan", or "bikin daftar tugas".
---

# split-task

## Purpose

Break a compound owner request containing multiple tasks into a small, ordered checklist the owner can track step by step. Surfaces execution order, dependencies, and missing-information blockers before work begins, 100% Python-free.

## Procedure

1. **Extract every request.** Read the owner's message completely and list every distinct task, including items nested mid-sentence. Never drop requested items and never invent unrequested tasks.
2. **Phrase each step as an observable outcome.** Start every item with an action verb and name the tangible result (e.g., `Write meeting summary note`, not `Handle meeting`).
3. **Order by dependency.** Place prerequisite steps first, then follow owner-stated priorities.
4. **Flag missing-information blockers.** If a step cannot start due to missing data, append a plain note: `(waiting on: <missing info>)`.
5. **Display a numbered list.** Present the list in the owner's active language without internal jargon, tool names, or internal paths unless the owner mentioned them first:
   ```markdown
   1. <verb> <concrete outcome>
   2. <verb> <concrete outcome> (waiting on: <missing info>)
   ```
   Close declaratively naming the first proposed step.
6. **Track approved execution.** Reuse an existing `### Adaptive TODO` instead of starting a second list. For a shorter standalone list use the same progress format without adding a contract companion. The executor follows `brave`: show `Progress: D/N done` and all steps in chat in a new full snapshot at start, each verified completion plus next start, block, resume, correction, approved revision and final summary. Use `[ ]` pending, `[-]` active (at most one), `[x]` verified and `[!]` blocked with the reason. Count only verified rows against the approved total. Before advancing, publish the transition and sync the same built-in checklist/todo tool mirror if available. Without one, continue silently in chat; on failure reconcile from chat at the next transition. Show a proposed list and one-line reason for additions, removals or material reordering. Hold the approved list and mirror unchanged until explicit owner approval. Include a revised `## Goal Contract` if scope or completion criteria change.
7. **Save to `work/TODO.txt` only when asked.** Append a new block at the very bottom of `work/TODO.txt` (never insert above or inside older entries):
   ```text
   [ ] Owner task — YYYY-MM-DD — <short topic>:
       [ ] <step 1>
       [ ] <step 2>
   ```
   In this block alone keep unfinished steps `[ ]` and verified steps `[X]`. Reopen invalidated entries as `[ ]`. Never save transient markers.

## Rules & Boundaries

- Skip this skill when the owner's request is already a single clear action.
- Never write or edit `work/TODO.txt` until the owner explicitly asks to save it.
- Never edit, reorder, or flip checkboxes belonging to other task blocks in `work/TODO.txt`.
- Obtain explicit owner approval before executing any material mid-run addition, removal, or reorder of steps, and never invoke a host checklist/todo tool before approval.
- Pure plain-text editing only; zero Python or third-party app dependencies.

## Output & Verification

1. Every request from the owner's message appears exactly once in the numbered list, ordered by dependency and starting with a verb.
2. If saved to `work/TODO.txt`, read back the file to confirm older entries are untouched and the new block sits at the bottom.
3. Deliver the task list in the owner's active language and state declaratively which step comes first. During execution verify each full snapshot against the approved list and any saved block.
