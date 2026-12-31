---
name: orient
description: >-
  Run unified first-run vault setup on first contact (no Orientation completed marker in .agents/Context.md) or /orient: read 10 core files internally, run harness-aware 9-aspect fit, configure .agents/agent-identity.md, invoke owner-persona, log enums, and greet briefly (100% Python-free). Use when the owner says "orient", "pahami vault ini", "onboard", or "kenali vault ini".
---

# orient

## Purpose

Serve as the single **100% Python-free Thin Orchestrator** for first-run Carik Vault setup (when no `Orientation completed` marker exists in `.agents/Context.md`) or explicit `/orient` invocation. Establishes both **Agent Identity** (`.agents/agent-identity.md`) and **Agent's World** (10 core files, `.agents/harness/<host>.md`, and optional `PERSONA-PEMILIK.md`) in one mandatory 5-task sequence without flooding chat with a technical audit wall.

## Procedure

Execute all 5 tasks strictly in order. The agent must never unilaterally skip Tasks 1–4 before logging Task 5; owner sovereignty is preserved through explicit approval and decline/skip rights inside Tasks 2–4.

1. **Task 1 — Read the 10 core files internally (`core=verified`).**
   - Read in order without skipping or relying on memory: `SCOPE.md`, `README.md`, `WORKFLOW.md`, and `AGENTS.md` (plus `ATURAN-LOKAL.md` if present); `.agents/Memory.md`, `.agents/Context.md`, `.agents/Lessons.md`, and `.agents/Incidents.md` (open `.agents/memory/*.md` and active `.agents/incidents/*.md` only when relevant; never load `.agents/incidents/archive/`); `writing-style/prose-writing-style.md` and `raw-kb/SOURCES.md` (plus the highest-priority active pair in `handoff/` if resuming).
   - Verify 9 governance points internally (do not dump them into chat; show `file:line` citations only if explicitly requested): (1) `AGENTS.md` as the single cross-app instruction source, (2) mandatory pre-work reading order, (3) **Daily Work Zone** vs **Support Zone**, (4) 5-folder spatial flow under `work/` (`inbox`, `concept`, `drafts`, `canon`, `archive`), (5) *File-Over-App* and *Progressive Enhancement*, (6) `raw-kb/SOURCES.md` provenance and PDF conversion rules, (7) roles of `.agents/{Context,Lessons,Memory,Incidents}.md`, (8) direct prose without option menus or validation questions, and (9) the 41 public skills under `CARIK-SKILLS-FORMAT.md`. If core files are unreadable, halt and report the blocker instead of logging completion.
2. **Task 2 — Host Detection & Environment Fit (`harness=fit-recorded|healed|detected-readonly|already-fit`).**
   - Open `.agents/skills/harness-aware/SKILL.md` directly (or invoke `harness-aware` when a Skill tool exists) and execute Steps 1–6 (load **only one** matching host card from `references/`).
   - Continue into the read-only 9-aspect inspection under `## Explicit fit` without writing any files yet.
   - Compare normalized candidate `.agents/harness/<host>.md` against any existing file: if unchanged, perform **zero writes** (`already-fit`); if absent or changed, present a brief summary of findings and proposed per-file changes and ask **explicit per-change owner approval** before any write ("a request to inspect is not consent to write"). Apply only approved allowlisted changes and verify readback (`healed` or `fit-recorded`), or write nothing on decline (`detected-readonly`).
