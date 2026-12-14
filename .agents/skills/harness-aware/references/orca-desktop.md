---
harness: orca-desktop
surface: desktop-app
verified_date: 2026-12-14
official_docs:
  - https://orca.dev/docs
  - https://github.com/stablyai/orca
---

# Harness Card — Orca Desktop App (`stablyai/orca`)

## Detection Signals
- **Enclosing host environment (required):** `ORCA_CLI_COMMAND`, `ORCA_TERMINAL_HANDLE`, `ORCA_ENVIRONMENT`, or `ORCA_DEV_REPO_ROOT` set.
- **Global-skill boundary:** Globally installed Orca skills (`orca-cli`, `orca-orchestration`, `orca-computer-use`, `orca-emulator`, `orca-linear`, `orca-per-workspace-env`) are **not** host authority by themselves and never prove an active enclosing Orca session.
- **CLI resolution rule:** Reuse `$ORCA_CLI_COMMAND` if set; `orca-dev` if `ORCA_DEV_REPO_ROOT`; `orca-ide` on Linux outside an Orca terminal (never bare `orca` on Linux, which launches GNOME's screen reader); otherwise `orca`. Load version-matched live commands via `<ORCA> skills get orca-cli` and live orchestration syntax via `<ORCA> skills get orchestration` (without `--json`).

## Official Capabilities & Carik Parity
- **Local folder, worktrees & terminals:** Manages Git worktrees, folder contexts, terminals, embedded browser, mobile emulators, and schedules/automations.
- **Hooks:** Orca hosts underlying agents (Claude Code, Codex, etc.). Carik's safety hooks run via the hosted agent's native config (`.claude/settings.json`, `.codex/hooks.json`, or `.agents/hooks.json`) when `python3` is available, and fail open to the text layer when absent.
- **Multi-agent orchestration:** Supports cross-agent worker dispatch (`<ORCA> orchestration worker-start --environment local --spec-file <path> --worktree current|new-child --agent <agent>`), task DAGs, ask/reply wakeups, and handoffs. Never use heredocs (`<<`) or here-strings (`<<<`) with Orca CLI; always pass multiline specs and replies via `--spec-file` / `--body-file`.
- **Locally verified status:** Enclosing Orca CLI resolution and the `orchestration` topic are documented by Orca; syntax discovery alone does not prove usable runtime access, so verify live runtime lifecycle operations before dispatch.

## `.agents/SOUL.md` Routing
- **Tier 1 precedence:** Never run `pane-management` inside Orca unless `HERDR_ENV=1` and `sandbox-exec` are both verified alongside local `pane-management` (in which case verified Herdr Tier 1 takes precedence).
- **Tier 2 capability-gated orchestration:** Outside verified Herdr, route to Orca orchestration only when the owner explicitly requests a team, usable enclosing Orca runtime lifecycle operations (`worker-start`, `send`/`reply`, `worker-list`/`worker-show`, `worker-read`, `worker-stop`/`worker-release`/`worker-abandon` — distinct from syntax discovery via `<ORCA> skills get orchestration`, which can succeed even when runtime access is denied) are verified live, and the project's local skill catalog and `SKILL.md` file provide an installed Tier 2 workflow (`write_envelope = advisory`, honest `enforcement_achieved`).
- **Solo / Tier 3 fallback:** Keep small same-workspace reads/edits Solo; if enclosing Orca runtime ops or a local Tier 2 workflow are absent, degrade honestly to Tier 3 sequential role-switching (`enforcement_achieved = honor`).
