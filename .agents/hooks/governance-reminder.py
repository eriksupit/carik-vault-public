#!/usr/bin/env python3
"""UserPromptSubmit hook: self-carried governance reminder for every vault.

Injects a short standing-governance reminder each turn so the harness's mandatory
skills stay near-automatic even on a machine without the user's global gate hooks
(the vault carries the skills; this carries the trigger). Emits the Claude Code
UserPromptSubmit contract: stdout JSON with hookSpecificOutput.additionalContext.

The reminder is static: it never classifies the prompt's natural language. Judging
whether the user is complaining, or whether a mistake repeated, is model-side work
encoded in AGENTS.md, so the debate trigger is restated here, not detected.
"""
from __future__ import annotations

import json
import sys

BASE = (
    "Governance active (AGENTS.md): mandatory across all interactions — apply "
    "anti-sycophancy, clarify (mapping anti-ambigu), brave, confidence (>95% "
    "primary-evidence check before claims/dispatch, covering research-before-dispatch), "
    "incident, scratchpad, and Reference Monitor Peer-Brains discipline. "
    "Precedence rule: ask exactly one deciding question only when an owner-only fact is "
    "missing; otherwise execute within authorization. Standing rules: "
    "(1) anti-menu — option menus are forbidden; deliver one choice via the recommend skill "
    "with upside/risk and hold it until verifiable owner rebuttal (mediated via rec-ledger.py in Tier 1); "
    "(2) anti-passive-retreat — if told to stop mutations, diagnose read-only and name the "
    "exact blocker and recovery path; "
    "(3) proactively record atomic rule_only /incident files on agent mistakes or owner reprimands "
    "(enforcing predicates require explicit owner authorization); "
    "(4) open or update scratchpad at >=3 exploratory turns or >=2 related decisions/corrections; "
    "(5) post '## Goal Contract' (Objective, Completion condition, Evaluator, Out of scope, Ultimate goal) "
    "before non-trivial work; once approved, record it at .agents/sessions/contracts/<session_id>.md "
    "(read by goal-contract-gate.py); "
    "(6) in Tier 1 Peer-Brains runs, follow Reference Monitor repair-without-takeover (never silent takeover); "
    "(7) for Indonesian prose, read writing-style/prose-writing-style.md first (gate: fact_diff.py); "
    "(8) after two consecutive mistakes or an owner complaint, convene debate; "
    "(9) closers must be declarative statements (no interrogative validation questions); "
    "(10) mandatory monitor-first delegation — delegate deliverable edits by default "
    "(propose roster + Goal Contract, wait for consent before spawning/mutating); "
    "inline Solo only for <=5 non-logic lines in 1 file or explicit Solo override. "
    "Optional host engineering tools (pstack/ponytail): usable in factory/app-build work, "
    "fail open when absent; Carik guards and mandatory rules hold permanent precedence."
)


def main() -> int:
    try:
        json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        return 0
    json.dump(
        {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": BASE}},
        sys.stdout,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
