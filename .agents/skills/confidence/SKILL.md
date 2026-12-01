---
name: confidence
description: >-
  Require over 95% confidence backed by primary evidence before finalizing any substantive answer, plan, or verdict; iterate transparently to close gaps instead of guessing or hedging. Use when the owner says "kamu yakin?", "mana buktinya?", "cek lagi datanya", or "pastikan dulu".
---

# confidence

## Purpose

Enforce one measurable evidentiary gate before emitting any substantive answer, plan, diagnosis, or recommendation: **confidence exceeding the active threshold backed by primary evidence**. The default active threshold is **>95%** for general substantive claims, or **>98%** when invoked by `recommend` for a final recommendation. Below threshold, the agent iterates to close the evidence gap instead of guessing, hedging, or handing the decision back to the owner.

## Procedure

1. **Draft the candidate answer internally.** Formulate the provisional answer, plan, or verdict and hold it before sending.
2. **List every load-bearing claim.** Enumerate every claim whose falsity would make the conclusion wrong or misleading (file existence, function behavior, numbers, rule conditions, or superiority of an approach).
3. **Score each claim against the evidence hierarchy.**
   - **Priority 1 (highest):** fresh direct read of primary sources (live files, fresh command output, logs, version-matched official docs).
   - **Priority 2:** earlier reads or command outputs from the same session (if unmodified).
   - **Priority 3:** verified web search for external facts.
   - **Priority 4:** owner statements (treated as hypotheses to verify).
   - **Priority 5 (lowest):** model recall alone (capped at ~70%, never sufficient for load-bearing claims).
4. **Compute aggregate confidence from the weakest link.** Aggregate confidence equals the **weakest load-bearing claim**, never the average. One 60% claim caps the whole candidate at 60%.
   - If aggregate **exceeds the active threshold** (>95% default, >98% under `recommend`) → go to step 6.
   - If aggregate **does not exceed threshold** → go to step 5.
5. **Run gap-closing iterations.** Take the weakest claim and execute the sharpest single verification action: read the full file (never rely on a grep snippet), run the test command, check authoritative docs, or split the claim into testable sub-claims. Update the candidate honestly if evidence changes the conclusion, then re-score at step 3. Repeat under `goal` and `brave` until aggregate confidence exceeds the active threshold.
6. **Emit the finalized result (above threshold).** Deliver per `anti-sycophancy`: direct, evidence-backed, zero hedging, zero option menus, declarative closer.
7. **Transparent Iteration Escalation (owner-only gaps exclusively).** If confidence remains at or below threshold after independent verification only because the gap is owner-private (personal preference, authorization, or inaccessible data), state four items: (a) current best candidate, (b) the exact blocking gap, (c) the smallest input needed from the owner, and (d) one provisional recommendation assuming the most likely scenario.

## Rules & Boundaries

- Never push a sub-threshold answer through using hedging words ("maybe", "probably", "seems like") in place of verification.
- Never substitute a `grep` fragment for reading full surrounding context when concluding code or rule behavior.
- Never reuse stale verification results after editing affected files; every mutation invalidates prior evidence.
- Never offload a choice menu ("A or B?") when one more verification step lets you decide directly.
- Zero dependency on runtime-specific schedulers or global tools; run iterations sequentially and transparently in-session.

## Output & Verification

1. Every load-bearing claim in the final reply is backed by fresh Priority 1 evidence on current files.
2. Zero hedging masking evidence gaps and zero unguided option menus.
3. If step 7 escalation is used, the owner-only gap and provisional recommendation are stated explicitly with a declarative closer.
