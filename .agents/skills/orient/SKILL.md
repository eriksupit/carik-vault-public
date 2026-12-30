---
name: orient
description: >-
  Run unified first-run vault setup on first contact (no Orientation completed marker in .agents/Context.md) or /orient: core governance read, harness-aware 9-aspect fit, .agents/agent-identity.md micro-interview, owner-persona execution, and enum-only Context logging (100% Python-free). Use when the owner says "orient", "pahami vault ini", "onboard", or "kenali vault ini".
---

# orient

## Purpose

Serve as the single **100% Python-free Thin Orchestrator** for first-run vault setup (when no `Orientation completed` marker exists in `.agents/Context.md`) or explicit `/orient` re-invocation. Establishes both permanent pillars — **Agent Identity** (`.agents/agent-identity.md`) and **Agent's World** (workspace governance, `.agents/harness/<host>.md`, and optional `PERSONA-PEMILIK.md`) — through one mandatory 5-task sequence with zero agent-side skip and zero rule duplication.

## Procedure

Execute all 5 tasks strictly in order. The agent must never unilaterally skip Tasks 1–4 before logging Task 5; owner sovereignty is preserved through explicit approval and decline/skip rights inside Tasks 2–4.

1. **Task 1 — Core Governance & Workspace Read (`core=verified`).**
   - Detect environment (`generated` if `work/WORKFLOW.md` exists, else `harness`) and capture short Git HEAD (`git rev-parse --short HEAD`, or `no-git` if unavailable).
   - Read canonical files in order without skipping or guessing from memory: `SCOPE.md` → `README.md` → `WORKFLOW.md` → `AGENTS.md` → `.agents/Memory.md` → heading index (`## `) and newest entries of `.agents/Context.md` and `.agents/Lessons.md` → `.agents/Incidents.md` (plus applicable active records under `.agents/incidents/`, never `archive/`) → domain layer (`work/WORKFLOW.md` and `docs/design/README.md` for `generated`, or `profiles/*/profile.json` for `harness`) → highest-priority active pair in `handoff/` if resuming.
   - Pass the 11-item `file:line`-cited comprehension check against live disk files (re-read any item missing a live citation): (1) canonical cross-agent instruction source and ban on competing sources of truth; (2) bootstrap reading order before substantive work; (3) required `.obsidian` identity files that must remain valid JSON; (4) isolated Git rules, banned staging forms, and enforcing hook; (5) required YAML frontmatter for agent-created Markdown notes; (6) mandatory owner-approved gate between research and implementation planning; (7) `raw-kb/SOURCES.md` location and separation of raw evidence from synthesis; (8) distinct roles of `.agents/Context.md`, `.agents/Lessons.md`, and `.agents/Memory.md`; (9) active environment type (`generated` vs `harness`) plus its stages or profiles; (10) three-tier language policy and prose style guide location; (11) purpose of `.agents/skills/` and authority hierarchy across governance files. If core files are unreadable, halt and report the blocker instead of logging completion.
2. **Task 2 — Host Detection & Environment Fit (`harness=fit-recorded|healed|detected-readonly|already-fit`).**
   - Open `.agents/skills/harness-aware/SKILL.md` directly (or invoke `harness-aware` via Skill tool when available) and execute Steps 1–6 (load **only one** matching host card from `references/`).
   - Continue into the read-only 9-aspect inspection under `## Explicit fit` without writing any files yet.
   - Build and compare normalized candidate `.agents/harness/<host>.md` against any existing file: if unchanged, perform **zero writes** and record `already-fit`; if absent or changed, present a concise summary of the 9-aspect findings and proposed per-file changes and request **explicit per-change owner approval** before any write ("a request to inspect is not consent to write"). Apply only approved allowlisted changes and verify readback (`healed` if repairs were applied, `fit-recorded` if only the host record was written), or write nothing on decline (`detected-readonly`).
