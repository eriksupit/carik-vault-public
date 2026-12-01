---
name: branch-scope
description: >-
  Keep the active Git branch isolated to its authorized task by checking branch state, HEAD, recent commits, and SCOPE.md before acting. Use when the owner says "cek scope cabang", "apa tugas di branch ini", "cek SCOPE.md", or "jaga batas branch".
---

# branch-scope

## Purpose

Keep the active Git branch (or worktree) strictly isolated to its owner-authorized task and prevent unrelated changes from leaking in. Scope boundaries are always defined by the owner's `SCOPE.md`, never guessed from the branch name alone.

## Procedure

1. **Inspect repository root, active branch, and latest commit:**
   ```bash
   ROOT=$(git rev-parse --show-toplevel)
   BRANCH=$(git rev-parse --abbrev-ref HEAD)
   HEAD_COMMIT=$(git rev-parse --short HEAD)
   ```
2. **Read `SCOPE.md` at the repository root.**
   - If `SCOPE.md` exists, read it in full as the authoritative task boundary contract for this branch.
   - If `SCOPE.md` is missing on a feature/working branch (other than `main`), treat it as a missing-context gap and ask the owner for the official scope via `clarify` before making substantive changes; never guess from the branch name.
3. **Inspect branch commit history and working-tree changes:**
   ```bash
   git log main..HEAD --oneline
   git status --short
   ```
   Confirm every modified file and planned action falls within `SCOPE.md`.
4. **Report the branch scope summary.** State the active branch name, `HEAD`, key boundaries from `SCOPE.md`, commits since `main`, and whether any out-of-scope edits need isolation.

## Rules & Boundaries

- Never infer, narrow, or expand task scope from the branch name alone; `SCOPE.md` is authoritative.
- Never mix out-of-scope changes into the same branch or commit; if the owner requests out-of-scope work, surface the scope conflict first via `anti-sycophancy`.
- Never treat an absent `SCOPE.md` on a feature branch as permission to edit arbitrary files.
- Pair with `orient` on first contact (`orient` establishes vault governance; `branch-scope` verifies the active branch's task boundary).

## Output & Verification

1. Active branch name, `HEAD`, `SCOPE.md` contents (or explicit note of its absence), and `main..HEAD` commits have been read directly from the repository.
2. All `git status` changes are verified within the branch's authorized scope with zero unrelated leaks.
3. Deliver the branch scope summary with `SCOPE.md` citations concisely in the owner's active language.
