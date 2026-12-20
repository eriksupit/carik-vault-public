#!/usr/bin/env python3
"""Deterministic Incident Control Registry and Dual-Protocol Gate.

Modes:
  PreToolUse: Exit code 2 on prohibited actions or malformed records, redacted
              diagnostic on stderr. Read-only tools remain allowed on GateError
              so corruption can be inspected without self-lockout.
  Stop:       Class B advisory only: a matched stop token or registry error
              prints a redacted diagnostic on stderr and exits 0 without a
              block decision (CARIK-CHARTER.md:21).

Honest limit (RT-M4): N1 shell-command write detection is best-effort lexical
analysis; physical OS sandbox write boundaries remain the deterministic fence.
"""
from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import posixpath
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent.parent
RAW_ROOT = Path(os.path.abspath(Path(__file__).parent.parent.parent))
INCIDENTS_DIR = ROOT / ".agents" / "incidents"
INCIDENT_PATTERN = re.compile(r"^INC-\d{4}-[\w-]+\.md$")
INCIDENT_PATTERN_CI = re.compile(r"^INC-\d{4}-[\w-]+\.md$", re.IGNORECASE)

VALID_STATUSES = frozenset({"active", "closed", "archived"})
INERT_TRIGGER_CLASSES = frozenset({"rule_only", "stop_token"})
COMMAND_CLASSES = frozenset({"pre_tool_command", "bash_command"})
PATH_CLASSES = frozenset({"pre_tool_path", "file_path"})
CHECK_CLASSES = frozenset({"pre_tool_check"})
ENFORCING_CLASSES = COMMAND_CLASSES | PATH_CLASSES | CHECK_CLASSES
ALL_TRIGGER_CLASSES = INERT_TRIGGER_CLASSES | ENFORCING_CLASSES

READ_ONLY_TOOLS = frozenset({
    "Read", "Grep", "Glob", "read_file", "view_file",
    "grep_search", "find_by_name", "list_dir",
})

CHECK_ID_RE = re.compile(r"[a-z0-9][a-z0-9-]{2,47}")
CHECK_FILE_RE = re.compile(r"[a-z0-9][a-z0-9-]{2,47}\.py")
CHECK_ON_TOOL_ALLOWED = ("Write", "Edit", "MultiEdit", "NotebookEdit", "apply_patch")
CHECKS_REL_PARTS = (".agents", "hooks", "checks")
CHECK_TIMEOUT_SECONDS = 5.0
CHECK_AGGREGATE_BUDGET_SECONDS = 15.0
CHECK_POST_IMAGE_CAP_BYTES = 1024 * 1024
CHECK_FILE_MAX_BYTES = 256 * 1024
EDIT_FAMILY_TOOLS = frozenset({"Edit", "MultiEdit", "NotebookEdit"})
CHECK_ENV = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}

MIN_PREDICATE_LEN = 6
GENERIC_COMMAND_TOKENS = frozenset({
    "git", "python", "python3", "bash", "sh", "rm", "cp", "mv", "cat", "ls",
})
MAINTENANCE_PROBES = (
    ".agents/Incidents.md",
    ".agents/incidents/",
    ".agents/incidents/INC-0001-example.md",
    ".agents/incidents/2026-12-12--session/INC-0001-example.md",
    ".agents/incidents/2026-12-12--session/INDEX.md",
    ".agents/incidents/archive/INC-0001-example.md",
    ".agents/hooks/checks/",
    ".agents/hooks/checks/example-check.py",
    ".agents/hooks/checks/.gitkeep",
)
_SHELL_SEGMENT_SPLIT = re.compile(r"&&|\|\||;|\||\n")
_HARMLESS_REDIR_RE = re.compile(r"(?:\b\d+)?(?:>>?\s*/dev/null\b|>&\d+)|&>\s*/dev/null\b")
_SHELL_MUTATOR_RE = re.compile(
    r"(?:>>?|\b(?:tee|rm|mv|cp|touch|mkdir|ln|chmod|chown|truncate|dd|install)\b|"
    r"\bsed\s+-[^\s]*i|\bperl\s+-[^\s]*i|\bgit\s+(?:checkout|restore|rm|mv)\b|"
    r"\b(?:python3?|perl|ruby|node|bash|sh|zsh)\s+-[^\s]*[ce]\b)"
)
_SHA256_HEX_RE = re.compile(r"^[0-9a-fA-F]{64}$")


class GateError(ValueError):
    """Redacted validation or registry error."""

    def __init__(self, error_class: str, inc_id: Optional[str] = None, path: Optional[str] = None) -> None:
        self.error_class = error_class
        self.inc_id = inc_id
        self.path = path
        super().__init__(error_class)


def _derive_id(filename: str) -> str:
    return filename[:8]


def _unquote(raw: str) -> str:
    s = raw.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ("'", '"'):
        return s[1:-1]
    return s


