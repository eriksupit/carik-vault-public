#!/usr/bin/env python3
"""Unified Goal Contract & Session Brief schema, write_envelope validation, and risk derivation (M1 Task 2.0)."""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import pathlib
import re
import subprocess
import sys
import unicodedata
from typing import Any

SKILL_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
BRAIN_ID_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
RESERVED_BRAIN_IDS = frozenset({"supervisor", "monitor"})

RISK_ORDER = {"R0": 0, "R1": 1, "R2": 2, "R3": 3}
VALID_EVALUATOR_KINDS = {"script", "non-author-brain", "owner"}
VALID_GIT_DELIVERY = frozenset({"none", "local_only", "commit", "commit_and_push"})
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

    git_delivery = contract.get("git_delivery")
    if git_delivery not in VALID_GIT_DELIVERY:
        errors.append(
            f"Goal Contract missing explicit git_delivery; must be one of {sorted(VALID_GIT_DELIVERY)}"
        )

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
        errors.append("budget must be a dict with posts, max_rounds, and max_wall_seconds")
    else:
        for bk in ("posts", "max_rounds", "max_wall_seconds"):
            bv = budget.get(bk)
            if not isinstance(bv, int) or isinstance(bv, bool) or bv <= 0:
                errors.append(f"budget.{bk} must be a positive integer")

    tier = contract.get("enforcement_achieved", "tier1-sandbox")
    if tier not in VALID_ENFORCEMENT_TIERS:
        errors.append(f"enforcement_achieved must be one of {sorted(VALID_ENFORCEMENT_TIERS)}")

    return errors


def _unique_json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate JSON key {key!r}")
        obj[key] = value
    return obj


def _read_json_object(path: pathlib.Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_json_object)
    if not isinstance(data, dict):
        raise ValueError("top-level JSON must be an object")
    return data


def load_manifest_skills(repo_root: pathlib.Path | None) -> set[str] | None:
    """Load local skill names from .agents/skills/manifest.json when present."""
    if repo_root is None:
        return None
    manifest_path = repo_root / ".agents" / "skills" / "manifest.json"
    if not manifest_path.is_file():
        return None
    data = _read_json_object(manifest_path)
    skills: set[str] = set()
    for section in ("harness_owned", "vault_owned"):
        block = data.get(section)
        if isinstance(block, dict):
            skills.update(k for k in block if isinstance(k, str))
    return skills


VENDOR_SOURCE_PARTS = ("profiles", "app-build", "vendor")
VENDOR_SKILL_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
SHA256_RE = re.compile(r"[0-9a-f]{64}")


def _retired_names(data: dict[str, Any], label: str) -> list[str]:
    retired = data.get("retired", [])
    if not isinstance(retired, list) or not all(
        isinstance(r, str) and VENDOR_SKILL_RE.fullmatch(r) and SKILL_NAME_RE.fullmatch(r) for r in retired
    ):
        raise ValueError(f"{label} 'retired' must be a list of kebab-case skill names")
    return retired


def _vendor_skill_digest(directory: pathlib.Path) -> str:
    """Same bytes as scripts/skill_store.py implementation_digest(directory) with no live_data."""
    digest = hashlib.sha256()
    for path in sorted(p for p in directory.rglob("*") if p.is_file()):
        relative_path = path.relative_to(directory)
        if "__pycache__" in relative_path.parts or path.suffix == ".pyc" or path.name == ".DS_Store":
            continue
        relative = relative_path.as_posix().encode("utf-8")
        data = path.read_bytes()
        digest.update(len(relative).to_bytes(8, "big"))
        digest.update(relative)
        digest.update(len(data).to_bytes(8, "big"))
        digest.update(data)
    return digest.hexdigest()


def _has_instructions(skill_md: pathlib.Path) -> bool:
    try:
        return bool(skill_md.read_bytes().decode("utf-8-sig").strip())
    except (OSError, UnicodeDecodeError):
        return False


