---
name: update-carik
description: >-
  Safely update a Carik vault from the official public release (GitHub or local ZIP in work/inbox/), updating only upstream-owned files with preview and backup while keeping all user notes, memory, and custom skills intact. Use when the owner says "update carik", "perbarui carik", "cek update carik", or "ambil pembaruan carik".
---

# update-carik

## Purpose

Safely update your Carik Vault from the official public release `eriksupit/carik-vault-public`. Updates only upstream-owned system files (official skills, guides in `docs/`, core rules, and safety hooks) through mandatory preview and automatic backup, keeping all user notes, research, `SCOPE.md`, `ATURAN-LOKAL.md`, memory, and custom skills 100% untouched.

## Procedure

1. **Choose one of two official release sources** (`https://github.com/eriksupit/carik-vault-public` is public and requires no login):
   - **Path A (Lay-User GUI App or Offline via local package in `work/inbox/`):** have the owner download `carik-vault-release.zip` from `https://github.com/eriksupit/carik-vault-public/raw/main/work/build/carik-vault-release.zip`, place it in `work/inbox/`, and extract it into a subfolder under `work/inbox/` (e.g., `work/inbox/carik-vault/`) so the agent can read `.agents/carik-release.json` directly without Python or a terminal. (In CLI environments with `python3`, `work/inbox/carik-vault-release.zip` can also be passed directly via `--source`.)
   - **Path B (Online CLI via `--from-github` without login):** if the runtime has terminal access, `python3`, and internet connectivity, use `--from-github` directly to fetch the latest public release.
2. **Check ownership boundaries and build a mandatory dry-run preview before writing:**
   - **Primary path (Python-free, works in all GUI and CLI apps):** read `.agents/carik-release.json` from the extracted release under `work/inbox/` and check `.agents/update-protect.txt` if present (one relative path or folder prefix per line; blank lines and `#` comments ignored; matched case-insensitively). Compare `upstream_owned_paths` and `upstream_skills` against the current vault. Confirm that all `protected_user_paths` (`SCOPE.md`, `PERSONA-PEMILIK.md`, `ATURAN-LOKAL.md`, `.agents/update-protect.txt`, `work/`, `notes/`, `raw-kb/`, `handoff/`, `.agents/Memory.md`, `.agents/memory/`, `.agents/Context.md`, `.agents/Lessons.md`, `.agents/SOUL.md`, `.agents/sessions/`, `.agents/Incidents.md`, `.agents/incidents/`, `.agents/archive/`, `.obsidian/`), any local `.agents/update-protect.txt` entries, and custom owner skill folders under `.agents/skills/` are excluded. Exclude `PERSONA-PEMILIK.md`, `.agents/Incidents.md`, and `.agents/incidents/` under any casing from both updates and backups regardless of release metadata. **Preflight retirement union & conflict check (strictly BEFORE any backup or file copy):** read both the incoming release's `.agents/skills/manifest.json` and the vault's existing `.agents/skills/manifest.json` (even if `.agents/skills/manifest.json` is listed in `.agents/update-protect.txt`), compute the full merged `retired` tombstone union (public releases keep `retired: []` unless a public skill is explicitly retired), and stop fail-closed (`retirement-conflict`) before any mutation if (i) any skill is both active and retired or has a planned write under a retired name, or (ii) any name in the merged `retired` union matches an existing regular file, folder, or symlink (including nested symlinks) at `.agents/skills/<skill>` without a trusted prior file-digest baseline (never auto-delete; ask the owner to archive/remove or rename it manually before re-running). Seed-file rule: `SCOPE.md`, `.agents/Memory.md`, `.agents/Context.md`, `.agents/Lessons.md`, and `.agents/SOUL.md` are copied only if completely absent and never overwritten if present; `raw-kb/SOURCES.md`, `handoff/`, `notes/`, `work/`, `.agents/sessions/`, `.agents/Incidents.md`, and `.agents/incidents/` are never touched or seeded. Display any `protected_with_upstream_changes` (protected files with upstream updates to review selectively) and `dirty_git_warning` (if uncommitted Git changes exist).
   - **Optional fail-open path (`python3` in CLI):** run a read-only preview:
     ```bash
     # Option 1: Direct from public GitHub (no login)
     python3 .agents/skills/update-carik/scripts/update_carik.py --target "$PWD" --from-github

     # Option 2: From local ZIP in work/inbox/
     python3 .agents/skills/update-carik/scripts/update_carik.py --target "$PWD" --source "work/inbox/carik-vault-release.zip"
     ```
     The script automatically rejects updates (`status: "rejected"`) without writing if it finds symlinks at eligible write or backup paths, profile mismatches, or untracked user files claimed by the release (add intentionally customized files, seeds, or local skills to `.agents/update-protect.txt` so they stay untouched and are never silently adopted into `.agents/carik-release.json`). If an older installed updater rejects a legitimate recovery or lacks newer safety checks, run the trusted `update_carik.py` from the extracted official release package for preview and `--apply` instead of hand-editing `.agents/carik-release.json`. For `retirement-conflict` rejections (such as an existing `.agents/skills/anti-translationese/` folder on an `app-build` child vault): archive or remove the retired skill folder once and re-run `update-carik` (1-step archive); on pre-`72ddf72` updaters that lacked preflight retirement checks, Run 1 upgrades the updater, Run 2 stops with `retirement-conflict`, and Step 3 converges cleanly after archiving the retired folder. For older vaults without `.agents/carik-release.json`, review the dry-run preview carefully and list any local overrides in `.agents/update-protect.txt` before applying. If `python3` is absent or download fails, switch cleanly to Path A.
