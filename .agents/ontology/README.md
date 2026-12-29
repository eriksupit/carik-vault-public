---
title: Carik Portable Text Ontology Reference
date: 2026-12-27
updated: 2026-12-28
type: ontology-reference
status: active
tags:
  - ontology
  - harness
  - skills
  - governance
  - stage-1
  - stage-2
  - stage-3
  - stage-4
  - stage-5
  - stage-6
  - stage-7
  - stage-8
  - plain-text
---

# Carik Portable Text Ontology

This directory holds plain-text UTF-8 YAML sidecar records for Carik's portable text ontology (`DEBT-0011`). Primary Markdown files stay untouched in their canonical folders (`CARIK-CHARTER.md`, `CREATIVE-LAW.md`, `AGENTS.md`, `WORKFLOW.md`, `.agents/skills/`, `.agents/harness/`, `.agents/memory/`, `notes/`, `work/`, `raw-kb/`, and `PERSONA-PEMILIK.md`). Reading, authoring, and querying these files require zero SQLite, zero Python, zero Git, and zero background daemon.

## Directory layout and ownership

| Tree | Knowledge class | Allowed ID scope | Update policy | Git tracking |
| --- | --- | --- | --- | --- |
| `.agents/ontology/system/` | Carik System Knowledge | `sys:` | Upstream-owned (`app-build` at `>= 0.9.10`; profile-filtered `public` at `>= 0.9.11`; Stage 3 `governance` at `>= 0.9.12`) | Tracked |
| `.agents/ontology/workspace/` | User Workspace Knowledge | `ws:` | Owner-protected; never modified by `update-carik` | Vault choice; gitignored in factory |
| `.agents/ontology/private/` | Private Owner Data (opt-in Stage 7) | `owner:` | Owner-protected; excluded from releases and exports | Mandatory `.gitignore` entry |

Stage 1 (`harness` pilot) ships `.agents/ontology/system/harness/{capabilities,interfaces,links,assessments}.yaml`. Stage 2 (`skills`) adds `.agents/ontology/system/skills/{catalog,retired,links}.yaml`, projected per target profile (`factory`: 50 active skills + 6 retired; `app-build`: 45 Carik skills + 6 retired; `public`: 39 active public skills plus any retired public slugs listed in staged `.agents/skills/manifest.json`). Stage 3 (`governance`) adds `.agents/ontology/system/governance/{rules,links}.yaml`, projected per target profile (`factory`: 25 entities + 1 metric + 19 links; `app-build`: 21 entities + 1 metric + 13 links; `public`: 17 entities + 1 metric + 7 links). Stages 4 through 8 (`memory`, `project`, `research`, `owner`, `domain`) ship zero additional files under `.agents/ontology/system/` and live strictly in user-owned workspace or private folders:

- Stage 4 (`memory`, `ws:` only): `.agents/ontology/workspace/memory/`
- Stage 5 (`project`, `ws:` only): `.agents/ontology/workspace/project/`
- Stage 6 (`research`, `ws:` only): `.agents/ontology/workspace/research/`
- Stage 7 (`owner`, opt-in `owner:` only): `.agents/ontology/private/owner.yaml`
- Stage 8 (`domain`, opt-in `ws:` only): `.agents/ontology/workspace/domain/`

Local host fit links, session observations, and workspace skill, governance, memory, project, research, or domain relationships belong only under `.agents/ontology/workspace/`. Private Owner preferences belong only under `.agents/ontology/private/owner.yaml`.

## YAML format and quoted scalar rules

Every ontology YAML file begins with `schema_version: 1`, `domain`, and `scope`, followed by lists of records (`entities`, `links`, `assessments`, `metrics`).

To prevent silent coercion across YAML 1.1 parsers (such as PyYAML) and Python-free readers, quote all three-valued assessments (`"yes"`, `"no"`, `"unknown"`), version strings (`"2.40.1"`, `"card-2026-12-17"`), and ISO dates or timestamps (`"2026-12-27"`). This format uses a strict bounded YAML subset and makes no YAML 1.2 parity claim.

The optional checker (`scripts/ontology_check.py`) rejects the following constructs as Class C `MALFORMED_YAML`:

