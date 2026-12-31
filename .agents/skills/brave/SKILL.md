---
name: brave
description: >-
  Enforce end-to-end completion without shortcuts, symptom patches, or mid-loop quitting around user and product impact; lock Completion condition and classify gaps before iterating or escalating. Use for "kerjakan sampai tuntas", "pantang menyerah", "jangan cari gampangnya", "selesaikan sampai beres", "kerjakan sampai beres", "jangan berhenti sampai", or "ulang sampai tuntas".
---

# brave

## Purpose

Enforce disciplined end-to-end completion across repeated passes until the verbatim `Completion condition` genuinely holds, eliminating passivity (backing down when reasoned pushback is needed, hiding behind process) and shortcuts (patching symptoms, skipping tests, or stopping at "good enough"). Complements `anti-sycophancy` (prevents unverified agreement) and `confidence` (governs the `E3`–`E0` evidence rubric).

## Procedure

1. **Lock `Completion condition` verbatim before pass 1.** Take the done condition directly from `define-goal` or `guided-goal` (or lock it into a directly testable true/false statement before pass 1 if invoked standalone). Never weaken it mid-loop; partial completion is not completion.
2. **Execute the full workflow loop in order.** For every non-trivial pass, treat pass output as a **candidate** (never final) and complete every stage without skipping:
   - **Research:** read primary sources (files, code, logs, contracts) and verify every claim.
   - **Analysis:** trace root causes, map blast radius, and identify edge cases. Run **one deterministic read-only probe** against live state to verify any hypothesized root cause (`E3`) before editing files or dispatching corrective instructions.
   - **Decision:** stress-test options via `anti-sycophancy` or `debate`, then commit to one path with rationale.
   - **Implementation:** write clean, structured changes matching the decision.
   - **Verification & Testing:** run real checks and gather direct output evidence. For every review finding, reproduce the defect with a failing-first check on unchanged work before editing, and never write vacuous-pass fixtures or weaken expectations to match broken output.
     - **Post-Draft Mechanical Verification (artifact- and constraint-scoped):** activates **only** when **both** hold: (1) the deliverable is a **saved prose file** written to disk, AND (2) the locked `Completion condition` explicitly declares at least one mechanical clause (forbidden-term list, exact word/character length bound, or source-traceability requirement). Source code, scripts, config/manifest diffs, test logs, runtime verification commands, casual chat Q&A, and unconstrained prose drafts are explicitly **exempt**. Run every declared mechanical check **after the final edit** to the deliverable file (never relying on pre-edit checks), using only the single counting rule declared in `Completion condition` (never silently substitute another counter or switch mid-task without owner contract revision) in Python-free-first order: **Tier 1 (zero Python)** declared host/editor counter or native Find -> **Tier 2 (optional `id-prose` scripts, zero unconditional probes)** invoke `.agents/skills/id-prose/scripts/{check_sentences,prose_language_lint,fact_diff}.py` only when Python is already established by the active CLI session or `.agents/harness/<host>.md` (never run unconditional `python3 --version` probes in lay-user GUI hosts) -> **Tier 3 (`UNVERIFIED` stop)** stop under Class 3 and Step 5 (an optional numbered readback table helps the owner run the counter themselves and is never proof of completion). Scope `raw-kb/SOURCES.md` `source_id` traceability strictly to claims backed by files in `raw-kb/`. When optional `fact_diff.py` runs for source-traceability checks on a scoped prose deliverable, it skips Markdown `#` headings, `|` tables, and `>` blockquotes and misses swapped entity-value pairings, so manual inspection of headings, tables, blockquotes, and entity relations remains mandatory.
   - **Adaptive TODO Sync:** whenever an approved `### Adaptive TODO` exists, keep it and any active host's built-in checklist/todo tool mirror synchronized as steps complete (`[ ] -> [x]`), and obtain explicit owner approval before any material step change (adding, removing, or materially reordering steps; revising `## Goal Contract` too if scope or done criteria shift).