def parse_simple_yaml(text: str) -> Dict[str, Any]:
    """Parse minimal YAML frontmatter without external dependencies."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise ValueError("missing opening frontmatter delimiter")

    end_idx = -1
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end_idx = i
            break

    if end_idx == -1:
        raise ValueError("missing closing frontmatter delimiter")

    data: Dict[str, Any] = {}
    current_parent: Optional[str] = None

    for raw_line in lines[1:end_idx]:
        line = raw_line.rstrip()
        if not line or line.strip().startswith("#"):
            continue

        indent = len(line) - len(line.lstrip(" "))
        if "\t" in line[: len(line) - len(line.lstrip())]:
            raise ValueError("tab indentation")
        stripped = line.strip()

        if ":" not in stripped:
            raise ValueError("malformed frontmatter line")

        key, raw_val = stripped.split(":", 1)
        key = key.strip()
        if not key:
            raise ValueError("empty key")
        val = _unquote(raw_val)

        if indent == 0:
            if key in data:
                raise ValueError("duplicate key")
            if not raw_val.strip():
                current_parent = key
                data[key] = {}
            else:
                current_parent = None
                data[key] = val
        elif indent > 0 and current_parent and isinstance(data.get(current_parent), dict):
            if key in data[current_parent]:
                raise ValueError("duplicate nested key")
            data[current_parent][key] = val
        else:
            raise ValueError("unexpected indentation")

    return data


def _read_check_bytes(check_id: str) -> Optional[bytes]:
    """Return the exact bytes of ROOT/.agents/hooks/checks/<check_id>.py, or None when unavailable.

    Pinned descriptor walk: ROOT is opened O_DIRECTORY, each of `.agents`, `hooks`, `checks` is opened
    relative to its parent descriptor with O_DIRECTORY | O_NOFOLLOW, and the leaf is opened relative to
    the checks descriptor with O_NOFOLLOW, verified S_ISREG, and read bounded to CHECK_FILE_MAX_BYTES.
    No pathname is ever re-resolved, so a parent or leaf swapped for a symlink fails closed. The caller
    executes these bytes from a private snapshot, never the live pathname."""
    if not CHECK_ID_RE.fullmatch(check_id):
        return None
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    dir_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    fds: List[int] = []
    try:
        fds.append(os.open(str(ROOT), dir_flags))
        for part in CHECKS_REL_PARTS:
            fds.append(os.open(part, dir_flags | nofollow, dir_fd=fds[-1]))
        leaf = os.open(check_id + ".py", os.O_RDONLY | nofollow | getattr(os, "O_NONBLOCK", 0), dir_fd=fds[-1])
        fds.append(leaf)
        info = os.fstat(leaf)
        if not stat.S_ISREG(info.st_mode) or info.st_size > CHECK_FILE_MAX_BYTES:
            return None
        chunks: List[bytes] = []
        total = 0
        while True:
            chunk = os.read(leaf, 65536)
            if not chunk:
                break
            total += len(chunk)
            if total > CHECK_FILE_MAX_BYTES:
                return None
            chunks.append(chunk)
        return b"".join(chunks)
    except OSError:
        return None
    finally:
        for fd in reversed(fds):
            try:
                os.close(fd)
            except OSError:
                pass


def _lint_enforcing_predicate(
    trigger_class: str,
    pred: Dict[str, Any],
    inc_id: str,
    rel_path: Optional[str] = None,
    *,
    verify_check_file: bool = False,
) -> None:
    """Reject overly broad, generic, or self-matching enforcing predicates."""
    if trigger_class in CHECK_CLASSES:
        check_id = pred.get("check", "")
        if not isinstance(check_id, str) or not CHECK_ID_RE.fullmatch(check_id):
            raise GateError("corrupted-record", inc_id, rel_path)
        on_tool = pred.get("on_tool")
        if on_tool is not None:
            tokens = on_tool.split("|") if isinstance(on_tool, str) else [""]
            if any(tok not in CHECK_ON_TOOL_ALLOWED for tok in tokens):
                raise GateError("corrupted-record", inc_id, rel_path)
        if verify_check_file and _read_check_bytes(check_id) is None:
            raise GateError("corrupted-record", inc_id, rel_path)
    elif trigger_class in COMMAND_CLASSES:
        tok = pred.get("token", "")
        if len(tok) < MIN_PREDICATE_LEN or tok.strip() in GENERIC_COMMAND_TOKENS:
            raise GateError("corrupted-record", inc_id, rel_path)
        if ".agents/incidents" in tok or ".agents/Incidents.md" in tok or ".agents/hooks/checks" in tok:
            raise GateError("corrupted-record", inc_id, rel_path)
        for probe in (".agents/Incidents.md", ".agents/incidents/INC-0001-example.md", ".agents/hooks/checks/example-check.py"):
            if tok in probe:
                raise GateError("corrupted-record", inc_id, rel_path)
    elif trigger_class in PATH_CLASSES:
        for key, val in pred.items():
            if len(val) < MIN_PREDICATE_LEN:
                raise GateError("corrupted-record", inc_id, rel_path)
            if ".agents/incidents" in val or ".agents/Incidents.md" in val or ".agents/hooks/checks" in val:
                raise GateError("corrupted-record", inc_id, rel_path)
            for probe in MAINTENANCE_PROBES:
                if key == "token" and val in probe:
                    raise GateError("corrupted-record", inc_id, rel_path)
                if key == "glob" and fnmatch.fnmatchcase(probe, val):
                    raise GateError("corrupted-record", inc_id, rel_path)


def _validate_record(
    meta: Dict[str, Any],
    filename: str,
    rel_path: Optional[str] = None,
    *,
    verify_check_file: bool = False,
) -> Dict[str, Any]:
    inc_id = _derive_id(filename)

    status = meta.get("status")
    if not isinstance(status, str) or status not in VALID_STATUSES:
        raise GateError("corrupted-record", inc_id, rel_path)

    trigger_class = meta.get("trigger_class")
    if not isinstance(trigger_class, str) or trigger_class not in ALL_TRIGGER_CLASSES:
        raise GateError("corrupted-record", inc_id, rel_path)

    has_pred = "activation_predicate" in meta
    if trigger_class == "rule_only":
        if has_pred:
            raise GateError("corrupted-record", inc_id, rel_path)
        return {
            "id": inc_id,
            "status": status,
            "trigger_class": trigger_class,
            "activation_predicate": {},
            "path": rel_path,
        }

    pred = meta.get("activation_predicate")
    if not isinstance(pred, dict) or not pred:
        raise GateError("corrupted-record", inc_id, rel_path)

    if trigger_class in COMMAND_CLASSES or trigger_class == "stop_token":
        if set(pred.keys()) != {"token"}:
            raise GateError("corrupted-record", inc_id, rel_path)
        tok = pred.get("token")
        if not isinstance(tok, str) or not tok:
            raise GateError("corrupted-record", inc_id, rel_path)
    elif trigger_class == "pre_tool_path":
        if not set(pred.keys()).issubset({"token", "glob"}) or len(pred) != 1:
            raise GateError("corrupted-record", inc_id, rel_path)
        for v in pred.values():
            if not isinstance(v, str) or not v:
                raise GateError("corrupted-record", inc_id, rel_path)
    elif trigger_class in CHECK_CLASSES:
        keys = set(pred.keys())
        if not ({"check"} <= keys <= {"check", "on_tool"}):
            raise GateError("corrupted-record", inc_id, rel_path)
        for v in pred.values():
            if not isinstance(v, str) or not v:
                raise GateError("corrupted-record", inc_id, rel_path)
    elif trigger_class == "file_path":
        if not set(pred.keys()).issubset({"token", "glob"}) or not pred:
            raise GateError("corrupted-record", inc_id, rel_path)
        for v in pred.values():
            if not isinstance(v, str) or not v:
                raise GateError("corrupted-record", inc_id, rel_path)

    if trigger_class in ENFORCING_CLASSES:
        _lint_enforcing_predicate(
            trigger_class,
            pred,
            inc_id,
            rel_path,
            verify_check_file=verify_check_file and status == "active",
        )

    return {
        "id": inc_id,
        "status": status,
        "trigger_class": trigger_class,
        "activation_predicate": pred,
        "path": rel_path,
    }


def iter_incident_files(incidents_dir: Path) -> List[Path]:
    """Scan flat top-level INC-NNNN-*.md and 1-level session subfolders, skipping archive/ and symlinks."""
    if not incidents_dir.exists() and not incidents_dir.is_symlink():
        return []
    if incidents_dir.is_symlink() or not incidents_dir.is_dir():
        raise GateError("registry-error")

    try:
        top_entries = sorted(incidents_dir.iterdir(), key=lambda p: p.name)
    except OSError as exc:
        raise GateError("registry-error") from exc

    found: List[Path] = []
    for entry in top_entries:
        if entry.is_symlink():
            continue
        if entry.is_file():
            if INCIDENT_PATTERN.match(entry.name):
                found.append(entry)
        elif entry.is_dir():
            if entry.name == "archive":
                continue
            try:
                sub_entries = sorted(entry.iterdir(), key=lambda p: p.name)
            except OSError as exc:
                raise GateError("registry-error") from exc
            for sub in sub_entries:
                if sub.is_symlink() or not sub.is_file():
                    continue
                if INCIDENT_PATTERN.match(sub.name):
                    found.append(sub)
    return found


def _collect_archive_candidates(incidents_dir: Path) -> Dict[str, List[Path]]:
    """Collect all regular non-symlink INC-NNNN-*.md candidate paths under archive/ (flat + 1-level)."""
    archive_dir = incidents_dir / "archive"
    if not archive_dir.exists() or archive_dir.is_symlink() or not archive_dir.is_dir():
        return {}
    by_id: Dict[str, List[Path]] = {}
    try:
        for entry in sorted(archive_dir.iterdir(), key=lambda p: p.name):
            if entry.is_symlink():
                continue
            if entry.is_file() and INCIDENT_PATTERN.match(entry.name):
                by_id.setdefault(_derive_id(entry.name), []).append(entry)
            elif entry.is_dir():
                for sub in sorted(entry.iterdir(), key=lambda p: p.name):
                    if not sub.is_symlink() and sub.is_file() and INCIDENT_PATTERN.match(sub.name):
                        by_id.setdefault(_derive_id(sub.name), []).append(sub)
    except OSError as exc:
        raise GateError("registry-error") from exc
    return by_id


def _read_regular_nofollow(path: Path) -> str:
    """Read a regular non-symlink UTF-8 file inside ROOT without following symlinks."""
    rel = path.relative_to(ROOT).as_posix()
    parts = tuple(p for p in rel.split("/") if p)
    if not _has_no_symlink_components(parts):
        raise OSError("symlink component detected")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    fd = os.open(str(path), flags)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise OSError("not a regular file")
        raw = stream.read()
    return raw.decode("utf-8-sig", errors="strict")


def _validate_inert_duplicate_member(
    path: Path,
    expected_id: str,
    *,
    require_archive_status: bool,
) -> Dict[str, Any]:
    """Strictly verify one side of a tolerated cross-location rule_only duplicate pair."""
    rel_path = path.relative_to(ROOT).as_posix()
    content = _read_regular_nofollow(path)
    meta = parse_simple_yaml(content)
    if set(meta.keys()) != {"id", "status", "trigger_class"}:
        raise ValueError("unexpected frontmatter keys for inert duplicate exception")
    if meta.get("id") != expected_id:
        raise ValueError("frontmatter id mismatch")
    if meta.get("trigger_class") != "rule_only":
        raise ValueError("duplicate exception is restricted to rule_only")
    rec = _validate_record(meta, path.name, rel_path)
    if require_archive_status and rec["status"] not in ("closed", "archived"):
        raise ValueError("archive copy must be closed or archived")
    return rec


def load_incidents() -> List[Dict[str, Any]]:
    """Load and validate non-archive INC-NNNN-*.md records with global ID uniqueness.

    Tolerates ONLY a tightly defined historical cross-location duplicate pair
    (1 non-archive + 1 archive copy, both strictly verified rule_only with matching
    frontmatter/filename ID, no activation_predicate, and archive status closed|archived),
    emitting one fixed redacted stderr warning per qualified ID and retaining only the
    non-archive record.
    """
    files = iter_incident_files(INCIDENTS_DIR)
    if not files:
        return []

    non_archive_by_id: Dict[str, List[Path]] = {}
    for entry in files:
        non_archive_by_id.setdefault(_derive_id(entry.name), []).append(entry)

    # Two non-archive files sharing an ID always fail closed (even if an archive copy also exists).
    for inc_id, entries in non_archive_by_id.items():
        if len(entries) > 1:
            raise GateError("registry-error", inc_id)

    archive_by_id = _collect_archive_candidates(INCIDENTS_DIR)
    incidents: List[Dict[str, Any]] = []
    warned_ids: set[str] = set()

    for entry in files:
        inc_id = _derive_id(entry.name)
        rel_path = entry.relative_to(ROOT).as_posix()
        arch_paths = archive_by_id.get(inc_id, [])

        if arch_paths:
            if len(arch_paths) != 1:
                raise GateError("registry-error", inc_id)
            try:
                non_arch_rec = _validate_inert_duplicate_member(
                    entry, inc_id, require_archive_status=False
                )
                _validate_inert_duplicate_member(
                    arch_paths[0], inc_id, require_archive_status=True
                )
            except Exception as exc:
                raise GateError("registry-error", inc_id) from exc
            if inc_id not in warned_ids:
                warned_ids.add(inc_id)
                sys.stderr.write(f"[incident-gate] warning [{inc_id}] (duplicate-inert-archive).\n")
            incidents.append(non_arch_rec)
            continue

        try:
            content = entry.read_text(encoding="utf-8-sig", errors="strict")
            meta = parse_simple_yaml(content)
        except Exception as exc:
            raise GateError("corrupted-record", inc_id, rel_path) from exc

        incidents.append(_validate_record(meta, entry.name, rel_path))

    return incidents


def _vault_bases() -> Tuple[str, ...]:
    """Return resolved ROOT plus unresolved lexical vault-root aliases that resolve to ROOT."""
    bases: List[str] = [str(ROOT), str(RAW_ROOT)]
    for var in ("CARIK_VAULT_ROOT", "CLAUDE_PROJECT_DIR", "AGENT_PROJECT_DIR"):
        raw = os.environ.get(var, "").strip()
        if not raw:
            continue
        cand = os.path.abspath(os.path.expanduser(raw))
        try:
            if Path(cand).resolve() == ROOT and cand not in bases:
                bases.append(cand)
        except OSError:
            continue
    return tuple(bases)


def _lexical_vault_rel(raw_path: str) -> Optional[str]:
    """Return lexical vault-relative POSIX path without following symlinks, or None if outside vault."""
    s = raw_path.strip()
    if not s:
        return None
    s = os.path.expanduser(s).replace("\\", "/")

    if s.startswith("/"):
        norm_p = posixpath.normpath(s)
        for base in _vault_bases():
            base_s = posixpath.normpath(base.replace("\\", "/"))
            if norm_p == base_s:
                return ""
            prefix = base_s.rstrip("/") + "/"
            if norm_p.startswith(prefix):
                return norm_p[len(prefix) :]
        return None

    rel_norm = posixpath.normpath(s)
    if rel_norm == ".":
        return ""
    if rel_norm == ".." or rel_norm.startswith("../"):
        return None
    return rel_norm


def _has_no_symlink_components(rel_parts: Tuple[str, ...]) -> bool:
    """Verify via lstat that no existing path component inside the vault is a symlink."""
    cur = ROOT
    for part in rel_parts:
        cur = cur / part
        try:
            st = os.lstat(cur)
        except FileNotFoundError:
            return True
        except OSError:
            return False
        if stat.S_ISLNK(st.st_mode):
            return False
    return True


def _is_incident_area_rel(rel: str) -> bool:
    parts = tuple(p.casefold() for p in rel.split("/") if p)
    return parts == (".agents", "incidents.md") or (
        len(parts) >= 3 and parts[0] == ".agents" and parts[1] == "incidents"
    )


def _is_checks_area_rel(rel: str) -> bool:
    """Return True for .agents/hooks/checks and anything beneath it (case-insensitive)."""
    parts = tuple(p.casefold() for p in rel.split("/") if p)
    return len(parts) >= 3 and parts[:3] == CHECKS_REL_PARTS


def _is_peer_mode() -> bool:
    """True when the harness exported CARIK_PEER_RUN (Tier 1 peer brain process)."""
    return bool(os.environ.get("CARIK_PEER_RUN", "").strip())


def _is_grant_store_rel(rel: str) -> bool:
    """Return True if path targets the grant store or Reference Monitor ledger (RT-H2)."""
    parts = tuple(p.casefold() for p in rel.split("/") if p)
    if len(parts) >= 2 and parts[0] == ".agents" and parts[1] == "approvals":
        return True
    if len(parts) >= 5 and parts[0] == ".agents" and parts[1] == "sessions" and parts[2] == "runs" and parts[4] == "monitor":
        return True
    return False


def _is_derived_index_rel(rel: str) -> bool:
    parts = tuple(p.casefold() for p in rel.split("/") if p)
    if parts == (".agents", "incidents.md"):
        return True
    return (
        len(parts) == 4
        and parts[0] == ".agents"
        and parts[1] == "incidents"
        and parts[2] != "archive"
        and parts[3] == "index.md"
    )


def _archive_record_id_from_rel(rel: str) -> Optional[str]:
    """If `rel` targets an INC-NNNN-*.md path under .agents/incidents/archive/ (case-insensitive), return its ID."""
    parts = tuple(p for p in rel.split("/") if p)
    if len(parts) >= 4 and parts[0].casefold() == ".agents" and parts[1].casefold() == "incidents" and parts[2].casefold() == "archive":
        if INCIDENT_PATTERN.match(parts[-1]):
            return _derive_id(parts[-1])
    return None


def _non_archive_record_id_from_rel(rel: str) -> Optional[str]:
    """If `rel` targets a flat or 1-level non-archive INC-NNNN-*.md path, return its ID."""
    parts = tuple(p for p in rel.split("/") if p)
    if len(parts) in (3, 4) and parts[0].casefold() == ".agents" and parts[1].casefold() == "incidents":
        if len(parts) == 4 and parts[2].casefold() == "archive":
            return None
        if INCIDENT_PATTERN.match(parts[-1]):
            return _derive_id(parts[-1])
    return None


def _preflight_duplicate_archive_create(rels: List[str]) -> None:
    """Deny case-aliased incident filenames and creating a new archive INC-NNNN-*.md when that ID exists in non-archive dir or same batch."""
    proposed_new_archive: List[Tuple[str, str]] = []
    proposed_new_non_archive_ids: set[str] = set()

    for rel in rels:
        fname = Path(rel).name
        if INCIDENT_PATTERN_CI.match(fname) and not INCIDENT_PATTERN.match(fname):
            raise GateError("noncanonical-incident-filename")
        disk_path = ROOT / rel
        if disk_path.exists() or disk_path.is_symlink():
            continue
        arch_id = _archive_record_id_from_rel(rel)
        if arch_id is not None:
            proposed_new_archive.append((arch_id, rel))
            continue
        live_id = _non_archive_record_id_from_rel(rel)
        if live_id is not None:
            proposed_new_non_archive_ids.add(live_id)

    if not proposed_new_archive:
        return

    for arch_id, _rel in proposed_new_archive:
        if arch_id in proposed_new_non_archive_ids:
            raise GateError("duplicate-archive-create", arch_id)

    existing_non_archive_ids = {_derive_id(p.name) for p in iter_incident_files(INCIDENTS_DIR)}
    for arch_id, _rel in proposed_new_archive:
        if arch_id in existing_non_archive_ids:
            raise GateError("duplicate-archive-create", arch_id)


def _has_owner_incident_grant(operation: str, target_rel: str, post_content: Optional[str]) -> bool:
    """Verify an explicit out-of-sandbox owner-approved grant with mandatory 64-hex content_sha256 (RT-H2, H2)."""
    if not isinstance(post_content, str):
        return False
    content_hash = hashlib.sha256(post_content.encode("utf-8")).hexdigest().lower()
    target_cf = posixpath.normpath(target_rel.replace("\\", "/")).casefold()

    # Test-only isolated grant file override (must still bind exact operation, target, and 64-hex content_sha256)
    grant_override = os.environ.get("CARIK_INCIDENT_GRANT_FILE", "").strip()
    if grant_override:
        gp = Path(grant_override)
        if gp.is_file() and not gp.is_symlink():
            try:
                data = json.loads(gp.read_text(encoding="utf-8"))
                grants = data if isinstance(data, list) else (data.get("grants", []) if isinstance(data, dict) else [])
                for g in grants:
                    if not isinstance(g, dict):
                        continue
                    exp_hash = g.get("content_sha256")
                    exp_target = g.get("target")
                    if (
                        g.get("operation") == operation
                        and isinstance(exp_target, str)
                        and posixpath.normpath(exp_target.replace("\\", "/")).casefold() == target_cf
                        and isinstance(exp_hash, str)
                        and _SHA256_HEX_RE.fullmatch(exp_hash)
                        and exp_hash.lower() == content_hash
                    ):
                        return True
            except Exception:
                return False
        return False

    # Production route: read ONLY out-of-sandbox Reference Monitor ledger events (`incident_grant_approved`)
    runs_dir = ROOT / ".agents" / "sessions" / "runs"
    if not runs_dir.is_dir() or runs_dir.is_symlink():
        return False
    try:
        for ledger in runs_dir.glob("*/monitor/ledger.jsonl"):
            if ledger.is_symlink() or not ledger.is_file():
                continue
            for line in ledger.read_text(encoding="utf-8", errors="ignore").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(rec, dict) or rec.get("event") != "incident_grant_approved":
                    continue
                exp_hash = rec.get("content_sha256")
                exp_target = rec.get("target")
                if (
                    rec.get("operation") == operation
                    and isinstance(exp_target, str)
                    and posixpath.normpath(exp_target.replace("\\", "/")).casefold() == target_cf
                    and isinstance(exp_hash, str)
                    and _SHA256_HEX_RE.fullmatch(exp_hash)
                    and exp_hash.lower() == content_hash
                ):
                    return True
    except OSError:
        return False
    return False


def _authorize_enforcing(operation: str, rel: str, post_image: Optional[str]) -> bool:
    """Authorize creating/editing an enforcing record whose post-image already passed
    _validate_record() and _lint_enforcing_predicate(). Solo: lint-gated, no grant.
    Peer mode (CARIK_PEER_RUN set): monitor-bound ledger grant required."""
    if not _is_peer_mode():
        return isinstance(post_image, str) and tuple(rel.split("/")[:2]) == (".agents", "incidents")
    return _has_owner_incident_grant(operation, rel, post_image)


def _segment_touches_protected(segment: str, cur_cwd: str) -> bool:
    """Return True if any normalized token in `segment` targets incident area or grant store (RT-M1, RT-M4)."""
    # Quick raw check after collapsing repeated slashes
    collapsed = re.sub(r"/+", "/", segment).casefold()
    if ".agents/incidents" in collapsed or ".agents/approvals" in collapsed or ".agents/hooks/checks" in collapsed:
        return True
    try:
        tokens = shlex.split(segment)
    except ValueError:
        tokens = segment.split()
    for raw_tok in tokens:
        tok = raw_tok.strip().strip("'\"")
        if not tok or tok.startswith("-"):
            continue
        # Strip leading redirection operators glued to path (e.g., >incidents/x.md)
        tok = re.sub(r"^(?:\d*>>?|<)", "", tok)
        if not tok:
            continue
        joined = tok if tok.startswith("/") else (f"{cur_cwd}/{tok}" if cur_cwd else tok)
        rel = _lexical_vault_rel(joined)
        if rel and (_is_incident_area_rel(rel) or _is_grant_store_rel(rel) or _is_checks_area_rel(rel)):
            return True
    return False


def _is_sterile_git_rm_cached_index(cleaned_seg: str, cur_cwd: str) -> bool:
    """Allow ONLY the exact non-destructive index-only `git rm --cached [--] .agents/Incidents.md`."""
    if ">" in cleaned_seg:
        return False
    try:
        tokens = shlex.split(cleaned_seg)
    except ValueError:
        return False
    if not tokens or os.path.basename(tokens[0]) not in ("git", "git.exe"):
        return False
    i = 1
    eff_cwd = cur_cwd
    while i < len(tokens) and tokens[i].startswith("-"):
        if tokens[i] == "-C" and i + 1 < len(tokens):
            cdir = tokens[i + 1]
            joined = cdir if cdir.startswith("/") else (f"{eff_cwd}/{cdir}" if eff_cwd else cdir)
            rel_c = _lexical_vault_rel(joined)
            eff_cwd = rel_c if rel_c is not None else ""
            i += 2
        elif tokens[i] in ("-c", "--git-dir", "--work-tree"):
            i += 2
        else:
            i += 1
    if i >= len(tokens) or tokens[i] != "rm":
        return False
    rest = tokens[i + 1 :]
    has_cached = False
    after_dash = False
    paths: List[str] = []
    allowed_flags = frozenset({"--cached", "-q", "--quiet", "-f", "--force", "--ignore-unmatch"})
    for tok in rest:
        if tok == "--" and not after_dash:
            after_dash = True
            continue
        if not after_dash and tok.startswith("-"):
            if tok == "--cached":
                has_cached = True
            elif tok not in allowed_flags:
                return False
            continue
        paths.append(tok)
    if not has_cached or not paths:
        return False
    for p in paths:
        joined = p if p.startswith("/") else (f"{eff_cwd}/{p}" if eff_cwd else p)
        rel = _lexical_vault_rel(joined)
        if rel is None or rel.casefold() != ".agents/incidents.md":
            return False
    return True


def _is_shell_incident_write(tool_name: str, command: str) -> bool:
    """Best-effort per-segment shell mutation detector for incident area & grant store (N1, RT-M4, RT-M5)."""
    if tool_name not in ("Bash", "run_command", "") or not command:
        return False
    cur_cwd = ""
    for raw_seg in _SHELL_SEGMENT_SPLIT.split(command):
        seg = raw_seg.strip()
        if not seg:
            continue
        # Track `cd <dir>` across chained segments
        try:
            toks = shlex.split(seg)
        except ValueError:
            toks = seg.split()
        if toks and toks[0] == "cd" and len(toks) >= 2:
            target_dir = toks[1].strip("'\"")
            joined = target_dir if target_dir.startswith("/") else (f"{cur_cwd}/{target_dir}" if cur_cwd else target_dir)
            rel_cwd = _lexical_vault_rel(joined)
            cur_cwd = rel_cwd if rel_cwd is not None else ""
            continue
        cleaned = _HARMLESS_REDIR_RE.sub(" ", seg)
        if _is_sterile_git_rm_cached_index(cleaned, cur_cwd):
            continue
        if _segment_touches_protected(cleaned, cur_cwd) and _SHELL_MUTATOR_RE.search(cleaned):
            return True
    return False


def _read_text_bounded(disk_path: Path, limit: int = CHECK_POST_IMAGE_CAP_BYTES) -> Optional[str]:
    """Read a regular non-symlink UTF-8 file of at most `limit` bytes; None otherwise (size checked
    with fstat before any read, so an oversized file is never loaded)."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(str(disk_path), flags)
    except OSError:
        return None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            return None
        raw = b""
        while len(raw) <= limit:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            raw += chunk
        if len(raw) > limit:
            return None
        return raw.decode("utf-8-sig", errors="strict")
    except (OSError, ValueError):
        return None
    finally:
        os.close(fd)


