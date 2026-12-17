---
harness: codex-desktop
surface: desktop-app
verified_date: 2026-12-17
official_docs:
  - https://developers.openai.com/codex/skills/
  - https://openai.com/codex
---

# Harness Card — OpenAI Codex Desktop App

Open the vault root, especially after ZIP extraction without Git. Codex scans `.agents/skills/` from the working folder up to the repository root. Type `$carik-guided-goal`, select the **Project** entry and verify the first question. The observed Desktop `/` menu shows built-ins, not the project skill picker. Do not create `.codex/skills/` or publish globally. ChatGPT Work is a separate surface.

## Detection Signals
- **Surface:** OpenAI Codex Desktop App workspace GUI (macOS/Windows) running local repository/folder threads.
- **Entry pointer:** Reads root `AGENTS.md` natively; shares `.codex/hooks.json` configuration model with Codex CLI (manageable via desktop settings).

## Official Capabilities & Carik Parity
- **Local folder & worktrees:** Direct local project/folder access, parallel workspace threads, and diff review UI.
- **Hooks:** Neither the factory nor participant `.codex/hooks.json` declares `SessionStart`. Classify Desktop by its own live hook observations, not CLI behavior or file presence. Require live marker proof before adding that event. Otherwise use text enforcement for unverified events and ask before external writes.
- **Native subagents:** Supports parallel agent threads / subagent delegation within the desktop workspace.
- **Locally verified status:** Documented from official OpenAI Codex specs; verify live hook firing in the active session before claiming mechanical enforcement.

## `.agents/SOUL.md` Routing
- Use `harness-aware` step 5. Parallel threads are not proof of a full lifecycle or consent. Without a verified local route, disclose Tier 3 sequential work or report `BLOCKED`.
