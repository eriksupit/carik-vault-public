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
- **Local evidence:** This Pi CLI session exposes terminal and agent tools. The local `.pi/taskplane.json` migration and composed prompt identify third-party tooling, not a vault role or an active hook. No new device verification for the other hosts.

## `.agents/SOUL.md` Routing
- Follow the monitor-first gates in `harness-aware` step 5. Verify Herdr and isolation separately. Tool presence alone does not establish a supported native workflow. Without one outside Tier 1, disclose Python-free sequential role-switching or report `BLOCKED`.