def load_vendor_skills(repo_root: pathlib.Path) -> tuple[set[str], list[str]]:
    """Verify profiles/app-build/vendor/ as a read-only skill source; any defect rejects the whole source."""
    vendor = repo_root
    for part in VENDOR_SOURCE_PARTS:
        vendor = vendor / part
        if vendor.is_symlink():
            return set(), [f"vendor skill source has symlink component: {vendor}"]
        if not vendor.exists():
            return set(), []
    links = sorted(p for p in vendor.rglob("*") if p.is_symlink())
    if links:
        return set(), [f"vendor skill source contains symlink: {links[0]}"]
    base_path = repo_root
    for part in (".agents", "skills", "manifest.json"):
        base_path = base_path / part
        if base_path.is_symlink():
            return set(), [f"vendor skill source requires a non-symlinked .agents/skills/manifest.json: {base_path}"]
    if not base_path.is_file():
        return set(), [f"vendor skill source requires .agents/skills/manifest.json: {base_path}"]
    manifest_path = vendor / "manifest.json"
    try:
        base = _read_json_object(base_path)
        base_active = {
            k for section in ("harness_owned", "vault_owned")
            if isinstance(base.get(section), dict) for k in base[section] if isinstance(k, str)
        }
        base_retired = _retired_names(base, ".agents/skills/manifest.json")
        data = _read_json_object(manifest_path)
        vendor_retired = _retired_names(data, "vendor skill manifest")
    except (OSError, ValueError) as exc:
        return set(), [f"skill manifest unreadable or malformed: {exc}"]
    if type(data.get("schema_version")) is not int or data["schema_version"] != 1:
        return set(), [f"vendor skill manifest schema_version must be integer 1: {manifest_path}"]
    skills = data.get("skills")
    if not isinstance(skills, dict) or not skills:
        return set(), [f"vendor skill manifest needs a non-empty 'skills' object: {manifest_path}"]
    base_folded = {s.casefold() for s in base_active}
    retired_folded = {r.casefold() for r in base_retired + vendor_retired}
    errors = [
        f"active .agents/skills/manifest.json skill {b!r}: listed as retired"
        for b in sorted(base_active) if b.casefold() in retired_folded
    ]
    for name, rule in sorted(skills.items()):
        folder = vendor / "skills" / name
        sha = rule.get("post_filter_sha256") if isinstance(rule, dict) else None
        if not (VENDOR_SKILL_RE.fullmatch(name) and SKILL_NAME_RE.fullmatch(name)) or "ephemeral" in name:
            errors.append(f"vendor skill {name!r}: invalid skill name")
        elif name.casefold() in base_folded:
            errors.append(f"vendor skill {name!r}: collides with .agents/skills/manifest.json")
        elif name.casefold() in retired_folded:
            errors.append(f"vendor skill {name!r}: listed as retired")
        elif not isinstance(sha, str) or not SHA256_RE.fullmatch(sha):
            errors.append(f"vendor skill {name!r}: missing post_filter_sha256")
        elif not (folder / "SKILL.md").is_file() or not _has_instructions(folder / "SKILL.md"):
            errors.append(f"vendor skill {name!r}: missing, unreadable or empty SKILL.md")
        elif _vendor_skill_digest(folder) != sha:
            errors.append(f"vendor skill {name!r}: digest mismatch")
    if errors:
        return set(), errors
    return set(skills), []


def validate_skills(
    skills: Any,
    *,
    owner: str,
    manifest_skills: set[str] | None = None,
    allowed_global_skills: set[str] | None = None,
) -> list[str]:
    """Validate non-empty scoped skills list, rejecting unregistered or EPHEMERAL entries."""
    errors: list[str] = []
    if not isinstance(skills, list) or not skills:
        return [f"brain {owner}: skills must be a non-empty list of skill names"]
    seen: set[str] = set()
    allowed_global = allowed_global_skills or set()
    for raw in skills:
        if not isinstance(raw, str) or not raw.strip():
            errors.append(f"brain {owner}: invalid skill entry {raw!r}")
            continue
        if "/" in raw or "\\" in raw or ".." in raw or "ephemeral" in raw.casefold():
            errors.append(f"brain {owner}: path or EPHEMERAL skill refused: {raw!r}")
            continue
        if not SKILL_NAME_RE.fullmatch(raw):
            errors.append(f"brain {owner}: invalid skill name {raw!r} (must be kebab-case)")
            continue
        if raw in seen:
            errors.append(f"brain {owner}: duplicate skill {raw!r}")
            continue
        seen.add(raw)
        if manifest_skills is not None and raw not in manifest_skills and raw not in allowed_global:
            errors.append(
                f"brain {owner}: skill {raw!r} not in .agents/skills/manifest.json, the verified vendor skill source, or allowed_global_skills"
            )
    if "brave" not in seen:
        errors.append(f"brain {owner}: mandatory skill 'brave' is required for every peer brain")
    return errors


def build_session_brief(
    *,
    run_id: str,
    brain: str,
    contract: dict[str, Any],
    write_set: list[str],
    cache_write: list[str] | None = None,
    skills: list[str] | None = None,
    effects: list[str] | None = None,
    advisory_inputs: list[str] | None = None,
    brain_objective: str | None = None,
    declared_risk_class: str | None = None,
) -> dict[str, Any]:
    """Build a normalized Session Brief whose risk_class is strictly monitor-derived."""
    del declared_risk_class
    eff = list(effects or [])
    adv = list(advisory_inputs or [])
    scoped_skills = list(skills or [])
    derived = derive_risk_class(write_set, eff, run_id=run_id, brain=brain)
    return {
        "run_id": run_id,
        "brain": brain,
        "objective": brain_objective or contract["objective"],
        "run_objective": contract["objective"],
        "done_when": contract["completion_condition"],
        "evaluator": contract["evaluator"],
        "out_of_scope": contract["out_of_scope"],
        "ultimate_goal": contract["ultimate_goal"],
        "skills": scoped_skills,
        "write_envelope": list(contract.get("write_envelope", [])),
        "max_expansions": int(contract.get("max_expansions", 0)),
        "write_set": [normalize_rel_path(w) for w in write_set],
        "cache_write": [normalize_rel_path(c) for c in (cache_write or [])],
        "advisory_inputs": adv,
        "effects": eff,
        "budget": dict(contract["budget"]),
        "enforcement_achieved": contract.get("enforcement_achieved", "tier1-sandbox"),
        "risk_class": derived,
    }


