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
  - plain-text
---

# Carik Portable Text Ontology

This folder holds plain-text UTF-8 YAML sidecar records for Carik's portable text ontology. Your primary Markdown notes and governance files stay untouched in their canonical folders (`CARIK-CHARTER.md`, `CREATIVE-LAW.md`, `AGENTS.md`, `WORKFLOW.md`, `.agents/skills/`, `.agents/harness/`, `.agents/memory/`, `notes/`, `work/`, `raw-kb/`, and `PERSONA-PEMILIK.md`). Reading, authoring, and querying these files require zero SQLite, zero Python, zero Git, and zero background daemon.

## Directory layout and ownership

| Tree | Knowledge class | Allowed ID scope | Update policy |
| --- | --- | --- | --- |
| `.agents/ontology/system/` | Carik System Knowledge | `sys:` | Upstream-owned; refreshed cleanly by `update-carik` |
| `.agents/ontology/workspace/` | User Workspace Knowledge | `ws:` | Owner-protected; never modified by `update-carik` |
| `.agents/ontology/private/` | Private Owner Data (opt-in) | `owner:` | Owner-protected; excluded from releases and backups |

The shipped system tree includes `.agents/ontology/system/harness/{capabilities,interfaces,links,assessments}.yaml` for host capabilities, `.agents/ontology/system/skills/{catalog,links}.yaml` (plus `retired.yaml` whenever a shipped skill is retired) for the active public Carik skills, and `.agents/ontology/system/governance/{rules,links}.yaml` for constitutional and operational governance rules and skill links. Add your own host fit observations, workspace skill notes, or workspace governance notes only under `.agents/ontology/workspace/`.

## YAML format and quoted scalar rules

Every ontology YAML file begins with `schema_version: 1`, `domain`, and `scope`, followed by lists of records (`entities`, `links`, `assessments`, `metrics`).

To prevent silent coercion across YAML readers and human editors, always quote three-valued assessments (`"yes"`, `"no"`, `"unknown"`), version strings (`"2.40.1"`, `"card-2026-12-17"`), and ISO dates or timestamps (`"2026-12-27"`). Avoid tabs, duplicate keys, YAML anchors (`&`) or aliases (`*`), multi-document markers (`---`), and unquoted booleans or nulls other than lowercase `true`, `false`, and `null`.

## Scoped identifiers and containment

Every record uses a four-segment lowercase identifier:

```text
<scope>:<domain>:<kind>:<slug>
```

- `<scope>`: `sys`, `ws`, or `owner`.
- `<domain>`: `harness`, `skills`, `governance`, `memory`, `project`, `research`, `owner`, or `domain`.
- `<kind>`: domain noun (`vendor`, `app`, `interface`, `version`, `platform`, `doc_source`, `capability`, `limitation`, `execution_mode`, `skill`, `rule`, `approval_gate`, `authority_scope`, `link`, `assessment`, `metric`).
- `<slug>`: `[a-z0-9-]+`, maximum 64 characters.

Containment rules:

- Directory scope must match record scope (`system/` -> `sys:`, `workspace/` -> `ws:`, `private/` -> `owner:`).
- Duplicate IDs inside one scope are invalid; fix duplicates before relying on either copy.
- `sys:` records anchor only to tracked files shipped in this vault. They never anchor to `.agents/harness/`, `PERSONA-PEMILIK.md`, or `.agents/ontology/private/`.
- `ws:` records may reference `sys:` IDs and anchor to workspace files, but never anchor to `PERSONA-PEMILIK.md` or `.agents/ontology/private/`.
- Only `owner:` records may anchor to `PERSONA-PEMILIK.md` or `.agents/ontology/private/`.

## Disk-checkable structural anchors

Every entity, link, assessment, and approval citation carries at least one structural anchor inside the vault root (no leading `/`, no `..`, no escaping symlink):

| Field | Rule |
| --- | --- |
| `path` | Required vault-relative POSIX path obeying containment rules. |
| `heading` | Exact Markdown ATX heading text (stripped of `#` markers and outer whitespace, case-sensitive) outside fenced code blocks. Must match uniquely. |
| `heading_path` | Optional ancestor heading list (outermost to immediate parent) narrowing `heading`. |
| `block_id` | Exact `^id` token at end of a non-fenced Markdown line. Must match uniquely. |
| `symbol` | Dotted key path in JSON/YAML. Must match uniquely. |
| `symbol_path` | Ordered key segment list for JSON/YAML keys containing literal `.` characters. |
| `doc_root` | `true` for whole-file presence. At least one structural locator (`heading`, `block_id`, `symbol`, `symbol_path`, or `doc_root: true`) is required. |
| `line_hint` | Optional advisory positive integer inside the resolved Markdown heading's section span (or exact target line for non-heading locators). Never use `line_hint` alone without a structural locator. |

