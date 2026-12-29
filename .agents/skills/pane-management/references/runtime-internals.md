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

Reference-only technical details for `.agents/skills/pane-management/SKILL.md`. Load on demand when configuring, debugging, or auditing sandbox profiles, daemon orchestration, waiter exit codes, engine flags, or retention policies.

## 1. Launcher (`spawn-team.sh`) & Engine (`agy` / `omp` / `pi`) Internals

- **Pane anchoring:** By default, `spawn-team.sh` anchors splits on `--anchor-pane` (defaulting to `HERDR_PANE_ID`) without creating or renaming a phantom `<prefix>-monitor` pane/agent. Pass `--monitor-pane` only if explicitly requested.
- **Locking & abort cleanup:** Live spawns acquire an atomic `<state_dir>/.spawn.lock` (recovering stale locks only when the recorded PID is dead) and close every created pane/tab on abort.
- **Contract & profile rendering:** The launcher verifies the approved contract hash in `monitor/ledger.jsonl` (run id MUST equal roster `prefix`, because `spawn-team.sh` reads `.agents/sessions/runs/<prefix>/monitor/ledger.jsonl`), generates `<state_dir>/briefs/<brain>.md` and `.json` via `brief-schema.py --render-briefs`, emits `realpath`-resolved `sandbox-exec` profiles (`--git-write 1` only for the single brain holding `effects: ["git"]` + `write: [".git/"]`), probes `.git` write access inside that brain's sandbox profile (reporting `not_ready:git_write_denied` if denied), records `pane-map.md`, and sends the [Session Brief Handshake](handshake-templates.md).
- **Approval channel isolation & batching:** Sandboxed brains cannot approve because they have no monitor stdin and `PM_DENY_HERDR_SOCK=1` denies Herdr sockets (and legacy inbox writes). One run requires one owner approval; later owner-only gates (protected grants, promotions) are asked only when they actually arise, batched in one message.
- **Prompt delivery (`send-prompt.sh`):** `send-prompt.sh` confirms the target brain switched to `working` and resends Enter when the engine swallowed it; never substitute bare `herdr agent prompt`.
- **`.git` protected internals:** Even when one brain holds `effects: ["git"]` and `write: [".git/"]`, `.git/config`, `.git/hooks`, `.git/info`, `.git/commondir`, and `.git/modules` remain OS-denied.
- **Engine notes (`agy` vs `omp`/`pi`):** Prefer `omp` or `pi` for git-owning brains. Verified via `agy --help`, `agy` exposes `--sandbox` and `--settings` (no official `--no-sandbox` flag), so `spawn-team.sh` passes `--settings '{"enableTerminalSandbox":false}'` under the outer `sandbox-exec` profile and warns in `--dry-run` whenever an `agy` brain holds `effects: ["git"]`.

## 2. Seatbelt Floor (`PM_SBPL_FLOOR=1`) & Keychain Granularity

- **Default mode (`PM_SBPL_FLOOR` unset / `0`):** Normal runs use the project-hardened profile, which denies all project writes outside each brain's `write[]` and `.git/`, plus non-Keychain credential reads.
- **Floor mode (`PM_SBPL_FLOOR=1`):** `sbpl-profile.sh` defaults to strict zero-Keychain (`--allow-keychain-read 0`, `--agy-state-write 0`) and base root write deny. `spawn-team.sh`, `respawn-controller.py`, and `watchdog.py` opt in only where required:
  - `engine == "agy"` passes `--allow-keychain-read 1 --agy-state-write 1`.
  - `--git-write 1` passes `--allow-keychain-read 1` plus literal `file-read*` for `~/.config/gh/hosts.yml` and `config.yml`.
- **Honest macOS Seatbelt boundary:** Seatbelt operates at file-path (`~/Library/Keychains`) and Mach-service (`com.apple.SecurityServer`, `com.apple.securityd.xpc`, `com.apple.security.agent`, `com.apple.secd`) granularity—not per-item Keychain ACLs. Enabling `--allow-keychain-read 1` therefore relies on macOS Keychain ACLs rather than Seatbelt per-item isolation, while `.ssh`, `.aws`, `.gnupg`, `.kube`, `.docker/config.json`, `.netrc`, `.git-credentials`, `.env*`, non-allowlisted `.config/gh` files, and all writes outside the explicit allowlist remain OS-denied.
- **Amendment guard:** `amend-brain.sh` fails closed if amending to `agy` in floor mode when the existing profile lacks `agy` Keychain/state rules.

