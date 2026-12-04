---
description: Record, list, review, or close local vault incident rules using the incident skill (with direct SKILL.md read fallback when no Skill tool exists).
---

# /incident

Invoke the **`incident`** skill via the Skill tool when available. If your AI runtime has no Skill tool, read `.agents/skills/incident/SKILL.md` directly and follow every step under `## Procedure`.

Supported modes:
- `list` — list active incidents reconciled against `.agents/incidents/`.
- `review INC-NNNN` — inspect an incident record and flag any index drift.
- `close INC-NNNN` — close and archive an active incident after owner confirmation.
- New intake — record a new incident rule (`rule_only` by default; optional technical predicate only on explicit request).
- Bare `/incident` — ask the owner which mode they want before making changes.

$ARGUMENTS
