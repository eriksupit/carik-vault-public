---
host: claude-code
tier: 2
source: SRC-2026-12-14-09
status: active
---

# Tier 2 Host Adapter — Claude Code (CLI & Desktop Code Tab)

Load this card only when `harness-aware` confirms Claude Code — either Code CLI (`CLAUDECODE`) or the Claude Desktop **Code tab** (`CLAUDE_CODE_DESKTOP_APP_VERSION` when exposed) — outside verified Tier 1 Herdr, and the owner has explicitly requested a Tier 2 team. Never load this card for Claude Desktop Cowork.

## Required Lifecycle Surface

Require **both** native tools on either Code surface before spawning:
1. `Agent`
2. `SendMessage`

If either `Agent` or `SendMessage` is unavailable, do not run Tier 2 dispatch; fall back honestly to Solo or Tier 3 sequential execution.

## Spawn, Fork, Model, and Workspace Rules

- **Independent initial positions:** Default to fresh/minimal `Agent` context for blind initial positions. Record the returned runtime ID, reuse it via `SendMessage`, and await completion notifications (no sleep polling).
- **`fork` boundary:** `fork` inherits parent context, model, and tools, ignores `model` overrides, and is strictly advisory read-only with empty `write[]` and `effects[]`. Never assign a `fork` brain as reviewer or author.
- **Model & effort:** Use only supported model aliases (`opus | sonnet | haiku | fable`) and host-permitted effort levels approved with the roster.
- **Worktree isolation:** `isolation: "worktree"` is a workspace-separation feature, not per-path write proof.

## Wave 1 Scope & Integrity Boundaries

- **Wave 1 prohibitions:** Do not require `carik-brain-read` or `carik-brain-write` definitions, `agent_id` hook leases, or parallel authoring protected by them. Do not create or sync `.claude/agents/` definitions or matcher settings in Wave 1.
- **Advisory authoring:** Any author path is explicitly advisory, permits at most one active writer on a shared tree, and requires full diff and direct test audits before integration.
- **Cancel/exit honesty:** Document host response and cancellation limits accurately; never claim process exit from turn completion or cancellation without direct evidence.

## Honest Advisory Disclosure

- `write_envelope = advisory`
- `enforcement_achieved = harness-allowlist` only when observed host tool or worktree isolation restricts access (and never as per-path lease proof); otherwise report `honor`. No OS sandbox (`sandbox-exec`), no separate Reference Monitor, and no standalone Gate 5 approval.