def render_session_brief_markdown(
    brief: dict[str, Any],
    *,
    cwd: str,
    brief_path: str,
    deny_herdr_sock: bool = True,
    forbidden: list[str] | None = None,
) -> str:
    """Render an equal peer-brain Session Brief card (no legacy role/sub-agent prose)."""
    run_id = brief["run_id"]
    brain = brief["brain"]
    skills_md = ", ".join(f"`{s}`" for s in brief.get("skills", [])) or "(none)"
    write_set = brief.get("write_set", [])
    effects = brief.get("effects", [])
    git_write = "git" in effects and [normalize_rel_path(w) for w in write_set] == [".git"]
    if git_write:
        write_desc = (
            "Git metadata only (`.git/` safe operational paths; `.git/config`, `.git/hooks`, "
            "`.git/info`, `.git/commondir`, `.git/modules` are OS-denied). Never run local merges, "
            "rebases, pulls, stashes, or checkouts that mutate worktree files."
        )
    elif not write_set:
        write_desc = "No repository work writes (`write_set: []`). Deliver findings only through file posts."
    else:
        paths = ", ".join(f"`{w}`" for w in write_set)
        write_desc = (
            f"You may create or modify work files ONLY under: {paths}. "
            f"Your macOS sandbox denies all other work writes under `{cwd}`."
        )

    lines = [
        f"# Session Brief: {brain}",
        "",
        f"You are equal peer brain `{brain}` in run `{run_id}` (Peer-Brains `Session + Skills` topology).",
        "",
        "## Goal Contract & Scope",
        f"- **Brain Objective:** {brief['objective']}",
        f"- **Run Objective:** {brief['run_objective']}",
        f"- **Completion condition:** {brief['done_when']}",
        f"- **Evaluator:** `{brief['evaluator'].get('kind', 'owner')}` — {brief['evaluator'].get('check', '')}",
        f"- **Out of scope:** {brief['out_of_scope']}",
        f"- **Ultimate goal:** {brief['ultimate_goal']}",
        "",
        "## Scoped Skills (mandatory)",
        f"Load and apply these verified skills for this session: {skills_md}.",
        "Never auto-load `EPHEMERAL` scratch skills.",
        "",
        "## Working Directory & OS-Enforced Write Boundary",
        f"- **Working directory:** `{cwd}`",
        f"- **Risk class (monitor-derived):** `{brief['risk_class']}`",
        f"- **Write boundary:** {write_desc}",
    ]
    if deny_herdr_sock:
        lines.append(
            f"- **Own run directory (always writable):** `.agents/sessions/runs/{run_id}/{brain}/`"
        )
    if brief.get("cache_write"):
        cw = ", ".join(f"`{c}`" for c in brief["cache_write"])
        lines.append(f"- **Cache write directories (tool cache only, ignored by audit-writes):** {cw}")
    if brief.get("advisory_inputs"):
        adv = ", ".join(f"`{a}`" for a in brief["advisory_inputs"])
        lines.append(f"- **Advisory inputs (read-only):** {adv}")
    if forbidden:
        forb = ", ".join(f"`{f}`" for f in forbidden)
        lines.append(f"- **Explicitly forbidden:** {forb}")
    lines.append(
        "- A write failing with `Operation not permitted` is the sandbox boundary working; do not retry elsewhere, post `BLOCKED` instead."
    )
    budget = brief.get("budget", {})
    lines.extend(
        [
            "",
            "## Budget & Language",
            f"- **Budget:** posts={budget.get('posts', '?')}, max_rounds={budget.get('max_rounds', '?')}, max_wall_seconds={budget.get('max_wall_seconds', '?')}",
            "- **Language:** 100% English for all inter-brain posts, briefs, code, commits, and technical docs.",
            "",
        ]
    )
    if deny_herdr_sock:
        lines.extend(
            [
                "## Flat 2-Way File Posts (mandatory)",
                f"Publish every status update, position, challenge, or reply as a new `.json` file by **atomic rename** (write `.tmp`, then rename) under a **new filename** into `.agents/sessions/runs/{run_id}/{brain}/posts/` (a rejected filename stays rejected).",
                "Minimal post schema:",
                "- `status`: `READY` | `DONE` | `BLOCKED` | `NEEDS_CONTEXT`",
                "- `body`: English summary (multiline string allowed)",
                "- `target` (optional): `\"monitor\"` or peer brain name",
                "- `verdict` (optional): `PASS` | `FAIL`",
                "- `position_change` (optional boolean) and `new_evidence` (optional existing repo-relative path)",
                "The out-of-sandbox Reference Monitor runs `doorbell-broker.py` and validates terminal closure via `closure-gate.py`.",
            ]
        )
    else:
        lines.extend(
            [
                "## Legacy Reporting Opt-In (`PM_DENY_HERDR_SOCK=0`)",
                "Legacy inbox reporting is active for this pre-cutover opt-in run. Report completion or blockers via `report.sh` before ending your turn.",
            ]
        )
    lines.extend(
        [
            "",
            f"If your context is compacted, re-read this Session Brief (`{brief_path}`) before your next action.",
            "",
        ]
    )
    return "\n".join(lines)


