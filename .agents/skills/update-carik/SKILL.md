---
name: update-carik
description: >-
  Safely update a child Carik vault from the official public carik-vault-public release (GitHub or local ZIP in work/inbox/), updating only upstream-owned files with preview and backup while preserving all user data and custom skills. Use when the owner says "update carik", "perbarui carik", "cek update carik", or "ambil pembaruan carik".
---

# update-carik

## Purpose

Safely update a child Carik vault from the official public `eriksupit/carik-vault-public` release (`work/build/carik-vault-release.zip` or extracted release directory). Updates only upstream-owned files (official public skills, public guides in `docs/`, canonical rules, commands, hooks, and scripts) through mandatory dry-run preview and automatic backup, while strictly protecting all owner data, memory, `SCOPE.md`, `ATURAN-LOKAL.md`, `PERSONA-PEMILIK.md`, and custom skills.

## Procedure

1. **Select one of two official release sources** (`https://github.com/eriksupit/carik-vault-public` is **PUBLIC** and requires no GitHub account or login):
   - **Path A (Online CLI via `--from-github`, no login):** in CLI environments with `python3` and internet access, fetch the latest public release directly with `--from-github`.
   - **Path B (Lay-User GUI or Offline via local package in `work/inbox/`):** have the owner download `carik-vault-release.zip` from `https://github.com/eriksupit/carik-vault-public/raw/main/work/build/carik-vault-release.zip`, place it in `work/inbox/`, and extract it into a subfolder under `work/inbox/` (e.g., `work/inbox/carik-vault/`) for the Python-free path, or leave it as `work/inbox/carik-vault-release.zip` for `--source`.
2. **Check ownership boundaries and build a mandatory dry-run preview before writing:**
   - **Primary path (Python-free, across all 12 harnesses including 4 lay-user GUIs):** read `.agents/carik-release.json` from the release source under `work/inbox/`. Compare `upstream_owned_paths` and `upstream_skills` against the target vault. Confirm all `protected_user_paths` (`SCOPE.md`, `PERSONA-PEMILIK.md`, `ATURAN-LOKAL.md`, `work/`, `notes/`, `raw-kb/`, `handoff/`, `.agents/Memory.md`, `.agents/memory/`, `.agents/Context.md`, `.agents/Lessons.md`, `.agents/archive/`, `.obsidian/`) and owner custom skills in `.agents/skills/` are excluded. Seed exception: `SCOPE.md`, `.agents/Memory.md`, `.agents/Context.md`, and `.agents/Lessons.md` are copied **only if absent** (recorded as added) and never overwritten; `raw-kb/SOURCES.md`, `handoff/`, `notes/`, and `work/` are never seeded. Display the full list of files to be added and updated.
   - **Automatic rejection (dry-run and `--apply`):** the updater rejects the entire update without writing (`status: "rejected"`, `reason` naming the paths) if (a) any write or backup path traverses a symlink inside the vault, or (b) the release claims an existing file not marked upstream-owned in the vault's own `.agents/carik-release.json` (e.g., `SOURCES.md` or a local skill). Never force a rejected update; report the paths to the owner.
   - **Optional fail-open path (CLI with `python3`):** run a read-only preview:
     ```bash
     # Online CLI (public GitHub, no login)
     python3 .agents/skills/update-carik/scripts/update_carik.py --target "$PWD" --from-github

     # Local ZIP in work/inbox/ (offline or manual download)
     python3 .agents/skills/update-carik/scripts/update_carik.py --target "$PWD" --source "work/inbox/carik-vault-release.zip"
     ```
     If `python3` is absent or download fails, fall back cleanly to the Python-free primary path.
3. **Hold writes until the owner approves the preview.** Present the planned additions/updates and hold execution declaratively until explicit owner approval.
4. **Back up replaced files and apply the update (after owner approval):**
   - **Primary path (Python-free):** copy every replaced upstream-owned file into a unique backup folder `work/archive/update-backup-YYYY-MM-DD-HHMMSS/` (append `-2`, `-3` if taken) alongside `added.txt`, then copy updated files from the release. Merge `.agents/skills/manifest.json` preserving owner custom skill entries. Copy seed files only if absent.
   - **Optional fail-open path (`python3`):** run the same command with `--apply`:
     ```bash
     python3 .agents/skills/update-carik/scripts/update_carik.py --target "$PWD" --from-github --apply
     ```
     (or `--source "work/inbox/carik-vault-release.zip" --apply`). The script creates `work/archive/update-backup-YYYY-MM-DD-HHMMSS[-N]/` + `added.txt`, re-checks symlinks (`O_NOFOLLOW`) before every write, and automatically rolls back (`rolled_back`) on any failure (or reports `rollback_failed` keeping the backup for manual recovery). Exit `0` means `dry-run` or `applied`; exit `1` means `rejected`, `rolled_back`, `rollback_failed`, or `unavailable` and must never be reported as complete.
5. **Verify vault integrity** before reporting to the owner.
6. **Clean up backups in Git-tracked vaults.** After verifying and committing updates in a Git-tracked vault, remove `work/archive/update-backup-*` (Git history serves as backup). Keep backup folders in non-Git vaults.

## Rules & Boundaries

- Except for missing seed files (step 2), never touch, overwrite, or delete owner-owned zones: `SCOPE.md`, `ATURAN-LOKAL.md`, `PERSONA-PEMILIK.md` (any casing), `work/`, `notes/`, `raw-kb/`, `handoff/`, `.agents/Memory.md`, `.agents/memory/`, `.agents/Context.md`, `.agents/Lessons.md`, `.agents/archive/`, `.obsidian/`, or custom owner skills in `.agents/skills/`.
- Never sync factory-internal files (`profiles/`, factory skills `pane-management`, `deepseek-runner`, `branch-scope`, or `docs/plans/`). Update only from official public releases carrying `.agents/carik-release.json`.
- Never run `--apply` or overwrite files before displaying the preview and receiving explicit owner approval.
- Run `--apply` only when no other agent, pane, or process is writing to the target vault; pause/stop sandboxed pane teams first.
- Every replaced upstream-owned file must be backed up in `work/archive/update-backup-YYYY-MM-DD-HHMMSS[-N]/` until verified.
- Never install external packages, never auto-run `git commit` or `git push`, and keep all writes inside `.agents/hooks/vault-boundary-guard.py`.

## Output & Verification

1. All approved upstream-owned files are updated and replaced copies are preserved in `work/archive/update-backup-YYYY-MM-DD-HHMMSS[-N]/` with `added.txt` (`status: "applied"`, exit `0`).
2. Confirm `SCOPE.md`, `ATURAN-LOKAL.md` (if present), `PERSONA-PEMILIK.md` (if present), `notes/`, `work/`, `raw-kb/`, `.agents/Memory.md`, `.agents/Context.md`, `.agents/Lessons.md`, and custom owner skills remain untouched.
3. If `python3` and `scripts/sync-skills.py` are available, run `python3 -B scripts/sync-skills.py --check` and confirm `errors=0`.
4. Report declaratively in the owner's active language: release source, added/updated/unchanged counts, backup folder path, preserved custom skills, and verification status.
