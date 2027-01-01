---
harness: claude-desktop-cowork
surface: desktop-app
verified_date: 2026-12-17
official_docs:
  - https://support.claude.com/en/articles/13837440-use-plugins-in-claude
  - https://code.claude.com/docs/en/skills
  - https://modelcontextprotocol.io/quickstart/user
---

# Harness Card — Claude Desktop & Claude Cowork (Desktop App)

A connected folder grants file access, not project skill discovery. Read `.agents/skills/guided-goal/SKILL.md` directly for zero-install use. With separate approval, build locally via `python3 -B scripts/sync-skills.py --build-claude-plugin --skill-set public`. Review all bundled files, including custom skills in an extracted vault. **Owner-action only:** Plugins → Add → Upload plugin → `work/build/carik-claude-plugin.zip`. “Add a plugin to your workspace” may share the plugin org-wide on Claude Team/Enterprise workspaces. Verify destination before upload. Compare the displayed Plugins version with the build output, reopen and check the actual `/` entry (expected `/carik-vault:guided-goal`) and first question. Rebuild and verify the version after updates; never upload automatically.

## Detection Signals
- **Surface:** Standard Claude Desktop / Claude Cowork GUI (macOS/Windows) without `CLAUDECODE` or the Claude Desktop **Code tab**.
- **Code-tab exclusion:** If running inside the Claude Desktop **Code tab** (`CLAUDE_CODE_DESKTOP_APP_VERSION` or live `Agent` + `SendMessage` + shell Code surface), do not use this card — load `references/claude-code.md` instead.
- **Tool surface:** Local folder read/write via Cowork workspace or filesystem MCP server (`.mcpb` / `claude_desktop_config.json`); typically no arbitrary shell/Python runner or `.claude/settings.json` CLI hook lifecycle.

## Official Capabilities & Carik Parity
- **Local folder access:** Direct read/write inside owner-designated local folders (Cowork) or via local MCP filesystem extensions (`.mcpb`).
- **Hooks:** `.claude/settings.json` CLI hooks are **not proven active** in Claude Cowork/Desktop. All safety, anti-prompt-injection, external-write permission, and `/incident` rules operate at the **text layer** (`AGENTS.md`, `.agents/Incidents.md`).
- **Python / PDF tools:** Assume no shell, Python or PDF tools until independently verified. Plugin discovery and Claude Code tab behavior prove neither execution nor hook enforcement here. Native Windows is text-only; assess WSL separately.
- **Native subagents:** Not assumed available in standard Cowork GUI chats (never assume `Agent` or hook enforcement).
- **Locally verified status:** Read, skill loading, and cross-harness continuity verified on macOS; hook execution not proven.

## `.agents/SOUL.md` Routing
- Use **Python-free sequential role-switching** in one thread (e.g., `Scout` -> `Researcher` -> `Worker` -> `Reviewer`/`Redteam` -> `Writer`/`Integrator`, `enforcement_achieved = honor`). Never claim native subagent or hook enforcement.
