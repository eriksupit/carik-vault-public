---
name: backup-drive
description: >-
  Back up the vault as one clean .zip archive excluding .git/, .env*, secrets, credentials, and caches via Finder/Explorer Compress or optional CLI, then upload to Google Drive. Use when the owner says "backup vault", "cadangkan vault", "simpan ke Google Drive", or "buat cadangan".
---

# backup-drive

## Purpose

Create a single clean `.zip` backup of Carik Vault excluding secrets, credentials, and caches, and store it in the owner's Google Drive. The primary path requires zero terminal or Python so non-technical users can back up the vault via Finder or File Explorer Compress and drag-and-drop to Google Drive.

## Procedure

1. **Confirm vault hygiene and media size before backing up.** Remind the owner not to store raw passwords, API tokens, or `.env` files inside the vault. If an archive will also be stored inside the vault, name it `backup-<vault-name>-YYYY-MM-DD-HHMM.zip` under `work/archive/` so it matches the `backup-*.zip` pattern in `.gitignore`. Check retained media size first (`du -sh work/assets/generated-media 2>/dev/null` on CLI, or Finder/Explorer folder size on GUI); if large videos push backup size high (e.g., >50 MB), ask the owner explicitly whether to include them in the ZIP or exclude them (documenting any omission in `.agents/Context.md` and storing large masters in Google Drive/Dropbox separately if desired; never silently drop linked masters). Exclude any transient `generated_images/` runtime cache folder before compressing so media is not duplicated 2x.
2. **Primary Path (Terminal-Free, for All Lay Users):**
   - **Step 1 (Compress to ZIP):**
     - If `.agents/index/` exists inside the vault, you may safely delete that local cache folder before compressing (it is 100% rebuildable and never stores authoritative notes).
     - **macOS (Finder):** open the parent folder containing Carik Vault, right-click the vault folder, and choose **Compress "<folder-name>"**.
     - **Windows (File Explorer):** open the parent folder containing Carik Vault, right-click the vault folder, and choose **Compress to -> ZIP file** (or **Send to -> Compressed (zipped) folder**).
     Keep the generated `.zip` in the parent folder outside the vault. Rename it `backup-<vault-name>-YYYY-MM-DD.zip`; never move an archive into the vault before its name starts with `backup-`.
   - **Step 2 (Upload to Google Drive):** open `https://drive.google.com` in a browser (or open **Google Drive** in Finder / File Explorer), navigate to your backup folder, and drag-and-drop the `.zip` file until the upload completes.
3. **Optional Automated Path (CLI / Terminal when available, fail-open):**
   - If the AI runtime has terminal access and the owner wants an automated archive at `work/archive/backup-<vault-name>-YYYY-MM-DD-HHMM.zip`, run from the vault root:
     - macOS / Linux:
       ```bash
       zip -r -q "work/archive/<archive>.zip" . \
         -x '.git/*' '*/.git/*' '.env*' '*/.env*' \
            '*.pem' '*.key' '*.p12' '*id_rsa*' '*credential*' '*secret*' '*token*' \
            '.agents/index/*' '*/.agents/index/*' \
            'generated_images/*' '*/generated_images/*' \
            '*/__pycache__/*' '__pycache__/*' '*/node_modules/*' 'node_modules/*' \
            '*/.venv/*' '.venv/*' '*.pyc' '*.DS_Store' 'work/archive/*'
       ```
     - Windows (PowerShell, built-in `tar.exe` on Windows 10+):
       ```powershell
       tar.exe -a -cf "work/archive/<archive>.zip" --exclude=.git --exclude=".env*" `
         --exclude="*.pem" --exclude="*.key" --exclude="*.p12" --exclude="*id_rsa*" `
         --exclude="*credential*" --exclude="*secret*" --exclude="*token*" `
         --exclude=".agents/index" --exclude="generated_images" --exclude=__pycache__ --exclude=node_modules --exclude=.venv `
         --exclude="*.pyc" --exclude=".DS_Store" --exclude="work/archive" .
       ```
   - *Slug exclusion caveat:* Because `*token*`, `*secret*`, and `*credential*` globs exclude matching filenames, verify that no intended retained media file under `generated-media/` was silently skipped.
   - If the owner uses Google Drive Desktop (`~/Library/CloudStorage/GoogleDrive-<email>/My Drive` on macOS or `G:\My Drive` on Windows) and asks the agent to copy the `.zip` directly there, follow the two-layer permission rule in `AGENTS.md`: **ask explicit permission in chat naming the exact Google Drive destination folder**, wait for owner approval, and only then copy the `.zip`. Otherwise guide the owner through drag-and-drop to `https://drive.google.com`.
4. **Log the backup in `.agents/Context.md`.** Append an entry `## [YYYY-MM-DD HH:MM] Vault backup to Google Drive` via `session-log` recording the `.zip` filename, method used (terminal-free or automated), and status (`uploaded`, `copied to Drive Desktop`, or `awaiting owner upload`).

## Rules & Boundaries

- Never copy files to any folder outside the vault (including Google Drive Desktop) without explicit permission in chat naming the exact destination folder and receiving owner approval.
- Secrets and credentials (`.env*`, `.pem`/`.key`/`id_rsa` private keys, tokens, `__pycache__`, `node_modules`) must never enter automated archives.
- Exclude `.git/` history from automated archives to keep backups lightweight.
- Never use OAuth, `rclone`, external APIs, or install third-party software.
- Never claim a backup is stored in Google Drive until the file is verified in Drive Desktop or the owner confirms manual upload completion.
- Personal backups may include `PERSONA-PEMILIK.md`, so private Google Drive backups must never be shared. For a shareable copy, create a separate copy without `PERSONA-PEMILIK.md` and without `backup-*.zip`.

## Output & Verification

1. On the terminal-free path, deliver the concise 2-step compress-and-upload guide and record status in `.agents/Context.md`.
2. On the automated CLI path, verify `work/archive/<archive>.zip` exists and inspect `unzip -Z1 "work/archive/<archive>.zip"` (or `tar.exe -tf` on Windows) to confirm zero `.git/`, `.env`, `.agents/index/`, `generated_images/`, private keys, tokens, or `__pycache__/`, and verify that expected `generated-media/` files were not silently dropped by filename exclusions.
3. If copied to Google Drive Desktop with owner permission, verify the destination file size matches the archive in `work/archive/`.
4. Read back the new entry at the bottom of `.agents/Context.md` and report the backup filename and storage status declaratively.
