---
title: Carik Vault 5-Folder Spatial Workflow
date: 2026-11-23
updated: 2026-12-02
type: workflow
status: active
tags:
  - workflow
  - carik-vault
  - spatial
---

# Carik Vault 5-Folder Spatial Workflow

Carik Vault tracks every piece of work visually through **5 sequential folders** under `work/`. You always know a document's status by the folder it lives in, with no external project-management app required.

## 1. Five Spatial Folders Under `work/`

| Order | Folder | Role | When a File Advances |
|---|---|---|---|
| **1** | `work/inbox/` | Initial intake drawer: raw ideas, quick notes, incoming requests, or unsorted tasks. | Once goals and boundaries are clear enough to frame. |
| **2** | `work/concept/` | Framing desk: concept outlines, document structures, work plans, or design briefs. | Once the owner approves the direction and structure. |
| **3** | `work/drafts/` | Drafting table: active manuscripts, reports, analyses, or documents under revision. | Once content is verified against sources and approved by the owner. |
| **4** | `work/canon/` | Final shelf: owner-approved versions ready to share, print, or cite permanently. | When a newer version supersedes it (move the older version to `archive/`). |
| **5** | `work/archive/` | History rack: superseded versions and `.zip` backup snapshots (`backup-drive`). | Kept intact as historical trail; never delete without owner approval. |

## 2. Raw Source Rules (`raw-kb/`)

- Place original reference files (PDFs, transcripts, third-party documents) in `raw-kb/user-provided/` or agent-discovered research sources in `raw-kb/agent-acquired/`. The agent maintains `raw-kb/SOURCES.md` automatically; lay users simply drop files or share URLs in chat without editing `raw-kb/SOURCES.md` manually.
- For PDF files in `raw-kb/`, the agent converts them to Markdown derivatives via `pdf-read` (or `pdf-ocr` for scanned PDFs) before citing their contents.

## 3. Writing & Approval Rules

1. **Define the goal before major work:** for multi-step tasks, use `define-goal` so completion criteria and out-of-scope boundaries are explicit up front.
2. **Summary-first before important writes:** before writing to `work/concept/`, `work/drafts/`, or `work/canon/`, the agent presents a concise summary of purpose, key points, and target path.
3. **Note frontmatter contract (maintained automatically by the agent):** every new Markdown note begins with 6 standard YAML properties (`title`, `date`, `updated`, `type`, `status`, `tags`) using `YYYY-MM-DD` dates. The agent creates and maintains YAML frontmatter automatically; lay users may write plain notes freely.
4. **Preserve superseded versions:** when a new revision replaces a final file in `work/canon/`, move the older version to `work/archive/` instead of deleting it.

## 4. Cross-Session Continuity

- Durable facts are saved to `.agents/memory/<fact>.md` and indexed in `.agents/Memory.md` via `remember`.
- Session milestones and current position are appended to `.agents/Context.md`, and process corrections/lessons to `.agents/Lessons.md`, via `session-log`.
- When closing a session that will continue later, create a paired handoff in `handoff/` via `handoff`, and resume in the next session via `bootstrap`.
