---
harness: codex-cli
surface: cli
verified_date: 2026-12-05
official_docs:
  - https://developers.openai.com/codex/cli
  - https://github.com/openai/codex
  - https://agents.md
---

# Harness Card — OpenAI Codex CLI

## Detection Signals
- **Environment:** Terminal CLI with `CODEX_HOME` / Codex session context; optional `HERDR_ENV=1`.
- **Tool surface:** `apply_patch`, shell execution, file reads, native Codex subagents.
- **Entry pointer:** Reads root `AGENTS.md` natively and `.codex/hooks.json`.

## Official Capabilities & Carik Parity
- **Local folder & terminal:** Full local workspace access with shell/Python and `apply_patch`.
- **Hooks:** Lifecycle hooks in `.codex/hooks.json` (`SessionStart`, `UserPromptSubmit`, `PreToolUse`, `PostToolUse`, `SubagentStart`, `SubagentStop`, `Stop`), manageable via `/hooks`. Carik's `public-pretool.py` / `codex-adapter.py` enforces sensitive-zone hard blocks (`exit 2`); for ordinary external folders, the agent must enforce the conversational owner-permission gate itself.
- **Native subagents:** Supported (isolated parallel threads for exploration, tests, and implementation).
- **Slash commands:** Built-in commands such as `/init` and `/hooks`.
- **Locally verified status:** Tested on macOS; Linux/WSL partial; Windows native falls back to text layer without `python3`.

## `.agents/SOUL.md` Routing
- If `HERDR_ENV=1`: use `pane-management` (`sandbox-exec`).
- Otherwise: use native Codex subagents for Tier 2/3 tasks; solo for Tier 1.
