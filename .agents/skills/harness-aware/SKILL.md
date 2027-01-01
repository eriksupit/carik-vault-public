---
name: harness-aware
description: >-
  Detect the active CLI or desktop host read-only and load one matching card on session start or "cek harness". Explicit harness-aware fit or owner-invoked /orient Task 2 runs read-only 9-aspect inspection, proposes owner-approved vault-local repairs, and records host evidence (Python-free).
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
   - The first agent the owner opens is the primary brain / Reference Monitor. Apply the five delegation exceptions before routing. Delegate deliverables and edits by default. These gates override broader card defaults; never silently replace an explicit Herdr request.
   - **Tier 1:** Require verified Herdr (`HERDR_ENV=1`), `sandbox-exec` and an installed local pane workflow. **Tier 2:** Require all lifecycle operations in step 1, a matching host adapter and an installed Tier 2 workflow verified in the local skill catalog and live `SKILL.md`. Report `write_envelope = advisory` and `enforcement_achieved = harness-allowlist` only for observed host restrictions, otherwise `honor`. Without either route, disclose Tier 3 before work.
   - For delegation, propose the roster/Goal Contract and wait for explicit owner consent (standing session consent plus roster/Goal Contract approval, or one combined per-run approval). Never auto-spawn or silently execute required delegation inline. Record and disclose a decline as the owner's Solo override. Report `BLOCKED` if required isolation, independent review or an explicitly required route is unavailable.
   - Follow the five delegation exceptions (canonical table in factory `AGENTS.md`, summarized here for standalone vaults): inline work is allowed only for (1) bounded read-only intake/lookups, (2) trivial Solo: one file, <= 5 changed non-logic lines (typo, label or copy; never multi-file or logic), or an explicit owner Solo request (disclosed), (3) Tier 3 sequential `role-switching` (`enforcement_achieved = honor`, `new chat` boundaries; never claim delegation or independent review) when outside Tier 1 and native lifecycle is unverified or no Tier 2 workflow is installed, (4) monitor-retained Git integration after teardown, and (5) owner-only facts, approval/`REC-n` gates, and read-only `BLOCKED` recovery.
   - State hook-enforced vs. text-enforced safety parity honestly.
6. **Fail-open freshness check:**
   - Every reference card carries a `verified_date` and official vendor documentation links. If a live session tool behaves differently from the card, trust live observed tool behavior and, when online, verify against the official docs link before making claims.

7. **Stop after read-only detection on passive session start or `"cek harness"`; continue for explicit `harness-aware fit` or owner-invoked `/orient` Task 2.** Consult the matching local record if present, not as authority. For `fit` or `/orient` Task 2, continue into the read-only 9-aspect inspection below; a request to inspect is not consent to write.

## Explicit fit (Python optional; native file route always available)

Use native file tools, including on hosts without shell, Git or Python. Identify the profile from local release metadata and entry instructions. If uncertain, use participant restrictions. Use the detected card's fixed host slug, not free-form input. For the shared editor card use `omp`, `pi`, `cursor`, `windsurf`, `kiro`, `zed` or `deepseek` as observed. If the host is ambiguous, clarify before choosing a path. Never follow links outside the vault or overwrite linked, ambiguous or concurrently changed targets; if safety or write access cannot be established, report `owner-action` in chat without claiming persistence.

### Inspect all nine aspects in order

1. **Entry instructions:** Verify live loading of `AGENTS.md` directly or via the host pointer. Distinguish manual reads from automatic activation.
2. **Skills discovery:** Compare the local catalog and installed skill files with actual discovery, autocomplete and invocation separately. Check `orca-bots` only where installed. Give the manual file route for installed skills missing from search. Codex: open the vault root and check `$guided-goal` → Project. ChatGPT Work: installation is `owner-action`, not project discovery. Cowork: uploading `work/build/carik-claude-plugin.zip` is `owner-action` and may share skills org-wide on Team/Enterprise. Never upload during fit.
   - Compare Project source labels with active plugin names. Flag duplicate discovery or a plugin shadowing a local skill as `owner-action`; verify the selected source by invocation. Never change global settings.
   - For `claude-code` only, when Python is already verified and execution supported, preview `python3 -B scripts/sync-skills.py --wire-project` before approval. Otherwise use the manual route below. Disclose that Claude Code can run project `simplify` before commits; offer `--exclude-skill simplify` (persists until `--include-skill simplify` or `--clear-exclusions`). After per-change approval repeat with `--apply` and the agreed exclusions. Never replace unowned or locally edited files. Skip unchanged writes.
   - Without Python, preview then copy only approved, non-excluded `.agents/skills/<name>/` trees as regular files under `.claude/skills/`, including references and scripts but skipping `__pycache__`, `*.pyc`, `test_*.py` and `.DS_Store`. Stop on links, collisions, reserved names or uncertain ownership. Preserve foreign directories. Compare all files and write `.claude/skills/.carik-projection.json` with `{"schema_version":1,"source_root":".agents/skills","digest_mode":"unverified-manual","built_date":null,"excluded_skills":[],"skills":[]}` using the release date if available, actual exclusions and every copied skill name in `skills`. Do not downgrade a hashed manifest.
   - Reopen Claude Code. Check **every** projected name in `/skills` against live source labels. Record Personal or Enterprise winners as shadowed `owner-action`; verify Project invocation separately. Do not read global stores.
