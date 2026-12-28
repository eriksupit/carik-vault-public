---
title: Deterministic Redteam Evaluation Baseline
date: 2026-12-28
updated: 2026-12-28
type: reference
status: active
tags:
  - pane-management
  - redteam
  - governance
  - reference
---

# Deterministic Redteam Evaluation Baseline

Canonical, tangible evaluation baseline shared by the **Worker**, **Redteam**, and **Reference Monitor** across Tier 1 Peer-Brains runs (`pane-management`). Its purpose is to eliminate subjective severity debates, sandbox-vs-host false failures, and moving goalposts so all three roles converge on the exact same Goal Contract.

## 1. Single Shared Check Matrix (`C1..Cn`)

Every run that includes an independent red-team or evaluator brain MUST declare one numbered, binary Check Matrix (`C1..Cn`) inside `contract.json` (`completion_condition`) and bind both the Worker and Redteam Session Briefs to it.

Each check row specifies four fields:
1. **`id`**: `C1`, `C2`, ..., `Cn`.
2. **`invariant`**: concrete requirement grounded in the approved Gate 2 design, Gate 3 plan, or `WORKFLOW.md`.
3. **`check`**: deterministic pass/fail verification (command + exit code, or exact disk/anchor invariant).
4. **`owner`**: `worker` or `monitor-host`.

**Ownership rule:**
- Redteam evaluates **only** `worker`-owned checks (`C1..Ck`) and never fails a Worker on `monitor-host` checks (such as uncommitted `HEAD` for Lane A `release_preflight.py --check-release`, host `.claude/skills/` projection sync, or documented Seatbelt sandbox denials). Redteam may list `monitor-host` items separately under a non-blocking `Monitor-owned pending` note.
- Worker builds to `C1..Ck`, Redteam audits `C1..Ck`, and Monitor verifies `C1..Cn`.

## 2. Objective Severity Rubric

Every red-team finding MUST be classified into exactly one severity level using binary criteria—never taste, style preference, or speculative hypotheticals:

| Severity | Binary Criteria (at least one must hold) | Verdict Effect |
| --- | --- | --- |
| **`HIGH`** | (1) Security, privacy, or vault-boundary breach (`D2`/`D6`, secret/token leak, mutation outside `write_envelope`), (2) falsified `E3` claim against live disk or test output, (3) violation of an approved constitutional or Gate 2 invariant without an owner-approved amendment, or (4) unrecoverable data or upgrade corruption. | **Blocking (`FAIL`)** |
| **`MED`** | (1) Failure of any `worker`-owned check in `C1..Cn`, (2) concrete functional/logic defect demonstrated on an in-contract input, (3) fail-open gap on a required fail-closed guard, or (4) violation of the active `WORKFLOW.md` gate contract (Gate 2, Gate 3, or Gate 5). | **Blocking (`FAIL`)** |
| **`LOW`** | Cleanup, edge-case hardening beyond contract scope, minor fidelity improvement, or cosmetic polish that does **not** fail any `C1..Cn` check and does not break any contract invariant. | **Non-blocking** (does not block `PASS`; logged for follow-up) |
| **`OUT_OF_SCOPE`** | Critique belonging to a different phase (e.g., demanding unit-test micro-code during Gate 2 Design), an explicit `out_of_scope` item, or a `monitor-host` check. | **Excluded** (not counted as a finding) |

`PASS` requires **`0` verified `HIGH`** and **`0` verified `MED`**.

## 3. Mandatory `E3` Reproducer Gate

Every `HIGH` or `MED` finding MUST include all four structured fields:

1. **`rule_violated`**: exact `C1..Cn` ID or approved design/plan/workflow clause violated.
2. **`anchor`**: exact `path:line`, heading, or symbol in the target artifact.
3. **`reproducer`**: concrete command + minimal input + observed failing output, or exact verbatim conflicting disk quotes.
4. **`minimal_fix`**: smallest change that turns the `reproducer` from `FAIL` to `PASS`.

A `HIGH` or `MED` claim missing any of these four fields, or whose reproducer cannot be reproduced on disk, is mechanically downgraded to `NON_BLOCKING (UNVERIFIED)` and cannot block `PASS`.

## 4. Phase-Scoped Audit Wall

Redteam MUST evaluate only invariants belonging to the active gate:

- **Gate 2 (Design):** Architecture, ownership boundaries, schema/lifecycle invariants, trade-offs, risks, and open questions. Never block on unauthored implementation code or unit-test helper names.
- **Gate 3 (Plan):** Conformance to approved Gate 2 design, `WORKFLOW.md` Gate 3 task completeness (one goal, exact target paths, Baseline Test-First check or auditable waiver, deterministic verification command, revert strategy, `work/verification/` evidence path, one Ultimate Goal), live disk anchor accuracy, and scope wall. Never block because production code is not yet edited.
- **Gate 5 (Implementation):** Actual diff against approved Gate 3 plan, fresh test reproduction, revert-to-red mutation checks, regressions, and release sterility/parity.

## 5. No-Moving-Goalposts Convergence & Dispute Protocol

1. **Round 1 (Full Audit):** Audit all `worker`-owned checks in `C1..Cn` and lock the blocking set `B1 = {all verified HIGH and MED findings}`.
2. **Round 2 (Closure-Only Verification):** Verify **only** (a) closure of every item in `B1` with fresh evidence, and (b) any new regression introduced by the Round 1 -> Round 2 diff that violates `C1..Cn`. Never promote an unchanged Round 1 `LOW` into a Round 2 `MED`, and never introduce new requirements outside `C1..Cn` and the R1 -> R2 diff.
3. **Round Cap & Zero-Debate Resolution:** Target convergence within 2 rounds (hard cap `max_rounds: 3`). When Monitor disagrees with a `HIGH`/`MED` classification, Monitor never debates in prose; Monitor executes the finding's `reproducer` directly (`E3`):
   - If the `reproducer` fails on disk as claimed and maps to `HIGH`/`MED` under Section 2 -> Monitor dispatches remediation to Worker immediately without contesting Redteam.
   - If the `reproducer` passes on disk or hits `OUT_OF_SCOPE` / `monitor-host` -> Monitor sends the direct `E3` output once to Redteam to reclassify; if still deadlocked, Monitor escalates once to the Owner via `REC-n` with both primary anchors side by side.
