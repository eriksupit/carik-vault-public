---
title: Carik Vault Public Changelog
date: 2026-12-18
updated: 2026-12-28
type: documentation
status: active
tags:
  - changelog
  - release
  - versioning
---

# Changelog

All notable release changes to the Carik AI workspace factory (`eriksupit/carik-vault-public`) and its derived `public` and `app-build` vaults are documented in this file.

This project uses strict ASCII `MAJOR.MINOR.PATCH` semantic versioning anchored in `work/build/carik-manifest.json` (`release_version`). Version `1.0.0` is reserved for the post-Wave C milestone after portable text ontology (`DEBT-0011`) and optional SQLite FTS5 (`DEBT-0012`) are installed.

## [Unreleased]

## [0.9.13] - 2026-12-28

- **Baseline:** `main` @ `368e16a` (`0.9.12`, `DEBT-0011` Stage 3 Governance Ontology).
- **Affected profiles:** `app-build`, `public`.
- **Changes:**
  - Completed `DEBT-0011` Stages 4 through 8 (`memory`, `project`, `research`, `owner`, `domain`) strictly as workspace/private domains with **zero** new YAML files added under `.agents/ontology/system/` (preserving `9` system YAML files in `factory`/`app-build` and `8` in `public`) and zero mutations to primary Markdown files or `raw-kb/`:
    - Updated both factory `.agents/ontology/README.md` and sterile `work/build/carik-source/.agents/ontology/README.md` with set-equality parity on Stages 4–8 workspace/private schemas (`.agents/ontology/workspace/{memory,project,research,domain}/` and opt-in `.agents/ontology/private/owner.yaml`), Gate 2 D6 four-layer Owner isolation, default-excluded private retrieval (`include_private=False`), and 100% Python-free plain-text query procedures for `TC-M1`, `TC-P1`, `TC-R1`, `TC-X5`, and `TC-D1`.
    - Aligned root factory `.gitignore` with Gate 2 D6 Layer 1 by adding `PERSONA-PEMILIK.md` and `backup-*.zip` alongside `/.agents/ontology/private/` (matching `profiles/app-build/templates/.gitignore` and `work/build/carik-source/.gitignore`).
    - Hardened `check_anchor_containment()` in `scripts/spawn_vault.py` to enforce case-insensitive (`casefold()`) D6 private path containment for both `sys:` and `ws:` records.
    - Updated `load_ontology_records()` in `scripts/ontology_check.py` to default `include_private=False` (excluding `.agents/ontology/private/` unless explicitly opted in while `check_ontology()` continues structural validation whenever present) and added six pure Python 3.9+ stdlib Stage 4–8 query and isolation functions (`query_active_facts`, `query_blocked_work`, `query_research_claims`, `audit_owner_isolation`, `evaluate_owner_preference_gate`, `query_domain_relations`) with zero `PyYAML` or `sqlite3` imports.
    - Added tracked plain-text acceptance suite `scripts/test_stage4_8_workspace_private_acceptance.py` (`TC-M1`, `TC-P1`, `TC-R1`, `TC-X5`, `TC-D1`) with self-contained clean-clone fallbacks (0 skipped tests), behavioral negative controls, non-vacuous seeded ZIP/spawn non-leak proof, and `"sqlite3" not in sys.modules`.
  - Closed Stage 3 residual `LOW-3`: added `refine_link_line_hints: bool = True` in `scripts/spawn_vault.py` `_project_sys_ontology_doc()` (threaded through `project_sys_ontology_yaml()`, `project_sys_ontology_tree()`, and `profile_release_digest()`) so all `13` projected `app-build` and `7` projected `public` governance links pin `line_hint` to the exact target-skill line inside each remapped section span (including `behavioral-governance-constrains-define-goal` moving from `57` to `60`), plus `legacy_0_9_12_coarse_line_hints` in `legacy_app_build_release_digests()` for `0.9.12 -> 0.9.13` child-local Hop-2 `idempotent-repair` recovery.
  - Replaced hard-coded `"0.9.12"` upgrade target in `scripts/test_stage2_skills_acceptance.py:433` with dynamic `patch + 1` derived from `work/build/carik-manifest.json`.
  - Rebuilt deterministic sterile `work/build/carik-vault-release.zip` for `0.9.13` (shipping `8` profile-filtered system ontology YAML files, updated sterile `.agents/ontology/README.md`, and refined `LOW-3` `governance/links.yaml` `line_hint`s with identical `ZIP_SHA256` across Python 3.14.4 and `/usr/bin/python3` 3.9.6). Prepared full 8-stage `DEBT-0011` closure readiness matrix (retaining `DEBT-0011` at `status: open` in `.agents/Debt.md` pending Gate 5 owner approval).
- **Compatibility / Migration (mirror in `v0.9.13` release notes):**
  - **Existing `0.9.8`, `0.9.10`, `0.9.11`, or `0.9.12` `app-build` child vaults:** Upgrading via a clean Step-1 factory export (`git archive <commit_sha>`) reaches `fresh_digest` and `0/0` ontology verification in one apply. Upgrading via a child-local `0.9.8`/`0.9.10`/`0.9.11`/`0.9.12` updater completes in two applies (Hop 1 `upgrade` -> Hop 2 `idempotent-repair` recognized via `legacy_app_build_release_digests()`), installing the updated Stages 4–8 `.agents/ontology/README.md`, extended `scripts/ontology_check.py`, and refined `LOW-3` `governance/links.yaml` while preserving `.agents/ontology/workspace/`, `.agents/ontology/private/`, `PERSONA-PEMILIK.md`, and `.agents/harness/` byte-for-byte.
  - **Existing `0.9.8`, `0.9.10`, `0.9.11`, or `0.9.12` `public` child vaults:** Upgrade cleanly to `0.9.13` in one single hop via `update_carik.py`, installing the updated Stages 4–8 `.agents/ontology/README.md` and refined `LOW-3` `governance/links.yaml` while preserving `.agents/ontology/workspace/`, `.agents/ontology/private/`, `PERSONA-PEMILIK.md`, and `.agents/harness/` byte-for-byte.

