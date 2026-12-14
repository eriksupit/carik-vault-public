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
   - Check which capabilities exist in this session: terminal/shell execution, full native subagent lifecycle operations (spawn, address/follow-up, wait/notify, inspect, and stop/cancel — not just spawn examples), file edit/patch tools, and web/MCP tools.
2. **Inspect host environment signals (only if a shell is available):**
   - Check non-sensitive host markers when a terminal is present: `HERDR_ENV`, `ORCA_CLI_COMMAND`, `ORCA_TERMINAL_HANDLE`, `ORCA_ENVIRONMENT`, `ORCA_DEV_REPO_ROOT`, `CLAUDECODE`, `CLAUDE_PROJECT_DIR`, `CLAUDE_CODE_DESKTOP_APP_VERSION`, `CODEX_HOME`, `ANTIGRAVITY_SOURCE_METADATA`, `TERM_PROGRAM`. Never treat globally installed Orca skills as host authority, and never read sensitive credential zones defined by `AGENTS.md` (including `.env*`, shell profiles, and user-home credential or agent-config directories).
3. **Map to the matching reference card (load ONLY ONE file; precedence: verified Herdr Tier 1 > verified enclosing Orca > relevant host):**
   - Orca Desktop App (enclosing `ORCA_CLI_COMMAND` / `ORCA_TERMINAL_HANDLE` / `ORCA_ENVIRONMENT` / `ORCA_DEV_REPO_ROOT` outside verified Herdr) -> `references/orca-desktop.md`
   - Claude Code CLI or Claude Desktop Code tab (`CLAUDECODE` / `CLAUDE_PROJECT_DIR` / `CLAUDE_CODE_DESKTOP_APP_VERSION` with `Agent` + `SendMessage` and shell/hooks) -> `references/claude-code.md`
   - Claude Desktop / Claude Cowork (Desktop GUI without Code tab or `CLAUDECODE`; local folder / MCP) -> `references/claude-desktop-cowork.md`
   - OpenAI Codex CLI (`apply_patch` + terminal / `.codex/hooks.json`) -> `references/codex-cli.md`
   - OpenAI Codex Desktop App (Desktop GUI + Codex workspace/threads) -> `references/codex-desktop.md`
   - ChatGPT Desktop App (macOS/Windows local folder; distinguishes ChatGPT Work `collaboration` surface vs. standard sequential Desktop, no local hooks) -> `references/chatgpt-desktop.md`
   - Google Antigravity Desktop App / IDE (`define_subagent`, `invoke_subagent`, `send_message`, `manage_subagents`, `run_command`, Auxiliary Pane GUI) -> `references/antigravity-app.md`
   - Google Antigravity CLI (`agy`, terminal UI + `ANTIGRAVITY_SOURCE_METADATA` + `.agents/hooks.json`) -> `references/antigravity-cli.md`
   - OhMyPi / Pi (`omp`, `pi`) or Cursor / Windsurf / Kiro / Zed / DeepSeek -> `references/omp-pi-and-others.md`
   - **On-request media retention (separate from host detection):** Only when the owner asks to generate, save, or retain AI-generated images or videos, load `references/generated-media.md` on demand (never auto-load during routine host detection).
4. **Clarify once if ambiguous (GUI without terminal):**
   - If no shell is available and tool introspection cannot distinguish between two desktop apps (e.g., ChatGPT Desktop vs. Claude Cowork), ask the owner one brief question naming the likely apps, then read the confirmed card.
5. **Apply host-accurate behavior & `.agents/SOUL.md` routing:**
   - These central gates override broader individual reference-card defaults and never silently replace an explicit Herdr Tier 1 request. Use the loaded card's capability matrix to pick the honest delegation mode:
     - **Tier 1 (verified Herdr):** `HERDR_ENV=1` + `sandbox-exec` + local `pane-management`.
     - **Tier 2 (native subagents):** Only when the owner explicitly requests a team or parallel subagents, the active host exposes verified full lifecycle operations, the project's local skill catalog (`.agents/skills/manifest.json` or `.agents/skills/README.md`) and live `SKILL.md` file provide an installed Tier 2 workflow, **and** that installed workflow explicitly supports the verified active host (`write_envelope = advisory`, honest `enforcement_achieved`).
     - **Solo / Tier 3 (or blocked):** Execute small tasks Solo; when native lifecycle operations, a local Tier 2 workflow, or a matching supported host adapter are absent, degrade honestly to sequential `role-switching` (`enforcement_achieved = honor`), or stop and report `BLOCKED` if an unavailable route was explicitly required.
   - State hook-enforced vs. text-enforced safety parity honestly.
6. **Fail-open freshness check:**
   - Every reference card carries a `verified_date` and official vendor documentation links. If a live session tool behaves differently from the card, trust live observed tool behavior and, when online, verify against the official docs link before making claims.

## Rules & Boundaries

- **100% Python-free:** Detection and card reading must never require Python, Git, or a terminal.
- **Load one card only:** Never load all 9 reference cards into context at once.
- **No fabricated capabilities:** Never claim native hooks, terminal access, or subagent execution when the active host lacks them.
- **Respect security boundaries:** Detection must never inspect sensitive credential zones prohibited by `AGENTS.md` (user-home credential/agent-config directories, `.env*`, or shell profiles) and has zero dependency on user-global skill directories.

## Output & Verification

1. Active host identified as CLI or Desktop App/ADE with the exact detection basis (tool surface, env marker, or owner confirmation).
2. Exactly one matching `references/<harness>.md` file read.
3. Active `.agents/SOUL.md` delegation mode and hook/text safety parity stated accurately in the owner's language.
