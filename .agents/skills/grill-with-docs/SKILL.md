---
name: grill-with-docs
description: >-
  Conduct a structured tree-based interview to stress-test a plan or design while recording settled decisions to docs/design/ and ADRs. Use when the owner says "grill me", "uji desain", "wawancara desain", or "bedah rencana".
---

# grill-with-docs

## Purpose

Run a structured decision-tree interview (*design tree*) to stress-test ideas, uncover hidden assumptions, and resolve technical ambiguities before implementation starts, while recording settled decisions into `docs/design/` or ADRs cleanly and 100% Python-free.

## Procedure

1. **Map the decision tree and identify the frontier.** Break the design into top-level decisions and their dependent branches. Identify the *frontier* — the set of open questions whose prerequisites are settled and that can be decided in this round.
2. **Present one structured round of questions.** For each question on the frontier, state concisely:
   - Question number and short title (`Q1`, `Q2`, etc.).
   - Context, core tension, and upside/risk of each relevant alternative.
   - **One clear recommendation** backed by primary evidence and adversarial reasoning (`recommend` full-comparison `E3` evidence, never an unguided option menu).
3. **Resolve each round before descending.** Record owner decisions and corrections (log to `scratchpad` once exploration reaches $\ge 3$ turns), then open the next frontier layer based on locked decisions.
4. **Persist settled decisions via Summary-First.** Once decisions stabilize, obtain Summary-First approval and record them in the matching vault docs:
   - Domain glossary, invariants, and out-of-scope boundaries into `docs/design/`.
   - Hard-to-reverse architectural decisions as ADRs in `docs/design/` or `docs/plans/`.
5. **Close the interview once the frontier is empty.** Confirm zero critical architectural ambiguities remain before moving to PRD (`to-prd`) or implementation planning.

## Rules & Boundaries

- Obey `anti-sycophancy` and `recommend`: every question must include one best recommendation with rationale, never an unguided option menu.
- Never write or edit files in `docs/design/` or `docs/plans/` before Summary-First owner approval.
- Never ask the owner for facts verifiable directly from codebase or vault files; inspect primary files first.
- Runs 100% Python-free with zero dependency on global directories or Obsidian as a runtime.

## Output & Verification

1. Every interview round displays numbered questions, context/trade-offs, and one clear recommendation.
2. Final decisions, glossary, ADRs, and out-of-scope boundaries are recorded in `docs/design/` or `docs/plans/` after owner approval and read back for accuracy.
3. Report settled decision counts, updated file paths, and next-stage readiness declaratively.
