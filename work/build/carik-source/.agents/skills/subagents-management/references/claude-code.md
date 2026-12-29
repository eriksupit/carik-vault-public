---
host: claude-code
tier: 2
source: SRC-2026-12-14-09
status: active
---

# Tier 2 Host Adapter — Claude Code (CLI & Desktop Code Tab — Advisory Public Edition)

Load this card only when `harness-aware` confirms Claude Code — either Code CLI (`CLAUDECODE`) or the Claude Desktop **Code tab** (`CLAUDE_CODE_DESKTOP_APP_VERSION` when exposed) — outside verified Tier 1 Herdr, and the owner has explicitly approved a Tier 2 team. Never load this card for Claude Desktop Cowork.

## Required Lifecycle Surface

Require **both** native tools on either Code surface before spawning:
1. `Agent`
2. `SendMessage`

If either `Agent` or `SendMessage` is unavailable (including in Claude Desktop Cowork), do not run Tier 2 dispatch; fall back honestly to Solo or Tier 3 sequential execution (`enforcement_achieved = honor`, `new chat` boundaries, zero multi-agent claims).

## Public Advisory-Only Execution Model

In the public Knowledge Work vault, Claude Code subagents run in **strictly advisory-only** mode (`write_envelope = advisory`, `enforcement_achieved = honor`). Public vaults do **not** ship project-scoped subagent hooks or per-brain path-lease enforcement scripts.

- **Single active writer:** On a shared Knowledge Work vault directory, allow **at most one active writer** at a time (including the coordinator) alongside any number of read-only research or review brains. Never claim per-path write leases or hook-enforced subagent isolation in this edition.
- **No `fork` for reviewers or authors:** Use fresh, minimal `Agent` context for blind initial positions. If a host offers `fork`, never assign a forked context as an independent reviewer or writer.
- **Model & effort:** Use only host-supported model aliases (`opus | sonnet | haiku | fable`) and effort levels approved with the roster.
- **Reactive addressing:** Record each returned runtime handle, reuse it via `SendMessage` for follow-ups and counterevidence, and wait for native completion notifications (never poll with `sleep` loops).

## Pre-Write Baseline & Full File Audit (Git-Free)

- Before spawning any writer brain, record the exact pre-write file list and content snapshot of target directories (for example `work/drafts/`, `work/concept/`, and `work/canon/`), plus `git status` if the vault uses Git.
- After every writer turn, inspect the actual written files and verify zero unintended edits outside approved `write[]` paths before synthesis. Return any out-of-scope or defective edit to its original author brain rather than silently overwriting it.
- Document host cancellation limits accurately; never claim process exit from turn completion or cancellation without direct observation.

## Honest Advisory Disclosure

- `write_envelope = advisory`
- `enforcement_achieved = honor` (strictly advisory-only in the public Knowledge Work edition; never claim hook-enforced per-path leases, `harness-allowlist` without direct host verification, OS sandboxing via `sandbox-exec`, a separate Reference Monitor, or owner-bypassing approval authority).

## Partial Live Observation (2026-12-15)

- **Status retained:** `active` (full `live-verified` certification remains held across Code CLI and Desktop builds). Self-contained summary of the owner-executed, Reference Monitor-verified probe on Claude Code Desktop `19.9903.1` **Code tab** (`CLAUDE_CODE_DESKTOP_APP_VERSION=19.9903.1`, `CLAUDE_CODE_ENTRYPOINT=claude-desktop`, not Cowork):
  - Both `Agent` and `SendMessage` confirmed live, with fresh non-fork spawns and same-handle `SendMessage` continuation in the active workspace.
  - Because effective tool restrictions and full end-to-end terminal outcomes were not independently verified at the host layer across builds — and public vaults operate without per-brain hook enforcement — every public Claude Code run discloses `write_envelope = advisory` and `enforcement_achieved = honor`, and Claude Desktop Cowork remains excluded (Tier 3 sequential fallback).
