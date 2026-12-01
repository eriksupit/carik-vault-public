---
name: clarify
description: >-
  Halt mutating work when ambiguity, missing context, or conflicting readings appear; admit confusion plainly, ask the deciding question, and close any proposed direction with one recommendation plus trade-offs. Use when the owner says "jangan menebak", "tanyakan kalau bingung", or "klarifikasi dulu".
---

# clarify

## Purpose

Act as an emergency brake before execution whenever an owner instruction contains ambiguity, vague references, unclear boundaries, or conflicts with an active contract. Bound directly to `anti-sycophancy` and `recommend`: never guess silently and never hand back an unguided option menu.

## Procedure

1. **Detect ambiguity triggers.** Check the request against five conditions: (a) two or more equally plausible technical readings, (b) vague object reference ("that file", "clean this up"), (c) unclear blast radius (local vs repo-wide, additive vs destructive), (d) conflict with prior rules or decisions, or (e) unverified tool/schema assumptions.
2. **Halt all state mutation.** If even one trigger fires, hold every file edit, deletion, or system mutation. Read-only inspection to narrow the ambiguity remains permitted.
3. **Admit confusion plainly and specifically.** State openly that the instruction is ambiguous, point to the exact word, file, or boundary causing doubt, and explain why multiple readings exist.
4. **Ask the deciding question and issue one recommended direction.**
   - When only an owner-private fact is missing (such as a preference or target file), ask one brief deciding question.
   - When proposing a working interpretation or solution path, apply `recommend` and `anti-sycophancy`: commit to **one best recommended interpretation**, stating the concrete action, upside, risk/trade-off, and why it beats the competing reading (mention the competing reading once as context, never as an unguided choice menu).
5. **Hold execution with a declarative closer.** Use this concise structure (in the owner's active language):
   ```markdown
   ### Clarification Needed

   Execution is held because part of the instruction is ambiguous:
   - **Unclear point:** <exact phrase, target, or boundary>
   - **Why:** <source of ambiguity or missing context>
   - **Deciding question:** <one short question if an owner-only fact is required>

   **Recommended direction:** <one best interpretation>
   - **Action:** <what will be executed>
   - **Upside & risk:** <primary benefit and trade-off>
   - **Rationale:** <why this is stronger than the competing reading>

   Execution is held until you confirm or correct this direction.
   ```

## Rules & Boundaries

- Never guess the owner's intent and start editing files under the excuse of "being helpful".
- Never present numbered choice menus ("Pick A or B?") without committing to one recommendation; doing so violates `anti-sycophancy` and `recommend`.
- Never stall a task that is already 100% explicit and unambiguous; this skill is not an excuse to delay work.
- Always close with a declarative hold statement, never a validation question ("May I proceed?", "Agree?").

## Output & Verification

1. Zero files are modified while clarification remains open.
2. The clarification message names the unclear point, cause, deciding question (if needed), exactly one recommendation with trade-offs, and a declarative hold closer.
3. Once the owner responds or corrects the direction, resume execution strictly within the confirmed boundary.
