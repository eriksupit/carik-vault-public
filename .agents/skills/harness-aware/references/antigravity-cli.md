---
harness: antigravity-cli
surface: cli
verified_date: 2026-12-05
official_docs:
  - https://antigravity.google/llms.txt
  - https://antigravity.google/docs/hooks.md
  - https://antigravity.google/docs/sandbox.md
  - https://antigravity.google/docs/permissions.md
---

# Harness Card — Google Antigravity CLI (`agy`)

## Detection Signals
- **Environment:** Terminal CLI (`agy`) with `ANTIGRAVITY_SOURCE_METADATA`; optional `HERDR_ENV=1` inside Herdr.
- **Tool surface:** `read_file`, `write_file`, `edit_file`, `run_command`, `invoke_subagent`, `define_subagent`, `search_web`, `schedule`.
- **CLI UI rule:** User reads replies in terminal/editor — never emit `sidecar://` links or desktop Proceed-button instructions.

## Official Capabilities & Carik Parity
- **Local folder & terminal:** Full local workspace access with sandboxed `run_command` (and `BypassSandbox` approval path when needed).
- **Hooks:** Runs `.agents/hooks.json` (`PreInvocation`, `PreToolUse`, `PostToolUse`, `Stop`) via `antigravity-adapter.py` (factory) or `public-pretool.py` (public ZIP) when `python3` is present; fails open without Python.
- **Native subagents:** Supported via `invoke_subagent` / `define_subagent`.
- **Nested sandbox note:** Under macOS `sandbox-exec` (`pane-management`), `spawn-team.sh` launches `agy` with `{"enableTerminalSandbox":false}` because macOS forbids nested `sandbox_apply`.
- **Locally verified status:** Tested on macOS; Linux/WSL partial; Windows native falls back to text layer without Python.

## `.agents/SOUL.md` Routing
- If `HERDR_ENV=1`: use `pane-management` (`sandbox-exec`, disjoint write boundaries).
- Otherwise: use native `invoke_subagent` for Tier 2/3 tasks; solo for Tier 1.
