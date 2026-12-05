---
harness: codex-desktop
surface: desktop-app
verified_date: 2026-12-05
official_docs:
  - https://developers.openai.com/codex
  - https://openai.com/codex
---

# Harness Card — OpenAI Codex Desktop App

## Detection Signals
- **Surface:** OpenAI Codex Desktop App workspace GUI (macOS/Windows) running local repository/folder threads.
- **Entry pointer:** Reads root `AGENTS.md` natively; shares `.codex/hooks.json` configuration model with Codex CLI (manageable via desktop settings).

## Official Capabilities & Carik Parity
- **Local folder & worktrees:** Direct local project/folder access, parallel workspace threads, and diff review UI.
- **Hooks:** Supports `.codex/hooks.json` when enabled/trusted in app settings and `python3` is installed; fails open to text layer when disabled or without Python. Enforce external-folder write permission conversationally.
- **Native subagents:** Supports parallel agent threads / subagent delegation within the desktop workspace.
- **Locally verified status:** Documented from official OpenAI Codex specs; verify live hook firing in the active session before claiming mechanical enforcement.

## `.agents/SOUL.md` Routing
- Use native Codex desktop subagents / parallel threads for Tier 2/3 tasks; solo for Tier 1.
