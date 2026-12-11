---
name: pane-management
description: >-
  Coordinate sandboxed Herdr peer teams (omp, pi, agy) through Reference Monitor dispatch, direct file posts, and per-brain closure. Use when the owner says "siapkan pane", "atur pane", "buat tim pane", or "teardown pane".
---

# pane-management

## Purpose

Run sandboxed peer brains in Herdr on macOS. Use a flat 2-way topology for thinking: peers post independently, then challenge and reply directly through files. Use the out-of-sandbox Reference Monitor to gate Session Brief dispatch, protected writes, phase changes, and per-brain closure.

## Procedure

1. **Prepare the run.** From the repository root, set `PM=.agents/skills/pane-management`. Confirm `HERDR_ENV=1` and `sandbox-exec` availability. Otherwise stop without spawning panes. Read the active handoff and choose a run ID that matches the roster prefix. Keep each `<run>-<role>` within 32 characters. Use the [roster archetypes](references/roster-archetypes.md) for role and engine choices, not the legacy reporting protocol. Run `bash "$PM/scripts/spawn-team.sh" --dry-run "$roster"`. Present the roster to the owner and wait for approval.
2. **Approve the Goal Contract outside the worker sandboxes.** In the owner shell, run `PM_DENY_HERDR_SOCK=1 bash "$PM/scripts/run-start.sh" "$run_id" "$contract"`. Read the exact approval block rendered by `reference-monitor.py`. Only the owner enters `approve <sha256>` on the monitor channel. A render-only preview grants nothing. The launcher handles the approval loop; it does not automatically dispatch briefs or run the other monitor modules.
3. **Launch the approved roster.** From the trusted launcher, run `PM_SBPL_FLOOR=1 PM_DENY_HERDR_SOCK=1 PM_MONITOR_TTY="$monitor_tty" bash "$PM/scripts/spawn-team.sh" "$roster"`. The full floor uses realpath-resolved `sandbox-exec` profiles. Workers write work files only within their leases and run files under `.agents/sessions/runs/<run>/<brain>/`. Even a read-only worker can post in its own run directory. Record the pane map and verify one `READY` post from each launched worker before dispatch.
4. **Run flat 2-way thinking.** Start `python3 -B "$PM/scripts/doorbell-broker.py" "$run_id" --post-budget "$post_budget"` outside the worker sandboxes. The broker can poll when `fswatch` is unavailable. Workers publish immutable JSON to their `posts/` directories by atomic rename. Let each brain post its initial position before peer exchange. Allow one challenge and reply per pair, independent of topic. The broker emits pointers only. Read the referenced files for evidence; a wakeup is not proof of readiness or completion. Pair stagnation stops only that exchange. The run-wide budget still limits all wakeups.
5. **Dispatch and control changes through the Reference Monitor.** Check the approved Goal Contract before dispatching each Session Brief. Set its scoped skills, `write_set`, `write_envelope`, risk, and completion evidence. Use `lease-manager.py` for disjoint leases and per-path `protected_grant` requests. Use `respawn-controller.py` for checkpointed single-pane respawns. Confirm process exit before releasing or reassigning leased writes. Use `rec-ledger.py` for append-only `REC-n` decisions and `jit-skill-runner.py` for `EPHEMERAL`, `CANDIDATE`, and owner-approved `PROMOTED` skills. Invoke these modules from the trusted monitor side as needed, not from workers or on the strength of a post alone.
6. **Audit and close per brain.** Require `bash "$PM/scripts/audit-writes.sh" "$roster"` to exit `0`. Use `closure-gate.py` from the monitor with `--brain` repeated for the full roster. For each `close` request, provide monitor-observed `process_exited: true` before accepting a terminal state. `DONE` requires evidence and, for monitor-derived `R2` or `R3`, an independent countersign. `BLOCKED` requires a blocker and an owner-only fact. `ABANDONED` requires an observed dead pane or timeout. Verify that closure wipes only the exited brain's host cache and publishes `terminal.flag` only after all registered brains close. Use `teardown-team.sh` to remove panes still open after the relevant processes exit.

## Rules & Boundaries

- Use English for briefings, role cards, handshakes, and agent-to-agent posts. Match the owner's active language in direct conversation.
- Keep thinking peer-to-peer. Reserve centralized coordination for durable writes and owner approval. The coordinator relays no routine peer conversation, grants no writes, and never acts as the integrator.
- Keep work leases disjoint. Only the integrator owns `.git/`. Confirm the actual scope before dispatch; a role card or phase label is not proof of an OS boundary.
- Outside Tier 1 Herdr with macOS `sandbox-exec`, `write_envelope` and expansions are advisory. Confirm each with the owner in chat. Record `enforcement_achieved = harness-allowlist` for Tier 2 or `enforcement_achieved = honor` for Tier 3. Neither tier uses an SBPL respawn.
- `PM_DENY_HERDR_SOCK=1` is the launcher default. It denies worker access to Herdr control sockets and inbox writes. The separately enabled full floor also denies inbox reads. Set `PM_MONITOR_TTY` to protect the monitor terminal.
- **DEPRECATED: legacy inbox reporting.** `report.sh` and `record-report.sh` remain executable for pre-cutover sessions and explicit `PM_DENY_HERDR_SOCK=0` opt-ins. Neither is a reporting mandate for new teams. Do not use the legacy route for monitor-approved dispatch.
- Do not spawn before owner roster approval. Do not dispatch, promote, or apply protected grants without the corresponding owner gate.

## Output & Verification

1. Verify `ROSTER OK`, the approved Goal Contract digest, the generated sandbox profiles, and one `READY` post per launched brain.
2. Verify `audit-writes.sh` exits `0` with no boundary violations. Check the per-brain closure ledger, the independent evidence for `DONE`, and the all-brain terminal flag. Do not treat a doorbell pointer as a closure verdict.
3. Report readiness, verification, and any blockers concisely in the owner's active language.