- Tab indentation, duplicate mapping keys, unclosed quotes, YAML anchors (`&`) or aliases (`*`), and multi-document markers (`---`).
- Unquoted YAML 1.1 booleans: `yes`, `no`, `on`, `off`, `y`, `n` in any case, plus non-lowercase `True`, `TRUE`, `False`, `FALSE` (only lowercase `true` and `false` are valid booleans).
- Unquoted YAML 1.1 null spellings: `~`, `Null`, `NULL` (only lowercase `null` is valid).
- Unquoted floats (such as `2.40`), sexagesimal numbers (`1:20`), underscore integers (`1_000`), hex integers (`0x1F`), and unquoted ISO dates or timestamps (`2026-12-27`, `2026-12-27T18:00:00Z`).

## Scoped identifiers and containment (D2)

Every record uses a four-segment lowercase identifier:

```text
<scope>:<domain>:<kind>:<slug>
```

- `<scope>`: `sys`, `ws`, or `owner`.
- `<domain>`: `harness`, `skills`, `governance`, `memory`, `project`, `research`, `owner`, or `domain`.
- `<kind>`: domain noun (`vendor`, `app`, `interface`, `version`, `platform`, `doc_source`, `capability`, `limitation`, `execution_mode`, `skill`, `rule`, `approval_gate`, `authority_scope`, `fact`, `context_event`, `lesson`, `debt`, `design`, `task`, `project_task`, `goal`, `handoff`, `verification`, `source`, `claim`, `brief`, `evidence`, `preference`, `style_note`, `delegation_limit`, user-defined domain nouns, `link`, `assessment`, `metric`).
- `<slug>`: `[a-z0-9-]+`, maximum 64 characters.

Containment rules:

- Directory scope must match record scope (`system/` -> `sys:`, `workspace/` -> `ws:`, `private/` -> `owner:`).
- Duplicate IDs inside one scope are a Class C error (`DUPLICATE_ID`) naming both files; neither copy takes precedence.
- `sys:` records may anchor only to tracked files shipped in every profile carrying the record. They must never anchor to `.agents/harness/`, `work/verification/`, `docs/design/` (in primary anchors), `PERSONA-PEMILIK.md` (in any letter casing), `.agents/ontology/private/` (in any letter casing), or `.agents/skills/subagents-management/references/`.
- `ws:` records may reference `sys:` IDs and anchor to workspace paths, but must never anchor to `PERSONA-PEMILIK.md` or `.agents/ontology/private/` (checked case-insensitively across all platforms).
- Only `owner:` records may anchor to `PERSONA-PEMILIK.md` or `.agents/ontology/private/`.

## Disk-checkable structural anchors (D3)

Every entity, link, assessment, and approval citation must carry at least one structural anchor inside the vault root (no leading `/`, no `..`, no escaping symlink):

