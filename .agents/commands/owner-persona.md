---
description: Create, update, or delete the optional root PERSONA-PEMILIK.md profile using the owner-persona skill (with direct SKILL.md read fallback when no Skill tool exists).
---

# /owner-persona

Invoke the **`owner-persona`** skill via the Skill tool when available. If your AI runtime has no Skill tool, read `.agents/skills/owner-persona/SKILL.md` directly and follow every step under `## Procedure`.

Workflow summary:
1. Select mode (create, update, or delete), verify the `.gitignore` prerequisite for create/update (explicit delete bypasses it without reading contents), and defer if session recording is active.
2. Run the privacy-first, one-question-per-turn interview (displaying the verbatim privacy notice first and proving Git ignore before first write) or run bounded-read in-place update or delete.
3. Verify regular non-symlink file `<= 1024` bytes (`type: owner-persona`) on create/update, file absence on delete, and zero persona leakage into continuity files.

$ARGUMENTS