3. **Evaluate the candidate clause by clause and classify every remaining gap.** Compare the candidate strictly against every clause of `Completion condition`. If every clause holds, proceed to final delivery; otherwise name each unmet clause and classify it:
   - **Class 1 — Self-closable now:** solvable by reading files, running authorized checks, or fixing artifacts at their root cause (including on scoped saved prose deliverables: any declared banned-term hit, length overflow under the declared authoritative counter, or missing required source citation -> fix the draft and re-verify after the final edit before completion). Before writing any rework fix, run a one-line **subtraction check** (*"Can deleting or simplifying existing code, text, or rules close this finding?"*) and prefer deletion/simplification over adding new layers. Never pause to ask or escalate to the owner while a gap is Class 1; update the candidate and re-evaluate.
   - **Class 2 — Waiting on external state:** deciding facts depend on an external process finishing or an unavailable external system. Never spin empty reasoning or repeat the identical failed check; wait within explicit bounds or record pending status in `.agents/Context.md` and close declaratively.
   - **Class 3 — Owner-only / `UNVERIFIED`:** requires preferences, authorization, or data only the owner holds, or a declared authoritative counter for a scoped prose deliverable is unavailable in the current session (`UNVERIFIED`). Stop verifying and execute step 5; never declare completion while any declared mechanical clause is `UNVERIFIED`.
4. **Iterate honestly with evidence-advance and convergence stops.** Label passes transparently (Cycle 1, Cycle 2, etc.). Every pass must add fresh verifiable evidence; if a pass adds zero new evidence, immediately reclassify the gap as Class 2 or Class 3 rather than spinning. **Halt mutations immediately and escalate** if (a) blocking review findings fail to decrease (`round N >= round N-1`), (b) three passes finish without convergence, or (c) a temporary workaround for a broken tool would be needed a **second time** (use a workaround at most once for diagnostics, then escalate the exact tool path, observed failure output, and one root-cause fix recommendation).
5. **Execute 4-part Class 3 escalation (owner-only gaps only).** When remaining gaps are strictly Class 3, halt and report exactly four items framed around user and product impact: (a) best current candidate, (b) exact blocking gap, (c) smallest owner input or approval needed, and (d) one provisional recommendation ready to execute once unblocked.
6. **Hold evidence-backed reasoning under pressure and log lessons.** Never frame reports around token cost, internal agent mechanics, or empty apologies. If the owner issues a sharp rebuke or sarcastic stop command, halt mutations immediately while still presenting primary evidence and the concrete next step ready to run upon explicit instruction. Whenever this skill prevents a shortcut or passive retreat, record the lesson in `.agents/Lessons.md` via `session-log`.

## Rules & Boundaries

- Never weaken `Completion condition` mid-loop, and never declare a task "done" while unmet clauses, failing tests, or deferred fixes remain.
- Never patch symptoms (e.g., brittle regex hacks or hardcoded fallbacks) when the root cause is known and fixable, and never repeat a temporary tooling workaround a second time instead of escalating the broken tool.
- Never pause to ask or escalate to the owner while a gap is still Class 1 and self-closable.
- Never stop mid-loop citing "good enough" or "taking too long", and never close with bare apologies or abstract promises without concrete evidence.
- Never claim "unable to do this" when the mechanical path is clear in primary evidence; capability limits are valid only for named, specific domain unknowns.
- Skip only for trivial single-step tasks or actions that would clearly destroy data or leak secrets.

## Output & Verification

1. Every clause in `Completion condition` has direct verification evidence proving it holds (or is formally escalated via the 4-part Class 3 escalation), and any approved `### Adaptive TODO` is fully synchronized.
2. Every pass added fresh evidence with zero empty spins, zero intentionally deferred gaps, and zero symptom patches.
3. Close declaratively naming concrete user/product outcomes, verification evidence, and the next step.