def _truthy_flag(item: Dict[str, Any]) -> bool:
    return any(item.get(k) is True for k in ("replace_all", "replaceAll", "AllowMultiple", "allow_multiple"))


def _apply_one_edit(text: str, old_s: Any, new_s: Any, replace_all: bool) -> Optional[str]:
    """Apply one exact edit, or None when ambiguous, absent, or when the projected text would exceed
    CHECK_POST_IMAGE_CAP_BYTES characters (checked arithmetically before allocating the result)."""
    if not isinstance(old_s, str) or not isinstance(new_s, str) or not old_s:
        return None
    count = text.count(old_s)
    if count == 0 or (count != 1 and not replace_all):
        return None
    if len(text) + count * (len(new_s) - len(old_s)) > CHECK_POST_IMAGE_CAP_BYTES:
        return None
    return text.replace(old_s, new_s) if replace_all else text.replace(old_s, new_s, 1)


def _project_append(disk_path: Path, suffix: str) -> Optional[str]:
    """Existing text (empty if absent) + suffix, or None if unreadable or over the size cap."""
    try:
        os.lstat(disk_path)
        exists = True
    except FileNotFoundError:
        exists = False
    except OSError:
        return None
    existing = _read_text_bounded(disk_path) if exists else ""
    if existing is None or len(existing) + len(suffix) > CHECK_POST_IMAGE_CAP_BYTES:
        return None
    return existing + suffix