## 3. Monitor Daemon & Helper Scripts

- **`monitor-daemon.py`:** For automatic single-run out-of-sandbox orchestration (factory and `app-build` profile):
  ```bash
  PM_DENY_HERDR_SOCK=1 python3 -B "$PM/scripts/monitor-daemon.py" --repo-root "$PWD" --run-id "$run_id" --roster "$roster" [--contract "$contract"] [--brains-json "$brains_json"]
  ```
  Internals:
  - Acquires nonblocking `flock` on `monitor/.daemon.lock`.
  - Refuses to start inside a sandbox or without `PM_DENY_HERDR_SOCK=1`.
  - Keeps owner approvals strictly on the ledger-backed CLI channel (`run-start.sh` / `reference-monitor.py --phase-permit <phase>`).
  - Rebuilds `ReferenceMonitor(replay_ledger=True)` and `LeaseManager` under `monitor/.ledger.lock` before permit-sensitive decisions.
  - Persists write-ahead dispatch/lease intent receipts and durable repair reservations (`max_respawns=1` survives restarts).
  - Handles `SIGTERM`/`SIGINT`/`SIGHUP` cleanly without writing `terminal.flag` or tearing down panes.
- **Companion monitor scripts:**
  - `lease-manager.py` — disjoint work leases and per-path `protected_grant` requests.
  - `respawn-controller.py` — checkpointed single-pane respawns (`git_write=True|False`).
  - `rec-ledger.py` — append-only `REC-n` recommendation/decision ledger.
  - `jit-skill-runner.py` — `EPHEMERAL`, `CANDIDATE`, and owner-approved `PROMOTED` JIT skills (never auto-loaded).

## 4. Waiter (`wait-for-post.py`) & Watchdog (`watchdog.py`) Internals

- **`wait-for-post.py` mechanism & exit codes:** Uses macOS `select.kqueue` vnode notifications with a bounded `reconcile_interval` (`0.5 s` default) polling fallback and exits with one JSON line on stdout (or empty stdout on errors/signals):
  - `0` = `post` (`{"event":"post","run":...,"brain":...,"path":...,"sha256":...}`)
  - `3` = `idle_without_post` (`--detect-idle` observed `working` then sustained `idle` without a valid post)
  - `4` = `timeout` (`--timeout` elapsed with no valid post or matured rejection)
  - `5` = `post_rejected` (`{"event":"post_rejected","run":...,"brain":...,"path":...,"reason":"unreadable|invalid_shape","detail":"<Type>:<sanitized single-line message>"}`)
  - `2` = CLI/config error (stderr, empty stdout)
  - `1` = operational/topology error (stderr, empty stdout)
  - `130` / `143` = clean termination via `SIGINT` (`130`) or `SIGTERM` (`143`) after running `finally:` teardown (`_IdleProbeController.stop()` child cleanup plus `kqueue` and `posts_fd` close, empty stdout)
