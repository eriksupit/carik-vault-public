#!/usr/bin/env python3
"""Shared Herdr pane-label resolver (P5) and manifest-none spinner detector (P4).

Zero external dependencies; usable both as an imported Python module and as a CLI helper
from shell scripts (e.g. send-prompt.sh, amend-brain.sh).
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import subprocess
import sys
from typing import Any, Callable

BRAILLE_SPINNER_RE = re.compile(r"[\u2800-\u28ff]")
MANIFEST_NONE_ENGINES = frozenset({"omp"})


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
    panes = data.get("result", {}).get("panes", [])
    if not isinstance(panes, list):
        return None
    for pane in panes:
        if isinstance(pane, dict) and pane.get("label") == label:
            pid = pane.get("pane_id")
            if isinstance(pid, str) and pid:
                return pid
    return None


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
