---
host: claude-code
tier: 2
source: SRC-2026-12-14-09
status: active
---

# Tier 2 Host Adapter — Claude Code (CLI & Desktop Code Tab)

Load this card only when `harness-aware` confirms Claude Code — either Code CLI (`CLAUDECODE`) or the Claude Desktop **Code tab** (`CLAUDE_CODE_DESKTOP_APP_VERSION` when exposed) — outside verified Tier 1 Herdr, and the owner has explicitly requested a Tier 2 team. Never load this card for Claude Desktop Cowork.

## Required Lifecycle Surface

Require **both** native tools on either Code surface before spawning:
1. `Agent`
2. `SendMessage`

If either `Agent` or `SendMessage` is unavailable, do not run Tier 2 dispatch; fall back honestly to Solo or Tier 3 sequential execution.

## Project-Scoped Native Agent Definitions (`.claude/agents/`)

Enforced Tier 2 runs use two neutral, project-scoped definitions (no static `role`, `skills` preload, `write_envelope`, `memory`, MCP setup, or elevated `permissionMode`). Assigned local `skills[]` are read as Markdown data via `Read`:

- **`.claude/agents/carik-brain-read.md`:** `tools: [Read, Grep, Glob]` only. Read-only peer brain (`harness-allowlist` primary control). Excludes `Write`, `Edit`, `NotebookEdit`, `Bash`, `Skill`, and nested `Agent`/`Task`.
- **`.claude/agents/carik-brain-write.md`:** `tools: [Read, Grep, Glob, Write, Edit]` only. Authoring peer brain with `Bash`, `Skill`, `NotebookEdit`, and nested `Agent`/`Task` excluded. Every `Write` and `Edit` call is gated by `.agents/hooks/brain-lease-guard.py`. Coordinator executes all shell and test commands.

## Hook-Mediated Lease Enforcement (`brain-lease-guard.py`)

- **Fail-closed launcher:** `.claude/settings.json` wires a dedicated `PreToolUse` matcher group (`Agent|Task|Write|Edit|NotebookEdit|Bash`) through a fail-closed shell launcher that suppresses raw child/interpreter stderr and exits `2` with a controlled diagnostic if `python3` is missing, the hook is absent/symlinked, the hook denies, or startup fails (silent exit `0` on allow).
- **Session-bound two-file state:** The coordinator writes a routing-only selector `.agents/sessions/runs/.claude-sessions/<session_id>.json`, an immutable revision-free `.agents/sessions/runs/<run_id>/claude-roster.json`, and a single atomic `.agents/sessions/runs/<run_id>/agent-map.json` carrying `roster_sha256` (exact on-disk bytes of `claude-roster.json`), `current_attempts`, `used_agent_ids`, and `bindings`.
- **Per-brain & workspace invariants:** Every writer is bound to a verified canonical workspace root (no symlinked workspace aliases; `isolation: "none"` -> canonical project root; `isolation: "worktree"` -> that brain's registered git worktree, never main or a sibling worktree). More than one `ACTIVE` writer requires `isolation: "worktree"` with pairwise distinct verified worktree roots. In `claude-roster.json`, `write[]` uses explicit grant syntax: a trailing `/` (e.g., `docs/plan/`) grants strict descendants under that directory only (never the directory path itself or sibling prefixes), whereas a path without a trailing `/` (e.g., `work/file.md`) grants that exact file only (denying any descendants). Managed actors are hard-denied on `Bash`, `NotebookEdit`, `Agent`, `Task`, relative `file_path`, symlinks/hardlinks, and reserved control paths (`.claude/`, `.git`, `.agents/sessions/runs/`, `.agents/hooks/`).
- **Coordinator spawn matching:** Inside an active managed session, coordinator `Agent`/`Task` calls must specify `carik-brain-read` or `carik-brain-write`, match the roster's `expected_agent_type` and `isolation`, and begin `prompt` with `[brain:<brain_id>]`.

## Coordinator Preflight Verification (Mandatory Before Writes)

Because `brain-lease-guard.py` cannot observe out-of-band disabled hooks or resolved tool lists, the coordinator **must** verify all four checks on the active host before enabling any managed write phase:
1. Effective tool allowlist on the spawned brain (no write/shell tools on `carik-brain-read`; no `Bash`/`Skill`/`NotebookEdit` on `carik-brain-write`).
2. `agent_id` and `session_id` propagation in `PreToolUse`.
3. Actual hook denial and fail-closed launcher execution.
4. Same-ID `SendMessage` continuation in the intended workspace.

If any preflight check fails or is unverified (including unprobed Desktop Code tab surfaces), fall back to read-only or sequential execution rather than enabling parallel or hook-claimed writes.

## Spawn, Fork, Model, and Audit Rules

- **Independent initial positions:** Default to fresh/minimal `Agent` context for blind initial positions. Record the returned runtime ID, reuse it via `SendMessage`, and await completion notifications (no sleep polling).
- **`fork` exclusion:** `fork` is strictly forbidden inside enforced runs. Outside enforced runs, `fork` remains strictly advisory read-only with empty `write[]` and `effects[]` and is never assigned as reviewer or author.
- **Model & effort:** Use only supported model aliases (`opus | sonnet | haiku | fable`) and host-permitted effort levels approved with the roster.
- **Full pre/post workspace audit:** Because pre-use hooks cannot eliminate TOCTOU races, compare pre- and post-phase **tracked, staged, untracked, and relevant ignored** files per workspace root (not plain `git diff` alone) and run direct verification tests from the coordinator before integration.
- **Cancel/exit honesty:** Document host response and cancellation limits accurately; never claim process exit from turn completion or cancellation without direct evidence.

## Honest Advisory Disclosure

- `write_envelope = advisory`
- `enforcement_achieved = harness-allowlist` when observed host tool/worktree allowlists restrict access; report `per_brain_path_enforcement: hook` **only** when coordinator preflight directly verified live `brain-lease-guard.py` enforcement (out-of-band disabled, skipped, or timed-out hooks preclude claiming `per_brain_path_enforcement: hook`). Otherwise report `honor`.
- Tier 2 has **no OS sandbox (`sandbox-exec`)**, **no separate Reference Monitor**, and **no standalone Gate 5 approval**.
