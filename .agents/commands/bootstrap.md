---
description: Resume work from the highest-priority active handoff pair in handoff/ using the bootstrap skill (with direct SKILL.md read fallback when no Skill tool exists).
---

# /bootstrap

Invoke the **`bootstrap`** skill via the Skill tool when available. If your AI runtime has no Skill tool, read `.agents/skills/bootstrap/SKILL.md` directly and follow every step under `## Procedure`.

Workflow summary:
1. Resolve the highest-priority actionable pair (`handoff/INITIAL-PROMPT-*.txt` and `handoff/HANDOFF-<same-suffix>.md`) ranked by `(priority, YYYY-MM-DD, HHMMSS)`, excluding terminal pairs (`completed`, `superseded`, `archived`), via `resolve_handoff.py --root "$PWD"` or the 100% Python-free manual fallback.
2. Validate matching suffixes, valid `.md` YAML frontmatter, and identical literal `## Goal` blocks.
3. Read `SCOPE.md`, `.agents/Memory.md`, the heading index plus newest entries of `.agents/Context.md` and `.agents/Lessons.md`, and `.agents/Incidents.md` (plus any applicable active records under `.agents/incidents/`).
4. Reconcile all actionable handoffs (`active` and `queued`) against live disk state, `.agents/Context.md`, and `git log`, then begin the first owner-authorized task.

$ARGUMENTS
