#!/usr/bin/env python3
"""Unified Goal Contract & Session Brief schema, write_envelope validation, and risk derivation (M1 Task 2.0)."""
from __future__ import annotations

import argparse
import fnmatch
import json
import pathlib
import sys
import unicodedata
from typing import Any

RISK_ORDER = {"R0": 0, "R1": 1, "R2": 2, "R3": 3}
VALID_EVALUATOR_KINDS = {"script", "non-author-brain", "owner"}
VALID_ENFORCEMENT_TIERS = {"tier1-sandbox", "tier2-hooks", "tier3-advisory"}
VALID_EFFECTS = {"none", "scratch", "durable", "git", "network", "external"}
VALID_VERDICTS = {"PASS", "FAIL", "UNDETERMINED"}

# Canonical fixed protected list (Design R8 L58, L130, L153), stored casefolded for APFS safety
PROTECTED_EXACT = frozenset(
    p.casefold()
    for p in (
        ".git",
        ".agents/hooks.json",
        ".agents/policy.json",
        ".agents/allow-external",
        ".agents/derived-vaults.json",
        ".agents/SOUL.md",
        ".agents/skills/manifest.json",
        "CARIK-CHARTER.md",
        "CREATIVE-LAW.md",
        "AGENTS.md",
        "SCOPE.md",
        "WORKFLOW.md",
    )
)

PROTECTED_PREFIXES = tuple(
    p.casefold()
    for p in (
        ".git/",
        ".agents/skills/",
        ".agents/hooks/",
        ".agents/incidents/",
        ".agents/memory/",
        ".agents/sessions/runs/",
        ".agents/sessions/pane-runs/",
        "scripts/",
        "profiles/",
        "work/build/carik-source/",
        ".claude/",
        ".codex/",
        ".pi/",
        ".omp/",
    )
)


def normalize_rel_path(path: str) -> str:
    p = unicodedata.normalize("NFC", path).strip().replace("\\", "/")
    while p.startswith("./"):
        p = p[2:]
    p = p.rstrip("/")
    return p


def _fold(path: str) -> str:
    return normalize_rel_path(path).casefold()


def is_safe_rel_path(path: str) -> bool:
    if not isinstance(path, str):
        return False
    for ch in path:
        cp = ord(ch)
        if cp < 0x20 or (0x7F <= cp <= 0x9F):
            return False
    p = normalize_rel_path(path)
    if not p or p in {".", ".."} or p.startswith("/"):
        return False
    parts = p.split("/")
    return ".." not in parts and "" not in parts


def is_own_run_dir(path: str, run_id: str, brain: str) -> bool:
    if not run_id or not brain:
        return False
    p = _fold(path)
    own_prefix = _fold(f".agents/sessions/runs/{run_id}/{brain}")
    return p == own_prefix or p.startswith(own_prefix + "/")


def is_protected_path(path: str, *, run_id: str = "", brain: str = "") -> bool:
    """Return True if path hits the fixed protected list (case-insensitive APFS safe, carving out own run dir)."""
    if not is_safe_rel_path(path):
        return True
    p = _fold(path)
    if not p:
        return True
    if is_own_run_dir(p, run_id, brain):
        return False
    if p in PROTECTED_EXACT:
        return True
    base = p.rsplit("/", 1)[-1]
    if base == ".env" or base.startswith(".env.") or base == ".envrc":
        return True
    for pref in PROTECTED_PREFIXES:
        bare = pref.rstrip("/")
        if p == bare or p.startswith(pref):
            return True
    return False