def _project_incident_post_image(disk_path: Path, tinput: Dict[str, Any], tool_name: str = "") -> Optional[str]:
    """Compute the exact resulting text of a mutating tool call, or None when it cannot be known exactly.

    Write-like tools: `content` (with `append`/`Append` true: existing text + `content`). Edit/MultiEdit: apply old/new (or `edits`) to the on-disk file honoring
    replace_all (a non-unique old string without replace_all is ambiguous -> None); `content` is ignored
    for edit-family tools because adapters may forward replacement text there. apply_patch: only an
    adapter-computed exact `post_image`. NotebookEdit and anything else: None (fail closed)."""
    if tool_name == "apply_patch":
        exact = tinput.get("post_image")
        return exact if isinstance(exact, str) else None
    if tool_name == "NotebookEdit":
        return None
    if tool_name not in EDIT_FAMILY_TOOLS:
        content = tinput.get("content")
        if isinstance(content, str):
            if tinput.get("append") is True or tinput.get("Append") is True:
                return _project_append(disk_path, content)
            return content
    existing = _read_text_bounded(disk_path)
    if existing is None:
        return None
    edits = tinput.get("edits")
    if isinstance(edits, list) and edits:
        projected = existing
        for item in edits:
            if not isinstance(item, dict):
                return None
            old_s = item.get("old_string") if isinstance(item.get("old_string"), str) else item.get("target")
            new_s = item.get("new_string") if isinstance(item.get("new_string"), str) else item.get("replacement")
            projected_next = _apply_one_edit(projected, old_s, new_s, _truthy_flag(item))
            if projected_next is None:
                return None
            projected = projected_next
        return projected
    old_s = tinput.get("old_string") if isinstance(tinput.get("old_string"), str) else tinput.get("target")
    new_s = tinput.get("new_string") if isinstance(tinput.get("new_string"), str) else tinput.get("replacement")
    return _apply_one_edit(existing, old_s, new_s, _truthy_flag(tinput))


