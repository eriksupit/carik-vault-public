---
name: define-goal
description: >-
  Define and post a checkable ## Goal Contract in chat before any non-trivial work, using five literal English labels compatible with goal-contract-gate.py; defines only, never executes. Use when the owner says "tentukan goal", "apa goal-nya", "tulis goal dulu", or "/define-goal".
---

# define-goal

## Purpose

Convert any non-trivial request into one concise, verifiable **Goal Contract** posted visibly in chat before the first mutating action. This skill defines and publishes the contract only; execution is handled by `goal` or the receiving workflow.

## Procedure

1. **Check whether a contract is needed.** Skip for trivial single-step tasks with an obvious result (reading one file, quick factual lookup, explicit one-line edit). Run whenever the task is multi-step, creates or modifies artifacts, uses vague quality words ("good", "clean", "complete"), is ambiguous, or will be handed to `goal` or a subagent.
2. **Restate the objective accurately.** Capture what the owner actually asked for in one sentence without expanding or narrowing scope.
3. **Turn quality words into observable done conditions.** Replace subjective judgment with directly checkable facts (file exists, test command exits 0, every claim cites evidence). Two independent observers must agree on whether the condition holds.
4. **Name the evaluator and out-of-scope boundary.** For session contracts enforced by `goal-contract-gate.py`, `Evaluator` must be a **single-line runnable command** (for example, `pytest`, `python3 -B -m unittest ...`, or `npm test -- ...`; passing command syntax is structural validation, never proof the command ran — runtime claims still require same-turn `E3` output per `confidence`). Tier 1 `pane-management` brief evaluator kinds (`owner`, `non-author-brain`) are brief-level metadata only; the session contract file's `Evaluator` still requires a runnable command. Name at least one explicit exclusion to prevent scope drift and cross-check against `SCOPE.md` when present.
   - **Bounded reviewer conditions:** whenever completion requires a formal review verdict (declared via frontmatter `review_gate: true` or a `REVIEW_VERDICT:` marker in `Completion condition`), frontmatter must also declare `max_review_rounds` (integer `>= 1`) and `review_contract` pointing to an existing regular file inside the vault (no `..` traversal or symlinks).
5. **Close factual gaps before posting.** Read relevant project files first.
   **Decide `Ultimate goal` yourself; never leave it open or write a placeholder.** Check in order: (a) the owner's words in this session; (b) the latest handoff's `Ultimate Goal`, `SCOPE.md`, `.agents/Context.md`, or README/PRD, skipping any value that is only a placeholder; (c) otherwise infer the objective one level above `Objective` (why this task is worth doing) and mark it `(inferred from <source>; correct me if wrong)`. It must sit above `Objective`, not restate it.
6. **Post the `## Goal Contract` block verbatim in chat** before the first mutating action:
   ```markdown
   ## Goal Contract

   - **Objective:** <one-sentence objective>
   - **Completion condition:** <directly verifiable true/false statement>
   - **Evaluator:** <command, file inspection, or deterministic check>
   - **Out of scope:** <explicit exclusions>
   - **Ultimate goal:** <larger objective, always decided by the agent per step 5>
   ```
7. **Record the approved contract on disk.** After the owner approves the posted contract in chat, the main agent writes it to `.agents/sessions/contracts/<session_id>.md`. `goal-contract-gate.py` reads this file, never the chat, and denies gated writes when it is missing, malformed, unapproved, for another session, lacks a runnable `Evaluator`, lacks bounded reviewer metadata when triggered, or when the target is outside `write_scope`. A delegated brain never writes this file. The session id is `$CLAUDE_CODE_SESSION_ID` in Claude Code; in other runtimes the gate's first deny message names the exact expected path. Format: YAML frontmatter `session_id`, `revision` (integer >= 1; monotonic, never decreases), `status: approved`, optional `review_gate: true` + `max_review_rounds` + `review_contract` (required when a review verdict gates completion), `owner_approval` (required for every `revision > 1` with a non-placeholder owner confirmation string, and must change to a fresh string whenever `write_scope` widens), and a non-empty `write_scope` list of vault-relative paths (an entry ending in `/` grants everything under that directory; any other entry grants exactly that file), then the same `## Goal Contract` block:
   ```markdown
   ---
   session_id: <session_id>
   revision: 1
   status: approved
   write_scope:
     - scripts/
     - AGENTS.md
   ---

   ## Goal Contract

   - **Objective:** ...
   - **Completion condition:** ...
   - **Evaluator:** python3 -B -m unittest discover -s .agents/hooks -p 'test_goal_contract_gate.py'
   - **Out of scope:** ...
   - **Ultimate goal:** ...
   ```
8. **Hand off to execution.** Pass `Completion condition` verbatim to `goal` or the receiving subagent. Worked examples live in `references/examples.md`.
9. **Revise openly if direction shifts.** If the owner changes goals or widens `write_scope` mid-task, post an updated `## Goal Contract` stating the reason for the change; after the owner approves it, amend the existing contract file using a native file tool (`Write`, `Edit`, or `MultiEdit`, never `Bash` or `append`) raising `revision` by 1 and recording a fresh non-placeholder `owner_approval` string. Honest authority bound: in Solo/IDE sessions `owner_approval` is a structural accountability check rather than cryptographic proof of owner consent (out-of-sandbox enforcement belongs to Tier 1 Reference Monitor + `sandbox-exec`), and hookless GUIs enforce these contract rules as text only.

## Rules & Boundaries

- Header must be literally `## Goal Contract` — **never** use `## Goal`, which belongs to `handoff` and is parsed by `bootstrap`.
- All five labels must remain literal English (`Objective`, `Completion condition`, `Evaluator`, `Out of scope`, `Ultimate goal`) for 100% compatibility with `.agents/hooks/goal-contract-gate.py`; write their values in the active conversation language.
- Keep the block concise (~10 lines max); never turn it into a long work plan.
- This skill **defines only** and never executes mutations; its one write is the approved contract record from step 7, made by the main agent after owner approval.
- Never weaken `Completion condition` when forwarding it to `goal`.

## Output & Verification

1. The `## Goal Contract` block is posted visibly in chat before the first write/edit command runs.
2. All five literal English labels are present, `## Goal` is not used, and `Completion condition` is objectively testable.
   `Ultimate goal` holds a real objective above `Objective`, never a placeholder.
3. Zero mutating work ran before posting the contract, and scope aligns with `SCOPE.md`.
4. After approval, `.agents/sessions/contracts/<session_id>.md` holds the approved contract with `status: approved`, the current `revision`, and a `write_scope` covering every gated file the work will touch.
