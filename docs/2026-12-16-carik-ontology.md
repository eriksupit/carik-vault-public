---
title: Carik Ontology and Optional SQLite Retrieval
date: 2026-12-16
updated: 2026-12-16
type: design
status: draft
tags: [carik, ontology, harness, retrieval, sqlite]
---

# Carik Ontology and Optional SQLite Retrieval

## Context and problem

What changes when someone moves a Carik workspace from a command-line interface (CLI) to a desktop app? A search for “hooks” might return a vendor announcement, a successful test on another platform, and a rule that requires hooks. None proves that a hook will run in the current session.

This proposal separates three questions: what a capability means, where to find the evidence, and whether the agent may use it now. It adapts the concepts, relationships, lineage, and human review described in [NVIDIA Auto Ontology](https://github.com/NVIDIA/auto-ontology) to human-readable files. NVIDIA's structured-data examples do not establish compatibility with Markdown vaults.

## Goals and non-goals

Start with desktop and CLI compatibility. Make each claim traceable to a source section, distinguish missing evidence from a negative result, and keep the workspace usable with a text editor alone. Allow an optional local index to find passages without requiring ontology annotations.

This proposal does not install NVIDIA software, require a database, change permissions, or certify any application. It does not replace mandatory instructions with search results.

## Proposed design

### Shared vocabulary

Use Markdown and YAML as the authoritative record. Give each concept a stable identifier, type, definition, and optional aliases. A directed relationship names its subject, predicate, object, source location, and review status. Record the evidence for the relationship itself. A link between two documents does not establish a dependency.

```mermaid
graph TD
    A[Carik Core Ontology] --> C[Harness Ontology]
    A --> S[Skills Ontology]
    A --> B[Governance Ontology]
    A --> M[Memory Ontology]
    A --> D[Project Ontology]
    A --> R[Research Ontology]
    A --> O[Owner Ontology]
    A --> K[Domain Knowledge Ontology]
    C --> F[Harness Awareness]
    F --> G[Harness Fit]
    G --> H[Adapted Execution]
```

The domains share identifiers and evidence rules, not a mandatory vocabulary for every project. For example, a governance rule can `require` a skill, a decision can `supersede` another decision, and a research claim can be `supported_by` evidence. Preserve conflicting claims until a source resolves them. Keep superseded records available for historical questions. When following links, visit each identifier once to avoid cycles.

### Eight domains and rollout order

Start with host compatibility, then identify which skills can actually run. Evaluate each domain against questions with known answers and source citations before expanding. A workspace need not use every domain.

| Stage | Domain | Scope | Example question |
|---|---|---|---|
| 1 | Harness | Hosts, interfaces, versions, operations and test evidence | Which operations survive a move from CLI to desktop? |
| 2 | Skills | Triggers, inputs, outputs, prerequisites, conflicts and replacements | Which skill needs an unavailable operation? |
| 3 | Governance | Rules, authority, approvals, decisions and incidents | Who can approve this action, and under which rule? |
| 4 | Memory | Facts, events, corrections, lessons and validity | Which fact superseded an earlier one? |
| 5 | Project | Goals, scope, tasks, dependencies, handoffs, artifacts and verification | What work awaits a decision? |
| 6 | Research | Sources, claims, supporting and conflicting evidence | Which claims remain untested? |
| 7 | Owner | Explicit preferences, writing style and delegation boundaries | Does this preference apply here, and is permission still required? |
| 8 | Domain Knowledge | Field-specific concepts and relationships | Which scenes feature a given character? |

### Ownership and updates

**Carik System Knowledge** covers release-managed host cards, built-in skills and default governance rules. **User Workspace Knowledge** covers the other five domains plus local test evidence, custom skills and local policies. Domain labels describe subject matter, not update rights.

Preview and back up changes before updating release-owned files for the matching profile. Preserve local content. Report identifier collisions and broken references instead of overwriting custom records or silently changing dependencies. Rebuild affected index entries from source after updates.

Keep Owner records private to their originating workspace. Record only permitted information. Do not distribute or inherit it in another workspace. Exclude it from indexing unless explicitly authorized. A preference is not permission to act, and a link does not grant access to its target.

### Cross-domain reasoning

```mermaid
graph LR
    P[Project] -->|requires| S[Skills]
    S -->|requires| H[Harness]
    G[Governance] -->|constrains| S
    M[Memory] -->|records| P
    R[Research] -->|supports or disputes| D[Domain Knowledge]
    P -->|uses| D
    O[Owner] -->|sets preferences for| P
```

A project task can match a skill's trigger even when the host lacks a required operation. Report missing capabilities separately from missing approvals. In the Skills pilot, test a runnable dependency chain, a cycle, conflicting skills, and an unapproved replacement. Cite each dependency and stop the affected route rather than silently substituting another skill.

### First domain: host compatibility

A harness is the application or interface in which an agent runs. Scope each capability claim to a vendor, application, interface, version, platform, and operation. Record any enclosing host that changes the available tools. If the version is unknown, limit the conclusion to the observed session.

```mermaid
graph TD
    A[Vendor] -->|publishes| B[Application]
    B -->|offers| C[Interface]
    B -->|releases| D[Version]
    D -->|supports| E[Capability]
    D -->|has| F[Limitation]
    E -->|required by| G[Carik Skill]
    G -->|supports| H[Execution Mode]
    I[Official Documentation] -->|documents| E
    J[Live Test] -->|verifies| E
    K[Active Session] -->|exposes| E
```

Each arrow is a claim to verify. Use `yes`, `no`, or `unknown` independently for each assessment. Missing evidence means `unknown`.

| Assessment | Evidence required | Scope |
|---|---|---|
| `documented` | Vendor source and review date | Named interface and versions |
| `observed` | Record of the operation appearing | Observed environment |
| `verified` | Steps, expected result, actual result | Tested operation and configuration |
| `available_now` | Current tools and observed behavior | Current session only |
| `authorized` | Applicable rules and user permission | Specific action and resources |

For example, a previous test may have verified cancellation of a subagent. If the current session exposes only creation, that test remains valid for its original environment. It cannot justify a workflow that requires cancellation. Check follow-up messages, waiting or notifications, inspection, and cancellation separately. If a required mode is unavailable, report the limitation rather than silently switching modes.

At startup, consult only the reference card for the detected host. Compare other hosts on request, citing evidence for each interface. Use compatibility findings to suggest local adjustments, never as permission to apply them. Distinguish a rule described in text from a safeguard enforced by a running hook.

### Optional passage index

Read mandatory instructions directly. For a question, resolve known terms and relationships if available, then search the permitted files or a current local index. Open the matching source sections before answering. Write approved changes only to the source files. The index never writes back.

| Proposed table | Contents |
|---|---|
| `meta` | Workspace identity, schema and parser versions, fingerprint of permitted sources |
| `documents` | Unique relative path, ID, content hash, optional type, status and date |
| `passages` | ID, document ID, section anchor and ordinal, unique within each document by ordinal |
| `passage_fts` | [SQLite FTS5](https://www.sqlite.org/fts5.html) virtual table with heading and body; row ID equals passage ID |

Use `MATCH` for lexical search and `bm25()` for ranking. Break ties by path and passage order. Rank indicates relevance, not authority. For impact analysis, inspect all applicable sources rather than treating the first few results as complete.

Keep the index private to the workspace and user, outside shared folders, version control, and distribution archives. Before use, compare the permitted paths, content hashes, workspace identity, and versions. Timestamps alone can miss edits. If permissions narrow, stop serving the old index and remove disallowed copies.

Use a single writer. Replace changed passages and their search rows in one transaction. Handle a rename as removal plus insertion. Recheck the source snapshot before publishing results. When rebuilding, create a separate database, check integrity, passage correspondence and source hashes, then replace the old index atomically. If the source changes mid-build, the index is stale or corrupt, or FTS5 is unavailable, read the files directly. Never restore source files from the index.

Keep the four passage tables sufficient for unannotated documents. If cross-domain queries justify additional indexing, derive `entities` (scoped ID, domain, source passage) and `relationships` (source ID, predicate, target ID, evidence passage). Represent claims, decisions and capabilities as entities and dependencies as relationships before adding specialized tables. Scope IDs by system or workspace origin. Apply access limits before traversal, ranking, counts or snippets so even a title or result count cannot disclose a restricted record.

## Alternatives and trade-offs

Plain text search alone is simpler but cannot distinguish a requirement from a mention without interpreting the surrounding text each time. Making SQLite authoritative would require database tools for ordinary editing. An optional derived index preserves portability at the cost of duplicate sensitive text, synchronization work, and time spent checking freshness. Removing it must not lose knowledge or change permissions.

## Impact and evaluation

Test the same questions against the same source content in four configurations: text alone, text with ontology, indexed text without annotations, and both together. Keep the model, mandatory instructions, and context limits constant. Prepare expected answers and citations before testing.

| Case | Expected result |
|---|---|
| Switch between CLI and desktop interfaces | Identify supported, unavailable, and unknown operations with evidence for each interface. |
| A vendor announces hook support | Identify affected skills, rules, tests, and onboarding material without treating the announcement as a passing test. |
| A tool is available but permission is missing | Explain the proposed adjustment without changing configuration. |
| Two decisions conflict or a source disappears | Cite the conflict or missing evidence rather than inventing a resolution. |
| Edit without changing timestamps, rename, delete, or revoke access | Return only current, permitted passages. |
| Interrupt a rebuild or remove FTS5 | Preserve text access and recover equivalent results after rebuilding from source. |
| Two workspaces share a local ID, or permission to index Owner records is withdrawn | Keep results isolated and omit restricted records from counts, links and snippets. |
| Update a built-in skill alongside a custom skill | Preserve local content and flag affected dependencies for review. |

Measure correct answers, required citations found and missed, unsupported claims, tool calls, input tokens, and elapsed search time including freshness checks. Report index construction separately. If token counts are unavailable, say so. Reject savings that depend on skipping required evidence or access checks.

## Open questions

Before implementation, settle where annotations live, how identifiers survive moves, what constitutes review evidence, which paths each host may index, and where it can keep a private cache. Set acceptance thresholds before comparing retrieval methods. Test the compatibility vocabulary without SQLite and the index without annotations before combining them.

## Update History

- 2026-12-16: Approved for publication as a design draft. Implementation remains subject to separate review and approval.