## [0.9.12] - 2026-12-28

- **Baseline:** `main` @ `230d6c7` (`0.9.11`, `DEBT-0011` Stage 2 Skills Ontology).
- **Affected profiles:** `app-build`, `public`.
- **Changes:**
  - Authored `DEBT-0011` Stage 3 Governance Ontology under `.agents/ontology/system/governance/{rules,links}.yaml` covering 25 factory entities (`6` constitutional Class 6b `approved` rules + `19` `proposed` operational rules, approval gates, and authority scopes), 1 repeatable metric (`sys:governance:metric:active-rules-requiring-skill`), and 19 verbatim-grounded `requires`/`constrains` links targeting Stage 2 `sys:skills:skill:*` entities, projected per target profile (`app-build`: 21 entities + 1 metric + 13 links; `public`: 17 entities + 1 metric + 7 links). Enforced strict Gate 2 D1/D4/D5 Class 6b fidelity: only the 3 byte-identical upstream-owned `CARIK-CHARTER.md` Class 6b `approved` rules ship `approved` to child profiles with verbatim `anchors`, `approval_evidence`, and `profiles` (dict-equal across `factory`, `app-build`, and `public`), while the 3 `CREATIVE-LAW.md` Class 6b rules remain strictly `profiles: [factory]` and any anchor remap on an `approved` record fails closed with `ValueError`.
  - Aligned `spawn_vault.py` to copy canonical root `CARIK-CHARTER.md` for `app-build` spawns (matching `profile_release_digest()`, `update_carik.py`, and `public`), added single-source `app_build_anchor_overrides()` reusing `_resolve_template_file()`, and deleted the dead `profiles/app-build/templates/CARIK-CHARTER.md` template.
  - Extended pure Python 3.9+ stdlib `scripts/ontology_check.py` (zero `PyYAML` or `sqlite3` imports) with Class B `OWNER_FILE_DIVERGED` (advisory, exit `0`, derived `unverified` and non-E3) when a `child`-mode `sys:` anchor into an owner-protected root governance file (`AGENTS.md`, `WORKFLOW.md`, or `CREATIVE-LAW.md`) fails heading resolution after an owner edit while keeping Class C `ANCHOR_MISSING` on upstream-owned files (`CARIK-CHARTER.md`, skills, manifest, harness cards), plus three pure Stage 3 query functions (`analyze_impact`, `inspect_record_evidence`, `evaluate_decision_status`) paired with 100% Python-free procedures in both `.agents/ontology/README.md` files and plain-text acceptance coverage in `scripts/test_stage3_governance_acceptance.py` (`TC-X1` through `TC-X3`).
  - Closed all six Stage 2 residual LOW findings (`L1` through `L6`): fail-closed `evaluate_skill_prerequisites()` for unknown, retired, and transitive missing/retired required skills (`L1`); Class B `UNRESOLVED_REFERENCE` on `ws:` links referencing missing `sys:` IDs (`L2`); two-apply `app-build` recovery note in step 4 of factory `.agents/skills/update-carik/SKILL.md` (`L3`, forward-only); entity-field `group_by: category` metric definition in `.agents/ontology/system/skills/catalog.yaml` documented as an additive optional metric field in both ontology READMEs (`L4`); section-span Markdown heading resolution (`resolve_anchor_span()`) with all 18 Stage 2 `skills/links.yaml` `line_hint` pointers tightened to exact binding step lines (`L5`); and explicit `(0, 9, 10) <= after < (1, 0, 0)` upper bound in `update_carik.py` `transition()` plus `legacy_0_9_11_unmapped_governance` recovery in `legacy_app_build_release_digests()` (`L6`).
  - Rebuilt deterministic sterile `work/build/carik-vault-release.zip` for `0.9.12` shipping 8 profile-filtered system ontology YAML files (`4` harness + `2` skills + `2` governance) with identical `ZIP_SHA256` across Python 3.14.4 and `/usr/bin/python3` 3.9.6.
- **Compatibility / Migration (mirror in `v0.9.12` release notes):**
  - **Forward-only L3 disclosure & existing `0.9.8`/`0.9.10`/`0.9.11` `app-build` child vaults:** The two-apply reminder in factory `.agents/skills/update-carik/SKILL.md` (`L3`) closes forward-only because existing `0.9.8`/`0.9.10`/`0.9.11` children read their prior local `SKILL.md` during Hop 1 before receiving the `0.9.12` note. When upgrading with a clean Step-1 factory export (`git archive <commit_sha>`), `update_carik.py` reaches `fresh_digest` and clean `0/0` ontology verification in one apply. When upgrading with a child-local `0.9.8`/`0.9.10`/`0.9.11` updater instead, **treat the intermediate Hop-1 state as non-authoritative** (a `0.9.11` child-local Hop 1 temporarily writes the 4 factory-only governance records and Class 6a rewrites) and immediately run a second preview + `--apply --plan-digest` using the newly installed `0.9.12` updater (`idempotent-repair`) to remove those 4 interim records, restore Class 6b `approval_evidence` on the 3 `CARIK-CHARTER.md` rules, and align `release_digest` with a fresh `0.9.12` spawn while preserving `.agents/ontology/{workspace,private}/`, `.agents/harness/`, and owner-edited `AGENTS.md`/`WORKFLOW.md`/`CREATIVE-LAW.md` files byte-for-byte.
  - **Existing `0.9.8`, `0.9.10`, or `0.9.11` `public` child vaults:** Upgrade cleanly to `0.9.12` in one single hop via `update_carik.py`, installing `.agents/ontology/system/governance/{rules,links}.yaml` and updated `.agents/ontology/README.md` while preserving `.agents/ontology/{workspace,private}/` and `.agents/harness/` byte-for-byte.