def _glob_hits_or_ancestors_protected(glob_pat: str) -> str | None:
    """Reject root-level **, protected paths, or any ancestor of a protected path (case-insensitive)."""
    if not isinstance(glob_pat, str) or any(ord(c) < 0x20 or 0x7F <= ord(c) <= 0x9F for c in glob_pat):
        return f"control characters rejected in write_envelope: {glob_pat!r}"
    p = _fold(glob_pat)
    if not p or p in {"*", "**", "*/**", "./**"} or p.startswith("/"):
        return f"root-level or empty glob rejected: {glob_pat!r}"
    if ".." in p.split("/"):
        return f"parent traversal rejected: {glob_pat!r}"

    static = p
    for suffix in ("/**", "/*"):
        if static.endswith(suffix):
            static = static[: -len(suffix)]
    if not static or "*" in static.split("/")[0]:
        return f"root-level wildcard rejected: {glob_pat!r}"

    if is_protected_path(static):
        return f"protected path rejected in write_envelope: {glob_pat!r}"

    all_protected = list(PROTECTED_EXACT) + [x.rstrip("/") for x in PROTECTED_PREFIXES]
    for prot in all_protected:
        if prot == static or prot.startswith(static + "/"):
            return f"ancestor of protected path {prot!r} rejected in write_envelope: {glob_pat!r}"
        if fnmatch.fnmatch(prot, p):
            return f"glob matches protected path {prot!r}: {glob_pat!r}"
    return None


def validate_write_envelope(envelope: list[str]) -> list[str]:
    errors: list[str] = []
    if not isinstance(envelope, list):
        return ["write_envelope must be a list of relative path globs"]
    for item in envelope:
        if not isinstance(item, str) or not item.strip():
            errors.append(f"invalid write_envelope entry: {item!r}")
            continue
        err = _glob_hits_or_ancestors_protected(item)
        if err:
            errors.append(err)
    return errors


def path_in_envelope(path: str, envelope: list[str]) -> bool:
    if not is_safe_rel_path(path):
        return False
    p = _fold(path)
    for pat in envelope:
        np = _fold(pat)
        if np.endswith("/**"):
            base = np[:-3]
            if p == base or p.startswith(base + "/"):
                return True
        elif fnmatch.fnmatch(p, np):
            return True
    return False


def derive_risk_class(
    write_set: list[str],
    effects: list[str],
    *,
    run_id: str = "",
    brain: str = "",
) -> str:
    """Monitor-derived risk class (ignores any brain-declared value)."""
    eff_set = {e.strip().lower() for e in effects if isinstance(e, str) and e.strip()}
    if eff_set & {"git", "network", "external"}:
        return "R3"

    effective_writes = [
        _fold(w)
        for w in write_set
        if isinstance(w, str) and w.strip() and not is_own_run_dir(w, run_id, brain)
    ]
    for w in effective_writes:
        if w == ".git" or w.startswith(".git/"):
            return "R3"

    if effective_writes or "durable" in eff_set:
        if all(w.startswith("work/scratch/") or w == "work/scratch" for w in effective_writes) and "durable" not in eff_set:
            return "R1"
        return "R2"

    if "scratch" in eff_set:
        return "R1"
    return "R0"