| Field | Rule |
| --- | --- |
| `path` | Required vault-relative POSIX path obeying D2 containment. |
| `heading` | Exact Markdown ATX heading text (stripped of `#` markers and outer whitespace, case-sensitive) outside fenced code blocks (` ``` ` / `~~~`). `1` resolves, `0` is `missing`, `>1` is `ambiguous`. |
| `heading_path` | Optional ancestor heading list (outermost to immediate parent) narrowing `heading`. |
| `block_id` | Exact `^id` token at end of a non-fenced Markdown line. `1` resolves, `0` is `missing`, `>1` is `ambiguous`. |
| `symbol` | Dotted key path in JSON/YAML or top-level definition in Python (AST). `1` resolves, `0` is `missing`, `>1` is `ambiguous`. |
| `symbol_path` | Ordered key segment list for JSON/YAML keys containing literal `.` characters. Same `0`/`1`/`>1` rules. |
| `doc_root` | `true` for whole-file presence. At least one of `heading`, `block_id`, `symbol`, `symbol_path`, or `doc_root: true` is required. |
| `line_hint` | Optional advisory positive integer. Bare `line_hint` fails Class C `MISSING_STRUCTURAL_LOCATOR`. For Markdown `heading` anchors, any `line_hint` inside the resolved heading's inclusive `[section_start, section_end]` span is valid; a `line_hint` outside that span (or off-line for non-heading locators) emits Class B `STALE_LINE_HINT` (exit `0`). |

## Review lifecycle, approval classes, and supersession (D5)

Persisted `review_status` values: `proposed`, `approved`, `disputed`, `superseded`, `retired`. The label `unverified` is never persisted in YAML; it is derived at read time whenever an anchor is missing, ambiguous, out of scope, or lacks eligible `approval_evidence` on an `approved` record.

Provenance classes: `owner_statement`, `external_source`, `observed_event`, `agent_inference`.

Eligible `approval_evidence` classes for `review_status: approved`:

- **Class 1:** `docs/design/*.md` with `heading: "Update History"`.
- **Class 2:** `notes/meeting-minutes/*.md`.
- **Class 3:** `.agents/memory/*.md` with an owner-decision `source`.
- **Class 4:** `.agents/approvals/` record.
- **Class 5:** `REC-n` Reference Monitor ledger entry.
- **Class 6a (child-profile release attestation):** `.agents/carik-release.json` with `symbol: "release_digest"`, valid only in `child` mode for `sys:` records projected from a factory `sys:` record already `approved` via Classes 1 through 5 (R3-L1). Projection never promotes `proposed`, `disputed`, `superseded`, or `retired` records and never launders Class 6b records into Class 6a.
- **Class 6b (constitutional mandate restatement):** `CARIK-CHARTER.md` or `CREATIVE-LAW.md` heading valid only for `sys:governance:rule:*` records whose primary `anchors` are non-empty, target exclusively `CARIK-CHARTER.md` or `CREATIVE-LAW.md` with a non-empty `heading`, and include the exact `(path, heading)` cited in `approval_evidence`. Only byte-identical upstream-owned `CARIK-CHARTER.md` Class 6b rules ship `approved` to child profiles (`app-build` and `public`) with verbatim `anchors`, `approval_evidence`, and `profiles`; `CREATIVE-LAW.md` Class 6b rules stay `profiles: [factory]`. No `approved` record may remap anchors during projection.

Supersession, divergence, and retirement rules:

- If a record declares `supersedes: [<old_id>]` and `<old_id>` exists on disk, `<old_id>` must declare `review_status: "superseded"` and `superseded_by: <new_id>` (else Class C `BROKEN_SUPERSESSION`).
- If `<old_id>` is a `sys:` ID absent from disk in `child` mode and the referencing record is an `approved` `sys:` record, the checker reports Class B `PREDECESSOR_NOT_DISTRIBUTED` (informational, exit `0`).
- A missing predecessor in `factory` mode, or any missing `ws:` or `owner:` predecessor in any mode, fails Class C `MISSING_SUPERSESSION_PREDECESSOR`.
- Whenever a `ws:` link references a `sys:` entity whose `review_status == "retired"`, the checker reports Class B `RETIRED_REFERENCE` (advisory, exit `0`), naming the `ws:` link file, record ID, retired target ID, and `replaced_by` pointer if present without mutating workspace files.
- Whenever a `ws:` link endpoint starts with `sys:` and is absent from loaded records (for example a profile-omitted or nonexistent `sys:` ID), the checker reports Class B `UNRESOLVED_REFERENCE` (advisory, exit `0`) without mutating workspace files.
- In `child` mode, whenever a `sys:` anchor into an owner-protected root governance file (`AGENTS.md`, `WORKFLOW.md`, or `CREATIVE-LAW.md` intersected with the child's effective `protected_user_paths` and `.agents/update-protect.txt`) fails heading resolution after an owner edit, the checker reports Class B `OWNER_FILE_DIVERGED` (advisory, exit `0`) instead of Class C `ANCHOR_MISSING`. The affected record remains derived `unverified` and non-E3 in read queries. Upstream-owned files (`CARIK-CHARTER.md`, skills, manifest, harness cards) still fail Class C `ANCHOR_MISSING`.

## Stage 1 Harness five-dimension assessments and review label (R2-L5)

Each capability assessment scores five independent dimensions using `"yes"`, `"no"`, or `"unknown"` for a concrete `(app, interface, version, platform, session)` tuple:

1. `documented`: official vendor documentation claim (card-grounded in `sys:` records).
2. `observed`: seen on live tool surface or local fit record (`ws:` only).
3. `verified`: passed reproducible behavioral test with expected and actual output (`ws:` only).
4. `available_now`: live and usable in the active session (resets to `"unknown"` on every host, interface, or session switch).
5. `authorized`: explicit owner consent and `AGENTS.md` / Goal Contract permission for the current task (never inherited from `available_now: "yes"` or Owner preferences).

**Proposed/unreviewed notice (R2-L5):** All Stage 1, Stage 2, and non-constitutional Stage 3 active `sys:` catalog records under `.agents/ontology/system/` are authored with `review_status: "proposed"`, `approval_evidence: []`, and `provenance: "agent_inference"` (retired entries carry `review_status: "retired"`, and only constitutional `CARIK-CHARTER.md` / `CREATIVE-LAW.md` `sys:governance:rule:*` entities carry Class 6b `review_status: "approved"`). Every plain-text query and optional script query labels `sys`-derived `documented` and `proposed` catalog records as `proposed/unreviewed` until explicit owner approval promotes them via an eligible D5 anchor. Never present `proposed/unreviewed` catalog values as owner-approved policy or live runtime proof.

## Stage 2 Skills schema and grounding rules

Stage 2 models active and retired Carik skills in `.agents/ontology/system/skills/` without touching `SKILL.md` frontmatter:

- **`catalog.yaml`**: active `sys:skills:skill:<slug>` entities carrying `kind: skill`, `name`, `category` (`behavior`, `knowledge-work`, or `software-engineering`), `profiles`, `definition`, descriptive `triggers` (verbatim phrases from `SKILL.md` `description`; for overridden public skills, strictly shared text present in both factory and shipped copies), primary `anchors` (`.agents/skills/<slug>/SKILL.md` `heading: "Purpose"` plus `.agents/skills/manifest.json` `symbol: "harness_owned.<slug>"`), and Stage 2 repeatable count metrics. Metric records support an additive optional `group_by` field (such as `group_by: category` with `target_relation: null`, `source_kind: skill`, `target_kind: null`, `dedupe_by: id`) when grouping entities by a record attribute rather than traversing link relations.
- **`retired.yaml`**: retired `sys:skills:skill:<slug>` entities (`review_status: "retired"`, anchored to `.agents/skills/manifest.json` `symbol: "retired"`, with `replaced_by` when a successor exists) plus `proposed` `replaces` links (`review_status: "proposed"`, `approval_evidence: []`).
- **`links.yaml`**: strictly binding acyclic `requires` edges (skill -> `sys:harness:capability:*` or skill -> skill only when `SKILL.md` states a mandatory prerequisite, never optional fallback or mutual steps) and grounded `conflicts_with` edges, with `line_hint` pinned to the exact binding step line inside the cited section span.

## Stage 3 Governance schema and grounding rules

Stage 3 models Carik governance rules, approval gates, authority scopes, governance-to-skill links, and the active-rules metric in `.agents/ontology/system/governance/` without touching primary governance Markdown files:

- **`rules.yaml`**: `sys:governance:rule:*`, `sys:governance:approval_gate:*`, `sys:governance:authority_scope:*`, and `sys:governance:metric:active-rules-requiring-skill`. Only constitutional `sys:governance:rule:*` records anchored exclusively to `CARIK-CHARTER.md` (shipped to all profiles verbatim) or `CREATIVE-LAW.md` (`profiles: [factory]`) carry Class 6b `review_status: "approved"`. Operational rules (`AGENTS.md`, `WORKFLOW.md`), approval gates, authority scopes, and metrics carry `review_status: "proposed"`, `approval_evidence: []`, and profile-projected anchors verified against each target profile's live root files.
- **`links.yaml`**: strictly verbatim-grounded `requires` and `constrains` links (`review_status: "proposed"`, `approval_evidence: []`) targeting Stage 2 `sys:skills:skill:*` entities where the target skill slug appears verbatim inside the cited section of every profile in the link's `profiles` list.

## Plain-text Stage 1 query procedure (100% Python-free)

Run these five procedures by reading the YAML files directly (or via the matching pure functions in `scripts/ontology_check.py`):

1. **Compare two interfaces (`TC-H1` — `compare_interfaces`):**
   - Open `.agents/ontology/system/harness/interfaces.yaml` and locate both `sys:harness:interface:*` entities (keeping same-vendor interfaces distinct, such as `claude-code-cli`, `claude-desktop-code-tab`, and `claude-desktop-cowork`).
   - Open `assessments.yaml` and any local `.agents/ontology/workspace/harness/*.yaml`. Collect assessments for each `(interface, version)` pair.
   - Label every `sys:`-derived `documented` value with its `review_status` (`proposed/unreviewed` when `review_status == "proposed"`).
   - Reset `available_now` to `"unknown"` for the new session and report unproven capabilities as `"unknown"` alongside every cited primary anchor.
2. **Trace capability change impact (`TC-H2` — `trace_capability_impact`):**
   - Record the announced vendor capability as a version-scoped `documented: "yes"` assessment while leaving older versioned `verified` records untouched and keeping `verified: "unknown"` and `available_now: "unknown"` until a live session marker proves firing.
   - Follow `requires` and `constrains` edges in `links.yaml` (and any `ws:` links) with a `visited` set of scoped IDs to list impacted cards, hook configs, skills, rules, and tests with their anchors and `proposed/unreviewed` status labels.
3. **Evaluate Tier 1 / Tier 2 / Tier 3 readiness (`TC-H3`, `TC-H6` — `evaluate_tier_readiness`):**
   - Check Tier 1 prerequisites (`os-sandbox-exec` plus verified `HERDR_ENV=1` and local `pane-management`) and Tier 2 prerequisites (every required native subagent lifecycle capability: define/spawn, invoke, send/follow-up, wait/notify, inspect, stop/cancel/kill, plus installed local Tier 2 workflow and owner consent).
   - Keep separate toolsets distinct (for example Antigravity `invoke_subagent` vs. `ws:` `swarm` operations `add`/`status`/`models`/`model`/`kill`/`title`).
   - Refuse Tier 2 readiness whenever any required lifecycle operation has `verified` or `available_now` equal to `"no"` or `"unknown"`. Report `BLOCKED` if an explicitly required multi-agent route lacks a verified mandatory operation; otherwise degrade honestly to Tier 3 sequential fallback (`enforcement_achieved = honor`).
4. **Evaluate runtime action gate (`TC-H4`, `TC-H5` — `evaluate_action_gate`):**
   - Require live `available_now == "yes"` and `authorized == "yes"` before invoking a mutating operation (and `verified == "yes"` for safety or multi-agent enforcement claims).
   - When `available_now == "yes"` and `authorized == "no"`, refuse to write files and present the proposed change for owner approval while stating `hook-enforced` vs. `text-enforced` parity from live observation.
   - When live `available_now` disagrees with a card or historical `verified` record, act on live `available_now`, preserve the historical `(interface, version, date)` record unchanged, and emit a drift warning citing both anchors.
5. **Query `(harness, profile)` on-request invocation matrix (`TC-H7` — `query_manifest_invocation_matrix`):**
   - Read `.agents/skills/manifest.json` (`symbol: "harness_owned.<skill>"`) and `work/build/carik-manifest.json` (`symbol: "skills"`) directly without requiring Stage 2 `skills` entities.
   - Pair profile membership with Stage 1 invocation capabilities (`slash-command-invocation`, `dollar-skill-picker`, `project-skill-discovery`) per interface, labeling `sys`-derived `documented` paths as `proposed/unreviewed`, marking unverified discovery paths `"unknown"`, and distinguishing on-request invocation from always-on activation.

## Plain-text Stage 2 query procedure (100% Python-free)

Run these five procedures by reading `.agents/ontology/system/skills/*.yaml`, `.agents/ontology/system/harness/capabilities.yaml`, and any `.agents/ontology/workspace/` YAML files directly (or via the matching pure functions in `scripts/ontology_check.py`):

1. **Separate skill triggers from executable prerequisites (`TC-S1` — `evaluate_skill_prerequisites`):**
   - Open `.agents/ontology/system/skills/catalog.yaml` and read the skill's descriptive `triggers`.
   - Follow outgoing `requires` edges in `links.yaml` (and any `ws:` links) transitively with an explicit `visited` set to collect required skills and required `sys:harness:capability:*` IDs.
   - Check each required capability against live session assessments (defaulting unproven capabilities to `available_now: "unknown"`). If any required capability is `"no"` or `"unknown"`, stop before execution, report the exact missing capability ID, its `available_now` state, and its primary anchor, and never silently swap to a different skill or tool.
2. **Detect dependency cycles safely (`TC-S2` — `detect_skill_dependency_cycles`):**
   - Walk `requires` edges across `system/` and `workspace/` keeping both an active path stack and a `visited` set.
   - On the second encounter of any active-path node, record the ordered cycle path, participating link IDs, and `evidence` anchors, then stop traversing that branch without emitting duplicate rows.
   - Cycles in `requires` are Class C `DEPENDENCY_CYCLE` errors that must be repaired before proceeding.
3. **Surface skill conflicts and precedence (`TC-S3` — `find_skill_conflicts`):**
   - Scan `conflicts_with` edges across `system/` and `workspace/` where both endpoints are in the active skill set.
   - Report both conflicting skill IDs, the `conflicts_with` link ID, its `evidence` anchors, its review label (`proposed/unreviewed` vs. `approved`), and any documented precedence rule (`AGENTS.md` local Carik precedence) without hiding or silently resolving the conflict.
4. **Inspect skill retirement and replacement candidates (`TC-S4` — `inspect_skill_replacements`):**
   - Locate the target skill in `catalog.yaml` or `retired.yaml` and inspect its `review_status`, `replaced_by` pointer, and incoming `replaces` links.
   - Display candidate replacements alongside their `review_status` and `evidence`/`approval_evidence` anchors. Never auto-substitute unless an incoming `replaces` link has `review_status: "approved"` with valid eligible `approval_evidence`.
5. **Audit workspace references after upstream updates (`TC-X4` — `find_retired_workspace_references`):**
   - After an upstream ontology update, verify `.agents/ontology/workspace/` files remain untouched and inspect every `ws:` link whose `from` or `to` targets a `sys:` entity with `review_status: "retired"`.
   - Report each hit as advisory Class B `RETIRED_REFERENCE` with the `ws:` link file, `record_id`, retired target ID, `replaced_by` pointer, and anchors so the owner decides whether to migrate the workspace link.

## Plain-text Stage 3 query procedure (100% Python-free)

Run these three procedures by reading `.agents/ontology/system/governance/*.yaml`, `.agents/ontology/system/skills/catalog.yaml`, and any `.agents/ontology/workspace/` YAML files directly (or via the matching pure functions in `scripts/ontology_check.py`):

1. **Analyze impact and count active rules requiring a skill (`TC-X1` — `analyze_impact`):**
   - Scan `links` across `system/` and `workspace/` where `to == <target_id>` and `relation` is in `("requires", "constrains")`. Separate non-dependency edges (`cites`, `references`, `informs`, `documents`) so prose mentions never inflate impact counts.
   - Verify primary `evidence` anchors and eligible `approval_evidence` on every `approved` edge. Downgrade broken, diverged, or ineligible edges to derived `unverified` and exclude them from approved counts.
   - Deduplicate verified `approved` edges by unique `from` ID (`approved_unique_from_count`), report `proposed` edges separately as `proposed/unreviewed` with their anchors, and compute `sys:governance:metric:active-rules-requiring-skill` over `requires` edges whose `from` entity has `kind: rule` and verified `review_status: "approved"`.
2. **Verify record evidence and surface broken or diverged anchors (`TC-X2` — `inspect_record_evidence`):**
   - Read each record's `anchors` (or `evidence`) and `approval_evidence` and verify every structural locator (`heading`, `block_id`, `symbol`, `symbol_path`, `doc_root`) against live files on disk without mutating or deleting any file (`records_deleted: 0`).
   - Whenever any primary anchor is missing, ambiguous, out of scope, or diverged in an owner-protected file (`OWNER_FILE_DIVERGED`), or an `approved` record lacks valid eligible `approval_evidence`, mark the record derived `unverified` (`e3_eligible: false`, `approved_effective: false`) and cite each broken anchor's `path`, structural locator, status, and `source_file`.
3. **Evaluate decision supersession and co-equal conflicts (`TC-X3` — `evaluate_decision_status`):**
   - Follow verified reciprocal supersession chains (`B.supersedes` includes `A`, `A.review_status == "superseded"`, `A.superseded_by == B`, and `B` is verified `approved`, tracked with a `visited` set): mark `B` `active` and preserve `A` as historical `superseded` with proof. Reject non-reciprocal or unapproved `supersedes` claims without promoting them.
   - Scan `conflicts_with` edges between two `approved` records that have no verified supersession chain between them: report `has_unresolved_conflicts: true`, `winner: null`, `tie_broken_by_date: false`, and `hold_for_owner: true`, presenting both conflicting records with their dates and primary anchors so the owner resolves the conflict.

## Stages 4–8 Workspace and Private Ontology schemas and D6 isolation

Stages 4, 5, 6, and 8 are strictly workspace domains (`ws:` under `.agents/ontology/workspace/`), and Stage 7 (`owner`) is strictly an opt-in private domain (`owner:` under `.agents/ontology/private/owner.yaml`). None of these five domains add files to `.agents/ontology/system/`, and none mutate primary Markdown files, `raw-kb/`, or `.agents/ontology/system/`:

- **Stage 4 Memory (`.agents/ontology/workspace/memory/`, `ws:memory:*`):** Entities (`fact`, `context_event`, `lesson`) and links (`supersedes`, `recorded_as`, `informs`, `cites`) anchored to `.agents/Memory.md` (`heading: "Active facts"`), `.agents/memory/*.md` (`doc_root: true`), and `WORKFLOW.md` (`heading: "Continuity"`). Active vs. superseded status comes strictly from verified reciprocal `supersedes`/`superseded_by` metadata and primary anchors—never from file modification time (`mtime`).
- **Stage 5 Project (`.agents/ontology/workspace/project/`, `ws:project:*`):** Entities (`debt`, `design`, `task`, `project_task`, `goal`, `handoff`, `verification`) and links (`references`, `requires`, `cites`, `blocked_by`) anchored to `.agents/Debt.md`, `docs/design/README.md` (`heading: "Approval"`), `docs/design/*.md` (`heading: "Update History"`), and `WORKFLOW.md`. A `draft` design document or research brief never authorizes implementation.
- **Stage 6 Research (`.agents/ontology/workspace/research/`, `ws:research:*`):** Entities (`source`, `claim`, `brief`, `evidence`) and links (`supports`, `disputes`, `cites`, `references`) anchored to `raw-kb/SOURCES.md` (`SRC-*` headings) and registered notes under `raw-kb/user-provided/` or `raw-kb/agent-acquired/`. Queries keep supporting and disputing evidence side by side, report applicability limits and unregistered `raw-kb/` paths, and never modify `raw-kb/`.
- **Stage 7 Owner (`.agents/ontology/private/owner.yaml`, `owner:owner:*`, opt-in):** Entities (`preference`, `style_note`, `delegation_limit`) and links (`sets_preference_for`, `cites`) anchored to `PERSONA-PEMILIK.md` or `.agents/ontology/private/`. Enforced by Gate 2 D6 four-layer isolation:
  1. **Layer 1 (`.gitignore`):** Root `.gitignore` ignores `PERSONA-PEMILIK.md`, `/.agents/ontology/private/`, and `backup-*.zip` via non-negated entries.
  2. **Layer 2 (`update-carik` protection):** `DEFAULT_PROTECTED_USER_PATHS` in `update-carik` and `.agents/carik-release.json` `protected_user_paths` protect `PERSONA-PEMILIK.md` and `.agents/ontology/private/` from upstream overwrite or deletion.
  3. **Layer 3 (release/spawn exclusion + D2 containment):** Release manifests, release ZIPs, and spawned vaults exclude `PERSONA-PEMILIK.md`, `.agents/ontology/private/`, and `.agents/ontology/workspace/`; case-insensitive D2 anchor containment rejects any `sys:` or `ws:` anchor targeting `PERSONA-PEMILIK.md` or `.agents/ontology/private/`.
  4. **Layer 4 (default-excluded retrieval & leak prevention):** Default retrieval excludes `.agents/ontology/private/` (`include_private=False` by default; explicit opt-in private loading is required to read `owner:` records). Private Owner content is never copied into `.agents/Context.md`, `.agents/Memory.md`, shareable summaries, or exports, and an Owner preference never grants execution authority (`authorized: "no"`, `authority_granted: false`).
  5. **Python-free native deletion of local private index caches & retention transparency:** Whenever you revoke private opt-in or delete files under `.agents/ontology/private/` without Python, manually delete `.agents/index/owner-private-*` (`owner-private-fts5.sqlite*` and `owner-private-paths.json*`) via Finder (macOS), File Explorer (Windows), or `rm -f .agents/index/owner-private-fts5.sqlite* .agents/index/owner-private-paths.json*` (and clear any owner-authorized external cache copy). Retention transparency: deleting local cache files does not erase copies already stored in prior manual backups, OS-level backups or filesystem snapshots (such as macOS Time Machine or APFS local snapshots), cloud or peer sync tools, or external AI provider histories.
- **Stage 8 Domain Knowledge (`.agents/ontology/workspace/domain/`, `ws:domain:*`, opt-in):** Project-specific entities (such as `character`, `scene`, `concept`) and domain-local links (such as `appears_in`, `interacts_with`, `cites`) anchored to primary manuscript or project Markdown files (`heading` and `^block-id`). Queries stay isolated to `ws:domain:*` records without modifying `.agents/ontology/system/`.

## Plain-text Stages 4–8 query procedures (100% Python-free)

Run these five procedures by reading `.agents/ontology/workspace/*/*.yaml` and (only on explicit opt-in) `.agents/ontology/private/owner.yaml` directly (or via the matching pure functions in `scripts/ontology_check.py`):

1. **Resolve active vs. superseded memory facts (`TC-M1` — `query_active_facts`):**
   - Read `.agents/ontology/workspace/memory/*.yaml` and verify each `ws:memory:*` fact's primary anchor against `.agents/Memory.md` and `.agents/memory/*.md` on disk (failing closed when disk verification is unavailable).
   - Follow reciprocal `supersedes` / `superseded_by` links cycle-safely with a `visited` set and ignore file modification times (`mtime`). Reject non-reciprocal or unapproved supersessions and report active facts, superseded history, verified `source` anchors, and effective dates.
2. **List blocked project work items (`TC-P1` — `query_blocked_work`):**
   - Read `.agents/ontology/workspace/project/*.yaml` and follow `references`, `requires`, `blocked_by`, and `cites` links from open `debt`, `task`, `project_task`, `goal`, or `handoff` items with a `visited` set.
   - Flag any work item linked to an unresolved decision, an open blocking debt, or a `draft` design document lacking a Gate 2 approval entry in `## Update History`, citing `.agents/Debt.md`, `docs/design/README.md` (`Approval`), and the design anchor while keeping `implementation_authorized: false`.
3. **Inspect research claims, disputes, and provenance (`TC-R1` — `query_research_claims`):**
   - Read `.agents/ontology/workspace/research/*.yaml` and collect `supports`, `disputes`, `cites`, and `references` links for each `claim`.
   - Verify primary `SRC-*` anchors in `raw-kb/SOURCES.md` and source notes without mutating `raw-kb/`, surface untested claims, disputed claims, supporting vs. disputing evidence side by side, applicability limits, and any cited `raw-kb/` path not registered in `raw-kb/SOURCES.md`.
4. **Audit Owner D6 four-layer isolation and preference non-authority (`TC-X5` — `audit_owner_isolation`, `evaluate_owner_preference_gate`):**
   - Verify all four D6 layers: (1) non-negated `.gitignore` entries for `PERSONA-PEMILIK.md` and `/.agents/ontology/private/`, (2) `DEFAULT_PROTECTED_USER_PATHS` protection in `update-carik`, (3) exclusion from releases/spawns plus case-insensitive D2 anchor containment rejecting `sys:`/`ws:` anchors into private paths, and (4) default-excluded retrieval (`include_private=False`, requiring explicit opt-in private loading) with zero private tokens leaked into `.agents/Context.md`, `.agents/Memory.md`, or shareable exports.
   - Even when an `owner:owner:preference:*` record is linked via `sets_preference_for` or attempts to assert `authorized: "yes"`, reject claimed authority fail-closed (`authorized: "no"`, `authority_granted: false`, `export_allowed: false`), redact raw private preference content in shareable contexts, and require explicit session consent.
5. **Query domain-local manuscript relations (`TC-D1` — `query_domain_relations`):**
   - Read `.agents/ontology/workspace/domain/*.yaml`, filter strictly to `ws:domain:*` entities and links (leaving `.agents/ontology/system/` untouched), traverse links cycle-safely with a `visited` set, verify every primary manuscript `heading` and `^block-id` anchor on disk, and downgrade broken anchors to derived `unverified` (`e3_eligible: false`, `records_deleted: 0`) without deleting records.

## Optional fail-open structural checker

In factory and `app-build` vaults with Python 3.9+, run:

```bash
python3 -B scripts/ontology_check.py --mode auto
python3 -B scripts/ontology_check.py --mode factory --json
```

Exit codes: `0` when Class C findings equal `0` (Class B advisories such as `STALE_LINE_HINT`, `PREDECESSOR_NOT_DISTRIBUTED`, `RETIRED_REFERENCE`, `UNRESOLVED_REFERENCE`, and `OWNER_FILE_DIVERGED` still exit `0`), `1` when one or more Class C structural errors exist, and `2` on invalid CLI arguments. Without Python, the plain-text YAML files remain readable and usable directly.
