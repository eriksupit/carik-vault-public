---
title: Start Here — Carik Vault Public Factory Guide
date: 2026-11-17
updated: 2026-12-02
type: guide
status: active
tags:
  - carik-vault-public
  - app-build
  - guide
---

# Start Here — **Carik Vault Public** Factory Guide

This repository is the standalone canonical factory for deterministic software engineering (`app-build`) under the **Carik Charter** and **Creative Law**. For Indonesian lay-user onboarding guides shipped to course participants, see `work/build/carik-source/MULAI-DARI-SINI.md`.

## Three Steps to Start Work

1. **Frame the Problem (`work/research/intake.md`):**
   Record the problem statement, target users, success criteria, technical constraints, and non-goals in `work/research/intake.md`, and register all reference materials in `raw-kb/SOURCES.md`.
2. **Draft & Approve the Design (`docs/design/`):**
   Author a Gate 2 design document at `docs/design/YYYY-MM-DD-<slug>.md` with alternatives considered, trade-offs, and one clear recommendation. Obtain explicit owner approval before writing an implementation plan.
3. **Plan, Build, and Verify (`docs/plans/` → `work/build/` → `work/verification/`):**
   Break the approved design into isolated tasks with deterministic verification in `docs/plans/`, implement changes in `work/build/` or `scripts/`, and record direct verification evidence in `work/verification/`.
