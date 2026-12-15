---
host: orca-desktop
tier: 2
source: SRC-2026-12-14-11
boundary_source: SRC-2026-12-14-10
status: active
---

# Tier 2 Host Adapter — Orca Desktop Orchestration

Load this card only when `harness-aware` confirms an enclosing Orca Desktop session (`ORCA_CLI_COMMAND`, `ORCA_TERMINAL_HANDLE`, `ORCA_ENVIRONMENT`, or `ORCA_DEV_REPO_ROOT`) outside verified Tier 1 Herdr, and the owner has explicitly requested a Tier 2 team. Never infer Orca host authority merely from globally installed Orca skills.

## Required Runtime Surface

1. Resolve `<ORCA>` from `$ORCA_CLI_COMMAND` if set, `orca-dev` if `ORCA_DEV_REPO_ROOT` is set, `orca-ide` on Linux outside an Orca terminal, else `orca`.
2. Load version-matched live syntax via `<ORCA> skills get orchestration` before dispatching.
3. Verify live runtime operations:
   - `worker-start --environment local --spec-file <path> --worktree current|new-child --agent <agent> [--model <id> [--effort <level>]] --keep-open --json`
   - `send` / `reply` via `--body-file <path>`
   - `worker-list` / `worker-show` (scoped to this run's IDs only)
   - `worker-read --source auto`
   - Native wake on end turn
   - `worker-stop` / `worker-release` / `worker-abandon`

## Dispatch, Worktree, and Syntax Rules

- **Strict argument discipline:** Use only verified provider `--model` IDs and `--effort` levels; `--effort` requires `--model`; never pass `--model` or `--effort` when reusing an existing `--terminal`.
- **Forbidden shell patterns:** Never use heredocs (`<<`), here-strings (`<<<`), raw terminal substitution, or `sleep` polling loops. Always pass multiline briefs and replies through `--spec-file` / `--body-file`.
- **Identity & worktrees:** Record dispatch, task, run, and worker handle IDs. Use `--worktree current` for read-only brains or a sole approved writer; use `--worktree new-child` for parallel writers with disjoint advisory `write[]` bounds and audit full diffs per worktree before integration.

## Fault Handling & `orca bot` Boundary

- **`EPERM` discipline:** `EPERM` on Orca runtime access is not proof of a dead Orca runtime. Never bypass permissions or restart Orca. Use a read-only engine-native fallback only if proven and authorized within the chosen flow; otherwise fall back to Solo/Tier 3 or stop and report `BLOCKED` if Orca Orchestration was explicitly required.
- **`orca bot` boundary (`SRC-2026-12-14-10`):** `orca bot` is persistent cross-session external automation governed by `orca-bots`, never a Tier 2 run worker (`worker-start`). Bot dispatch, connectors, and bot probing are out of scope for `subagents-management`.

## Honest Advisory Disclosure

- `write_envelope = advisory`
- `enforcement_achieved = harness-allowlist` only where observed Orca worktree/runtime boundaries restrict workspace access (never per-path write leases); otherwise report `honor`. No OS sandbox (`sandbox-exec`), no separate Reference Monitor, and no standalone Gate 5 approval.
