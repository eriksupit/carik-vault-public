---
title: Carik Vault Local Skill Store
date: 2026-11-23
updated: 2026-12-14
type: documentation
status: active
tags:
  - carik-vault
  - skills
  - portability
---

# Carik Vault Local Skill Store

`.agents/skills/` stores **43 portable local skills** (40 Python-free skills plus 3 optional local-tool/Python skills: `pdf-read`, `pdf-ocr`, and macOS Herdr `pane-management`) that travel with the vault folder to any computer or AI application with zero dependency on global installs.

## Format Standard (`CARIK-SKILLS-FORMAT.md`)

Every skill in this directory follows **[CARIK-SKILLS-FORMAT.md](CARIK-SKILLS-FORMAT.md)**: pure 2-field YAML frontmatter (`name` and `description <= 400` chars), `# <skill-name>` heading, exactly 4 uniform sections (`## Purpose`, `## Procedure`, `## Rules & Boundaries`, `## Output & Verification`) in clear, concise English, Python-free primary path, `0` `agents/openai.yaml` files, and `publish_user: false` in `manifest.json`.

To create a new custom skill for your workflow, use the `create-carik-skill` skill.

## Roster of 43 Public Skills & 5 Quick Commands

- **Daily Lay-User Workflows (14):** `guided-goal`, `browsing`, `split-task`, `notulen`, `remember`, `show-visual`, `discuss`, `create-presentation`, `task-dashboard`, `backup-drive`, `create-carik-skill`, `update-carik`, `owner-persona`, `harness-aware`.
- **Knowledge Work (6):** `plain-language`, `restate-goal`, `catch-up`, `reframe-problem`, `sharpen-brief`, `test-premise`.
- **Core Reasoning Levers (5):** `clarify`, `brave`, `confidence`, `recommend`, `simplify`.
- **Integrity & Execution (4):** `anti-sycophancy`, `define-goal`, `debate`, `incident`.
- **Python-Free Session Continuity (6):** `bootstrap`, `closing`, `handoff`, `session-log`, `orient`, `scratchpad`.
- **Indonesian Language & Open Formats (3):** `id-prose`, `markdown`, `canvas`.
- **Media & Documents (3):** `pdf-read`, `pdf-ocr`, `make-pdf`.
- **Non-Coding Delegation (2):** `subagents-management`, `pane-management`.
- **Quick commands (`../commands/`, 5 files):** `bootstrap.md`, `incident.md`, `orient.md`, `owner-persona.md`, `sepakat-atau-debat.md`.

Keep this directory canonical. Codex Desktop uses `$guided-goal` (Project). Claude Code uses `/guided-goal` after owner-approved `harness-aware fit` creates regular copies under `.claude/skills/`. Cowork plugin upload is owner-only; ChatGPT Work does not provide the same Project picker.

If your AI app lacks an automatic skill loader, open `.agents/skills/<skill-name>/SKILL.md` directly and follow its `## Procedure`.