def validate_roster_extensions(
    roster: dict[str, Any],
    *,
    repo_root: pathlib.Path | None = None,
) -> list[str]:
    """Validate Peer-Brains Session + Skills roster.json (rejects legacy role/supervisor keys)."""
    errors: list[str] = []
    if "supervisor" in roster:
        errors.append("legacy 'supervisor' key rejected; use 'monitor' with Peer-Brains schema")
    if "agents" in roster:
        errors.append("legacy 'agents' key rejected; use 'brains' with Peer-Brains schema")

    monitor = roster.get("monitor")
    if not isinstance(monitor, dict) or not isinstance(monitor.get("write"), list) or not monitor["write"]:
        errors.append("roster.monitor.write must be a non-empty list")
    else:
        for mw in monitor["write"]:
            if isinstance(mw, str) and mw.strip():
                mw_fold = _fold(mw)
                if mw_fold == ".agents/memory" or mw_fold.startswith(".agents/memory/"):
                    errors.append(f"roster.monitor.write must not target .agents/memory/: {mw!r}")

    prefix_val = roster.get("prefix")
    state_dir_raw = roster.get("state_dir")
    if not isinstance(prefix_val, str) or not prefix_val.strip():
        errors.append("roster.prefix must be a non-empty string")
    if not isinstance(state_dir_raw, str) or not state_dir_raw.strip():
        errors.append("roster.state_dir must be a non-empty path equal to .agents/sessions/runs/<prefix>/state")
    else:
        if not is_safe_rel_path(state_dir_raw):
            errors.append(f"roster.state_dir is unsafe: {state_dir_raw!r}")
        else:
            sd_norm = normalize_rel_path(state_dir_raw)
            sd_fold = sd_norm.casefold()
            if sd_fold == ".agents/memory" or sd_fold.startswith(".agents/memory/"):
                errors.append(
                    f"roster.state_dir must not live under .agents/memory/ (got {state_dir_raw!r}); "
                    f"use .agents/sessions/runs/<prefix>/state"
                )
            elif isinstance(prefix_val, str) and prefix_val.strip():
                expected_sd = f".agents/sessions/runs/{prefix_val}/state"
                if sd_fold != expected_sd.casefold():
                    errors.append(
                        f"roster.state_dir must equal {expected_sd!r} (got {state_dir_raw!r})"
                    )
            if repo_root is not None:
                real_root = repo_root.resolve()
                cur = real_root
                for part in sd_norm.split("/"):
                    cur = cur / part
                    if cur.is_symlink():
                        errors.append(f"roster.state_dir contains symlink component: {cur}")
                        break
                else:
                    try:
                        res_rel = cur.resolve().relative_to(real_root).as_posix()
                    except ValueError:
                        errors.append(f"roster.state_dir escapes repo root: {state_dir_raw!r}")
                    else:
                        if res_rel.casefold() != sd_fold:
                            errors.append(f"roster.state_dir resolved path differs from lexical path: {state_dir_raw!r}")

    allowed_global_raw = roster.get("allowed_global_skills", [])
    allowed_global: set[str] = set()
    if not isinstance(allowed_global_raw, list):
        errors.append("roster.allowed_global_skills must be a list of skill names")
    else:
        for item in allowed_global_raw:
            if not isinstance(item, str) or not SKILL_NAME_RE.fullmatch(item) or "ephemeral" in item.casefold():
                errors.append(f"invalid allowed_global_skills entry: {item!r}")
            else:
                allowed_global.add(item)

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
            for bk in ("posts", "max_rounds", "max_wall_seconds"):
                if bk in b and (not isinstance(b[bk], int) or isinstance(b[bk], bool) or b[bk] <= 0):
                    errors.append(f"roster.budget.{bk} must be a positive integer")

    brains = roster.get("brains")
    if not isinstance(brains, list) or not brains:
        errors.append("roster.brains must be a non-empty list")
        return errors

    try:
        manifest_skills = load_manifest_skills(repo_root)
    except (OSError, ValueError) as exc:
        errors.append(f"local skill manifest unreadable or malformed: {exc}")
        manifest_skills = set()
    if repo_root is not None:
        vendor_skills, vendor_errors = load_vendor_skills(repo_root)
        errors.extend(vendor_errors)
        if manifest_skills is not None:
            manifest_skills |= vendor_skills
    all_brain_writes: list[tuple[str, str]] = []
    for b_entry in brains:
        if isinstance(b_entry, dict) and isinstance(b_entry.get("write"), list):
            b_owner = str(b_entry.get("id", "<unknown>"))
            for w_item in b_entry["write"]:
                if isinstance(w_item, str) and w_item.strip():
                    all_brain_writes.append((b_owner, _fold(w_item)))
    git_writers = 0
    seen_ids: set[str] = set()
    for brain in brains:
        if not isinstance(brain, dict):
            errors.append("each entry in roster.brains must be an object")
            continue
        if "role" in brain:
            errors.append(f"legacy 'role' key rejected on brain {brain.get('id', brain.get('role', '<unknown>'))}; use 'id' and 'skills'")
        bid = brain.get("id")
        if not isinstance(bid, str) or not BRAIN_ID_RE.fullmatch(bid):
            errors.append(f"brain id {bid!r} must be kebab-case")
            bid_label = str(bid)
        elif bid in RESERVED_BRAIN_IDS:
            errors.append(f"brain id {bid!r} is reserved")
            bid_label = bid
        elif bid in seen_ids:
            errors.append(f"duplicate brain id {bid!r}")
            bid_label = bid
        else:
            seen_ids.add(bid)
            bid_label = bid

        errors.extend(
            validate_skills(
                brain.get("skills"),
                owner=bid_label,
                manifest_skills=manifest_skills,
                allowed_global_skills=allowed_global,
            )
        )

        effs = brain.get("effects", [])
        if not isinstance(effs, list) or not all(isinstance(x, str) and x in VALID_EFFECTS for x in effs):
            errors.append(f"brain {bid_label}: effects must be subset of {sorted(VALID_EFFECTS)}")
            eff_set: set[str] = set()
        else:
            eff_set = set(effs)

        writes = brain.get("write", [])
        if isinstance(writes, list):
            norm_writes = [_fold(w) for w in writes if isinstance(w, str)]
            has_git_path = any(w == ".git" or w.startswith(".git/") for w in norm_writes)
            if has_git_path:
                git_writers += 1
                if norm_writes != [".git"] or "git" not in eff_set:
                    errors.append(
                        f"brain {bid_label}: .git/ write requires write == [\".git/\"] and effects containing \"git\""
                    )
            elif "git" in eff_set:
                errors.append(f"brain {bid_label}: effects contains \"git\" without write == [\".git/\"]")

        if "cache_write" in brain:
            cw_list = brain["cache_write"]
            if not isinstance(cw_list, list) or not all(isinstance(x, str) and x.strip() for x in cw_list):
                errors.append(f"brain {bid_label}: cache_write must be a list of relative directory paths")
            else:
                mon_paths = [_fold(m) for m in (monitor.get("write", []) if isinstance(monitor, dict) else []) if isinstance(m, str)]
                sd_raw = roster.get("state_dir")
                if isinstance(sd_raw, str) and sd_raw.strip():
                    mon_paths.append(_fold(sd_raw))
                real_root = repo_root.resolve() if repo_root is not None else None
                has_git_dir = bool(real_root is not None and (real_root / ".git").exists())
                for cw in cw_list:
                    if not is_safe_rel_path(cw):
                        errors.append(f"brain {bid_label}: unsafe cache_write path {cw!r}")
                        continue
                    norm_cw = _fold(cw)
                    if is_protected_path(cw) or norm_cw == ".git" or norm_cw.startswith(".git/"):
                        errors.append(f"brain {bid_label}: protected/.git cache_write path rejected: {cw!r}")
                        continue
                    anc_err = _glob_hits_or_ancestors_protected(cw)
                    if anc_err:
                        errors.append(f"brain {bid_label}: cache_write {anc_err}")
                        continue
                    overlap_err = False
                    for mp in mon_paths:
                        if norm_cw == mp or norm_cw.startswith(mp + "/") or mp.startswith(norm_cw + "/"):
                            errors.append(f"brain {bid_label}: cache_write path {cw!r} overlaps monitor/state_dir {mp!r}")
                            overlap_err = True
                            break
                    if overlap_err:
                        continue
                    for w_owner, wp in all_brain_writes:
                        if norm_cw == wp or norm_cw.startswith(wp + "/") or wp.startswith(norm_cw + "/"):
                            errors.append(f"brain {bid_label}: cache_write path {cw!r} overlaps brain {w_owner!r} write lease {wp!r}")
                            overlap_err = True
                            break
                    if overlap_err:
                        continue
                    if real_root is not None:
                        rel_norm = normalize_rel_path(cw)
                        cur = real_root
                        sym_hit = False
                        for part in rel_norm.split("/"):
                            cur = cur / part
                            if cur.is_symlink():
                                errors.append(f"brain {bid_label}: symlink component rejected in cache_write: {cw!r}")
                                sym_hit = True
                                break
                        if sym_hit:
                            continue
                        resolved = cur.resolve()
                        try:
                            res_rel = resolved.relative_to(real_root).as_posix()
                        except ValueError:
                            errors.append(f"brain {bid_label}: cache_write path escapes repo root: {cw!r}")
                            continue
                        if res_rel.casefold() != rel_norm.casefold():
                            errors.append(f"brain {bid_label}: cache_write resolved path differs from lexical path: {cw!r}")
                            continue
                        if is_protected_path(res_rel):
                            errors.append(f"brain {bid_label}: cache_write resolves into protected path: {cw!r}")
                            continue
                        if resolved.exists() and not resolved.is_dir():
                            errors.append(f"brain {bid_label}: cache_write must be a directory, not a file: {cw!r}")
                            continue
                        if has_git_dir:
                            ls = subprocess.run(
                                ["/usr/bin/git", "-C", str(real_root), "ls-files", "--", rel_norm],
                                capture_output=True,
                                text=True,
                                check=False,
                            )
                            if ls.returncode == 0 and ls.stdout.strip():
                                errors.append(f"brain {bid_label}: cache_write path matches git-tracked files: {cw!r}")
                                continue
                        elif resolved.is_dir():
                            has_existing_file = any(
                                not child.is_symlink() and child.is_file()
                                for child in resolved.rglob("*")
                            )
                            if has_existing_file:
                                errors.append(
                                    f"brain {bid_label}: cache_write path contains existing vault files in a non-Git vault: {cw!r}"
                                )
                                continue

        if "evaluator" in brain:
            ev = brain["evaluator"]
            if not isinstance(ev, dict) or ev.get("kind") not in VALID_EVALUATOR_KINDS:
                errors.append(f"brain {bid_label}: invalid evaluator")

    if git_writers > 1:
        errors.append("at most one brain may hold the .git/ write capability")

    return errors


