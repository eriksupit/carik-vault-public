---
host: chatgpt-work
tier: 2
source: SRC-2026-12-14-08
status: active
---

# Tier 2 Host Adapter — ChatGPT Work (`collaboration` Surface)

Load this card only when `harness-aware` confirms ChatGPT Work with the live `collaboration` surface and the owner has explicitly requested a Tier 2 team. Never load this card for standard ChatGPT Desktop chats or Codex CLI.

## Required Lifecycle Surface

Verify the live `collaboration` tool surface before spawning:
1. `spawn_agent`
2. `list_agents`
3. `send_message` (active agent only)
4. `followup_task` (resume idle agent on the same target)
5. `wait_agent` (reactive update or timeout)
6. `interrupt_agent` (ends the current turn; does **not** prove process exit)

If the `collaboration` surface is absent or permissions are revoked mid-run, do not spawn; freeze and reconcile any in-flight work, then fall back honestly to Solo or Tier 3 sequential execution.

## Spawn, Context, and Writer Rules

- **Blind initial positions:** Use `fork_turns="none"` with minimal context so each brain forms an independent position before peer exchange.
- **Identity tracking:** Record `task_name` (which served directly as the handle with no separate ID on the observed Codex Desktop `collaboration` surface), handle (if exposed), and attempt number for every brain.
- **Model & effort:** Use the host-selected model and effort; never hardcode model slots or assume unlisted model flags.
- **Single active writer:** On any shared workspace or state, allow **at most one active writer** at a time (including the coordinator). Do not infer write-tool locks or per-path write enforcement.
- **Boundary parity:** Never assume local hook enforcement in standard ChatGPT Desktop or ChatGPT Work, and never transfer ChatGPT Work assumptions to Codex CLI.

## Waits, Interrupts, and Reconciliation

- Use `wait_agent` for reactive completion/timeout handling; never poll with `sleep` loops.
- Use `send_message` for an active brain and `followup_task` to resume an idle brain on the same target.
- Treat `interrupt_agent` as turn cancellation only; inspect `list_agents` and workspace diffs before claiming quiescence or closing a brain.

## Honest Advisory Disclosure

- `write_envelope = advisory`
- `enforcement_achieved = honor` (no write-tool or per-path enforcement is inferred on the `collaboration` surface, even on full 6-tool lifecycle pass). No OS sandbox (`sandbox-exec`), no separate Reference Monitor, and no standalone Gate 5 approval.

## Partial Live Observation — Codex Desktop Surface Only (2026-12-15)

- **Status retained:** `active` for `chatgpt-work` because **ChatGPT Work** product branding and host equivalence remain unconfirmed (the card activation gate requires verified ChatGPT Work). Sanitized self-contained summary of the owner-executed, Reference Monitor-verified probe on the host that self-identified as **Codex Desktop** (`collaboration` surface; local-only git-ignored factory record: `work/verification/2026-12-15-subagents-management-wave2-prb-probes.md`, not required to resolve in a fresh clone).
- **Observed Codex Desktop `collaboration` surface-only results (6/6 tools exercised):**
  - All 6 tools (`list_agents`, `spawn_agent`, `wait_agent`, `followup_task`, `send_message`, `interrupt_agent`) were available and exercised live.
  - `spawn_agent` (`fork_turns: "none"`) returned `task_name` path (e.g., `/root/lifecycle_probe`) as the handle with **no separate ID**.
  - `wait_agent` (`timed_out: false`) delivered turn-1 `READY` (skill loading self-reported), and `followup_task` resumed the idle brain on the same target.
  - `send_message` while active returned without error, with **no observed brain acknowledgment** before `interrupt_agent`.
  - `interrupt_agent` returned `previous_status: running` and final `list_agents` reported `interrupted` (no inspection result returned); this proves **turn cancellation only** without proving process exit.
  - Pre/post `git status --ignored --short` matched byte-for-byte — status parity only, **not** full workspace content reconciliation (especially inside ignored paths).
  - `write_envelope = advisory` and `enforcement_achieved = honor` (always `honor` even on a full 6-tool lifecycle pass).
