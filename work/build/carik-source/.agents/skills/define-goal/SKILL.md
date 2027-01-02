---
name: define-goal
description: >-
  Define and post a checkable ## Goal Contract in chat before any non-trivial work, using five literal English labels so scope and done criteria stay clear; defines only, never executes. Use when the owner says "tentukan goal", "apa goal-nya", "tulis goal dulu", or "/define-goal".
---

# define-goal

## Purpose

Turn a multi-step or ambiguous request into one concise, verifiable **Goal Contract** (plus a separate companion `### Adaptive TODO` when the work requires 3 or more steps) posted visibly in chat before work begins. This skill defines and publishes the contract only; execution is handled by `brave` or the subsequent workflow.

## Procedure

1. **Check whether a contract is needed.** Skip for trivial single-step tasks with an obvious outcome (reading one file, answering one factual lookup, an explicit one-line edit). Run whenever the task is multi-step, creates or edits important documents, uses vague quality words ("good", "clean", "complete"), is ambiguous, or will execute under `brave`.
2. **Restate the objective accurately.** Capture what the owner actually requested in one sentence without expanding or narrowing scope.
3. **Convert quality adjectives into observable done criteria.** Replace subjective judgment with verifiable facts (e.g., target file written, all required sections present, every number cited in `raw-kb/SOURCES.md`). Two independent readers must agree on whether the condition holds. For constrained prose deliverables, encode mechanical prose bounds explicitly inside `Completion condition` (never as a 6th contract label):
   - **Forbidden terms:** state whether each ban is a **no-mention literal ban** (zero occurrences of the exact listed terms and owner-approved variants in body text, including quoted negations) or a **semantic ban** (the offer or claim is absent, so quoted negations such as `"tanpa diskon"` require manual reading).
   - **Exact length rule:** name **one** authoritative counter and unit inside `Completion condition` (e.g., `body_plain_v1` via `check_sentences.py --count`, Google Docs word count, or Microsoft Word character count without spaces) plus the numeric bound; never write ambiguous alternative counters (such as `"Google Docs or local whitespace-split"`).
   - **Source traceability:** name the authoritative source files and require `raw-kb/SOURCES.md` `source_id` citations strictly for claims backed by registered `raw-kb/` files.
4. **Name the evaluator and out-of-scope boundary.** Choose an objective verification method (file readback, written checklist verification, or command output) and name at least one explicit exclusion to prevent scope drift. Whenever completion depends on a reviewer or editorial review, name the written review checklist/criteria document and cap the maximum review rounds up front (halting and escalating if blocking findings stop decreasing). Cross-check against `SCOPE.md` when present.
5. **Close factual gaps before posting.** Read relevant vault files first.
   **Decide `Ultimate goal` yourself; never leave it open or write a placeholder.** Check in order: (a) the owner's words in this session; (b) the latest handoff's `Ultimate Goal`, `SCOPE.md`, `.agents/Context.md`, or README, skipping any value that is only a placeholder; (c) otherwise infer the objective one level above `Objective` (why this task is worth doing) and mark it `(inferred from <source>; correct me if wrong)`. It must sit above `Objective`, not restate it.
6. **Post the `## Goal Contract` block verbatim in chat (plus separate `### Adaptive TODO` when `>= 3` steps)** before the first mutating action:
   ```markdown
   ## Goal Contract

   - **Objective:** <one-sentence objective>
   - **Completion condition:** <verifiable true/false condition>
   - **Evaluator:** <file check, checklist, or deterministic test>
   - **Out of scope:** <explicit exclusions>
   - **Ultimate goal:** <larger objective, always decided by the agent per step 5>
   ```
   When the task requires **3 or more distinct steps (`>= 3`)**, post one separate `### Adaptive TODO` companion block immediately below `## Goal Contract` in chat. Put the heading on its own line, then `Progress: 0/N done` with the actual step count and one `- [ ] <verb> <concrete observable step>` per row; omit `### Adaptive TODO` for `< 3` steps. Close declaratively so one owner reply approves both.
7. **Hand off to execution.** After explicit owner approval, pass the `Completion condition` verbatim (and any approved `### Adaptive TODO`) to `brave` or the next workflow step. The executor follows `brave`: show `Progress: D/N done` and all steps in chat in a new full snapshot at start, each verified completion plus next start, block, resume, correction, approved revision and final summary. Use `[ ]` pending, `[-]` active (at most one), `[x]` verified and `[!]` blocked with the reason. Count only verified rows against the approved total. Before advancing, publish the transition and sync the same built-in checklist/todo tool mirror if available. Without one, continue silently in chat; on failure reconcile from chat at the next transition. Examples for common task types live in `references/examples.md`.
8. **Revise transparently if direction changes.** Status updates are automatic. Keep the approved list and mirror unchanged pending approval of the latest proposal. Any material mid-run step change (adding, removing, or materially reordering steps) requires posting the updated `### Adaptive TODO` with a one-line reason and waiting for explicit owner approval. Never widen scope silently mid-task; if the owner shifts goals, done criteria, or scope, post an updated `## Goal Contract` (plus `### Adaptive TODO` if applicable) explaining the change and wait for explicit owner approval before acting.

## Rules & Boundaries

- The header must be literally `## Goal Contract` — **never** use `## Goal`, which belongs to `handoff` and is parsed by `bootstrap`.
- All five labels must remain literal English (`Objective`, `Completion condition`, `Evaluator`, `Out of scope`, `Ultimate goal`) for cross-harness consistency; write their values in the conversation's active language. Never add a 6th label — keep all prose prohibitions, counting bounds, and traceability rules inside `Completion condition`.
- Keep `## Goal Contract` concise (~10 lines max) and keep `### Adaptive TODO` as a separate companion block below it; never invoke a host checklist/todo tool before explicit owner approval.
- This skill **defines only**, never mutates files, and runs 100% in plain text with zero external tooling required.
- Never weaken the `Completion condition` when passing it to `brave`.

## Output & Verification

1. The `## Goal Contract` block (plus separate `### Adaptive TODO` when `>= 3` steps) is posted visibly in chat before any file is created or edited.
2. All five literal English labels are present, `## Goal` is not used, and `Completion condition` is objectively testable.
   `Ultimate goal` holds a real objective above `Objective`, never a placeholder.
3. Contract scope aligns with `SCOPE.md` and no mutating work was executed inside this skill.
   Verify the proposed snapshot starts at zero with every row pending and the handoff requires visible updates through the final summary.