def validate_contract_against_roster(contract: dict[str, Any], roster: dict[str, Any]) -> list[str]:
    """Validate cross-constraints between a Goal Contract and a Peer-Brains roster."""
    errors: list[str] = []
    if contract.get("git_delivery") == "none":
        for brain in roster.get("brains") or []:
            if not isinstance(brain, dict):
                continue
            bid = brain.get("id", "<unknown>")
            effs = brain.get("effects") or []
            writes = brain.get("write") or []
            has_git_effect = isinstance(effs, list) and "git" in effs
            has_git_write = isinstance(writes, list) and any(
                isinstance(w, str) and (_fold(w) == ".git" or _fold(w).startswith(".git/"))
                for w in writes
            )
            if has_git_effect or has_git_write:
                errors.append(
                    f"Goal Contract git_delivery='none' is incompatible with brain {bid!r} declaring git effects/writes"
                )
    return errors


def _gitignore_glob_to_regex(pattern: str) -> str:
    out: list[str] = []
    i = 0
    n = len(pattern)
    while i < n:
        ch = pattern[i]
        if ch == "*":
            if i + 1 < n and pattern[i + 1] == "*":
                if i + 2 < n and pattern[i + 2] == "/":
                    out.append("(?:.+/)?")
                    i += 3
                    continue
                if i > 0 and pattern[i - 1] == "/" and i + 2 == n:
                    out.append(".*")
                    i += 2
                    continue
                out.append(".*")
                i += 2
                continue
            out.append("[^/]*")
        elif ch == "?":
            out.append("[^/]")
        else:
            out.append(re.escape(ch))
        i += 1
    return "".join(out)


