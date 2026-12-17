# Antigravity tool mapping for pstack

The Antigravity CLI (`agy`) loads the native pstack plugin manifest, the skills, the four plugin subagents, and the `SessionStart` hook. Resolve each Claude Code tool, model, and path a pstack skill names here.

## Tool actions

| pstack / Claude action | Antigravity equivalent |
|------------------------|------------------------|
| Read a file | `read_file` |
| Create a file | `write_file` |
| Edit a file | `edit_file` |
| Run a shell command | `run_command` (and `manage_task` to inspect, send input to, or kill background tasks) |
| Search file contents / find files | Run `rg` to search file contents and `rg --files` or `fd` to find files via `run_command` |
| Fetch a URL / search the web | `search_web` or `curl` via `run_command` |
| Invoke a skill (the `Skill` tool, `/command`) | Use `read_file` on the path in the `<skills>` catalog. Read `poteto-mode/SKILL.md` in full: the native loader includes only the first 24,000 bytes of a skill body. |
| Dispatch a subagent (the `Agent`/`Task` tool) | `invoke_subagent` with `TypeName`, `Role`, `Prompt`, `Model`, and `Workspace` |
| Dispatch N parallel subagents in one turn | N `invoke_subagent` calls in one response |
| Wait for a subagent result | End the turn (call no more tools). Antigravity resumes the session automatically when a subagent sends a message or finishes. |
| Continue or steer a subagent (`SendMessage`) | `send_message` with `Recipient` set to the subagent's `conversationId` and `Message` |
| List or stop subagents | `manage_subagents` with `Action: "list"`, `"kill"`, or `"kill_all"` and `ConversationIds` |
| Track tasks (the todolist; `TaskCreate` / `TaskUpdate`, or `TodoWrite` on Claude Code) | Keep an uncommitted `todo.md` Markdown checklist in the work dir (or `.audit/<task-slug>.todo.md` when sessions share a checkout) |
| Ask the human a fixed-choice question (`AskUserQuestion`) | `ask_question` with `questions` (`question`, `options`, `is_multi_select`) |
| Schedule a self-paced re-invocation (`ScheduleWakeup`, the `loop` skill) | `schedule` with `DurationSeconds` (one-shot timer) or `CronExpression` (recurring schedule) and `Prompt` |
| Call an MCP tool (`mcp__<server>__<tool>`) | Call the MCP tool directly as declared in the session's tool list |

## Subagent policy

Use `.agents/agent-sources/poteto-agent.md` only as an inert reference for approved Tier 1 or Tier 2 delegation. No role is auto-registered.

- The plugin's four agent files (`poteto-agent` or `poteto-agent`, `comment-sicko` or `comment-sicko`, `thermo-nuclear-review-subagent` or `thermo-nuclear-review-subagent`, and `thermo-nuclear-code-quality-review-subagent` or `thermo-nuclear-code-quality-review-subagent`) register in `<subagents>` without a `tools:` frontmatter list, so Antigravity loads them as read-only without `write_file`, `edit_file`, `run_command`, or MCP tools.
- `poteto-agent` and `general-purpose` map to `TypeName: "self"` when the subagent writes files, runs commands, or uses MCP tools. Use `TypeName: "poteto-agent"` or `TypeName: "research"` only for read-only work that needs no shell or MCP access.
- Give each `poteto-mode` delegate the installed path to `poteto-mode/SKILL.md` from the `<skills>` catalog. Expand `~` to the user's home directory and tell the subagent in `Prompt` to read the entire file with `read_file`, including the model and reasoning effort sections at the end.
- `invoke_subagent` always runs asynchronously in the background, so `run_in_background: true` needs no extra flag.
- `readonly: true` (reviewers, explorers, critics) maps to `TypeName: "research"` or one of the read-only plugin agent types when no shell, MCP, or write tools are needed. When a read-only subagent needs `run_command` or MCP tools, use `TypeName: "self"` and tell it in `Prompt` not to write files.
- `isolation: "worktree"` maps to `Workspace: "share"` (creates a shared git worktree-style workspace) or `Workspace: "branch"` on `invoke_subagent`, or a manual `git worktree add` path named in `Prompt`.
- Keep the rest of the policy unchanged. Pass file pointers not inlined context, and review every subagent's diff yourself.