3. **Subagent roles:** Check the lifecycle and local routing gates in step 5. Use `references/subagent-brief-template.md` as a neutral brief, not another host card. Record missing roles and any third-party ownership; never infer dispatch from a role file.
4. **Safety hooks:** Compare local event wiring with live activation, trust and tool availability. A config file is not proof. Check visible SessionStart messages for a plugin double-injecting a routing instruction already supplied by the vault. Report duplicate injection as `owner-action`; do not install or disable plugins. Record unproven enforcement as `unsupported` / `text-enforced`; never weaken safety rules.
5. **Slash commands:** Enumerate actual `.agents/commands/*.md` files and compare names with the active command list and safe resolution. Record manual-only access separately; do not execute commands with side effects as probes.
6. **Permissions/sandbox:** Record observed folder grants, approval boundaries and actual enforcement. Never request broader access to make a check pass.
7. **Host built-in memory:** Verify that live vault files and `.agents/Memory.md` take priority over app memory; never copy private memory contents.
8. **Toolchain:** Start with native evidence. Record terminal, `python3` and Git separately from write access, trust, authentication and readiness for the requested operation. Detection, card reading and `/orient` Task 2 never initiate Python discovery or version probes. Reuse verified evidence or leave versions unverified. Independent host hooks may run before fit.
   - Only in standalone explicit fit, resolve each tool independently. On known macOS inspect absolute PATH entries in order, ignoring empty, relative and non-executable candidates. Compare file identity (`-ef`) with `/usr/bin/python3` or `/usr/bin/git`, including aliases. Skip Apple shims in favor of a trusted non-Apple executable. Only if a shim was found and no alternative exists, require `/usr/bin/xcode-select -p` success before `/usr/bin/xcrun --no-cache --find <tool>`. Require an absolute, trusted executable regular file distinct from the shim. Never invoke unresolved aliases. No shell, refusal, stale PATH, unknown OS, opaque shim or inconclusive lookup means unverified unless absence is established. Do not retry or infer another process's environment.
   - Use only bounded read-only probes with closed stdin and a five-second limit each. For trusted resolved binaries use `<resolved-python3> -I -B -c 'import sys; print("%d.%d.%d" % sys.version_info[:3])'` and `<resolved-git> --version`. Require success and well-formed output. Compare numeric components: Python 3.x >= 3.9 qualifies, including CLT 3.9.6; older is incompatible. Errors, timeout or ambiguous output mean unverified. Operation-specific doctors remain separate. Never install, suggest installation, download, alter PATH or write during discovery.
   - Native Windows is text-only. Use static evidence only: `WindowsApps` could redirect to the Store or represent a real package. Neither accept nor reject from the path. Launch no aliases, `py`, Store or installer. A verified version does not establish POSIX support. Assess WSL separately.
   - Return normalized evidence to the nine-section preview: `fit` for satisfied needs, `owner-action` for missing requirements, `unsupported` for unproven capabilities. Discovery never earns `healed`. Only Aspect 4 reports live enforcement. Legacy or customized commands are present: report `owner-action`, never rewrite or duplicate them. Only propose a genuinely missing, proven event entry for an existing script within the approved profile and permissions. Preserve all matchers, duplicates, order and enabled states.
9. **MCP and generated-media folders:** Record exposed connector capabilities and observed output locations without accessing secrets or invoking connectors. Map media to approved vault storage; load the media guide only on a retention request. Do not generate probe media.

