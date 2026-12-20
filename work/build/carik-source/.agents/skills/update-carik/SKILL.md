---
name: update-carik
description: Inspect and safely update a public Carik child from an official release or owner-selected local ZIP, preserving owner files and custom skills.
---

# update-carik

## Purpose

Daily work and read-only inspection of `.agents/carik-release.json` and `CHANGELOG.md` are Python-free. In-place mutation requires the verified Python updater (`update_carik.py`). Never overwrite `.agents/` manually.

## Procedure

1. Authenticate the official release tag, peeled commit and `carik-release-manifest.json`. Download `work/build/carik-source/.agents/skills/update-carik/scripts/update_carik.py` at that pinned commit. Verify SHA-256 against `public_updater_sha256` before execution. This updater rejects app-build vaults; those require their own authenticated factory export and matching helpers.
2. Preview `python3 -B <verified-updater> --target <child> --from-github` (optional `--tag vX.Y.Z`). Alternatively replace discovery with `--source <zip-or-folder>` for an owner-selected local release. Confirm `source_trust`: `github-release-verified` or `local-owner-selected`.
3. Review `prior_version`, `incoming_version`, `release_digest`, planned actions, protected skips and `plan_digest`. Obtain explicit owner approval. Repeat the exact command with `--apply --plan-digest <preview-digest>`. On drift preview again.
4. Verify `post_version` and `backup_dir` under `work/archive/update-backup-*/` with `added.txt` and `replaced.json`. On interruption run `python3 -B <verified-updater> --target <child> --recover-rollback`. Preserve journal and backup on `rollback_failed` or `recovery-conflict-owner-edit`; reconcile owner edits before retrying.

## Rules & Boundaries

Respect `.agents/update-protect.txt`, owner data (`writing-style/`, `.agents/hooks/checks/`, `.agents/approvals/`, notes, memory, work) and custom skills. Resolve dirty affected paths and any `retirement-conflict` with the owner. Never invent installed identity. Restore missing or corrupt metadata only with the matching payload snapshot or after verifying byte equality to that backup. Otherwise migrate owner folders and notes into a fresh vault.

## Output & Verification

Report status, compatibility reason, versions, source trust, backup, counts and protected skips. Skips can leave local differences. Never report rollback as success. After apply run `python3 -B scripts/sync-skills.py --wire-project --check-only` and review `harness-aware fit`. Rebuild Cowork and verify the displayed version after owner-only upload.
