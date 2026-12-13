---
name: harness-aware
description: >-
  Detect whether the active host is a CLI or Desktop App/ADE (100% Python-free), then load only the matching official-docs reference card to adapt hooks, subagents, SOUL.md routing, and safety parity honestly. Use on session start, /orient, or when asked "aplikasi apa ini", "cek harness", or "cek kapabilitas app".
---

# harness-aware

## Purpose

Make the agent explicitly aware of the host application running this vault (CLI vs. Desktop App/ADE) without guessing or hallucinating unsupported features. Load **only one** concise reference card from `references/` matching the detected host so context stays lean and `.agents/SOUL.md` chooses the right delegation mode.

## Procedure

1. **Inspect session tool surface (100% Python-free):**
   - Check which capabilities exist in this session: terminal/shell execution, native subagent spawning (`invoke_subagent`, `Agent`, Codex subagents), file edit/patch tools, and web/MCP tools.
2. **Inspect host environment signals (only if a shell is available):**
   - Check non-sensitive host markers when a terminal is present: `HERDR_ENV`, `ORCA_CLI_COMMAND`, `ORCA_TERMINAL_HANDLE`, `CLAUDECODE`, `CLAUDE_PROJECT_DIR`, `CODEX_HOME`, `ANTIGRAVITY_SOURCE_METADATA`, `TERM_PROGRAM`. Never read sensitive credential zones (`~/.ssh`, `~/.claude`, `~/.codex`, `~/.gemini`, `.env*`).
3. **Map to the matching reference card (load ONLY ONE file):**
   - Orca Desktop App (`ORCA_CLI_COMMAND` / `ORCA_TERMINAL_HANDLE` / `ORCA_ENVIRONMENT` / global `orca-cli` or `orca-orchestration`) -> `references/orca-desktop.md`
   - Claude Code CLI (`CLAUDECODE` / `CLAUDE_PROJECT_DIR` / `Bash` + `.claude/settings.json` hooks) -> `references/claude-code.md`
   - Claude Desktop / Claude Cowork (Desktop GUI, local folder / MCP, no CLI `CLAUDECODE`) -> `references/claude-desktop-cowork.md`
   - OpenAI Codex CLI (`apply_patch` + terminal / `.codex/hooks.json`) -> `references/codex-cli.md`
   - OpenAI Codex Desktop App (Desktop GUI + Codex workspace/threads) -> `references/codex-desktop.md`
   - ChatGPT Desktop App (macOS/Windows local folder / ChatGPT Work, no local hooks) -> `references/chatgpt-desktop.md`
   - Google Antigravity Desktop App / IDE (`invoke_subagent` / `run_command` / Auxiliary Pane GUI) -> `references/antigravity-app.md`
   - Google Antigravity CLI (`agy`, terminal UI + `ANTIGRAVITY_SOURCE_METADATA` + `.agents/hooks.json`) -> `references/antigravity-cli.md`
   - OhMyPi / Pi (`omp`, `pi`) or Cursor / Windsurf / Kiro / Zed / DeepSeek -> `references/omp-pi-and-others.md`
   - **On-request media retention (separate from host detection):** Only when the owner asks to generate, save, or retain AI-generated images or videos, load `references/generated-media.md` on demand (never auto-load during routine host detection).
4. **Clarify once if ambiguous (GUI without terminal):**
   - If no shell is available and tool introspection cannot distinguish between two desktop apps (e.g., ChatGPT Desktop vs. Claude Cowork), ask the owner one brief question naming the likely apps, then read the confirmed card.
5. **Apply host-accurate behavior & `.agents/SOUL.md` routing:**
   - Use the loaded card's capability matrix to pick the honest delegation mode (`pane-management` if CLI + `HERDR_ENV=1`, native `subagents` if supported, or sequential `role-switching` in terminal-less GUIs) and honest safety parity (hook-enforced vs. text-enforced).
6. **Fail-open freshness check:**
   - Every reference card carries a `verified_date` and official vendor documentation links. If a live session tool behaves differently from the card, trust live observed tool behavior and, when online, verify against the official docs link before making claims.

## Rules & Boundaries

- **100% Python-free:** Detection and card reading must never require Python, Git, or a terminal.
- **Load one card only:** Never load all 9 reference cards into context at once.
- **No fabricated capabilities:** Never claim native hooks, terminal access, or subagent execution when the active host lacks them.
- **Respect security boundaries:** Detection must never inspect `~/.claude`, `~/.codex`, `~/.gemini`, `~/.ssh`, or `.env*`.

## Output & Verification

1. Active host identified as CLI or Desktop App/ADE with the exact detection basis (tool surface, env marker, or owner confirmation).
2. Exactly one matching `references/<harness>.md` file read.
3. Active `.agents/SOUL.md` delegation mode and hook/text safety parity stated accurately in the owner's language.