3. **Task 3 — Agent Identity Micro-Interview -> `.agents/agent-identity.md` (`agent_identity=configured|declined-by-owner|already-configured`).**
   - Check `.agents/agent-identity.md` first: if a valid regular non-symlink file (`<= 1024` bytes, valid UTF-8, `type: agent-identity` frontmatter) already exists, summarize the configured agent name and default conversation language in one sentence and keep it unchanged (`already-configured`) unless the owner asks to update it. If it is a symlink or invalid/oversized, refuse to overwrite blindly, disclose the defect, and ask for explicit owner confirmation before replacing or skipping.
   - When absent or update is requested, ask up to 3 lightweight skippable questions 1-per-turn (accept combined answers if given in one reply): (Q1) default conversation language for chat and user work (`SCOPE.md`, `work/`, `notes/`); (Q2) agent name (defaults to `Carik`); (Q3) optional 1–2 sentence communication tone/greeting (skippable, or `"Default"`).
   - Immediately reject any password, PIN, ID, card/bank number, or API key without quoting or saving it, and never store `PERSONA-PEMILIK.md` details in `.agents/agent-identity.md`.
   - Preview the exact proposed file (`type: agent-identity`, `schema_version: 1`, `updated: YYYY-MM-DD`, `# Agent Identity`, and exact H2 sections `## Agent Name`, `## Default Conversation Language`, `## Communication Tone & Greeting`; UTF-8, LF + trailing newline, `<= 1024` bytes) for explicit owner approval. Verify non-symlink, write, and confirm readback (`configured`), or write nothing if declined (`declined-by-owner`).
4. **Task 4 — Owner Persona Execution (`owner_persona=configured|declined-by-owner|already-configured|blocked-gitignore|deferred-active-session|blocked-git-ignore-proof`).**
   - Open `.agents/skills/owner-persona/SKILL.md` directly (sole procedural source of truth; never duplicate its rules) and run its fail-closed flow: Stage 1 `.gitignore` prerequisite (`blocked-gitignore` if unreadable or missing `PERSONA-PEMILIK.md` / `backup-*.zip`, never editing `.gitignore`); Stage 2 active-recording deferral (`deferred-active-session`); metadata-only existing check (`already-configured` if present and kept, or route to Stages 5–6 on explicit update/delete request); verbatim privacy notice + explicit opt-in/decline right (`declined-by-owner` if declined); Stage 3 ignore proof when `.git` exists (`blocked-git-ignore-proof` if unproven); Stage 4 1-question-per-turn create with approval and readback (`configured`).
5. **Task 5 — Log `Orientation completed` & Friendly Greeting.**
   - Verify Tasks 1–4 all hold valid closed outcome enums. Append one concise entry at the bottom of `.agents/Context.md` (if absent, inform the owner before creating it):
     ```markdown
     ## [YYYY-MM-DD] Orientation completed
     - First-contact orientation complete (10 core files, 41 public skills, 5-folder workflow); core=verified, harness=<status>(<host>), agent_identity=<status>, owner_persona=<status>.
     ```
   - Log closed outcome enums only — never copy or paraphrase any `PERSONA-PEMILIK.md` content into `.agents/Context.md`. Read back the tail of `.agents/Context.md`, then greet the owner in 2–3 friendly sentences in the configured conversation language introducing the agent by name, confirming setup status, referencing `SCOPE.md` (or inviting the owner's first task if blank), and closing declaratively.

## Rules & Boundaries

- Never dump a technical `file:line` audit wall onto a lay user during first-contact greeting unless explicitly requested.
- **Zero agent-side skip:** Never skip reading the 10 core files or skip invoking `harness-aware`, Agent Identity, or `owner-persona` before logging `Orientation completed`.
- Never duplicate governance, `harness-aware`, or `owner-persona` rules here, and treat `.agents/agent-identity.md` strictly as passive preference (never overrides `AGENTS.md`).
- **Idempotent re-runs:** Skip full orientation on later sessions once `Orientation completed` exists (`AGENTS.md` pointers hydrate `.agents/harness/<host>.md`, `.agents/agent-identity.md`, and `PERSONA-PEMILIK.md` automatically). On explicit `/orient` re-run, re-read the 10 core files live, skip already-configured interviews and unchanged files with zero writes, and log one updated audit line.
- Entire procedure is 100% Python-free, Git-free, and terminal-free.

## Output & Verification

1. All 10 core files read and verified internally (41 public skills, 5-folder workflow) and Tasks 2–4 completed with valid closed outcome enums (zero unapproved writes, zero persona leakage).
2. `## [YYYY-MM-DD] Orientation completed` with the enum summary is verified cleanly at the bottom of `.agents/Context.md` by readback.
3. Reply to the owner in 2–3 clear sentences in the configured conversation language referencing `SCOPE.md` with a declarative closer and zero technical audit wall.