def _is_repair_exempt(
    tool_name: str,
    paths: List[str],
    tool_input: Optional[Dict[str, Any]] = None,
    *,
    corrupted_path: Optional[str] = None,
) -> bool:
    """Validate non-Bash incident-area writes with mechanical inert-only new-file cap,
    mandatory post-image validation (RT-M2, RT-M3). Enforcing creates/edits are lint-gated in Solo
    and require monitor-bound owner grants in peer mode (RT-H2, H2)."""
    if tool_name in ("Bash", "run_command") or not paths:
        return False

    tinput = tool_input if isinstance(tool_input, dict) else {}

    rels: List[str] = []
    for raw_p in paths:
        rel = _lexical_vault_rel(raw_p)
        if rel is None or not rel:
            return False
        if _is_grant_store_rel(rel):
            return False
        parts = tuple(p for p in rel.split("/") if p)
        if not _is_incident_area_rel(rel):
            return False
        if not _has_no_symlink_components(parts):
            return False
        rels.append(rel)

    # Placement invariant: deny creating a new archive file when the same ID exists
    # in the non-archive directory (or is proposed in the same batch). Not grant-overridable.
    _preflight_duplicate_archive_create(rels)

    for rel in rels:
        if _is_derived_index_rel(rel):
            continue

        disk_path = ROOT / rel
        fname = Path(rel).name
        if INCIDENT_PATTERN_CI.match(fname) and not INCIDENT_PATTERN.match(fname):
            return False
        is_record = bool(INCIDENT_PATTERN.match(fname))
        if not is_record:
            continue

        if corrupted_path is not None:
            # Corruption-scoped repair: ONLY the exact corrupted file may be repaired (never unrelated files),
            # AND resulting post-image MUST be validated (RT-M3).
            if rel.casefold() != corrupted_path.casefold():
                return False
            post_image = _project_incident_post_image(disk_path, tinput, tool_name)
            if post_image is None:
                return False
            try:
                meta = parse_simple_yaml(post_image)
                rec = _validate_record(meta, fname, rel, verify_check_file=True)
            except Exception:
                return False
            if rec["trigger_class"] in ENFORCING_CLASSES:
                if not _authorize_enforcing("edit", rel, post_image):
                    return False
            continue

        if not disk_path.exists():
            # New file creation: allow inert-only (rule_only / stop_token) without permission;
            # enforcing predicates or malformed frontmatter require an explicit owner grant.
            post_image = _project_incident_post_image(disk_path, tinput, tool_name)
            if post_image is None:
                return False
            try:
                meta = parse_simple_yaml(post_image)
                rec = _validate_record(meta, fname, rel, verify_check_file=True)
            except Exception:
                return False
            if rec["trigger_class"] in INERT_TRIGGER_CLASSES:
                continue
            if not _authorize_enforcing("create", rel, post_image):
                return False
        else:
            # Existing file mutation: ALWAYS compute and validate post-image (RT-M2).
            existing_enforcing = False
            try:
                existing_meta = parse_simple_yaml(disk_path.read_text(encoding="utf-8-sig", errors="strict"))
                existing_enforcing = existing_meta.get("trigger_class") in ENFORCING_CLASSES
            except Exception:
                existing_enforcing = True

            post_image = _project_incident_post_image(disk_path, tinput, tool_name)
            if post_image is None:
                return False
            try:
                new_meta = parse_simple_yaml(post_image)
                new_rec = _validate_record(new_meta, fname, rel, verify_check_file=True)
            except Exception:
                return False
            if existing_enforcing or new_rec["trigger_class"] in ENFORCING_CLASSES:
                if not _authorize_enforcing("edit", rel, post_image):
                    return False

    return True


