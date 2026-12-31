---
title: Start Here — {{PROJECT_NAME}} Project Guide
date: {{DATE}}
updated: {{DATE}}
type: guide
status: active
tags:
  - carik-vault
  - app-build
  - guide
---

# Start Here — **{{PROJECT_NAME}}** Project Guide

This vault is configured for deterministic software engineering (`app-build`) under **Carik Charter** governance.

## First-Run Setup (`/orient`)

Run `/orient` (or say `"orient"` / `"pahami vault ini"`) on first contact in a new vault. In one Python-free 5-task sequence, the agent reads core governance files, inspects your host environment via `harness-aware` (recording `.agents/harness/<host>.md` only with per-change approval), optionally configures Agent Identity in `.agents/agent-identity.md` (protected across `update-carik` upgrades), runs the optional private `owner-persona` flow (`PERSONA-PEMILIK.md`), and logs an enum-only `Orientation completed` marker in `.agents/Context.md`.

## Three Steps to Begin

1. **Frame the Problem (`work/research/intake.md`):**
   Record the problem statement, target users, success criteria, and technical constraints in `work/research/intake.md`.
2. **Author & Approve the Design (`docs/design/`):**
   Have the agent write a design document in `docs/design/YYYY-MM-DD-<slug>.md` with alternatives and one recommendation. Approve the design before authoring an implementation plan.
3. **Plan, Build, and Verify (`work/implementation-plan/` → `work/build/` → `work/verification/`):**
   Break the design into verifiable tasks with deterministic checks, build source code in `work/build/`, and record execution evidence in `work/verification/`.

## Owner Persona (Optional)

You may store brief background context about yourself in `PERSONA-PEMILIK.md` at the vault root so you do not have to re-introduce yourself each session. Fresh vaults do not ship this file, and setup is completely optional.

> If you use an online AI service, the contents of this note are sent to the app provider when the agent reads it at the start of each session. The provider may retain it. Do not include confidential data.

- **Activation prerequisite.** The agent only reads or offers this file when `.gitignore` at the vault root contains both `PERSONA-PEMILIK.md` and `backup-*.zip`. Fresh vaults include both lines by default.
- **How to create it.** Run `/owner-persona` or ask the agent to set up your owner persona (via the `owner-persona` skill at `.agents/skills/owner-persona/SKILL.md`). The agent displays the notice above first, then asks three optional questions: your preferred name, your work context, and what area you are newly learning. The approved summary is saved as UTF-8 Markdown of at most 1 KiB. In Git-tracked vaults, `git check-ignore -v -- PERSONA-PEMILIK.md work/archive/backup-vault-contoh.zip` must prove both paths are ignored before the first write.
- **Starting a session.** Send your normal opening prompt (`Read AGENTS.md and help me start today's work.`); you do not need to mention the persona.
- **Editing or deleting.** Run `/owner-persona` or ask the agent to update or delete `PERSONA-PEMILIK.md` at any time. No copies or archives are created.
- **Personal vault only.** Never include `PERSONA-PEMILIK.md` or `backup-*.zip` when sharing a copy of the vault with others.
