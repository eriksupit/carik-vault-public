---
title: "Creative Law: {{PROJECT_NAME}}"
date: {{DATE}}
updated: {{DATE}}
type: creative-law
status: draft
tags:
  - {{PROJECT_NAME}}
  - creative-law
  - product-vision
  - creative-sovereignty
  - core-architecture
---

# Creative Law: {{PROJECT_NAME}}

> **Authority:** Owner Decision (Supreme Sovereign Authority).
> **Scope:** Supreme product principles, vision, design philosophy, and system behavior for `{{PROJECT_NAME}}`. This is the Single Source of Truth (SSOT) for product concept, interaction rules, and invariant boundaries. Detailed technical implementation lives in design documents (`docs/design/`).

---

## 1. Creative Sovereignty & Anti-Document-Worship

1. **Documents Serve the Product (*No Document Worship*):**
   Working documents (`work/research/`, `docs/design/`, `docs/plans/`, `work/implementation-plan/`) are soft law — records of the latest decision, never bureaucratic instruments used to reject new owner direction.
2. **Mandatory Adaptation Cascade:**
   When the owner introduces a new direction or revises the concept, the agent must not defend obsolete document consistency. The agent must map technical consequences proactively (*"this change affects X, Y, Z — here is the execution path"*), never invoke old docs as a veto.
3. **Presumption of Correctness for Owner Decisions:**
   The owner's product direction and aesthetic/functional choices carry a presumption of correctness. Agent responses focus on architectural feasibility, concrete risk identification, and precision execution.
4. **Logical Challenge Gate:**
   The agent challenges a direction only when it violates physical security boundaries, corrupts user data integrity, or contradicts an absolute system invariant. State the objection once with logical evidence; the owner's subsequent decision is final.

---

## 2. Product Paradigm (Ready to Define)

*This section is refined collaboratively during concept discussions inside the vault:*

### 2.1 What `{{PROJECT_NAME}}` Is
[Core product definition, primary value proposition, and essential application/service function]

### 2.2 What `{{PROJECT_NAME}}` Is Not
[Explicit non-goals and boundaries kept out of scope to preserve product focus]

### 2.3 Three Pillars of User Experience
1. **Pillar 1:** [Primary interaction principle]
2. **Pillar 2:** [Architectural reliability principle]
3. **Pillar 3:** [Transparency and user control principle]

### 2.4 Architectural Philosophy: Human-Sovereign, File-First, Intelligence-First Agentic Harness Architecture
`{{PROJECT_NAME}}` operates under these 11 core principles:
1. **Two Axes:** The Authority Axis (Owner -> `CARIK-CHARTER.md` -> `CREATIVE-LAW.md` -> `AGENTS.md` -> `WORKFLOW.md`) is strictly separated from the Runtime Axis (Vault + Durable Memory <- Harness <- Agent <- Skills <- Optional Tools/Scripts/Hooks).
2. **Owner Sovereignty & File-First:** The vault remains complete on disk as open plain-text files independent of any single app; harnesses connect agents to the vault strictly within the owner's mandate.
3. **Layered Governance:** `CARIK-CHARTER.md` (FOA & ROM), `CREATIVE-LAW.md` (vision & invariants), `AGENTS.md` (project system instructions), `WORKFLOW.md` (stages & gates).
4. **Reasoning, Anti-Sycophancy, & No Option Menus:** Every evaluation and proposal passes through `anti-sycophancy` and produces one best recommendation backed by `E3` primary-evidence verification (`confidence`) and full-comparison `E3` verification (`recommend`), with zero uncalibrated percentages, zero unguided option menus, and declarative closers.
5. **Intelligence-First Coding Boundary:** Agent intelligence leads engineering substance; execution facts (compiler, typecheck, tests, build, Class C guards) are verified deterministically.
6. **Hooks, Scripts, & Controlled Self-Healing:** Class A natural-language regex hooks are removed; Class B is diagnostic (`exit 0`); Class C is physical safety (fail-closed). Broken tooling is diagnosed and adapted with owner approval without weakening Class C guards.
7. **Five Continuity Layers:** Semantically triggered discussion scratchpads (`.agents/sessions/`), sourced durable memory (`.agents/Memory.md` + `.agents/memory/`), session logs (`Context.md` & `Lessons.md`), meeting minutes (`notes/meeting-minutes/`), and handoffs (`handoff/`).
8. **Multi-Agent Orchestration & Worker Checkpoints:** Single-agent first, role separation, disjoint write boundaries, bidirectional verification (zero blind trust), single voice to owner, worker-scoped self-healing, strict scope isolation, and concise worker checkpoints in `.agents/sessions/workers/` for multi-step tasks.
9. **Work Rhythm Anchors:** Goal Contract, Design-Before-Code, and reasoning-driven Summary-First discipline.
10. **Dialectical Circuit Breaker:** After two repeated errors on the same issue or an owner complaint, halt solo iteration and convene `debate` with a mandatory Red-Team seat.
11. **Initial Skepticism (*No Blind Greenfield*):** For new builds or non-trivial architecture, follow `grill-with-docs` -> `to-prd` -> real architectural precedent research (`browsing`, registered in `raw-kb/SOURCES.md`) -> contract sketches (`architect`) -> explicit owner approval.

---

## 3. Product Invariants

Absolute rules that no code implementation may violate:
1. **User Data Sovereignty:** User data and content are stored in open, portable formats free from proprietary vendor lock-in.
2. **Determinism & Behavioral Verification:** Every core business logic path must be backed by deterministic automated verification.
3. [Domain-specific invariants established during concept design]
