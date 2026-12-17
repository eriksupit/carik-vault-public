---
harness: codex-cli
surface: cli
verified_date: 2026-12-17
official_docs:
  - https://developers.openai.com/codex/skills/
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
- **Hooks (configuration review, not live firing):** Factory `.codex/hooks.json` declares `UserPromptSubmit`, `PreToolUse`, `PostToolUse` and `Stop`; the participant config declares `PreToolUse` only. Neither wires `SessionStart`. Without a live marker leave that event unsupported and text-enforced. Check activation locally and require owner permission for external writes.
- **Native subagents:** Supported (isolated parallel threads for exploration, tests, and implementation).
- **Slash commands:** Built-in commands such as `/init` and `/hooks`. For project skills use `$carik-guided-goal` or the CLI `/skills` picker, not `/carik-guided-goal`. Launch from the extracted vault root; Codex scans `.agents/skills/` up to the repository root without `.codex/skills/`. Check the source and invocation separately from Desktop.
- **Locally verified status:** Tested on macOS; Linux/WSL partial; Windows native falls back to text layer without `python3`.

## `.agents/SOUL.md` Routing
- Follow the monitor-first gates in `harness-aware` step 5. A Herdr marker alone does not establish isolation; native threads alone do not establish an approved Tier 2 workflow.