## [0.9.11] - 2026-12-27

- **Baseline:** `main` @ `64f5c03` (`0.9.10`, `DEBT-0011` Stage 1 Harness Ontology).
- **Affected profiles:** `app-build`, `public`.
- **Changes:**
  - Authored `DEBT-0011` Stage 2 Skills Ontology under `.agents/ontology/system/skills/{catalog,retired,links}.yaml` covering all 50 active factory skills (`review_status: "proposed"`, `approval_evidence: []`, `provenance: "agent_inference"`), all 6 retired manifest entries (`review_status: "retired"`, including `proposed` `replaces` from `id-prose` to `anti-translationese`), descriptive triggers separated from strictly binding acyclic `requires` prerequisites (including `pdf-ocr` requiring both `sys:harness:capability:ocr-cli-tools` and `sys:harness:capability:python3-runtime`), grounded `conflicts_with` edges, and Stage 2 count metrics. Added universal `sys:harness:capability:ocr-cli-tools` and neutralized factory-only `pane-management` wording in `.agents/ontology/system/harness/capabilities.yaml`.
  - Implemented single-source tree-level profile projection (`project_sys_ontology_tree()` and profile-aware `project_sys_ontology_yaml()` in `scripts/spawn_vault.py`, imported by `scripts/ontology_check.py`, `scripts/assemble_carik.py`, and factory `update_carik.py`) with generalized omitted-ID dangling-link pruning, dynamic `allowed_retired_slugs`, Class B `RETIRED_REFERENCE`, and five pure Python 3.9+ stdlib Stage 2 query functions (`evaluate_skill_prerequisites`, `detect_skill_dependency_cycles`, `find_skill_conflicts`, `inspect_skill_replacements`, `find_retired_workspace_references`) with zero `PyYAML` or `sqlite3` imports.
  - Added automated plain-text Stage 2 acceptance coverage (`scripts/test_stage2_skills_acceptance.py` covering `TC-S1` through `TC-S4` and `TC-X4` across both `app-build` and `public` real-builder retirement paths) verified on Python 3.14.4 and `/usr/bin/python3` 3.9.6.
  - Completed the post-`0.9.10` `R2-L4` bootstrap cleanup: removed dead `< (0, 9, 10)` forward-generation switches (`runtime_scripts_for_version()`, `_app_build_policy_lists()` version gate, `spawn_vault()` version gate, and `_is_app_build_excluded()` `< (0, 9, 10)` branch) while generalizing `legacy_app_build_release_digests()` in `scripts/spawn_vault.py` and `transition(..., legacy_bootstrap_digests=...)` in factory `update_carik.py` so both direct `0.9.8 -> 0.9.11` and `0.9.10 -> 0.9.11` `app-build` upgrades recover via `idempotent-repair` until `1.0.0`.
  - Executed owner-approved controlled OQ2 public promotion for `0.9.11`: added sterile 100% Python-free `work/build/carik-source/.agents/ontology/README.md`, promoted `.agents/ontology/README.md` and profile-filtered `.agents/ontology/system/{harness/*.yaml,skills/{catalog,links}.yaml}` (39 active public skills, zero factory-only skills or forbidden tokens, bidirectional factory+shipped trigger parity) into reproducible sterile `work/build/carik-vault-release.zip`, added `.agents/ontology/README.md` and `.agents/ontology/system/` to `public` `upstream_owned_paths`, and tightened `_verify_zip()` to an explicit allowlist rejecting `.agents/ontology/private/`, `.agents/ontology/workspace/`, and non-`.yaml` files under `system/`.
- **Compatibility / Migration:**
  - **Existing `0.9.10` (and direct `0.9.8`) `app-build` child vaults:** Run `update_carik.py --apply` twice against the `0.9.11` source. Hop 1 upgrades the local updater and installs Stage 2 files using the child's prior local updater; Hop 2 uses the newly installed `0.9.11` updater, recognizes the Hop-1 digest via `legacy_app_build_release_digests()` as `idempotent-repair` (never `same-version-conflict`), overwrites `.agents/ontology/system/skills/{catalog,links}.yaml` in-place with the filtered 44-skill `app-build` projection, and aligns `release_digest` with a fresh `0.9.11` spawn while preserving `.agents/ontology/workspace/`, `.agents/ontology/private/`, and `.agents/harness/` byte-for-byte.
  - **Existing `0.9.8` or `0.9.10` `public` child vaults:** Upgrade cleanly to `0.9.11` in one single hop via `update_carik.py`, installing `.agents/ontology/README.md` and the 39-skill filtered `.agents/ontology/system/` tree while preserving `.agents/ontology/workspace/`, `.agents/ontology/private/`, and `.agents/harness/` byte-for-byte. Pre-existing unowned files under `.agents/ontology/system/` reject fail-closed.

## [0.9.10] - 2026-12-27

