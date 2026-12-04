---
description: Run first-contact vault orientation via the orient skill (with direct SKILL.md read fallback when no Skill tool exists), reading canonical files in order and logging Orientation completed.
---

# /orient

Invoke the **`orient`** skill via the Skill tool when available. If your AI app lacks a Skill tool, read `.agents/skills/orient/SKILL.md` directly and follow every step under `## Procedure`.

Workflow summary (100% Python-free):
1. Read canonical files in order: `SCOPE.md` → `README.md` → `WORKFLOW.md` → `AGENTS.md`, followed by `.agents/Memory.md`, the heading index and newest entries of `.agents/Context.md` and `.agents/Lessons.md`, `.agents/Incidents.md` (and any applicable active records under `.agents/incidents/`), plus `writing-style/prose-writing-style.md` and `raw-kb/SOURCES.md`.
2. Verify all 9 governance points internally against the live files (cite `file:line` in chat only if the owner explicitly asks).
3. Append `## [YYYY-MM-DD] Orientation completed` at the bottom of `.agents/Context.md`.

$ARGUMENTS
