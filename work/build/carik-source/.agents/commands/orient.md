---
description: Run unified first-run vault setup via the orient skill (with direct SKILL.md fallback when no Skill tool exists): core files read, harness-aware 9-aspect fit, .agents/agent-identity.md, owner-persona, and enum-only Context logging.
---

# /orient

Invoke `orient` via the Skill tool when available; otherwise open `.agents/skills/orient/SKILL.md` directly and follow all 5 tasks under `## Procedure`.

Unified 5-task sequence (100% Python-free, zero agent-side skip):
1. **Core Governance Read:** Read the 10 core files in order (`SCOPE.md`, `README.md`, `WORKFLOW.md`, `AGENTS.md`, `.agents/{Memory,Context,Lessons,Incidents}.md`, `writing-style/prose-writing-style.md`, `raw-kb/SOURCES.md`) and verify all 9 governance points internally (40 public skills, 5-folder workflow).
2. **Host Detection & Environment Fit:** Open `.agents/skills/harness-aware/SKILL.md`, load one matching host card, run the read-only 9-aspect `fit` inspection, and request per-change owner approval before any write.
3. **Agent Identity Micro-Interview:** Configure optional `.agents/agent-identity.md` (default conversation language, agent name, optional tone/greeting; `<= 1024` bytes, non-secret) after explicit approval, or honor owner decline.
4. **Owner Persona Execution:** Open `.agents/skills/owner-persona/SKILL.md` directly and run its fail-closed flow with the verbatim privacy notice and owner opt-in/decline right.
5. **Log `Orientation completed` & Greeting:** Append one enum-only `Orientation completed` entry to `.agents/Context.md` (zero persona leakage) and greet the owner briefly in the configured conversation language.

$ARGUMENTS