3. **Present the preview and hold writes until the owner approves.** List files to be added and updated, confirm user notes and memory remain untouched, and hold execution declaratively until the owner approves.
4. **Back up replaced files and apply the update (after owner approval):**
   - **Primary path (Python-free):** only after Step 2 preflight (including the merged `retired` tombstone union and conflict check) passes with zero conflicts, copy every existing system file to be replaced into a new backup folder `work/archive/update-backup-YYYY-MM-DD-HHMMSS/` (append `-2`, `-3` if the name exists) along with `added.txt` listing newly added files, then copy the new files from the release. When updating `.agents/skills/manifest.json` (unless locally protected in `.agents/update-protect.txt`), preserve custom owner skill entries in `harness_owned` and write the preflight-verified merged `retired` tombstone union (keeping `retired: []` when both are empty) with zero `harness_owned`/`retired` collision, and never auto-delete any existing local skill folder. Move `carik-vault-release.zip` from `work/inbox/` to `work/archive/` or delete it per owner direction.
   - **Optional fail-open path (`python3`):** run the same command with `--apply`:
     ```bash
     python3 .agents/skills/update-carik/scripts/update_carik.py --target "$PWD" --from-github --apply
     ```
     (or `--source "work/inbox/carik-vault-release.zip"`). The script backs up replaced files to `work/archive/update-backup-YYYY-MM-DD-HHMMSS[-N]/` and rolls back (`rolled_back`) on any mid-write failure. Exit `0` indicates `dry-run` or `applied`; exit `1` indicates rejection or failure and must be reported honestly.
5. **Verify vault integrity** after applying and report the summary to the owner. In Git-tracked vaults, also remind the owner/agent to verify that user-owned `.gitignore` contains the `generated_images/` + `**/generated-media/**` ignore block per `.agents/skills/harness-aware/references/generated-media.md` (and note that on `app-build` derived vaults, `.agents/Debt.md` is protected and seeded only if absent).

## Rules & Boundaries

- Never overwrite or delete owner-owned paths: `SCOPE.md` (unless absent), `ATURAN-LOKAL.md`, `PERSONA-PEMILIK.md` (any casing), `.agents/update-protect.txt` (plus any paths listed inside it), `work/`, `notes/`, `raw-kb/`, `handoff/`, `.agents/Memory.md` (unless absent), `.agents/memory/`, `.agents/Context.md` (unless absent), `.agents/Lessons.md` (unless absent), `.agents/SOUL.md` (unless absent), `.agents/sessions/`, `.agents/Incidents.md` (any casing, never seeded), `.agents/incidents/` (any casing, never seeded), `.agents/archive/`, `.obsidian/`, or custom owner skills in `.agents/skills/`.
- Never apply updates before presenting the preview and receiving explicit owner approval.
- Ensure no other session or AI app is concurrently writing to the vault during an update.
- Every replaced upstream file must be backed up first to `work/archive/update-backup-YYYY-MM-DD-HHMMSS[-N]/`.
- Never install external apps, never run `git commit` or `git push` without owner instruction, and keep all writes strictly inside the vault folder.

## Output & Verification

After applying an update, never overwrite or claim `.claude/skills/`. Only when `.claude/skills/.carik-projection.json` exists, recommend `harness-aware fit` to review and refresh the projection, including manual copies. For Cowork, remind the owner to rebuild the plugin, review its contents and compare the displayed version after owner-only upload. Team/Enterprise uploads may share skills across the organization.

1. Approved upstream Carik files are updated, and replaced copies are preserved in `work/archive/update-backup-YYYY-MM-DD-HHMMSS[-N]/` alongside `added.txt`.
2. Verify directly that `SCOPE.md`, `notes/`, `work/`, `raw-kb/`, `.agents/Memory.md`, `.agents/Context.md`, `.agents/Lessons.md`, `.agents/SOUL.md`, `.agents/sessions/`, `ATURAN-LOKAL.md` (if present), `PERSONA-PEMILIK.md` (if present, unchanged), and custom skills remain intact.
3. If `python3` is available, run `python3 -B scripts/sync-skills.py --check` and confirm `errors=0`.
4. Report declaratively the update source, release `built_date`, counts of added and updated files, backup folder path in `work/archive/`, any `protected_with_upstream_changes` for selective review, and confirmation that all owner notes remain untouched.
