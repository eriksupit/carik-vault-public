---
name: pane-management
description: >-
  Coordinate sandboxed Herdr peer brains (omp, pi, agy) through skill-based Session Briefs, Reference Monitor dispatch, flat 2-way file posts, and per-brain closure. Use when the owner says "siapkan pane", "atur pane", "buat tim pane", or "teardown pane".
---

# pane-management

## Purpose

Run equal, sandboxed peer brains in Herdr on macOS under the Peer-Brains `Session + Skills` paradigm. Define every brain by its `id`, manifest-verified `skills[]`, `objective`, disjoint `write_set`, and monitor-derived `risk_class`—never by legacy subordinate role cards. Use a flat 2-way file-post topology for thinking and the out-of-sandbox Reference Monitor to gate `Goal Contract` approval, `Session Brief` dispatch, protected writes, and per-brain closure.

## Procedure

1. **Prepare a skill-based peer-brain roster.** From the repository root, set `PM=.agents/skills/pane-management`. Confirm `HERDR_ENV=1` and `sandbox-exec` availability; otherwise stop without spawning panes. Author a `roster.json` using `monitor.write` and `brains[]` (`id`, `engine`, `model`, non-empty `skills[]`, `objective`, `write[]`, `effects[]`) per [Peer-Brains Roster & Engine Rules](references/roster-archetypes.md). Keep each `<prefix>-<id>` within 32 characters and verify every skill against `.agents/skills/manifest.json` (or explicit `allowed_global_skills`). Run `/bin/bash "$PM/scripts/spawn-team.sh" --dry-run "$roster"`. Author the Goal Contract JSON and run `/bin/bash "$PM/scripts/run-start.sh" "$prefix" "$contract" --render-only` to get its `sha256`.
2. **Ask for ONE owner approval, then record it yourself.** Present the roster table (with `skills[]`), the Goal Contract summary, and its `sha256` in a single chat message. The owner's one explicit approval in chat ("approve", "oke", "lanjut") authorizes both roster and contract; never ask again for the same run, never send the owner to another pane to type a hash. Record it from your own unsandboxed shell: `printf 'approve %s\n' "$sha" | PM_DENY_HERDR_SOCK=1 /bin/bash "$PM/scripts/run-start.sh" "$prefix" "$contract" --spawn "$roster"`. The run id MUST equal the roster `prefix` (`spawn-team.sh` reads `.agents/sessions/runs/<prefix>/monitor/ledger.jsonl`). Sandboxed brains still cannot approve: they have no monitor stdin and `PM_DENY_HERDR_SOCK=1` denies Herdr sockets. A `--render-only` preview grants nothing.
3. **Launch sandboxed peer brains with generated Session Briefs.** Run `PM_DENY_HERDR_SOCK=1 PM_MONITOR_TTY="$monitor_tty" /bin/bash "$PM/scripts/spawn-team.sh" --contract "$contract" "$roster"`. The launcher verifies the approved contract hash in `monitor/ledger.jsonl`, generates `<state_dir>/briefs/<brain>.md` and `.json` via `brief-schema.py --render-briefs`, emits `realpath`-resolved `sandbox-exec` profiles (`--git-write 1` only for the single brain holding `effects: ["git"]` + `write: [".git/"]`), records `pane-map.md`, and sends the [Session Brief Handshake](references/handshake-templates.md). Verify one `READY` post per launched brain before dispatch.
4. **Run flat 2-way peer thinking.** Start `python3 -B "$PM/scripts/doorbell-broker.py" "$run_id" --post-budget "$post_budget"` and `python3 -B "$PM/scripts/watchdog.py" "$run_id" --brains-json "$brains_json"` outside the sandboxes (`watchdog.py` enforces bounded repair-without-takeover with `max_respawns=1` and auto-wakes the monitor on `target == "monitor"` posts). Brains publish immutable JSON into `.agents/sessions/runs/<run>/<brain>/posts/` by atomic rename. Let each brain post its blind initial position before peer exchange, then allow at most one evidence-triggered challenge and reply per pair. Read the referenced post files for evidence; a pointer wakeup is never proof of completion.
5. **Manage leases, respawns, positions, and JIT skills from the monitor.** Use `lease-manager.py` for disjoint leases and per-path `protected_grant` requests, `respawn-controller.py` for checkpointed single-pane respawns (`git_write=True|False`), `rec-ledger.py` for append-only `REC-n` decisions, and `jit-skill-runner.py` for `EPHEMERAL`, `CANDIDATE`, and owner-approved `PROMOTED` skills.
6. **Audit writes and close per brain.** Require `/bin/bash "$PM/scripts/audit-writes.sh" "$roster"` to exit `0`. Run `closure-gate.py` from the monitor with `--brain` repeated for every brain in the run. Require monitor-observed `process_exited: true` before accepting `DONE` (with DoD paths and non-author countersign for monitor-derived `R2`/`R3`), `BLOCKED` (with blocker and `owner_only_fact`), or `ABANDONED`. Confirm host-cache wipe and `terminal.flag`, then run `/bin/bash "$PM/scripts/teardown-team.sh" "$roster"`.

