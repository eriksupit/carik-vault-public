#!/usr/bin/env python3
"""Factory-only optional rebuildable SQLite FTS5 indexer (DEBT-0012).

Pure Python 3.9+ stdlib. Never imported by scripts/ontology_check.py or
scripts/spawn_vault.py, and never bundled into the sterile public package.
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import hashlib
import json
import os
import re
import secrets
import sqlite3
import stat
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import spawn_vault  # noqa: E402

SCHEMA_VERSION = 1
PARSER_VERSION = "1.0.0"
FTS5_TOKENIZER = "unicode61"
DEFAULT_MAX_PASSAGE_BYTES = 65536
DATA_FIRMLINK_PREFIX = "/System/Volumes/Data"

CLOUD_SYNC_MARKERS = (
    "Library/CloudStorage",
    "Library/Mobile Documents",
    "Dropbox",
    "OneDrive",
    "Google Drive",
)

SENSITIVE_HOME_DIRS = (
    ".ssh",
    ".aws",
    ".gnupg",
    ".kube",
    ".config",
    ".gemini",
    ".codex",
    ".claude",
    "Library/LaunchAgents",
)

SENSITIVE_HOME_FILES = (
    ".netrc",
    ".zshrc",
    ".bashrc",
    ".bash_profile",
    ".zprofile",
    ".profile",
    ".npmrc",
    ".pypirc",
    ".gitconfig",
)

STANDARD_DB_NAME = "vault-fts5.sqlite"
PRIVATE_DB_NAME = "owner-private-fts5.sqlite"
PRIVATE_PATHS_NAME = "owner-private-paths.json"
OPT_IN_NAME = "opt-in.json"
LOCK_NAME = ".index.lock"

_EXCLUDED_DIR_NAMES = frozenset({
    ".git",
    "__pycache__",
    "node_modules",
    ".venv",
    "venv",
    "generated_images",
    ".obsidian",
})

_EXCLUDED_PREFIXES = (
    ".agents/index/",
    ".agents/sessions/",
    ".agents/previews/",
    ".agents/telemetry/",
    ".agents/archive/",
    ".agents/approvals/",
    ".agents/incidents/archive/",
    "work/archive/",
    "work/build/",
)

_BINARY_EXTS = frozenset({
    ".zip", ".tar", ".gz", ".bz2", ".xz", ".7z", ".rar",
    ".pdf", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".ico", ".tiff", ".heic", ".svg",
    ".mp4", ".mov", ".avi", ".mkv", ".webm", ".mp3", ".wav", ".ogg", ".m4a", ".flac",
    ".sqlite", ".sqlite3", ".db", ".pyc", ".pyo", ".so", ".dylib", ".dll", ".exe", ".bin",
    ".pem", ".key", ".p12", ".pfx", ".woff", ".woff2", ".ttf", ".otf",
})

_TEXT_EXTS = frozenset({".md", ".txt", ".yaml", ".yml", ".json"})

_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
_ATX_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_FRONTMATTER_KV_RE = re.compile(r"^([A-Za-z0-9_-]+)\s*:\s*(.*?)\s*$")
_SOURCES_YAML_BLOCK_RE = re.compile(r"```yaml\s*\n(.*?)\n```", re.DOTALL)
_FTS5_TOKEN_RE = re.compile(r"[0-9A-Za-z_\u00C0-\u024F]+")


def _normalize_realpath(path: Path) -> str:
    resolved = os.path.realpath(str(path))
    if resolved == DATA_FIRMLINK_PREFIX:
        return "/"
    if resolved.startswith(DATA_FIRMLINK_PREFIX + "/"):
        return resolved[len(DATA_FIRMLINK_PREFIX):]
    return resolved


def compute_vault_id(vault_root: Path) -> str:
    canonical = _normalize_realpath(vault_root)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _fsync_dir(directory: Path) -> None:
    try:
        fd = os.open(str(directory), os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError:
        pass


def _atomic_write_bytes(path: Path, data: bytes, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.parent / f"{path.name}.tmp.{os.getpid()}.{secrets.token_hex(6)}"
    fd = os.open(str(tmp_path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp_path, mode)
        os.replace(tmp_path, path)
        _fsync_dir(path.parent)
    except BaseException:
        with contextlib.suppress(OSError):
            tmp_path.unlink()
        raise


def probe_fts5_support(tokenizer: str = FTS5_TOKENIZER) -> tuple[bool, str]:
    if tokenizer != FTS5_TOKENIZER:
        return False, f"unsupported tokenizer: {tokenizer}"
    try:
        conn = sqlite3.connect(":memory:")
        try:
            conn.execute(f"CREATE VIRTUAL TABLE _probe_fts USING fts5(heading, body, tokenize='{tokenizer}')")
            conn.execute("INSERT INTO _probe_fts(heading, body) VALUES (?, ?)", ("h", "carik probe ok"))
            row = conn.execute("SELECT rowid FROM _probe_fts WHERE _probe_fts MATCH 'probe'").fetchone()
            if not row:
                return False, "fts5 match returned no row"
            return True, f"sqlite {sqlite3.sqlite_version} fts5 {tokenizer} ok"
        finally:
            conn.close()
    except sqlite3.Error as exc:
        return False, f"sqlite fts5 unavailable: {exc}"


def _path_has_cloud_sync_marker(path: Path) -> str | None:
    normalized = _normalize_realpath(path)
    parts = [p.casefold() for p in Path(normalized).parts]
    for marker in CLOUD_SYNC_MARKERS:
        m_parts = [p.casefold() for p in marker.split("/")]
        n = len(m_parts)
        for idx in range(len(parts) - n + 1):
            if parts[idx:idx + n] == m_parts:
                return marker
    return None


def _is_sensitive_home_path(path: Path) -> bool:
    home_env = os.environ.get("HOME")
    if not home_env:
        return False
    home_norm = _normalize_realpath(Path(home_env))
    target_norm = _normalize_realpath(path)
    for rel in SENSITIVE_HOME_DIRS:
        prefix = os.path.normpath(os.path.join(home_norm, rel))
        if target_norm == prefix or target_norm.startswith(prefix + "/"):
            return True
    for rel in SENSITIVE_HOME_FILES:
        file_p = os.path.normpath(os.path.join(home_norm, rel))
        if target_norm == file_p:
            return True
    return False


def _authorized_external_prefixes(vault_root: Path) -> list[str]:
    prefixes: list[str] = []
    env_val = os.environ.get("VAULT_ALLOW_EXTERNAL", "")
    if env_val.strip():
        for raw in re.split(r"[\n:]", env_val):
            entry = raw.strip()
            if entry:
                prefixes.append(_normalize_realpath(Path(entry).expanduser()))
    allow_file = vault_root / ".agents" / "allow-external"
    try:
        st = os.lstat(allow_file)
        if stat.S_ISREG(st.st_mode):
            for line in allow_file.read_text(encoding="utf-8").splitlines():
                stripped = line.strip()
                if stripped and not stripped.startswith("#"):
                    prefixes.append(_normalize_realpath(Path(stripped).expanduser()))
    except OSError:
        pass
    return prefixes


def _is_external_authorized(vault_root: Path, external_cache_dir: Path) -> bool:
    target_norm = _normalize_realpath(external_cache_dir)
    for prefix in _authorized_external_prefixes(vault_root):
        if target_norm == prefix or target_norm.startswith(prefix + "/"):
            return True
    return False


def _is_git_vault(vault_root: Path) -> bool:
    git_marker = vault_root / ".git"
    return git_marker.exists()


def _git_check_ignore_non_negated(vault_root: Path, rel_paths: list[str]) -> tuple[bool, str]:
    if not _is_git_vault(vault_root):
        return True, "non-git vault"
    for rel in rel_paths:
        try:
            proc = subprocess.run(
                ["git", "check-ignore", "-v", "--", rel],
                cwd=str(vault_root),
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return False, f"git check-ignore failed for {rel}: {exc}"
        if proc.returncode != 0:
            return False, f"{rel} is not ignored by .gitignore"
        lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
        if not lines:
            return False, f"{rel} produced empty git check-ignore output"
        first_meta = lines[-1].split("\t", 1)[0]
        parts = first_meta.split(":", 2)
        pattern = parts[2] if len(parts) == 3 else first_meta
        if pattern.startswith("!"):
            return False, f"{rel} matched negated gitignore rule: {pattern}"
    return True, "gitignored"


def _resolve_index_dir(vault_root: Path, external_cache_dir: Path | None = None) -> Path:
    if external_cache_dir is not None:
        return external_cache_dir / compute_vault_id(vault_root)
    return vault_root / ".agents" / "index"


def check_storage_safety(
    vault_root: Path,
    *,
    external_cache_dir: Path | None = None,
) -> dict[str, object]:
    vault_root = Path(vault_root)
    index_dir = _resolve_index_dir(vault_root, external_cache_dir)
    if external_cache_dir is not None:
        if _is_sensitive_home_path(external_cache_dir):
            return {
                "safe": False,
                "reason": "sensitive_home_dir_denied",
                "index_dir": str(index_dir),
                "cloud_sync_marker": None,
            }
        ext_sync = _path_has_cloud_sync_marker(external_cache_dir)
        if ext_sync is not None:
            return {
                "safe": False,
                "reason": f"external_cache_in_cloud_sync:{ext_sync}",
                "index_dir": str(index_dir),
                "cloud_sync_marker": ext_sync,
            }
        if not _is_external_authorized(vault_root, external_cache_dir):
            return {
                "safe": False,
                "reason": "external_cache_not_authorized",
                "index_dir": str(index_dir),
                "cloud_sync_marker": None,
            }
        return {
            "safe": True,
            "reason": "authorized_external_cache",
            "index_dir": str(index_dir),
            "cloud_sync_marker": None,
        }

    sync_marker = _path_has_cloud_sync_marker(vault_root)
    if sync_marker is not None:
        return {
            "safe": False,
            "reason": f"cloud_sync_detected:{sync_marker}",
            "index_dir": str(index_dir),
            "cloud_sync_marker": sync_marker,
        }

    ig_ok, ig_detail = _git_check_ignore_non_negated(vault_root, [".agents/index/vault-fts5.sqlite"])
    if not ig_ok:
        return {
            "safe": False,
            "reason": f"gitignore_guard_failed:{ig_detail}",
            "index_dir": str(index_dir),
            "cloud_sync_marker": None,
        }

    return {
        "safe": True,
        "reason": "vault_local_safe",
        "index_dir": str(index_dir),
        "cloud_sync_marker": None,
    }


def _read_opt_in_flag(index_dir: Path) -> bool:
    opt_file = index_dir / OPT_IN_NAME
    try:
        st = os.lstat(opt_file)
        if not stat.S_ISREG(st.st_mode):
            return False
        data = json.loads(opt_file.read_text(encoding="utf-8"))
        return isinstance(data, dict) and data.get("owner_private_index") is True
    except (OSError, ValueError):
        return False


def _is_safe_private_relpath(rel_path: str) -> bool:
    if not isinstance(rel_path, str) or not rel_path or "\x00" in rel_path or "\\" in rel_path:
        return False
    parts = rel_path.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return False
    if len(parts) < 4:
        return False
    return (
        parts[0].casefold() == ".agents"
        and parts[1].casefold() == "ontology"
        and parts[2].casefold() == "private"
    )


def _lstat_regular_in_vault_no_symlink(vault_root: Path, rel_path: str) -> bool:
    if not _is_safe_private_relpath(rel_path):
        return False
    cur = vault_root
    parts = rel_path.split("/")
    for idx, part in enumerate(parts):
        cur = cur / part
        try:
            st = os.lstat(cur)
        except OSError:
            return False
        if stat.S_ISLNK(st.st_mode):
            return False
        if idx < len(parts) - 1:
            if not stat.S_ISDIR(st.st_mode):
                return False
        else:
            if not stat.S_ISREG(st.st_mode):
                return False
    return True


def _unlink_owner_private_family(index_dir: Path) -> list[str]:
    removed: list[str] = []
    if not index_dir.is_dir():
        return removed
    try:
        entries = list(index_dir.iterdir())
    except OSError:
        return removed
    for entry in entries:
        if entry.name.casefold().startswith("owner-private-"):
            try:
                if entry.is_dir() and not entry.is_symlink():
                    continue
                entry.unlink()
                removed.append(str(entry))
            except OSError:
                pass
    if removed:
        _fsync_dir(index_dir)
    return removed


def _candidate_index_dirs_for_purge(
    vault_root: Path,
    external_cache_dir: Path | None = None,
) -> list[Path]:
    dirs: list[Path] = [vault_root / ".agents" / "index"]
    if external_cache_dir is not None:
        ext_sub = external_cache_dir / compute_vault_id(vault_root)
        if ext_sub not in dirs:
            dirs.append(ext_sub)
    return dirs


def purge_stale_private_cache(
    vault_root: Path,
    *,
    external_cache_dir: Path | None = None,
) -> dict[str, object]:
    """Pre-work lstat-only hygiene purge across all invocations.

    Never opens owner-private-fts5.sqlite and never reads private file contents.
    """
    vault_root = Path(vault_root)
    purged_files: list[str] = []
    reasons: list[str] = []

    priv_dir = vault_root / ".agents" / "ontology" / "private"
    try:
        priv_st = os.lstat(priv_dir)
        priv_dir_present = stat.S_ISDIR(priv_st.st_mode) and not stat.S_ISLNK(priv_st.st_mode)
    except OSError:
        priv_dir_present = False

    for index_dir in _candidate_index_dirs_for_purge(vault_root, external_cache_dir):
        try:
            idx_st = os.lstat(index_dir)
            if not stat.S_ISDIR(idx_st.st_mode) or stat.S_ISLNK(idx_st.st_mode):
                continue
        except OSError:
            continue

        try:
            priv_entries = [
                p for p in index_dir.iterdir()
                if p.name.casefold().startswith("owner-private-")
            ]
        except OSError:
            continue
        if not priv_entries:
            continue

        opt_enabled = _read_opt_in_flag(index_dir)
        should_purge = False
        purge_reason = ""

        if not opt_enabled:
            should_purge = True
            purge_reason = "opt_in_disabled_or_missing"
        elif not priv_dir_present:
            should_purge = True
            purge_reason = "private_ontology_dir_absent"
        else:
            paths_file = index_dir / PRIVATE_PATHS_NAME
            try:
                pf_st = os.lstat(paths_file)
                if not stat.S_ISREG(pf_st.st_mode):
                    should_purge = True
                    purge_reason = "owner_private_paths_not_regular"
                else:
                    recorded = json.loads(paths_file.read_text(encoding="utf-8"))
                    if not isinstance(recorded, list) or not all(isinstance(x, str) for x in recorded):
                        should_purge = True
                        purge_reason = "owner_private_paths_corrupt"
                    else:
                        for rel_path in recorded:
                            if not _lstat_regular_in_vault_no_symlink(vault_root, rel_path):
                                should_purge = True
                                purge_reason = f"private_path_missing_or_non_regular:{rel_path}"
                                break
            except (OSError, ValueError):
                should_purge = True
                purge_reason = "owner_private_paths_missing_or_unreadable"

        if should_purge:
            removed = _unlink_owner_private_family(index_dir)
            purged_files.extend(removed)
            reasons.append(purge_reason)

    return {
        "purged": bool(purged_files),
        "removed_files": sorted(purged_files),
        "reasons": reasons,
    }


def set_owner_private_opt_in(
    vault_root: Path,
    enabled: bool,
    *,
    external_cache_dir: Path | None = None,
) -> dict[str, object]:
    vault_root = Path(vault_root)
    purge_stale_private_cache(vault_root, external_cache_dir=external_cache_dir)
    safety = check_storage_safety(vault_root, external_cache_dir=external_cache_dir)
    index_dir = Path(str(safety["index_dir"]))

    if not enabled:
        if index_dir.is_dir():
            opt_file = index_dir / OPT_IN_NAME
            if opt_file.exists() or opt_file.is_symlink():
                _atomic_write_bytes(
                    opt_file,
                    (json.dumps({"owner_private_index": False}, indent=2) + "\n").encode("utf-8"),
                    mode=0o600,
                )
        purge = purge_stale_private_cache(vault_root, external_cache_dir=external_cache_dir)
        return {
            "status": "updated",
            "owner_private_index": False,
            "purged_files": purge["removed_files"],
            "authorized": "no",
        }

    if not safety["safe"]:
        return {
            "status": "refused",
            "owner_private_index": False,
            "reason": safety["reason"],
            "authorized": "no",
        }

    ig_ok, ig_detail = _git_check_ignore_non_negated(
        vault_root,
        [
            "PERSONA-PEMILIK.md",
            ".agents/ontology/private/owner.yaml",
            ".agents/index/owner-private-fts5.sqlite",
        ],
    )
    if not ig_ok:
        return {
            "status": "refused",
            "owner_private_index": False,
            "reason": f"private_gitignore_guard_failed:{ig_detail}",
            "authorized": "no",
        }

    index_dir.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(OSError):
        os.chmod(index_dir, 0o700)
    _atomic_write_bytes(
        index_dir / OPT_IN_NAME,
        (json.dumps({"owner_private_index": True}, indent=2) + "\n").encode("utf-8"),
        mode=0o600,
    )
    return {
        "status": "updated",
        "owner_private_index": True,
        "index_dir": str(index_dir),
        "authorized": "no",
    }


def _load_registered_raw_kb_paths(vault_root: Path) -> set[str]:
    sources_path = vault_root / "raw-kb" / "SOURCES.md"
    try:
        st = os.lstat(sources_path)
        if not stat.S_ISREG(st.st_mode):
            return set()
        text = sources_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return set()

    registered: set[str] = set()
    for match in _SOURCES_YAML_BLOCK_RE.finditer(text):
        block = match.group(1)
        local_path = ""
        reg_status = ""
        for line in block.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            kv = _FRONTMATTER_KV_RE.match(stripped)
            if not kv:
                continue
            key, val = kv.group(1).strip(), kv.group(2).strip().strip("\"'")
            if key == "local_path":
                local_path = val.replace("\\", "/").lstrip("./")
            elif key == "registration_status":
                reg_status = val.casefold()
        if local_path and reg_status == "registered":
            if local_path.startswith(("raw-kb/user-provided/", "raw-kb/agent-acquired/")):
                registered.add(local_path)
    return registered


def _is_hard_excluded_relpath(rel_posix: str) -> bool:
    folded = rel_posix.casefold()
    parts = rel_posix.split("/")
    folded_parts = [p.casefold() for p in parts]
    base = folded_parts[-1]

    if base == "persona-pemilik.md":
        return True
    if any(p in _EXCLUDED_DIR_NAMES for p in folded_parts[:-1]):
        return True
    if folded == ".agents/allow-external":
        return True
    if any(folded.startswith(pref) for pref in _EXCLUDED_PREFIXES):
        return True
    if base == ".env" or base.startswith(".env.") or base.endswith(".env"):
        return True
    if "id_rsa" in base:
        return True
    ext = Path(base).suffix
    if ext in _BINARY_EXTS:
        return True
    if "generated-media" in folded_parts[:-1] and ext != ".md":
        return True
    return False


def _classify_permitted_path(
    rel_posix: str,
    *,
    access_scope: str,
    registered_raw_kb: set[str],
) -> tuple[str, str, str] | None:
    """Return (domain, ownership, access_tier) or None if excluded."""
    if _is_hard_excluded_relpath(rel_posix):
        return None
    folded = rel_posix.casefold()
    ext = Path(folded).suffix

    if folded.startswith(".agents/ontology/private/"):
        if access_scope != "owner_private":
            return None
        if ext == ".yaml":
            return ("owner", "owner", "owner_private")
        return None

    if access_scope == "owner_private":
        return None

    # Domain 1: harness
    if (
        (rel_posix.startswith(".agents/skills/harness-aware/references/") and ext == ".md")
        or (rel_posix.startswith(".agents/ontology/system/harness/") and ext == ".yaml")
    ):
        return ("harness", "sys", "standard")
    if (
        (rel_posix.startswith(".agents/harness/") and ext == ".md")
        or (rel_posix.startswith(".agents/ontology/workspace/harness/") and ext == ".yaml")
    ):
        return ("harness", "ws", "standard")

    # Domain 2: skills
    parts = rel_posix.split("/")
    if (
        (len(parts) == 4 and parts[0] == ".agents" and parts[1] == "skills" and parts[3] == "SKILL.md")
        or rel_posix == ".agents/skills/manifest.json"
        or (rel_posix.startswith(".agents/ontology/system/skills/") and ext == ".yaml")
    ):
        return ("skills", "sys", "standard")
    if rel_posix.startswith(".agents/ontology/workspace/skills/") and ext == ".yaml":
        return ("skills", "ws", "standard")

    # Domain 3: governance
    if (
        rel_posix in ("CARIK-CHARTER.md", "CREATIVE-LAW.md", "AGENTS.md", "WORKFLOW.md")
        or (rel_posix.startswith(".agents/ontology/system/governance/") and ext == ".yaml")
    ):
        return ("governance", "sys", "standard")
    if (
        rel_posix == ".agents/Incidents.md"
        or (rel_posix.startswith(".agents/incidents/") and ext == ".md")
        or (rel_posix.startswith("notes/meeting-minutes/") and ext == ".md")
        or (rel_posix.startswith(".agents/ontology/workspace/governance/") and ext == ".yaml")
    ):
        return ("governance", "ws", "standard")

    # Domain 4: memory
    if (
        rel_posix in (".agents/Memory.md", ".agents/Context.md", ".agents/Lessons.md")
        or (rel_posix.startswith(".agents/memory/") and ext == ".md")
        or (rel_posix.startswith(".agents/ontology/workspace/memory/") and ext == ".yaml")
    ):
        return ("memory", "ws", "standard")

    # Domain 5: project
    if (
        rel_posix in ("SCOPE.md", ".agents/Debt.md")
        or (rel_posix.startswith("docs/design/") and ext == ".md")
        or (rel_posix.startswith("handoff/") and ext == ".md")
        or (rel_posix.startswith("work/implementation-plan/") and ext == ".md")
        or (rel_posix.startswith("work/review/") and ext == ".md")
        or (rel_posix.startswith("work/verification/") and ext == ".md")
        or (rel_posix.startswith(".agents/ontology/workspace/project/") and ext == ".yaml")
    ):
        return ("project", "ws", "standard")

    # Domain 6: research
    if (
        rel_posix == "raw-kb/SOURCES.md"
        or (rel_posix.startswith("work/research/") and ext == ".md")
        or (rel_posix.startswith(".agents/ontology/workspace/research/") and ext == ".yaml")
    ):
        return ("research", "ws", "standard")
    if rel_posix.startswith(("raw-kb/user-provided/", "raw-kb/agent-acquired/")):
        if rel_posix in registered_raw_kb and ext in (".md", ".txt"):
            return ("research", "ws", "standard")
        return None

    # Domain 8: domain (fallback)
    if (
        (rel_posix.startswith(("notes/", "work/")) and ext in (".md", ".txt"))
        or (rel_posix.startswith(".agents/ontology/workspace/domain/") and ext == ".yaml")
    ):
        return ("domain", "ws", "standard")

    return None


def _is_valid_utf8_text_file(path: Path) -> bool:
    try:
        raw = path.read_bytes()
    except OSError:
        return False
    if b"\x00" in raw:
        return False
    try:
        raw.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def enumerate_permitted_files(
    vault_root: Path,
    *,
    access_scope: str = "standard",
) -> list[dict[str, object]]:
    if access_scope not in ("standard", "owner_private"):
        raise ValueError(f"Unsupported access_scope: {access_scope}")
    vault_root = Path(vault_root)
    root_norm = _normalize_realpath(vault_root)
    registered_raw_kb = _load_registered_raw_kb_paths(vault_root) if access_scope == "standard" else set()
    results: list[dict[str, object]] = []

    for dirpath, dirnames, filenames in os.walk(str(vault_root), followlinks=False):
        cur_dir = Path(dirpath)
        rel_dir = cur_dir.relative_to(vault_root).as_posix()
        rel_dir_prefix = "" if rel_dir == "." else rel_dir + "/"

        kept_dirs: list[str] = []
        for dname in sorted(dirnames):
            d_rel = rel_dir_prefix + dname
            d_folded = d_rel.casefold()
            if dname.casefold() in _EXCLUDED_DIR_NAMES:
                continue
            if any((d_folded + "/").startswith(pref) for pref in _EXCLUDED_PREFIXES):
                continue
            if access_scope == "standard" and (d_folded + "/").startswith(".agents/ontology/private/"):
                continue
            d_path = cur_dir / dname
            try:
                d_st = os.lstat(d_path)
            except OSError:
                continue
            if stat.S_ISLNK(d_st.st_mode):
                # Reject symlinks escaping vault root or pointing into denied paths.
                try:
                    resolved = _normalize_realpath(d_path)
                except OSError:
                    continue
                if not (resolved == root_norm or resolved.startswith(root_norm + "/")):
                    continue
                continue
            kept_dirs.append(dname)
        dirnames[:] = kept_dirs

        for fname in sorted(filenames):
            rel_posix = rel_dir_prefix + fname
            cls = _classify_permitted_path(
                rel_posix,
                access_scope=access_scope,
                registered_raw_kb=registered_raw_kb,
            )
            if cls is None:
                continue
            fpath = cur_dir / fname
            try:
                f_st = os.lstat(fpath)
            except OSError:
                continue
            if stat.S_ISLNK(f_st.st_mode):
                try:
                    resolved = _normalize_realpath(fpath)
                except OSError:
                    continue
                if not (resolved == root_norm or resolved.startswith(root_norm + "/")):
                    continue
                target_rel = resolved[len(root_norm) + 1:]
                if _is_hard_excluded_relpath(target_rel):
                    continue
                if access_scope == "standard" and target_rel.casefold().startswith(".agents/ontology/private/"):
                    continue
                if (
                    _classify_permitted_path(
                        target_rel,
                        access_scope=access_scope,
                        registered_raw_kb=registered_raw_kb,
                    )
                    is None
                ):
                    continue
                if not fpath.is_file():
                    continue
            elif not stat.S_ISREG(f_st.st_mode):
                continue

            if not _is_valid_utf8_text_file(fpath):
                continue

            domain, ownership, access_tier = cls
            results.append({
                "path": rel_posix,
                "domain": domain,
                "ownership": ownership,
                "access_tier": access_tier,
                "sha256": _sha256_file(fpath),
            })

    results.sort(key=lambda item: str(item["path"]))
    return results


def _compute_corpus_fingerprint(permitted: list[dict[str, object]]) -> str:
    payload = [
        [str(item["path"]), str(item["domain"]), str(item["ownership"]), str(item["access_tier"])]
        for item in sorted(permitted, key=lambda x: str(x["path"]))
    ]
    raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _parse_frontmatter_fields(text: str) -> tuple[str | None, str | None, str | None]:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None, None, None
    end_idx = None
    for idx in range(1, min(len(lines), 80)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx is None:
        return None, None, None
    kind: str | None = None
    status: str | None = None
    date_val: str | None = None
    for line in lines[1:end_idx]:
        kv = _FRONTMATTER_KV_RE.match(line.strip())
        if not kv:
            continue
        k, v = kv.group(1).strip().casefold(), kv.group(2).strip().strip("\"'")
        if not v:
            continue
        if k in ("type", "kind") and kind is None:
            kind = v
        elif k == "status" and status is None:
            status = v
        elif k in ("date", "updated") and date_val is None:
            date_val = v
    return kind, status, date_val


def _split_large_plain_text(
    text: str,
    max_bytes: int = DEFAULT_MAX_PASSAGE_BYTES,
) -> list[tuple[dict[str, object], str, str, int, int]]:
    lines = text.splitlines()
    total_lines = max(1, len(lines))
    raw_bytes = text.encode("utf-8")
    if len(raw_bytes) <= max_bytes:
        return [({"doc_root": True}, "", text, 1, total_lines)]

    chunks: list[tuple[dict[str, object], str, str, int, int]] = []
    cur_lines: list[str] = []
    cur_bytes = 0
    chunk_start = 1

    def flush(end_line: int) -> None:
        nonlocal cur_lines, cur_bytes
        if not cur_lines:
            return
        body = "\n".join(cur_lines)
        anchor: dict[str, object] = {"doc_root": True}
        if chunks:
            anchor["part"] = len(chunks)
        chunks.append((anchor, "", body, chunk_start, end_line))
        cur_lines = []
        cur_bytes = 0

    for line_no, line in enumerate(lines, start=1):
        line_bytes = len((line + "\n").encode("utf-8"))
        is_blank = not line.strip()
        if cur_lines and cur_bytes + line_bytes > max_bytes and (is_blank or cur_bytes >= max_bytes // 2):
            flush(line_no - 1)
            chunk_start = line_no
        cur_lines.append(line)
        cur_bytes += line_bytes
    flush(total_lines)
    return chunks


def _segment_markdown(text: str) -> list[tuple[dict[str, object], str, str, int, int]]:
    lines = text.splitlines()
    if not lines:
        return [({"doc_root": True}, "", "", 1, 1)]

    fence_char: str | None = None
    fence_len = 0
    stack: list[tuple[int, str]] = []
    headings: list[tuple[int, int, str, tuple[str, ...]]] = []

    for idx, line in enumerate(lines, start=1):
        fm = _FENCE_RE.match(line)
        if fm:
            marker = fm.group(1)
            if fence_char is None:
                fence_char, fence_len = marker[0], len(marker)
            elif marker[0] == fence_char and len(marker) >= fence_len:
                fence_char, fence_len = None, 0
            continue
        if fence_char is not None:
            continue
        hm = _ATX_HEADING_RE.match(line)
        if not hm:
            continue
        level = len(hm.group(1))
        title = hm.group(2).strip()
        while stack and stack[-1][0] >= level:
            stack.pop()
        hpath = tuple(t for _, t in stack) + (title,)
        stack.append((level, title))
        headings.append((idx, level, title, hpath))

    if not headings:
        return _split_large_plain_text(text)

    leaf_counts: dict[str, int] = {}
    path_counts: dict[tuple[str, ...], int] = {}
    for _, _, title, hpath in headings:
        leaf_counts[title] = leaf_counts.get(title, 0) + 1
        path_counts[hpath] = path_counts.get(hpath, 0) + 1

    passages: list[tuple[dict[str, object], str, str, int, int]] = []
    first_heading_line = headings[0][0]
    if first_heading_line > 1:
        preamble = "\n".join(lines[:first_heading_line - 1]).strip()
        if preamble:
            passages.append(({"doc_root": True}, "", preamble, 1, first_heading_line - 1))

    total_lines = len(lines)
    for h_idx, (start_line, _, title, hpath) in enumerate(headings):
        end_line = headings[h_idx + 1][0] - 1 if h_idx + 1 < len(headings) else total_lines
        body = "\n".join(lines[start_line - 1:end_line])
        anchor: dict[str, object] = {"heading": title}
        if leaf_counts[title] > 1:
            anchor["heading_path"] = list(hpath)
        if path_counts[hpath] > 1:
            anchor["needs_line_bounded_reopen"] = True
        passages.append((anchor, title, body, start_line, end_line))

    return passages


def _segment_ontology_yaml(text: str) -> list[tuple[dict[str, object], str, str, int, int]]:
    try:
        doc = spawn_vault.parse_ontology_yaml(text)
    except Exception:
        return _split_large_plain_text(text)

    if not isinstance(doc, dict):
        return _split_large_plain_text(text)

    lines = text.splitlines()
    passages: list[tuple[dict[str, object], str, str, int, int]] = []
    for section in ("entities", "links", "assessments", "metrics"):
        records = doc.get(section)
        if not isinstance(records, list):
            continue
        for rec in records:
            if not isinstance(rec, dict):
                continue
            rec_id = str(rec.get("id") or "")
            if not rec_id:
                continue
            line_start = 1
            for idx, ln in enumerate(lines, start=1):
                if rec_id in ln:
                    line_start = idx
                    break
            parts: list[str] = [rec_id]
            for field in (
                "name", "kind", "definition", "relation", "from", "to",
                "scope_note", "review_status", "provenance", "replaced_by",
            ):
                val = rec.get(field)
                if isinstance(val, str) and val.strip():
                    parts.append(f"{field}: {val.strip()}")
            aliases = rec.get("aliases")
            if isinstance(aliases, list):
                alias_strs = [str(a) for a in aliases if str(a).strip()]
                if alias_strs:
                    parts.append("aliases: " + ", ".join(alias_strs))
            heading = str(rec.get("name") or rec_id)
            body = "\n".join(parts)
            anchor: dict[str, object] = {"record_id": rec_id, "section": section}
            passages.append((anchor, heading, body, line_start, line_start))

    if not passages:
        return [({"doc_root": True}, "", text, 1, max(1, len(lines)))]
    return passages


def _segment_json(text: str) -> list[tuple[dict[str, object], str, str, int, int]]:
    lines = text.splitlines()
    total_lines = max(1, len(lines))
    try:
        obj = json.loads(text)
    except ValueError:
        return _split_large_plain_text(text)
    if not isinstance(obj, dict) or not obj:
        return [({"doc_root": True}, "", text, 1, total_lines)]
    if len(text.encode("utf-8")) <= 4096:
        return [({"doc_root": True}, "", text, 1, total_lines)]
    passages: list[tuple[dict[str, object], str, str, int, int]] = []
    for key in sorted(obj.keys()):
        val_text = json.dumps(obj[key], ensure_ascii=False, sort_keys=True)
        line_start = 1
        needle = f'"{key}"'
        for idx, ln in enumerate(lines, start=1):
            if needle in ln:
                line_start = idx
                break
        passages.append(({"symbol": key}, key, f"{key}: {val_text}", line_start, line_start))
    return passages


def _segment_file(rel_posix: str, text: str) -> list[tuple[dict[str, object], str, str, int, int]]:
    ext = Path(rel_posix.casefold()).suffix
    if ext == ".yaml" and rel_posix.casefold().startswith(".agents/ontology/"):
        return _segment_ontology_yaml(text)
    if ext == ".json":
        return _segment_json(text)
    if ext == ".md":
        return _segment_markdown(text)
    return _split_large_plain_text(text)


def _init_schema(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA journal_mode = DELETE")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute(
        """
        CREATE TABLE meta (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            schema_version INTEGER NOT NULL,
            parser_version TEXT NOT NULL,
            vault_id TEXT NOT NULL,
            corpus_fingerprint TEXT NOT NULL,
            access_scope TEXT NOT NULL CHECK (access_scope IN ('standard', 'owner_private')),
            fts5_tokenizer TEXT NOT NULL,
            built_at_utc TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE documents (
            id INTEGER PRIMARY KEY,
            path TEXT UNIQUE NOT NULL,
            sha256 TEXT NOT NULL,
            domain TEXT NOT NULL,
            ownership TEXT NOT NULL CHECK (ownership IN ('sys', 'ws', 'owner')),
            access_tier TEXT NOT NULL CHECK (access_tier IN ('standard', 'owner_private')),
            kind TEXT,
            status TEXT,
            date TEXT
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE passages (
            id INTEGER PRIMARY KEY,
            document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
            anchor TEXT NOT NULL,
            ordinal INTEGER NOT NULL,
            line_start INTEGER,
            line_end INTEGER,
            UNIQUE(document_id, ordinal)
        )
        """
    )
    conn.execute(
        f"CREATE VIRTUAL TABLE passage_fts USING fts5(heading, body, tokenize='{FTS5_TOKENIZER}')"
    )


def _verify_db_integrity_and_parity(conn: sqlite3.Connection) -> tuple[bool, str]:
    ic = conn.execute("PRAGMA integrity_check").fetchall()
    if ic != [("ok",)]:
        return False, f"integrity_check_failed:{ic}"
    fk = conn.execute("PRAGMA foreign_key_check").fetchall()
    if fk:
        return False, f"foreign_key_check_failed:{fk[:3]}"
    try:
        conn.execute("INSERT INTO passage_fts(passage_fts) VALUES('integrity-check')")
    except sqlite3.Error as exc:
        return False, f"fts5_integrity_check_failed:{exc}"
    p_ids = {r[0] for r in conn.execute("SELECT id FROM passages").fetchall()}
    f_ids = {r[0] for r in conn.execute("SELECT rowid FROM passage_fts").fetchall()}
    if p_ids != f_ids:
        return False, f"rowid_parity_mismatch:passages={len(p_ids)},fts={len(f_ids)}"
    return True, "ok"


def _db_filename(access_scope: str) -> str:
    return STANDARD_DB_NAME if access_scope == "standard" else PRIVATE_DB_NAME


def _sweep_orphan_tmps(index_dir: Path) -> int:
    swept = 0
    if not index_dir.is_dir():
        return 0
    for entry in list(index_dir.iterdir()):
        if ".tmp." in entry.name:
            try:
                if not entry.is_dir() or entry.is_symlink():
                    entry.unlink()
                    swept += 1
            except OSError:
                pass
    return swept


@contextlib.contextmanager
def _try_acquire_writer_lock(index_dir: Path) -> Iterator[bool]:
    index_dir.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(OSError):
        os.chmod(index_dir, 0o700)
    lock_path = index_dir / LOCK_NAME
    fh = open(lock_path, "a+")
    try:
        with contextlib.suppress(OSError):
            os.chmod(lock_path, 0o600)
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        try:
            yield True
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
    finally:
        fh.close()


def _is_writer_lock_held(index_dir: Path) -> bool:
    lock_path = index_dir / LOCK_NAME
    if not lock_path.exists():
        return False
    try:
        fh = open(lock_path, "r")
    except OSError:
        return False
    try:
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        return False
    finally:
        fh.close()


def _check_private_access_prerequisites(
    vault_root: Path,
    index_dir: Path,
) -> tuple[bool, str]:
    if not _read_opt_in_flag(index_dir):
        return False, "owner_private_opt_in_disabled"
    ig_ok, ig_detail = _git_check_ignore_non_negated(
        vault_root,
        [
            "PERSONA-PEMILIK.md",
            ".agents/ontology/private/owner.yaml",
            ".agents/index/owner-private-fts5.sqlite",
        ],
    )
    if not ig_ok:
        return False, f"private_gitignore_guard_failed:{ig_detail}"
    return True, "ok"


def verify_freshness(
    vault_root: Path,
    *,
    access_scope: str = "standard",
    external_cache_dir: Path | None = None,
) -> dict[str, object]:
    vault_root = Path(vault_root)
    purge_stale_private_cache(vault_root, external_cache_dir=external_cache_dir)

    if access_scope not in ("standard", "owner_private"):
        return {"fresh": False, "reason": f"invalid_access_scope:{access_scope}"}

    fts_ok, fts_detail = probe_fts5_support(FTS5_TOKENIZER)
    if not fts_ok:
        return {"fresh": False, "reason": f"fts5_unavailable:{fts_detail}"}

    safety = check_storage_safety(vault_root, external_cache_dir=external_cache_dir)
    if not safety["safe"]:
        return {"fresh": False, "reason": str(safety["reason"])}

    index_dir = Path(str(safety["index_dir"]))
    if access_scope == "owner_private":
        ok_priv, priv_reason = _check_private_access_prerequisites(vault_root, index_dir)
        if not ok_priv:
            return {"fresh": False, "reason": priv_reason}

    if _is_writer_lock_held(index_dir):
        return {"fresh": False, "reason": "index_lock_held"}

    db_path = index_dir / _db_filename(access_scope)
    try:
        st = os.lstat(db_path)
    except OSError:
        return {"fresh": False, "reason": "db_missing"}
    if not stat.S_ISREG(st.st_mode):
        return {"fresh": False, "reason": "db_not_regular_file"}

    permitted = enumerate_permitted_files(vault_root, access_scope=access_scope)
    expected_fp = _compute_corpus_fingerprint(permitted)
    expected_vault_id = compute_vault_id(vault_root)

    try:
        conn = sqlite3.connect(Path(db_path).resolve().as_uri() + "?mode=ro", uri=True)
    except sqlite3.Error as exc:
        return {"fresh": False, "reason": f"db_open_failed:{exc}"}

    try:
        meta = conn.execute(
            "SELECT schema_version, parser_version, vault_id, corpus_fingerprint, access_scope, fts5_tokenizer, built_at_utc "
            "FROM meta WHERE id = 1"
        ).fetchone()
        if not meta:
            return {"fresh": False, "reason": "meta_missing"}
        s_ver, p_ver, v_id, fp, scope, tok, built_at = meta
        if s_ver != SCHEMA_VERSION:
            return {"fresh": False, "reason": f"schema_version_mismatch:{s_ver}"}
        if p_ver != PARSER_VERSION:
            return {"fresh": False, "reason": f"parser_version_mismatch:{p_ver}"}
        if tok != FTS5_TOKENIZER:
            return {"fresh": False, "reason": f"tokenizer_mismatch:{tok}"}
        if scope != access_scope:
            return {"fresh": False, "reason": f"access_scope_mismatch:{scope}"}
        if v_id != expected_vault_id:
            return {"fresh": False, "reason": "vault_id_mismatch"}
        if fp != expected_fp:
            return {"fresh": False, "reason": "corpus_fingerprint_mismatch"}

        db_docs = {
            row[0]: row[1]
            for row in conn.execute("SELECT path, sha256 FROM documents").fetchall()
        }
        if len(db_docs) != len(permitted):
            return {"fresh": False, "reason": "document_count_mismatch"}
        for item in permitted:
            p = str(item["path"])
            if db_docs.get(p) != str(item["sha256"]):
                return {"fresh": False, "reason": f"sha256_mismatch:{p}"}

        p_ids = {r[0] for r in conn.execute("SELECT id FROM passages").fetchall()}
        f_ids = {r[0] for r in conn.execute("SELECT rowid FROM passage_fts").fetchall()}
        if p_ids != f_ids:
            return {"fresh": False, "reason": "rowid_parity_mismatch"}

        return {
            "fresh": True,
            "reason": "fresh",
            "vault_id": expected_vault_id,
            "corpus_fingerprint": expected_fp,
            "permitted_file_count": len(permitted),
            "built_at_utc": built_at,
            "db_path": str(db_path),
        }
    except sqlite3.Error as exc:
        return {"fresh": False, "reason": f"db_corrupt:{exc}"}
    finally:
        conn.close()


def _insert_document_and_passages(
    conn: sqlite3.Connection,
    vault_root: Path,
    item: dict[str, object],
) -> int:
    rel_path = str(item["path"])
    fpath = vault_root / rel_path
    text = fpath.read_text(encoding="utf-8")
    kind, status, date_val = _parse_frontmatter_fields(text) if rel_path.casefold().endswith(".md") else (None, None, None)

    cur = conn.execute(
        """
        INSERT INTO documents(path, sha256, domain, ownership, access_tier, kind, status, date)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            rel_path,
            str(item["sha256"]),
            str(item["domain"]),
            str(item["ownership"]),
            str(item["access_tier"]),
            kind,
            status,
            date_val,
        ),
    )
    doc_id = cur.lastrowid
    assert doc_id is not None

    passages = _segment_file(rel_path, text)
    for ordinal, (anchor_obj, heading, body, line_start, line_end) in enumerate(passages):
        anchor_json = json.dumps(anchor_obj, sort_keys=True, ensure_ascii=False)
        p_cur = conn.execute(
            """
            INSERT INTO passages(document_id, anchor, ordinal, line_start, line_end)
            VALUES (?, ?, ?, ?, ?)
            """,
            (doc_id, anchor_json, ordinal, line_start, line_end),
        )
        p_id = p_cur.lastrowid
        assert p_id is not None
        conn.execute(
            "INSERT INTO passage_fts(rowid, heading, body) VALUES (?, ?, ?)",
            (p_id, heading, body),
        )
    return len(passages)


