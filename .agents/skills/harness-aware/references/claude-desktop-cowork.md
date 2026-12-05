---
harness: claude-desktop-cowork
surface: desktop-app
verified_date: 2026-12-05
official_docs:
  - https://support.anthropic.com/en/collections/16163169-claude-desktop
  - https://modelcontextprotocol.io/quickstart/user
---

# Harness Card — Claude Desktop & Claude Cowork (Desktop App)

## Detection Signals
- **Surface:** Desktop GUI (macOS/Windows) without `CLAUDECODE` CLI env.
- **Tool surface:** Local folder read/write via Cowork workspace or filesystem MCP server (`.mcpb` / `claude_desktop_config.json`); typically no arbitrary shell/Python runner or `.claude/settings.json` CLI hook lifecycle.

## Official Capabilities & Carik Parity
- **Local folder access:** Direct read/write inside owner-designated local folders (Cowork) or via local MCP filesystem extensions (`.mcpb`).
- **Hooks:** `.claude/settings.json` CLI hooks are **not proven active** in Claude Cowork/Desktop. All safety, anti-prompt-injection, external-write permission, and `/incident` rules operate at the **text layer** (`AGENTS.md`, `.agents/Incidents.md`).
- **Python / PDF tools:** Assume unavailable unless explicitly exposed; 31 text/memory skills run 100% Python-free.
- **Native subagents:** Not assumed available in standard Cowork GUI chats.
- **Locally verified status:** Read, skill loading, and cross-harness continuity verified on macOS; hook execution not proven.

## `.agents/SOUL.md` Routing
- Use **Python-free sequential role-switching** in one thread (e.g., `Scout` -> `Researcher` -> `Worker` -> `Reviewer`/`Redteam` -> `Writer`/`Integrator`). Never claim native subagent or hook enforcement.