- **Baseline:** `0.9.9` (`DEBT-0011` Stage 1 bootstrap and ownership guards).
- **Affected profiles:** `app-build`, `public`.
- **Changes:**
  - Activated `DEBT-0011` Stage 1 Harness Ontology distribution for `app-build` child vaults (`>= 0.9.10`): spawns and upgrades now ship `.agents/ontology/README.md`, projected `.agents/ontology/system/harness/{capabilities,interfaces,links,assessments}.yaml` (covering all 9 harness cards, 17 distinct interfaces including separate `cursor`, `windsurf`, `kiro`, and `zed`, all `review_status: "proposed"`, `approval_evidence: []`, `provenance: "agent_inference"`), and the optional fail-open Python 3.9+ stdlib checker `scripts/ontology_check.py` (zero `PyYAML` or `sqlite3` imports), while protecting `.agents/ontology/workspace/`, `.agents/ontology/private/`, and `.agents/harness/`.
  - Added automated `TC-H1` through `TC-H7` acceptance coverage (`scripts/test_stage1_harness_acceptance.py`, including `DEBT-0015`, `DEBT-0022`, and `DEBT-0023` read-only consumer cases) and unit coverage (`scripts/test_ontology_check.py`) verified across both Python 3.14.4 and `/usr/bin/python3` 3.9.6.
  - Rebuilt deterministic sterile `work/build/carik-vault-release.zip` for `0.9.10` (only `.agents/carik-release.json` changed vs. `0.9.9`; zero `.agents/ontology/` files in the participant `public` ZIP per owner-approved OQ2).
- **Compatibility / Migration:**
  - **Existing `0.9.8` `app-build` child vaults:** Prefer the two-step path (`0.9.8` -> `0.9.9` -> `0.9.10`) so `0.9.9` installs the updated local `update_carik.py` and `spawn_vault.py` before activating Stage 1 ontology distribution at `0.9.10`. If a `0.9.8` child upgrades directly to `0.9.10` in one hop, run `update_carik.py --apply` a second time against the `0.9.10` source: the newly installed `0.9.10` updater recognizes the legacy-computed digest as `idempotent-repair` (instead of `same-version-conflict`), installs `.agents/ontology/README.md`, `.agents/ontology/system/`, and `scripts/ontology_check.py`, and aligns `release_digest` with a fresh `0.9.10` spawn.
  - **Existing `0.9.8` or `0.9.9` `public` child vaults:** Upgrade directly to `0.9.10` via `update_carik.py`; owner files under `.agents/ontology/workspace/`, `.agents/ontology/private/`, and `.agents/harness/` are preserved byte-for-byte. Because `.gitignore` is owner-protected (`protected_skips`) during `public` upgrades, existing `0.9.8` `public` vault owners who opt into private ontology files should manually add `/.agents/ontology/private/` to `.gitignore`.

## [0.9.9] - 2026-12-27

- **Baseline:** `main` @ `62d5f19` (`0.9.8`).
- **Affected profiles:** `public`, `app-build`.
- **Changes:**
  - Prepared the `DEBT-0011` Stage 1 Harness Ontology ownership guards and `app-build` upgrade bootstrap across both profiles while keeping the participant `public` ZIP sterile (zero `.agents/ontology/` files per OQ2).
  - Protected `.agents/ontology/workspace/`, `.agents/ontology/private/`, and `.agents/harness/` (and stripped exact `.agents/ontology/` upstream claims alongside `DEFAULT_PROTECTED_USER_PATHS` enforcement on those owner-private subtrees) in `DEFAULT_PROTECTED_USER_PATHS` across both factory and public standalone `update_carik.py`, in `APP_BUILD_PROTECTED_USER_PATHS`, and in `scripts/assemble_carik.py` (`protected_user_paths` and `_verify_zip` ontology leak guard).
  - Added `/.agents/ontology/private/` to all three `.gitignore` files (root, `work/build/carik-source/`, and `profiles/app-build/templates/`) and `/.agents/ontology/workspace/` to root `.gitignore`.
  - Added version-gated `_app_build_policy_lists()`, `runtime_scripts_for_version()`, and self-contained `project_sys_ontology_yaml()` (`R3-L1` deterministic child-profile projection and projected-byte `profile_release_digest()`) to `scripts/spawn_vault.py`, wired into `scripts/ontology_check.py` and factory `update_carik.py`, and added `.agents/ontology/README.md` and `.agents/ontology/system` to `scripts/release_preflight.py` `check_inputs()`.
  - Rebuilt deterministic sterile `work/build/carik-vault-release.zip` for `0.9.9` (only `.gitignore`, `.agents/skills/update-carik/scripts/update_carik.py`, and `.agents/carik-release.json` changed vs. `0.9.8`).
- **Compatibility / Migration:**
  - Existing `0.9.8` `public` and `app-build` child vaults upgrade cleanly to `0.9.9` via `update_carik.py` with matching `release_digest` and zero `same-version-conflict`. Because `.gitignore` is owner-protected (`protected_skips`) on `public` upgrades, existing `0.9.8` `public` vault owners who opt into private ontology files should manually add `/.agents/ontology/private/` to `.gitignore`.
  - Upgrading existing `0.9.8` `app-build` child vaults to `0.9.9` installs the local bootstrap updater and `project_sys_ontology_yaml()` helper cleanly before `0.9.10` (`DEBT-0011` Stage 1 activation); if `0.9.9` is skipped in favor of a direct `0.9.8 -> 0.9.10` jump, running `0.9.10`'s `update_carik.py --apply` a second time completes the Stage 1 bootstrap via `idempotent-repair`.

## [0.9.8] - 2026-12-27

