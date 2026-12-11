---
title: Carik Skills Format — Canonical Local Skill Specification
date: 2026-11-22
updated: 2026-12-11
type: specification
status: active
tags:
  - carik-skills-format
  - local-skills
  - specification
  - carik-vault
---

# Carik Skills Format — Canonical Local Skill Specification

This document defines the sole formatting standard for local skills under `.agents/skills/` in **Carik Vault Public** and all derived vaults.

## 1. Identity & Design Basis

- **Base pattern:** Adopts the minimal file-first pattern with **5 Mandatory Carik Adaptations** — zero proprietary YAML fields and zero `agents/openai.yaml` boilerplate.
- **Canonical location:** Placed directly at `.agents/skills/CARIK-SKILLS-FORMAT.md`, alongside `.agents/skills/README.md` and `.agents/skills/manifest.json`. Because it is a file rather than a subdirectory containing `SKILL.md`, `scan_store()` in `scripts/skill_store.py` never treats it as a skill entry.

## 2. Six Mandatory Carik Skills Format Rules

1. **Lean file-first structure:** Exactly one `SKILL.md` per skill folder and `0` `agents/openai.yaml` files. Create `scripts/` or `references/` subdirectories only when functionally used.
2. **Consistent naming:** Skill folder names use lowercase `kebab-case` (at most 64 characters), and the frontmatter `name` value must match the folder name verbatim.
3. **Pure 2-field YAML frontmatter (Agent Skills open spec):** Contains exactly two keys:
   - `name`: exact match to the skill folder name.
   - `description`: at most 400 characters, written in concise English, with optional natural user trigger phrases.
   - **Never** add extra frontmatter keys (`format`, `carik_version`, `disable-model-invocation`, `icon`, `color`, `paths`, `title`, `date`, `tags`, etc.) so skills remain cross-harness compliant and compatible with `scripts/sync-skills.py` promotion gates (`--check`).
4. **Uniform 4-section body:** Opens with one `# <skill-name>` heading followed by exactly 4 sections in clear, concise English (Tier 1 system language; Indonesian domain data/examples remain Indonesian inside `id-prose` and `anti-translationese`):
   - `## Purpose`
   - `## Procedure`
   - `## Rules & Boundaries`
   - `## Output & Verification`
5. **Progressive Enhancement principle:** The primary path in `## Procedure` must run fully using native Python-free text file operations so it works in both lay-user GUIs and CLI/ADE runtimes. Helper scripts (`python3`, shell CLI, or local binaries) are optional and fail-open. Task-local `EPHEMERAL` skills created under `.agents/sessions/runs/<run>/<brain>/scratch/skills/` are never auto-discovered, run any helper script only inside the separate monitor-launched `net:none` runner (scratch + per-brain `tmp` + `/dev/null` only), and must pass `CANDIDATE` validation and `python3 -B scripts/sync-skills.py --check` before promotion as `<vault>-<skill>`.
   - **Narrow runtime-specific exception:** `pane-management` (Herdr + macOS `sandbox-exec`) and `deepseek-runner` (DeepSeek Harness) are meaningful only in their target runtimes, so their primary paths may invoke those runtime scripts; outside those runtimes they fail safely without side effects. Neither ships in the lay-user public package.
6. **Self-containment & openness:** Zero dependency on global directories (`~/.agents/`, `~/.claude/`, etc.), `publish_user: false` in `.agents/skills/manifest.json` for local skills, and zero dependency on the Obsidian desktop app as an execution runtime.

## 3. Ready-to-Copy Canonical Template

```markdown
---
name: <skill-name-kebab-case>
description: >-
  <Concise one-sentence English summary of what the skill does and when to use it.>
---

# <skill-name-kebab-case>

## Purpose

Explain the operational goal of the skill, the problem it solves, and when the agent must invoke it.

## Procedure

1. Primary step using native file reads/writes (100% Python-free, works in both lay-user GUIs and CLI/ADE).
2. Concrete, ordered, verifiable follow-up steps.
3. (Optional fail-open) Helper script path when `python3` or the required CLI is available; skip cleanly without hard failure when absent.

## Rules & Boundaries

- Hard constraints, prohibitions, and mandatory links to other skills or safety guards (e.g., `vault-boundary-guard.py`, `anti-sycophancy`, `recommend`).
- Prohibition on auto-installing software or depending on global directories or Obsidian as a runtime.

## Output & Verification

1. Concrete deliverable handed to the owner or written to the target file.
2. Deterministic verification evidence checked before claiming completion (file readback, structural check, or optional script output).
```

## 4. Deterministic Verification Checklist

Every new or updated skill must pass all checks before completion:

- [ ] Exactly one `SKILL.md` in `.agents/skills/<skill-name>/` and `0` `agents/openai.yaml` files.
- [ ] YAML frontmatter contains exactly 2 keys: `name` and `description`.
- [ ] `name` matches the folder name verbatim (`kebab-case`, `<= 64` chars).
- [ ] `description` is `<= 400` characters.
- [ ] Single H1 `# <skill-name>` and exactly 4 H2 sections in order: `## Purpose`, `## Procedure`, `## Rules & Boundaries`, `## Output & Verification`.
- [ ] Primary procedure is Python-free; any helper scripts are optional and fail-open.
- [ ] Zero references to removed skills or global directories.
- [ ] `python3 scripts/sync-skills.py --check` exits with `errors=0`.

## 5. Single Source of Truth for `create-carik-skill`

`create-carik-skill` must reference `.agents/skills/CARIK-SKILLS-FORMAT.md` directly as the **single canonical format specification** without duplicating its rules or template.
