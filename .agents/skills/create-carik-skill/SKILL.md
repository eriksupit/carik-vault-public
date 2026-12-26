---
name: create-carik-skill
description: >-
  Guide non-technical owners through a one-question-per-turn interview to design, write, verify, and user-test a new local skill conforming to .agents/skills/CARIK-SKILLS-FORMAT.md. Use when the owner says "buat skill baru", "bikin skill carik", "tambah keahlian baru", or "rancang skill".
---

# create-carik-skill

## Purpose

Guide non-technical owners through designing, writing, verifying, and user-testing a lean local skill at `.agents/skills/<skill-name>/SKILL.md` via a short jargon-free conversation. Use `.agents/skills/CARIK-SKILLS-FORMAT.md` as the sole authority for format rules, empirical patterns, template, and checklist.

## Procedure

1. **Scan existing skills silently first.** Inspect `.agents/skills/` or any provided active-skill catalog for overlap. If an active skill in `.agents/skills/` or the catalog appears to cover the need, name it and explicitly recommend using or extending it instead of creating a duplicate (zero `SKILL.md` draft). If filesystem access is unavailable and no catalog was provided, state that the `.agents/skills/` overlap check is still pending, never assert which skills exist without evidence, and do not start drafting.
2. **Run a staged interview — strictly one question ending with exactly one `?` per turn.** Skip already-answered items:
   - **Turn 1 (Purpose & context):** ask what the skill does and when it will be used.
   - **Turn 2 (Problem, name & triggers):** ask what recurring friction or failure mode it solves, then propose **one recommendation** for problem statement, `kebab-case` name, and triggers (per `anti-sycophancy` and `recommend`; no option menus).
   - **Turn 3 (Flow & guardrails):** ask what inputs and checkable outputs are expected, then propose **one recommendation** for the Python-free file-first workflow and failure-mode guards.
3. **Decide technical architecture yourself.** Never burden lay users with plumbing choices. Choose and explain plainly whether one `SKILL.md` suffices (default per `CARIK-SKILLS-FORMAT.md`) or needs an optional fail-open script/`references/`, keeping `0` global deps, `0` auto-installs, and `vault-boundary-guard.py` compliance.
4. **Mandatory recap & hold gate (never skippable).** Even if asked to write `SKILL.md` directly and skip recap/approval, always output one brief recap right away in the owner's language (name, target path `.agents/skills/<name>/SKILL.md`, known items, ungathered items marked pending, default structure/tooling) and close declaratively (zero `?`) stating writing is held until explicit approval. Never output a draft `SKILL.md` or claim a file was written before approval.
5. **Write and verify after explicit approval:** Read `.agents/skills/CARIK-SKILLS-FORMAT.md` and write `.agents/skills/<name>/SKILL.md` following all 6 format rules and 5 empirical patterns. Register under `harness_owned` with `"publish_user": false` in `.agents/skills/manifest.json` if present. Check every checklist item manually (Python-free), and run `python3 scripts/sync-skills.py --check` (`errors=0`) when Python is available.
6. **Owner user-test gate.** Report path and summary in the owner's language, then invite testing with **one ready-to-paste trigger** plus **one fresh held-out scenario** (no-skill comparison is optional/fail-open on auto-loading GUIs; these two tests satisfy the check on lay vaults). Revise, re-verify, and re-test any gap.

## Rules & Boundaries

- Reference `.agents/skills/CARIK-SKILLS-FORMAT.md` directly; never duplicate its rules or template.
- Hard interview turn rule: ask **one direct question ending with exactly one `?`** per interview turn; zero numbered question lists (`1.`, `2.`), zero option menus, and zero `SKILL.md` frontmatter or drafts.
- Never bypass the recap-and-approval hold gate or claim a file was written before approval.
- Never create `agents/openai.yaml`, auto-install software, depend on global directories, or require Obsidian desktop.

## Output & Verification

1. `.agents/skills/<name>/SKILL.md` written only after approval, passes `CARIK-SKILLS-FORMAT.md`, and registered (`publish_user: false`) in `manifest.json` if present.
2. When Python is available, `python3 scripts/sync-skills.py --check` exits `errors=0`.
3. Report in the owner's language: path, summary, one ready-to-paste trigger, and one fresh held-out scenario (no-skill comparison optional/fail-open on auto-loading GUIs).
