---
name: update-carik
description: >-
  Safely update a child Carik vault from the official public carik-vault-public release (GitHub or local ZIP in work/inbox/), updating only upstream-owned files with preview and backup while preserving all user data and custom skills. Use when the owner says "update carik", "perbarui carik", "cek update carik", or "ambil pembaruan carik".
---

# update-carik

## Purpose

Safely update a child Carik vault — either a **public lay-user ZIP vault** (`profile: "public"`) or a **derived software-engineering vault** (`profile: "app-build"`) — from the official `eriksupit/carik-vault-public` repository. Updates only upstream-owned system files for the matching profile through mandatory dry-run preview and automatic backup, rejects cross-profile updates (`profile-mismatch`), and strictly protects all owner data, project-customized docs (`AGENTS.md`, `README.md`, `WORKFLOW.md`, `CREATIVE-LAW.md` on `app-build`), memory, `.agents/SOUL.md`, `.agents/sessions/`, `.agents/previews/`, `SCOPE.md`, `ATURAN-LOKAL.md`, `PERSONA-PEMILIK.md`, and custom skills.

## Procedure

1. **Detect target profile and select the matching official release source** (`https://github.com/eriksupit/carik-vault-public` is **PUBLIC** and requires no GitHub account or login):
   - **Profile auto-detection & mismatch guard:** read `profile` from `.agents/carik-release.json` if present; otherwise if `profiles/app-build/profile.json` exists, treat the vault as `app-build`; otherwise treat it as `public`. If `.agents/carik-release.json` records `"profile": "public"` while `app-build` disk markers (`profiles/app-build/profile.json`, `work/WORKFLOW.md`, or `.agents/hooks/antigravity-adapter.py`) exist on disk, the updater rejects fail-closed (`profile-mismatch-markers`, exit `1`, zero writes) until `--profile app-build` is explicitly passed. `--profile` override is strictly limited to repairing stale `public` metadata on an independently evidenced `app-build` vault (wrong-profile repurposing is always rejected), and still verifies ownership against `app-build` provenance rather than bypassing drift checks. Passing `--profile app-build` uses the official `app-build` release source and safely updates system files while keeping `AGENTS.md`, `README.md`, `WORKFLOW.md`, `CREATIVE-LAW.md`, `MULAI-DARI-SINI.md`, `CLAUDE.md`, `docs/`, `.agents/SOUL.md`, `.agents/previews/`, `.agents/sessions/`, and `.agents/update-protect.txt` protected. Never apply a `public` ZIP to an `app-build` vault or vice versa (`profile-mismatch` rejects with exit `1`).
   - **Local opt-out protection (`.agents/update-protect.txt`):** owners may list any deliberately modified upstream file, seed file, or directory prefix (one relative path per line; blank lines and `#` comments ignored; matched case-insensitively) in `.agents/update-protect.txt`. Listed paths — and `.agents/update-protect.txt` itself — are never overwritten, never seeded if absent, and newly claimed protected paths are never silently adopted into `.agents/carik-release.json`.
   - **Trusted updater bootstrap & explicit legacy ownership recovery:** if an older installed `update_carik.py` rejects a valid recovery or lacks newer safety checks, run the trusted `update_carik.py` directly from the approved matching release source (e.g., extracted release or local `carik-vault-public` checkout) for preview and `--apply` instead of hand-editing `.agents/carik-release.json` or bypassing rejection. For legacy vaults missing `.agents/carik-release.json`, review the full dry-run preview carefully and add any locally customized files or custom skills to `.agents/update-protect.txt` before `--apply`.
   - **Path A (Online CLI via `--from-github`, no login):** in CLI environments with `python3` and internet access, fetch the matching release directly with `--from-github` (`carik-vault-release.zip` for `public`; `archive/refs/heads/main.zip` for `app-build`).
   - **Path B (Local package or checkout via `--source` / `work/inbox/`):** for `public`, place `carik-vault-release.zip` or its extracted folder in `work/inbox/`; for `app-build`, pass `--source /path/to/carik-vault-public` (local clone) or the downloaded `main.zip`.
