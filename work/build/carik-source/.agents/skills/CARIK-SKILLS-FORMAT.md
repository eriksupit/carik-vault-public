---
title: Carik Skills Format — Canonical Local Skill Specification
date: 2026-11-22
updated: 2026-12-26
type: specification
status: active
tags:
  - carik-skills-format
  - local-skills
  - specification
  - carik-vault
---

# Carik Skills Format — Canonical Local Skill Specification

This document defines the sole formatting and empirical authoring standard for local skills under `.agents/skills/` in **Carik Vault Public** and all derived vaults.

## 1. Identity & Design Basis

- **Base pattern:** Adopts the minimal file-first pattern with **6 Mandatory Carik Format Rules** and **5 Empirical Authoring Patterns** — zero proprietary YAML fields and zero `agents/openai.yaml` boilerplate.
- **Canonical location:** Placed directly at `.agents/skills/CARIK-SKILLS-FORMAT.md`, alongside `.agents/skills/README.md` and `.agents/skills/manifest.json`. Because it is a file rather than a subdirectory containing `SKILL.md`, `scan_store()` in `scripts/skill_store.py` never treats it as a skill entry.

## 2. Six Mandatory Carik Skills Format Rules

1. **Lean file-first structure:** Exactly one `SKILL.md` per skill folder and `0` `agents/openai.yaml` files. Create `scripts/` or `references/` subdirectories only when functionally used.
2. **Consistent naming:** Skill folder names use lowercase `kebab-case` (at most 64 characters), and the frontmatter `name` value must match the folder name verbatim.
3. **Pure 2-field YAML frontmatter (Agent Skills open spec):** Contains exactly two keys:
   - `name`: exact match to the skill folder name.
   - `description`: at most 400 characters, written in concise English, with optional natural user trigger phrases.
   - **Never** add extra frontmatter keys (`format`, `carik_version`, `disable-model-invocation`, `icon`, `color`, `paths`, `title`, `date`, `tags`, etc.) so skills remain cross-harness compliant and compatible with `scripts/sync-skills.py` promotion gates (`--check`).
4. **Uniform 4-section body:** Opens with one `# <skill-name>` heading followed by exactly 4 sections in clear, concise English (system language; Indonesian domain data/examples remain Indonesian inside `id-prose`):
   - `## Purpose`
   - `## Procedure`
   - `## Rules & Boundaries`
   - `## Output & Verification`
5. **Progressive Enhancement principle:** The primary path in `## Procedure` must run fully using native Python-free text file operations so it works in both lay-user GUIs and CLI/ADE runtimes. Helper scripts (`python3`, shell CLI, or local binaries) are optional and fail-open. Task-local `EPHEMERAL` skills created under `.agents/sessions/runs/<run>/<brain>/scratch/skills/` are never auto-discovered, run any helper script only inside the separate monitor-launched `net:none` runner (scratch + per-brain `tmp` + `/dev/null` only), and must pass `CANDIDATE` validation and `python3 -B scripts/sync-skills.py --check` before promotion as `<vault>-<skill>`.
   - **Narrow runtime-specific exception:** `pane-management` (Herdr + macOS `sandbox-exec`) and `deepseek-runner` (DeepSeek Harness) are meaningful only in their target runtimes, so their primary paths may invoke those runtime scripts; outside those runtimes they fail safely without side effects. `pane-management` ships in the lay-user public package only as an optional macOS Herdr progressive enhancement, while `deepseek-runner` never ships in the lay-user public package.
6. **Self-containment & openness:** Zero dependency on global directories (`~/.agents/`, `~/.claude/`, etc.), `publish_user: false` in `.agents/skills/manifest.json` for local skills, and zero dependency on the Obsidian desktop app as an execution runtime.

## 3. Five Empirical Authoring Patterns

Every local skill should earn its instruction tokens by encoding behavior a model does not already supply reliably on its own:

