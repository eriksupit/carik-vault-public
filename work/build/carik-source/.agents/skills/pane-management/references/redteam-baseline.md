---
title: Deterministic Redteam Evaluation Baseline
date: 2026-12-28
updated: 2026-12-29
type: reference
status: active
tags:
  - pane-management
  - redteam
  - governance
  - reference
---

# Deterministic Redteam Evaluation Baseline

Canonical, tangible evaluation baseline shared by the **Author/Worker**, **Redteam/Auditor**, and **Reference Monitor** across Tier 1 Peer-Brains runs (`pane-management`). Its purpose is to eliminate subjective severity debates, sandbox-vs-host false failures, and moving goalposts so all three roles converge on the exact same Goal Contract.

## 1. Single Shared Check Matrix (`C1..Cn`)

Every run that includes an independent red-team or evaluator brain MUST declare one numbered, binary Check Matrix (`C1..Cn`) inside `contract.json` (`completion_condition`) and bind both the Author/Worker and Redteam Session Briefs to it.

Each check row specifies four fields:
1. **`id`**: `C1`, `C2`, ..., `Cn`.
2. **`invariant`**: concrete requirement grounded in the approved Goal Contract, registered `raw-kb/SOURCES.md` evidence, or vault governance rules.
3. **`check`**: deterministic pass/fail verification (exact source/disk anchor check or command + exit code).
4. **`owner`**: `worker` or `monitor-host`.

**Ownership rule:**
- Redteam evaluates **only** `worker`-owned checks (`C1..Ck`) and never fails a Worker on `monitor-host` checks (such as unsandboxed host verification or documented Seatbelt sandbox denials). Redteam may list `monitor-host` items separately under a non-blocking `Monitor-owned pending` note.
- Worker builds to `C1..Ck`, Redteam audits `C1..Ck`, and Monitor verifies `C1..Cn`.

## 2. Objective Severity Rubric

Every red-team finding MUST be classified into exactly one severity level using binary criteria—never taste, style preference, or speculative hypotheticals:

| Severity | Binary Criteria (at least one must hold) | Verdict Effect |
| --- | --- | --- |
| **`HIGH`** | (1) Security, privacy, or vault-boundary breach (secret leak, mutation outside `write_envelope`, unauthorized `raw-kb/` or `work/canon/` edit), (2) falsified `E3` claim against live disk or registered `raw-kb/SOURCES.md` primary evidence, (3) violation of an owner-approved scope invariant without explicit owner amendment, or (4) unrecoverable document or data corruption. | **Blocking (`FAIL`)** |
| **`MED`** | (1) Failure of any `worker`-owned check in `C1..Cn`, (2) concrete factual, logical, or structural defect demonstrated on an in-scope document or input, (3) fail-open gap on a required verification or consent gate, or (4) unsupported factual claim lacking primary source citation. | **Blocking (`FAIL`)** |
| **`LOW`** | Cleanup, wording polish, or non-essential improvement that does **not** fail any `C1..Cn` check and does not break any contract invariant. | **Non-blocking** (does not block `PASS`; logged for follow-up) |
| **`OUT_OF_SCOPE`** | Critique belonging to an explicit `out_of_scope` item, a different review phase, or a `monitor-host` check. | **Excluded** (not counted as a finding) |

`PASS` requires **`0` verified `HIGH`** and **`0` verified `MED`**.

## 3. Mandatory `E3` Reproducer Gate

Every `HIGH` or `MED` finding MUST include all four structured fields:

1. **`rule_violated`**: exact `C1..Cn` ID or approved Goal Contract / governance clause violated.
2. **`anchor`**: exact `path:line`, heading, or `source_id` in the target artifact.
3. **`reproducer`**: exact verbatim conflicting quotes from the draft and primary `raw-kb/` source, or a concrete command + minimal input + observed failing output.
4. **`minimal_fix`**: smallest change that turns the `reproducer` from `FAIL` to `PASS`.

A `HIGH` or `MED` claim missing any of these four fields, or whose reproducer cannot be reproduced on disk, is mechanically downgraded to `NON_BLOCKING (UNVERIFIED)` and cannot block `PASS`.

## 4. Phase-Scoped Audit Wall

Redteam MUST evaluate only invariants belonging to the active review phase:

- **Research & Framing:** Primary source coverage (`raw-kb/SOURCES.md`), scope alignment, assumptions, and unresolved owner questions. Never block on unfinished final prose.
- **Draft & Audit:** Factual accuracy against primary sources, check-matrix conformance, tone/clarity fit, and write-boundary cleanliness.
- **Final Synthesis:** Fresh verification of all resolved findings, zero regressions, and owner-sovereign handoff without unauthorized `work/canon/` promotion.

## 5. No-Moving-Goalposts Convergence & Dispute Protocol

1. **Round 1 (Full Audit):** Audit all `worker`-owned checks in `C1..Cn` and lock the blocking set `B1 = {all verified HIGH and MED findings}`.
2. **Round 2 (Closure-Only Verification):** Verify **only** (a) closure of every item in `B1` with fresh evidence, and (b) any new regression introduced by the Round 1 -> Round 2 revision that violates `C1..Cn`. Never promote an unchanged Round 1 `LOW` into a Round 2 `MED`, and never introduce new requirements outside `C1..Cn` and the R1 -> R2 diff.
3. **Round Cap & Zero-Debate Resolution:** Target convergence within 2 rounds (hard cap `max_rounds: 3`). When Monitor disagrees with a `HIGH`/`MED` classification, Monitor never debates in prose; Monitor verifies the finding's `reproducer` directly (`E3`):
   - If the `reproducer` fails on disk as claimed and maps to `HIGH`/`MED` under Section 2 -> Monitor dispatches remediation to Worker immediately without contesting Redteam.
   - If the `reproducer` passes on disk or hits `OUT_OF_SCOPE` / `monitor-host` -> Monitor sends the direct `E3` output once to Redteam to reclassify; if still deadlocked, Monitor escalates once to the Owner via `REC-n` with both primary anchors side by side.
