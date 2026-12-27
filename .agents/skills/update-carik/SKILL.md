---
name: update-carik
description: Inspect a child Carik vault release and update upstream-owned files with a verified Python updater, owner approval, preview, and recoverable backup.
---

# update-carik

## Purpose

Daily work and read-only inspection of `.agents/carik-release.json` and `CHANGELOG.md` are Python-free. In-place mutation requires the verified Python updater (`update_carik.py`). Never overwrite `.agents/` manually or run an unverified installed updater.

## Procedure

1. Authenticate the official release, its peeled tag commit and `carik-release-manifest.json`. For `public`, download `work/build/carik-source/.agents/skills/update-carik/scripts/update_carik.py` at that commit and verify its SHA-256 against `public_updater_sha256`. For `app-build`, use the factory updater and helpers from a clean `git archive <commit_sha>` verified against the authenticated tag and manifest. Run from that export, not from downloaded update payloads.
2. Preview `python3 -B <verified-updater> --target <child> --from-github` (optional `--tag vX.Y.Z`). Alternatively replace discovery with `--source <zip-or-folder>` for an owner-selected local release. Check `source_trust`: `github-release-verified` or `local-owner-selected`. Use a complete factory source for app-build. Only a schema-1 legacy child with no release_version and verified app-build markers can correct stale public metadata via explicit `--profile app-build`.
3. Review `prior_version`, `incoming_version`, `release_digest`, planned additions, replacements, retirements, protected skips, and `plan_digest`. Obtain explicit owner approval. Repeat the identical command with `--apply --plan-digest <preview-digest>`. On drift preview again. Do not force rejected changes.
4. Check `post_version` and `backup_dir` under `work/archive/update-backup-*/` with `added.txt` and `replaced.json`. If an existing `0.9.8`/`0.9.10`/`0.9.11` `app-build` child ran Hop 1 with its prior child-local updater instead of a clean Step-1 factory export, treat the Hop-1 state as non-authoritative and immediately run a second preview + `--apply --plan-digest` using the newly installed updater (`idempotent-repair`) so ontology projection and `release_digest` converge. On interruption run `python3 -B <verified-updater> --target <child> --recover-rollback`. Preserve the journal and backup on `rollback_failed` or `recovery-conflict-owner-edit`; reconcile owner edits before retrying.

## Rules & Boundaries

Protect owner data (`writing-style/`, `.agents/hooks/checks/`, `.agents/approvals/`, notes, memory, work), custom skills and `.agents/update-protect.txt`. App-build updates sync curated vendored skills from `profiles/app-build/vendor/` and write only child runtime scripts; factory-only scripts, factory incident checks and local vendor links never reach a child. Resolve dirty affected paths first. Review `retirement-conflict` with the owner; archive a conflicting retired skill only with approval. Never invent installed identity. Restore missing or corrupt metadata only together with matching payload or after verifying byte equality to that backup. Otherwise migrate owner folders and notes into a fresh vault.

## Output & Verification

Report status, compatibility reason, versions, source trust, backup, counts and protected skips. Skips can leave local differences. Never claim success after rollback. After apply run `python3 -B scripts/sync-skills.py --wire-project --check-only` in the child and review `harness-aware fit` for existing projections; rebuild Cowork and verify its displayed version after owner-only upload.
