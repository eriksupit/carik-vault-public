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
- **Hooks (configuration review):** Factory `.agents/hooks.json` declares `PreInvocation`, `PreToolUse`, `PostToolUse` and `Stop`; the participant config declares only `PreToolUse`. Verify actual firing on this surface before claiming enforcement. Without Python use the text rules.
- **Native subagents:** Supported via `invoke_subagent` / `define_subagent`.
- **Nested sandbox note:** The factory Herdr launcher distinguishes its outer macOS sandbox from the CLI terminal sandbox. Do not infer either from the CLI name.
- **Locally verified status:** Tested on macOS; Linux/WSL partial; Windows native falls back to text layer without Python.

## `.agents/SOUL.md` Routing
- Follow `harness-aware` step 5. Neither a Herdr marker nor an invocation tool by itself establishes a verified delegation route.
