---
harness: claude-code
surface: cli
verified_date: 2026-12-05
official_docs:
  - https://code.claude.com/docs/en/hooks
  - https://code.claude.com/docs/en/sub-agents
  - https://code.claude.com/docs/en/settings
---

# Harness Card — Claude Code (CLI)

## Detection Signals
- **Environment:** `CLAUDECODE=1` or `CLAUDE_PROJECT_DIR` set; optional `HERDR_ENV=1` inside Herdr.
- **Tool surface:** `Bash`, `Read`, `Edit`, `Write`, `Grep`, `Glob`, `Agent` (subagents), `Skill`.
- **Entry pointer:** Reads `CLAUDE.md` (thin pointer to `AGENTS.md`) and `.claude/settings.json`.

## Official Capabilities & Carik Parity
- **Local folder & terminal:** Full local workspace access with Bash/Python execution.
- **Hooks:** Deterministic lifecycle hooks in `.claude/settings.json` (`SessionStart`, `UserPromptSubmit`, `PreToolUse`, `PostToolUse`, `Stop`). Carik's `public-pretool.py` / factory hooks run natively; Claude Code surfaces native `ask` prompts for ordinary external folder writes and hard-blocks (`exit 2`) sensitive credential zones.
- **Native subagents:** Supported via `Agent` tool (isolated context and custom definitions).
- **MCP & skills:** Supports project skills (`.agents/skills/` / `.claude/`) and MCP servers.
- **Locally verified status:** Tested on macOS; Linux/WSL partial; Windows native falls back to text layer where `python3` is absent.

## `.agents/SOUL.md` Routing
- If `HERDR_ENV=1`: use `pane-management` (`sandbox-exec`, disjoint write boundaries).
- Otherwise: use native `Agent` subagents for Tier 2/3 tasks; solo for Tier 1.
