---
name: goal
description: >-
  Drive a task across repeated passes until the verbatim Completion condition from define-goal holds, classifying each gap as self-closable or owner-only before iterating or escalating. Use when the owner says "/goal", "kerjakan sampai beres", "jangan berhenti sampai", or "ulang sampai tuntas".
---

# goal

## Purpose

Drive iterative execution until the verbatim `Completion condition` set by `define-goal` genuinely holds. This skill governs iteration mechanics only: the `E3`–`E0` evidence rubric (same-turn `E3` command output for execution claims, fresh direct `E3` file readback for document claims) belongs to `confidence`, anti-shortcut tenacity belongs to `brave`, and final delivery rules belong to `anti-sycophancy`.

## Procedure

1. **Lock `Completion condition` verbatim.** Take the done condition directly from `define-goal` (or lock it into a directly testable true/false statement before pass 1 if invoked standalone). Never relax it mid-loop.
2. **Execute one real pass.** Produce the artifact, edits, measurements, or verifiable evidence. Treat pass output as a **candidate**, never as final.
3. **Evaluate the candidate clause by clause.** Compare the candidate strictly against every element of `Completion condition`.
   - Every condition holds → proceed to step 6.
   - Any element is unmet → name the exact missing element and proceed to step 4.
4. **Classify every remaining gap:**
   - **Class 1 — Self-closable now:** solvable by reading files, running authorized checks, or fixing artifacts (`confidence` Case 3: run the sharpest distinct check or fix). Before writing any fix in a review or rework round (`round N >= 1`), run a one-line **subtraction check** (*"Can deleting or simplifying existing text, rules, or structure close this finding?"*) and prefer deletion/simplification over adding new layers. Update the candidate and return to step 3.
   - **Class 2 — Waiting on external state:** deciding facts depend on an external process finishing or an unavailable external system (`confidence` Case 4 when unobtainable). Never spin empty reasoning or repeat the identical failed check; wait with explicit bounds or log pending status in `.agents/Context.md` and close declaratively.
   - **Class 3 — Owner-only:** requires preferences, authorization, or data only the owner holds (`confidence` Case 4). Stop verifying and proceed to step 7.
5. **Iterate until complete — with strict convergence and workaround stops.** Run the next pass on Class 1 gaps. Every pass must add fresh verifiable evidence; if a pass adds zero new evidence, reclassify the gap as Class 2 or Class 3.
   - **Non-decreasing review-finding stop:** track blocking findings across consecutive review rounds. If blocking findings fail to decrease (`findings(round N) >= findings(round N-1)`) OR cycle 3 completes without convergence, **halt mutations immediately** and escalate to the owner with the non-converging findings, root cause, and one recommendation.
   - **Second-use workaround escalation:** a temporary workaround for a malfunctioning tool, script, or workflow step may be used at most once to confirm behavior or gather diagnostics. Before applying the same workaround a second time, stop immediately, treat the broken tool as a blocker, and escalate to the owner naming the exact tool, observed failure output, and one root-cause fix recommendation.
6. **Close when fully satisfied.** Deliver the final report per `anti-sycophancy`: state concisely which conditions hold and cite direct verification evidence, closing declaratively.
7. **Structured escalation (Class 3 gaps only).** When remaining gaps are strictly owner-only, report four items: (a) best current candidate, (b) exact blocking gap, (c) smallest input or approval needed, and (d) one provisional recommendation ready to execute once unblocked.

## Rules & Boundaries

- Never invent or weaken the `Completion condition` supplied by `define-goal`.
- Never stop mid-loop citing "good enough" or "taking too long", and never hide gaps behind hedging words.
- Partial completion is not completion; one failing clause requires another pass.
- Never pause to ask the owner when a gap is still Class 1 and closable by reading files or running checks.
- Never repeat a tooling workaround a second time or keep patching past non-decreasing review findings (`round N >= round N-1`).

## Output & Verification

1. Every clause in `Completion condition` has direct verification evidence proving it holds (or is formally escalated as Class 3).
2. Every pass added fresh evidence with zero empty spins or symptom patches.
3. Closing statement is declarative and cites direct completion evidence.
