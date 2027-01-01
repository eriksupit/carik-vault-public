---
title: Portable Skill Store
date: 2026-07-24
updated: 2026-12-16
type: documentation
status: active
tags:
  - carik-vault
  - skills
  - portability
  - continuity
---

# Portable Skill Store

This directory is the **single, agent-neutral source** for the skills a vault needs to function. It travels with the vault (git / copy), so the vault keeps working across computers instead of depending on a per-machine global install. Sibling `../commands/` holds portable slash-commands the same way.

## Why this exists

Skills normally live in per-machine global config (`~/.claude/skills`, `~/.codex/skills`, `~/.agents/skills`). Move the vault to another computer and those skills are absent, so vault function breaks. Bundling them here makes the vault self-carrying.

The harness store is canonical for every harness-owned skill. User-global stores receive generated mirrors through an explicit publication command. An immutable-implementation digest covers instructions, scripts, references, assets, and other resources, so matching `SKILL.md` files cannot conceal divergent executable content. Exact manifest-declared live-data paths use a separate digest and remain preserved during update.

## Discovery is per-agent

- **Claude Code:** `harness-aware fit` previews an optional `.claude/skills/` real-copy projection. Check `/skills` source labels after approval. Cowork instead uses an owner-uploaded plugin or direct file reading.
- **Codex:** open the vault root and select `$guided-goal` from `.agents/skills/` (Project). ChatGPT Work is separate. Fit never publishes globally.

## Usage

```bash
python3 scripts/sync-skills.py --wire-project
python3 scripts/sync-skills.py --wire-project --apply
python3 scripts/sync-skills.py --check
python3 scripts/sync-skills.py --check --canonical-root /absolute/canonical-harness
python3 scripts/sync-skills.py --publish-user
python3 scripts/sync-skills.py --publish-user --skill bootstrap --skill handoff
python3 scripts/sync-skills.py --publish-user --apply
python3 scripts/sync-skills.py --publish-user --apply --apply-codex
python3 scripts/sync-skills.py --update-vault /absolute/vault/path
python3 scripts/sync-skills.py --update-vault /absolute/vault/path --preserve-target-metadata --skill bootstrap --skill handoff
python3 scripts/sync-skills.py --update-vault /absolute/vault/path --apply
```

- `--check` is read-only and fails on invalid metadata, retired active skills, or divergent same-name directories.
- A generated vault may add `--canonical-root /absolute/canonical-harness` to compare its immutable skill implementations with the owning harness as well as user-global mirrors. A root-local check without this flag cannot prove that the canonical harness matches.
- `--wire-project` previews changes. After approval `--apply` migrates managed legacy links to real skill copies, records `.carik-projection.json`, preserves unrelated host skills and refuses owner edits. `.claude/commands/` remains banned. Use `--exclude-skill simplify` to opt out of pre-commit behavior.
- Publication and vault updates are previews unless `--apply` explicitly authorizes file writes.
- Repeat `--skill NAME` to constrain an operation to approved skills. Cross-harness updates use `--preserve-target-metadata` so the target keeps its own `README.md` and `manifest.json`; generated-vault updates retain the default metadata replacement. A generated vault keeps the same `.agents`-only project skill layout.
- When updating a domain-specialized vault that carries custom variants of a skill, never run `--update-vault` with a full sweep; always pass explicit `--skill` selections so universal variants do not overwrite domain-specific ones.
- Codex configuration remains separately gated by `--apply-codex`; the script preserves unrelated entries and backs up the previous config.

## Carik Skills Format Standard (`CARIK-SKILLS-FORMAT.md`)

All local skills in this directory must conform to **[CARIK-SKILLS-FORMAT.md](CARIK-SKILLS-FORMAT.md)** as the sole Carik skill authoring standard: pure 2-field YAML frontmatter (`name` and `description <= 400` chars), `# <skill-name>` title, exactly 4 uniform sections (`## Purpose`, `## Procedure`, `## Rules & Boundaries`, `## Output & Verification`) in clear, concise English, native Python-free primary procedures (*Progressive Enhancement*), `0` `agents/openai.yaml` files, and `0` global dependencies.

## Bundled Set (52 Active Local Skills — 3-Category Taxonomy)

The `knowledge-work` and `software-engineering` categories match Carik's two functions, Knowledge Work and Software Engineering, defined in [AGENTS.md](../../AGENTS.md): the Knowledge Work package carries `behavior` and `knowledge-work` skills, and Software Engineering carries all three categories.

Every active local skill in `.agents/skills/manifest.json` carries a required `category` (`behavior`, `knowledge-work`, or `software-engineering`) and optional disjoint `secondary_categories`, verified by `python3 scripts/sync-skills.py --check`. Tie-break precedence for spanning skills: `behavior` -> `software-engineering` -> `knowledge-work`. Host/global, custom, retired, and `EPHEMERAL` scratch skills are excluded.

