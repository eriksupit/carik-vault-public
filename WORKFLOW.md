---
title: Carik engineering workflow
date: 2026-11-17
updated: 2026-12-11
type: workflow
status: active
tags: [workflow, app-build]
---

# Carik engineering workflow

## Mandatory development sequence

1. Frame the problem, users, constraints, success criteria, and non-goals in `work/research/intake.md` (`research-pending`). Register supporting sources and present one recommendation before requesting Gate 1 approval. For each evidence-bearing artifact, determine what you need, browse within approved scope using `browsing` even if material was supplied, deduplicate and register new sources, extract atomic wikilink notes, then write with source IDs. Pure synthesis can yield no new source; record that outcome. Do not confuse research authorization with approval to promote.
2. Write the `docs/design/` draft per its README: context, goals/non-goals, one design recommendation and alternatives, trade-offs, risks, impact, and open questions. Resolve all open questions and obtain explicit owner approval (Gate 2) before planning. Use `grill-with-docs` and `architect` where relevant.
3. Write an isolated, revertible implementation plan in `work/implementation-plan/` and `docs/plans/`. Specify one goal and deterministic check per task, and one ultimate goal. Favor deep modules, clear interfaces, and local code. Obtain Gate 3 approval before execution.
4. Execute task by task in `work/build/` using the approved plan. Use build and test tools there; keep governance and continuity as open text. Approved code execution needs no per-file prose token. Keep commits isolated.
5. Run the planned checks and put current execution evidence in `work/verification/`. Reproduce failures, trace root causes, fix, and rerun.
6. Self-review in `work/review/` against the design, task goals, simplicity, and vault contracts. Resolve gaps and collect evidence that the implementation matches the design and all checks pass before reporting (Gate 4).
7. Report in `work/review/`: what changed, direct evidence, remaining risks, and one next step. Obtain owner approval to advance.
8. Record an independent human or agent test/review in `work/review/`. Do not ship unless owner approval after the report and independent review both pass (Gate 5).

At any verification or review failure, return to the earliest affected artifact and record reason, impact, and status. Owners alone promote draft to canon. Missing or contrary evidence blocks promotion; record contradictions and impact, and recommend retain, revise, or reject. Keep superseded history. Never silently change active decisions. In CLI multi-pane runs, phase transitions, `Goal Contract` approval, and `REC-n` updates are enforced by the out-of-sandbox Reference Monitor when the supervisor invokes the standalone CLI/library modules (automatic daemon-loop orchestration is not yet wired). The discipline applies across profiles; `work/WORKFLOW.md` maps domain stages without replacing it.

## Summary-First Approval

Before a semantic write, give purpose, material decisions, scope and exclusions, and every target path. Wait for explicit owner validation in the next turn without file mutation. Then write the complete artifact, read back each target, and report the result. A full preview is required only on owner request for named targets. Approval binds scope and intent, not exact wording or promotion.

A user instruction that already supplies all four fields and clearly authorizes the write needs no second ask. In CLI Reference Monitor runs, owner approval of a `Goal Contract` `write_envelope` satisfies Summary-First only when the rendered contract explicitly includes all four fields (purpose, material decisions, scope/exclusions, and all concrete target paths), while canon promotion and `protected_grant` edits remain separate owner gates. The same applies to exact supplied text, byte-identical intake, forced metadata, approved deterministic generation and implementation, closed-form operational records, and meaning-preserving migrations. Respect operational path exemptions only when declared in `.agents/policy.json`; an exemption is not new semantic authority. If approval is missing or actual intent, scope, target, or material claim drifts, stop dependent use, report the delta, and restore the verified permitted state or keep a clearly noncanonical draft pending a new decision. Never guess or promote silently.

## Writing and open formats

Use `writing-style/` and `.agents/Indonesian-Logic-Language.md` for prose outside academic papers. Audit with `scripts/prose_style_audit.py` when available and judge findings manually; otherwise read the checklist. Date and append new preferences to Preferensi Gaya (Akumulatif), add mechanical checklist items where appropriate, and record new Indonesian language findings. Profiles can ship `resource_files`. Put chronology in Context, handoffs, or Git, never changelogs inside core governance.

Agent-created Markdown notes need YAML frontmatter: nonempty `title`, `type`, `status`; `date` and `updated` in `YYYY-MM-DD`; nonempty `tags` list. Add optional links or properties only when meaningful. Never alter a user-provided source for frontmatter or prepend it to non-Markdown formats. Route uploaded Markdown to `raw-kb/user-provided/` and register it. Use Markdown, YAML, wikilinks, standard callouts, and open Canvas; no Dataview, Templater, custom plugin dependency, or Obsidian execution.

## Capabilities and skills

At setup or when a need arises, check existing local and global capabilities, then recommend the lightest fit: hook for formal tool-boundary facts, skill for a reusable procedure, subagent for separate context, plugin only for packaging. A blocking hook needs an observable formal trace; self-reports justify reminders, not gates. Keep implementations vault-local and runtime-neutral; flag genuinely shared capabilities for the user's global setup. Put runtime wiring in the runtime adapter and shared rules in open text. Creating capabilities needs case-specific approval and current scaffolding evidence. Task-local JIT skills follow the 3-stage lifecycle (`EPHEMERAL` in `.agents/sessions/runs/<run>/<brain>/scratch/skills/` with a separate monitor-launched `net:none` runner -> `CANDIDATE` with matched baseline, negative-trigger, and clean-room checks -> `PROMOTED` `<vault>-<skill>` via an owner-approved `R2` Brief and `sync-skills.py --check`).

