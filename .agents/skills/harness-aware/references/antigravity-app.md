---
harness: antigravity-app
surface: desktop-app
verified_date: 2026-12-14
official_docs:
  - https://antigravity.google/llms.txt
  - https://antigravity.google/docs/getting-started.md
  - https://antigravity.google/docs/hooks.md
  - https://antigravity.google/docs/skills.md
  - https://antigravity.google/docs/permissions.md
---

# Harness Card — Google Antigravity Desktop App & IDE

## Detection Signals
- **Surface:** Antigravity 2.0 Desktop App or Antigravity IDE (GUI workspace with Auxiliary Pane for Subagents, Background Tasks, Artifacts, Terminals). Do not conflate with Antigravity CLI (`agy`, covered by `references/antigravity-cli.md`).
- **Tool surface:** `read_file`, `write_file`, `edit_file`, `run_command`, `search_web`, plus all four native subagent lifecycle tools (`define_subagent`, `invoke_subagent`, `send_message`, `manage_subagents`).
- **Entry pointer:** Reads `AGENTS.md` and `.agents/hooks.json` natively.

## Official Capabilities & Carik Parity
- **Local folder & terminal:** Direct workspace access with sandboxed terminal execution (`run_command`).
- **Hooks:** Supports `.agents/hooks.json` (`PreInvocation`, `PreToolUse`, `PostToolUse`, `Stop`) when `python3` is installed; fails open to text layer without Python. Sensitive credential zones are hard-blocked (`exit 2`); for ordinary external folders, enforce conversational owner permission before writing.
- **Native subagents:** Supported only when all four lifecycle tools (`define_subagent`, `invoke_subagent`, `send_message`, `manage_subagents`) are verified live (`inherit`, `share`, or `branch` workspaces; `write_envelope` remains `advisory`).
- **Live docs retrieval:** Every Antigravity docs URL has a compact `.md` mirror (append `.md` or inspect `https://antigravity.google/llms.txt`).
- **Locally verified status:** Tested on macOS; Linux/WSL partial; Windows native runs via text layer without Python.

## `.agents/SOUL.md` Routing
- Execute small tasks Solo. Route to Tier 2 native subagents only when the owner explicitly requests a team, all four lifecycle tools are verified live, and the project's local skill catalog and `SKILL.md` file provide an installed Tier 2 workflow (`write_envelope = advisory`, honest `enforcement_achieved`).
- If any required lifecycle tool or a local Tier 2 workflow is absent, stay Solo or degrade honestly to Tier 3 sequential role-switching (`enforcement_achieved = honor`). Never reference desktop-only UI buttons if running in CLI.