3. **Task 3 — Agent Identity Micro-Interview -> `.agents/agent-identity.md` (`agent_identity=configured|declined-by-owner|already-configured`).**
   - Check `.agents/agent-identity.md` first: if a valid regular non-symlink file (`<= 1024` bytes, valid UTF-8, `type: agent-identity` frontmatter) already exists, summarize the configured agent name and default Tier 3 language in one sentence and keep it unchanged (`already-configured`) unless the owner asks to update it. If it is a symlink or invalid/oversized, refuse to overwrite blindly, disclose the defect, and ask for explicit owner confirmation before replacing or skipping.
   - When absent or update is requested, ask up to 3 lightweight skippable questions 1-per-turn (accept combined answers if the owner provides multiple items in one reply): (Q1) default Tier 3 conversation language for chat and user artifacts (`SCOPE.md`, `work/`, `notes/`); (Q2) agent name (defaults to `Carik`); (Q3) optional 1–2 sentence communication tone/greeting (skippable, or `"Default"`).
   - Immediately reject any password, PIN, ID, card/bank number, or API key without quoting or saving it, and never store `PERSONA-PEMILIK.md` fields in `.agents/agent-identity.md`.
   - Preview the exact proposed file (`type: agent-identity`, `schema_version: 1`, `updated: YYYY-MM-DD`, `# Agent Identity`, and exact H2 sections `## Agent Name`, `## Default Conversation Language`, `## Communication Tone & Greeting`; UTF-8, LF + trailing newline, `<= 1024` bytes) and wait for explicit owner approval. Confirm non-symlink, write, and verify readback (`configured`), or write nothing if the owner declines (`declined-by-owner`).
4. **Task 4 — Owner Persona Execution (`owner_persona=configured|declined-by-owner|already-configured|blocked-gitignore|deferred-active-session|blocked-git-ignore-proof`).**
   - Open `.agents/skills/owner-persona/SKILL.md` directly (sole procedural source of truth; never duplicate its rules) and run its fail-closed sequence: Stage 1 `.gitignore` prerequisite (`blocked-gitignore` if unreadable or missing `PERSONA-PEMILIK.md` / `backup-*.zip`, never editing `.gitignore`); Stage 2 active-recording deferral via `.agents/sessions/active.json` (`deferred-active-session`); metadata-only existing-file check (`already-configured` if present and kept, or route to Stages 5–6 on explicit update/delete request); verbatim privacy notice + explicit opt-in/decline right (`declined-by-owner` if declined); Stage 3 Git ignore proof when `.git` exists (`blocked-git-ignore-proof` if unproven); Stage 4 1-question-per-turn create with approval and readback (`configured`).
5. **Task 5 — Log `Orientation completed` & Declarative Greeting.**
   - Verify Tasks 1–4 all hold valid closed outcome enums. Append one concise entry at the bottom of `.agents/Context.md` (if absent, report before creating):
     ```markdown
     ## [YYYY-MM-DD] Orientation completed
     - orient passed for env=<harness|generated>, HEAD <sha>; core=verified, harness=<status>(<host>), agent_identity=<status>, owner_persona=<status>.
     ```
   - Log closed outcome enums only — never copy or paraphrase any `PERSONA-PEMILIK.md` content into `.agents/Context.md`. Read back the tail of `.agents/Context.md` to confirm persistence, then close declaratively in the configured Tier 3 language introducing the agent by name and stating readiness per `SCOPE.md`.

## Rules & Boundaries

- **Zero agent-side skip:** Never skip Tasks 2, 3, or 4 before logging `Orientation completed`; only explicit owner decline or a fail-closed prerequisite may close a task without writing.
- **No competing authority & no duplication:** Never answer Task 1 from memory, never duplicate `harness-aware` or `owner-persona` rules here, and treat `.agents/agent-identity.md` strictly as passive preference (never overrides `AGENTS.md` or Tier 1/2 English rules).
- **Idempotent re-runs:** On Session 2+ when `Orientation completed` exists, do not auto-run `/orient`; `AGENTS.md` static pointers hydrate `.agents/harness/<host>.md`, `.agents/agent-identity.md`, and `PERSONA-PEMILIK.md` automatically. On explicit `/orient` re-invocation, re-read Task 1 live, skip already-configured interviews and unchanged files with zero writes (`already-fit`, `already-configured`), and log one updated audit line.
- **100% Python-free:** Works natively across all CLI and desktop harnesses with or without a Skill tool, Python, Git, or terminal.

## Output & Verification

1. Tasks 1–4 completed in order with verified `file:line` citations for Task 1 and valid closed outcome enums for Tasks 2–4 (zero unapproved writes, zero persona leakage).
2. `## [YYYY-MM-DD] Orientation completed` with the enum summary is verified at the bottom of `.agents/Context.md` by readback.
3. Declarative closing summary in the configured Tier 3 language introducing the agent, confirming setup status and environment type, and referencing `SCOPE.md`.
