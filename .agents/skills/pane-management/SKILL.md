---
name: pane-management
description: >-
  Coordinate multi-pane sandboxed Herdr teams (omp, pi, agy) via spawn-team.sh, report.sh, record-report.sh, audit-writes.sh, and teardown-team.sh with disjoint write boundaries. Use when the owner says "siapkan pane", "atur pane", "buat tim pane", or "teardown pane".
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
   The script writes `roster.json`, `run.env`, `baseline.tsv`, role cards (`roles/<name>.md`), sandbox profiles (`sandbox/<name>.sb`), and `pane-map.md`, launches each agent under `sandbox-exec`, and sends the English initial handshake (`references/handshake-templates.md`).
5. **Verify inbound reports (`READY n/n`).** Every worker reports strictly in English via `bash "$PM/scripts/report.sh" <supervisor-pane> <name> "STATUS: <DONE|BLOCKED|NEEDS_CONTEXT> — <summary>"`. The supervisor verifies the durable inbox via:
   ```bash
   bash "$PM/scripts/record-report.sh" --inbox <state_dir>/roster.json
   ```
   Self-heal any stuck pane (read pane, resend, or `teardown-team.sh` + respawn) until `READY n/n`, then stand by for owner dispatch.
6. **Delegate, audit write boundaries, and tear down.** Dispatch tasks in 100% English via `herdr agent prompt` to each owning pane. Before declaring any work unit solid, run:
   ```bash
   bash "$PM/scripts/audit-writes.sh" <state_dir>/roster.json
   ```
   (must exit `0`, paired with independent `STATUS: DONE` review/audit reports). After all work completes, close the team with `bash "$PM/scripts/teardown-team.sh" <state_dir>/roster.json`.

## Rules & Boundaries

- **Tier 2 Constitutional Language Policy (Mandatory 100% English Inter-Agent Protocol):** All inter-agent communication — including `pane-management` role cards, initial handshakes, task delegation prompts, `report.sh` status reports, and single-pane agent-to-subagent prompts/reports — **MUST be conducted strictly in English**. Only direct conversation with the owner mirrors the owner's active language (Tier 3).
- **Supervisor contract:** the supervisor **coordinates only** and must never manually edit/create/delete project files, write handoffs/logs, or run mutating Git/GH commands (`add`, `commit`, `push`, `merge`, `gh pr create/merge`). All edits belong to worker panes or this skill's scripts.
- **Disjoint write boundaries:** no two agents may share or nest write paths; `.git/` belongs exclusively to `integrator`; read-only agents use `write: []`.
- **Verify Worker Checkpoint paths before dispatch:** when a multi-step task brief names `.agents/sessions/workers/<worker>-<slug>.md`, confirm that path is covered by the worker's `write` list in `roster.json` before dispatching; read-only agents (`write: []`) report solely via `report.sh`.
- **Never delete functional scripts** (`spawn-team.sh`, `report.sh`, `record-report.sh`, `audit-writes.sh`, `teardown-team.sh`) or reference templates in this skill directory.
- **Approval gates:** never spawn panes before owner approval of the roster, and never send `/bootstrap` or task dispatches before owner authorization.

## Output & Verification

1. Setup phase: `spawn-team.sh --dry-run -` prints `ROSTER OK`, `spawn-team.sh -` exits `0`, and `record-report.sh --inbox` reaches `READY n/n`.
2. Closure phase: `audit-writes.sh <state_dir>/roster.json` exits `0` with zero write-boundary violations.
3. Deliver readiness or audit summaries concisely (≤6 lines for initial readiness) in the owner's active language.
