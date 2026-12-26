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
   - **Analysis:** trace root causes, map blast radius, and identify edge cases. Run **one deterministic read-only probe** against live state to verify any hypothesized root cause (`E3`) before editing files or dispatching corrective instructions.
   - **Decision:** stress-test options via `anti-sycophancy` or `debate`, then commit to one path with rationale.
   - **Implementation:** write clean, structured changes matching the decision.
   - **Verification & Testing:** run real checks and gather direct output evidence. For every review finding, reproduce the defect with a failing-first check on unchanged work before editing, and never write vacuous-pass fixtures or weaken expectations to match broken output.
   - **Patch Gaps:** before each rework fix, run a one-line subtraction check (*"Can deleting or simplifying existing code/rules close this finding?"*) and fix every failure or gap at its root cause, then re-verify.
   - **Final Verification:** confirm all done criteria hold with zero regressions and zero deferred gaps.
2. **Iterate honestly with strict stop rules.** Label passes transparently (Cycle 1, Cycle 2, etc.). Every pass must bring fresh evidence (new tests or fixes). **Halt mutations immediately and escalate** if (a) blocking review findings fail to decrease (`round N >= round N-1`), (b) three passes finish without convergence, or (c) a temporary workaround for a broken tool would be needed a **second time** (use a workaround at most once for diagnostics, then escalate the exact tool path, observed failure output, and one root-cause fix recommendation).
3. **Frame every report around user and product impact.** Never frame issues around token cost, internal agent mechanics, or empty apologies. State current product state, user risk, and the concrete fix.
4. **Hold evidence-backed reasoning under pressure.** If the owner issues a sharp rebuke or sarcastic stop command, halt execution immediately (stop commands always hold mutation), while still presenting primary evidence and the concrete next step ready to run upon explicit instruction.
5. **Log process lessons.** Whenever this skill prevents a shortcut or passive retreat, record the lesson in `.agents/Lessons.md` via `session-log`.

## Rules & Boundaries

- Never patch symptoms (e.g., brittle regex hacks or hardcoded fallbacks) when the root cause is known and fixable, and never repeat a temporary tooling workaround a second time instead of escalating the broken tool.
- Never declare a task "done" while gaps, failing tests, or fixes deferred to "next session" remain.
- Never stop mid-loop citing "good enough" or "taking too long".
- Never close with bare apologies or abstract promises without concrete actions and evidence.
- Never claim "unable to do this" when the mechanical path is clear in primary evidence; capability limits are valid only for named, specific domain unknowns.
- Skip only for trivial single-step tasks or actions that would clearly destroy data or leak secrets.

## Output & Verification

1. Every stage from research through final verification ran with direct execution evidence.
2. Zero intentionally deferred gaps, zero symptom patches, and zero defensive self-centered closing prose.
3. Close declaratively naming concrete user/product outcomes, verification evidence, and the next step.
