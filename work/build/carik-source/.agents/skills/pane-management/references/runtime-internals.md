---
title: Pane-Management Runtime Internals & Security Boundaries
date: 2026-12-26
updated: 2026-12-29
type: reference
status: active
tags:
  - pane-management
  - herdr
  - sandbox-exec
  - reference
---

# Pane-Management Runtime Internals & Security Boundaries

Reference-only technical details for `.agents/skills/pane-management/SKILL.md`. Load on demand when configuring, debugging, or auditing sandbox profiles, non-Git vault snapshots, daemon orchestration, waiter exit codes, engine flags, or retention policies.

## 1. Launcher (`spawn-team.sh`), Non-Git Baseline & Engine Internals

- **Pane anchoring:** By default, `spawn-team.sh` anchors splits on `--anchor-pane` (defaulting to `HERDR_PANE_ID`) without creating or renaming a phantom `<prefix>-monitor` pane/agent. Pass `--monitor-pane` only if explicitly requested.
- **Locking & abort cleanup:** Live spawns acquire an atomic `<state_dir>/.spawn.lock` (recovering stale locks only when the recorded PID is dead) and close every created pane/tab on abort.
- **Contract & profile rendering:** The launcher verifies the approved contract hash in `monitor/ledger.jsonl` (run id MUST equal roster `prefix`), generates `<state_dir>/briefs/<brain>.md` and `.json` via `brief-schema.py --render-briefs`, emits `realpath`-resolved `sandbox-exec` profiles, records `pane-map.md`, and sends the [Session Brief Handshake](handshake-templates.md).
- **Non-Git Knowledge Work baseline & write audit (`baseline.tsv`):** When no `.git` repository is present (`BASE_HEAD=` empty), `spawn-team.sh` populates `state_dir/baseline.tsv` with deterministic SHA-256 hashes of regular vault files (never following symlinks) via `brief-schema.py --snapshot-non-git`, honoring the Git-parity ignore set: vault `.gitignore` rules plus fixed minimum ignores (`.DS_Store`, `/.agents/index/`, `__pycache__/`, `*.pyc`, `.agents/sessions/runs/`, and declared `cache_write` directories). `audit-writes.sh` diffs live regular files against `state_dir/baseline.tsv` using that exact ignore set, attributing every created, modified, or deleted path via `owner_of` (`exit 0` on clean ownership, `exit 5` on any out-of-boundary write). When `.git` is present, `spawn-team.sh` and `audit-writes.sh` use the full Git working-tree, index, and commit audit path.
- **Approval channel isolation & batching:** Sandboxed brains cannot approve because they have no monitor stdin and `PM_DENY_HERDR_SOCK=1` denies Herdr sockets. One run requires one owner approval; later owner-only gates are asked only when they arise, batched in one message.
- **Prompt delivery (`send-prompt.sh`):** `send-prompt.sh` confirms the target brain switched to `working` and resends Enter when the engine swallowed it; never substitute bare `herdr agent prompt`.
- **Engine notes (`agy` vs `omp`/`pi`):** `agy` exposes `--sandbox` and `--settings` (no official `--no-sandbox` flag), so `spawn-team.sh` passes `--settings '{"enableTerminalSandbox":false}'` under the outer `sandbox-exec` profile. In optional Git-backed vaults, prefer `omp` or `pi` for any brain holding `effects: ["git"]`.

## 2. Seatbelt Floor (`PM_SBPL_FLOOR=1`) & Keychain Granularity

- **Default mode (`PM_SBPL_FLOOR` unset / `0`):** Normal runs use the project-hardened profile, which denies all vault writes outside each brain's `write[]`, plus non-Keychain credential reads.
- **Floor mode (`PM_SBPL_FLOOR=1`):** `sbpl-profile.sh` defaults to strict zero-Keychain (`--allow-keychain-read 0`, `--agy-state-write 0`) and base root write deny. `spawn-team.sh`, `respawn-controller.py`, and `watchdog.py` opt in only where required (`engine == "agy"` passes `--allow-keychain-read 1 --agy-state-write 1`; optional `--git-write 1` passes `--allow-keychain-read 1`).
- **Honest macOS Seatbelt boundary:** Seatbelt operates at file-path (`~/Library/Keychains`) and Mach-service (`com.apple.SecurityServer`, `com.apple.securityd.xpc`, `com.apple.security.agent`, `com.apple.secd`) granularity—not per-item Keychain ACLs. Enabling `--allow-keychain-read 1` relies on macOS Keychain ACLs rather than Seatbelt per-item isolation, while `.ssh`, `.aws`, `.gnupg`, `.kube`, `.docker/config.json`, `.netrc`, `.git-credentials`, `.env*`, non-allowlisted `.config/gh` files, and all writes outside the explicit allowlist remain OS-denied.
- **Amendment guard:** `amend-brain.sh` fails closed if amending to `agy` in floor mode when the existing profile lacks `agy` Keychain/state rules.