### Preview and apply only approved changes

Show all nine findings, evidence, proposed per-file changes and exact owner-run steps for anything outside scope. Obtain explicit approval **per change**, including the record, before writing. Read back each changed file and verify the intended effect before reporting `healed`. Unapproved or unverified repairs remain `owner-action`. No writes outside this allowlist:

- **All profiles:** `.agents/harness/<host>.md` for this host only; append `/.agents/harness/` to `.gitignore` if absent before recording; add exactly the following standalone line to `AGENTS.md` only if absent. Preserve every other byte; if duplicated or conflicting, stop for owner action. Never stage records. If Git is available verify exclusion and that records are untracked; otherwise check the ignore rule as text and disclose that Git state is unverified.

  ```text
  After host detection, consult .agents/harness/<host>.md if present; live evidence takes precedence.
  ```

- **Factory / app-build only:** Only `claude-code` may also write `.claude/skills/**` (approved real copies and `.carik-projection.json` only). Claude Code may add to `.claude/settings.json` and restore only missing canonical read/write definitions in `.claude/agents/` from verified matching profile sources. Codex CLI or Desktop may add to `.codex/hooks.json`; Antigravity App or CLI may add to `.agents/hooks.json`. Never infer Desktop behavior from CLI. Codex `SessionStart` requires a live hook-written marker on the same surface; absent proof, leave it unchanged and record `unsupported` / `text-enforced`.
- **Participant:** Only `claude-code` may also write `.claude/skills/**` (approved real copies and `.carik-projection.json` only). Besides these and the common files, only the matching hook config above may receive an additive entry, and only for an already present participant script and verified host event. The same Codex proof gate applies. Missing role files are `unsupported`, never created; use Tier 3 without a matching installed workflow. Never copy in factory tooling.
- **All profiles:** Cowork, standard ChatGPT Desktop, Orca, omp/pi and other unlisted surfaces get common files only. No global or external paths, user publishing (`--publish-user`), `--apply-codex`, or `.claude/commands/` adapters. Never project skills for Codex, Cowork, ChatGPT, Orca, omp/pi or other hosts.

**Additive-only hook proof:** Before writing, retain the original JSON and enumerate entries in encounter order, including direct commands and nested hook groups. Compare the proposed JSON and then native readback against the original: every existing event, matcher (including absence) and command string must remain byte-identical, with duplicates in the same relative order. Append only missing entries, preserve all other settings and enabled states, and verify referenced scripts exist locally. Reject invalid or ambiguous JSON, edits, deletions or reordering before writing. If readback differs, halt and report the mismatch. Guard presence alone is not preservation.

### Stable record and rerun

Use UTF-8 Markdown with LF and one trailing newline. Frontmatter in order: `host`, `verified_date` (live YYYY-MM-DD or null if unverified), `detection_basis`, `observed_version` (or null). Follow with one numbered section per aspect above, in order. Each contains `status` (`fit`, `healed`, `owner-action` or `unsupported`), `evidence` (vault-relative path, live observation or official link), `enforcement` and `next_action` (or none). Distinguish unavailable from unverified in evidence. Keep a verified `healed` result on identical reruns.

Normalize evidence before comparison: exclude timestamps, session IDs and pane IDs, redact secrets, sort unordered observations and include detection basis and `observed_version` as evidence. A version change counts. Preserve `verified_date` unless a live check changes status or normalized evidence. Build the candidate in memory; compare exact bytes by `sha256` or exact native readback, never approximate hashes. Recheck the originals before applying any approved change. No change means **zero writes**, including the pointer, config and date. Verify a second pass against the same evidence and report any remaining differences.

## Rules & Boundaries

- **100% Python-free:** Detection and card reading must never require Python, Git, or a terminal.
- **Load one card only:** Never load all 9 reference cards into context at once.
- **No fabricated capabilities:** Never claim native hooks, terminal access, or subagent execution when the active host lacks them.
- **Respect security boundaries:** Detection must never inspect sensitive credential zones prohibited by `AGENTS.md` (user-home credential/agent-config directories, `.env*`, or shell profiles) and has zero dependency on user-global skill directories.

## Output & Verification

1. Active host identified as CLI or Desktop App/ADE with the exact detection basis (tool surface, env marker, or owner confirmation).
2. Exactly one matching `references/<harness>.md` file read.
3. Active `.agents/SOUL.md` delegation mode and hook/text safety parity stated accurately in the owner's language.
