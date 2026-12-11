#!/usr/bin/env python3
"""Single-pane checkpoint.md + READY + SBPL regeneration respawn controller (M1 Task 2.3).

Protocol:
1. Requesting pane writes checkpoint.md (progress, leased-file sha256 map, next step) and READY marker.
2. Monitor waits for READY (or grace timeout); refuses if checkpoint.md is missing.
3. Monitor stops ONLY that pane and confirms process exit (is_alive == False).
4. Monitor verifies leased-file sha256 hashes against checkpoint.md (detects torn writes).
5. Monitor preserves host-cache engine-state credentials across respawn.
6. Monitor regenerates SBPL profile via sbpl-profile.sh with the updated write_set.
7. Monitor respawns ONLY that single pane with checkpoint.md as first input.
"""
from __future__ import annotations

import hashlib
import json
import pathlib
import subprocess
import time
from typing import Any, Callable

SCRIPTS_DIR = pathlib.Path(__file__).resolve().parent
SBPL_PROFILE_SH = SCRIPTS_DIR / "sbpl-profile.sh"


class RespawnError(Exception):
    """Fail-closed error raised during single-pane respawn."""


def sha256_file(path: pathlib.Path) -> str:
    if not path.is_file():
        return "MISSING"
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_checkpoint(
    run_dir: pathlib.Path,
    *,
    repo_root: pathlib.Path,
    progress: str,
    leased_files: list[str],
    next_step: str,
    mark_ready: bool = True,
) -> pathlib.Path:
    run_dir.mkdir(parents=True, exist_ok=True)
    hashes = {rel: sha256_file(repo_root / rel) for rel in sorted(leased_files)}
    meta = {
        "progress": progress,
        "next_step": next_step,
        "leased_file_hashes": hashes,
    }
    cp_path = run_dir / "checkpoint.md"
    cp_path.write_text(
        "# Pane Checkpoint\n\n"
        f"- **Progress:** {progress}\n"
        f"- **Next step:** {next_step}\n\n"
        "```json\n"
        f"{json.dumps(meta, sort_keys=True, indent=2)}\n"
        "```\n",
        encoding="utf-8",
    )
    if mark_ready:
        (run_dir / "READY").write_text("READY\n", encoding="utf-8")
    return cp_path


def parse_checkpoint(cp_path: pathlib.Path) -> dict[str, Any]:
    if not cp_path.is_file():
        raise RespawnError(f"checkpoint.md missing: {cp_path}")
    text = cp_path.read_text(encoding="utf-8")
    marker = "```json\n"
    start = text.find(marker)
    if start < 0:
        raise RespawnError("checkpoint.md missing json metadata block")
    end = text.find("\n```", start + len(marker))
    if end < 0:
        raise RespawnError("unterminated json metadata block in checkpoint.md")
    return json.loads(text[start + len(marker) : end])


def verify_leased_file_hashes(cp_path: pathlib.Path, repo_root: pathlib.Path) -> dict[str, str]:
    meta = parse_checkpoint(cp_path)
    expected = meta.get("leased_file_hashes", {})
    if not isinstance(expected, dict):
        raise RespawnError("leased_file_hashes must be a dict")
    for rel, exp_hash in expected.items():
        actual = sha256_file(repo_root / rel)
        if actual != exp_hash:
            raise RespawnError(
                f"leased file hash mismatch for {rel!r}: expected {exp_hash}, got {actual}"
            )
    return expected


