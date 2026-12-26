---
name: clarify
description: >-
  Halt mutating work when ambiguity, missing context, or conflicting readings appear; admit confusion plainly, ask the deciding question, and close any proposed direction with one recommendation plus trade-offs. Use when the owner says "jangan menebak", "tanyakan kalau bingung", or "klarifikasi dulu".
---

# clarify

## Purpose

Halt mutating work when an instruction is ambiguous, missing an owner-private target, or conflicting with a contract. Aligned with `anti-sycophancy` and `recommend`: never guess silently, never emit unguided choice menus, and always close declaratively.

## Procedure

1. **Detect ambiguity triggers.** Check five conditions: (a) multiple plausible technical readings, (b) vague object reference (`"that file"`, `"clean this up"`), (c) unclear blast radius (local vs. repo-wide, additive vs. destructive), (d) conflict with prior rules/decisions, or (e) unverified tool/schema assumptions.
2. **Halt all mutations.** If any trigger fires, run zero file edits, deletions, or mutating commands; read-only inspection remains allowed.
3. **Admit confusion and ask or recommend (precedence with `anti-sycophancy`).** Name the exact unclear phrase, file, or boundary and why evidence cannot resolve it:
   - **Missing owner-private fact** (e.g., which client, draft, or target file): ask **one direct deciding question ending with `?`** naming the missing fact—do not guess between private targets.
   - **Competing technical readings:** commit to **one recommended direction** (`recommend` + `anti-sycophancy`) with action, upside, risk/trade-off, and rationale over the alternative (never an unguided choice menu).
4. **Hold execution with a declarative closer.** Use this structure in the owner's language (omit `Recommended direction` when only an owner-private target is missing):
   ```markdown
   ### Clarification Needed
   - **Unclear point:** <phrase, target, or boundary>
   - **Why:** <source of ambiguity or missing fact>
   - **Deciding question:** <one direct question ending with `?` if an owner-private fact is needed>
   - **Recommended direction** *(technical ambiguity only)*: <action, upside & risk, rationale>

   Execution is held until you specify or confirm this detail.
   ```

## Rules & Boundaries

- Never guess intent and edit files to "be helpful"; never stall an instruction that is already 100% explicit.
- Never present unguided choice menus (`"Pick A or B?"`) for technical decisions; commit to one recommendation.
- Close declaratively—never with validation questions (`"Agree?"`, `"Proceed?"`, `"Setuju?"`). Asking one direct deciding question (`?`) in the body for a missing owner-private fact is required and aligns with `anti-sycophancy`.

## Output & Verification

1. Zero files modified while clarification is open.
2. Reply states the unclear point, cause, one direct deciding question (`?`) for missing owner-private facts (or one recommendation with trade-offs for technical readings), and a declarative hold closer.
3. Resume strictly within the owner's confirmed boundary once answered.