## Review lifecycle and proposed/unreviewed notice

Persisted `review_status` values are `proposed`, `approved`, `disputed`, `superseded`, and `retired`. The label `unverified` is derived at read time whenever an anchor is missing, ambiguous, out of scope, diverged after an owner edit to a protected root governance file (`AGENTS.md`, `WORKFLOW.md`, or `CREATIVE-LAW.md`), or lacks eligible `approval_evidence` on an `approved` record.

Eligible `approval_evidence` sources for `review_status: approved` include owner decision notes in `notes/meeting-minutes/*.md`, owner-decision memory files in `.agents/memory/*.md`, `.agents/approvals/` records, constitutional mandate headings in `CARIK-CHARTER.md` or `CREATIVE-LAW.md` (for `sys:governance:rule:*` records whose primary `anchors` cite that exact heading), and `.agents/carik-release.json` (`symbol: "release_digest"`) for upstream-approved `sys:` records. Metric records support an additive optional `group_by` field (for example `group_by: category` with `target_relation: null`) when counting entities by an attribute rather than traversing link edges.

**Proposed/unreviewed notice:** Only the three constitutional `CARIK-CHARTER.md` `sys:governance:rule:*` entries ship with Class 6b `review_status: "approved"`. All other active `sys:` catalog records under `.agents/ontology/system/` are shipped with `review_status: "proposed"`, `approval_evidence: []`, and `provenance: "agent_inference"` until explicitly promoted through owner approval. Always treat `proposed` catalog records as `proposed/unreviewed` reference data rather than live runtime proof or owner-approved policy. If you rename a heading in your owner-protected `AGENTS.md`, `WORKFLOW.md`, or `CREATIVE-LAW.md`, your edit stays preserved and any `sys:` record whose heading no longer resolves is treated as an advisory `OWNER_FILE_DIVERGED` notice with derived status `unverified`. If a `ws:` link targets a missing `sys:` ID, treat it as an advisory `UNRESOLVED_REFERENCE` notice without mutating workspace files.

## Five-dimension capability assessments

Each host capability assessment scores five independent dimensions using `"yes"`, `"no"`, or `"unknown"` for a concrete `(app, interface, version, platform, session)` tuple:

1. `documented`: official vendor documentation claim (card-grounded in `sys:` records).
2. `observed`: seen on live tool surface or local fit record (`ws:` only).
3. `verified`: passed a reproducible check with expected and actual output (`ws:` only).
4. `available_now`: live and usable in the active session (resets to `"unknown"` on every host, interface, or session switch).
5. `authorized`: explicit owner consent and `AGENTS.md` permission for the current task (never inherited from `available_now: "yes"`).

## Plain-text Stage 1 Harness query procedures

Read `.agents/ontology/system/harness/*.yaml` and any local `.agents/ontology/workspace/harness/*.yaml` directly:

1. **Compare two host interfaces:** Locate both `sys:harness:interface:*` entries in `interfaces.yaml` (keeping same-vendor interfaces distinct), compare their assessments in `assessments.yaml` and any `ws:` files, label `sys:` `documented` values as `proposed/unreviewed`, reset `available_now` to `"unknown"` for the new session, and cite every primary anchor.
2. **Trace capability change impact:** Record any newly announced vendor capability as a version-scoped `documented: "yes"` assessment while leaving historical `verified` records untouched and keeping `verified` and `available_now` at `"unknown"` until observed live. Follow `requires` and `constrains` links with a `visited` set to list affected cards, skills, and rules.
3. **Evaluate orchestration readiness:** Check whether required capabilities have both `verified: "yes"` and `available_now: "yes"` plus explicit owner consent (`authorized: "yes"`). Whenever any required capability is `"no"` or `"unknown"`, stay in sequential single-thread collaboration (`enforcement_achieved = honor`) or stop and report `BLOCKED` if an explicitly required route is unavailable.
4. **Evaluate runtime action gates:** Require live `available_now == "yes"` and `authorized == "yes"` before mutating files. If `available_now == "yes"` and `authorized == "no"`, stop and ask the owner for approval. When live observation disagrees with a documented card or older verified note, act on live `available_now`, keep the historical record unchanged, and surface the drift with both anchors.
5. **Check skill invocation paths per host:** Read `.agents/skills/manifest.json` (`symbol: "harness_owned.<skill>"`) alongside `slash-command-invocation`, `dollar-skill-picker`, and `project-skill-discovery` in `assessments.yaml`, distinguishing on-request invocation from always-on behavior and marking unverified paths `"unknown"`.

