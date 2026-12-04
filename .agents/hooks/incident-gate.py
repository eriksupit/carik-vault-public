#!/usr/bin/env python3
"""Deterministic Incident Control Registry and Dual-Protocol Gate.

Modes:
  PreToolUse: Exit code 2 on prohibited actions or malformed records, redacted
              diagnostic on stderr.
  Stop:       Class B advisory only: a matched stop token or registry error
              prints a redacted diagnostic on stderr and exits 0 without a
              block decision (CREATIVE-LAW Invariant 4).
"""
from __future__ import annotations

import fnmatch
import json
import os
import posixpath
import re
import stat
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent.parent
RAW_ROOT = Path(os.path.abspath(Path(__file__).parent.parent.parent))
INCIDENTS_DIR = ROOT / ".agents" / "incidents"
INCIDENT_PATTERN = re.compile(r"^INC-\d{4}-[\w-]+\.md$")

VALID_STATUSES = frozenset({"active", "closed", "archived"})
COMMAND_CLASSES = frozenset({"pre_tool_command", "bash_command"})
PATH_CLASSES = frozenset({"pre_tool_path", "file_path"})
ALL_TRIGGER_CLASSES = frozenset({"rule_only", "stop_token"}) | COMMAND_CLASSES | PATH_CLASSES


class GateError(ValueError):
    """Redacted validation or registry error."""

    def __init__(self, error_class: str, inc_id: Optional[str] = None) -> None:
        self.error_class = error_class
        self.inc_id = inc_id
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


def _validate_record(meta: Dict[str, Any], filename: str) -> Dict[str, Any]:
    inc_id = _derive_id(filename)

    status = meta.get("status")
    if not isinstance(status, str) or status not in VALID_STATUSES:
        raise GateError("corrupted-record", inc_id)

    trigger_class = meta.get("trigger_class")
    if not isinstance(trigger_class, str) or trigger_class not in ALL_TRIGGER_CLASSES:
        raise GateError("corrupted-record", inc_id)

    has_pred = "activation_predicate" in meta
    if trigger_class == "rule_only":
        if has_pred:
            raise GateError("corrupted-record", inc_id)
        return {
            "id": inc_id,
            "status": status,
            "trigger_class": trigger_class,
            "activation_predicate": {},
        }

    pred = meta.get("activation_predicate")
    if not isinstance(pred, dict) or not pred:
        raise GateError("corrupted-record", inc_id)

    if trigger_class in COMMAND_CLASSES or trigger_class == "stop_token":
        if set(pred.keys()) != {"token"}:
            raise GateError("corrupted-record", inc_id)
        tok = pred.get("token")
        if not isinstance(tok, str) or not tok:
            raise GateError("corrupted-record", inc_id)
    elif trigger_class == "pre_tool_path":
        if not set(pred.keys()).issubset({"token", "glob"}) or len(pred) != 1:
            raise GateError("corrupted-record", inc_id)
        for v in pred.values():
            if not isinstance(v, str) or not v:
                raise GateError("corrupted-record", inc_id)
    elif trigger_class == "file_path":
        if not set(pred.keys()).issubset({"token", "glob"}) or not pred:
            raise GateError("corrupted-record", inc_id)
        for v in pred.values():
            if not isinstance(v, str) or not v:
                raise GateError("corrupted-record", inc_id)

    return {
        "id": inc_id,
        "status": status,
        "trigger_class": trigger_class,
        "activation_predicate": pred,
    }


def load_incidents() -> List[Dict[str, Any]]:
    """Load and validate all regular top-level files matching INCIDENT_PATTERN."""
    if not INCIDENTS_DIR.exists() and not INCIDENTS_DIR.is_symlink():
        return []
    if INCIDENTS_DIR.is_symlink() or not INCIDENTS_DIR.is_dir():
        raise GateError("registry-error")

    try:
        entries = sorted(INCIDENTS_DIR.iterdir(), key=lambda p: p.name)
    except OSError as exc:
        raise GateError("registry-error") from exc

    incidents: List[Dict[str, Any]] = []
    for entry in entries:
        if entry.is_symlink():
            continue
        if not entry.is_file():
            continue
        if not INCIDENT_PATTERN.match(entry.name):
            continue

        inc_id = _derive_id(entry.name)
        try:
            content = entry.read_text(encoding="utf-8-sig", errors="strict")
            meta = parse_simple_yaml(content)
        except Exception as exc:
            raise GateError("corrupted-record", inc_id) from exc

        incidents.append(_validate_record(meta, entry.name))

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

    # Check for lexical escape above vault root by normalizing relative directly.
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
            # Remaining components do not exist yet (e.g., creating a new record).
            return True
        except OSError:
            return False
        if stat.S_ISLNK(st.st_mode):
            return False
    return True


def _is_repair_exempt(tool_name: str, paths: List[str]) -> bool:
    """Return True iff non-Bash call has >=1 path and EVERY path is .agents/Incidents.md
    or a descendant of .agents/incidents/ with no symlink components inside the vault."""
    if tool_name in ("Bash", "run_command") or not paths:
        return False
    for raw_p in paths:
        rel = _lexical_vault_rel(raw_p)
        if rel is None or not rel:
            return False
        parts = tuple(p for p in rel.split("/") if p)
        is_index = parts == (".agents", "Incidents.md")
        is_descendant = len(parts) >= 3 and parts[0] == ".agents" and parts[1] == "incidents"
        if not (is_index or is_descendant):
            return False
        if not _has_no_symlink_components(parts):
            return False
    return True


def _extract_pre_tool_inputs(payload: Dict[str, Any]) -> Tuple[str, str, List[str]]:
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

    return tool_name, command, paths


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


def handle_pre_tool(command: str, paths: List[str], incidents: List[Dict[str, Any]]) -> None:
    path_candidates: List[str] = []
    for raw_p in paths:
        path_candidates.append(raw_p)
        rel = _lexical_vault_rel(raw_p)
        if rel is not None and rel != raw_p:
            path_candidates.append(rel)

    for inc in incidents:
        if inc["status"] != "active":
            continue

        tclass = inc["trigger_class"]
        if tclass == "rule_only" or tclass == "stop_token":
            continue

        pred = inc["activation_predicate"]
        token = pred.get("token")
        glob_pat = pred.get("glob")
        inc_id = inc["id"]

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
            tool_name, command, paths = _extract_pre_tool_inputs(payload)
            if _is_repair_exempt(tool_name, paths):
                sys.exit(0)
            incidents = load_incidents()
            handle_pre_tool(command, paths, incidents)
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
