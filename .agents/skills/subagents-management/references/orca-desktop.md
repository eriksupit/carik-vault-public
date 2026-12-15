---
host: orca-desktop
tier: 2
source: SRC-2026-12-14-11
boundary_source: SRC-2026-12-14-10
status: active
---

# Tier 2 Host Adapter — Orca Desktop Orchestration

Load this card only when `harness-aware` confirms an enclosing Orca Desktop session (`ORCA_CLI_COMMAND`, `ORCA_STRUCTURED_SESSION=1`, `ORCA_TERMINAL_HANDLE`, `ORCA_ENVIRONMENT`, or `ORCA_DEV_REPO_ROOT`) outside verified Tier 1 Herdr, and the owner has explicitly requested a Tier 2 team. Never infer Orca host authority merely from globally installed Orca skills.

## Required Runtime Surface

1. Resolve `<ORCA>` from `$ORCA_CLI_COMMAND` if set, `orca-dev` if `ORCA_DEV_REPO_ROOT` is set, `orca-ide` on Linux outside an Orca terminal, else `orca`.
2. Load version-matched live syntax via `<ORCA> skills get orchestration` before dispatching.
3. Verify live runtime operations (Orca `1.4.299` syntax):
   - `worker-start --environment local --spec-file <path> --worktree current|new-child --agent <agent> [--model <id> [--effort <level>]] --keep-open --json`
   - `send --to dispatch:<dispatch_id> --subject <text> --body-file <path>` (and `reply` via `--body-file <path>`)
   - `worker-list` / `worker-show --dispatch <dispatch_id>` (scoped to this run's IDs only)
   - `worker-read --dispatch <dispatch_id> --source auto`
   - Native wake on end turn
   - `worker-stop --dispatch <dispatch_id>` / `worker-release --dispatch <dispatch_id>` / `worker-abandon`

## Dispatch, Worktree, and Syntax Rules

- **Strict argument discipline:** Use only verified provider `--model` IDs and `--effort` levels; `--effort` requires `--model`; never pass `--model` or `--effort` when reusing an existing `--terminal`. On Orca `1.4.299`, `worker-show`, `worker-read`, `worker-stop`, and `worker-release` require `--dispatch <dispatch_id>` (not a positional worker ID), and `send` requires both `--to dispatch:<dispatch_id>` and `--subject <text>`.
- **Runtime socket access:** In sandboxed subshells where reading `~/Library/Application Support/orca/orca-runtime.json` fails with `EPERM`, `orca orchestration` commands require unsandboxed host-authorized execution (`BypassSandbox: true`).
- **Forbidden shell patterns:** Never use heredocs (`<<`), here-strings (`<<<`), raw terminal substitution, or `sleep` polling loops. Always pass multiline briefs and replies through `--spec-file` / `--body-file`.
- **Identity & worktrees:** Record dispatch, task, run, and worker handle IDs. `--worktree current` inherits the active Orca workspace (e.g., `~/orca/workspaces/<repo>/<workspace>`); use it for read-only brains or a sole approved writer. Use `--worktree new-child` for parallel writers with disjoint advisory `write[]` bounds and audit full diffs per worktree before integration.

## Fault Handling & `orca bot` Boundary

- **`EPERM` discipline:** `EPERM` on Orca runtime access (such as `orca-runtime.json`) is not proof of a dead Orca runtime. Never bypass permissions without explicit authorization or restart Orca. Use an authorized unsandboxed runtime call or a proven, authorized read-only engine-native fallback; otherwise fall back to Solo/Tier 3 or stop and report `BLOCKED` if Orca Orchestration was explicitly required.
- **`orca bot` boundary (`SRC-2026-12-14-10`):** `orca bot` is persistent cross-session external automation governed by `orca-bots`, never a Tier 2 run worker (`worker-start`). Bot dispatch, connectors, and bot probing are out of scope for `subagents-management`. As of `2026-12-15`, the separate `orca bot --offer` probe remains **BLOCKED** (`orca bot list --json` returned `ok: true`, `bots: []`, `unreachable: []`); per `orca-bots`, empty `bots` requires a copy-ready spec for Orca UI `+ New bot` with zero automatic bot creation or `--offer` retry.

## Honest Advisory Disclosure

- `write_envelope = advisory`
- `enforcement_achieved = honor` for in-workspace per-path leases (workspace-outside sandbox read denial observed under `--worktree current` does **not** prove in-workspace per-path write isolation). Report `harness-allowlist` only where an observed Orca worktree/runtime boundary actually restricts workspace access, never for per-path write leases or from a worktree flag or runtime `EPERM` alone. No OS sandbox (`sandbox-exec`), no separate Reference Monitor, and no standalone Gate 5 approval.

## Partial Live Observation (2026-12-15)

- **Status retained:** `active` (full `live-verified` upgrade held pending the two unmet criteria below). Sanitized self-contained summary of the owner-executed, Reference Monitor-verified Orca ADE `1.4.299` probe (`ORCA_APP_VERSION=1.4.299`, `ORCA_STRUCTURED_SESSION=1`, `--environment local --worktree current --agent antigravity --keep-open --json`; local-only git-ignored factory record: `work/verification/2026-12-15-subagents-management-wave2-prb-probes.md`, not required to resolve in a fresh clone).
- **Directly observed (`worker-start` + `send`/native-wake cycle):** All 8 orchestration subcommands confirmed via `orca skills get orchestration` (`worker-start`, `worker-list`, `worker-show`, `worker-read`, `send`, `worker-stop`, `worker-release`, `worker-abandon`); live syntax confirmed `--dispatch <dispatch_id>` on `worker-show`/`worker-read`/`worker-stop`/`worker-release` and `send --to dispatch:<dispatch_id> --subject <text> --body-file <path>`; correlated `run_id`, `task_id`, `dispatch_id`, and `worker_id`; turn-1 native wake `READY`, `worker-list`, `worker-show --dispatch`, `worker-read --dispatch --source auto`, turn-2 `send --body-file` with native wake `DONE`/`worker_done` (`outcome: succeeded`), `worker-stop --dispatch`, and `worker-release --dispatch` (`terminalState: released`, `liveness: exited`).
- **Observed runtime & boundary nuances:** All `orca orchestration` calls required unsandboxed execution (`BypassSandbox: true`) because sandboxed subshells hit `EPERM` reading `orca-runtime.json`. `--worktree current` inherited the active Orca workspace (`~/orca/workspaces/carik-vault-public/Carik`); a read outside that workspace returned `Operation not permitted`, while in-workspace per-path leases remain `enforcement_achieved = honor`. The separate `orca bot --offer` surface remains `BLOCKED` (`orca bot list --json` returned `ok: true`, `bots: []`, `unreachable: []`).
- **Unmet criteria holding `status: active`:** (1) `git status --ignored --short` was captured in `Documents/carik-vault-public` (the checkout the worker could not read) rather than as a full pre/post baseline and diff inside the active Orca worktree (`~/orca/workspaces/carik-vault-public/Carik`); (2) `reply --body-file` was not explicitly invoked (only `send --body-file` and native `DONE`/`worker_done` wake were exercised, and the 8 listed orchestration subcommands include `send`, not `reply`); (3) parallel `--worktree new-child` writers were not exercised.
