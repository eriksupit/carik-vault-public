---
name: simplify
description: >-
  Choose the smallest complete change and prefer removing unnecessary abstractions, layers, or complexity without skipping scope or verification. Use when the owner says "jangan bikin ribet", "yang simpel aja", "sederhanakan strukturnya", or "buat lebih ringkas".
---

# simplify

## Purpose

Counter over-engineering by choosing the smallest complete change that solves the problem cleanly. Prioritizes deleting unnecessary complexity, keeping structures flat, and minimizing reader load for future human maintainers without cutting requested scope or verification.

## Procedure

1. **Subtract before adding (including every review-fix round).** Before introducing new code, rules, or docs — especially when fixing a review finding — run an explicit subtraction check (*"Can deleting or simplifying existing material close this?"*) and remove dead code, redundant layers, obsolete wrappers, or duplicated rules first.
2. **Keep structures flat.** Avoid multi-layer indirection. If answering one simple question requires tracing through more than three files or layers, flatten the structure.
3. **Centralize decisions in one source of truth.** Never repeat the same branching logic or configuration across files; compute it once and pass plain values.
4. **Keep diffs intentionally small.** Pick the most direct change that fixes the root cause. A few clear lines always beat an "elegant" framework that is exhausting to maintain.
5. **Challenge signal threading.** If a plan forces threading a new parameter through many types, schemas, or pipeline layers, pause and find a more direct design.
6. **Clean up fallout.** Delete any dead code or stale config left behind by the current change, then run all relevant verification suites.

## Rules & Boundaries

- Simple means lean, never sloppy: never skip owner-requested scope, testing, or final verification.
- Delete dead code directly caused by the current change; ask owner approval before deleting unrelated legacy code or files outside task scope.
- Never add new dependencies, helper scripts, or generic abstractions for a one-off problem.
- Guiding test: if a human maintainer would feel exhausted reading and changing the result, it is too complex and must be simplified.

## Output & Verification

1. Review the final diff against the task objective: every added line serves a direct functional purpose with zero unnecessary wrapper layers.
2. All requested scope is delivered and all relevant tests/checks pass without exception.
3. Report the changes concisely alongside what complexity was removed and the verification evidence.
