---
title: Cross-Harness Generated Media Retention (Images and Videos)
date: 2026-12-14
updated: 2026-12-14
type: reference-card
status: active
verified_date: 2026-12-14
tags:
  - harness-aware
  - generated-media
  - file-over-app
  - provenance
---

# Cross-Harness Generated Media Retention (Images and Videos)

On-request, 100% Python-free File-Over-App workflow for retaining AI-generated images and videos across desktop apps and CLIs (Antigravity, ChatGPT Work Desktop, Claude Desktop/CLI, Codex, and others) without adding external SDKs, API keys, or new skills.

## 1. Storage Location & Pre-Save Git Check

1. **Choose the canonical folder:**
   - Use the active project's asset folder if one exists (for example, `work/<project>/assets/generated-media/`).
   - Otherwise use the neutral fallback `work/assets/generated-media/` (one shared folder for both images and videos).
   - Treat runtime output folders (such as root `generated_images/` or `~/.gemini/antigravity/brain/<id>/`) as transient inboxes, never canonical vault storage.
2. **Pre-save `.gitignore` check (for existing Git-tracked vaults):**
   - Because `.gitignore` is user-owned and never overwritten by `update-carik`, when `.git` exists in the vault, run this check before saving your first binary into a `generated-media/` folder:
     ```bash
     git check-ignore -q work/assets/generated-media/sample.png
     ```
   - If the command exits non-zero (not ignored), ask the owner for explicit consent to append the block below to `.gitignore` before saving local binaries, or store the binary externally (`storage_location: external-cloud`):
     ```gitignore
     # Runtime generated-media cache and retained media binaries (keep .md provenance notes tracked)
     generated_images/
     **/generated-media/**
     !**/generated-media/**/
     !**/generated-media/**/*.md
     ```
   - Practical size guideline: keep videos >20 MB as `local-gitignored` or `external-cloud`; never commit large media binaries to Git history.

## 2. Save/Export, Slug Hygiene & Collision Safety

1. **Save or export the binary:**
   - Save or export through the host runtime's GUI, or copy an already-exposed authorized local artifact into the chosen `generated-media/` folder. Keep the original container/format; never transcode video.
2. **Re-derive a clean slug:**
   - Always derive a fresh ASCII lowercase filename `YYYY-MM-DD--<short-slug>.<ext>` (never trust raw tool `ImageName` values).
   - Avoid `backup-drive` exclusion substrings (`token`, `secret`, `credential`, `id_rsa`) in media filenames so legitimate media is not skipped during vault backups.
3. **Collision & retry safety:**
   - **Never overwrite** an existing distinct artifact on filename collision: append `-2`, `-3`, etc. to both the binary and its provenance note.
   - **Resume without regeneration:** If the media binary is already saved locally or exported via GUI and only the provenance note write was interrupted, complete or update the provenance note from the saved bytes without invoking generation again.

## 3. Adjacent Provenance Note (Lowercase `.md` Required)

Create an adjacent same-stem Markdown provenance note using a **strictly lowercase `.md` extension** (`YYYY-MM-DD--<short-slug>.md`, never `.MD`) so `!**/generated-media/**/*.md` tracks it reliably in Git.

**Mandatory tool rule:** Write or update the `.md` provenance note exclusively through the harness's native `Write`/`Edit` tool (never via shell `cat`, heredoc, or `cp`) so `public-pretool.py`'s `interview_credential_redactor` scans the prompt text before persistence.

```yaml
---
title: "<Short descriptive title>"
date_generated: YYYY-MM-DD
media_type: image # image | video
storage_location: local-gitignored # local-gitignored | external-cloud | both
local_file: "./YYYY-MM-DD--<short-slug>.png" # or "none" when external-cloud only
external_url: "" # optional URL when storage_location is external-cloud or both
runtime: "<actual host app/CLI>"
tool: "<observed tool name | gui-only | unknown>"
model: "<disclosed model name | unknown>"
prompt_redacted: false # true | false
references: [] # [] / none / unknown / relative vault links only
sha256: "not_computed" # hex digest via shasum -a 256 / certutil if available, else not_computed
size_bytes: 0
duration_s: "" # optional numeric seconds for video, or "unknown"
---

## Prompt or Brief

<!-- Label clearly whether this is the exact prompt or a summarized brief. -->

## Notes

- **C2PA / embedded metadata:** Do not strip C2PA provenance metadata; note that PNG/MP4 containers may embed prompt metadata.
- **Reference hygiene:** Never copy external reference images from outside the vault into `generated-media/` without explicit owner consent.
```

## 4. Deterministic Verification & Indexing

- Verify **only deterministic, observable facts**:
  1. Relative target binary exists on disk (`ls -l` or Finder/File Explorer) when `storage_location` is `local-gitignored` or `both`.
  2. `size_bytes > 0`.
  3. `sha256` matches the saved file (via OS-native `shasum -a 256` on macOS/Linux or `certutil -hashfile` on Windows when available) or is explicitly recorded as `not_computed`.
- Never claim an image "opens cleanly" or a video "plays cleanly" unless directly observed by the owner or an actual player check.
- Link the `.md` provenance note from the active work index (or `work/assets/generated-media/README.md`) and from `handoff/` only when continuing across sessions.

## 5. External Cloud Storage (Google Drive / Dropbox)

- Storing generated media binaries in external cloud storage (Google Drive, Dropbox, etc.) is explicitly permitted when **owner-directed** (any cloud upload is data egress and must never happen autonomously).
- Record `storage_location: external-cloud` (or `both`) and optional `external_url` in the adjacent `.md` provenance note inside the vault so File-Over-App continuity survives without storing large binaries in Git.
- **Zero credentials in vault:** Never store OAuth tokens, refresh tokens, service-account keys, or API keys inside the vault.
- **Hooked runtimes fail closed by design:** Runtime cloud connectors (such as Google Drive or Dropbox MCP tools) are unrecognized tool names in Carik's security hooks (`vault-boundary-guard.py`, `antigravity-adapter.py`, `public-pretool.py`) and therefore **may be denied by design** (no wildcard connector bypass exists). When a connector call is denied in a hooked runtime, use **manual GUI upload** (drag-and-drop to Drive/Dropbox web) or an explicitly owner-approved local copy to Google Drive Desktop / Dropbox via the existing boundary approval flow.
