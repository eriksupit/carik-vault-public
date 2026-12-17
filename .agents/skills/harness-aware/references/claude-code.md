---
harness: claude-code
surface: cli-and-code-tab
verified_date: 2026-12-17
official_docs:
  - https://code.claude.com/docs/en/skills
  - https://code.claude.com/docs/en/hooks
  - https://code.claude.com/docs/en/sub-agents
  - https://code.claude.com/docs/en/settings
---

# Harness Card — Claude Code (CLI & Desktop Code Tab)

## Detection Signals
- **Environment:** `CLAUDECODE=1`, `CLAUDE_PROJECT_DIR`, or `CLAUDE_CODE_DESKTOP_APP_VERSION` (Claude Desktop **Code tab**) set; optional `HERDR_ENV=1` inside Herdr. Do not confuse with Claude Desktop Cowork (`references/claude-desktop-cowork.md`).
- **Tool surface:** `Bash`, `Read`, `Edit`, `Write`, `Grep`, `Glob`, `Skill`, plus native subagent lifecycle tools (`Agent` and `SendMessage`).
- **Entry pointer:** Reads `CLAUDE.md` (thin pointer to `AGENTS.md`) and `.claude/settings.json`.

## Official Capabilities & Carik Parity
- **Local folder & terminal:** Full local workspace access with Bash/Python execution on both CLI and Desktop Code tab.
- **Hooks:** Claude Code supports lifecycle hook events (`SessionStart`, `UserPromptSubmit`, `PreToolUse`, `PostToolUse`, `Stop`) in `.claude/settings.json`, but active enforcement depends on the wiring observed in the current vault and `python3` availability. Participant ZIP installs wire `PreToolUse` only (`public-pretool.py`, guarded by Python availability, with no `Agent` matcher), surfacing native `ask` prompts for ordinary external folder writes and hard-blocking (`exit 2`) sensitive credential zones; never imply factory hook wiring in participant vaults, and do not assume per-subagent write-lease hooks or custom read-only agent definitions unless explicitly verified in the active workspace.
- **Native subagents:** Supported on both Code CLI and Desktop Code tab **only** when **both** `Agent` and `SendMessage` are verified live (`write_envelope = advisory`; worktree isolation is a workspace feature, not per-path proof).
- **MCP & skills:** Claude Code supports MCP servers. The Code tab and CLI use `.claude/skills/<name>/SKILL.md`, not the canonical `.agents/skills/` store. Request `harness-aware fit` for a reviewed real-copy projection in this checkout. Before approval disclose that project `simplify` can run before commits; offer persistent `--exclude-skill simplify`. Repeat fit per linked worktree to avoid using main checkout skills.
- **Activation:** Reopen, inspect `/skills` for every projected name and invoke `/carik-guided-goal` or use + → Slash commands. Enterprise overrides Personal, then Project. Record shadowing as `owner-action`; never infer activation from files. The 13 previously observed overlaps (including `simplify` and `bootstrap`) are examples, not a fixed list.
- **Locally verified status:** Tested on macOS; Linux/WSL partial; Windows native falls back to text layer where `python3` is absent.

## `.agents/SOUL.md` Routing
- **Tier 1 (verified Herdr):** If `HERDR_ENV=1` and `sandbox-exec` are verified with local `pane-management`, use `pane-management` (OS-enforced disjoint write boundaries).
- **Tier 2 (capable Code surface):** Outside Herdr, when the owner explicitly requests a team, both `Agent` and `SendMessage` are verified live, and the project's local skill catalog and `SKILL.md` file provide an installed Tier 2 workflow, route to Tier 2 native subagents (`write_envelope = advisory`, honest `enforcement_achieved = harness-allowlist | honor`).
- **Solo / Tier 3:** Execute small tasks Solo; if `Agent`, `SendMessage`, or a local Tier 2 workflow is unavailable, degrade honestly to Tier 3 sequential role-switching (`enforcement_achieved = honor`).