def _try_incremental_update(
    vault_root: Path,
    db_path: Path,
    permitted: list[dict[str, object]],
    expected_vault_id: str,
    expected_fp: str,
) -> dict[str, object] | None:
    try:
        st = os.lstat(db_path)
        if not stat.S_ISREG(st.st_mode):
            return None
    except OSError:
        return None

    try:
        conn = sqlite3.connect(str(db_path), isolation_level=None)
    except sqlite3.Error:
        return None

    try:
        conn.execute("PRAGMA journal_mode = DELETE")
        conn.execute("PRAGMA foreign_keys = ON")
        ok_int, _ = _verify_db_integrity_and_parity(conn)
        if not ok_int:
            return None
        meta = conn.execute(
            "SELECT schema_version, parser_version, vault_id, corpus_fingerprint, access_scope, fts5_tokenizer "
            "FROM meta WHERE id = 1"
        ).fetchone()
        if not meta:
            return None
        if meta[:3] != (SCHEMA_VERSION, PARSER_VERSION, expected_vault_id):
            return None
        if meta[4] != "standard" or meta[5] != FTS5_TOKENIZER:
            return None

        old_docs = {
            row[1]: (row[0], row[2], row[3], row[4], row[5])
            for row in conn.execute(
                "SELECT id, path, sha256, domain, ownership, access_tier FROM documents"
            ).fetchall()
        }
        new_by_path = {str(item["path"]): item for item in permitted}
        removed_paths = [p for p in old_docs if p not in new_by_path]
        added_paths = [p for p in new_by_path if p not in old_docs]

        # Any non-rename deletion (removed path whose sha256 does not reappear under an added path)
        # MUST fall back to a full atomic rebuild so zero deleted bytes remain in freelist pages.
        added_shas = {str(new_by_path[p]["sha256"]) for p in added_paths}
        for rem_p in removed_paths:
            old_sha = old_docs[rem_p][1]
            if old_sha not in added_shas:
                return None

        changed_paths = [
            p for p, item in new_by_path.items()
            if p in old_docs and (
                old_docs[p][1] != str(item["sha256"])
                or old_docs[p][2] != str(item["domain"])
                or old_docs[p][3] != str(item["ownership"])
                or old_docs[p][4] != str(item["access_tier"])
            )
        ]

        if not removed_paths and not added_paths and not changed_paths and meta[3] == expected_fp:
            return {
                "status": "up_to_date",
                "mode": "none",
                "vault_id": expected_vault_id,
                "corpus_fingerprint": expected_fp,
                "permitted_file_count": len(permitted),
                "db_path": str(db_path),
            }

        built_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        conn.execute("BEGIN IMMEDIATE")
        try:
            for del_p in sorted(set(removed_paths) | set(changed_paths)):
                doc_id = old_docs[del_p][0]
                p_ids = [
                    r[0] for r in conn.execute(
                        "SELECT id FROM passages WHERE document_id = ?", (doc_id,)
                    ).fetchall()
                ]
                for pid in p_ids:
                    conn.execute("DELETE FROM passage_fts WHERE rowid = ?", (pid,))
                conn.execute("DELETE FROM passages WHERE document_id = ?", (doc_id,))
                conn.execute("DELETE FROM documents WHERE id = ?", (doc_id,))

            for add_p in sorted(set(added_paths) | set(changed_paths)):
                _insert_document_and_passages(conn, vault_root, new_by_path[add_p])

            conn.execute(
                "UPDATE meta SET corpus_fingerprint = ?, built_at_utc = ? WHERE id = 1",
                (expected_fp, built_at),
            )
            ok_post, reason_post = _verify_db_integrity_and_parity(conn)
            if not ok_post:
                conn.execute("ROLLBACK")
                return None

            # Post-build hash check to detect mid-build mutation
            rechecked = enumerate_permitted_files(vault_root, access_scope="standard")
            if _compute_corpus_fingerprint(rechecked) != expected_fp or any(
                str(r["sha256"]) != str(new_by_path[str(r["path"])]["sha256"])
                for r in rechecked
            ):
                conn.execute("ROLLBACK")
                return {
                    "status": "aborted_mid_build_mutation",
                    "mode": "incremental",
                    "reason": "source_mutated_during_build",
                }

            conn.execute("COMMIT")
        except BaseException:
            with contextlib.suppress(sqlite3.Error):
                conn.execute("ROLLBACK")
            raise

        return {
            "status": "updated",
            "mode": "incremental",
            "vault_id": expected_vault_id,
            "corpus_fingerprint": expected_fp,
            "permitted_file_count": len(permitted),
            "db_path": str(db_path),
            "built_at_utc": built_at,
        }
    except sqlite3.Error:
        return None
    finally:
        conn.close()