def _targets_incident_area(paths: List[str]) -> bool:
    for raw_p in paths:
        rel = _lexical_vault_rel(raw_p)
        if rel and (_is_incident_area_rel(rel) or _is_grant_store_rel(rel)):
            return True
    return False


def _targets_checks_area(paths: List[str]) -> bool:
    for raw_p in paths:
        rel = _lexical_vault_rel(raw_p)
        if rel and _is_checks_area_rel(rel):
            return True
    return False


def _is_checks_write_authorized(tool_name: str, paths: List[str], tool_input: Dict[str, Any]) -> bool:
    """Authorize native-tool writes into .agents/hooks/checks/ (D1/D2).

    Every path that targets the checks area must be a direct child of the exact-case checks directory
    named <check-id>.py or .gitkeep, with no symlink component. Peer mode additionally requires a
    monitor-bound ledger grant; Solo needs none (placement, filename, and symlink safety only; script
    semantics are not judged). Paths outside the checks area are not judged here. Shell writes never
    reach here (N1)."""
    if tool_name in ("Bash", "run_command") or not paths:
        return False
    for raw_p in paths:
        rel = _lexical_vault_rel(raw_p)
        if not rel or not _is_checks_area_rel(rel):
            continue
        parts = tuple(p for p in rel.split("/") if p)
        if len(parts) != 4 or parts[:3] != CHECKS_REL_PARTS:
            return False
        if parts[3] != ".gitkeep" and not CHECK_FILE_RE.fullmatch(parts[3]):
            return False
        if not _has_no_symlink_components(parts):
            return False
        if _is_peer_mode():
            disk_path = ROOT / rel
            post_image = _project_incident_post_image(disk_path, tool_input, tool_name)
            if post_image is None:
                return False
            operation = "edit" if disk_path.exists() else "create"
            if not _has_owner_incident_grant(operation, rel, post_image):
                return False
    return True


