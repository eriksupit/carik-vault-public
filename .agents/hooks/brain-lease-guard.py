#!/usr/bin/env python3
"""Claude Code PreToolUse per-brain write-lease guard.

Enforces session-bound routing (.claude-sessions/<session_id>.json), immutable
revision-free claude-roster.json hashed over exact bytes against agent-map.json,
per-writer workspace assignment, concurrent worktree isolation, reserved control
path protection, and strict lexical/resolved path containment.

Exit 0 on allow, 2 on denial. Stale routing permits coordinator non-spawn tools only.
Stdlib only.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import posixpath
import re
import shlex
import stat
import subprocess
import sys
import unicodedata
from pathlib import Path
from typing import cast

CANONICAL_AGENT_TYPES = frozenset({"carik-brain-read", "carik-brain-write"})
HARD_DENY_MANAGED_TOOLS = frozenset({"Bash", "NotebookEdit", "Agent", "Task"})
COORDINATOR_PASSTHROUGH_TOOLS = frozenset({"Write", "Edit", "NotebookEdit", "Bash"})
SPAWN_TOOLS = frozenset({"Agent", "Task"})
WRITE_TOOLS = frozenset({"Write", "Edit"})
VALID_ISOLATIONS = frozenset({"none", "worktree"})
VALID_STATUSES = frozenset({"READY", "ACTIVE", "CLOSED", "REVOKED"})

SAFE_PATH_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
BRAIN_PROMPT_RE = re.compile(r"^\[brain:([A-Za-z0-9][A-Za-z0-9._-]{0,127})\]")

RESERVED_PREFIXES = (
    (".claude",),
    (".git",),
    (".agents", "sessions", "runs"),
    (".agents", "sessions", "contracts"),
    (".agents", "hooks"),
)
RESERVED_EXACT = (
    (".agents",),
    (".agents", "sessions"),
)
CONTRACTS_REL_PARTS = (".agents", "sessions", "contracts")
DATA_FIRMLINK_PREFIX = "/System/Volumes/Data"
SHELL_SEGMENT_SPLIT = re.compile(r"&&|\|\||;|\||\n")
SHELL_REDIRECT_RE = re.compile(r"(?:\d*>>?|&>>?|>\||>&)\s*([^\s;&|]+)")
PATCH_PATH_RE = re.compile(r"^\*\*\* (?:Add|Update|Delete) File:\s*(.+)$|^\*\*\* Move to:\s*(.+)$", re.MULTILINE)


class GuardDeny(Exception):
    """Raised on any policy violation, malformed input, or security boundary failure."""


def _norm_case(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold()


def _reject_constant(_val: str) -> None:
    raise GuardDeny("non-standard JSON constant")


def _no_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    obj: dict[str, object] = {}
    for key, val in pairs:
        if key in obj:
            raise GuardDeny("duplicate JSON key")
        obj[key] = val
    return obj


def _parse_json_object(raw: bytes | str) -> dict[str, object]:
    try:
        text = raw.decode("utf-8") if isinstance(raw, bytes) else raw
        parsed = json.loads(
            text,
            object_pairs_hook=_no_duplicate_keys,
            parse_constant=_reject_constant,
        )
    except Exception as exc:
        raise GuardDeny("invalid JSON") from exc
    if not isinstance(parsed, dict):
        raise GuardDeny("JSON root must be an object")
    return parsed


def _is_int(val: object) -> bool:
    return type(val) is int


def _is_safe_path_id(val: object) -> bool:
    return (
        isinstance(val, str)
        and bool(SAFE_PATH_ID_RE.fullmatch(val))
        and ".." not in val
    )


def _is_safe_opaque(val: object) -> bool:
    return (
        isinstance(val, str)
        and 1 <= len(val) <= 128
        and all(0x21 <= ord(ch) <= 0x7E for ch in val)
    )


def _resolve_project_root() -> Path:
    raw = os.environ.get("CLAUDE_PROJECT_DIR", "")
    if not raw or not os.path.isabs(raw):
        raise GuardDeny("missing or non-absolute CLAUDE_PROJECT_DIR")
    real = Path(os.path.realpath(raw))
    if not real.is_dir():
        raise GuardDeny("project root is not a directory")
    return real


def _read_regular_under(root: Path, rel_parts: tuple[str, ...]) -> bytes | None:
    """Read a regular non-symlink, non-hardlink file under root without following symlinks.

    Returns None only if an ancestor or the target does not exist.
    Raises GuardDeny on symlinks, wrong file types, hardlinks, or read errors.
    """
    cur = root
    last_idx = len(rel_parts) - 1
    for idx, part in enumerate(rel_parts):
        cur = cur / part
        try:
            st = os.lstat(cur)
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise GuardDeny("lstat failed") from exc

        if stat.S_ISLNK(st.st_mode):
            raise GuardDeny("symlink in authority path")
        if idx < last_idx:
            if not stat.S_ISDIR(st.st_mode):
                raise GuardDeny("non-directory ancestor in authority path")
        else:
            if not stat.S_ISREG(st.st_mode):
                raise GuardDeny("non-regular authority file")
            if st.st_nlink > 1:
                raise GuardDeny("hardlinked authority file")

    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(cur, flags)
    except OSError as exc:
        raise GuardDeny("open failed") from exc
    try:
        with os.fdopen(fd, "rb") as handle:
            return handle.read()
    except OSError as exc:
        raise GuardDeny("read failed") from exc


def _parse_grant(raw: object) -> tuple[tuple[str, ...], bool]:
    """Parse a canonical relative grant into (parts, is_dir).

    Trailing '/' explicitly marks a directory grant (descendants only).
    Without trailing '/', the grant is exact-file only (no descendants).
    """
    if not isinstance(raw, str) or not raw:
        raise GuardDeny("invalid grant")
    if raw != raw.strip() or raw.startswith("/") or "\\" in raw:
        raise GuardDeny("non-canonical grant")
    if unicodedata.normalize("NFC", raw) != raw:
        raise GuardDeny("non-NFC grant")
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in raw):
        raise GuardDeny("control char in grant")
    is_dir = raw.endswith("/")
    body = raw[:-1] if is_dir else raw
    if not body or body.endswith("/"):
        raise GuardDeny("non-canonical grant")
    parts = tuple(body.split("/"))
    for part in parts:
        if not part or part in (".", "..") or part != part.strip():
            raise GuardDeny("non-canonical grant component")
    return parts, is_dir


def _grants_overlap(
    a: tuple[tuple[str, ...], bool],
    b: tuple[tuple[str, ...], bool],
) -> bool:
    pa, _ = a
    pb, _ = b
    na = tuple(_norm_case(p) for p in pa)
    nb = tuple(_norm_case(p) for p in pb)
    shorter = min(len(na), len(nb))
    return na[:shorter] == nb[:shorter]


def _list_registered_worktrees(project_root: Path) -> set[Path]:
    try:
        res = subprocess.run(
            ["git", "-C", str(project_root), "worktree", "list", "--porcelain"],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return set()
    if res.returncode != 0:
        return set()
    roots: set[Path] = set()
    for line in res.stdout.splitlines():
        if line.startswith("worktree "):
            wt = line[len("worktree "):].strip()
            if wt:
                real = Path(os.path.realpath(wt))
                if real.is_dir():
                    roots.add(real)
    return roots


def _validate_workspace_root(
    ws_raw: object,
    isolation: str,
    project_root: Path,
    registered_worktrees: set[Path],
) -> Path:
    if not isinstance(ws_raw, str) or not ws_raw or "\x00" in ws_raw or not os.path.isabs(ws_raw):
        raise GuardDeny("invalid workspace_root")
    if ws_raw != ws_raw.strip() or (len(ws_raw) > 1 and ws_raw.endswith("/")):
        raise GuardDeny("non-canonical workspace_root")
    raw_path = Path(ws_raw)
    if ".." in raw_path.parts or "." in raw_path.parts:
        raise GuardDeny("non-canonical workspace_root component")
    ws_real_str = os.path.realpath(ws_raw)
    if ws_real_str != ws_raw:
        raise GuardDeny("symlinked or non-canonical workspace_root rejected")
    ws_real = Path(ws_real_str)
    if not ws_real.is_dir():
        raise GuardDeny("workspace_root is not a directory")
    if isolation == "none":
        if ws_real != project_root:
            raise GuardDeny("none isolation must bind canonical project root")
    elif isolation == "worktree":
        if ws_real == project_root:
            raise GuardDeny("worktree isolation cannot bind main project root")
        if ws_real not in registered_worktrees:
            raise GuardDeny("worktree root is not a registered git worktree of this repo")
    else:
        raise GuardDeny("unknown isolation")
    return ws_real


def _validate_roster(
    roster_bytes: bytes,
    run_id: str,
    session_id: str,
) -> tuple[str, dict[str, dict[str, object]]]:
    digest = hashlib.sha256(roster_bytes).hexdigest()
    roster = _parse_json_object(roster_bytes)
    if "roster_sha256" in roster or "revision" in roster:
        raise GuardDeny("roster must be revision-free with no self-hash")
    if set(roster.keys()) != {"schema_version", "run_id", "session_id", "phase", "brains"}:
        raise GuardDeny("unexpected roster schema")
    if not (_is_int(roster["schema_version"]) and roster["schema_version"] == 1):
        raise GuardDeny("invalid roster schema_version")
    if roster["run_id"] != run_id or roster["session_id"] != session_id:
        raise GuardDeny("roster run_id/session_id mismatch")
    if roster["phase"] != "ACTIVE":
        raise GuardDeny("roster phase is not ACTIVE")

    raw_brains = roster["brains"]
    if not isinstance(raw_brains, dict) or not raw_brains:
        raise GuardDeny("roster brains must be non-empty object")

    parsed_brains: dict[str, dict[str, object]] = {}
    all_grants: list[tuple[str, tuple[tuple[str, ...], bool]]] = []

    for brain_id, spec in raw_brains.items():
        if not _is_safe_path_id(brain_id) or not isinstance(spec, dict):
            raise GuardDeny("invalid brain spec")
        expected_type = spec.get("expected_agent_type")
        isolation = spec.get("isolation")
        raw_write = spec.get("write")
        if not isinstance(expected_type, str) or expected_type not in CANONICAL_AGENT_TYPES:
            raise GuardDeny("invalid expected_agent_type")
        if not isinstance(isolation, str) or isolation not in VALID_ISOLATIONS:
            raise GuardDeny("invalid isolation")
        if not isinstance(raw_write, list):
            raise GuardDeny("write must be a list")

        grants = [_parse_grant(g) for g in raw_write]
        if expected_type == "carik-brain-read" and grants:
            raise GuardDeny("read brain must have empty write[]")
        if expected_type == "carik-brain-write" and not grants:
            raise GuardDeny("write brain must have non-empty write[]")

        for g in grants:
            for other_bid, other_g in all_grants:
                if other_bid != brain_id and _grants_overlap(g, other_g):
                    raise GuardDeny("overlapping write grants across brains")
            all_grants.append((brain_id, g))

        parsed_brains[brain_id] = {
            "expected_agent_type": expected_type,
            "isolation": isolation,
            "grants": grants,
        }

    return digest, parsed_brains


def _validate_agent_map(
    amap_bytes: bytes,
    *,
    run_id: str,
    session_id: str,
    expected_roster_sha256: str,
    brains: dict[str, dict[str, object]],
    project_root: Path,
) -> tuple[dict[str, int], dict[str, dict[str, object]]]:
    amap = _parse_json_object(amap_bytes)
    required_keys = {
        "schema_version",
        "run_id",
        "session_id",
        "roster_sha256",
        "current_attempts",
        "used_agent_ids",
        "bindings",
    }
    if set(amap.keys()) != required_keys:
        raise GuardDeny("unexpected agent-map schema")
    if not (_is_int(amap["schema_version"]) and amap["schema_version"] == 1):
        raise GuardDeny("invalid agent-map schema_version")
    if amap["run_id"] != run_id or amap["session_id"] != session_id:
        raise GuardDeny("agent-map run_id/session_id mismatch")

    recorded_hash = amap["roster_sha256"]
    if not isinstance(recorded_hash, str) or len(recorded_hash) != 64:
        raise GuardDeny("invalid roster_sha256")
    if not hmac.compare_digest(recorded_hash.lower(), expected_roster_sha256.lower()):
        raise GuardDeny("roster_sha256 mismatch")

    raw_attempts = amap["current_attempts"]
    if not isinstance(raw_attempts, dict):
        raise GuardDeny("invalid current_attempts")
    current_attempts: dict[str, int] = {}
    for bid, att in raw_attempts.items():
        if bid not in brains or not _is_int(att) or att < 1:
            raise GuardDeny("invalid attempt entry")
        current_attempts[bid] = att

    raw_used = amap["used_agent_ids"]
    if not isinstance(raw_used, list):
        raise GuardDeny("invalid used_agent_ids")
    used_set: set[str] = set()
    for uid in raw_used:
        if not _is_safe_opaque(uid) or uid in used_set:
            raise GuardDeny("invalid or duplicate used_agent_ids entry")
        used_set.add(uid)

    raw_bindings = amap["bindings"]
    if not isinstance(raw_bindings, dict):
        raise GuardDeny("invalid bindings")

    worktrees_cache: set[Path] | None = None
    active_by_brain: dict[str, str] = {}
    active_writers: list[tuple[str, str, Path]] = []
    validated_bindings: dict[str, dict[str, object]] = {}

    for aid, b in raw_bindings.items():
        if not _is_safe_opaque(aid) or aid not in used_set or not isinstance(b, dict):
            raise GuardDeny("invalid binding key or missing from used_agent_ids")
        bid = b.get("brain_id")
        attempt = b.get("attempt")
        b_type = b.get("agent_type")
        b_iso = b.get("isolation")
        b_status = b.get("status")
        ws_raw = b.get("workspace_root")

        if not isinstance(bid, str) or bid not in brains:
            raise GuardDeny("binding references unknown brain_id")
        if not isinstance(attempt, int) or not _is_int(attempt) or attempt < 1:
            raise GuardDeny("invalid binding attempt")
        if b_type != brains[bid]["expected_agent_type"]:
            raise GuardDeny("binding agent_type mismatch")
        if not isinstance(b_iso, str) or b_iso != brains[bid]["isolation"]:
            raise GuardDeny("binding isolation mismatch")
        if not isinstance(b_status, str) or b_status not in VALID_STATUSES:
            raise GuardDeny("invalid binding status")

        ws_resolved: Path | None = None
        if b_status == "ACTIVE":
            if bid in active_by_brain:
                raise GuardDeny("duplicate ACTIVE binding for brain")
            if current_attempts.get(bid) != attempt:
                raise GuardDeny("ACTIVE binding attempt does not match current_attempts")
            active_by_brain[bid] = aid

            if b_iso == "worktree" and worktrees_cache is None:
                worktrees_cache = _list_registered_worktrees(project_root)
            ws_resolved = _validate_workspace_root(
                ws_raw,
                b_iso,
                project_root,
                worktrees_cache if worktrees_cache is not None else set(),
            )
            if b_type == "carik-brain-write":
                active_writers.append((bid, b_iso, ws_resolved))

        validated_bindings[aid] = {
            "brain_id": bid,
            "attempt": attempt,
            "agent_type": b_type,
            "isolation": b_iso,
            "workspace_root_raw": ws_raw,
            "workspace_root": ws_resolved,
            "status": b_status,
        }

    if len(active_writers) > 1:
        seen_roots: set[Path] = set()
        for _bid, b_iso, ws_root in active_writers:
            if b_iso != "worktree":
                raise GuardDeny("multiple ACTIVE writers require worktree isolation")
            if ws_root in seen_roots:
                raise GuardDeny("multiple ACTIVE writers share the same worktree root")
            seen_roots.add(ws_root)

    return current_attempts, validated_bindings


def _is_reserved_rel_path(rel_parts: tuple[str, ...]) -> bool:
    norm = tuple(_norm_case(p) for p in rel_parts)
    if norm in RESERVED_EXACT:
        return True
    for prefix in RESERVED_PREFIXES:
        if len(norm) >= len(prefix) and norm[: len(prefix)] == prefix:
            return True
    return False


def _safe_expanduser(raw: str) -> str:
    if raw == "~" or raw.startswith("~/"):
        return os.path.expanduser(raw)
    if raw.startswith("~"):
        try:
            expanded = os.path.expanduser(raw)
            if expanded != raw:
                return expanded
        except (RuntimeError, KeyError):
            pass
    return raw


def _strip_data_firmlink(path_s: str) -> str:
    norm = posixpath.normpath(path_s.replace("\\", "/"))
    low = norm.casefold()
    prefix = DATA_FIRMLINK_PREFIX.casefold()
    if low == prefix:
        return "/"
    if low.startswith(prefix + "/"):
        return norm[len(DATA_FIRMLINK_PREFIX):]
    return norm


def _is_contracts_abs_path(abs_path: str, project_root: Path) -> bool:
    norm = posixpath.normpath(abs_path.replace("\\", "/"))
    contracts_norm = tuple(_norm_case(p) for p in CONTRACTS_REL_PARTS)
    for cand in (norm, _strip_data_firmlink(norm)):
        parts = tuple(_norm_case(p) for p in cand.split("/") if p)
        for idx in range(len(parts) - len(contracts_norm) + 1):
            if parts[idx : idx + len(contracts_norm)] == contracts_norm:
                return True
        for root_base in (str(project_root), os.path.realpath(str(project_root))):
            contracts_root = posixpath.normpath(
                posixpath.join(root_base.replace("\\", "/"), *CONTRACTS_REL_PARTS)
            )
            c_low = _norm_case(cand)
            r_low = _norm_case(contracts_root)
            if c_low == r_low or c_low.startswith(r_low + "/"):
                return True
    return False


def _path_touches_contracts(raw_path: str, project_root: Path, cwd: Path | None = None) -> bool:
    cleaned = raw_path.strip().strip("'\"")
    if not cleaned:
        return False
    base = cwd if cwd is not None else project_root
    expanded = (
        cleaned.replace("${CLAUDE_PROJECT_DIR}", str(project_root))
        .replace("$CLAUDE_PROJECT_DIR", str(project_root))
        .replace("${AGENT_PROJECT_DIR}", str(project_root))
        .replace("$AGENT_PROJECT_DIR", str(project_root))
        .replace("${PWD}", str(base))
        .replace("$PWD", str(base))
        .replace("${HOME}", _safe_expanduser("~"))
        .replace("$HOME", _safe_expanduser("~"))
    )
    expanded = _safe_expanduser(expanded).replace("\\", "/")
    joined = expanded if expanded.startswith("/") else posixpath.join(str(base).replace("\\", "/"), expanded)
    lexical = posixpath.normpath(joined)
    if _is_contracts_abs_path(lexical, project_root):
        return True
    try:
        resolved = os.path.realpath(lexical)
    except OSError:
        return False
    return _is_contracts_abs_path(resolved, project_root)


def _shell_touches_contracts(command: str, project_root: Path, cwd: Path | None = None, _depth: int = 0) -> bool:
    if _depth > 3 or not command:
        return False
    cur_dir = cwd if cwd is not None else project_root
    for raw_seg in SHELL_SEGMENT_SPLIT.split(command):
        seg = raw_seg.strip()
        if not seg:
            continue
        for r_target in SHELL_REDIRECT_RE.findall(seg):
            if not r_target.startswith("&") and _path_touches_contracts(r_target, project_root, cur_dir):
                return True
        try:
            tokens = shlex.split(seg)
        except ValueError:
            tokens = seg.split()
        if not tokens:
            continue
        head = os.path.basename(tokens[0])
        if head in ("cd", "pushd"):
            dest = next((t for t in tokens[1:] if t != "--" and not t.startswith("-")), "")
            if dest:
                if _path_touches_contracts(dest, project_root, cur_dir):
                    return True
                exp = (
                    dest.strip("'\"")
                    .replace("${CLAUDE_PROJECT_DIR}", str(project_root))
                    .replace("$CLAUDE_PROJECT_DIR", str(project_root))
                    .replace("${AGENT_PROJECT_DIR}", str(project_root))
                    .replace("$AGENT_PROJECT_DIR", str(project_root))
                    .replace("${PWD}", str(cur_dir))
                    .replace("$PWD", str(cur_dir))
                    .replace("${HOME}", _safe_expanduser("~"))
                    .replace("$HOME", _safe_expanduser("~"))
                )
                exp = _safe_expanduser(exp).replace("\\", "/")
                if "$" not in exp and "`" not in exp:
                    nxt = exp if exp.startswith("/") else posixpath.join(str(cur_dir).replace("\\", "/"), exp)
                    try:
                        cur_dir = Path(os.path.realpath(posixpath.normpath(nxt)))
                    except OSError:
                        cur_dir = Path(posixpath.normpath(nxt))
            continue
        if head in ("sh", "bash", "zsh", "dash"):
            for idx, tok in enumerate(tokens[1:], start=1):
                if tok == "--":
                    break
                if re.fullmatch(r"-[A-Za-z]*c", tok) and idx + 1 < len(tokens):
                    if _shell_touches_contracts(tokens[idx + 1], project_root, cur_dir, _depth=_depth + 1):
                        return True
                    break
        elif head == "eval":
            eval_args = [t for t in tokens[1:] if t != "--"]
            if eval_args and _shell_touches_contracts(" ".join(eval_args), project_root, cur_dir, _depth=_depth + 1):
                return True
        for tok in tokens[1:]:
            if tok == "--":
                continue
            cand_list = [tok]
            if "=" in tok:
                cand_list.append(tok.split("=", 1)[1])
            for raw_cand in cand_list:
                cleaned = re.sub(r"^(?:\d*>>?|<|&>>?|>\||>&)", "", raw_cand.strip().strip("'\""))
                if cleaned and _path_touches_contracts(cleaned, project_root, cur_dir):
                    return True
    return False


def _check_delegated_contracts_access(tool_name: str, tool_input: dict[str, object], project_root: Path) -> None:
    """Block any delegated actor from touching .agents/sessions/contracts/ via canonical,
    non-canonical, symlinked, or cd-rebased paths."""
    base_keys = ("file_path", "path", "target_file", "TargetFile", "destination", "notebook_path")
    keys = (
        base_keys
        if ("replacement" in tool_input or any(isinstance(tool_input.get(k), str) and str(tool_input.get(k)).strip() for k in base_keys))
        else base_keys + ("target",)
    )
    for key in keys:
        val = tool_input.get(key)
        if isinstance(val, str) and val.strip() and _path_touches_contracts(val, project_root):
            raise GuardDeny("delegated actor may not touch .agents/sessions/contracts/")
    if tool_name.lower() == "apply_patch":
        for key in ("patch", "input", "diff", "content"):
            val = tool_input.get(key)
            if isinstance(val, str) and val:
                for match in PATCH_PATH_RE.finditer(val):
                    raw_p = (match.group(1) or match.group(2) or "").strip()
                    if raw_p and _path_touches_contracts(raw_p, project_root):
                        raise GuardDeny("delegated actor may not touch .agents/sessions/contracts/")
    command = tool_input.get("command")
    if isinstance(command, str) and command and _shell_touches_contracts(command, project_root):
        raise GuardDeny("delegated actor may not touch .agents/sessions/contracts/")


def _check_write_target(
    file_path: object,
    ws_root: Path,
    grants: list[tuple[tuple[str, ...], bool]],
) -> None:
    if not isinstance(file_path, str) or not file_path or "\x00" in file_path:
        raise GuardDeny("missing or invalid file_path")
    if not os.path.isabs(file_path) or file_path.endswith("/") or "//" in file_path:
        raise GuardDeny("relative or non-canonical file_path rejected")

    raw_path = Path(file_path)
    if ".." in raw_path.parts or "." in raw_path.parts:
        raise GuardDeny("dot segment in file_path rejected")

    # Strict lexical containment of the actual submitted absolute tool path under canonical ws_root
    try:
        rel_parts = raw_path.relative_to(ws_root).parts
    except ValueError as exc:
        raise GuardDeny("target lexically outside canonical workspace_root") from exc

    if not rel_parts:
        raise GuardDeny("target outside assigned workspace_root")

    if _is_reserved_rel_path(rel_parts):
        raise GuardDeny("target is a reserved control path")

    # Component-walk under ws_root: deny symlinks, dangling symlinks, hardlinks, wrong types
    cur = ws_root
    last_idx = len(rel_parts) - 1
    for idx, part in enumerate(rel_parts):
        if part in ("", ".", ".."):
            raise GuardDeny("non-canonical target component")
        cur = cur / part
        try:
            st = os.lstat(cur)
        except FileNotFoundError:
            break
        except OSError as exc:
            raise GuardDeny("target lstat failed") from exc

        if stat.S_ISLNK(st.st_mode):
            raise GuardDeny("symlink encountered in target path")
        if idx < last_idx:
            if not stat.S_ISDIR(st.st_mode):
                raise GuardDeny("non-directory intermediate component")
        else:
            if not stat.S_ISREG(st.st_mode):
                raise GuardDeny("existing target is not a regular file")
            if st.st_nlink > 1:
                raise GuardDeny("hardlinked target denied")

    # Resolved containment of the actual submitted tool path
    resolved_target = Path(os.path.realpath(file_path))
    try:
        resolved_rel = resolved_target.relative_to(ws_root).parts
    except ValueError as exc:
        raise GuardDeny("resolved target escapes workspace_root") from exc
    if resolved_rel != rel_parts:
        raise GuardDeny("resolved target differs from lexical target")

    # Positive grant matching: trailing '/' = directory descendants only; no trailing '/' = exact file only
    for grant_parts, is_dir in grants:
        if is_dir:
            if len(rel_parts) > len(grant_parts) and rel_parts[: len(grant_parts)] == grant_parts:
                return
        else:
            if rel_parts == grant_parts:
                return

    raise GuardDeny("target not covered by write grants")


def _check_coordinator_spawn(
    tool_input: dict[str, object],
    brains: dict[str, dict[str, object]],
) -> None:
    subagent_type = tool_input.get("subagent_type")
    if subagent_type not in CANONICAL_AGENT_TYPES:
        raise GuardDeny("coordinator spawn requires canonical Carik agent_type")
    prompt = tool_input.get("prompt")
    if not isinstance(prompt, str):
        raise GuardDeny("coordinator spawn requires string prompt")
    match = BRAIN_PROMPT_RE.match(prompt)
    if not match:
        raise GuardDeny("coordinator spawn prompt missing [brain:<id>] prefix")
    brain_id = match.group(1)
    if brain_id not in brains:
        raise GuardDeny("coordinator spawn references unknown brain_id")
    spec = brains[brain_id]
    if subagent_type != spec["expected_agent_type"]:
        raise GuardDeny("coordinator spawn subagent_type mismatch")
    expected_iso = spec["isolation"]
    req_iso = tool_input.get("isolation")
    if expected_iso == "worktree":
        if req_iso != "worktree":
            raise GuardDeny("coordinator spawn missing required worktree isolation")
    else:
        if req_iso not in (None, "none"):
            raise GuardDeny("coordinator spawn unexpected isolation for none brain")


def _active_run(raw: bytes, session_id: str) -> str | None:
    selector = _parse_json_object(raw)
    if set(selector) != {"schema_version", "session_id", "run_id", "phase"}:
        raise GuardDeny("unexpected selector schema")
    if not (_is_int(selector["schema_version"]) and selector["schema_version"] == 1):
        raise GuardDeny("invalid selector schema_version")
    if selector["session_id"] != session_id:
        raise GuardDeny("selector session_id mismatch")
    run_id = selector["run_id"]
    if not isinstance(run_id, str) or not _is_safe_path_id(run_id):
        raise GuardDeny("invalid selector run_id")
    if selector["phase"] == "CLOSED":
        return None
    if selector["phase"] != "ACTIVE":
        raise GuardDeny("invalid selector phase")
    return run_id


def _broken_session(actor: str, tool: str, session_id: str) -> int:
    if actor != "coordinator":
        raise GuardDeny("unverifiable managed session")
    message = ("Stale session selector. After confirming all agents have exited, run: "
               f"rm -- .agents/sessions/runs/.claude-sessions/{session_id}.json")
    print(message, file=sys.stderr)
    if tool in COORDINATOR_PASSTHROUGH_TOOLS:
        return 0
    raise GuardDeny(message)


def evaluate(stdin_text: str) -> int:
    payload = _parse_json_object(stdin_text)

    if payload.get("hook_event_name") != "PreToolUse":
        raise GuardDeny("hook_event_name must be PreToolUse")
    tool_name = payload.get("tool_name")
    if not isinstance(tool_name, str) or not tool_name.strip():
        raise GuardDeny("missing tool_name")
    tool_input = payload.get("tool_input")
    if not isinstance(tool_input, dict):
        raise GuardDeny("tool_input must be an object")

    session_id = payload.get("session_id")
    if not isinstance(session_id, str) or not _is_safe_path_id(session_id):
        raise GuardDeny("invalid session_id")

    has_id = "agent_id" in payload
    has_type = "agent_type" in payload
    if not has_id and not has_type:
        actor = "coordinator"
        agent_id = ""
        agent_type = ""
    elif has_id and has_type:
        agent_id = payload["agent_id"]
        agent_type = payload["agent_type"]
        if not isinstance(agent_id, str) or not (_is_safe_opaque(agent_id) and _is_safe_opaque(agent_type)):
            raise GuardDeny("malformed agent_id or agent_type")
        actor = "managed"
    else:
        raise GuardDeny("half-identity rejected")

    project_root = _resolve_project_root()

    if actor == "managed":
        _check_delegated_contracts_access(tool_name, tool_input, project_root)

    # Routing-only session selector
    sel_bytes = _read_regular_under(
        project_root,
        (".agents", "sessions", "runs", ".claude-sessions", f"{session_id}.json"),
    )
    if sel_bytes is None:
        if actor == "coordinator":
            return 0
        if agent_type in CANONICAL_AGENT_TYPES:
            raise GuardDeny("canonical Carik agent outside active managed session")
        return 0

    try:
        run_id = _active_run(sel_bytes, session_id)
    except GuardDeny:
        return _broken_session(actor, tool_name, session_id)
    if run_id is None:
        if actor == "coordinator":
            return 0
        if agent_type in CANONICAL_AGENT_TYPES:
            raise GuardDeny("canonical Carik agent in CLOSED session")
        return 0

    # Keep both physical path checks outside the stale-content recovery boundary.
    roster_bytes = _read_regular_under(
        project_root,
        (".agents", "sessions", "runs", run_id, "claude-roster.json"),
    )
    amap_bytes = _read_regular_under(
        project_root,
        (".agents", "sessions", "runs", run_id, "agent-map.json"),
    )
    if roster_bytes is None or amap_bytes is None:
        return _broken_session(actor, tool_name, session_id)

    try:
        roster_sha256, brains = _validate_roster(roster_bytes, run_id, session_id)
        current_attempts, bindings = _validate_agent_map(
            amap_bytes,
            run_id=run_id,
            session_id=session_id,
            expected_roster_sha256=roster_sha256,
            brains=brains,
            project_root=project_root,
        )
    except GuardDeny:
        return _broken_session(actor, tool_name, session_id)

    if actor == "coordinator":
        if tool_name in COORDINATOR_PASSTHROUGH_TOOLS:
            return 0
        if tool_name in SPAWN_TOOLS:
            _check_coordinator_spawn(tool_input, brains)
            return 0
        raise GuardDeny("unrecognized coordinator tool")

    # Managed actor inside active managed session
    if tool_name in HARD_DENY_MANAGED_TOOLS:
        raise GuardDeny("tool hard-denied for managed actor")
    if tool_name not in WRITE_TOOLS:
        raise GuardDeny("unsupported tool for managed actor")
    if agent_type not in CANONICAL_AGENT_TYPES:
        raise GuardDeny("unknown agent_type inside active managed session")
    if agent_type == "carik-brain-read":
        raise GuardDeny("carik-brain-read denied write access")

    binding = bindings.get(agent_id)
    if binding is None:
        raise GuardDeny("unbound agent_id")
    if binding["status"] != "ACTIVE":
        raise GuardDeny("binding is not ACTIVE")
    if binding["agent_type"] != agent_type:
        raise GuardDeny("binding agent_type mismatch")
    brain_id = cast(str, binding["brain_id"])
    if binding["attempt"] != current_attempts.get(brain_id):
        raise GuardDeny("stale attempt")

    ws_root = binding["workspace_root"]
    if not isinstance(ws_root, Path):
        raise GuardDeny("missing resolved workspace_root")

    _check_write_target(
        tool_input.get("file_path"),
        ws_root,
        cast(list[tuple[tuple[str, ...], bool]], brains[brain_id]["grants"]),
    )
    return 0


def main() -> int:
    try:
        return evaluate(sys.stdin.read())
    except Exception:
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
