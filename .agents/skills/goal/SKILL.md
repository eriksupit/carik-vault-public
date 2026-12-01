---
name: goal
description: >-
  Drive a task across repeated passes until the verbatim Completion condition from define-goal holds, classifying each gap as self-closable or owner-only before iterating or escalating. Use when the owner says "/goal", "kerjakan sampai beres", "jangan berhenti sampai", or "ulang sampai tuntas".
---

# goal

## Purpose

Drive iterative execution until the verbatim `Completion condition` set by `define-goal` genuinely holds. This skill governs iteration mechanics only: the >95% evidence gate belongs to `confidence`, anti-shortcut tenacity belongs to `brave`, and final delivery rules belong to `anti-sycophancy`.

## Procedure

1. **Lock `Completion condition` verbatim.** Take the done condition directly from `define-goal` (or lock it into a directly testable true/false statement before pass 1 if invoked standalone). Never relax it mid-loop.
2. **Execute one real pass.** Produce the artifact, edits, measurements, or verifiable evidence. Treat pass output as a **candidate**, never as final.
3. **Evaluate the candidate clause by clause.** Compare the candidate strictly against every element of `Completion condition`.
   - Every condition holds → proceed to step 6.
   - Any element is unmet → name the exact missing element and proceed to step 4.
4. **Classify every remaining gap:**
   - **Class 1 — Self-closable now:** solvable by reading files, running commands, or fixing artifacts. Execute the highest-leverage fix, update the candidate, and return to step 3.
   - **Class 2 — Waiting on external state:** deciding facts depend on an external process finishing. Never spin empty reasoning; wait with explicit bounds or log pending status in `.agents/Context.md` and close the pass declaratively.
   - **Class 3 — Owner-only:** requires preferences, authorization, or data only the owner holds. Proceed to step 7.
5. **Iterate until complete.** Run the next pass on Class 1 gaps. Every pass must add fresh verifiable evidence; if a pass adds zero new evidence, reclassify the gap as Class 2 or Class 3.
6. **Close when fully satisfied.** Deliver the final report per `anti-sycophancy`: state concisely which conditions hold and cite direct verification evidence, closing declaratively.
7. **Structured escalation (Class 3 gaps only).** When remaining gaps are strictly owner-only, report four items: (a) best current candidate, (b) exact blocking gap, (c) smallest input or approval needed, and (d) one provisional recommendation ready to execute once unblocked.

## Rules & Boundaries

- Never invent or weaken the `Completion condition` supplied by `define-goal`.
- Never stop mid-loop citing "good enough" or "taking too long", and never hide gaps behind hedging words.
- Partial completion is not completion; one failing clause requires another pass.
- Never pause to ask the owner when a gap is still Class 1 and closable by reading files or running checks.

## Output & Verification

1. Every clause in `Completion condition` has direct verification evidence proving it holds (or is formally escalated as Class 3).
2. Every pass added fresh evidence with zero empty spins or symptom patches.
3. Closing statement is declarative and cites direct completion evidence.