def _only_checks_area(paths: List[str]) -> bool:
    if not paths:
        return False
    for raw_p in paths:
        rel = _lexical_vault_rel(raw_p)
        if not rel or not _is_checks_area_rel(rel):
            return False
    return True


def _extract_pre_tool_inputs(payload: Dict[str, Any]) -> Tuple[str, str, List[str], Dict[str, Any]]:
    tool_name = str(payload.get("tool_name") or payload.get("toolAction") or "")
    raw_input = payload.get("tool_input")
    tool_input = raw_input if isinstance(raw_input, dict) else {}

    command = ""
    if tool_name in ("Bash", "run_command", ""):
        raw_cmd = tool_input.get("command") or tool_input.get("CommandLine") or tool_input.get("cmd")
        if isinstance(raw_cmd, str):
            command = raw_cmd

    paths: List[str] = []
    raw_paths = tool_input.get("paths")
    if isinstance(raw_paths, list):
        for item in raw_paths:
            if isinstance(item, str) and item.strip():
                paths.append(item)
    else:
        for key in ("file_path", "TargetFile", "path", "notebook_path"):
            val = tool_input.get(key)
            if isinstance(val, str) and val.strip():
                paths.append(val)
                break

    return tool_name, command, paths, tool_input


def _emit_error(err: GateError) -> None:
    if err.inc_id:
        sys.stderr.write(f"[incident-gate] error [{err.inc_id}] ({err.error_class}).\n")
    else:
        sys.stderr.write(f"[incident-gate] error ({err.error_class}).\n")


def handle_stop(payload: Dict[str, Any], incidents: List[Dict[str, Any]]) -> None:
    msg = payload.get("last_assistant_message", "")
    if not isinstance(msg, str):
        msg = ""
    for inc in incidents:
        if inc["status"] != "active" or inc["trigger_class"] != "stop_token":
            continue
        token = inc["activation_predicate"].get("token")
        if token and token in msg:
            sys.stderr.write(f"[incident-gate] advisory [{inc['id']}] (stop_token).\n")
    sys.exit(0)


def _check_inputs(paths: List[str], tool_name: str, tool_input: Dict[str, Any]) -> Tuple[List[str], Optional[str]]:
    """Lexical vault-relative paths and the exact post-image (or None). Called at most once per tool call."""
    rels: List[str] = []
    for raw_p in paths:
        rel = _lexical_vault_rel(raw_p)
        if rel:
            rels.append(rel)
    post_image: Optional[str] = None
    if len(rels) == 1:
        post_image = _project_incident_post_image(ROOT / rels[0], tool_input, tool_name)
        if post_image is not None and len(post_image.encode("utf-8", errors="replace")) > CHECK_POST_IMAGE_CAP_BYTES:
            post_image = None
    return rels, post_image


def _all_maintenance_paths(paths: List[str]) -> bool:
    if not paths:
        return False
    for raw_p in paths:
        rel = _lexical_vault_rel(raw_p)
        if not rel or not (_is_incident_area_rel(rel) or _is_checks_area_rel(rel)):
            return False
    return True