- **Baseline:** `main` @ `c13f569` (`0.9.7`).
- **Affected profiles:** `public`, `app-build`.
- **Changes:**
  - Implemented `DEBT-0024` evidence-based confidence rubric (`E3`–`E0`) across all 18 verified repository surfaces (including `.agents/skills/{confidence,recommend,anti-sycophancy,goal,debate,architect,grill-with-docs,skill-eval}/SKILL.md`, `.agents/commands/sepakat-atau-debat.md` and its public source counterpart, all three `AGENTS.md` and `CREATIVE-LAW.md` files, `work/build/carik-source/docs/03-KATALOG-SKILL-VAULT.md`, and `.agents/hooks/governance-reminder.py`): replaced uncalibrated numeric confidence gates (`>95%`, `>98%`, `≤95%`, `~70%`, `Confidence: NN%`) with the observable `E3`–`E0` rubric, weakest-link 3-action router (`Decide`, `Verify once`, `State the blocker`), 4-case response contract (including immediate stop on unobtainable gaps and 2a/2b conflict handling), calibrated-probability vs. observed-rate boundary, and Python-free Knowledge Work readback parity.
  - Implemented `DEBT-0028` six deterministic behavior controls (Patterns 1, 2, 3, 4, 6, and 7 from `work/research/2026-12-20-behavior-lessons-bbi.md`):
    - **Class C hook enforcement (factory & `app-build`):** Hardened `.agents/hooks/goal-contract-gate.py` (Python 3.9–3.14 stdlib) to enforce single-line runnable-command `Evaluator` validation (handling redirects, `!=`, numeric flags, and rejecting prose/multiline/dangling/bare-path evaluators), formal bounded reviewer frontmatter (`review_gate: true` / `REVIEW_VERDICT:` requiring `max_review_rounds >= 1` and regular symlink-free in-vault `review_contract`), and pre-filter tamper-resistant contract amendment checks (blocking Bash contract/ancestor mutations and directory copies into `.agents/sessions/contracts/`, requiring native-tool exact post-images, revision monotonicity, fail-closed malformed-old handling, and distinct non-placeholder `owner_approval` on scope widening). Added a dedicated `MultiEdit` matcher group for `goal-contract-gate.py` in `.claude/settings.json` with parity pinning in `.agents/hooks/test_parity.py`.
    - **Text controls (skills & `WORKFLOW.md`):** Updated `define-goal` (factory, `references/examples.md`, and Python-free public override), `goal`, `brave`, `simplify`, `confidence`, `architect`, `pane-management`, `incident`, and `WORKFLOW.md` with bounded-reviewer criteria, subtraction-first and non-decreasing review-finding stops (Pattern 3), the Hypothesis Probe Gate (Pattern 4), the Review-Finding Regression Rule (Pattern 6), and the Second-Use Workaround Escalation Rule (Pattern 7) while keeping shipped public skills free of factory-only tokens and dangling `INC-0027` references.
  - Rebuilt deterministic sterile `work/build/carik-vault-release.zip` for `0.9.8` and updated Route A pre-change digest pins in `scripts/test_assemble_carik.py` against the immutable `0.9.7` baseline for the 14 changed shipped content members.
- **Compatibility / Migration:**
  - Existing `0.9.7` child vaults (`public` and `app-build`) upgrade cleanly to `0.9.8` via `update_carik.py`; no manual migration is required for `public` vaults.
  - In factory and `app-build` sessions, active Goal Contracts under `.agents/sessions/contracts/<session_id>.md` must specify a single-line runnable command in `Evaluator`, include `owner_approval` when `revision > 1`, and declare `max_review_rounds` + `review_contract` whenever `review_gate: true` or `REVIEW_VERDICT:` is used.
  - Six historical pre-`0.9.8` session contracts under `.agents/sessions/contracts/` do not meet the stricter `DEBT-0028` schema (prose evaluators or `revision > 1` without `owner_approval`) and require main-agent migration before any gated write if resumed.

## [0.9.7] - 2026-12-27

- **Baseline:** `main` @ `5ea4783` (`0.9.6`).
- **Affected profiles:** `public`, `app-build`.
- **Changes:**
  - Fixed `DEBT-0030` hard-link bypass on `.env.example`: `.agents/hooks/vault-boundary-guard.py` and `.agents/hooks/public-pretool.py` now hard-deny writes to any existing regular-file `.env.example` whose `lstat().st_nlink > 1` (covering structured file tools, `apply_patch`, shell redirects, `cd`+redirect, `cp`, and symlinks resolving to a hard-linked `.env.example`) and fail closed on any metadata `OSError` other than `FileNotFoundError` on the path itself, while keeping single-link regular `.env.example` files (`st_nlink == 1`) and non-existent `.env.example` creation writable and preserving Python 3.9 compatibility.
  - Fixed `DEBT-0018` foreign-sessions scoping bug in `.agents/hooks/vault-boundary-guard.py`: `is_foreign_sessions_target()` now canonicalizes macOS `/System/Volumes/Data` firmlink aliases and evaluates in-vault targets relative to the active `VAULT` root (tracking `cwd` across Bash segments), exempting the vault's own `.agents/sessions/` subtree (including nested peer-brain run snapshots) and allowing normal in-vault writes when the vault itself resides under a parent path containing `/.agents/sessions/`, while hard-denying nested foreign `.agents/sessions/` under other subdirectories, ancestor `.agents/sessions/`, symlinks escaping into foreign `.agents/sessions/`, and external `.agents/sessions/` targets.
  - Cleaned factory governance anchor hygiene in `.agents/Context.md` (moved four post-`## Arsip` entries chronologically above `## Arsip`) and `.agents/Lessons.md` (added canonical incident pointers for `INC-0029`, `INC-0031`, and `INC-0034`) so `scripts/governance_store.py check` reports zero misplaced entries and zero missing incident pointers.
  - Rebuilt deterministic sterile `work/build/carik-vault-release.zip` for `0.9.7` and updated Route A hook freshness pins in `scripts/test_assemble_carik.py`.
- **Compatibility / Migration:**
  - Existing `0.9.6` child vaults (`public` and `app-build`) upgrade cleanly to `0.9.7` via `update_carik.py`; no manual migration steps are required.
  - Pre-existing hard-linked `.env.example` files (`st_nlink > 1`) are now hard-denied on write. Keep `.env.example` as a separate regular file (`st_nlink == 1`).

## [0.9.6] - 2026-12-27