def regenerate_sbpl_profile(
    *,
    profile_path: pathlib.Path,
    cwd: pathlib.Path,
    role: str,
    run_dir: pathlib.Path,
    host_cache: pathlib.Path,
    write_set: list[str],
    git_dirs: list[pathlib.Path] | None = None,
    monitor_dir: pathlib.Path | None = None,
    deny_herdr_sock: str = "1",
    home_dir: pathlib.Path | None = None,
) -> pathlib.Path:
    cmd = [
        "/bin/bash",
        str(SBPL_PROFILE_SH),
        "--cwd",
        str(cwd),
        "--role",
        role,
        "--run-dir",
        str(run_dir),
        "--host-cache",
        str(host_cache),
        "--deny-herdr-sock",
        deny_herdr_sock,
    ]
    if monitor_dir is not None:
        cmd.extend(["--monitor-dir", str(monitor_dir)])
    if home_dir is not None:
        cmd.extend(["--home", str(home_dir)])
    for w in write_set:
        candidate = cwd / w
        if candidate.is_symlink():
            raise RespawnError(f"symlink swap refused in write_set at respawn: {w!r}")
        resolved = candidate.resolve()
        try:
            resolved.relative_to(cwd.resolve())
        except ValueError as exc:
            raise RespawnError(f"write_set path escapes repo root at respawn: {w!r} -> {resolved}") from exc
        cmd.extend(["--write", str(resolved)])
    for g in git_dirs or []:
        cmd.extend(["--git-dir", str(g)])

    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    profile_path.parent.mkdir(parents=True, exist_ok=True)
    profile_path.write_text(res.stdout, encoding="utf-8")
    return profile_path


def execute_single_pane_respawn(
    *,
    repo_root: pathlib.Path,
    run_id: str,
    brain: str,
    role: str,
    run_dir: pathlib.Path,
    host_cache: pathlib.Path,
    profile_path: pathlib.Path,
    new_write_set: list[str],
    stop_fn: Callable[[str], None],
    is_alive_fn: Callable[[str], bool],
    spawn_fn: Callable[[str, pathlib.Path, pathlib.Path], Any],
    grace_timeout_seconds: float = 0.05,
    poll_interval_seconds: float = 0.01,
    deny_herdr_sock: str = "1",
    home_dir: pathlib.Path | None = None,
) -> dict[str, Any]:
    """Execute the full single-pane respawn sequence with credential preservation."""
    ready_file = run_dir / "READY"
    cp_path = run_dir / "checkpoint.md"
    deadline = time.monotonic() + grace_timeout_seconds
    timed_out = False
    while not ready_file.is_file():
        if time.monotonic() >= deadline:
            timed_out = True
            break
        time.sleep(poll_interval_seconds)

    if not cp_path.is_file():
        raise RespawnError(f"cannot respawn {brain!r}: checkpoint.md missing (timed_out={timed_out})")

    # Snapshot engine-state credential files before stop to prove preservation
    eng_state = host_cache / "engine-state"
    cred_before = {
        p.relative_to(eng_state).as_posix(): sha256_file(p)
        for p in sorted(eng_state.rglob("*"))
        if p.is_file()
    } if eng_state.is_dir() else {}

    stop_fn(brain)
    if is_alive_fn(brain):
        raise RespawnError(f"refused respawn for {brain!r}: process still alive after stop")

    verified_hashes = verify_leased_file_hashes(cp_path, repo_root)

    monitor_dir = repo_root / ".agents" / "sessions" / "runs" / run_id / "monitor"
    regenerate_sbpl_profile(
        profile_path=profile_path,
        cwd=repo_root,
        role=role,
        run_dir=run_dir,
        host_cache=host_cache,
        write_set=new_write_set,
        monitor_dir=monitor_dir,
        deny_herdr_sock=deny_herdr_sock,
        home_dir=home_dir,
    )

    # Confirm host-cache credentials were preserved intact across respawn
    cred_after = {
        p.relative_to(eng_state).as_posix(): sha256_file(p)
        for p in sorted(eng_state.rglob("*"))
        if p.is_file()
    } if eng_state.is_dir() else {}
    if cred_before != cred_after:
        raise RespawnError("host-cache engine-state credentials were altered during respawn")

    spawn_result = spawn_fn(brain, profile_path, cp_path)
    if ready_file.is_file():
        ready_file.unlink()
    return {
        "status": "respawned",
        "brain": brain,
        "timed_out": timed_out,
        "profile_path": str(profile_path),
        "checkpoint_path": str(cp_path),
        "verified_files": sorted(verified_hashes.keys()),
        "credentials_preserved": len(cred_after),
        "spawn_result": spawn_result,
    }