- **`behavior` (9 — all in 43-skill public package):** Cross-task epistemic, reasoning, and execution governance — `anti-sycophancy`, `brave`, `clarify`, `confidence`, `debate`, `define-goal`, `incident`, `recommend`, `simplify`.
- **`knowledge-work` (34 — all in 43-skill public package):** Non-coding vault workflows, prose/language, documents, browsing, visual/canvas output, and session continuity — `backup-drive`, `bootstrap`, `browsing`, `canvas`, `catch-up`, `closing`, `create-carik-skill`, `create-presentation`, `discuss`, `guided-goal`, `handoff`, `harness-aware`, `id-prose`, `make-pdf`, `markdown`, `notulen`, `orient`, `owner-persona`, `pane-management`, `pdf-ocr`, `pdf-read`, `plain-language`, `reframe-problem`, `remember`, `restate-goal`, `scratchpad`, `session-log`, `sharpen-brief`, `show-visual`, `split-task`, `subagents-management`, `task-dashboard`, `test-premise`, `update-carik`.
- **`software-engineering` (9 — factory & `app-build` only):** Code/architecture design, PRD/taste extraction, empirical skill evaluation, Git branch scope, engineering debt, and factory/bot orchestration — `architect`, `branch-scope`, `debt`, `deepseek-runner`, `extract-taste`, `grill-with-docs`, `orca-bots`, `skill-eval`, `to-prd`.
- **Active commands (`../commands/`, 6 files):** `bootstrap.md`, `buat-vault.md`, `incident.md`, `orient.md`, `owner-persona.md`, `sepakat-atau-debat.md`.

Domain — declared per profile in `profiles/<name>/profile.json` `bundled_skills`; both shipped profiles currently declare `[]`.

`bundled_skills` must be **dependency-closed**: if a bundled skill invokes another skill, that skill must also be bundled (universal or domain). The initializer does not resolve dependencies automatically.

Canonical source of every harness-owned skill: this `.agents/skills/` directory. Ownership and distribution live in `manifest.json` (with `publish_user: false` for local skills). `~/.agents/skills/` is canonical only for names classified as `global_only`; `~/.claude/skills/` receives generated mirrors, and Codex points to the owning source. A profile or project variant that changes behavior must use `<profile>-<skill>` or `<project>-<skill>` rather than reuse a universal name.

## Two Skill Ownership Regimes & 3-Stage JIT Skill Lifecycle

Skills in `.agents/skills/` fall into two ownership regimes tracked in `manifest.json`:

1. **Upstream-locked skills:** Canonical Carik skills owned by the factory/upstream distribution. Never override an upstream-locked skill name locally; updates flow through `update-carik` / `sync-skills.py` with immutable-implementation digest checks.
2. **Vault-owned skills (`<vault>-<skill>`):** Local extensions owned by a specific vault, named with a `<vault>-<skill>` (or `<profile>-<skill>`) prefix so they never collide with upstream names.

When an agent creates a task-local skill during a run, it follows the **3-stage JIT skill lifecycle** (`jit-skill-runner.py`):

1. **`EPHEMERAL`:** Written under `.agents/sessions/runs/<run>/<brain>/scratch/skills/<name>/`, never auto-discovered by skill loaders; helper scripts run only via the separate monitor-launched `net:none` runner (script scratch + per-brain `tmp` + `/dev/null` only) and require non-author read-only verification before same-run reuse.
2. **`CANDIDATE`:** Logged in `monitor/skill-candidates.md` only after `>= 2` distinct tasks or a frozen non-author held-out fixture, passing matched baselines against both closest existing skill and no-skill, a clean-context negative-trigger check, and clean-room verification whenever `taint_in: true` or executable scripts are present.
3. **`PROMOTED` (`<vault>-<skill>`):** Promoted into `.agents/skills/<vault>-<skill>/` and `manifest.json` only after owner `approve <dir_sha256>` under a dedicated `R2` Brief verified by `python3 -B scripts/sync-skills.py --check` (with the integrator committing `.git/` only).

## Live documents (data, not logic) — two different scopes

Growth skills accumulate a living record. These are **data**, and they travel differently from skill logic:

- **Per-vault records** — e.g. `Indonesian-Logic-Language.md` (from `indonesian-logic-growth`) and `Lessons.md`. The skill creates and appends them under **each vault's own `.agents/`** (not here). They are vault content, so they travel with the vault automatically; nothing to bundle.
- **Cross-project ledger** — where a shared ledger exists across projects, the principle stands: one shared append-only record, declared as live data, never forked per vault.

## Skill Evaluation Tool (`relai-ai/agent-eval-loop`)

For empirical skill and agent evaluation in the factory and `app-build` workflow, Carik recognizes **[relai-ai/agent-eval-loop](https://github.com/relai-ai/agent-eval-loop)** (Apache 2.0) as the optional, *fail-open* skill evaluation tool (`discover`, `eval`, `coding-evals`, `verdict`, `improve`, `loop`, `trace-review`). It builds frozen, sanity-checked evals from real evidence and scores agents/skills against baseline and candidate setups (containerized runs use Harbor with Docker/Podman; native runners work locally without containers). It is an optional host tool for factory/`app-build` evaluation only: it must fail open when absent and is never bundled into the sterile `public` participant package.
