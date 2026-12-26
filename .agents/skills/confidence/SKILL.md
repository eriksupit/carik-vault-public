---
name: confidence
description: >-
  Gate substantive answers, plans, and recommendations on an observable E3-E0 primary-evidence rubric instead of uncalibrated percentages; map the weakest decisive claim to Decide, Verify once, or State the blocker. Use when the owner says "kamu yakin?", "mana buktinya?", "cek lagi datanya", or "pastikan dulu".
---

# confidence

## Purpose

Enforce an observable evidentiary gate before emitting any substantive answer, plan, diagnosis, or recommendation using four evidence levels (`E3`–`E0`) instead of uncalibrated numeric percentages. Aggregate standing equals the **weakest decisive claim**, never an average. Under `recommend`, every compared alternative's hard constraints, upside, and action-specific risk must also reach `E3`.

## Procedure

1. **List decisive claims and classify each (`E3`–`E0`).** Hold the candidate answer internally, list every load-bearing claim whose falsity would flip the conclusion, note any source conflict, and classify each claim by how it was verified:
   - **`E3` — Fresh Primary (Sufficient):** direct inspection of the unmodified primary source (full file read, registered `raw-kb/` source with `source_id`, signed document, live spreadsheet), same-turn execution output for runtime claims, or a **direct owner decision/authorization for owner-private scope, preferences, or approval**.
   - **`E2` — Stale or Partial Primary (Needs upgrade):** narrow search snippets without surrounding context, pre-edit test output, or derivative summaries/handoffs/indexes. Any edit to an affected file demotes prior `E3` evidence for that surface to `E2`.
   - **`E1` — Secondary or Reported Fact (Hypothesis only):** peer/subagent summaries without raw output, unverified web snippets, or owner assertions about external or file state (always verify factual assertions against primary files).
   - **`E0` — Recall or Unchecked Assumption (Never decisive):** model memory, extrapolation from a partial sample, or any unchecked assumption.
2. **Route the weakest decisive claim to exactly one action:**
   - **Action 1 — Decide:** all decisive claims are `E3` (full-comparison `E3` under `recommend`) with zero unresolved conflict.
   - **Action 2 — Verify once:** weakest claim is `< E3` or sources conflict, AND at least one permitted, **distinct** read-only check or authorized runnable command can resolve it and change the decision.
   - **Action 3 — State the blocker (STOP):** weakest claim is `< E3` or co-equal primary sources conflict, AND **no permitted distinct decision-changing check remains**.
3. **Respond strictly by operational case (in the owner's language):**
   - **Case 1 (Sufficient -> Decide):** emit the direct conclusion or single recommendation citing exact `E3` sources (`file:line`, `source_id`, same-turn command output for runtime claims, or fresh direct file readback for document/Knowledge Work claims). Use zero hedging, zero uncalibrated percentages, zero option menus, and a declarative closer.
   - **Case 2 (Conflicting -> Verify once or State the blocker):**
     - *2a (Resolvable by hierarchy):* run one distinct tie-breaker check against the authoritative primary source (live disk over handoff/memory; newer dated official notice over older summary; fresh run over stale note), cite both briefly, state which governs, and decide.
     - *2b (Unresolvable co-equal conflict):* stop mutating, cite both conflicting primary sources verbatim, explain how the conflict changes the decision, give one provisional recommendation (upside + action-specific risk), and close declaratively holding for owner resolution.
   - **Case 3 (Missing but obtainable -> Verify once):** execute the single sharpest distinct check (read full file/log, run an authorized check, or inspect a second authorized primary source), update the candidate honestly from observed output, and re-evaluate. Never offload a check you can run yourself and never repeat the identical failed probe.
   - **Case 4 (Unobtainable -> State the blocker & STOP):** stop verifying immediately when no permitted distinct decision-changing check remains (absent data, external system outside access, sensitive zone, or unanswered owner-private preference). Reply concisely with four parts: (a) **Verified now** (`E3` facts only), (b) **Exact unobtainable gap**, (c) **Smallest input or condition needed** (one direct deciding question ending with `?` if owner-private, aligned with `clarify` and `anti-sycophancy`), and (d) **One provisional recommendation** (upside + action-specific risk, or read-only hold), ending with a declarative closer.

## Rules & Boundaries

- **Calibrated-probability boundary:** never emit uncalibrated percentages or faux-precision scores (e.g., `"96% sure"`, `"Confidence: 97%"`). Report sample results as exact ratios (e.g., `11/12`); if showing a percentage alongside, label it explicitly as an **observed pass rate** over that named sample, never as unseen-input probability. Predictive numeric probabilities are permitted **only** with predicted-vs-observed calibration data naming probability bins vs. observed rate, sample size (`n`), evaluation protocol/source path, and domain scope.
- **Hypothesis Probe Gate:** never edit files or dispatch corrective instructions to another actor based on an unverified diagnosis (`E0`/`E1`/`E2`). Run one deterministic read-only probe against live session or disk state to upgrade the diagnosis to `E3` first.
- **Domain-scoped verification:** execution/runtime claims require same-turn `E3` command output; Knowledge Work document claims are satisfied by fresh direct `E3` file readback with zero Python or terminal requirement.
- **No hedging, no stale evidence, no repeated dead probes:** never mask `< E3` gaps with `"maybe"`/`"probably"`, never extrapolate past checked samples, and never repeat an identical probe once Case 4 holds.

## Output & Verification

1. Every decisive claim in the finalized reply traces to fresh `E3` evidence (or follows Case 2b / Case 4 blocker reporting cleanly).
2. Zero uncalibrated confidence percentages, zero unguided option menus, and zero repeated identical probes on unobtainable gaps.
3. Headings, summaries, and the final declarative closer match the owner's active language.
