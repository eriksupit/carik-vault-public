#!/usr/bin/env python3
"""Shared Herdr pane-label resolver (P5) and manifest-none spinner detector (P4).

Zero external dependencies; usable both as an imported Python module and as a CLI helper
from shell scripts (e.g. send-prompt.sh, amend-brain.sh).
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import stat
import subprocess
import sys
from typing import Any, Callable

BRAILLE_SPINNER_RE = re.compile(r"[\u2800-\u28ff]")
MANIFEST_NONE_ENGINES = frozenset({"omp"})
ALLOWED_ENGINES = frozenset({"omp", "pi", "agy"})
SAFE_TOKEN_RE = re.compile(r"[A-Za-z0-9._-]+")
SAFE_PANE_ID_RE = re.compile(r"[A-Za-z0-9._:-]+")
MAX_CONFIG_BYTES = 256 * 1024
PANE_MAP_COLUMNS = (
    "Brain",
    "Pane",
    "Engine",
    "Model",
    "Scoped Skills",
    "Write boundary",
    "Launch check",
    "Handshake",
)


def _safe_token(value: Any) -> bool:
    return isinstance(value, str) and value not in (".", "..") and SAFE_TOKEN_RE.fullmatch(value) is not None


def _safe_pane_id(value: Any) -> bool:
    return isinstance(value, str) and value not in (".", "..") and SAFE_PANE_ID_RE.fullmatch(value) is not None


def _unique_json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for k, v in pairs:
        if k in obj:
            raise ValueError(f"duplicate JSON key: {k}")
        obj[k] = v
    return obj


def read_anchored_utf8_file(
    path: pathlib.Path,
    *,
    repo_root: pathlib.Path,
    max_bytes: int = MAX_CONFIG_BYTES,
) -> tuple[str, pathlib.PurePosixPath]:
    """Read a bounded, single-link regular UTF-8 file anchored inside `repo_root` without following symlinks."""
    if not hasattr(os, "O_NOFOLLOW") or not hasattr(os, "O_DIRECTORY"):
        raise ValueError("platform lacks O_NOFOLLOW/O_DIRECTORY primitives")
    root = pathlib.Path(repo_root).resolve(strict=True)
    raw_path = pathlib.Path(path)
    if raw_path.is_absolute():
        try:
            rel = raw_path.relative_to(root)
        except ValueError as exc:
            raise ValueError(f"path {raw_path} is outside repo root {root}") from exc
    else:
        rel = raw_path

    parts = rel.parts
    if not parts or any(p in ("", ".", "..") for p in parts):
        raise ValueError(f"unsafe relative path: {path}")

    dir_flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY
    read_flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    cur_fd = os.open(str(root), os.O_RDONLY | os.O_DIRECTORY)
    try:
        for comp in parts[:-1]:
            nxt = os.open(comp, dir_flags, dir_fd=cur_fd)
            os.close(cur_fd)
            cur_fd = nxt
        leaf_fd = os.open(parts[-1], read_flags, dir_fd=cur_fd)
    except OSError as exc:
        raise ValueError(f"cannot safely open {path}: {exc}") from exc
    finally:
        os.close(cur_fd)

    try:
        with os.fdopen(leaf_fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > max_bytes:
                raise ValueError(f"file {path} is not a bounded, single-link regular file")
            raw = stream.read(max_bytes + 1)
    except OSError as exc:
        raise ValueError(f"failed reading {path}: {exc}") from exc

    if len(raw) > max_bytes:
        raise ValueError(f"file {path} exceeded byte limit ({max_bytes})")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"file {path} is not valid UTF-8: {exc}") from exc
    return text, pathlib.PurePosixPath(*parts)


def parse_strict_pane_map(
    pane_map_path: pathlib.Path,
    *,
    repo_root: pathlib.Path,
    run_id: str,
) -> dict[str, Any]:
    """Strictly parse a spawn-team.sh generated pane-map.md anchored to `repo_root`."""
    if not _safe_token(run_id):
        raise ValueError(f"unsafe run_id: {run_id!r}")
    text, rel_posix = read_anchored_utf8_file(pane_map_path, repo_root=repo_root)
    lines = text.splitlines()

    expected_h1 = f"# {run_id} pane map"
    if not lines or lines[0].strip() != expected_h1:
        raise ValueError(f"pane map header mismatch: expected {expected_h1!r}")

    header_idx: int | None = None
    for idx, line in enumerate(lines):
        stripped = line.strip()
        if not stripped.startswith("|") or not stripped.endswith("|"):
            continue
        cols = tuple(c.strip() for c in stripped[1:-1].split("|"))
        if cols == PANE_MAP_COLUMNS:
            header_idx = idx
            break
    if header_idx is None:
        raise ValueError("pane map missing exact generated table header")
    if header_idx + 1 >= len(lines):
        raise ValueError("pane map missing table separator row")
    sep_line = lines[header_idx + 1].strip()
    if not sep_line.startswith("|") or not sep_line.endswith("|"):
        raise ValueError("pane map table separator row malformed")
    sep_cols = [c.strip() for c in sep_line[1:-1].split("|")]
    if len(sep_cols) != len(PANE_MAP_COLUMNS) or not all(c and set(c) <= {"-", ":"} for c in sep_cols):
        raise ValueError("pane map table separator row malformed")

    prefix = f"{run_id}-"
    seen_ids: set[str] = set()
    seen_panes: set[str] = set()
    all_rows: list[dict[str, Any]] = []
    verified: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []

    for line in lines[header_idx + 2 :]:
        stripped = line.strip()
        if not stripped:
            continue
        if not stripped.startswith("|") or not stripped.endswith("|"):
            raise ValueError(f"unexpected non-table line in pane map: {stripped!r}")
        cols = [c.strip() for c in stripped[1:-1].split("|")]
        if len(cols) != len(PANE_MAP_COLUMNS):
            raise ValueError(f"pane map row has {len(cols)} columns, expected {len(PANE_MAP_COLUMNS)}")
        brain_id, pane_id, engine, model, _skills, _write_boundary, launch_check, _handshake = cols
        if not _safe_token(brain_id) or not brain_id.startswith(prefix) or len(brain_id) <= len(prefix):
            raise ValueError(f"invalid brain id in pane map: {brain_id!r}")
        if brain_id in ("monitor", f"{run_id}-monitor"):
            raise ValueError(f"monitor row is not a peer brain: {brain_id!r}")
        if brain_id in seen_ids:
            raise ValueError(f"duplicate brain id in pane map: {brain_id!r}")
        seen_ids.add(brain_id)

        eng_norm = engine.lower()
        if eng_norm not in ALLOWED_ENGINES:
            raise ValueError(f"unknown engine for {brain_id}: {engine!r}")

        row = {
            "id": brain_id,
            "pane_id": pane_id,
            "engine": eng_norm,
            "model": model,
            "launch_check": launch_check,
            "pane_map_path": str(rel_posix),
        }
        all_rows.append(row)
        if launch_check == "verified":
            if not _safe_pane_id(pane_id):
                raise ValueError(f"invalid pane_id for verified brain {brain_id}: {pane_id!r}")
            if pane_id in seen_panes:
                raise ValueError(f"duplicate pane_id in pane map: {pane_id!r}")
            seen_panes.add(pane_id)
            verified.append(
                {
                    "id": brain_id,
                    "pane_id": pane_id,
                    "engine": eng_norm,
                    "model": model,
                    "pane_map_path": str(rel_posix),
                }
            )
        else:
            skipped.append({"id": brain_id, "launch_check": launch_check})

    map_rel_dir = rel_posix.parent.as_posix()
    return {
        "all_rows": all_rows,
        "verified": verified,
        "skipped": skipped,
        "map_rel_path": rel_posix.as_posix(),
        "map_rel_dir": "" if map_rel_dir == "." else map_rel_dir,
    }


def reconcile_roster_with_pane_map(
    roster_path: pathlib.Path,
    *,
    repo_root: pathlib.Path,
    run_id: str,
    map_result: dict[str, Any],
) -> None:
    """Validate optional roster.json against a strictly parsed pane map (identity + engine check only)."""
    text, _ = read_anchored_utf8_file(roster_path, repo_root=repo_root)
    try:
        roster = json.loads(text, object_pairs_hook=_unique_json_object)
    except ValueError as exc:
        raise ValueError(f"invalid roster JSON: {exc}") from exc
    if not isinstance(roster, dict):
        raise ValueError("roster JSON must be an object")

    if roster.get("prefix") != run_id:
        raise ValueError(f"roster prefix mismatch: expected {run_id!r}, got {roster.get('prefix')!r}")

    state_dir_raw = roster.get("state_dir")
    if not isinstance(state_dir_raw, str) or not state_dir_raw.strip():
        raise ValueError("roster missing non-empty state_dir")
    sd_path = pathlib.PurePosixPath(state_dir_raw.strip().rstrip("/"))
    if sd_path.is_absolute() or ".." in sd_path.parts or not sd_path.parts:
        raise ValueError(f"unsafe roster state_dir: {state_dir_raw!r}")
    sd_posix = sd_path.as_posix()
    sd_fold = sd_posix.casefold()
    canonical_sd = f".agents/sessions/runs/{run_id}/state".casefold()
    legacy_sd = f".agents/memory/{run_id}".casefold()
    if sd_fold not in (canonical_sd, legacy_sd):
        raise ValueError(
            f"roster state_dir {sd_posix!r} must equal '.agents/sessions/runs/{run_id}/state' "
            f"(or constrained legacy '.agents/memory/{run_id}' for existing runs)"
        )
    if sd_posix != map_result["map_rel_dir"]:
        raise ValueError(
            f"roster state_dir {sd_posix!r} does not match pane map parent {map_result['map_rel_dir']!r}"
        )

    brains = roster.get("brains")
    if not isinstance(brains, list) or not brains:
        raise ValueError("roster must contain a non-empty brains list")

    roster_engines: dict[str, str] = {}
    for entry in brains:
        if not isinstance(entry, dict):
            raise ValueError("roster brain entry must be an object")
        short_id = entry.get("id")
        if not _safe_token(short_id):
            raise ValueError(f"unsafe roster brain id: {short_id!r}")
        full_id = f"{run_id}-{short_id}"
        if full_id in roster_engines:
            raise ValueError(f"duplicate roster brain id: {short_id!r}")
        eng = entry.get("engine")
        if not isinstance(eng, str) or eng.lower() not in ALLOWED_ENGINES:
            raise ValueError(f"invalid engine in roster for {short_id}: {eng!r}")
        roster_engines[full_id] = eng.lower()

    map_engines = {row["id"]: row["engine"] for row in map_result["all_rows"]}
    if set(roster_engines.keys()) != set(map_engines.keys()):
        missing_in_map = sorted(set(roster_engines) - set(map_engines))
        extra_in_map = sorted(set(map_engines) - set(roster_engines))
        raise ValueError(
            f"roster/pane-map brain set mismatch: missing_in_map={missing_in_map}, extra_in_map={extra_in_map}"
        )
    for bid, expected_eng in roster_engines.items():
        if map_engines[bid] != expected_eng:
            raise ValueError(f"engine mismatch for {bid}: roster={expected_eng!r}, pane-map={map_engines[bid]!r}")


def parse_pane_map(pane_map_path: pathlib.Path | None) -> dict[str, str]:
    """Parse `<state_dir>/pane-map.md` markdown table into `{brain_name: pane_id}`."""
    if pane_map_path is None or not pane_map_path.is_file() or pane_map_path.is_symlink():
        return {}
    mapping: dict[str, str] = {}
    try:
        lines = pane_map_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return {}
    for line in lines:
        stripped = line.strip()
        if not stripped.startswith("|"):
            continue
        cols = [c.strip() for c in stripped.strip("|").split("|")]
        if len(cols) < 2:
            continue
        brain, pane_id = cols[0], cols[1]
        if not brain or not pane_id or brain.lower() == "brain" or set(brain) <= {"-"}:
            continue
        mapping[brain] = pane_id
    return mapping


def find_pane_by_label(
    label: str,
    *,
    runner: Callable[..., Any] = subprocess.run,
) -> str | None:
    """Resolve an exact Herdr pane label (`pane.label == label`) to its `pane_id`."""
    if not label:
        return None
    try:
        res = runner(
            ["herdr", "pane", "list"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
        return None
    if getattr(res, "returncode", 1) != 0 or not (getattr(res, "stdout", "") or "").strip():
        return None
    try:
        data = json.loads(res.stdout)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    result = data.get("result")
    if not isinstance(result, dict):
        return None
    panes = result.get("panes", [])
    if not isinstance(panes, list):
        return None
    for pane in panes:
        if isinstance(pane, dict) and pane.get("label") == label:
            pid = pane.get("pane_id")
            if isinstance(pid, str) and pid:
                return pid
    return None


def find_pane_by_label_strict(
    label: str,
    *,
    runner: Callable[..., Any] = subprocess.run,
) -> tuple[str | None, str | None]:
    """Resolve an exact Herdr pane label (`pane.label == label`) requiring a unique match.

    Returns `(pane_id, None)` on a unique match, or `(None, reason)` if unavailable,
    malformed, missing, or ambiguous.
    """
    if not label:
        return None, "empty_label"
    try:
        res = runner(
            ["herdr", "pane", "list"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError) as exc:
        return None, f"herdr_unavailable:{type(exc).__name__}"
    if getattr(res, "returncode", 1) != 0 or not (getattr(res, "stdout", "") or "").strip():
        return None, f"herdr_error:rc={getattr(res, 'returncode', 1)}"
    try:
        data = json.loads(res.stdout)
    except ValueError:
        return None, "herdr_malformed_json"
    if not isinstance(data, dict):
        return None, "herdr_malformed_json"
    result = data.get("result")
    if not isinstance(result, dict):
        return None, "herdr_malformed_json"
    panes = result.get("panes", [])
    if not isinstance(panes, list):
        return None, "herdr_malformed_panes"
    matches: list[str] = []
    for pane in panes:
        if isinstance(pane, dict) and pane.get("label") == label:
            pid = pane.get("pane_id")
            if isinstance(pid, str) and _safe_pane_id(pid):
                matches.append(pid)
    if not matches:
        return None, "label_not_found"
    if len(matches) > 1:
        return None, f"ambiguous_label:{len(matches)}_matches"
    return matches[0], None


def resolve_pane_id(
    brain: str,
    *,
    pane_map_path: pathlib.Path | None = None,
    configured_pane_id: str | None = None,
    prefer_live_label: bool = True,
    runner: Callable[..., Any] = subprocess.run,
) -> str | None:
    """Resolve a brain name to its `pane_id` even when Herdr agent names have been wiped.

    Order when `prefer_live_label=True`:
    1. Exact Herdr pane label lookup (`herdr pane list` where `label == brain`).
    2. Explicit `configured_pane_id` (if non-empty and not identical to `brain`).
    3. `pane-map.md` table entry for `brain`.
    """
    if not brain:
        return configured_pane_id or None
    if prefer_live_label:
        live = find_pane_by_label(brain, runner=runner)
        if live:
            return live
    if configured_pane_id and configured_pane_id != brain:
        return configured_pane_id
    mapped = parse_pane_map(pane_map_path).get(brain)
    if mapped:
        return mapped
    if not prefer_live_label:
        live = find_pane_by_label(brain, runner=runner)
        if live:
            return live
    return configured_pane_id or None


def has_braille_spinner(screen_text: str, *, tail_lines: int = 4) -> bool:
    """Return True if any of the last `tail_lines` non-blank lines contains a braille spinner (U+2800..U+28FF)."""
    if not screen_text:
        return False
    non_blank = [line for line in screen_text.splitlines() if line.strip()]
    for line in non_blank[-tail_lines:]:
        if BRAILLE_SPINNER_RE.search(line):
            return True
    return False


def is_manifest_none(
    target: str,
    *,
    engine: str = "",
    runner: Callable[..., Any] = subprocess.run,
) -> bool:
    """Detect whether an engine/target has `manifest: none` in Herdr (such as `omp`)."""
    if engine.strip().lower() in MANIFEST_NONE_ENGINES:
        return True
    if not target:
        return False
    try:
        res = runner(
            ["herdr", "agent", "explain", target],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
        return False
    if getattr(res, "returncode", 1) != 0:
        return False
    for line in (getattr(res, "stdout", "") or "").splitlines():
        if line.strip().startswith("manifest: none"):
            return True
    return False


def effective_agent_status(
    reported_status: str,
    *,
    engine: str = "",
    screen_text: str | None = None,
    manifest_none: bool | None = None,
) -> str:
    """Derive effective working/idle status for manifest-none engines using braille spinner detection."""
    status = (reported_status or "unknown").strip().lower()
    use_spinner = manifest_none if manifest_none is not None else (engine.strip().lower() in MANIFEST_NONE_ENGINES)
    if use_spinner and status in ("idle", "unknown"):
        if screen_text is not None and has_braille_spinner(screen_text):
            return "working"
        return "idle"
    return status


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Shared Herdr pane resolver and spinner detector.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_res = sub.add_parser("resolve-pane", help="Resolve brain name to pane_id via pane label or pane-map.md")
    p_res.add_argument("brain")
    p_res.add_argument("--pane-map", type=pathlib.Path, default=None)
    p_res.add_argument("--configured", default=None)

    p_spin = sub.add_parser("has-spinner", help="Exit 0 if stdin ends with a braille spinner on last 4 non-blank lines")
    p_spin.add_argument("--tail-lines", type=int, default=4)

    args = parser.parse_args(argv)
    if args.cmd == "resolve-pane":
        pid = resolve_pane_id(
            args.brain,
            pane_map_path=args.pane_map,
            configured_pane_id=args.configured,
        )
        if not pid:
            return 1
        print(pid)
        return 0
    if args.cmd == "has-spinner":
        text = sys.stdin.read()
        return 0 if has_braille_spinner(text, tail_lines=args.tail_lines) else 1
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