def _load_gitignore_rules(root: pathlib.Path) -> list[tuple[bool, bool, re.Pattern[str]]]:
    """Parse root/.gitignore into (negated, dir_only, compiled_regex) tuples."""
    gi = root / ".gitignore"
    if not gi.is_file() or gi.is_symlink():
        return []
    rules: list[tuple[bool, bool, re.Pattern[str]]] = []
    for raw_line in gi.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        negated = False
        if line.startswith("!"):
            negated = True
            line = line[1:]
        if not line:
            continue
        dir_only = line.endswith("/")
        if dir_only:
            line = line.rstrip("/")
        if not line:
            continue
        anchored = line.startswith("/")
        if anchored:
            line = line[1:]
        elif "/" in line and not line.startswith("**/"):
            anchored = True
        rx_body = _gitignore_glob_to_regex(line)
        if anchored:
            rx = re.compile(f"^{rx_body}$")
        else:
            rx = re.compile(f"(?:^|/){rx_body}$")
        rules.append((negated, dir_only, rx))
    return rules


def _is_fixed_non_git_ignored(rel_posix: str, cache_prefixes: tuple[str, ...]) -> bool:
    parts = rel_posix.split("/")
    base = parts[-1]
    if base == ".DS_Store" or base.endswith(".pyc") or "__pycache__" in parts:
        return True
    if rel_posix == ".agents/index" or rel_posix.startswith(".agents/index/"):
        return True
    if rel_posix == ".agents/sessions/runs" or rel_posix.startswith(".agents/sessions/runs/"):
        return True
    for cp in cache_prefixes:
        if rel_posix == cp or rel_posix.startswith(cp + "/"):
            return True
    return False


def _matches_gitignore(rel_posix: str, is_dir: bool, rules: list[tuple[bool, bool, re.Pattern[str]]]) -> bool:
    ignored = False
    for negated, dir_only, rx in rules:
        if dir_only and not is_dir:
            continue
        if rx.search(rel_posix):
            ignored = not negated
    return ignored


