---
host: antigravity
tier: 2
source: SRC-2026-12-14-07
status: active
---

# Tier 2 Host Adapter — Google Antigravity Desktop App & IDE

Load this card only when `harness-aware` confirms Google Antigravity Desktop App/IDE and the owner has explicitly requested a Tier 2 team.

## Required Lifecycle Surface

Verify all four native tools before spawning:
1. `define_subagent`
2. `invoke_subagent`
3. `send_message`
4. `manage_subagents`

If any of the four tools is unavailable, do not run Tier 2 Antigravity dispatch; fall back honestly to Solo or Tier 3 sequential execution (`enforcement_achieved = honor`).

## Spawn, Model, and Workspace Rules

- **Session Brief:** Put the complete 100% English Session Brief in `SystemPrompt` on `define_subagent`. Define and invoke each brain once (`Role` is an API differentiation label only, never a static role schema).
- **Model selection:** `Model` must use only the live-supported enum `inherit | flash_lite | flash | pro`. Any non-`inherit` choice must be approved with the roster. Never pass Herdr model IDs.
- **Workspace & write tools:**
  - Read-only brains: `Workspace=inherit` and `EnableWriteTools=false`.
  - Approved writer brains: `Workspace=share` or `Workspace=branch` and `EnableWriteTools=true`.
  - Workspace isolation is **not** per-path write enforcement. Serialize writers whenever they share a mutable workspace.

## Addressing, Waits, Recovery, and Shutdown

- Store the returned `conversationId` as the canonical handle and reuse it via `send_message` (`Recipient`) for follow-ups, counterevidence, and rebuttals.
- Rely on reactive system wakeup notifications; never poll with `sleep` loops.
- On timeout, lost reply, or uncertain state, inspect `manage_subagents` (`Action="list"`) and attempt same-ID recovery before replacing a brain.
- Stop only run-owned IDs via `manage_subagents` (`Action="kill"`). Use `kill_all` only when 100% of active IDs belong to this run.
- Audit the full change set across every writer workspace before integration and make no persistence or cleanup claim beyond directly observed results.

## Honest Advisory Disclosure

- `write_envelope = advisory`
- `enforcement_achieved = harness-allowlist` **only** when an observed effective tool or workspace access restriction is actually enforced for that brain (such as `EnableWriteTools=false` on a read-only brain, never a `Workspace=share|branch` mode label alone when write tools remain unrestricted); otherwise report `honor`. Never claim per-path write leases, OS sandboxing (`sandbox-exec`), a separate Reference Monitor, or standalone Gate 5 approval.