- **Baseline:** `main` @ `7eea1ae` (`0.9.5`).
- **Affected profiles:** `public`, `app-build`.
- **Changes:**
  - Completed the 49-skill evaluation program and owner dispositions (11 `VERIFIED` skills revised and redteam-audited; 38 `PILOT` skills confirmed `KEEP`), documented in the offline dashboard (`docs/skills-eval-dashboard.html`).
  - Closed cross-skill defects (Agenda A):
    - Added explicit rules forbidding echoing or partially masking secrets and sensitive identifiers such as national ID numbers in replies, files, and commands in `.agents/skills/remember/SKILL.md` and `.agents/skills/scratchpad/SKILL.md`, and synced the sterile public override `work/build/carik-source/.agents/skills/scratchpad/SKILL.md`.
    - Restricted `git rm` in `.agents/skills/pdf-read/SKILL.md` to native faithful conversions (`kind: faithful-format-conversion`), preventing deletion or relocation of scanned/OCR source PDFs (`kind: ocr-derivative`) when `pdf-ocr` is not loaded.
    - Replaced the duplicated 5-exception delegation table in `.agents/skills/harness-aware/SKILL.md`, `.agents/skills/subagents-management/SKILL.md`, and `.agents/skills/pane-management/SKILL.md` with a shared self-contained summary (`-355` `o200k_base` tokens).
  - Improved the four remaining `IMPROVE`-disposition skills (Agenda B; `remember` covered in Agenda A above):
    - Reconciled `.agents/skills/anti-sycophancy/SKILL.md` and `.agents/skills/clarify/SKILL.md` precedence for single direct deciding questions on missing owner-private facts while trimming internal duplication (`-351` tokens combined) and preserving all safety gates.
    - Hardened `.agents/skills/notulen/SKILL.md` to forbid promoting prerequisites of conditional or pending proposals into fabricated action items.
    - Tightened `.agents/skills/sharpen-brief/SKILL.md` to forbid adding unrequested constraints, formats, or missing-data fallback clauses and to require a two-part owner-language output.
  - Rebuilt the skill authoring standard and workflow (Agenda C) from empirical evaluation patterns: updated `.agents/skills/CARIK-SKILLS-FORMAT.md` (codifying five empirical authoring patterns) and rebuilt `.agents/skills/create-carik-skill/SKILL.md` (evidence-based duplication scan, one-question-per-turn interview, mandatory recap-and-hold approval gate, and owner verification with held-out cases) while preserving public package sterility.
  - Applied progressive-disclosure trimming to `.agents/skills/pane-management/SKILL.md` (Agenda D.1), moving detailed runtime internals on demand into `.agents/skills/pane-management/references/runtime-internals.md` (`-1,142` incremental / `-1,266` cumulative tokens in `SKILL.md`) while preserving all operational commands, gates, and the A.3 delegation summary.
  - Rebuilt deterministic sterile `work/build/carik-vault-release.zip` for `0.9.6` and updated the member-delta pin in `scripts/test_assemble_carik.py` for the shipped public skill and format updates.
- **Compatibility / Migration:**
  - Existing `0.9.5` child vaults (`public` and `app-build`) upgrade cleanly to `0.9.6` via `update_carik.py`; no manual migration steps are required.

## [0.9.5] - 2026-12-26

- **Baseline:** `main` @ `864db37` (tag `v0.9.4` @ `3f9cb05`).
- **Affected profiles:** `public`, `app-build`.
- **Changes:**
  - Restored Python 3.9 compatibility of `.agents/hooks/interview_session_store.py` (copied into spawned and updated `app-build` vaults) by replacing the Python 3.11+ `datetime.UTC` import with `timezone.utc`.
  - Hard-denied writes into any directory named `.env` or `.env.*` in `.agents/hooks/vault-boundary-guard.py` and `.agents/hooks/public-pretool.py`. This covers parent directories and directory targets such as `cp README.md .env.example/`, an existing `.env.example` directory, or a `mkdir` operand: a `.env.example` directory is not the exempt file. Only a regular file named exactly `.env.example` stays writable.
  - A sensitive target anywhere in a Bash command now hard-denies the whole call, whatever the segment order, instead of the guard stopping at an earlier ordinary external path that Claude Code would turn into an `ask`.
  - Fixed `DEBT-0027` boundary-guard and goal-contract-gate hardening:
    - Codified the owner-approved `accidental-crossing guard` threat-model contract (in-contract accidental boundary crossings vs out-of-contract adversarial shell evasions owned by Tier 1 OS isolation `sandbox-exec`) in `.agents/hooks/vault-boundary-guard.py`, `AGENTS.md`, `profiles/app-build/templates/AGENTS.md`, and `work/build/carik-source/AGENTS.md`.
    - Replaced transcript-based goal authorization with file-based `.agents/sessions/contracts/<session_id>.md` verification in `.agents/hooks/goal-contract-gate.py`, completing `_expand_cd_destination` (`cd "$CLAUDE_PROJECT_DIR/..."`, `cd ~/...`, conditional/pipeline/subshell `cd`, unknown `cd`) and absolute vault-root alias resolution (symlinks and macOS `/System/Volumes/Data` firmlink).
    - Hardened `.agents/hooks/brain-lease-guard.py` and `.agents/hooks/vault-boundary-guard.py` against non-canonical, symlinked, and `cd`-rebased delegated writes to `.agents/sessions/contracts/` across all session states.
    - Closed Round-4 in-contract findings in `.agents/hooks/vault-boundary-guard.py` and `.agents/hooks/public-pretool.py`: macOS `/System/Volumes/Data` firmlink normalization, `git diff --output` write detection, space-containing external paths in `git -C`/`clone`/`worktree`, safe tilde handling (`HEAD~1`, `~5%`, `~nosuchuser/x`), single-quoted `git commit -m "$(cat <<'EOF'...)"` message tolerance without a heredoc parser, and hard-denying mutating `git config --global` (`~/.gitconfig`) while preserving read-only queries.
    - Allowed writes to files named exactly `.env.example` (owner decision); every other `.env` / `.env.*` name stays hard-denied, including symlinks resolving to `.env`, `cd`-rebased redirects, and names with trailing `.`, `,`, quote, or space characters. The guard now marks sensitive denials with a dedicated hint line that `public-pretool.py` treats as a hard deny instead of a Claude Code `ask`.
    - Rebuilt sterile `work/build/carik-vault-release.zip` deterministically with updated member delta pins in `scripts/test_assemble_carik.py`.
  - Fixed `DEBT-0017` Codex CLI (`v0.178.0` / `v0.179.0`) `UserPromptSubmit` and `Stop` hook JSON schema mismatch in `.agents/hooks/codex-adapter.py` by projecting child hook stdout strictly onto the Codex wire schemas (dropping unknown fields such as `status`/`session_id`/`turn`, enforcing `hookEventName: "UserPromptSubmit"` and non-empty block reasons, and falling back to `{}` on malformed object/array-like `UserPromptSubmit` output on success and non-object `Stop` output) while keeping Claude Code, Gemini CLI, Antigravity, and DeepSeek hooks unchanged.
