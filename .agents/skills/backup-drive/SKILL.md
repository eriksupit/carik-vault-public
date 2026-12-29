---
name: backup-drive
description: >-
  Back up the vault as one clean .zip that excludes .git/, .env*, secrets, credentials, and caches, then put it on Google Drive: copy into the Google Drive Desktop folder only with explicit owner permission, else guide a two-step drag-and-drop to drive.google.com. Use when the owner says "backup vault", "cadangkan vault", "simpan ke Google Drive", or "buat cadangan".
---

# backup-drive

## Purpose

Create a single clean `.zip` backup of the vault excluding Git history, secrets, credentials, and caches, and store it in the owner's Google Drive. Requires zero OAuth, `rclone`, or Python: archives are built with OS-native commands and uploaded via Google Drive Desktop or a regular browser.

## Procedure

1. **Choose the archive filename and check media size.** Use `work/archive/backup-<vault-name>-YYYY-MM-DD-HHMM.zip`. Create `work/archive/` if missing. Before zipping, inspect retained media size (`du -sh work/assets/generated-media 2>/dev/null` or project `generated-media/` folders). If large videos push archive size high (e.g., >50 MB), ask the owner explicitly whether to include them in the ZIP or exclude them (recording any omission in `.agents/Context.md` and storing large masters externally if desired; never silently drop linked masters).
2. **Build the archive from the vault root** with these exclusions (including `generated_images/` runtime cache so media is never duplicated 2x):
   - macOS / Linux:
     ```bash
     zip -r -q "work/archive/<archive>.zip" . \
       -x '.git/*' '*/.git/*' '.env*' '*/.env*' \
          '*.pem' '*.key' '*.p12' '*id_rsa*' '*credential*' '*secret*' '*token*' \
          '.agents/allow-external' '.agents/sessions/runs/*' \
          '.agents/index/*' '*/.agents/index/*' \
          'generated_images/*' '*/generated_images/*' \
          '*/__pycache__/*' '__pycache__/*' '*/node_modules/*' 'node_modules/*' \
          '*/.venv/*' '.venv/*' '*.pyc' '*.DS_Store' \
          'work/archive/*'
     ```
   - Windows (PowerShell, built-in `tar.exe` on Windows 10+):
     ```powershell
     tar.exe -a -cf "work/archive/<archive>.zip" --exclude=.git --exclude=".env*" `
       --exclude="*.pem" --exclude="*.key" --exclude="*.p12" --exclude="*id_rsa*" `
       --exclude="*credential*" --exclude="*secret*" --exclude="*token*" `
       --exclude=".agents/allow-external" --exclude=".agents/sessions/runs" --exclude=".agents/index" --exclude="generated_images" --exclude=__pycache__ --exclude=node_modules `
       --exclude=.venv --exclude="*.pyc" --exclude=".DS_Store" --exclude="work/archive" .
     ```
   - *Slug exclusion caveat:* Because `*token*`, `*secret*`, and `*credential*` globs exclude matching filenames, verify that no intended retained media file under `generated-media/` was silently skipped.
3. **Inspect archive contents** (see verification step below). If any forbidden file leaked in, delete the archive, fix the exclusion pattern, and re-run step 2.
4. **Deliver to Google Drive** (Progressive Enhancement — pick the first available path):
   - **Path A — Google Drive Desktop, only with explicit permission.** Locate the folder: macOS `~/Library/CloudStorage/GoogleDrive-<email>/My Drive` (or `Drive Saya`), Windows typically `G:\My Drive`. Because this folder sits outside the vault, `.agents/hooks/vault-boundary-guard.py` blocks writes until the owner explicitly adds the path to `.agents/allow-external` or sets `VAULT_ALLOW_EXTERNAL` in the agent environment. Never modify `.agents/allow-external` yourself. Once authorized, copy via `cp "work/archive/<archive>.zip" "<drive-folder>/"`.
   - **Path B — Google Drive Web, two steps.** If Drive Desktop is absent or unpermitted, guide the owner: (1) open `https://drive.google.com` in a browser and navigate to the target folder; (2) drag `work/archive/<archive>.zip` from Finder/File Explorer into Drive and wait for upload completion.
5. **Log the backup in `.agents/Context.md`** using `session-log` format: heading `## [YYYY-MM-DD HH:MM] Vault backup to Google Drive`, recording archive name, size, upload path (A or B), and status (`copied`, `awaiting manual upload`, or `failed`).

## Rules & Boundaries

- Vault boundary guards apply strictly. External writes happen only under explicit owner authorization; never move the archive elsewhere as a workaround.
- Never include secrets: `.env*`, private keys, credentials, tokens, or `.agents/allow-external`. When in doubt, exclude the file and tell the owner.
- Exclude `.git/` history; this backup is a vault content snapshot, not a Git mirror.
- Never use OAuth, `rclone`, Google APIs, or install third-party software.
- Never claim the backup is on Google Drive without evidence: on Path A verify the file in the Drive folder; on Path B wait for owner confirmation.

## Output & Verification

1. Archive is valid and non-empty:
   ```bash
   ls -l "work/archive/<archive>.zip" && unzip -l "work/archive/<archive>.zip" | tail -1
   ```
2. Zero forbidden files inside the archive (must produce empty output):
   ```bash
   unzip -Z1 "work/archive/<archive>.zip" | grep -nE '(^|/)\.git/|(^|/)\.env|\.pem$|\.key$|\.p12$|id_rsa|credential|secret|token|allow-external|\.agents/sessions/runs/|\.agents/index/|(^|/)generated_images/|__pycache__/|node_modules/|\.venv/'
   ```
   On Windows, replace `unzip -Z1` with `tar.exe -tf`. Also compare `generated-media/` file counts against `unzip -Z1 "work/archive/<archive>.zip" | grep 'generated-media/'` to confirm no intended media file was silently dropped.
3. Path A: `ls -l "<drive-folder>/<archive>.zip"` matches the vault archive size.
4. New entry exists in `.agents/Context.md` (`tail -8 .agents/Context.md`).
5. Report archive name, size, path used, and upload status concisely in the owner's active language.