## 3. Monitor Daemon & Helper Scripts

- **`monitor-daemon.py`:** Optional single-run out-of-sandbox orchestration helper on macOS Herdr:
  ```bash
  PM_DENY_HERDR_SOCK=1 python3 -B "$PM/scripts/monitor-daemon.py" --repo-root "$PWD" --run-id "$run_id" --roster "$roster" [--contract "$contract"] [--brains-json "$brains_json"]
  ```
  Acquires nonblocking `flock` on `monitor/.daemon.lock`, refuses to start inside a sandbox or without `PM_DENY_HERDR_SOCK=1`, keeps owner approvals on the ledger-backed CLI channel (`run-start.sh` / `reference-monitor.py`), replays `monitor/ledger.jsonl` under `monitor/.ledger.lock`, and handles `SIGTERM`/`SIGINT`/`SIGHUP` cleanly without tearing down panes.
- **Companion monitor scripts:**
  - `lease-manager.py` — disjoint work leases and per-path `protected_grant` requests.
  - `respawn-controller.py` — checkpointed single-pane respawns.
  - `rec-ledger.py` — append-only `REC-n` recommendation/decision ledger.
  - `jit-skill-runner.py` — task-local `EPHEMERAL`, `CANDIDATE`, and owner-approved `PROMOTED` skills (never auto-loaded).

## 4. Waiter (`wait-for-post.py`) & Watchdog (`watchdog.py`) Internals

- **`wait-for-post.py` exit codes:** Uses macOS `select.kqueue` vnode notifications with a bounded `reconcile_interval` (`0.5 s` default) polling fallback and exits with one JSON line on stdout (or empty stdout on errors/signals):
  - `0` = `post` (`{"event":"post","run":...,"brain":...,"path":...,"sha256":...}`)
  - `3` = `idle_without_post` (`--detect-idle` observed `working` then sustained `idle` without a valid post)
  - `4` = `timeout` (`--timeout` elapsed with no valid post or matured rejection)
  - `5` = `post_rejected` (`{"event":"post_rejected","run":...,"brain":...,"path":...,"reason":"unreadable|invalid_shape","detail":"..."}`)
  - `2` = CLI/config error; `1` = operational/topology error; `130` / `143` = clean termination via `SIGINT` / `SIGTERM`.
- **Atomic rename requirement & single grace re-read:** Brains must write `.tmp` then rename into `.agents/sessions/runs/<run>/<brain>/posts/<name>.json`. On exit `5` (`post_rejected`), inspect `reason`/`detail`, send corrective feedback via `send-prompt.sh` instructing the peer to republish under a **NEW filename**, and re-arm a new waiter excluding the rejected filename.
- **Non-blocking turn-yield lifecycle:** Keep `doorbell-broker.py` running continuously (`is_daemon: true`), launch one independent non-daemon `wait-for-post.py` per brain before `send-prompt.sh`, yield immediately once `send-prompt.sh` exits `0`, and answer mid-wait owner messages without stopping `doorbell-broker.py` or killing healthy waiters.
- **`watchdog.py` flags:** For read-only monitoring and auto-wakeup (`MONITOR_WAKEUP`), run:
  ```bash
  python3 -B "$PM/scripts/watchdog.py" "$run_id" --pane-map "$state_dir/pane-map.md" [--roster "$state_dir/roster.json"]
  ```

## 5. Artifact Retention

- Review completed run retention read-only via:
  ```bash
  python3 scripts/governance_store.py check-retention
  ```
- Legacy inbox reporting scripts are excluded from the public Peer-Brains distribution; all peer brains report exclusively via flat 2-way atomic JSON posts under `.agents/sessions/runs/<run>/<brain>/posts/`.