def validate_goal_contract(contract: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    for key in ("objective", "completion_condition", "out_of_scope", "ultimate_goal"):
        val = contract.get(key)
        if not isinstance(val, str) or not val.strip():
            errors.append(f"Goal Contract missing non-empty {key!r}")

    ev = contract.get("evaluator")
    if not isinstance(ev, dict):
        errors.append("Goal Contract missing evaluator dict")
    else:
        if ev.get("kind") not in VALID_EVALUATOR_KINDS:
            errors.append(f"evaluator.kind must be one of {sorted(VALID_EVALUATOR_KINDS)}")
        if not isinstance(ev.get("check"), str) or not ev["check"].strip():
            errors.append("evaluator.check must be a non-empty string")

    errors.extend(validate_write_envelope(contract.get("write_envelope", [])))

    max_exp = contract.get("max_expansions")
    if not isinstance(max_exp, int) or isinstance(max_exp, bool) or max_exp < 0:
        errors.append("max_expansions must be a non-negative integer")

    max_risk = contract.get("max_risk_class", "R2")
    if max_risk not in RISK_ORDER:
        errors.append(f"max_risk_class must be one of {sorted(RISK_ORDER)}")

    budget = contract.get("budget")
    if not isinstance(budget, dict):
        errors.append("budget must be a dict with max_rounds and max_wall_seconds")
    else:
        for bk in ("max_rounds", "max_wall_seconds"):
            bv = budget.get(bk)
            if not isinstance(bv, int) or isinstance(bv, bool) or bv <= 0:
                errors.append(f"budget.{bk} must be a positive integer")

    tier = contract.get("enforcement_achieved", "tier1-sandbox")
    if tier not in VALID_ENFORCEMENT_TIERS:
        errors.append(f"enforcement_achieved must be one of {sorted(VALID_ENFORCEMENT_TIERS)}")

    return errors


def build_session_brief(
    *,
    run_id: str,
    brain: str,
    contract: dict[str, Any],
    write_set: list[str],
    effects: list[str] | None = None,
    advisory_inputs: list[str] | None = None,
    declared_risk_class: str | None = None,
) -> dict[str, Any]:
    """Build a normalized Session Brief whose risk_class is strictly monitor-derived."""
    del declared_risk_class
    eff = list(effects or [])
    adv = list(advisory_inputs or [])
    derived = derive_risk_class(write_set, eff, run_id=run_id, brain=brain)
    return {
        "run_id": run_id,
        "brain": brain,
        "objective": contract["objective"],
        "done_when": contract["completion_condition"],
        "evaluator": contract["evaluator"],
        "out_of_scope": contract["out_of_scope"],
        "ultimate_goal": contract["ultimate_goal"],
        "write_envelope": list(contract.get("write_envelope", [])),
        "max_expansions": int(contract.get("max_expansions", 0)),
        "write_set": [normalize_rel_path(w) for w in write_set],
        "advisory_inputs": adv,
        "effects": eff,
        "budget": dict(contract["budget"]),
        "enforcement_achieved": contract.get("enforcement_achieved", "tier1-sandbox"),
        "risk_class": derived,
    }


def validate_roster_extensions(roster: dict[str, Any]) -> list[str]:
    """Validate optional M1 Session Brief / Goal Contract extensions on roster.json."""
    errors: list[str] = []
    if "write_envelope" in roster:
        errors.extend(validate_write_envelope(roster["write_envelope"]))
    if "max_expansions" in roster:
        me = roster["max_expansions"]
        if not isinstance(me, int) or isinstance(me, bool) or me < 0:
            errors.append("roster.max_expansions must be a non-negative integer")
    if "enforcement_achieved" in roster:
        if roster["enforcement_achieved"] not in VALID_ENFORCEMENT_TIERS:
            errors.append(f"roster.enforcement_achieved invalid: {roster['enforcement_achieved']!r}")
    if "budget" in roster:
        b = roster["budget"]
        if not isinstance(b, dict):
            errors.append("roster.budget must be an object")
        else:
            for bk in ("max_rounds", "max_wall_seconds"):
                if bk in b and (not isinstance(b[bk], int) or isinstance(b[bk], bool) or b[bk] <= 0):
                    errors.append(f"roster.budget.{bk} must be a positive integer")
    for agent in roster.get("agents", []):
        role = agent.get("role", "<unknown>")
        if "effects" in agent:
            effs = agent["effects"]
            if not isinstance(effs, list) or not all(isinstance(x, str) and x in VALID_EFFECTS for x in effs):
                errors.append(f"agent {role}: effects must be subset of {sorted(VALID_EFFECTS)}")
        if "evaluator" in agent:
            ev = agent["evaluator"]
            if not isinstance(ev, dict) or ev.get("kind") not in VALID_EVALUATOR_KINDS:
                errors.append(f"agent {role}: invalid evaluator")
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate M1 roster / Goal Contract / Session Brief schemas.")
    parser.add_argument("--validate-roster", type=pathlib.Path, help="Validate optional M1 fields in roster.json")
    parser.add_argument("--validate-contract", type=pathlib.Path, help="Validate a Goal Contract JSON file")
    args = parser.parse_args(argv)

    if args.validate_roster:
        data = json.loads(args.validate_roster.read_text(encoding="utf-8"))
        errs = validate_roster_extensions(data)
        if errs:
            for e in errs:
                print(e, file=sys.stderr)
            return 2
        return 0

    if args.validate_contract:
        data = json.loads(args.validate_contract.read_text(encoding="utf-8"))
        errs = validate_goal_contract(data)
        if errs:
            for e in errs:
                print(e, file=sys.stderr)
            return 2
        return 0

    parser.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