def _unlink_stale_sqlite_siblings(db_path: Path) -> None:
    for suffix in ("-wal", "-shm", "-journal"):
        sib = db_path.parent / (db_path.name + suffix)
        with contextlib.suppress(OSError):
            if sib.exists() or sib.is_symlink():
                sib.unlink()


def build_index(
    vault_root: Path,
    *,
    access_scope: str = "standard",
    force_full_rebuild: bool = False,
    external_cache_dir: Path | None = None,
) -> dict[str, object]:
    vault_root = Path(vault_root)
    purge_stale_private_cache(vault_root, external_cache_dir=external_cache_dir)

    if access_scope not in ("standard", "owner_private"):
        return {"status": "refused", "reason": f"invalid_access_scope:{access_scope}"}

    fts_ok, fts_detail = probe_fts5_support(FTS5_TOKENIZER)
    if not fts_ok:
        return {"status": "refused", "reason": f"fts5_unavailable:{fts_detail}"}

    safety = check_storage_safety(vault_root, external_cache_dir=external_cache_dir)
    if not safety["safe"]:
        return {"status": "refused", "reason": str(safety["reason"])}

    index_dir = Path(str(safety["index_dir"]))
    if access_scope == "owner_private":
        ok_priv, priv_reason = _check_private_access_prerequisites(vault_root, index_dir)
        if not ok_priv:
            return {"status": "refused", "reason": priv_reason}

    with _try_acquire_writer_lock(index_dir) as acquired:
        if not acquired:
            return {"status": "locked", "reason": "index_lock_held"}

        swept = _sweep_orphan_tmps(index_dir)
        permitted = enumerate_permitted_files(vault_root, access_scope=access_scope)
        expected_vault_id = compute_vault_id(vault_root)
        expected_fp = _compute_corpus_fingerprint(permitted)
        db_path = index_dir / _db_filename(access_scope)

        if access_scope == "standard" and not force_full_rebuild:
            inc = _try_incremental_update(vault_root, db_path, permitted, expected_vault_id, expected_fp)
            if inc is not None:
                inc["orphans_swept"] = swept
                return inc

        tmp_db = index_dir / f"{db_path.name}.tmp.{os.getpid()}.{secrets.token_hex(6)}"
        built_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        passage_total = 0

        try:
            fd = os.open(str(tmp_db), os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600)
            os.close(fd)
            os.chmod(tmp_db, 0o600)

            conn = sqlite3.connect(str(tmp_db))
            try:
                _init_schema(conn)
                conn.execute(
                    """
                    INSERT INTO meta(
                        id, schema_version, parser_version, vault_id,
                        corpus_fingerprint, access_scope, fts5_tokenizer, built_at_utc
                    ) VALUES (1, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        SCHEMA_VERSION,
                        PARSER_VERSION,
                        expected_vault_id,
                        expected_fp,
                        access_scope,
                        FTS5_TOKENIZER,
                        built_at,
                    ),
                )
                for item in permitted:
                    passage_total += _insert_document_and_passages(conn, vault_root, item)
                conn.commit()

                ok_check, check_reason = _verify_db_integrity_and_parity(conn)
                if not ok_check:
                    raise RuntimeError(check_reason)
            finally:
                conn.close()

            # Post-build source hash verification before atomic swap
            rechecked = enumerate_permitted_files(vault_root, access_scope=access_scope)
            if _compute_corpus_fingerprint(rechecked) != expected_fp or [
                (r["path"], r["sha256"]) for r in rechecked
            ] != [(r["path"], r["sha256"]) for r in permitted]:
                with contextlib.suppress(OSError):
                    tmp_db.unlink()
                return {
                    "status": "aborted_mid_build_mutation",
                    "mode": "full_rebuild",
                    "reason": "source_mutated_during_build",
                }

            with open(tmp_db, "rb") as fh:
                os.fsync(fh.fileno())
            os.chmod(tmp_db, 0o600)
            _unlink_stale_sqlite_siblings(db_path)
            os.replace(tmp_db, db_path)

            if access_scope == "owner_private":
                sorted_priv_paths = sorted(str(item["path"]) for item in permitted)
                _atomic_write_bytes(
                    index_dir / PRIVATE_PATHS_NAME,
                    (json.dumps(sorted_priv_paths, indent=2, ensure_ascii=False) + "\n").encode("utf-8"),
                    mode=0o600,
                )

            _fsync_dir(index_dir)
            _sweep_orphan_tmps(index_dir)
            return {
                "status": "rebuilt",
                "mode": "full_rebuild",
                "vault_id": expected_vault_id,
                "corpus_fingerprint": expected_fp,
                "permitted_file_count": len(permitted),
                "passage_count": passage_total,
                "db_path": str(db_path),
                "db_bytes": db_path.stat().st_size,
                "built_at_utc": built_at,
                "orphans_swept": swept,
            }
        except BaseException:
            with contextlib.suppress(OSError):
                tmp_db.unlink()
            raise


def _make_e2_hit(
    *,
    path: str,
    anchor: dict[str, object],
    domain: str,
    ownership: str,
    access_tier: str,
    bm25_score: float | None,
    snippet: str,
    line_start: int | None = None,
    line_end: int | None = None,
) -> dict[str, object]:
    hit: dict[str, object] = {
        "path": path,
        "anchor": anchor,
        "domain": domain,
        "ownership": ownership,
        "access_tier": access_tier,
        "bm25": bm25_score,
        "snippet": snippet,
        "evidence_tier": "E2",
        "requires_primary_reopen": True,
        "authorized": "no",
        "available_now": "unknown",
    }
    if line_start is not None:
        hit["line_start"] = line_start
    if line_end is not None:
        hit["line_end"] = line_end
    return hit


def _plain_text_fallback_query(
    vault_root: Path,
    query: str,
    *,
    access_scope: str,
    domains: list[str] | None,
    limit: int,
    fallback_reason: str,
) -> dict[str, object]:
    terms = [t.casefold() for t in _FTS5_TOKEN_RE.findall(query)]
    if not terms:
        return {
            "backend": "plain_text_fallback",
            "fallback_reason": fallback_reason,
            "access_scope": access_scope,
            "hits": [],
            "absence_proven": False,
            "exhaustive_complete": False,
        }

    domain_set = set(domains) if domains else None
    permitted = enumerate_permitted_files(vault_root, access_scope=access_scope)
    candidates: list[tuple[int, str, int, dict[str, object]]] = []

    for item in permitted:
        dom = str(item["domain"])
        if domain_set is not None and dom not in domain_set:
            continue
        rel_path = str(item["path"])
        try:
            text = (vault_root / rel_path).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for ordinal, (anchor_obj, heading, body, line_start, line_end) in enumerate(_segment_file(rel_path, text)):
            haystack = f"{heading}\n{body}".casefold()
            if all(t in haystack for t in terms):
                score = sum(haystack.count(t) for t in terms)
                snippet = body.strip().replace("\n", " ")[:240]
                hit = _make_e2_hit(
                    path=rel_path,
                    anchor=anchor_obj,
                    domain=dom,
                    ownership=str(item["ownership"]),
                    access_tier=str(item["access_tier"]),
                    bm25_score=None,
                    snippet=snippet,
                    line_start=line_start,
                    line_end=line_end,
                )
                candidates.append((-score, rel_path, ordinal, hit))

    candidates.sort(key=lambda row: (row[0], row[1], row[2]))
    return {
        "backend": "plain_text_fallback",
        "fallback_reason": fallback_reason,
        "access_scope": access_scope,
        "hits": [row[3] for row in candidates[:limit]],
        "absence_proven": False,
        "exhaustive_complete": False,
    }


def _safe_fts5_match_query(query: str) -> str:
    tokens = _FTS5_TOKEN_RE.findall(query)
    if not tokens:
        return ""
    return " ".join(f'"{tok}"' for tok in tokens)


def query_index(
    vault_root: Path,
    query: str,
    *,
    access_scope: str = "standard",
    domains: list[str] | None = None,
    limit: int = 20,
    auto_rebuild: bool = False,
    external_cache_dir: Path | None = None,
) -> dict[str, object]:
    vault_root = Path(vault_root)
    purge_stale_private_cache(vault_root, external_cache_dir=external_cache_dir)

    if access_scope not in ("standard", "owner_private"):
        raise ValueError(f"Unsupported access_scope: {access_scope}")

    if access_scope == "owner_private":
        safety = check_storage_safety(vault_root, external_cache_dir=external_cache_dir)
        index_dir = Path(str(safety["index_dir"]))
        ok_priv, priv_reason = _check_private_access_prerequisites(vault_root, index_dir)
        if not ok_priv:
            return {
                "backend": "plain_text_fallback",
                "fallback_reason": priv_reason,
                "access_scope": access_scope,
                "hits": [],
                "absence_proven": False,
                "exhaustive_complete": False,
            }

    fts_ok, fts_detail = probe_fts5_support(FTS5_TOKENIZER)
    if not fts_ok:
        return _plain_text_fallback_query(
            vault_root, query, access_scope=access_scope, domains=domains,
            limit=limit, fallback_reason=f"fts5_unavailable:{fts_detail}",
        )

    fresh = verify_freshness(
        vault_root,
        access_scope=access_scope,
        external_cache_dir=external_cache_dir,
    )
    if not fresh["fresh"] and auto_rebuild:
        b_res = build_index(
            vault_root,
            access_scope=access_scope,
            external_cache_dir=external_cache_dir,
        )
        if b_res.get("status") in ("rebuilt", "updated", "up_to_date"):
            fresh = verify_freshness(
                vault_root,
                access_scope=access_scope,
                external_cache_dir=external_cache_dir,
            )
        else:
            return _plain_text_fallback_query(
                vault_root, query, access_scope=access_scope, domains=domains,
                limit=limit, fallback_reason=str(b_res.get("reason") or b_res.get("status")),
            )

    if not fresh["fresh"]:
        return _plain_text_fallback_query(
            vault_root, query, access_scope=access_scope, domains=domains,
            limit=limit, fallback_reason=str(fresh.get("reason", "stale_index")),
        )

    db_path = Path(str(fresh["db_path"]))
    stripped_query = query.strip()
    if not stripped_query:
        return {
            "backend": "sqlite_fts5",
            "fallback_reason": None,
            "access_scope": access_scope,
            "hits": [],
            "absence_proven": False,
            "exhaustive_complete": False,
        }

    domain_filter = ""
    params: list[object] = []
    if domains:
        placeholders = ", ".join("?" for _ in domains)
        domain_filter = f" AND d.domain IN ({placeholders})"

    sql = (
        "SELECT d.path, d.sha256, d.domain, d.ownership, d.access_tier, "
        "p.anchor, p.ordinal, p.line_start, p.line_end, "
        "bm25(passage_fts) AS score, "
        "snippet(passage_fts, 1, '', '', ' ... ', 24) AS snip "
        "FROM passage_fts "
        "JOIN passages p ON passage_fts.rowid = p.id "
        "JOIN documents d ON p.document_id = d.id "
        "WHERE passage_fts MATCH ? AND d.access_tier = ?"
        f"{domain_filter} "
        "ORDER BY bm25(passage_fts) ASC, d.path ASC, p.ordinal ASC "
        "LIMIT ?"
    )

    try:
        conn = sqlite3.connect(Path(db_path).resolve().as_uri() + "?mode=ro", uri=True)
    except sqlite3.Error as exc:
        return _plain_text_fallback_query(
            vault_root, query, access_scope=access_scope, domains=domains,
            limit=limit, fallback_reason=f"db_open_failed:{exc}",
        )

    try:
        def run_match(match_expr: str) -> list[tuple[Any, ...]]:
            q_params: list[object] = [match_expr, access_scope]
            if domains:
                q_params.extend(domains)
            q_params.append(limit)
            return conn.execute(sql, q_params).fetchall()

        try:
            rows = run_match(stripped_query)
        except sqlite3.OperationalError:
            safe_expr = _safe_fts5_match_query(stripped_query)
            if not safe_expr:
                rows = []
            else:
                rows = run_match(safe_expr)
    except sqlite3.Error as exc:
        return _plain_text_fallback_query(
            vault_root, query, access_scope=access_scope, domains=domains,
            limit=limit, fallback_reason=f"fts5_query_error:{exc}",
        )
    finally:
        conn.close()

    # Pre-publish TOCTOU verification: re-hash every matched file on disk before returning hits
    verified_hits: list[dict[str, object]] = []
    checked_shas: dict[str, str] = {}
    for row in rows:
        rel_path, indexed_sha, domain, ownership, access_tier, anchor_raw, _ord, l_start, l_end, score, snip = row
        if rel_path not in checked_shas:
            target_file = vault_root / rel_path
            try:
                checked_shas[rel_path] = _sha256_file(target_file)
            except OSError:
                return _plain_text_fallback_query(
                    vault_root, query, access_scope=access_scope, domains=domains,
                    limit=limit, fallback_reason=f"toctou_file_vanished:{rel_path}",
                )
        if checked_shas[rel_path] != indexed_sha:
            return _plain_text_fallback_query(
                vault_root, query, access_scope=access_scope, domains=domains,
                limit=limit, fallback_reason=f"toctou_source_mutated:{rel_path}",
            )
        try:
            anchor_obj = json.loads(anchor_raw)
        except ValueError:
            anchor_obj = {"doc_root": True}
        verified_hits.append(
            _make_e2_hit(
                path=rel_path,
                anchor=anchor_obj,
                domain=domain,
                ownership=ownership,
                access_tier=access_tier,
                bm25_score=float(score),
                snippet=str(snip or ""),
                line_start=l_start,
                line_end=l_end,
            )
        )

    return {
        "backend": "sqlite_fts5",
        "fallback_reason": None,
        "access_scope": access_scope,
        "vault_id": fresh["vault_id"],
        "corpus_fingerprint": fresh["corpus_fingerprint"],
        "hits": verified_hits,
        "absence_proven": False,
        "exhaustive_complete": False,
    }


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Optional rebuildable SQLite FTS5 indexer (DEBT-0012).")
    sub = parser.add_subparsers(dest="command", required=True)

    def add_common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--vault", default=".", help="Path to target Carik vault root.")
        p.add_argument("--external-cache-dir", default=None, help="Optional owner-authorized external cache directory.")
        p.add_argument("--json", action="store_true", help="Emit JSON output.")

    p_probe = sub.add_parser("probe", help="Probe SQLite FTS5 unicode61 availability.")
    add_common(p_probe)

    p_status = sub.add_parser("status", help="Inspect storage safety and index freshness.")
    add_common(p_status)
    p_status.add_argument("--scope", choices=("standard", "owner_private"), default="standard")

    p_build = sub.add_parser("build", help="Build or atomically rebuild the index.")
    add_common(p_build)
    p_build.add_argument("--scope", choices=("standard", "owner_private"), default="standard")
    p_build.add_argument("--force", action="store_true", help="Force full atomic rebuild.")

    p_query = sub.add_parser("query", help="Query index with automatic plain-text fallback.")
    add_common(p_query)
    p_query.add_argument("--query", required=True, help="Search query string.")
    p_query.add_argument("--scope", choices=("standard", "owner_private"), default="standard")
    p_query.add_argument("--domain", action="append", default=None, help="Filter by domain (repeatable).")
    p_query.add_argument("--limit", type=int, default=20)
    p_query.add_argument("--auto-rebuild", action="store_true")

    p_opt = sub.add_parser("opt-in", help="Enable or disable private .agents/ontology/private/ opt-in.")
    add_common(p_opt)
    grp = p_opt.add_mutually_exclusive_group(required=True)
    grp.add_argument("--enable", action="store_true")
    grp.add_argument("--disable", action="store_true")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_arg_parser()
    args = parser.parse_args(argv)
    vault_root = Path(args.vault)
    ext_dir = Path(args.external_cache_dir) if args.external_cache_dir else None

    if args.command == "probe":
        purge = purge_stale_private_cache(vault_root, external_cache_dir=ext_dir)
        ok, detail = probe_fts5_support(FTS5_TOKENIZER)
        payload: dict[str, object] = {
            "fts5_available": ok,
            "tokenizer": FTS5_TOKENIZER,
            "sqlite_version": sqlite3.sqlite_version,
            "detail": detail,
            "private_cache_purge": purge,
        }
    elif args.command == "status":
        safety = check_storage_safety(vault_root, external_cache_dir=ext_dir)
        fresh = verify_freshness(vault_root, access_scope=args.scope, external_cache_dir=ext_dir)
        payload = {"storage_safety": safety, "freshness": fresh}
    elif args.command == "build":
        payload = build_index(
            vault_root,
            access_scope=args.scope,
            force_full_rebuild=args.force,
            external_cache_dir=ext_dir,
        )
    elif args.command == "query":
        payload = query_index(
            vault_root,
            args.query,
            access_scope=args.scope,
            domains=args.domain,
            limit=args.limit,
            auto_rebuild=args.auto_rebuild,
            external_cache_dir=ext_dir,
        )
    elif args.command == "opt-in":
        payload = set_owner_private_opt_in(
            vault_root,
            bool(args.enable),
            external_cache_dir=ext_dir,
        )
    else:
        return 2

    if args.json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        print(json.dumps(payload, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
