---
name: architect
description: >-
  Design code architecture before implementation via five phases: Ground, Sketch types and module boundaries, Owner Approval gate, Implement, and Scrap on repeated friction. Use when the owner says "rancang arsitektur", "architect ini", "sketsa kontrak kode", or "desain modul dulu".
---

# architect

## Purpose

Guide the main agent or peer brain to design code architecture contracts — caller usage, core data types, function signatures, and module boundaries — before writing full implementations, and define objective criteria for when to discard and redesign (*Scrap*) instead of patching symptoms. Runs 100% Python-free and cross-harness with zero dependency on external plugins or hardcoded models.

## Procedure

1. **Phase A — Ground (Understand the real system and precedents).**
   - For existing code: read the affected subsystems, data flows, and historical rationale directly; naming files without tracing real runtime behavior is not grounding.
   - For new builds (*greenfield*) or non-trivial architecture: research real architectural precedents (proven open-source repositories, official docs, RFCs/post-mortems) via `browsing` to study patterns, anti-patterns, trade-offs, and licenses, and register sources in `raw-kb/SOURCES.md`. Record traceable live primary facts and premises (**Research-First**) before sketching.
2. **Phase B — Sketch (Write contracts before bodies).**
   - Start from caller usage (*caller usage first*), then derive core data types, function signatures, module boundary maps, and `not implemented` stubs or pseudocode.
   - Specify the baseline test or behavioral check alongside the contract sketch (expected failing or pre-edit baseline result and `work/verification/` evidence path, or record the narrow auditable waiver for purely cosmetic/copy/doc edits with zero behavioral/runtime effect or spikes lacking a cheap local test target).
   - For high-trade-off decisions, stress-test competing shapes adversarially via `debate` and close on one recommended sketch via `recommend` (full-comparison `E3` primary evidence).
3. **Phase C — Agree (Mandatory owner approval gate).**
   - Present the contract sketch, rationale, and trade-offs in a concise Summary-First brief to the owner.
   - Hold implementation until the owner explicitly approves. Treat owner shape corrections as fresh Phase A evidence and revise the sketch before writing code.
4. **Phase D — Implement (Fill bodies per contract).**
   - **Baseline Test-First & Review-Finding Regression Rule:** capture the failing or pre-edit baseline check on unchanged code **before** replacing stubs or modifying production code (for known defects or review findings, derive a regression test from the reproducer input first and capture observed FAIL output in `work/verification/` before fixing; ban vacuous-pass fixtures and never weaken assertions to fit broken code; skip only under a recorded narrow auditable waiver).
   - Replace stubs and pseudocode with real implementation conforming to the approved sketch, then rerun the exact matched deterministic checks (typecheck, automated tests, build) and record before/after comparison evidence.
   - Never hide contract deviations; surface any unexpected parameter or boundary requirement explicitly to decide whether the sketch needs revision.
5. **Phase E — Scrap (Discard and redesign on patterned friction).**
   - Scrap the sketch and return to Phases A–B when a **pattern** of friction emerges: repeated similar workarounds across sites, type escape hatches (`any`, repeated casts) needed just to compile, callers forced to know abstraction internals, or $\ge 2$ Phase D deviations of the same shape.
   - Subtract unnecessary complexity first before redesigning from first principles.

## Rules & Boundaries

- Phase C (*Agree*) is always mandatory (*Human-Sovereign*); never jump straight into large implementations without owner approval.
- Never bind the workflow to proprietary plugins, hardcoded model names, or global directories; operate solely via vault text files and local skills (`browsing`, `debate`, `recommend`, `anti-sycophancy`).
- Never cargo-cult reference architectures without verifying context fit and licensing.
- Execution truth remains governed by deterministic verification tools, never intuition alone.

## Output & Verification

1. Traceable primary facts, contract sketch (caller usage, data types, signatures, module map), baseline test/check (or recorded narrow auditable waiver), and selection rationale are recorded and owner-approved before implementation starts.
2. Every external precedent source consulted is registered in `raw-kb/SOURCES.md`.
3. After Phase D, matched before/after baseline comparison evidence and all deterministic checks (typecheck, tests, build) pass, and any contract deviations are either resolved cleanly or re-entered via Phase E.
