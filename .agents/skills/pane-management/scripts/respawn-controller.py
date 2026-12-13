#!/usr/bin/env python3
"""Single-pane checkpoint.md + READY + SBPL regeneration respawn controller (M1 Task 2.3).

Hardening:
- Walks EVERY path component via lstat to refuse intermediate and leaf symlink swaps (W2-H1/W2-M3)
- Re-validates resolved path equality, repo containment, and BS.is_protected_path at SBPL regeneration
- Rejects unsafe/absolute/.. keys in checkpoint leased_file_hashes and verifies lease-table files
- Snapshots engine-state credentials AFTER stop_fn + exit confirmation (allows live engine WAL close)
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import pathlib
import subprocess
import time
from typing import Any, Callable

SCRIPTS_DIR = pathlib.Path(__file__).resolve().parent
SBPL_PROFILE_SH = SCRIPTS_DIR / "sbpl-profile.sh"


def _load_brief_schema():
    spec = importlib.util.spec_from_file_location("brief_schema", SCRIPTS_DIR / "brief-schema.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


BS = _load_brief_schema()


def _load_herdr_helpers():
    spec = importlib.util.spec_from_file_location("herdr_helpers", SCRIPTS_DIR / "herdr_helpers.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


HH = _load_herdr_helpers()


def resolve_brain_pane_id(
    brain: str,
    *,
    pane_map_path: pathlib.Path | None = None,
    configured_pane_id: str | None = None,
    runner: Any = None,
) -> str | None:
    """Resolve brain name to pane_id via Herdr pane label or pane-map.md (P5)."""
    kwargs: dict[str, Any] = {"pane_map_path": pane_map_path, "configured_pane_id": configured_pane_id}
    if runner is not None:
        kwargs["runner"] = runner
    return HH.resolve_pane_id(brain, **kwargs)


class RespawnError(Exception):
    """Fail-closed error raised during single-pane respawn."""


def _parse_strict_bool(value: Any, *, field_name: str, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        norm = value.strip().casefold()
        if norm in ("true", "1", "yes"):
            return True
        if norm in ("false", "0", "no"):
            return False
    raise RespawnError(f"invalid boolean for {field_name}: {value!r}")


def _parse_strict_floor(value: Any, *, default: str = "0") -> str:
    if value is None:
        return default
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, int) and value in (0, 1):
        return str(value)
    if isinstance(value, str):
        norm = value.strip()
        if norm in ("0", "1"):
            return norm
    raise RespawnError(f"invalid sbpl_floor={value!r}; must be '0' or '1'")


def sha256_file(path: pathlib.Path) -> str:
    if not path.is_file():
        return "MISSING"
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _validate_no_symlink_components(
    cwd: pathlib.Path,
    rel_entry: str,
    *,
    run_id: str = "",
    brain: str = "",
    allow_protected: bool = False,
) -> pathlib.Path:
    """Walk every path component from cwd down to target, refusing ANY symlink, repo escape,
    or protected-path hit on the resolved relative path.
    """
    if not BS.is_safe_rel_path(rel_entry):
        raise RespawnError(f"unsafe write_set path refused at respawn: {rel_entry!r}")
    norm = BS.normalize_rel_path(rel_entry)
    real_root = cwd.resolve()
    cur = real_root
    for part in norm.split("/"):
        cur = cur / part
        if cur.is_symlink():
            raise RespawnError(f"symlink component refused at respawn: {cur} (from {rel_entry!r})")
    resolved = cur.resolve()
    try:
        real_rel = resolved.relative_to(real_root).as_posix()
    except ValueError as exc:
        raise RespawnError(f"write_set path escapes repo root at respawn: {rel_entry!r} -> {resolved}") from exc
    if real_rel.casefold() != norm.casefold():
        raise RespawnError(f"resolved path mismatch (symlink swap suspected): {rel_entry!r} -> {real_rel!r}")
    if not allow_protected and BS.is_protected_path(real_rel, run_id=run_id, brain=brain):
        raise RespawnError(f"protected path refused at respawn SBPL regeneration: {real_rel!r}")
    return resolved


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
    hashes: dict[str, str] = {}
    for rel in sorted(leased_files):
        if not BS.is_safe_rel_path(rel):
            raise RespawnError(f"unsafe leased file in checkpoint: {rel!r}")
        hashes[BS.normalize_rel_path(rel)] = sha256_file(repo_root / BS.normalize_rel_path(rel))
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
    try:
        parsed = json.loads(text[start + len(marker) : end])
    except (json.JSONDecodeError, RecursionError, ValueError) as exc:
        raise RespawnError(f"invalid JSON in checkpoint.md: {exc}") from exc
    if not isinstance(parsed, dict):
        raise RespawnError("checkpoint.md metadata must be a JSON object")
    return parsed


def verify_leased_file_hashes(
    cp_path: pathlib.Path,
    repo_root: pathlib.Path,
    *,
    expected_leased_files: list[str] | None = None,
) -> dict[str, str]:
    meta = parse_checkpoint(cp_path)
    expected = meta.get("leased_file_hashes", {})
    if not isinstance(expected, dict):
        raise RespawnError("leased_file_hashes must be a dict")

    real_root = repo_root.resolve()
    for rel in expected:
        if not BS.is_safe_rel_path(rel):
            raise RespawnError(f"unsafe path key in checkpoint leased_file_hashes: {rel!r}")
        resolved = (real_root / BS.normalize_rel_path(rel)).resolve()
        try:
            resolved.relative_to(real_root)
        except ValueError as exc:
            raise RespawnError(f"checkpoint key escapes repo root: {rel!r}") from exc

    if expected_leased_files is not None:
        required_keys = {BS.normalize_rel_path(f).casefold() for f in expected_leased_files}
        present_keys = {BS.normalize_rel_path(k).casefold() for k in expected}
        missing = sorted(required_keys - present_keys)
        if missing:
            raise RespawnError(f"checkpoint missing required lease-table files: {missing}")

    for rel, exp_hash in expected.items():
        actual = sha256_file(real_root / BS.normalize_rel_path(rel))
        if actual != exp_hash:
            raise RespawnError(
                f"leased file hash mismatch for {rel!r}: expected {exp_hash}, got {actual}"
            )
    return expected


def _discover_git_dirs(repo_root: pathlib.Path) -> list[pathlib.Path]:
    dirs: list[pathlib.Path] = []
    seen: set[str] = set()
    for args in (["git", "rev-parse", "--absolute-git-dir"], ["git", "rev-parse", "--git-common-dir"]):
        try:
            res = subprocess.run(
                args, cwd=str(repo_root), capture_output=True, text=True, timeout=5, check=False
            )
        except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
            continue
        if res.returncode == 0 and res.stdout.strip():
            p = pathlib.Path(res.stdout.strip())
            p = p.resolve() if p.is_absolute() else (repo_root / p).resolve()
            key = str(p)
            if key not in seen:
                seen.add(key)
                dirs.append(p)
    if not dirs and (repo_root / ".git").exists():
        dirs.append((repo_root / ".git").resolve())
    return dirs


def regenerate_sbpl_profile(
    *,
    profile_path: pathlib.Path,
    cwd: pathlib.Path,
    run_dir: pathlib.Path,
    host_cache: pathlib.Path,
    write_set: list[str],
    git_write: bool = False,
    run_id: str = "",
    brain: str = "",
    allow_protected_paths: set[str] | None = None,
    git_dirs: list[pathlib.Path] | None = None,
    monitor_dir: pathlib.Path | None = None,
    deny_herdr_sock: str = "1",
    home_dir: pathlib.Path | None = None,
    engine: str = "",
    allow_keychain_read: bool | None = None,
    agy_state_write: bool | None = None,
) -> pathlib.Path:
    git_write_bool = _parse_strict_bool(git_write, field_name="git_write", default=False)
    eff_keychain = (
        _parse_strict_bool(allow_keychain_read, field_name="allow_keychain_read")
        if allow_keychain_read is not None
        else (engine == "agy" or git_write_bool)
    )
    eff_agy_state = (
        _parse_strict_bool(agy_state_write, field_name="agy_state_write")
        if agy_state_write is not None
        else (engine == "agy")
    )
    cmd = [
        "/bin/bash",
        str(SBPL_PROFILE_SH),
        "--cwd",
        str(cwd),
        "--git-write",
        "1" if git_write_bool else "0",
        "--allow-keychain-read",
        "1" if eff_keychain else "0",
        "--agy-state-write",
        "1" if eff_agy_state else "0",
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

    allowed_prot = {BS.normalize_rel_path(p).casefold() for p in (allow_protected_paths or set())}
    for w in write_set:
        is_explicit_prot = BS.normalize_rel_path(w).casefold() in allowed_prot
        resolved = _validate_no_symlink_components(
            cwd, w, run_id=run_id, brain=brain, allow_protected=is_explicit_prot
        )
        cmd.extend(["--write", str(resolved)])

    eff_git_dirs = list(git_dirs) if git_dirs is not None else (_discover_git_dirs(cwd) if git_write_bool else [])
    for g in eff_git_dirs:
        cmd.extend(["--git-dir", str(g)])

    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    profile_path.parent.mkdir(parents=True, exist_ok=True)
    profile_path.write_text(res.stdout, encoding="utf-8")
    return profile_path


def _snapshot_tree(root: pathlib.Path) -> dict[str, str]:
    if not root.is_dir():
        return {}
    return {
        p.relative_to(root).as_posix(): sha256_file(p)
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def execute_single_pane_respawn(
    *,
    repo_root: pathlib.Path,
    run_id: str,
    brain: str,
    run_dir: pathlib.Path,
    host_cache: pathlib.Path,
    profile_path: pathlib.Path,
    new_write_set: list[str],
    stop_fn: Callable[[str], None],
    is_alive_fn: Callable[[str], bool],
    spawn_fn: Callable[[str, pathlib.Path, pathlib.Path], Any],
    git_write: bool = False,
    expected_leased_files: list[str] | None = None,
    allow_protected_paths: set[str] | None = None,
    git_dirs: list[pathlib.Path] | None = None,
    grace_timeout_seconds: float = 0.05,
    poll_interval_seconds: float = 0.01,
    deny_herdr_sock: str = "1",
    home_dir: pathlib.Path | None = None,
    engine: str = "",
    sbpl_floor: str = "1",
) -> dict[str, Any]:
    """Execute the full single-pane respawn sequence with post-stop credential preservation check."""
    _parse_strict_floor(sbpl_floor, default="1")
    git_write_bool = _parse_strict_bool(git_write, field_name="git_write", default=False)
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

    stop_fn(brain)
    if is_alive_fn(brain):
        raise RespawnError(f"refused respawn for {brain!r}: process still alive after stop")

    # Snapshot engine-state AFTER process exit so live WAL close during stop_fn does not false-fail
    eng_state = host_cache / "engine-state"
    cred_after_stop = _snapshot_tree(eng_state)

    verified_hashes = verify_leased_file_hashes(
        cp_path, repo_root, expected_leased_files=expected_leased_files
    )

    monitor_dir = repo_root / ".agents" / "sessions" / "runs" / run_id / "monitor"
    regenerate_sbpl_profile(
        profile_path=profile_path,
        cwd=repo_root,
        git_write=git_write_bool,
        run_dir=run_dir,
        host_cache=host_cache,
        write_set=new_write_set,
        run_id=run_id,
        brain=brain,
        allow_protected_paths=allow_protected_paths,
        git_dirs=git_dirs,
        monitor_dir=monitor_dir,
        deny_herdr_sock=deny_herdr_sock,
        home_dir=home_dir,
        engine=engine,
    )

    cred_before_spawn = _snapshot_tree(eng_state)
    if cred_after_stop != cred_before_spawn:
        raise RespawnError("host-cache engine-state credentials were altered during profile regeneration")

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
        "credentials_preserved": len(cred_before_spawn),
        "spawn_result": spawn_result,
    }
