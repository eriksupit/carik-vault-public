---
name: carik-guided-goal
description: >-
  Guide non-technical owners through a short one-question-per-turn interview to turn a vague request into a checkable ## Goal Contract without writing any files. Use when the owner says "mulai dari mana", "rumuskan tugas", or "bantu saya merumuskan".
---

# carik-guided-goal

## Purpose

Help owners arriving with a vague request — unsure where to start or how to frame the work — produce exactly one clear, testable `## Goal Contract` block before entering `goal`, without writing any files during the interview.

Use this skill when measurable done criteria or scope boundaries are not yet defined. If the request is already focused but lacks one key fact or has narrow ambiguity, use `clarify`. If the request is clear and ready to lock without an interview, use `define-goal`.

## Procedure

1. **Capture the opening message as data.** Record any facts already provided by the owner for their matching dimensions and never re-ask settled facts. Check explicit owner intent first: if the owner explicitly asks to split multiple tasks or create a new skill, exit immediately without writing files and route to `split-task` or `create-carik-skill`.
2. **Explore five dimensions with one atomic question per turn.** Ask exactly one short, concrete, atomic question targeting a single aspect per turn — never combine two aspects in one question (e.g., never ask writing format and target audience together, or inclusions and exclusions together; split across turns), invoke zero tools, and omit filler praise. Cap the interview at 5–6 turns across everyday work (planning, organizing notes, document analysis, decisions, or writing), stopping early once all dimensions are clear:
   - **Dimension 1 — Core objective:** the concrete outcome the owner wants.
   - **Dimension 2 — Context & audience (when relevant):** who will use the output and what material already exists. For writing tasks, always establish two facts (**specific document type** — vague labels like "article" or "write-up" are insufficient; pin down e.g. practical guide, op-ed, activity report, announcement — and **target audience**); tone is optional unless raised naturally.
   - **Dimension 3 — Scope & boundaries:** focus on one unsettled aspect — mandatory inclusions or explicit exclusions — never both in one question.
   - **Dimension 4 — Observable done condition:** concrete facts marking completion without subjective judgment.
   - **Dimension 5 — Verification method:** how the owner or agent will check the done condition.
3. **Enforce the 6-turn stop rule.** If turn 6 finishes and `Completion condition` or key facts remain untestable, stop immediately. Name the exact missing facts and do **not** publish `## Goal Contract` or start execution.
4. **Publish exactly one `## Goal Contract` block and hold execution.** Once all five dimensions are complete and testable, post one `## Goal Contract` block with the five literal English labels matching `define-goal` (never add a 6th `Stop conditions` label):
   ```markdown
   ## Goal Contract

   - **Objective:** <one-sentence core objective>
   - **Completion condition:** <directly verifiable true/false done condition>
   - **Evaluator:** <verification check or evidence proving completion>
   - **Out of scope:** <explicit exclusions>
   - **Ultimate goal:** <owner's larger goal, or "not yet defined by user">
   ```
   Close the contract block with a declarative hold statement (in the owner's active language, e.g., `"Execution is held until you approve this contract."`).
5. **Lock approval on the final version before routing to `goal`.** If the owner revises the contract, do not treat the revision as approval; post the updated `## Goal Contract` and wait for explicit approval. Once the owner explicitly approves the **latest version**, pass `Completion condition` verbatim (without weakening it) to `goal` to start execution.

## Rules & Boundaries

- **Zero file writes:** never create, edit, or delete any file (including `work/drafts/` or `work/TODO.txt`) and never call mutating tools during the interview until the final contract version is approved.
- **One atomic question & declarative closer:** never ask compound/multi-part questions, exceed 6 turns, open with flattery, or close the contract with validation questions or option menus (per `anti-sycophancy`).
- **Strict 5-label contract:** never add a 6th `Stop conditions` label (owner-only blockers are handled by Class 3 escalation in `goal`). Never publish `## Goal Contract` if 6 turns expire with untestable criteria.
- **Explicit intent & clean handoff:** explicit owner intent overrides generic phrasing. When switching to `split-task` or `create-carik-skill`, end `carik-guided-goal` with zero writes; subsequent write permissions follow the destination skill.
- **Cross-harness independence:** runs 100% via native Python-free conversation with zero dependency on hooks, global directories, or Obsidian as a runtime.

## Output & Verification

1. Output is either exactly one 5-label `## Goal Contract` (`Objective`, `Completion condition`, `Evaluator`, `Out of scope`, `Ultimate goal`) closed with a declarative hold statement, or a turn-6 stop message naming the exact missing facts without publishing a contract.
2. Before posting the contract, confirm: turn count ≤ 6, zero files written, all 5 literal English labels present without `Stop conditions`, `Completion condition` is objectively testable, closer is declarative, and writing tasks specify concrete document type plus target audience.
3. Upon explicit owner approval of the final version, forward `Completion condition` verbatim to `goal`.
