---
name: create-carik-skill
description: >-
  Guide non-technical owners through a one-question-per-turn interview to design, write, verify, and user-test a new local skill conforming to .agents/skills/CARIK-SKILLS-FORMAT.md. Use when the owner says "buat skill baru", "bikin skill carik", "tambah keahlian baru", or "rancang skill".
---

# create-carik-skill

## Purpose

Guide non-technical owners through designing, authoring, verifying, and user-testing a new local skill at `.agents/skills/<skill-name>/SKILL.md` via a short turn-by-turn conversation free of rigid forms and technical jargon. All formatting rules, templates, and checklists refer directly to `.agents/skills/CARIK-SKILLS-FORMAT.md` as the sole canonical format authority.

## Procedure

1. **Scan existing skills silently first.** Inspect `.agents/skills/` to avoid duplication. If an existing active skill already covers the owner's need, recommend using or extending that skill instead of creating a new one.
2. **Run a staged interview — strictly one question per turn.** Skip any question already answered explicitly, and never dump a list of multiple questions at once:
   - **Turn 1 (Purpose & context):** ask what the new skill is for and in what situation the owner will use it.
   - **Turn 2 (Core problem, name, & triggers):** ask what recurring friction it solves, then propose **one recommendation** for the problem statement, `kebab-case` name, and natural trigger phrases (per `anti-sycophancy` and `recommend`; no option menus).
   - **Turn 3 (Input-to-output flow):** ask what inputs the owner normally provides and what output they expect, then propose **one recommendation** for the Python-free file-first workflow and core guardrails.
3. **Make technical architecture decisions yourself.** Never burden lay users with technical plumbing choices. Decide and explain plainly whether one pure `SKILL.md` file suffices (default per `.agents/skills/CARIK-SKILLS-FORMAT.md`) or whether an optional fail-open script / `references/` file is warranted, maintaining `0` global dependencies, `0` auto-installs, and full compliance with `.agents/hooks/vault-boundary-guard.py`.
4. **Present the interview recap and hold execution.** Display one concise recap before writing any file:
   - **Skill name:** `<kebab-case-name>`
   - **Purpose & context:** `<1–2 sentence summary>`
   - **Core problem:** `<problem solved>`
   - **Trigger phrases:** `<natural triggers>`
   - **Workflow summary:** `<input → main steps → output>`
   - **Structure & tooling decision (agent-decided):** `<pure SKILL.md / + fail-open script or references/ with rationale>`
   - **Target path:** `.agents/skills/<kebab-case-name>/SKILL.md`
   State declaratively that writing is held until the owner approves.
5. **Write and verify after explicit owner approval:**
   - Read `.agents/skills/CARIK-SKILLS-FORMAT.md` and write `.agents/skills/<kebab-case-name>/SKILL.md` adhering strictly to all 6 rules.
   - If `.agents/skills/manifest.json` exists, register the new skill under `harness_owned` with `"publish_user": false`.
   - Verify every item on the Deterministic Verification Checklist in `.agents/skills/CARIK-SKILLS-FORMAT.md` manually (Python-free primary path). If `python3` and `scripts/sync-skills.py` are available, run `python3 scripts/sync-skills.py --check` (`errors=0`).
6. **Owner user-test gate.** Report the new file path and **invite the owner to test it immediately** with **one ready-to-paste trigger phrase**. If the live test reveals any gap, revise the same `SKILL.md`, re-verify, and re-test until clean.

## Rules & Boundaries

- Reference `.agents/skills/CARIK-SKILLS-FORMAT.md` directly; never duplicate its full rules or template into chat or into the new skill.
- Never ask more than one question per interview turn and never present unguided option menus.
- Never write `.agents/skills/<name>/SKILL.md` before explicit owner approval of the recap.
- Never create `agents/openai.yaml`, auto-install software, depend on global directories, or require Obsidian desktop as a runtime.

## Output & Verification

1. `.agents/skills/<kebab-case-name>/SKILL.md` is written and passes every item in `.agents/skills/CARIK-SKILLS-FORMAT.md` (and is registered with `publish_user: false` in `.agents/skills/manifest.json` when present).
2. When Python is available, `python3 scripts/sync-skills.py --check` exits with `errors=0`.
3. Report the skill path, concise behavior summary, and one ready-to-use test trigger phrase in the owner's active language.
