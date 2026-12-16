# Host-neutral Session Brief

Use only with an installed, verified workflow and explicit owner approval. These are brief presets, not new agent types. Choose one per assignment:

- **read:** Inspect primary sources and report evidence. No edits or side effects.
- **write:** Produce and verify the specified deliverable only inside the approved write boundary. Return the diff and test evidence. No implicit Git or external authority.
- **redteam:** Use the read preset as an independent non-author. Challenge the stated completion condition with evidence and report findings, not edits.

## Brief to fill

- Brain ID and objective:
- Goal Contract (Objective, Completion condition, Evaluator, Out of scope, Ultimate goal):
- Locally verified `skills[]`, evidence paths and scope:
- `write[]` (empty for read/redteam), `effects[]`, actual enforcement and limits:
- Confirm `READY` and bounds before execution. Return `DONE` with evidence or `BLOCKED` with the missing fact. No takeover or further delegation.

## Adapter boundaries (not part of the emitted brief)

Where the factory Claude adapter is installed, preserve `CANONICAL_AGENT_TYPES = {"carik-brain-read", "carik-brain-write"}`; redteam uses read. Only the corresponding `.claude/agents/carik-brain-read.md` and `.claude/agents/carik-brain-write.md` are eligible for missing-file restoration under the factory/app-build fit policy. Participant vaults require neither file and never create them. Codex, Antigravity and Orca file-based roles are `unsupported` unless verified live or established by official documentation. Inline briefs do not prove role-file support.

The ignored `.pi/agents/supervisor.md` is composed with third-party taskplane, not a Carik role. Record it as `unsupported` or `owner-action` on Pi. Never edit, delete, copy or emit that identity or legacy role headings.