- **Compatibility / Migration:**
  - Existing `0.9.4` child vaults upgrade cleanly to `0.9.5`; no manual steps are needed.
  - Writes into `.env` / `.env.*` directories, including a `.env.example` directory, are now hard-denied. Keep example settings in a regular `.env.example` file.

## [0.9.4] - 2026-12-22

- **Baseline:** `main` @ `9bf7dcc` (`v0.9.3`).
- **Affected profiles:** `app-build`. The `public` package changes only its version metadata.
- **Changes:**
  - Fixed `update_carik.py` clearing the executable bit on extensionless launcher scripts in `app-build` child vaults. `canonical_mode()` now treats an extensionless file that starts with a shebang as executable, which restores `.agents/skills/statechart/scripts/statechart` to `755`.
  - Aligned `profile_release_digest()` in `scripts/spawn_vault.py` with the same rule, so the `app-build` release identity records the correct mode.
- **Compatibility / Migration:**
  - Existing `0.9.3` child vaults upgrade cleanly to `0.9.4`. The update restores the executable bit on `statechart`; no manual `chmod` is needed.

## [0.9.3] - 2026-12-22

- **Baseline:** `main` @ `0503666` (`v0.9.2`).
- **Affected profiles:** `public`, `app-build`.
- **Changes:**
  - Upgraded `id-prose` across `IDP-DEBT-01..08`: refined cadence, calque lists (`references/universal-calques.txt` and `writing-style/universal-calques.txt`), oracle/lint checks (`check_sentences.py`, `prose_language_lint.py`, and factory `prose_style_audit.py`), S-P-O-K clarity, bridging, and bounded corpus learning (`references/corpus-protocol.md`, `references/meaning-equivalence.md`).
  - Added lazy-loaded Layer 1 `.agents/skills/id-prose/references/authorship-framing.md` for Draft from scratch and explicit structural edit (4-lock extraction or voice-dictation intake, 1-2 round red-team provocation, Tier 1/2/3 protocol, versioned two-layer Baseline promotion separate from raw scratchpad, macro flow/ending/hedging checks, and explicit non-dependency on third-party AI detectors) plus surgical Layer 2 updates in `SKILL.md`, `references/meaning-equivalence.md`, and `references/corpus-protocol.md` (Step 1 AUDIT dual-layout precedence and mode routing, Step 2/6 wedge-word diagnostic probe, Step 6 anti-over-smoothing cold review, expanded `#24/#25/#31` triage, and `NEEDS-CLARIFICATION` triggers) while preserving strict `D01-D04` equivalence on non-draft modes.
  - Synced the public `work/build/carik-source/.agents/skills/id-prose/SKILL.md` override (preserving 39-skill public exclusions and sterility) and updated the explicit 4-file `id-prose` delta pin in `scripts/test_assemble_carik.py`.
  - Added `.agents/skills/skill-eval/SKILL.md` (`category: "software-engineering"`, `generated: "profile"`, `profiles: ["app-build"]`, `publish_user: false`, `live_data: []`) codifying Carik's baseline-first skill evaluation SOP: Phase 0 readiness gate (`SHA256SUMS` freeze, negative controls, contamination guard, grader `--self-test`), Track A vs Track B scoring, new-skill `A / C` (`B = N/A`) and revision `A / B / C` arm matrices, isolated `omp` runner provenance, pre-registered Holm-Bonferroni policy tiers, and fail-open integration with vault-local `work/verification/tools/agent-eval-loop/` (`c1c2d56`) or Python stdlib/manual fallback.
  - Updated factory and `app-build` skill registries, rosters, and test assertions (`49 -> 50` factory skills, `43 -> 44` `app-build` Carik skills, `106 -> 107` spawned `app-build` total).
  - Hardened public ZIP sterility guards in `scripts/test_assemble_carik.py` and `.agents/skills/update-carik/scripts/test_update_carik.py` to reject `skill-eval`, `agent-eval-loop`, and `relai` in public package names, bytes, and manifests.
- **Compatibility / Migration:**
  - Existing `0.9.2` `public` and `app-build` child vaults upgrade cleanly to `0.9.3` via `update_carik.py` while preserving owner `writing-style/` files and `notes/korpus-id-prose/`. `skill-eval` ships only in factory and `app-build` vaults; the 39-skill `public` participant ZIP remains sterile.

## [0.9.2] - 2026-12-21

