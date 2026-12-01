---
name: architect
description: >-
  Design code architecture before implementation via five phases: Ground, Sketch types and module boundaries, Owner Approval gate, Implement, and Scrap on repeated friction. Use when the owner says "rancang arsitektur", "architect ini", "sketsa kontrak kode", or "desain modul dulu".
---

# architect

## Purpose

Guide the main agent or supervisor to design code architecture contracts — caller usage, core data types, function signatures, and module boundaries — before writing full implementations, and define objective criteria for when to discard and redesign (*Scrap*) instead of patching symptoms. Runs 100% Python-free and cross-harness with zero dependency on external plugins or hardcoded models.

## Procedure

1. **Phase A — Ground (Understand the real system and precedents).**
   - For existing code: read the affected subsystems, data flows, and historical rationale directly; naming files without tracing real runtime behavior is not grounding.
   - For new builds (*greenfield*) or non-trivial architecture: research real architectural precedents (proven open-source repositories, official docs, RFCs/post-mortems) via `browsing` to study patterns, anti-patterns, trade-offs, and licenses, and register sources in `raw-kb/SOURCES.md`.
2. **Phase B — Sketch (Write contracts before bodies).**
   - Start from caller usage (*caller usage first*), then derive core data types, function signatures, module boundary maps, and `not implemented` stubs or pseudocode.
   - For high-trade-off decisions, stress-test competing shapes adversarially via `debate` and close on one recommended sketch via `recommend` (`>98%`).
3. **Phase C — Agree (Mandatory owner approval gate).**
   - Present the contract sketch, rationale, and trade-offs in a concise Summary-First brief to the owner.
   - Hold implementation until the owner explicitly approves. Treat owner shape corrections as fresh Phase A evidence and revise the sketch before writing code.
4. **Phase D — Implement (Fill bodies per contract).**
   - Replace stubs and pseudocode with real implementation conforming to the approved sketch, then verify deterministically (typecheck, automated tests, build).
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

1. Contract sketch (caller usage, data types, signatures, module map) and selection rationale are recorded and owner-approved before implementation starts.
2. Every external precedent source consulted is registered in `raw-kb/SOURCES.md`.
3. After Phase D, all deterministic checks (typecheck, tests, build) pass and any contract deviations are either resolved cleanly or re-entered via Phase E.
