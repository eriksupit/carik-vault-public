---
name: define-goal
description: >-
  Define and post a checkable ## Goal Contract in chat before any non-trivial work, using five literal English labels so scope and done criteria stay clear; defines only, never executes. Use when the owner says "tentukan goal", "apa goal-nya", "tulis goal dulu", or "/define-goal".
---

# define-goal

## Purpose

Turn a multi-step or ambiguous request into one concise, verifiable **Goal Contract** posted visibly in chat before work begins. This skill defines and publishes the contract only; execution is handled by `goal` or the subsequent workflow.

## Procedure

1. **Check whether a contract is needed.** Skip for trivial single-step tasks with an obvious outcome (reading one file, answering one factual lookup, an explicit one-line edit). Run whenever the task is multi-step, creates or edits important documents, uses vague quality words ("good", "clean", "complete"), is ambiguous, or will execute under `goal`.
2. **Restate the objective accurately.** Capture what the owner actually requested in one sentence without expanding or narrowing scope.
3. **Convert quality adjectives into observable done criteria.** Replace subjective judgment with verifiable facts (e.g., target file written, all required sections present, every number cited in `raw-kb/SOURCES.md`). Two independent readers must agree on whether the condition holds.
4. **Name the evaluator and out-of-scope boundary.** Choose an objective verification method (file readback, written checklist verification, or command output) and name at least one explicit exclusion to prevent scope drift. Whenever completion depends on a reviewer or editorial review, name the written review checklist/criteria document and cap the maximum review rounds up front (halting and escalating if blocking findings stop decreasing). Cross-check against `SCOPE.md` when present.
5. **Close factual gaps before posting.** Read relevant vault files first.
   **Decide `Ultimate goal` yourself; never leave it open or write a placeholder.** Check in order: (a) the owner's words in this session; (b) the latest handoff's `Ultimate Goal`, `SCOPE.md`, `.agents/Context.md`, or README, skipping any value that is only a placeholder; (c) otherwise infer the objective one level above `Objective` (why this task is worth doing) and mark it `(inferred from <source>; correct me if wrong)`. It must sit above `Objective`, not restate it.
6. **Post the `## Goal Contract` block verbatim in chat** before the first mutating action:
   ```markdown
   ## Goal Contract

   - **Objective:** <one-sentence objective>
   - **Completion condition:** <verifiable true/false condition>
   - **Evaluator:** <file check, checklist, or deterministic test>
   - **Out of scope:** <explicit exclusions>
   - **Ultimate goal:** <larger objective, always decided by the agent per step 5>
   ```
7. **Hand off to execution.** Pass the `Completion condition` verbatim to `goal` or the next workflow step. Examples for common task types live in `references/examples.md`.
8. **Revise transparently if direction changes.** Never widen scope silently mid-task. If the owner shifts goals or approves wider scope, post an updated `## Goal Contract` explaining the change and wait for explicit owner approval before acting on the expanded scope.

## Rules & Boundaries

- The header must be literally `## Goal Contract` — **never** use `## Goal`, which belongs to `handoff` and is parsed by `bootstrap`.
- All five labels must remain literal English (`Objective`, `Completion condition`, `Evaluator`, `Out of scope`, `Ultimate goal`) for cross-harness consistency; write their values in the conversation's active language.
- Keep the block concise (~10 lines max); never turn it into a long to-do list.
- This skill **defines only**, never mutates files, and is 100% Python-free.
- Never weaken the `Completion condition` when passing it to `goal`.

## Output & Verification

1. The `## Goal Contract` block is posted visibly in chat before any file is created or edited.
2. All five literal English labels are present, `## Goal` is not used, and `Completion condition` is objectively testable.
   `Ultimate goal` holds a real objective above `Objective`, never a placeholder.
3. Contract scope aligns with `SCOPE.md` and no mutating work was executed inside this skill.
