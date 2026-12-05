---
harness: orca-desktop
surface: desktop-app
verified_date: 2026-12-05
official_docs:
  - https://orca.dev/docs
  - https://github.com/stablyai/orca
---

# Harness Card — Orca Desktop App (`stablyai/orca`)

## Detection Signals
- **Environment:** `ORCA_CLI_COMMAND`, `ORCA_TERMINAL_HANDLE`, `ORCA_ENVIRONMENT`, or `ORCA_DEV_REPO_ROOT` set.
- **Global skills present:** `orca-cli`, `orca-orchestration`, `orca-computer-use`, `orca-emulator`, `orca-linear`, `orca-per-workspace-env`.
- **CLI resolution rule:** Reuse `$ORCA_CLI_COMMAND` if set; `orca-dev` if `ORCA_DEV_REPO_ROOT`; `orca-ide` on Linux outside an Orca terminal (never bare `orca` on Linux, which launches GNOME's screen reader); otherwise `orca`. Load version-matched live commands via `<ORCA> skills get orca-cli` (without `--json`).

## Official Capabilities & Carik Parity
- **Local folder, worktrees & terminals:** Manages Git worktrees, folder contexts, terminals, embedded browser, mobile emulators, schedules/automations, and bots (`SOUL.md` + `MEMORY.md`).
- **Hooks:** Orca hosts underlying agents (Claude Code, Codex, etc.). Carik's safety hooks run via the hosted agent's native config (`.claude/settings.json`, `.codex/hooks.json`, or `.agents/hooks.json`) when `python3` is available, and fail open to the text layer when absent.
- **Multi-agent orchestration:** Supports cross-agent worker dispatch (`<ORCA> orchestration worker-start --environment local --spec "<task>" --worktree current --agent <agent>`), task DAGs, ask/reply wakeups, and handoffs (`orca-cli`). Never use heredocs (`<<`) or here-strings (`<<<`) with Orca CLI; pass multiline specs via `--spec-file` / `--body-file`.
- **Locally verified status:** Global `orca-cli` and `orca-orchestration` skills and `stablyai/orca` source inspected directly on 2026-12-05.

## `.agents/SOUL.md` Routing
- **Cross-agent review/implementation or parallel worktree fan-out:** Use `orca-orchestration` (`worker-start`) up to ~4 parallel workers at a time, then end the turn so Orca wakes the coordinator on completion.
- **Same-workspace reads/research:** Keep inside the active agent's own native subagents unless the owner requests a named Orca worker.
- **Never run `pane-management`** inside Orca unless `HERDR_ENV=1`.