- **Atomic rename requirement & single grace re-read:** Brains must write `.tmp` then rename into `.agents/sessions/runs/<run>/<brain>/posts/<name>.json`. On the first unreadable or shape-invalid failure for an eligible `.json` candidate, `wait-for-post.py` records the observation and performs one bounded `reconcile_interval` (`0.5 s`) grace re-read via the pinned `posts_fd` to absorb brief non-atomic writes. If the second read succeeds, it returns exit `0`; if it still fails once `reconcile_interval` elapses (and no valid candidate won), it fails fast with exit `5` (`post_rejected`) and a sanitized single-line `detail` that never leaks raw `body` text. Priority is `0` (`post`) > `5` (`post_rejected`) > `3` (`idle_without_post`) > `4` (`timeout`); at the timeout edge, an unmatured failure first observed `< reconcile_interval` before `--timeout` expires returns exit `4` rather than firing prematurely. On exit `5`, the monitor inspects `reason`/`detail` (and broker status if needed), sends corrective feedback via `send-prompt.sh` instructing the peer to republish under a **NEW filename**, and re-arms a new waiter excluding the rejected filename.
- **Non-blocking turn-yield & owner-interruption lifecycle (4 steps):**
  1. Launch `doorbell-broker.py` once per run as a persistent background daemon (`is_daemon: true`) and never stop or restart it to answer owner messages.
  2. Before each `send-prompt.sh`, capture the pre-dispatch post baseline and arm one independent `wait-for-post.py` per brain asynchronously as a non-daemon background task (`is_daemon: false`, e.g., `WaitMsBeforeAsync: 500` on Antigravity or `run_in_background: true` on Claude Code); never run `wait-for-post.py`, `doorbell-broker.py`, `watchdog.py`, or `monitor-daemon.py` synchronously in an interactive monitor turn or chain a waiter behind `&&`.
  3. Perform an immediate turn yield as soon as `send-prompt.sh` exits `0` and all per-brain waiters are running in the background so incoming owner messages deliver immediately instead of queueing behind a blocking tool call.
  4. Handle mid-wait owner interruptions non-destructively: reply directly to the owner without stopping `doorbell-broker.py` or killing healthy in-flight waiters (unless the owner explicitly cancels, pauses, or redirects the peer task), then yield immediately so pending reactive wakeups deliver.
- **Host fallback rule (non-reactive hosts):** On Tier 1 hosts lacking reactive non-daemon background task wakeups, never block a foreground turn for 180–300 s; delegate continuous orchestration to `monitor-daemon.py` in a dedicated shell pane or cap synchronous `wait-for-post.py` slices to `--timeout <= 30` with explicit disclosure while keeping `doorbell-broker.py` running continuously.
- **Broker `read_post()` vs. waiter `validate_post_shape()` validation asymmetry:** `doorbell-broker.py` `read_post()` checks bounded single-link regular-file rules, UTF-8 JSON object parsing (`unique_object`), and display-safety (`validate_display`), emitting daemon-only `REJECT` for unreadable files while recording shape-invalid JSON (such as a blank `body` or unrecognized `status`) as `wakeup` / `NEW_POST` (consuming post budget). `wait-for-post.py` layers `validate_post_shape()` on top of `read_post()` and surfaces both classes via exit `5` (`reason: "unreadable"` or `"invalid_shape"`). Valid-shape posts that violate multi-brain exchange rules (`invalid_target`, `pair_stopped`, `exchange_cap`, `stagnation`) still wake the monitor with exit `0` so the monitor verifies the post and `doorbell-ledger.jsonl` directly without coupling the waiter to ledger locks.
- **`watchdog.py` flags:** For read-only monitoring, auto-wakeup (`MONITOR_WAKEUP`), and owner escalation without synthesized respawn authority, run:
  ```bash
  python3 -B "$PM/scripts/watchdog.py" "$run_id" --pane-map "$state_dir/pane-map.md" [--roster "$state_dir/roster.json"]
  ```
  `--roster` is valid only when `roster.json` was persisted inside the repo; use explicit `--brains-json "$brains_json"` only when bounded `max_respawns=1` repair authority is configured.
- **Secondary fallback timers:** Keep any `TimerCondition: "never"` timer strictly as secondary fallback protection alongside per-brain `wait-for-post.py` waiters and `doorbell-broker.py`.

## 5. Deprecated Legacy Reporting & Artifact Retention

- **DEPRECATED (`report.sh` / `record-report.sh`):** Legacy inbox reporting scripts remain executable only for explicit `PM_DENY_HERDR_SOCK=0` pre-cutover opt-ins and must not be used for Peer-Brains runs.
- **Artifact retention check:** Review completed run retention read-only via:
  ```bash
  python3 scripts/governance_store.py check-retention
  ```
  Retention policy: `keep 10` completed runs with `monitor/terminal.flag`, `keep 30` HTML previews protecting `style.css`, and retired legacy `.agents/pane-runs/`.