## Model names

Skills name Claude Code model aliases in their Models sections. On Antigravity (`agy`), `invoke_subagent`'s `Model` parameter accepts `inherit` (default, uses the parent's model), `flash_lite`, `flash`, and `pro`.

- Pass the role's model as `Model` on `invoke_subagent`. For `inherit-parent` or `auto`, omit `Model`.
- Roles that default to the worker model (`feature, refactoring`): the worker model the user chose.
- Roles that default to the strongest model (`strongest judgment`): the strongest model the user chose.
- Diverse-model panels (`arena`, `interrogate`): the adversarial signal comes from model diversity. Use distinct available models and report when the panel shares a model family.


## Session routing hook


## Driver and bundled skills pstack references

The [driver policy](../SKILL.md#non-negotiables) selects the app driver. For skills and drivers named by these workflows, use these Antigravity equivalents:

| Skill or driver named in pstack | On Antigravity |
|---------------------------------|----------------|
| `run` (drive a CLI/TUI to see a change work) | Run the app yourself via `run_command` and observe the real output. |
| Project UI driver | Use the project's verification skill under `.agents/skills/` or `.claude/skills/`, or drive the UI with browser/CLI tools. |
| `plugin-dev:skill-development` (Claude's SKILL.md authoring guidance) | Read Antigravity's built-in `agy-customizations` skill (`docs/skills.md`). Keep `name` plus `description` frontmatter and progressive disclosure under 24 KB per `SKILL.md`. |

Project skills, the ones `create-verification-skill` writes under `.claude/skills/`, load from `.agents/skills/` (or `.claude/skills/` when registered) in the workspace.

## Per-skill notes

Most skills need only the tables above. These need one more mapping:

| Skill | On Antigravity |
|-------|----------------|
| `interrogate` | Each adversary is an `invoke_subagent` call with `Model` from the sheet. |
| `architect` | A large or contested design goes through the **arena** skill: one `invoke_subagent` call per runner, each with a `Model` from the sheet's `arena runners` line. |
| `how` | The one read-only subagent maps to `invoke_subagent`. |
| `arena` | The parallel candidates and the cross-judge map to `invoke_subagent` calls with the sheet's panel lines. |
| `no-comments` | Dispatch `comment-sicko` via `invoke_subagent` with `TypeName: "comment-sicko"`. |
| `thermos` | Dispatch both review subagents via `invoke_subagent` with `TypeName: "thermo-nuclear-review-subagent"` and `"thermo-nuclear-code-quality-review-subagent"`, with the full diff and file excerpts in `Prompt`, since both types are read-only. |
| `subagents-management` | Each worker is an `invoke_subagent` call; use `Workspace: "share"` or `git worktree add` for writing workers. |
| `teach` | Running `how` and `why` in parallel maps to two `invoke_subagent` calls in one response; image generation uses `image-generator` via `invoke_subagent`. |
| `why` | List MCP servers from the tools Antigravity exposes to the session, not from Claude Code's MCP files. |
| `figure-it-out` | Each principle skill it names resolves like any other skill (Tool actions above). |
| `typescript-best-practices` | Each principle skill it names resolves like any other skill (Tool actions above). |
| `work/verification/` | Check the log against this session's transcript or context, not a Claude Code transcript. |
| `create-verification-skill` | Write the generated skill where Antigravity discovers project skills, `.agents/skills/verify/`, instead of `.claude/skills/verify/`. |
| `maintain-verification-skill` | The parallel per-feature source readers map to `invoke_subagent` fan-out; the project-local skill lives under `.agents/skills/`. |
| `create-formal-verification-skill` | Write the generated skill to `.agents/skills/<area>/`, named for the area it verifies. |
| `maintain-formal-verification-skill` | Project skills, the formal verification skill among them, live under `.agents/skills/`. |

## Vendored scripts


## Instructions file