def snapshot_non_git_vault(root: pathlib.Path, *, cache_write_paths: list[str] | None = None) -> list[tuple[str, str]]:
    """Return sorted (rel_posix, sha256) pairs for regular non-ignored files in a non-Git vault."""
    real_root = root.resolve()
    cache_prefixes = tuple(
        sorted({normalize_rel_path(p) for p in (cache_write_paths or []) if isinstance(p, str) and normalize_rel_path(p)})
    )
    rules = _load_gitignore_rules(real_root)
    has_negation = any(neg for neg, _, _ in rules)
    entries: list[tuple[str, str]] = []

    for dirpath_str, dirnames, filenames in os.walk(real_root, topdown=True, followlinks=False):
        dirpath = pathlib.Path(dirpath_str)
        kept_dirs: list[str] = []
        for d in sorted(dirnames):
            full_d = dirpath / d
            if full_d.is_symlink():
                continue
            rel_d = full_d.relative_to(real_root).as_posix()
            if _is_fixed_non_git_ignored(rel_d, cache_prefixes):
                continue
            if not has_negation and _matches_gitignore(rel_d, True, rules):
                continue
            kept_dirs.append(d)
        dirnames[:] = kept_dirs

        for f in sorted(filenames):
            full_f = dirpath / f
            if full_f.is_symlink() or not full_f.is_file():
                continue
            rel_f = full_f.relative_to(real_root).as_posix()
            if _is_fixed_non_git_ignored(rel_f, cache_prefixes):
                continue
            anc_ignored = False
            parts = rel_f.split("/")
            for idx in range(1, len(parts)):
                anc = "/".join(parts[:idx])
                if _matches_gitignore(anc, True, rules):
                    anc_ignored = True
                    break
            if anc_ignored and not any(neg and not d_only and rx.search(rel_f) for neg, d_only, rx in rules):
                continue
            if _matches_gitignore(rel_f, False, rules):
                continue
            h = hashlib.sha256()
            with full_f.open("rb") as fh:
                for chunk in iter(lambda: fh.read(65536), b""):
                    h.update(chunk)
            entries.append((rel_f, h.hexdigest()))

    entries.sort(key=lambda item: item[0])
    return entries


def _default_contract_from_roster(roster: dict[str, Any]) -> dict[str, Any]:
    return {
        "objective": roster.get("objective", "Peer-Brains run"),
        "completion_condition": roster.get("completion_condition", "All scoped brain objectives verified"),
        "evaluator": roster.get("evaluator", {"kind": "owner", "check": "Owner Gate review"}),
        "out_of_scope": roster.get("out_of_scope", "Anything outside approved write_envelope"),
        "ultimate_goal": roster.get("ultimate_goal", "Complete the run within Session Brief boundaries"),
        "write_envelope": roster.get("write_envelope", []),
        "max_expansions": roster.get("max_expansions", 0),
        "max_risk_class": roster.get("max_risk_class", "R2"),
        "budget": roster.get("budget", {"posts": 20, "max_rounds": 4, "max_wall_seconds": 1800}),
        "enforcement_achieved": roster.get("enforcement_achieved", "tier1-sandbox"),
    }


