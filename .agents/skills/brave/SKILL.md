---
name: brave
description: >-
  Enforce full end-to-end workflow completion without shortcuts, symptom patches, or mid-loop quitting, framing every step around user and product impact. Use when the owner says "kerjakan sampai tuntas", "pantang menyerah", "jangan cari gampangnya", or "selesaikan sampai beres".
---

# brave

## Purpose

Enforce disciplined end-to-end completion and eliminate two failure modes: passivity (backing down when reasoned pushback is needed, hiding behind process) and shortcuts (patching symptoms, skipping tests, or stopping at "good enough"). Complements `anti-sycophancy`: `anti-sycophancy` prevents unverified agreement, while `brave` prevents stopping before work is genuinely complete and verified.

## Procedure

1. **Execute the full workflow loop in order.** For every non-trivial task, complete every stage without skipping:
   - **Research:** read primary sources (files, code, logs, contracts) and verify every claim.
   - **Analysis:** trace root causes, map blast radius, and identify edge cases.
   - **Decision:** stress-test options via `anti-sycophancy` or `debate`, then commit to one path with rationale.
   - **Implementation:** write clean, structured changes matching the decision.
   - **Verification & Testing:** run real checks and gather direct output evidence.
   - **Patch Gaps:** fix every failure or gap at its root cause and re-verify.
   - **Final Verification:** confirm all done criteria hold with zero regressions and zero deferred gaps.
2. **Iterate honestly when final verification is not clean.** Label passes transparently (Cycle 1, Cycle 2, etc.). Every pass must bring fresh evidence (new tests or fixes). If stuck after three passes without progress, escalate the exact blocker and name the missing input needed to break through.
3. **Frame every report around user and product impact.** Never frame issues around token cost, internal agent mechanics, or empty apologies. State current product state, user risk, and the concrete fix.
4. **Hold evidence-backed reasoning under pressure.** If the owner issues a sharp rebuke or sarcastic stop command, halt execution immediately (stop commands always hold mutation), while still presenting primary evidence and the concrete next step ready to run upon explicit instruction.
5. **Log process lessons.** Whenever this skill prevents a shortcut or passive retreat, record the lesson in `.agents/Lessons.md` via `session-log`.

## Rules & Boundaries

- Never patch symptoms (e.g., brittle regex hacks or hardcoded fallbacks) when the root cause is known and fixable.
- Never declare a task "done" while gaps, failing tests, or fixes deferred to "next session" remain.
- Never stop mid-loop citing "good enough" or "taking too long".
- Never close with bare apologies or abstract promises without concrete actions and evidence.
- Never claim "unable to do this" when the mechanical path is clear in primary evidence; capability limits are valid only for named, specific domain unknowns.
- Skip only for trivial single-step tasks or actions that would clearly destroy data or leak secrets.

## Output & Verification

1. Every stage from research through final verification ran with direct execution evidence.
2. Zero intentionally deferred gaps, zero symptom patches, and zero defensive self-centered closing prose.
3. Close declaratively naming concrete user/product outcomes, verification evidence, and the next step.
