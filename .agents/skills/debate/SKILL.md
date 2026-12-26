---
name: debate
description: >-
  Convene an adversarial multi-perspective forum with a mandatory red-team seat after two repeated mistakes, an owner complaint, or a high-trade-off decision, closing on one verdict via recommend. Use when the owner says "forum debat", "audit multi-perspektif", "red-team ini", or "cari jalan keluar strategis".
---

# debate

## Purpose

Convene a structured multi-perspective dialectical forum to stress-test architectural, strategic, design, or high-stakes claims before committing. Mandatory after **two repeated mistakes on the same issue**, upon an **owner complaint about the current approach**, or whenever a decision carries real cross-disciplinary trade-offs so the verdict emerges from evidence collision rather than first intuition.

## Procedure

1. **Frame the question and hard constraints (Moderator).** State the problem, the decision required, and non-negotiable constraints in one sentence. Resolve any ambiguity first via `clarify`.
2. **Assemble the panel plus one mandatory Red-Team seat.** Select 3–5 concrete relevant disciplines (e.g., security engineer, data architect, UX designer) including at least one perspective structurally inclined to challenge the easiest answer. Always add **one mandatory Devil's Advocate / Red-Team seat** that backs no option and exists solely to break other panelists' claims.
3. **Round 1 — Independent initial positions.** Have each discipline panelist (via parallel subagents in English when available, or strict isolated single-agent passes) produce: (a) one chosen position, (b) concrete evidence (`file:line`, data, precedent), and (c) the strongest objection to their own position plus their answer to it. The Red-Team seat stays silent in Round 1.
4. **Round 2 — Cross-rebuttal and Red-Team attack.** Share all Round 1 positions with every discipline panelist for cross-examination. Simultaneously run the Red-Team seat to attack every position across four points: factual attack, hidden-assumption attack, blind spots, and verdict (`DEMOLISHED`, `WOUNDED` with fix conditions, or `SURVIVES`). Cap at two rebuttal rounds.
5. **Break deadlocks (if positions remain locked).** Never end with "experts disagree". Extract one non-negotiable requirement from each side, synthesize a third path satisfying both (or name the weakest sacrificed requirement with rationale), and evaluate its blast radius before adopting.
6. **Synthesize and issue one verdict via `recommend`.** Answer every Red-Team attack first (conceding or rebutting with primary evidence). Weigh arguments by evidence strength, never headcount. Route the synthesis through `recommend` (`confidence` full-comparison `E3` verification + `brave` + `anti-sycophancy`) to deliver **one best recommendation** with a declarative closer.

## Rules & Boundaries

- Skip for simple factual lookups answerable by reading a single file.
- The Moderator never argues as a panelist; its job is framing, weighing evidence, and synthesizing.
- The Red-Team seat is mandatory without exception across all harnesses; a forum lacking Red-Team attacks and explicit responses is invalid.
- If all panelists agree immediately in Round 1, the panel is too narrow — swap one seat for a challenger before proceeding.
- Never dump raw panelist transcripts onto the owner; deliver the synthesis, core conflicts, deciding evidence, and one final verdict.

## Output & Verification

1. All discipline seats and the mandatory Red-Team seat participated, and every Red-Team attack has an explicit evidence-backed response.
2. Zero deadlocks handed back to the owner and zero unguided option menus.
3. Final verdict is delivered via `recommend` with upside, risk, rationale, and a declarative closer.