def render_roster_briefs(
    roster: dict[str, Any],
    *,
    out_dir: pathlib.Path,
    cwd: str,
    contract: dict[str, Any] | None = None,
    deny_herdr_sock: bool = True,
) -> list[pathlib.Path]:
    """Generate <brain>.json and <brain>.md Session Briefs for every brain in roster.brains."""
    out_dir.mkdir(parents=True, exist_ok=True)
    prefix = roster["prefix"]
    eff_contract = contract if contract is not None else _default_contract_from_roster(roster)
    if contract is not None:
        cr_errs = validate_contract_against_roster(contract, roster)
        if cr_errs:
            raise ValueError("; ".join(cr_errs))
    written: list[pathlib.Path] = []
    for brain in roster["brains"]:
        name = f"{prefix}-{brain['id']}"
        brief = build_session_brief(
            run_id=prefix,
            brain=name,
            contract=eff_contract,
            write_set=brain.get("write", []),
            cache_write=brain.get("cache_write", []),
            skills=brain.get("skills", []),
            effects=brain.get("effects", []),
            advisory_inputs=brain.get("advisory_inputs", []),
            brain_objective=brain.get("objective") or brain.get("description"),
        )
        json_path = out_dir / f"{name}.json"
        md_path = out_dir / f"{name}.md"
        json_path.write_text(json.dumps(brief, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        md_path.write_text(
            render_session_brief_markdown(
                brief,
                cwd=cwd,
                brief_path=str(md_path),
                deny_herdr_sock=deny_herdr_sock,
                forbidden=brain.get("forbidden"),
            ),
            encoding="utf-8",
        )
        written.extend([json_path, md_path])
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate Peer-Brains roster / Goal Contract / Session Brief schemas.")
    parser.add_argument("--repo-root", type=pathlib.Path, default=None, help="Repo root for .agents/skills/manifest.json lookup")
    parser.add_argument("--validate-roster", type=pathlib.Path, help="Validate Peer-Brains roster.json")
    parser.add_argument("--validate-contract", type=pathlib.Path, help="Validate a Goal Contract JSON file")
    parser.add_argument("--render-briefs", type=pathlib.Path, help="Render Session Briefs (.json/.md) for roster.json")
    parser.add_argument("--snapshot-non-git", type=pathlib.Path, help="Emit deterministic SHA-256 baseline TSV for a non-Git vault using roster.json")
    parser.add_argument("--contract", type=pathlib.Path, default=None, help="Optional Goal Contract JSON for --render-briefs")
    parser.add_argument("--out-dir", type=pathlib.Path, default=None, help="Output directory for --render-briefs")
    parser.add_argument("--cwd", default=".", help="Workspace cwd recorded in rendered Session Briefs")
    parser.add_argument("--deny-herdr-sock", choices=("0", "1"), default="1")
    args = parser.parse_args(argv)

    if args.validate_roster:
        data = json.loads(args.validate_roster.read_text(encoding="utf-8"))
        errs = validate_roster_extensions(data, repo_root=args.repo_root)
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

    if args.snapshot_non_git:
        roster = json.loads(args.snapshot_non_git.read_text(encoding="utf-8"))
        cache_paths: list[str] = []
        for b in roster.get("brains") or []:
            if isinstance(b, dict) and isinstance(b.get("cache_write"), list):
                cache_paths.extend(p for p in b["cache_write"] if isinstance(p, str))
        for rel_f, digest in snapshot_non_git_vault(pathlib.Path(args.cwd), cache_write_paths=cache_paths):
            print(f"{rel_f}\t{digest}")
        return 0

    if args.render_briefs:
        if args.out_dir is None:
            print("--out-dir is required with --render-briefs", file=sys.stderr)
            return 2
        roster = json.loads(args.render_briefs.read_text(encoding="utf-8"))
        errs = validate_roster_extensions(roster, repo_root=args.repo_root)
        if errs:
            for e in errs:
                print(e, file=sys.stderr)
            return 2
        # HIGH 5: Bind --out-dir strictly to unaliased canonical <repo_root>/<state_dir>/briefs
        # and reject symlinked briefs/ or any symlinked descendant BEFORE resolving/mkdir.
        raw_root = args.repo_root if args.repo_root is not None else pathlib.Path(args.cwd)
        raw_root_abs = raw_root if raw_root.is_absolute() else (pathlib.Path.cwd() / raw_root)
        raw_root_norm = pathlib.Path(os.path.normpath(str(raw_root_abs)))
        base_root = raw_root.resolve()
        sd_norm = normalize_rel_path(roster["state_dir"])
        expected_rel = f"{sd_norm}/briefs"
        expected_briefs = base_root / expected_rel
        # Check every component from base_root through expected_briefs for symlinks
        cur = base_root
        for part in expected_rel.split("/"):
            cur = cur / part
            if cur.is_symlink():
                print(f"canonical briefs path contains symlink component: {cur}", file=sys.stderr)
                return 2
        if expected_briefs.is_dir():
            for child in expected_briefs.rglob("*"):
                if child.is_symlink():
                    print(f"canonical briefs directory contains symlink descendant: {child}", file=sys.stderr)
                    return 2
        # Check requested --out-dir: reject '..' parent traversal BEFORE normalization
        if ".." in args.out_dir.parts:
            print(f"--out-dir must not contain parent traversal ('..'): {args.out_dir}", file=sys.stderr)
            return 2
        req_out = args.out_dir if args.out_dir.is_absolute() else (pathlib.Path.cwd() / args.out_dir)
        req_norm = pathlib.Path(os.path.normpath(str(req_out)))
        if req_norm.is_symlink():
            print(f"--out-dir must not be a symlink: {args.out_dir}", file=sys.stderr)
            return 2
        try:
            req_rel = req_norm.relative_to(base_root)
        except ValueError:
            try:
                # Allow host-level ancestor alias above repo_root (e.g. macOS /var -> /private/var)
                # while still checking every component strictly inside repo_root for symlinks below.
                req_rel = req_norm.relative_to(raw_root_norm)
            except ValueError:
                print(
                    f"--out-dir {args.out_dir} must match canonical unaliased briefs directory {expected_briefs}",
                    file=sys.stderr,
                )
                return 2
        cur_req = base_root
        for part in req_rel.parts:
            cur_req = cur_req / part
            if cur_req.is_symlink():
                print(f"--out-dir contains symlink component: {cur_req}", file=sys.stderr)
                return 2
        if req_rel.as_posix().casefold() != expected_rel.casefold():
            print(
                f"--out-dir {args.out_dir} must match validated briefs directory {expected_briefs}",
                file=sys.stderr,
            )
            return 2
        contract = json.loads(args.contract.read_text(encoding="utf-8")) if args.contract else None
        if contract is not None:
            cerrs = validate_goal_contract(contract)
            cerrs.extend(validate_contract_against_roster(contract, roster))
            if cerrs:
                for e in cerrs:
                    print(e, file=sys.stderr)
                return 2
        render_roster_briefs(
            roster,
            out_dir=expected_briefs,
            cwd=args.cwd,
            contract=contract,
            deny_herdr_sock=(args.deny_herdr_sock == "1"),
        )
        return 0

    parser.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