- **Baseline:** `main` @ `a00f23c` (`v0.9.1`).
- **Affected profiles:** `public`, `app-build`.
- **Changes:**
  - Protected `writing-style/` in the `DEFAULT_PROTECTED_USER_PATHS` of both updaters, closing the gap where only release metadata carried that rule.
  - Protected `.agents/hooks/checks/` (owner incident checks) and `.agents/approvals/` (owner approval receipts) in `scripts/assemble_carik.py`, `scripts/spawn_vault.py`, and both `update_carik.py` copies. The `public` package ships an empty `.agents/hooks/checks/` directory, and `spawn_vault.py` starts each child with an empty check store instead of copying factory checks.
  - Defined one `app-build` child script set (`APP_BUILD_CHILD_RUNTIME_SCRIPTS` in `scripts/spawn_vault.py`) shared by spawning, `profile_release_digest()`, and the factory updater. Factory-only scripts (`assemble_carik.py`, `sync_vendor_skills.py`, `release_preflight.py`, `run_lane_a.py`, `debate_forum_runner.py`, `stage_reset.py`, `verify_worktree_target.py`) no longer reach `app-build` children or their release identity.
  - Local vendor skill links created by `scripts/sync_vendor_skills.py` no longer break spawning, updating from the factory (`--source .`), or the factory test suites.
  - Ignored `.agents/approvals/`, `.agents/.update.lock`, and `.agents/.update-in-progress.json` in child `.gitignore` templates.
  - Brought both `update-carik` skill copies and the public docs up to date with the protected paths, the post-update `sync-skills.py --wire-project --check-only` check, and the 39-skill public count. Also includes the factory-only pane-management, vendor-skill, and release preflight hardening from `2a1ad12` through `adaf75d`.
- **Compatibility / Migration:**
  - Existing `0.9.1` `public` and `app-build` child vaults upgrade to `0.9.2` via `update_carik.py` and keep their `writing-style/`, `.agents/hooks/checks/`, and `.agents/approvals/` content. Factory-only scripts that an earlier `app-build` update already wrote to a child stay in place; review and delete them by hand.
  - `.gitignore` remains user-owned, so existing children add the new ignore rules manually if they want them.

## [0.9.1] - 2026-12-20

- **Baseline:** `main` @ `e058736` (`v0.9.0`).
- **Affected profiles:** `public`, `app-build`.
- **Changes:**
  - Reconstructed universal `id-prose` skill (`DEBT-0025`) around meaning equivalence, privacy-safe authentic Indonesian usage browsing, cumulative per-vault corpus notes (`notes/korpus-id-prose/`), semiformal-kolokial default/fallback register, Fountain action-line handling with locked dialogue, and AI-tell triage (`references/meaning-equivalence.md`, `references/corpus-protocol.md`, Class-B exit-0 `fact_diff.py` without hardcoded `"sudiro"`, and dual-layout `prose_language_lint.py`).
  - Moved `writing-style/` from `upstream_owned_paths` to `protected_user_paths` in `scripts/assemble_carik.py`, `scripts/spawn_vault.py`, and `.agents/skills/update-carik/scripts/update_carik.py` so updates preserve owner style customizations across flat and nested layouts.
  - Documented `relai-ai/agent-eval-loop` (Apache 2.0) as an optional fail-open skill evaluation tool for factory and `app-build` workflows in `.agents/skills/README.md`, `WORKFLOW.md`, and `AGENTS.md` (excluded from the sterile `public` package).
- **Compatibility / Migration:**
  - Existing `0.9.0` `public` and `app-build` child vaults upgrade cleanly to `0.9.1` via `update_carik.py` while preserving customized `writing-style/` files and `notes/korpus-id-prose/`.

## [0.9.0] - 2026-12-18

- **Baseline:** `main` @ `13870b29fbf05981953c9a7dfb01af03cc6bdcbc` (unversioned ancestor; post-PR #33 `DEBT-0014` two-track `public` + `app-build` architecture).
- **Affected profiles:** `public`, `app-build`.
- **Changes:**
  - Added single canonical tracked `release_version: "0.9.0"` in `work/build/carik-manifest.json` while keeping `schema_version: 1` independent.
  - Added canonical pre-override `release_digest` projection and version propagation across `scripts/assemble_carik.py`, `scripts/sync-skills.py --build-claude-plugin --skill-set public`, `scripts/spawn_vault.py`, and both factory + sterile `carik-source` `update_carik.py` updaters.
  - Added `scripts/release_preflight.py` with full multi-builder clean-input closure verification, `CHANGELOG.md` / tag alignment, clean-export (`git archive`) verification, and draft-first `carik-release-manifest.json` binding.
  - Hardened both `update_carik.py` copies with fail-closed SemVer compatibility checks (allowing `0.x -> 1.x` graduation and `legacy-adoption` into majors `0` and `1`, rejecting downgrades and cross-major jumps to `>= 2` when `incoming.major != installed.major`), mandatory `--plan-digest` verified under exclusive target lock, pre-mutation metadata protection veto, durable `.agents/.update-in-progress.json` transaction journal + `--recover-rollback`, and commit-pinned `--from-github` release resolution.
  - Aligned `update-carik/SKILL.md` (factory and sterile `carik-source`) to preserve the 100% Python-free Markdown core for daily work and read-only inspection while requiring the verified Python updater for in-place mutating updates.
- **Compatibility / Migration:**
  - **Legacy pre-semver children (`13870b2`):** Valid `schema_version: 1` children without `release_version` are adopted cleanly into `0.9.0` via the documented trusted bootstrap updater with explicit preview (`--plan-digest`) and backup.
  - **One-time Cowork plugin version reset:** Prior unversioned builds of `work/build/carik-claude-plugin.zip` emitted an ad-hoc string (`1.0.0-20261202.g6cdd7cd`). Starting with `0.9.0`, official Cowork plugin bundles emit exact `release_version` (`0.9.0`) from `work/build/carik-manifest.json`, representing a one-time reset from the ad-hoc pre-versioned string to canonical `0.9.0`.