def _run_pre_tool_check(
    inc: Dict[str, Any],
    tool_name: str,
    rels: List[str],
    post_image: Optional[str],
    deadline: float,
) -> None:
    """Execute one bounded pre_tool_check from a private snapshot of the verified bytes;
    exit 2 with fixed redacted stderr on any failure."""
    inc_id = inc["id"]
    check_id = inc["activation_predicate"]["check"]

    script_bytes = _read_check_bytes(check_id)
    if script_bytes is None:
        raise GateError("check-unavailable", inc_id)

    blocked = f"[incident-gate] Blocked by incident gate [{inc_id}] (pre_tool_check).\n"
    stdin_bytes = json.dumps(
        {"check": check_id, "tool_name": tool_name, "paths": rels, "post_image": post_image},
        ensure_ascii=False,
    ).encode("utf-8", errors="replace")

    snap_dir: Optional[str] = None
    try:
        snap_dir = tempfile.mkdtemp(prefix="incident-check-")
        os.chmod(snap_dir, 0o700)
        snap_path = os.path.join(snap_dir, check_id + ".py")
        fd = os.open(snap_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "wb") as out:
            out.write(script_bytes)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            sys.stderr.write(blocked)
            sys.exit(2)
        proc = subprocess.run(
            [sys.executable, "-B", "-I", snap_path],
            input=stdin_bytes,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            cwd=str(ROOT),
            env=dict(CHECK_ENV),
            timeout=min(CHECK_TIMEOUT_SECONDS, remaining),
            shell=False,
        )
    except (subprocess.TimeoutExpired, OSError, ValueError):
        sys.stderr.write(blocked)
        sys.exit(2)
    finally:
        if snap_dir is not None:
            shutil.rmtree(snap_dir, ignore_errors=True)
    if proc.returncode != 0:
        sys.stderr.write(blocked)
        sys.exit(2)


def handle_pre_tool(
    command: str,
    paths: List[str],
    incidents: List[Dict[str, Any]],
    tool_name: str = "",
    tool_input: Optional[Dict[str, Any]] = None,
) -> None:
    deadline = time.monotonic() + CHECK_AGGREGATE_BUDGET_SECONDS
    tinput = tool_input if isinstance(tool_input, dict) else {}
    check_inputs: Optional[Tuple[List[str], Optional[str]]] = None
    path_candidates: List[str] = []
    for raw_p in paths:
        path_candidates.append(raw_p)
        rel = _lexical_vault_rel(raw_p)
        if rel is not None and rel != raw_p:
            path_candidates.append(rel)

    for inc in sorted(incidents, key=lambda r: r["id"]):
        if inc["status"] != "active":
            continue

        tclass = inc["trigger_class"]
        if tclass in INERT_TRIGGER_CLASSES:
            continue

        pred = inc["activation_predicate"]
        token = pred.get("token")
        glob_pat = pred.get("glob")
        inc_id = inc["id"]

        if tclass in CHECK_CLASSES:
            if tool_name in READ_ONLY_TOOLS:
                continue
            on_tool = pred.get("on_tool")
            allowed = on_tool.split("|") if on_tool else list(CHECK_ON_TOOL_ALLOWED)
            if tool_name not in allowed:
                continue
            if _all_maintenance_paths(paths):
                continue
            if check_inputs is None:
                check_inputs = _check_inputs(paths, tool_name, tinput)
            _run_pre_tool_check(inc, tool_name, check_inputs[0], check_inputs[1], deadline)
            continue

        if tclass in COMMAND_CLASSES and command:
            if token and token in command:
                sys.stderr.write(f"[incident-gate] Blocked by incident gate [{inc_id}] ({tclass}).\n")
                sys.exit(2)

        if tclass in PATH_CLASSES and path_candidates:
            matched = False
            for cand in path_candidates:
                if glob_pat and fnmatch.fnmatchcase(cand, glob_pat):
                    matched = True
                    break
                if token and token in cand:
                    matched = True
                    break
            if matched:
                sys.stderr.write(f"[incident-gate] Blocked by incident gate [{inc_id}] ({tclass}).\n")
                sys.exit(2)

    sys.exit(0)


def main() -> None:
    is_stop_mode = len(sys.argv) > 1 and sys.argv[1].lower() == "stop"
    try:
        raw_input = sys.stdin.read()
        payload: Dict[str, Any] = {}
        if raw_input.strip():
            try:
                parsed = json.loads(raw_input)
            except Exception as exc:
                raise GateError("invalid-input") from exc
            if not isinstance(parsed, dict):
                raise GateError("invalid-input")
            payload = parsed

        if not is_stop_mode and "last_assistant_message" in payload and "tool_name" not in payload:
            is_stop_mode = True

        if not is_stop_mode:
            tool_name, command, paths, tool_input = _extract_pre_tool_inputs(payload)

            # N1: block Bash/run_command shell writes targeting .agents/incidents/ or .agents/Incidents.md
            if _is_shell_incident_write(tool_name, command):
                sys.stderr.write("[incident-gate] Blocked by incident gate (incident-shell-write-denied).\n")
                sys.exit(2)

            try:
                incidents = load_incidents()
            except GateError as err:
                # H6: allow read-only tools on GateError so corruption can be inspected without lockout
                if tool_name in READ_ONLY_TOOLS:
                    _emit_error(err)
                    sys.exit(0)
                if err.error_class == "corrupted-record" and err.path and _is_repair_exempt(tool_name, paths, tool_input, corrupted_path=err.path):
                    sys.exit(0)
                raise

            if tool_name in READ_ONLY_TOOLS and _targets_incident_area(paths):
                sys.exit(0)

            if _targets_incident_area(paths):
                if _is_repair_exempt(tool_name, paths, tool_input):
                    sys.exit(0)
                sys.stderr.write("[incident-gate] Blocked by incident gate (incident-policy-denied).\n")
                sys.exit(2)

            if tool_name not in READ_ONLY_TOOLS and _targets_checks_area(paths):
                if not _is_checks_write_authorized(tool_name, paths, tool_input):
                    sys.stderr.write("[incident-gate] Blocked by incident gate (incident-policy-denied).\n")
                    sys.exit(2)
                if _only_checks_area(paths):
                    sys.exit(0)  # authorized check repair can never be locked out by a path predicate

            handle_pre_tool(command, paths, incidents, tool_name, tool_input)
        else:
            incidents = load_incidents()
            handle_stop(payload, incidents)
    except GateError as err:
        _emit_error(err)
        sys.exit(0 if is_stop_mode else 2)
    except SystemExit:
        raise
    except Exception:
        sys.stderr.write("[incident-gate] error (internal-error).\n")
        sys.exit(0 if is_stop_mode else 2)


if __name__ == "__main__":
    main()
