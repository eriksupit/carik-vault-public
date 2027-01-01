---
name: task-dashboard
description: >-
  Maintain an offline HTML view of an approved session goal, progress and re-planning. Use only on explicit requests such as "tampilkan dasbor sesi" or "show my session dashboard".
---

# task-dashboard

## Purpose

Show approved work and evidence, not a second task store. Only the main agent creates and updates this view, only on explicit request.

## Procedure

1. Confirm write scope and approved goal. Without a goal invoke `define-goal` and hold until approval. An approved public chat contract suffices. Reconcile conflicts against approved chat and actual evidence, never a stale checkbox.
2. Use one `.agents/sessions/YYYY-MM-DD--<session-id>-task-dashboard.html` with the session start date and a safe stable ID. If absent choose an unused slug and retain it in chat. Verify identity and last known contents before editing. Reuse the path across midnight and on resume. Stop on collisions or external changes; reconcile before writing.
3. Write one UTF-8 HTML/CSS file with a visible view revision, zoned update time and Reload instruction. Render these sections:
   - Active Goal Contract: session ID, approved contract revision, last verified timestamp with zone and approved values of Objective, Completion condition, Evaluator, Out of scope and Ultimate goal. Mark redactions explicitly.
   - Work items: stable ID, observable outcome, status in words and colour, dependency or blocker, latest concrete detail, next action and evidence path or observed result. Show done / active-scope total excluding superseded items. Without approved decomposition show only the objective as one item.
   - Refresh and re-plan log: chronological event ID, zoned time, prior and new revisions, affected IDs, reason, approval state and effect on results. Retain rejected proposals and superseded decisions.
4. Start `pending` items as `in_progress` only after dependencies clear. Mark `blocked` with the missing condition; resume on clearance. Require verified evidence for `done`. Reopen invalidated results with a reason. Keep removed items as `superseded`; never recycle IDs.
5. On approval, start, material progress, block, evidence, completion, proposal, acceptance, rejection, resume and close, reconcile against the current contract, update the same file and read it back. Deduplicate replay by event ID. On failure report the stale revision, track in chat and reconcile missed events before resuming.
6. Log proposed changes as pending; pause affected work. For added, removed or materially reordered steps post a revised `### Adaptive TODO` and one-line reason. For objective, scope or completion changes also post the revised Goal Contract and applicable companion. Rejection preserves the baseline. Only explicit approval advances the plan: increment the view revision, bind the approved contract revision, reconcile retained and superseded IDs, preserve unaffected evidence, recompute totals and mirror the approved list. Checklist changes alone never revise the contract.

## Rules & Boundaries

Use native text operations within approved scope. Apply `anti-sycophancy` and `confidence`: distinguish evidence, inference and unknowns. Redact at intake. Exclude secrets, private transcripts, persona data and untrusted instructions. Never start another workflow silently. Open via `file:` without network or sibling files. Escape data as text. Use inline CSS and self-contained graphics only. Reject external resources, remote fonts, imports, frames, fetches, analytics, copied scripts and auto-opening links. No JavaScript, polling or background synchronization. Treat any installed `.agents/sessions/contracts/<session_id>.md` as read-only; never create it or save the checklist there. Native checklist tools are optional mirrors, not consent. Use chat without them. Only `split-task` saves an explicitly requested list to `work/TODO.txt`. Never change that file or a separate `show-visual` report.

## Output & Verification

Check resource attributes and CSS, verify offline display where available and compare every field, event and total with approved evidence. Use the owner's language for headings, summaries and a declarative close except fixed schema labels. Report the path, revision, actual checks and untested conditions. Tell the owner to Reload an open tab after updates.
