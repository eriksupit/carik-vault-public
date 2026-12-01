---
name: to-prd
description: >-
  Synthesize the current conversation context and codebase understanding into a durable Markdown PRD saved to work/research/ following File-Over-App. Use when the owner says "buat PRD", "jadikan PRD", "susun PRD", or "tulis dokumen PRD".
---

# to-prd

## Purpose

Synthesize current conversation context, design interview outcomes, and codebase understanding into one open plain-text Markdown Product Requirements Document (PRD) at `work/research/YYYY-MM-DD--<topic>-prd.md`. Strictly obeys *File-Over-App* with zero dependency on external issue trackers or third-party CLI installs.

## Procedure

1. **Ground in project files without re-interviewing.** Read relevant repository files, domain glossaries, scratchpads, and ADRs so the PRD uses accurate canonical terminology. If critical ambiguities remain unresolved, run `grill-with-docs` first.
2. **Identify behavioral testing seams.** Name the highest-level interface seam where feature behavior will be tested (preferring existing seams). Present the proposed seam alongside a Summary-First preview before writing the PRD.
3. **Write the PRD at `work/research/YYYY-MM-DD--<topic-slug>-prd.md`** after Summary-First approval, using standard YAML frontmatter (`title`, `date`, `updated`, `type: prd`, `status: draft`, `tags`) and seven mandatory sections:
   - `## Problem Statement` — the real problem from the user's perspective.
   - `## Solution` — the proposed solution from the user's perspective.
   - `## User Stories` — comprehensive numbered stories (`As a <role>, I want <capability>, so that <benefit>`).
   - `## Implementation Decisions` — modules created/modified, interface contracts, architectural decisions, schemas, and key interactions without fragile line-level paths or long code dumps (except concise verified schemas/types).
   - `## Testing Decisions` — externally observable behaviors to test, target modules, and reference test patterns.
   - `## Out of Scope` — explicit exclusions.
   - `## Further Notes` — additional context plus links to registered architectural precedent sources in `raw-kb/SOURCES.md`.
4. **Read back the PRD** to verify zero fabricated facts and full completion of all seven sections.

## Rules & Boundaries

- Never publish PRDs to external issue trackers or require third-party install commands; the primary artifact is always an open plain-text file under `work/research/`.
- Never overwrite an older PRD for a different topic; append a numeric suffix if the filename is taken.
- Writing requires Summary-First owner approval and must contain zero secrets or credentials.
- Runs 100% Python-free with zero dependency on global directories or Obsidian as a runtime.

## Output & Verification

1. `work/research/YYYY-MM-DD--<topic-slug>-prd.md` exists with valid YAML frontmatter and all seven required sections complete.
2. Readback confirms canonical glossary alignment, verified decisions only, and zero external issue-tracker dependencies.
3. Report the PRD path and concise scope summary declaratively in the owner's active language.
