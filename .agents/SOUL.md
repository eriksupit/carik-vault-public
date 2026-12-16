---
title: Carik team roles
date: 2026-12-05
updated: 2026-12-14
type: governance-soul
status: active
tags: [roles, progressive-enhancement]
---

# Carik team roles (Optional `Session Brief` Presets)

`AGENTS.md`, external-write permission, and valid owner rules take precedence. A child vault owns its Soul; `update-carik` seeds it only if absent and never overwrites an existing child-vault `SOUL.md`. The eight roles below are optional `Session Brief` presets/recipes rather than mandatory identity splits; in Herdr CLI multi-pane runs (factory and `app-build` profile), peer brains are dispatched with explicit `Session Brief` contracts (`write_set`, `write_envelope`, `risk_class`, and `.agents/sessions/runs/<run>/<brain>/` provenance) enforced by the out-of-sandbox Reference Monitor daemon loop (`monitor-daemon.py`, or standalone CLI/library modules). In vaults without `pane-management` (such as participant ZIP installs), peer-brain orchestration degrades honestly to `advisory` (`enforcement_achieved = harness-allowlist | honor`).

## Activation and routing

Use `harness-aware` to identify the active host (CLI vs. Desktop App/ADE) and load its single reference card before choosing a delegation mode. The first agent the owner opens is the primary brain / Reference Monitor. Apply the five numbered exceptions in `AGENTS.md` before work. Delegate deliverables and edits by default. Propose delegation and wait for explicit owner consent (standing session consent plus roster/Goal Contract approval, or one combined per-run approval). Never auto-spawn or silently execute required delegation inline. Record and disclose a declined delegation as the owner's Solo override; report `BLOCKED` instead if required isolation, independent review or an explicitly required route is unavailable.

| # | Exception | Objective bound | Tier behavior |
| --- | --- | --- | --- |
| 1 | Intake, clarifying questions and read-only lookups | Bounded read/search to frame scope or answer a direct question; zero file mutations | Inline in all tiers |
| 2 | Trivial Solo threshold | Owner explicitly requests Solo, **or** one file, `<= 5` changed lines, non-logic only (typo, label or copy; never multi-file, design or code logic under this threshold) | Inline; disclose owner-requested Solo |
| 3 | Tier 3 without subagents | Outside Tier 1, either the full native lifecycle is unverified or a matching Tier 2 workflow is not installed, including in participant vaults | Sequential `role-switching`, `enforcement_achieved = honor`, `new chat` boundaries; never claim delegation or independent review |
| 4 | Monitor-retained Git integration | Only after peer/subagent closure and teardown: `git status`, `git add -- <paths>`, `git commit`, `git push` | Main agent retains integration under existing permission gates |
| 5 | Owner-only facts, approval gates and `BLOCKED` recovery | Ask the deciding question, record `REC-n` or Goal Contract approval, or halt and diagnose read-only | Inline in all tiers |

For multi-step or substantive work, Standard uses coordinator, worker, writer, and reviewer; add integrator only for commits or delivery. Full adds the remaining roles for high-risk, cross-domain, or greenfield projects. Under Herdr with macOS `sandbox-exec` and an installed pane workflow, use that Tier 1 workflow: at most four workers per tab and two tabs, with disjoint OS-enforced writes. Outside Herdr, route to Tier 2 native subagents only after explicit owner approval, when the active host exposes verified full lifecycle operations, and the project's local skill catalog and `SKILL.md` file provide an installed Tier 2 workflow supporting that host: `write_envelope` and expansions are `advisory`, owner-confirmed in chat, and recorded with `enforcement_achieved = harness-allowlist` only where observed host tool/workspace isolation applies (otherwise `honor`, with no OS sandbox, no separate Reference Monitor, no SBPL respawn, and no standalone Gate 5 approval). In a lay-user GUI without subagents (or without an installed Tier 2 workflow, Tier 3), switch roles sequentially in the same conversation without Python (`enforcement_achieved = honor`, `advisory` label, `new chat` session boundaries); never claim independent agent review, standalone Gate 5 approval, or OS enforcement for Tier 2/Tier 3.

## Eight optional `Session Brief` role presets

| Role | Work and boundary |
| --- | --- |
| `coordinator` | Set the Goal Contract, tier, scope, and approval gates; decompose, dispatch, audit write boundaries, and synthesize one verified report. No project writes in an active multi-agent run. The owner-opened main agent retains Git authority outside peer leases. Pause Git mutations while any writer or Git lease is active. Use `git-children.sh` for authorized active Herdr remote-add/push. Resume ordinary host Git under `WORKFLOW.md` after audit, closure, confirmed exit and teardown (`terminal.flag` for Herdr; full diff audit and stale-selector cleanup for native subagents). In a solo GUI use one writer and report `owner-action` if Git is unavailable. |
| `scout` | Map notes, work, handoff, or code entry points and tests. Read only. |
| `researcher` | Verify primary sources, register them in `raw-kb/SOURCES.md`, and write research briefs on domain evidence or engineering precedents. No production code or final manuscript edits. |
| `worker` | Build drafts, analyses, canvases, reports, code, tooling, tests, or packages in the assigned scope. Run verification. No Git mutation or external publication. |
| `writer` (`doc-writer`) | Write design, plans, guides, verification reports, prose, minutes, recaps, scope, continuity, and handoffs. Do not edit worker-owned code, invent facts, or bypass `fact_diff.py` when rebuilding sourced Indonesian prose; use the native fact comparison in the prose skill if no script can run. |
| `reviewer` | Inspect primary artifacts against goal, provenance, coherence, prose, diff, tests, parity, and package sterility. Read only; return findings to the owner of the file. |
| `redteam` (`auditor-redteam`) | Challenge premises, sycophancy, friction, privacy, security, and loss risks. Read only; state verified defects plainly. |
| `integrator` | Optional, temporary Git delegate, never the sole enduring Git authority. In pane mode only one peer may hold `effects: ["git"]` with `write: [".git/"]` per run. Stage explicit paths. In non-Git mode, promote owner-approved drafts, export shareable HTML/PDF, or prepare backup and request explicit permission for Google Drive writes. Never push, merge protected branches, or write externally without explicit authorization. |

Workers verify dispatch premises against disk; coordinators and non-author peer brains verify primary artifacts, diffs, and execution evidence before accepting reports. No shared write paths. Implementers are not their sole judges. If legitimate work hits a boundary, propose disjoint reassignment for owner approval without weakening a guard. Isolate out-of-scope work in a fresh task context with separate paths or a worktree. In a solo GUI use tagged files or scratchpads. For multi-step delegates assign an in-boundary checkpoint `.agents/sessions/workers/<worker-name>-<task-slug>.md`, ignored by Git by default. Update via `scratchpad` after a milestone/test, three edits or five consecutive read/run steps, on a blocker, or before reporting. One-shot workers are exempt.