Before publishing or updating, run `python3 scripts/sync-skills.py --check` when available; otherwise inspect `.agents/skills/manifest.json` against the active folders. Manifest ownership, immutable matching, separate declared live data, and retirement rules apply. No divergent same-name overrides; name a variant `<vault>-<skill>` or `<project>-<skill>`. Use only `.agents/skills/` and `.agents/commands/` as local stores. Preview `--publish-user`/`--update-vault PATH`; `--apply` authorizes mutation and `--apply-codex` separately authorizes global Codex configuration. Keep managed symlinks under the skill-store procedure; a same-source link is a no-op, another directory link is preserved, and a dangling link is replaced. Use `--wire-project` for obsolete managed adapters.

## Continuity

`.agents/Memory.md` indexes sourced, hard-to-recover durable facts under `.agents/memory/`. Facts add `fact_id`, `scope`, `stage`, `fact_key`, `effective`, `source`, `supersedes`, and `superseded_by` to normal frontmatter. Keep one active fact per scope/key and reciprocal supersession links. App memory is a mirror. Read the active index, headings and latest Context/Lessons entries, and only relevant fact bodies. At closure or handoff run `python3 scripts/governance_store.py rotate-anchors`, `refresh-memory`, then `check`; at bootstrap run `check` before using facts. Rotate each anchor above 64 KiB or 100 entries, retain the newest 30, and checksum-link `.agents/archive/` without using it as default bootstrap input. Without Python, follow `remember`, `session-log`, `handoff`, and `bootstrap` in text. A named store failure blocks affected facts, handoff, closure, and promotion pending repair.

## Raw KB Source Provenance

Classify by ingress, not rights. Put selected user paths, attachments, URLs, and direct drops in `raw-kb/user-provided/`. Copy only the named file, preserve originals, and retain original URLs. Put independently discovered sources in `raw-kb/agent-acquired/` with discovery or access records. Compare disk with `raw-kb/SOURCES.md` at intake; ignore OS metadata and empty placeholders. Mark missing rows unregistered and do not use those sources. Deduplicate on destination name and SHA-256; a same-name different-hash conflict requires owner authorization before renaming. Never alter a directly dropped source merely to normalize it.

Before evidentiary use register `source_id`, `local_path`, `provenance_class`, `provided_or_discovered_by`, `ingest_method`, `original_creator_or_publisher`, `original_url_or_attachment_record`, `date_added`, `file_format`, `rights_status`, `rights_or_access_note`, `derived_files`, `sha256`, and `registration_status`. Ingest methods: `local-copy`, `attachment`, `user-url`, `direct-drop`, `agent-research`. Rights: `user-declared`, `unknown`, `public`, `licensed`. User-declared is not legal verification; unknown stays `unknown`. If a GUI cannot compute a required checksum, state the gap and do not claim verification. Format conversions stay with the source class and link under `derived_files`; interpretations go under `work/` with source IDs. The reusable skeleton has only `.gitkeep` in the source folders and `SOURCES.md` equal to `SOURCES-TEMPLATE.md`.

## Isolated Git Commit and GitHub Push

Without `.git` the Git gates are dormant, including for cloud-synced folders. Do not commit or push at session end without a request. Before Git setup, commit, remote changes, or push, require vault root equals `git rev-parse --show-toplevel`. If authorized to publish an untracked vault, initialize only at its root after proving any parent does not already track its files. Stop for explicit migration authorization if it does. Never change a parent index or existing remote without permission.

Before first publication require an empty private GitHub repository created by the owner; ask only for its URL. Check the named `github.com` repo, metadata `PRIVATE`, and `git ls-remote --heads origin` emptiness. Stop before staging user sources if visibility is not verified private. Add `origin` only without a conflict. Never request, display, accept, store, or transmit credentials, including in chat, files, or remotes. Use local GitHub CLI browser login (`gh auth login -h github.com --web`), Git Credential Manager with OS storage, or SSH through the user's external agent-managed key.

Read scope, branch, `git status --short`, and relevant diff. List authorized paths and exclude unrelated or private work, keys, `.env*` except deliberate `.env.example`, and other projects. Run required checks, stage only explicit `git add -- <paths>`, then inspect `git diff --cached --name-status`, `git diff --cached --check`, and the complete staged diff. Verify isolation and rerun checks before committing. Verify local branch, commit, remote, identity, and authentication before push. Never force-push without authorization of that exact operation and impact. In Herdr CLI multi-pane runs, `R3` `git remote add` and `git push origin HEAD:<branch>` execute exclusively through monitor-launched sandboxed child processes (`git-children.sh`) after explicit owner approval; agent panes keep `.git/config`, `.git/hooks`, and `.git/info` denied. Push and set upstream only after the gates; compare `git ls-remote origin refs/heads/<branch>` with local `HEAD` before reporting success.

## Completion checks

Read back every changed artifact. Check metadata and source paths/checksums without altering user originals, verify Git gates if applicable, and report contradictions, open questions, and evidence/status gaps. Never claim a check passed if it was unavailable, not run, or insufficient to test the claim.
