---
harness: omp-pi-and-others
surface: cli-or-ide
verified_date: 2026-12-05
official_docs:
  - https://agents.md
---

# Harness Card — OhMyPi/Pi (`omp`, `pi`), Cursor, Windsurf, Kiro, Zed & DeepSeek

## Detection Signals
- **OhMyPi / Pi (`omp`, `pi`):** Terminal CLI; optional `HERDR_ENV=1` (`pi` supports `pi-subagents`; `omp` supports `task` subagents).
- **Cursor / Windsurf / Kiro / Zed:** AI code editors reading root `AGENTS.md`.
- **DeepSeek Harness:** Reads `AGENTS.md`; factory vault includes optional advisory `deepseek-runner` skill.

## Official Capabilities & Carik Parity
- **Entry pointer:** All read `AGENTS.md` as the single canonical rule source.
- **Hooks:** No native Carik hook adapter is wired by default for `omp`, `pi`, Cursor, Windsurf, Kiro, or Zed (DeepSeek hook adapter in factory is advisory only). All safety and `/incident` rules apply via the **Markdown text layer**.
- **Native subagents:** Available in `omp` (`task`), `pi` (`pi-subagents`), and editors that expose subagent tools; otherwise fall back to sequential role-switching.
- **Locally verified status:** `omp` and `pi` verified on macOS (including inside Herdr `pane-management`); Cursor, Windsurf, Kiro, Zed, and DeepSeek remain spec-level / not yet device-tested in full.

## `.agents/SOUL.md` Routing
- If `HERDR_ENV=1` (`omp`/`pi`): use `pane-management`.
- If native subagents exist in the active session: use subagents for Tier 2/3 tasks.
- Otherwise: use **Python-free sequential role-switching** in one thread.
