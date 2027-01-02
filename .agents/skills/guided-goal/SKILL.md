---
name: guided-goal
description: >-
  Guide non-technical owners through a short one-question-per-turn interview to turn a vague request into a checkable ## Goal Contract and optional Adaptive TODO without writing any files. Use when the owner says "mulai dari mana", "rumuskan tugas", or "bantu saya merumuskan".
---

# guided-goal

## Purpose

Help owners arriving with a vague request — unsure where to start or how to frame the work — produce exactly one clear, testable `## Goal Contract` block (plus a companion `### Adaptive TODO` when the work takes 3 or more steps) before entering `brave` or the receiving workflow, without writing any files during the interview.

Use this skill when measurable done criteria or scope boundaries are not yet defined. If the request is already focused but lacks one key fact or has narrow ambiguity, use `clarify`. If the request is clear and ready to lock without an interview, use `define-goal`.

## Procedure

1. **Capture the opening message as data.** Record any facts already provided by the owner for their matching dimensions and never re-ask settled facts. Check explicit owner intent first: if the owner explicitly asks to split multiple tasks or create a new skill, exit immediately without writing files and route to `split-task` or `create-carik-skill`.
2. **Explore five dimensions with one atomic question per turn.** Ask exactly one short, concrete, atomic question targeting a single aspect per turn — never combine two aspects in one question (e.g., never ask writing format and target audience together, or inclusions and exclusions together; split across turns), invoke zero tools, and omit filler praise. Cap the interview at 5–6 turns across everyday work (planning, organizing notes, document analysis, decisions, or writing), stopping early once all dimensions are clear:
   - **Dimension 1 — Core objective:** the concrete outcome the owner wants.
   - **Dimension 2 — Context & audience (when relevant):** who will use the output and what material already exists. For writing tasks, always establish two facts (**specific document type** — vague labels like "article" or "write-up" are insufficient; pin down e.g. practical guide, op-ed, activity report, announcement — and **target audience**); tone is optional unless raised naturally.
   - **Dimension 3 — Scope & boundaries:** focus on one unsettled aspect — mandatory inclusions or explicit exclusions — never both in one question. When the owner names prohibitions or exclusions on a writing task, clarify whether they are **no-mention literal bans** (zero occurrences of the exact terms in body text, including quoted negations) or **semantic bans** (the offer or claim is absent, verified by manual reading) as the single atomic aspect for that turn.
   - **Dimension 4 — Observable done condition:** concrete facts marking completion without subjective judgment. When the owner sets a word or character limit, lock **one authoritative counting rule** (for example, `body_plain_v1` via `check_sentences.py --count`, Google Docs word count, or Microsoft Word character count without spaces) and numeric bound inside `Completion condition`.
   - **Dimension 5 — Verification method:** how the owner or agent will check the done condition.
3. **Enforce the 6-turn stop rule.** If turn 6 finishes and `Completion condition` or key facts remain untestable, stop immediately. Name the exact missing facts and do **not** publish `## Goal Contract` or start execution.
4. **Publish `## Goal Contract` (plus companion `### Adaptive TODO` when `>= 3` steps) and hold execution.** Once all five dimensions are complete and testable, post one `## Goal Contract` block with the five literal English labels matching `define-goal` (never add a 6th `Stop conditions` label):
   ```markdown
   ## Goal Contract

   - **Objective:** <one-sentence core objective>
   - **Completion condition:** <directly verifiable true/false done condition>
   - **Evaluator:** <verification check or evidence proving completion>
   - **Out of scope:** <explicit exclusions>
   - **Ultimate goal:** <owner's larger goal, or "not yet defined by user">
   ```
   When the defined work requires **3 or more distinct steps (`>= 3`)**, post one separate `### Adaptive TODO` companion block immediately below `## Goal Contract` in chat. Put the heading on its own line, then `Progress: 0/N done` with the actual step count and one `- [ ] <verb> <concrete observable step>` per row; omit `### Adaptive TODO` when the work takes `< 3` steps. Close the combined message with one declarative hold statement (in the owner's active language, e.g., `"Execution is held until you approve this contract and step list."`) so one owner reply approves both.
5. **Lock approval on the final version before routing to `brave`.** If the owner revises the contract or step list, do not treat the revision as approval; post the updated `## Goal Contract` (and `### Adaptive TODO` if applicable) and wait for explicit approval. Once the owner explicitly approves the **latest version**, pass `Completion condition` verbatim (without weakening it) and any approved `### Adaptive TODO` to `brave` (or the receiving workflow). The executor follows `brave`: show `Progress: D/N done` and all steps in chat in a new full snapshot at start, each verified completion plus next start, block, resume, correction, approved revision and final summary. Use `[ ]` pending, `[-]` active (at most one), `[x]` verified and `[!]` blocked with the reason. Count only verified rows against the approved total. Before advancing, publish the transition and sync the same built-in checklist/todo tool mirror if available. Without one, continue silently in chat; on failure reconcile from chat at the next transition.

## Rules & Boundaries

- **Zero file writes:** never create, edit, or delete any file (including `work/drafts/` or `work/TODO.txt`) and never call mutating tools during the interview until the final contract version is approved. Never write `work/TODO.txt` before approval or without explicit owner request.
- **One atomic question & declarative closer:** never ask compound/multi-part questions, exceed 6 turns, open with flattery, or close the contract with validation questions or option menus (per `anti-sycophancy`).
- **Strict 5-label contract:** never add a 6th `Stop conditions` label (owner-only blockers are handled by Class 3 escalation in `brave`). Never publish `## Goal Contract` if 6 turns expire with untestable criteria.
- **Two-layer Adaptive TODO discipline:** status updates are automatic. Keep the approved list and mirror unchanged pending approval of the latest proposal. Any material mid-run revision (adding, removing, or materially reordering steps) requires posting the updated `### Adaptive TODO` with a one-line reason and waiting for explicit owner approval (and a combined `## Goal Contract` + `### Adaptive TODO` revision if scope or done criteria shift). Never invoke a host checklist/todo tool before explicit owner approval.
- **Explicit intent & clean handoff:** explicit owner intent overrides generic phrasing. When switching to `split-task` or `create-carik-skill`, end `guided-goal` with zero writes; subsequent write permissions follow the destination skill.
- **Cross-harness independence:** runs 100% via native Python-free conversation with zero dependency on hooks, global directories, or Obsidian as a runtime.

## Output & Verification

1. Output is either exactly one 5-label `## Goal Contract` (`Objective`, `Completion condition`, `Evaluator`, `Out of scope`, `Ultimate goal`) plus a separate `### Adaptive TODO` companion when `>= 3` steps closed with one declarative hold statement, or a turn-6 stop message naming the exact missing facts without publishing a contract.
2. Before posting the contract, confirm: turn count ≤ 6, zero tools called and zero files written, all 5 literal English labels present without `Stop conditions`, `Completion condition` is objectively testable, closer is declarative, and writing tasks specify concrete document type plus target audience.
3. Upon explicit owner approval of the final version, forward `Completion condition` verbatim (and any approved `### Adaptive TODO`) to `brave` or the receiving workflow.
   Verify the proposed snapshot starts at zero with every row pending and the handoff requires visible updates through the final summary.
