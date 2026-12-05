---
harness: antigravity-app
surface: desktop-app
verified_date: 2026-12-05
official_docs:
  - https://antigravity.google/llms.txt
  - https://antigravity.google/docs/getting-started.md
  - https://antigravity.google/docs/hooks.md
  - https://antigravity.google/docs/skills.md
  - https://antigravity.google/docs/permissions.md
---

# Harness Card — Google Antigravity Desktop App & IDE

## Detection Signals
- **Surface:** Antigravity 2.0 Desktop App or Antigravity IDE (GUI workspace with Auxiliary Pane for Subagents, Background Tasks, Artifacts, Terminals).
- **Tool surface:** `read_file`, `write_file`, `edit_file`, `run_command`, `invoke_subagent`, `define_subagent`, `search_web`.
- **Entry pointer:** Reads `AGENTS.md` and `.agents/hooks.json` natively.

## Official Capabilities & Carik Parity
- **Local folder & terminal:** Direct workspace access with sandboxed terminal execution (`run_command`).
- **Hooks:** Supports `.agents/hooks.json` (`PreInvocation`, `PreToolUse`, `PostToolUse`, `Stop`) when `python3` is installed; fails open to text layer without Python. Sensitive credential zones are hard-blocked (`exit 2`); for ordinary external folders, enforce conversational owner permission before writing.
- **Native subagents:** Supported via `invoke_subagent` / `define_subagent` (with `inherit`, `share`, or `branch` workspaces).
- **Live docs retrieval:** Every Antigravity docs URL has a compact `.md` mirror (append `.md` or inspect `https://antigravity.google/llms.txt`).
- **Locally verified status:** Tested on macOS; Linux/WSL partial; Windows native runs via text layer without Python.

## `.agents/SOUL.md` Routing
- Use native `invoke_subagent` delegation for Tier 2/3 tasks; solo for Tier 1. Never reference desktop-only UI buttons if running in CLI.