2. **Check ownership boundaries and build a mandatory dry-run preview before writing:**
   - **Primary path (Python-free, across all 12 harnesses including 4 lay-user GUIs):** read `.agents/carik-release.json` from the release source (or `app-build` system paths for derived vaults) plus any local rules in `.agents/update-protect.txt`. Compare `upstream_owned_paths` and `upstream_skills` against the target vault. Confirm all `protected_user_paths` (`SCOPE.md`, `PERSONA-PEMILIK.md`, `ATURAN-LOKAL.md`, `.agents/update-protect.txt`, `work/`, `notes/`, `raw-kb/`, `handoff/`, `.agents/Memory.md`, `.agents/memory/`, `.agents/Context.md`, `.agents/Lessons.md`, `.agents/SOUL.md`, `.agents/sessions/`, `.agents/Incidents.md`, `.agents/incidents/`, `.agents/archive/`, `.obsidian/`, plus `AGENTS.md`, `README.md`, `WORKFLOW.md`, `CREATIVE-LAW.md`, `MULAI-DARI-SINI.md`, `CLAUDE.md`, `docs/`, `.agents/previews/` on `app-build`), local `.agents/update-protect.txt` entries, and owner custom skills in `.agents/skills/` are excluded. Seed exception: on `public`, `SCOPE.md`, `.agents/Memory.md`, `.agents/Context.md`, `.agents/Lessons.md`, and `.agents/SOUL.md` are copied **only if absent** (recorded as added) and never overwritten; on `app-build`, `.agents/SOUL.md` and `.agents/previews/style.css` are copied **only if absent** (falling back to `DEFAULT_CSS` from `scripts/preview_artifact.py` when `style.css` is absent from a GitHub archive) and never overwritten; `raw-kb/SOURCES.md`, `handoff/`, `notes/`, `work/`, `.agents/sessions/`, `.agents/Incidents.md`, and `.agents/incidents/` are never seeded (even if absent). Display the full list of files to be added and updated, plus any `protected_with_upstream_changes` (protected files that have upstream updates to review selectively without overwriting) and `dirty_git_warning` (if uncommitted Git changes exist).
   - **Automatic rejection (dry-run and `--apply`):** the updater rejects the entire update without writing (`status: "rejected"`, `reason` naming the cause/paths) if (a) stored `public` metadata conflicts with `app-build` disk markers (`profile-mismatch-markers`, resolve with `--profile app-build`), (b) target and release profiles differ (`profile-mismatch`), (c) any write or backup path traverses a symlink inside the vault, or (d) the release claims an existing file not marked upstream-owned in the vault's own `.agents/carik-release.json` (e.g., `SOURCES.md` or a local skill; add legitimate local overrides to `.agents/update-protect.txt`). Never force a rejected update or use destructive overwrite-then-restore workarounds; report the reason to the owner.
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

- Except for missing seed files (step 2), never touch, overwrite, or delete owner-owned zones: `SCOPE.md`, `ATURAN-LOKAL.md`, `PERSONA-PEMILIK.md` (any casing), `.agents/update-protect.txt` (plus any paths listed inside it), `work/`, `notes/`, `raw-kb/`, `handoff/`, `.agents/Memory.md`, `.agents/memory/`, `.agents/Context.md`, `.agents/Lessons.md`, `.agents/SOUL.md`, `.agents/sessions/`, `.agents/previews/` (on `app-build`), `.agents/Incidents.md` (any casing, never seeded), `.agents/incidents/` (any casing, never seeded), `.agents/archive/`, `.obsidian/`, or custom owner skills in `.agents/skills/`.
- Never sync factory-internal files (`profiles/`, factory skills `pane-management`, `deepseek-runner`, `branch-scope`, or `docs/plans/`) into a `public` vault, and never overwrite project-owned `AGENTS.md`, `README.md`, `WORKFLOW.md`, `CREATIVE-LAW.md`, or `docs/` on an `app-build` vault. Update only from official releases matching the target vault's profile.
- Never run `--apply` or overwrite files before displaying the preview and receiving explicit owner approval.
- Run `--apply` only when no other agent, pane, or process is writing to the target vault; pause/stop sandboxed pane teams first.
- Every replaced upstream-owned file must be backed up in `work/archive/update-backup-YYYY-MM-DD-HHMMSS[-N]/` until verified.
- Never install external packages, never auto-run `git commit` or `git push`, and keep all writes inside `.agents/hooks/vault-boundary-guard.py`.

## Output & Verification

1. All approved upstream-owned files are updated and replaced copies are preserved in `work/archive/update-backup-YYYY-MM-DD-HHMMSS[-N]/` with `added.txt` (`status: "applied"`, exit `0`).
2. Confirm `SCOPE.md`, `ATURAN-LOKAL.md` (if present), `PERSONA-PEMILIK.md` (if present), `CREATIVE-LAW.md` (on `app-build`), `notes/`, `work/`, `raw-kb/`, `.agents/Memory.md`, `.agents/Context.md`, `.agents/Lessons.md`, `.agents/SOUL.md`, `.agents/sessions/`, and custom owner skills remain untouched.
3. If `python3` and `scripts/sync-skills.py` are available, run `python3 -B scripts/sync-skills.py --check` and confirm `errors=0`.
4. Report declaratively in the owner's active language: release source, added/updated/unchanged counts, backup folder path, preserved custom skills, any `protected_with_upstream_changes` for selective manual merge, any `dirty_git_warning`, and verification status.
