---
name: pane-management
description: >-
  Coordinate multi-pane sandboxed Herdr teams (omp, pi, agy) with disjoint write boundaries, file-post reporting, and monitor-verified closure. Use when the owner says "siapkan pane", "atur pane", "buat tim pane", or "teardown pane".
---

# pane-management

## Purpose

Coordinate spawning, dispatching, report verification, write-boundary auditing, and teardown for sandboxed multi-agent teams inside Herdr (`HERDR_ENV=1`) on macOS using OS-enforced `sandbox-exec`. All mechanics run via `.agents/skills/pane-management/scripts/` so the supervisor strictly coordinates while every worker operates inside disjoint OS-enforced write boundaries.

## Procedure

1. **Locate local scripts and verify platform.** Set `PM=".agents/skills/pane-management"` at the repository root. Confirm `HERDR_ENV=1` and macOS `sandbox-exec` availability; if unavailable, stop and report.
2. **Read the active handoff pair and pick a short prefix.** Inspect the highest-priority active pair in `handoff/` and derive a concise `<prefix>` so every `<prefix>-<role>` stays within 32 chars (`^[a-z][a-z0-9_-]{0,31}$`).
3. **Design and validate the roster with `--dry-run`.** Select roles from `references/roster-archetypes.md` (max 8 sub-agents, 4 per tab; only `integrator` may and must own `.git/`; all Gemini `gemini-*` models must run on engine `agy`, never `omp`/`pi`). Validate with zero side effects:
   ```bash
   jq -n '<roster JSON>' | bash "$PM/scripts/spawn-team.sh" --dry-run -
   ```
   Fix every validation error until `ROSTER OK`, present the roster table to the owner, and hold spawn until explicit owner approval.
4. **Spawn the team and run handshakes.** After explicit owner approval, run:
   ```bash
   jq -n '<approved roster JSON>' | bash "$PM/scripts/spawn-team.sh" -
   ```
   The script writes `roster.json`, `run.env`, `baseline.tsv`, role cards, sandbox profiles, and `pane-map.md`. It launches each agent under `sandbox-exec` and sends the initial handshake in English. The default `PM_DENY_HERDR_SOCK=1` denies outbound Unix sockets under the Herdr config directory and denies reads and writes to the `PANE_MANAGEMENT_STATE` inbox.
5. **Verify one `READY` post per launched worker.** From the repository root, run `python3 -B "$PM/scripts/doorbell-broker.py" "$prefix" --post-budget "$post_budget"` outside the worker sandbox. Use the run's approved post budget and an `fswatch` executable on `PATH`. Workers publish immutable `.json` files by atomic rename into `.agents/sessions/runs/<prefix>/<name>/posts/`. A readiness post has `status: "READY"`, `position_change: true`, and an English `body`. Verify the actual file referenced by each pointer. Once all verified workers have reported, stand by for owner dispatch.
6. **Delegate, audit write boundaries, and tear down.** Dispatch tasks in 100% English via `herdr agent prompt` to each owning pane. Before declaring any work unit solid, run:
   ```bash
   bash "$PM/scripts/audit-writes.sh" <state_dir>/roster.json
   ```
   Require exit `0` and independent `DONE` review posts. After all work completes, use `closure-gate.py` from the Reference Monitor to validate and record `DONE`, `BLOCKED`, or `ABANDONED`. It writes `terminal.flag` after wiping only that run's host cache. Close the team panes with `bash "$PM/scripts/teardown-team.sh" <state_dir>/roster.json`.

**DEPRECATED: legacy inbox reporting.** `report.sh` and `record-report.sh` remain executable for live pre-cutover sessions. Set `PM_DENY_HERDR_SOCK=0` explicitly when spawning a legacy team. New teams use `posts/`, `doorbell-broker.py`, and `closure-gate.py`; do not give default workers the legacy inbox mandate.

## Rules & Boundaries

- **Tier 2 Constitutional Language Policy:** Write all role cards, handshakes, task dispatches, reports, and other inter-agent communication in English. Direct conversation with the owner follows the owner's active language (Tier 3).
- **Supervisor contract:** the supervisor **coordinates only** and must never manually edit/create/delete project files, write handoffs/logs, or run mutating Git/GH commands (`add`, `commit`, `push`, `merge`, `gh pr create/merge`). All edits belong to worker panes or this skill's scripts.
- **Disjoint write boundaries:** no two agents may share or nest write paths; `.git/` belongs exclusively to `integrator`; read-only agents use `write: []`.
- **Verify worker checkpoint paths before dispatch:** when a task names a worker checkpoint, confirm that its path is covered by the worker's `write` list in `roster.json`. Read-only workers (`write: []`) may still write reports in their own run directory.
- **Never delete functional scripts** (`spawn-team.sh`, `report.sh`, `record-report.sh`, `audit-writes.sh`, `teardown-team.sh`) or reference templates in this skill directory.
- **Approval gates:** never spawn panes before owner approval of the roster, and never send `/bootstrap` or task dispatches before owner authorization.

## Output & Verification

1. Setup phase: `spawn-team.sh --dry-run -` prints `ROSTER OK`, `spawn-team.sh -` exits `0`, and one `READY` post is verified per launched worker.
2. Closure phase: `audit-writes.sh <state_dir>/roster.json` exits `0` with zero write-boundary violations.
3. Deliver readiness or audit summaries concisely (≤6 lines for initial readiness) in the owner's active language.