## Plain-text Stage 2 Skills query procedures

Read `.agents/ontology/system/skills/*.yaml`, `.agents/ontology/system/harness/capabilities.yaml`, and any `.agents/ontology/workspace/` YAML files directly:

1. **Separate skill triggers from executable prerequisites:** Read a skill's descriptive `triggers` in `catalog.yaml`, then follow outgoing `requires` edges in `links.yaml` (and any `ws:` links) with a `visited` set to collect required skills and required `sys:harness:capability:*` entries. If any required capability has `available_now` equal to `"no"` or `"unknown"` in the current session, stop before running the skill, report the exact missing capability ID and anchor, and never silently substitute another skill or tool.
2. **Detect dependency cycles safely:** When following `requires` links across `system/` and `workspace/`, keep an active path stack and a `visited` set. Stop immediately on the second encounter of any active node, report the ordered cycle and its `evidence` anchors without duplicating entries, and repair the cycle before continuing.
3. **Surface skill conflicts and precedence:** Inspect `conflicts_with` links where both endpoints are active. Report both conflicting skill IDs, the link ID, its `evidence` anchors, its review label, and any local `AGENTS.md` precedence rule without hiding the conflict.
4. **Inspect skill retirement and replacements:** Check a skill's `review_status`, `replaced_by` pointer, and incoming `replaces` links. Never auto-substitute a retired skill unless a `replaces` link is explicitly `review_status: "approved"` with eligible `approval_evidence`.
5. **Audit workspace references after `update-carik`:** After updating the vault, confirm `.agents/ontology/workspace/` files remain untouched and inspect every `ws:` link pointing to a `sys:` skill with `review_status: "retired"` (or a missing `sys:` ID). Treat each hit as an advisory notice (`RETIRED_REFERENCE` or `UNRESOLVED_REFERENCE`) citing the `ws:` link, target ID, and `replaced_by` candidate if present so the owner decides whether to migrate it.

## Plain-text Stage 3 Governance query procedures

Read `.agents/ontology/system/governance/*.yaml`, `.agents/ontology/system/skills/catalog.yaml`, and any `.agents/ontology/workspace/` YAML files directly:

1. **Analyze impact and count active rules requiring a skill (`TC-X1`):** Scan `links` across `system/` and `workspace/` where `to == <target_id>` and `relation` is `requires` or `constrains`, keeping prose links (`cites`, `references`, `informs`, `documents`) excluded from dependency counts. Verify primary `evidence` anchors and eligible `approval_evidence` on every `approved` edge, downgrade broken or diverged edges to derived `unverified`, deduplicate verified `approved` edges by unique `from` ID, report `proposed` edges separately as `proposed/unreviewed`, and count `sys:governance:metric:active-rules-requiring-skill` over verified `approved` `requires` edges from `kind: rule` records.
2. **Inspect record evidence and surface broken or diverged anchors (`TC-X2`):** Verify every primary anchor and `approval_evidence` structural locator against live files on disk without mutating or deleting any file. Mark any record with a missing, ambiguous, out-of-scope, or owner-diverged (`OWNER_FILE_DIVERGED`) anchor or ineligible `approval_evidence` as derived `unverified` (not E3-eligible), listing each failing anchor's `path`, structural locator, status, and `source_file`.
3. **Evaluate decision supersession and co-equal conflicts (`TC-X3`):** Follow verified reciprocal supersession chains (`B.supersedes` includes `A`, `A.review_status == "superseded"`, `A.superseded_by == B`, `B` verified `approved`, using a `visited` set) so `B` is `active` and `A` stays preserved as historical `superseded`. When two `approved` decisions are linked by `conflicts_with` with no verified supersession chain between them, refuse to tie-break by date, report an unresolved conflict (`winner: null`, `hold_for_owner: true`), and present both records with their dates and primary anchors for the owner to decide.