## Rules & Boundaries

- Use 100% English for Session Briefs, handshakes, and inter-brain posts; match the owner's active language in direct conversation.
- Legacy `role`, `supervisor`, `agents`, and `# Role card` schemas are rejected fail-closed by `brief-schema.py` and `spawn-team.sh`.
- Every brain must declare a non-empty `skills[]` list verified against `.agents/skills/manifest.json` or explicit `allowed_global_skills`. Never auto-load `EPHEMERAL` scratch skills.
- Keep work leases disjoint. At most one brain per run may hold `.git/` via `effects: ["git"]` and `write: [".git/"]`; `.git/config`, `.git/hooks`, `.git/info`, `.git/commondir`, and `.git/modules` remain OS-denied.
- Outside Tier 1 Herdr with macOS `sandbox-exec`, `write_envelope` and expansions are `advisory`. Confirm each with the owner in chat and record `enforcement_achieved = harness-allowlist` (Tier 2) or `enforcement_achieved = honor` (Tier 3).
- Leave `PM_SBPL_FLOOR` unset (default `0`). Floor mode denies the keychain and every write outside the run dirs, so `agy` falls into a Google OAuth prompt (`INC-0007`, rejected fail-closed by `spawn-team.sh` when `PM_SBPL_FLOOR=1`) and `pi` extensions fail on `~/.npm`; the default profile still denies all project writes outside each brain's `write[]` and `.git/`.
- `PM_DENY_HERDR_SOCK=1` is the default, denying worker access to Herdr sockets and legacy inbox writes. Set `PM_MONITOR_TTY` to protect the monitor terminal.
- **DEPRECATED: legacy inbox reporting.** `report.sh` and `record-report.sh` remain executable only for explicit `PM_DENY_HERDR_SOCK=0` pre-cutover opt-ins and must not be used for Peer-Brains runs.
- Do not spawn before the owner's single chat approval of roster plus `Goal Contract`. One run, one approval: later owner-only gates (protected grants, promotions) are asked only when they actually arise, batched in one message. Do not depend on global directories or Obsidian as an execution runtime.

## Output & Verification

1. Verify `ROSTER OK (dry-run)` with verified `skills[]`, the approved `Goal Contract` `sha256` in `monitor/ledger.jsonl`, rendered `<state_dir>/briefs/<brain>.md` + `.json` files, generated sandbox profiles, and one `READY` post per launched brain.
2. Verify `audit-writes.sh` exits `0` with zero boundary violations, `closure-gate.py` records terminal per-brain closure and `terminal.flag`, and `teardown-team.sh` clears panes cleanly.
3. Report readiness, primary verification evidence, and any blockers concisely in the owner's active language.
