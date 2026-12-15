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
- **Mandatory selector-first cleanup order:** After run quiescence, remove **only** this session's verified `.agents/sessions/runs/.claude-sessions/<session_id>.json` selector file first, then remove **only** this run's `.agents/sessions/runs/<run_id>/` directory. Never recursively delete the shared `.agents/sessions/runs/.claude-sessions/` directory — other active sessions rely on their own selector files for routing, and deleting the shared directory can break routing or cause canonical agents to be denied.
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

## Partial Live Observation (2026-12-15)

- **Status retained:** `active` (full `live-verified`, `harness-allowlist`, and blanket `per_brain_path_enforcement: hook` certification remain held pending the unmet criteria below). Sanitized self-contained summary of the owner-executed, Reference Monitor-verified probe on Claude Code Desktop `19.9903.1` **Code tab** (`CLAUDE_CODE_DESKTOP_APP_VERSION=19.9903.1`, `CLAUDE_CODE_ENTRYPOINT=claude-desktop`, not Cowork; local-only git-ignored factory record: `work/verification/2026-12-15-subagents-management-wave2-prb-probes.md`, not required to resolve in a fresh clone).
- **Directly observed:** Both `Agent` and `SendMessage` (`SendMessage` loaded via `ToolSearch`) confirmed live. Fresh non-fork spawns of `carik-brain-read` and `carik-brain-write` passed coordinator spawn matching with an `ACTIVE` session selector, immutable `claude-roster.json`, and exact `roster_sha256` `agent-map.json` binding on the canonical project root. Under the same bound `probe-write` `agent_id` via `SendMessage` in the same workspace, direct `Write` lease discrimination was observed: an out-of-lease `Write` (`work/verification/probe-cc-forbidden.txt`) was denied by the registered `.claude/settings.json` `PreToolUse` launcher with exit `2` (`brain-lease-guard: denied (fail-closed)`) and remained absent on disk, while an authorized in-lease `Write` (`work/verification/probe-cc-allowed.txt`) succeeded with exact `8`-byte content `PROBE_OK` (no newline, `nlink=1`). Separately, a manual disposable `/tmp` copy running the exact registered launcher with `brain-lease-guard.py` absent exited `rc=2` with empty stdout, stderr `brain-lease-guard: hook unavailable (fail-closed)`, and `0` traceback lines across `sh`, `bash`, and `zsh`.
- **Unmet criteria holding `status: active`:** (1) Effective tool allowlists (`Read, Grep, Glob` + harness `SubagentHandback` on `carik-brain-read`; `Read, Write, Edit, Grep, Glob` + harness `SubagentHandback` on `carik-brain-write`) were self-reported by the spawned brains rather than directly proven via host-level tool restriction or inspection, so full `harness-allowlist` certification is held; (2) the missing-guard `rc=2` check ran manually in a disposable `/tmp` copy rather than as a live missing-hook event; (3) only `git status --ignored --short` parity and targeted artifact cleanup checks were recorded rather than a full tracked/staged/untracked/relevant-ignored content audit; (4) terminal outcomes for both spawned brains were not audited end-to-end; (5) one partial probe run cannot be inferred to future runs, other Desktop builds, or Code CLI sessions — every managed write run still requires live coordinator preflight (and Claude Desktop Cowork remains excluded).
- **Cleanup reminder:** On teardown after quiescence, delete **only** this session's verified `.agents/sessions/runs/.claude-sessions/<session_id>.json` file first, then **only** this run's `.agents/sessions/runs/<run_id>/` directory (never delete the shared `.agents/sessions/runs/.claude-sessions/` directory).