1. **Carik-specific contracts & checkable outputs:** Specify concrete vault paths, YAML frontmatter fields, status enums, explicit approval hold points, and verifiable output structures rather than generic advice or abstract reminders.
2. **Explicit failure-mode guards:** State concrete prohibitions for real observed failure modes — for example, never echo secret values even while refusing to store them, never promote a conditional proposal's prerequisite into a follow-up task, and never add unstated scope or missing-data fallback clauses.
3. **Zero internal duplication & distribution-safe references:** Keep one source of truth per rule. Never duplicate multi-row governance tables across skills or hardcode document section numbers that differ across the factory, derived vaults, and public participant packages; write concise self-sufficient summaries when a rule must remain readable standalone.
4. **Owner-language output templates:** Describe reply headings, summaries, and declarative closers as *"in the owner's language"* rather than hardcoding English boilerplate labels that leak verbatim into Indonesian replies.
5. **Empirical behavioral verification (Python-free primary path):** Before finalizing a new or revised skill, verify behavior on 2–3 representative cases plus at least 1 fresh held-out case not used during drafting, confirming zero regressions and a lean instruction/answer token footprint. On factory or CLI hosts that can isolate a no-skill run, compare against no-skill to confirm **concrete lift over no-skill**; this comparison is **optional / fail-open** when the host GUI loads skills automatically and cannot isolate a no-skill run (on lay-user vaults, running 1 ready-to-paste trigger plus 1 fresh held-out scenario satisfies the behavioral check).

## 4. Ready-to-Copy Canonical Template

```markdown
---
name: <skill-name-kebab-case>
description: >-
  <Concise one-sentence English summary of what the skill does and when to use it.>
---

# <skill-name-kebab-case>

## Purpose

Explain the concrete Carik problem this skill solves and when the agent must invoke it.

## Procedure

1. Primary step using native file reads/writes (100% Python-free, works in both lay-user GUIs and CLI/ADE) with exact target paths, fields, or status enums.
2. Concrete, ordered, verifiable follow-up steps including explicit owner approval hold points where mutations occur.
3. (Optional fail-open) Helper script path when `python3` or the required CLI is available; skip cleanly without hard failure when absent.

## Rules & Boundaries

- Concrete failure-mode prohibitions (e.g., never echo secrets even when refusing, never invent unstated tasks/formats/fallback clauses, never duplicate external governance tables or brittle section numbers).
- Mandatory links to safety guards (e.g., `vault-boundary-guard.py`, `anti-sycophancy`, `recommend`) and prohibition on auto-installing software, depending on global directories, or requiring Obsidian desktop as a runtime.

## Output & Verification

1. Concrete deliverable with checkable structure (headings and declarative closer in the owner's language).
2. Deterministic verification evidence checked before claiming completion (file readback, structural check, representative + held-out behavior check, or optional script output).
```

## 5. Deterministic Verification Checklist

Every new or updated skill must pass all checks before completion:

- [ ] Exactly one `SKILL.md` in `.agents/skills/<skill-name>/` and `0` `agents/openai.yaml` files.
- [ ] YAML frontmatter contains exactly 2 keys: `name` and `description`.
- [ ] `name` matches the folder name verbatim (`kebab-case`, `<= 64` chars).
- [ ] `description` is `<= 400` characters.
- [ ] Single H1 `# <skill-name>` and exactly 4 H2 sections in order: `## Purpose`, `## Procedure`, `## Rules & Boundaries`, `## Output & Verification`.
- [ ] Primary procedure is Python-free; any helper scripts are optional and fail-open.
- [ ] Encodes concrete Carik contracts and explicit failure-mode guards without duplicating multi-row tables or hardcoding brittle section numbers.
- [ ] Output headings and declarative closers adapt to the owner's language (no hardcoded English boilerplate leaking into Indonesian replies).
- [ ] Behavior verified on representative cases plus at least 1 fresh held-out case (confirming concrete lift over no-skill on hosts that support isolated runs; optional/fail-open to 1 ready-to-paste trigger + 1 fresh held-out scenario on auto-loading GUIs) with zero regressions and lean token footprint.
- [ ] Zero references to removed skills or global directories.
- [ ] When Python is available, `python3 scripts/sync-skills.py --check` exits with `errors=0`.

## 6. Single Source of Truth for `create-carik-skill`

`create-carik-skill` must reference `.agents/skills/CARIK-SKILLS-FORMAT.md` directly as the **single canonical format and authoring specification** without duplicating its rules or template.
