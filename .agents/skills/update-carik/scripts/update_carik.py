#!/usr/bin/env python3
"""Preview a verified release; apply only the reviewed plan under an exclusive lock."""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import ast
import datetime as dt
import difflib
import fnmatch
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

# Import only the running vault's helpers, never code from a downloaded release.
sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
from scripts.skill_store import implementation_digest
from scripts.spawn_vault import (
    APP_BUILD_CHILD_RUNTIME_SCRIPTS,
    app_build_anchor_overrides,
    legacy_app_build_release_digests,
    profile_release_metadata,
    profile_skills,
    project_sys_ontology_tree,
)

DEFAULT_RELEASE_ZIP_URL = (
    "https://raw.githubusercontent.com/eriksupit/carik-vault-public/main/work/build/carik-vault-release.zip"
)
DEFAULT_PROTECTED_USER_PATHS = (
    "SCOPE.md",
    "PERSONA-PEMILIK.md",
    "ATURAN-LOKAL.md",
    "writing-style/",
    "work/",
    "notes/",
    "raw-kb/",
    "handoff/",
    ".agents/Memory.md",
    ".agents/memory/",
    ".agents/Context.md",
    ".agents/Lessons.md",
    ".agents/SOUL.md",
    ".agents/update-protect.txt",
    ".agents/Debt.md",
    ".agents/Incidents.md",
    ".agents/incidents/",
    ".agents/hooks/checks/",
    ".agents/approvals/",
    ".agents/sessions/",
    ".agents/archive/",
    ".agents/ontology/workspace/",
    ".agents/ontology/private/",
    ".agents/harness/",
    ".obsidian/",
    ".agents/index/",
    ".agents/agent-identity.md",
)

WAVE2_CLAUDE_AGENT_PATHS = (
    ".claude/agents/carik-brain-read.md",
    ".claude/agents/carik-brain-write.md",
)
WAVE2_CLAUDE_AGENT_SET = frozenset(WAVE2_CLAUDE_AGENT_PATHS)
EXACT_PRIOR_OWNED_SET = WAVE2_CLAUDE_AGENT_SET | frozenset({
    ".agents/ontology/README.md",
    ".agents/ontology/system/",
})
WAVE2_CLAUDE_LEASE_MATCHER = "Agent|Task|Write|Edit|NotebookEdit|Bash"
WAVE2_APPROVED_LAUNCHER_COMMAND = (
    "command -v python3 >/dev/null 2>&1 || { printf 'brain-lease-guard: python3 unavailable (fail-closed)\\n' >&2; exit 2; }; "
    '[ -f "$CLAUDE_PROJECT_DIR/.agents/hooks/brain-lease-guard.py" ] && [ ! -L "$CLAUDE_PROJECT_DIR/.agents/hooks/brain-lease-guard.py" ] || { printf \'brain-lease-guard: hook unavailable (fail-closed)\\n\' >&2; exit 2; }; '
    'err=$(python3 "$CLAUDE_PROJECT_DIR/.agents/hooks/brain-lease-guard.py" 2>&1 >/dev/null); rc=$?; '
    '[ "$rc" -eq 0 ] && exit 0; if [ "$rc" -eq 2 ]; then case "$err" in '
    "'Stale session selector. After confirming all agents have exited, run: rm -- .agents/sessions/runs/.claude-sessions/'*.json) "
    '[ "$(printf \'%s\\n\' "$err" | wc -l)" -eq 1 ] && { printf \'%s\\n\' "$err" >&2; exit 2; } ;; esac; '
    "printf 'brain-lease-guard: denied (fail-closed)\\n' >&2; exit 2; fi; "
    "printf 'brain-lease-guard: startup or runtime failure (fail-closed)\\n' >&2; exit 2"
)
WAVE2_CORRELATED_COMPONENTS = (
    ".claude/settings.json",
    ".agents/hooks/brain-lease-guard.py",
    ".claude/agents/carik-brain-read.md",
    ".claude/agents/carik-brain-write.md",
    ".agents/hooks/parity-exemptions.json",
)
WAVE2_APPROVED_AGENT_TOOLS = {
    ".claude/agents/carik-brain-read.md": ("carik-brain-read", ("Read", "Grep", "Glob")),
    ".claude/agents/carik-brain-write.md": ("carik-brain-write", ("Read", "Grep", "Glob", "Write", "Edit")),
}
WAVE2_FORBIDDEN_AGENT_KEYS = frozenset({"role", "skills", "write_envelope", "memory", "mcpServers", "permissionMode"})
_HOOK_PATH_RE = re.compile(r"hooks/([\w-]+\.py)")
_HOOK_DIRECT_RE = re.compile(r"direct\s+([\w-]+\.py)")
_HOOK_QUOTED_RE = re.compile(r"""["']([\w-]+\.py)["']""")
_NOT_A_GATE = frozenset({
    "telemetry.py",
    "registry.py",
    "parity.py",
    "interview_credential_redactor.py",
    "codex-adapter.py",
    "antigravity-adapter.py",
    "deepseek-adapter.py",
})
_CLASS_C_REQUIRED_GUARDS = ("vault-boundary-guard.py", "git-scope-guard.py")

APP_BUILD_UPSTREAM_OWNED_PATHS = (
    ".agents/agent-sources/",
    ".agents/licenses/",
    "CARIK-CHARTER.md",
    ".agents/carik-release.json",
    ".agents/commands/",
    ".agents/hooks.json",
    ".agents/hooks/",
    ".agents/Indonesian-Logic-Language.md",
    ".agents/skills/CARIK-SKILLS-FORMAT.md",
    ".agents/skills/README.md",
    ".agents/skills/manifest.json",
    ".claude/settings.json",
    ".claude/agents/carik-brain-read.md",
    ".claude/agents/carik-brain-write.md",
    ".codex/hooks.json",
    "profiles/",
    "scripts/",
)

APP_BUILD_PROTECTED_USER_PATHS = (
    "AGENTS.md",
    "README.md",
    "WORKFLOW.md",
    "CREATIVE-LAW.md",
    "MULAI-DARI-SINI.md",
    "CLAUDE.md",
    "SCOPE.md",
    "ATURAN-LOKAL.md",
    "PERSONA-PEMILIK.md",
    "writing-style/",
    "work/",
    "notes/",
    "raw-kb/",
    "handoff/",
    "docs/",
    ".agents/Memory.md",
    ".agents/memory/",
    ".agents/Context.md",
    ".agents/Lessons.md",
    ".agents/SOUL.md",
    ".agents/update-protect.txt",
    ".agents/Debt.md",
    ".agents/Incidents.md",
    ".agents/archive/",
    ".agents/previews/",
    ".agents/sessions/",
    ".agents/incidents/",
    ".agents/hooks/checks/",
    ".agents/approvals/",
    ".agents/ontology/workspace/",
    ".agents/ontology/private/",
    ".agents/harness/",
    ".agents/index/",
    ".obsidian/",
    ".agents/agent-identity.md",
)

APP_BUILD_EXCLUDE_PATTERNS = ("*.test.ts", "test_*.py", "__pycache__", "*.pyc", ".DS_Store", "openai.yaml", ".git")

# Protected continuity/asset files a migrated child vault may lack; copied only if absent.
SEED_IF_MISSING = ("SCOPE.md", ".agents/Memory.md", ".agents/Context.md", ".agents/Lessons.md", ".agents/SOUL.md")
APP_BUILD_SEED_IF_MISSING = (".agents/SOUL.md", ".agents/previews/style.css", ".agents/Debt.md")

PUBLIC_CONTROL_FILE_PATHS = (
    ".gitignore",
    "AGENTS.md",
    "CREATIVE-LAW.md",
    "MULAI-DARI-SINI.md",
    "README.md",
    "WORKFLOW.md",
    ".agents/SOUL.md",
)
APP_BUILD_CONTROL_TEMPLATE_MAP = {
    ".gitignore": "profiles/app-build/templates/.gitignore",
    "AGENTS.md": "profiles/app-build/templates/AGENTS.md",
    "CREATIVE-LAW.md": "profiles/app-build/templates/CREATIVE-LAW.md",
    "MULAI-DARI-SINI.md": "profiles/app-build/templates/MULAI-DARI-SINI.md",
    "README.md": "profiles/app-build/templates/README.md",
    "WORKFLOW.md": "profiles/app-build/WORKFLOW.md",
    "work/WORKFLOW.md": "profiles/app-build/WORKFLOW.md",
    ".agents/SOUL.md": ".agents/SOUL.md",
}
CHILD_OWNED_LEDGER_PATHS = (".agents/Debt.md",)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _matches_prefix(rel_posix: str, rules: list[str] | tuple[str, ...], *, casefold: bool = False) -> bool:
    target = rel_posix.casefold() if casefold else rel_posix
    for rule in rules:
        cand = rule.casefold() if casefold else rule
        if cand.endswith("/"):
            if target.startswith(cand) or target == cand.rstrip("/"):
                return True
        elif target == cand:
            return True
    return False


def _is_upstream_allowed(
    rel_posix: str,
    upstream_owned_paths: list[str],
    upstream_skills: set[str],
    protected_user_paths: list[str],
) -> bool:
    if rel_posix.casefold() == "persona-pemilik.md":
        return False
    if _matches_prefix(rel_posix, protected_user_paths, casefold=True):
        return False
    if _matches_prefix(rel_posix, DEFAULT_PROTECTED_USER_PATHS, casefold=True):
        return False
    effective_upstream = [
        rule for rule in upstream_owned_paths if rule.casefold().rstrip("/") != ".agents/ontology"
    ]
    if _matches_prefix(rel_posix, effective_upstream):
        return True
    if rel_posix.startswith(".agents/skills/"):
        parts = rel_posix.split("/")
        if len(parts) >= 4 and parts[2] in upstream_skills:
            return True
    return False


def _is_app_build_source_root(path: Path) -> bool:
    return (
        (path / "profiles" / "app-build" / "profile.json").is_file()
        and (path / ".agents" / "skills" / "manifest.json").is_file()
        and not (path / ".agents" / "carik-release.json").is_file()
    )


def _is_app_build_excluded(rel_posix: str) -> bool:
    if rel_posix.startswith("scripts/") and rel_posix[len("scripts/"):] not in APP_BUILD_CHILD_RUNTIME_SCRIPTS:
        return True
    if rel_posix.startswith(".agents/ontology/system/") and not rel_posix.endswith(".yaml"):
        return True
    parts = rel_posix.split("/")
    for part in parts:
        folded = part.casefold()
        if folded == "persona-pemilik.md" or fnmatch.fnmatch(folded, "backup-*.zip"):
            return True
        for pat in APP_BUILD_EXCLUDE_PATTERNS:
            if fnmatch.fnmatch(part, pat):
                return True
    return False


APP_BUILD_MARKERS = (
    "profiles/app-build/profile.json",
    "work/WORKFLOW.md",
    ".agents/hooks/antigravity-adapter.py",
)
LOCAL_PROTECT_FILE = ".agents/update-protect.txt"


def _find_app_build_markers(target_root: Path) -> list[str]:
    return [rel for rel in APP_BUILD_MARKERS if (target_root / rel).is_file()]


def _load_local_protected_paths(target_root: Path) -> list[str]:
    protect_file = target_root / LOCAL_PROTECT_FILE
    if not protect_file.is_file() or protect_file.is_symlink():
        return []
    rules: list[str] = []
    try:
        for raw_line in protect_file.read_text(encoding="utf-8-sig").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            norm = line.replace("\\", "/")
            while norm.startswith("./"):
                norm = norm[2:]
            norm = norm.lstrip("/")
            if norm and ".." not in Path(norm).parts:
                rules.append(norm)
    except OSError as exc:
        raise Rejection("metadata-protected") from exc
    return rules


def _dedup_rules(*groups: list[str] | tuple[str, ...]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for group in groups:
        for item in group:
            if not isinstance(item, str) or not item:
                continue
            key = item.casefold()
            if key not in seen:
                seen.add(key)
                out.append(item)
    return out


def _matches_skill_rule(skill_name: str, rules: list[str] | tuple[str, ...]) -> bool:
    return _matches_prefix(f".agents/skills/{skill_name}", rules, casefold=True) or _matches_prefix(
        f".agents/skills/{skill_name}/", rules, casefold=True
    )


def _verified_app_build_skills(target_root: Path, stored_skills: set[str]) -> set[str]:
    skills = set(stored_skills)
    manifest_path = target_root / ".agents" / "skills" / "manifest.json"
    if manifest_path.is_file() and not manifest_path.is_symlink():
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            for name, entry in data.get("harness_owned", {}).items():
                if isinstance(entry, dict) and entry.get("generated") in ("universal", "profile"):
                    skills.add(str(name))
        except (OSError, ValueError):
            pass
    return skills


def _vendor_destination(rel: str, digests: dict) -> str | None:
    path = rel.removeprefix('profiles/app-build/vendor/')
    if path == 'THIRD-PARTY-NOTICES.md':
        return '.agents/licenses/' + path
    if path.startswith('agents/'):
        return '.agents/agent-sources/' + path.removeprefix('agents/')
    if path.startswith('skills/') and path.split('/')[1] in digests:
        return '.agents/' + path
    return None


def _legacy_profile_changes(root: Path, source: Path, previous: dict, protected: list[str]) -> tuple[list[str], list[str]]:
    """Archive unused legacy mirrors and only byte-verified profile skills."""
    conflicts, archive = [], []
    bootstrap = previous.get('profile') == 'app-build' and 'vendor_skill_digests' not in previous
    raw = 'profiles/app-build/vendor'
    local = root / raw
    if _has_symlink(root, raw):
        return [raw], []
    if local.exists():
        if not local.is_dir() or any(p.is_symlink() for p in local.rglob('*')):
            return [raw], []
        if _matches_prefix(raw, protected, casefold=True) or any(
                _matches_prefix(p.relative_to(root).as_posix(), protected, casefold=True)
                for p in local.rglob('*')):
            return [raw], []
        if not bootstrap:
            incoming = source / raw
            files = {p.relative_to(local) for p in local.rglob('*') if p.is_file()}
            expected = {p.relative_to(incoming) for p in incoming.rglob('*') if p.is_file()}
            if files != expected or any((local / p).read_bytes() != (incoming / p).read_bytes() for p in files):
                return [raw], []
        archive.append(raw)

    # The legacy updater claimed every factory slug, even if the mirror was later removed.
    prior = set(previous.get('upstream_skills', []))
    factory = json.loads((source / '.agents/skills/manifest.json').read_bytes())
    for name, rule in factory['harness_owned'].items():
        if rule.get('generated') != 'profile' or 'app-build' in rule.get('profiles', []):
            continue
        if not re.fullmatch('[a-z0-9]+(?:-[a-z0-9]+)*', name):
            raise ValueError('Invalid profile skill name')
        if (name in prior and not bootstrap) or _matches_skill_rule(name, protected):
            continue
        rel = f'.agents/skills/{name}'
        skill = root / rel
        if _has_symlink(root, rel) or any(p.is_symlink() for p in skill.rglob('*')):
            conflicts.append(rel)
        elif skill.exists():
            original = source / rel
            if (not (original / 'SKILL.md').is_file() or any(p.is_symlink() for p in original.rglob('*'))
                    or implementation_digest(skill) != implementation_digest(original)):
                conflicts.append(rel)
            elif not any(_matches_prefix(p.relative_to(root).as_posix(), protected, casefold=True)
                         for p in skill.rglob('*')):
                archive.append(rel)
    if archive and _matches_prefix('.agents/skills/manifest.json', protected, casefold=True):
        conflicts.append('.agents/skills/manifest.json')
    return conflicts, archive


def _vendor_changes(root: Path, source: Path, previous: dict, protected: list[str],
                    retired: list[str]) -> tuple[list[str], list[str]]:
    conflicts, archive = [], []
    for slug, baseline in previous.get('vendor_skill_digests', {}).items():
        if not re.fullmatch('[a-z0-9]+(?:-[a-z0-9]+)*', slug):
            raise ValueError('Invalid vendor baseline name')
        rel = f'.agents/skills/{slug}'
        local = root / rel
        if _matches_skill_rule(slug, protected):
            continue
        if _has_symlink(root, rel) or any(p.is_symlink() for p in local.rglob('*')):
            conflicts.append(rel)
            continue
        if not local.exists():
            continue
        if implementation_digest(local) == baseline:
            if slug in retired:
                archive.append(rel)
            continue
        incoming = source / 'profiles/app-build/vendor/skills' / slug
        files = {p.relative_to(base) for base in (local, incoming) for p in base.rglob('*') if p.is_file()}
        changed = [f'{rel}/{file.as_posix()}' for file in sorted(files)
                   if not (local / file).is_file() or not (incoming / file).is_file()
                   or (local / file).read_bytes() != (incoming / file).read_bytes()]
        conflicts.extend(changed or [rel])
    return conflicts, archive


def _safe_extract_zip(zip_path: Path, dest_dir: Path) -> Path:
    dest_resolved = dest_dir.resolve()
    with zipfile.ZipFile(zip_path, "r") as zf:
        for info in zf.infolist():
            require(not stat.S_ISLNK(info.external_attr >> 16), 'incomplete-release')
            member_path = Path(info.filename)
            if member_path.is_absolute() or ".." in member_path.parts:
                raise ValueError(f"Unsafe path inside ZIP archive: {info.filename!r}")
            target = (dest_dir / member_path).resolve()
            target.relative_to(dest_resolved)
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as src_f, open(target, "xb") as dst_f:
                    shutil.copyfileobj(src_f, dst_f)
                mode = (info.external_attr >> 16) & 0o777
                if mode & stat.S_IXUSR:
                    target.chmod(0o755)
                else:
                    target.chmod(0o644)

    direct_meta = dest_dir / ".agents" / "carik-release.json"
    if direct_meta.is_file() or _is_app_build_source_root(dest_dir):
        return dest_dir
    for child in sorted(dest_dir.iterdir()):
        if child.is_dir() and (
            (child / ".agents" / "carik-release.json").is_file()
            or _is_app_build_source_root(child)
        ):
            return child
    raise FileNotFoundError("Release metadata .agents/carik-release.json not found in source package.")


def _resolve_release_root(source_path: Path, tmp_dir: Path) -> Path:
    if source_path.is_file() and source_path.suffix.lower() == ".zip":
        return _safe_extract_zip(source_path, tmp_dir / "extracted")
    if source_path.is_dir():
        if (source_path / ".agents" / "carik-release.json").is_file() or _is_app_build_source_root(source_path):
            return source_path
        raise FileNotFoundError(
            f"Source folder does not contain .agents/carik-release.json or app-build profile source: {source_path}"
        )
    raise FileNotFoundError(f"Release source package not found: {source_path}")


def _normalize_retired_list(raw: Any) -> list[str]:
    if not isinstance(raw, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in raw:
        if isinstance(item, str) and item and item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _union_retired(src_retired: list[str], dst_retired: list[str]) -> list[str]:
    merged = list(src_retired)
    seen = set(merged)
    for name in sorted(dst_retired):
        if name not in seen:
            merged.append(name)
            seen.add(name)
    return merged


def _merge_skill_manifest(src_bytes: bytes, dst_path: Path, upstream_skills: set[str]) -> bytes:
    src_data = json.loads(src_bytes.decode("utf-8"))
    try:
        dst_data = json.loads(dst_path.read_text(encoding="utf-8")) if dst_path.is_file() else {}
    except (OSError, ValueError):
        return src_bytes

    src_ho = src_data.get("harness_owned", {})
    if not isinstance(src_ho, dict):
        src_ho = {}
    dst_ho = dst_data.get("harness_owned", {})
    if not isinstance(dst_ho, dict):
        dst_ho = {}

    src_retired = _normalize_retired_list(src_data.get("retired", []))
    dst_retired = _normalize_retired_list(dst_data.get("retired", []))
    merged_retired = _union_retired(src_retired, dst_retired)
    merged_retired_set = set(merged_retired)

    merged_ho: dict[str, Any] = dict(src_ho)
    for skill_name, entry in dst_ho.items():
        if (
            skill_name not in upstream_skills
            and skill_name not in merged_ho
            and skill_name not in merged_retired_set
        ):
            merged_ho[skill_name] = entry

    merged = dict(src_data)
    merged["harness_owned"] = dict(sorted(merged_ho.items()))
    if "retired" in src_data or merged_retired:
        merged["retired"] = merged_retired
    return (json.dumps(merged, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def _load_manifest_retirement_state(
    release_root: Path, target_root: Path, upstream_skills: set[str], effective_manifest: dict | None = None
) -> tuple[list[str], list[str]]:
    """Inspect incoming and destination manifests independently of manifest write eligibility.

    Returns (contradictory_skills, effective_retired_tombstones).
    """
    src_manifest = release_root / ".agents" / "skills" / "manifest.json"
    src_ho: dict[str, Any] = {}
    src_vo: dict[str, Any] = {}
    src_retired: list[str] = []
    if src_manifest.is_file() and not src_manifest.is_symlink():
        try:
            src_data = effective_manifest or json.loads(src_manifest.read_text(encoding="utf-8"))
            if isinstance(src_data, dict):
                if isinstance(src_data.get("harness_owned"), dict):
                    src_ho = src_data["harness_owned"]
                if isinstance(src_data.get("vault_owned"), dict):
                    src_vo = src_data["vault_owned"]
                src_retired = _normalize_retired_list(src_data.get("retired", []))
        except (OSError, ValueError):
            pass

    dst_retired: list[str] = []
    if not _has_symlink(target_root, ".agents/skills/manifest.json"):
        dst_manifest = target_root / ".agents" / "skills" / "manifest.json"
        if dst_manifest.is_file():
            try:
                dst_data = json.loads(dst_manifest.read_text(encoding="utf-8"))
                if isinstance(dst_data, dict):
                    dst_retired = _normalize_retired_list(dst_data.get("retired", []))
            except (OSError, ValueError):
                pass

    effective_retired = _union_retired(src_retired, dst_retired)
    effective_retired_set = set(effective_retired)
    src_active = set(src_ho.keys()) | set(src_vo.keys()) | set(upstream_skills)
    contradictions = sorted(src_active & effective_retired_set)
    return contradictions, effective_retired


_RETIRED_SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_SHA256_LOWER_RE = re.compile(r"^[0-9a-f]{64}$")


def _is_runtime_artifact_rel(rel_parts: tuple[str, ...], name: str) -> bool:
    return "__pycache__" in rel_parts or name.endswith(".pyc") or name == ".DS_Store"


def _validate_retired_skill_digests(meta: dict[str, Any]) -> dict[str, tuple[str, ...]]:
    """Validate optional retired_skill_digests in incoming release metadata fail-closed."""
    if "retired_skill_digests" not in meta:
        return {}
    raw = meta.get("retired_skill_digests")
    require(isinstance(raw, dict), "incomplete-release")
    retired_raw = meta.get("retired_skills", [])
    upstream_raw = meta.get("upstream_skills", [])
    retired_set = set(retired_raw) if isinstance(retired_raw, list) else set()
    upstream_set = set(upstream_raw) if isinstance(upstream_raw, list) else set()
    validated: dict[str, tuple[str, ...]] = {}
    for slug, digests in raw.items():
        require(isinstance(slug, str) and bool(_RETIRED_SLUG_RE.fullmatch(slug)), "incomplete-release")
        require(slug in retired_set and slug not in upstream_set, "incomplete-release")
        require(isinstance(digests, list) and len(digests) > 0, "incomplete-release")
        for item in digests:
            require(isinstance(item, str) and bool(_SHA256_LOWER_RE.fullmatch(item)), "incomplete-release")
        validated[slug] = tuple(sorted(set(digests)))
    return validated


def _inspect_retired_skills(
    target_root: Path,
    retired_skills: list[str],
    *,
    retired_skill_digests: dict[str, tuple[str, ...]] | None = None,
    protected_user_paths: list[str] | tuple[str, ...] = (),
    already_retired: set[str] | tuple[str, ...] = (),
) -> tuple[list[str], list[str], list[str]]:
    """Fail-closed 4-check classifier for active local paths matching retired skills.

    Returns (symlink_paths, conflict_paths, verified_retire_paths). Never deletes or follows symlinks.
    """
    digests_map = retired_skill_digests or {}
    protected_list = list(protected_user_paths)
    already_set = set(already_retired)
    manifest_protected = _matches_prefix(".agents/skills/manifest.json", protected_list, casefold=True)
    retired_symlinks: list[str] = []
    conflicts: list[str] = []
    verified_retire: list[str] = []
    for skill_name in retired_skills:
        if not isinstance(skill_name, str) or not _RETIRED_SLUG_RE.fullmatch(skill_name):
            if isinstance(skill_name, str) and skill_name:
                conflicts.append(f".agents/skills/{skill_name}")
            continue
        rel = f".agents/skills/{skill_name}"
        if rel in already_set:
            continue
        # Check 1: symlinks (top-level or nested)
        if _has_symlink(target_root, rel):
            retired_symlinks.append(rel)
            continue
        skill_path = target_root / ".agents" / "skills" / skill_name
        if not os.path.lexists(skill_path):
            continue
        is_dir = skill_path.is_dir()
        conflict_entry = f"{rel}/" if is_dir else rel
        nested_symlinks: list[str] = []
        if is_dir:
            for dirpath, dirnames, filenames in os.walk(skill_path, followlinks=False):
                cur = Path(dirpath)
                for entry in sorted(dirnames + filenames):
                    p = cur / entry
                    if p.is_symlink():
                        nested_symlinks.append(p.relative_to(target_root).as_posix())
        if nested_symlinks:
            retired_symlinks.extend(nested_symlinks)
            continue
        # Check 2: protected paths and protected manifest
        if manifest_protected or _matches_skill_rule(skill_name, protected_list):
            conflicts.append(conflict_entry)
            continue
        desc_protected = False
        if is_dir:
            for dirpath, dirnames, filenames in os.walk(skill_path, followlinks=False):
                cur = Path(dirpath)
                for entry in sorted(dirnames + filenames):
                    p = cur / entry
                    entry_rel = p.relative_to(target_root).as_posix()
                    if _matches_prefix(entry_rel, protected_list, casefold=True):
                        desc_protected = True
                        break
                if desc_protected:
                    break
        if desc_protected:
            conflicts.append(conflict_entry)
            continue
        # Check 3: file type, hardlink, and empty non-runtime subdir integrity
        if not is_dir:
            conflicts.append(conflict_entry)
            continue
        integrity_ok = True
        non_runtime_files = 0
        subdirs_with_files: set[Path] = set()
        non_runtime_subdirs: list[Path] = []
        for dirpath, dirnames, filenames in os.walk(skill_path, followlinks=False):
            cur = Path(dirpath)
            rel_cur_parts = cur.relative_to(skill_path).parts
            if cur != skill_path and "__pycache__" not in rel_cur_parts:
                non_runtime_subdirs.append(cur)
            for fname in sorted(filenames):
                p = cur / fname
                try:
                    st = os.lstat(p)
                except OSError:
                    integrity_ok = False
                    break
                if not stat.S_ISREG(st.st_mode) or st.st_nlink > 1:
                    integrity_ok = False
                    break
                rel_p_parts = p.relative_to(skill_path).parts
                if not _is_runtime_artifact_rel(rel_p_parts, fname):
                    non_runtime_files += 1
                    anc = cur
                    while anc != skill_path:
                        subdirs_with_files.add(anc)
                        anc = anc.parent
            if not integrity_ok:
                break
        if not integrity_ok or non_runtime_files == 0 or any(d not in subdirs_with_files for d in non_runtime_subdirs):
            conflicts.append(conflict_entry)
            continue
        # Check 4: exact digest match against verified incoming retired_skill_digests
        expected_digests = digests_map.get(skill_name)
        if not expected_digests:
            conflicts.append(conflict_entry)
            continue
        try:
            actual_digest = implementation_digest(skill_path)
        except Exception:
            conflicts.append(conflict_entry)
            continue
        if actual_digest in expected_digests:
            verified_retire.append(rel)
        else:
            conflicts.append(conflict_entry)
    return retired_symlinks, conflicts, verified_retire


def _extract_default_preview_css(release_root: Path) -> bytes | None:
    """Read DEFAULT_CSS from scripts/preview_artifact.py statically via AST (no execution)."""
    script_path = release_root / "scripts" / "preview_artifact.py"
    if not script_path.is_file() or script_path.is_symlink():
        return None
    try:
        tree = ast.parse(script_path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, ValueError):
        return None
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "DEFAULT_CSS":
                    if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                        return node.value.value.encode("utf-8")
    return None


def _resolve_control_template_source(
    release_root: Path,
    release_profile: str,
    rel_posix: str,
) -> tuple[str, bytes] | None:
    if release_profile == "app-build":
        mapped_rel = APP_BUILD_CONTROL_TEMPLATE_MAP.get(rel_posix)
        if mapped_rel is None or _has_symlink(release_root, mapped_rel):
            return None
        mapped_path = release_root / mapped_rel
        if mapped_path.is_file():
            return mapped_rel, mapped_path.read_bytes()
        templates_dir = release_root / "profiles" / "app-build" / "templates"
        if not templates_dir.is_dir() and not templates_dir.is_symlink():
            if not _has_symlink(release_root, rel_posix):
                fallback_path = release_root / rel_posix
                if fallback_path.is_file():
                    return rel_posix, fallback_path.read_bytes()
        return None
    if rel_posix not in PUBLIC_CONTROL_FILE_PATHS or _has_symlink(release_root, rel_posix):
        return None
    src_path = release_root / rel_posix
    if src_path.is_file():
        return rel_posix, src_path.read_bytes()
    return None


def _compute_unified_diff(
    target_root: Path,
    rel_posix: str,
    template_rel: str,
    upstream_bytes: bytes,
    locally_opted_out: bool,
) -> dict[str, Any] | None:
    if _has_symlink(target_root, rel_posix):
        return None
    dst_path = target_root / rel_posix
    if not dst_path.is_file() or dst_path.is_symlink():
        return None
    target_bytes = dst_path.read_bytes()
    is_binary = (b"\x00" in target_bytes) or (b"\x00" in upstream_bytes)
    if is_binary:
        diff_text: str | None = None
    else:
        target_lines = target_bytes.decode("utf-8", errors="replace").splitlines(keepends=True)
        upstream_lines = upstream_bytes.decode("utf-8", errors="replace").splitlines(keepends=True)
        diff_text = "".join(
            difflib.unified_diff(
                target_lines,
                upstream_lines,
                fromfile=f"a/{rel_posix}",
                tofile=f"b/{template_rel}",
            )
        )
    return {
        "template_source": template_rel,
        "target_sha256": _sha256_bytes(target_bytes),
        "upstream_sha256": _sha256_bytes(upstream_bytes),
        "locally_opted_out": locally_opted_out,
        "binary": is_binary,
        "diff": diff_text,
    }


def _record_protected_change(
    target_root: Path,
    rel_posix: str,
    src_bytes: bytes,
    skipped_protected: list[str],
    protected_with_upstream_changes: list[str],
    *,
    release_root: Path,
    release_profile: str,
    local_protected: list[str],
    control_files_with_upstream_changes: list[str],
    owner_data_protected_with_upstream_changes: list[str],
    control_file_template_sources: dict[str, str],
    protected_diffs: dict[str, dict[str, Any]],
    diff_protected: bool = False,
) -> None:
    if rel_posix not in skipped_protected:
        skipped_protected.append(rel_posix)
    if _matches_prefix(rel_posix, CHILD_OWNED_LEDGER_PATHS, casefold=True):
        return
    is_control = (
        rel_posix in APP_BUILD_CONTROL_TEMPLATE_MAP
        if release_profile == "app-build"
        else rel_posix in PUBLIC_CONTROL_FILE_PATHS
    )
    if is_control:
        resolved = _resolve_control_template_source(release_root, release_profile, rel_posix)
        if resolved is None:
            return
        template_rel, template_bytes = resolved
        if not _has_symlink(target_root, rel_posix):
            dst_existing = target_root / rel_posix
            if dst_existing.is_file() and _sha256_bytes(dst_existing.read_bytes()) != _sha256_bytes(template_bytes):
                control_files_with_upstream_changes.append(rel_posix)
                control_file_template_sources[rel_posix] = template_rel
                protected_with_upstream_changes.append(rel_posix)
                if diff_protected:
                    locally_opted_out = _matches_prefix(rel_posix, local_protected, casefold=True)
                    diff_entry = _compute_unified_diff(
                        target_root, rel_posix, template_rel, template_bytes, locally_opted_out
                    )
                    if diff_entry is not None:
                        protected_diffs[rel_posix] = diff_entry
        return
    if not _has_symlink(target_root, rel_posix):
        dst_existing = target_root / rel_posix
        if dst_existing.is_file() and _sha256_bytes(dst_existing.read_bytes()) != _sha256_bytes(src_bytes):
            owner_data_protected_with_upstream_changes.append(rel_posix)
            protected_with_upstream_changes.append(rel_posix)


def _has_symlink(target_root: Path, rel_posix: str) -> bool:
    cur = target_root
    for part in rel_posix.split("/"):
        cur = cur / part
        if cur.is_symlink():
            return True
    return False


def _has_prior_exact_wave2_ownership(rel: str, prev_owned: list[str]) -> bool:
    """Strict exact-member ownership check for Wave 2 .claude/agents/ paths (never prefix-based)."""
    return rel in WAVE2_CLAUDE_AGENT_SET and any(rule == rel for rule in prev_owned)


def _find_case_aliases(target_root: Path, rel_posix: str) -> list[str]:
    """Return existing sibling names in parent dir that match rel_posix's basename case-insensitively with different casing."""
    dst = target_root / rel_posix
    parent = dst.parent
    if not parent.is_dir() or parent.is_symlink():
        return []
    fname = dst.name
    folded = fname.casefold()
    try:
        return [name for name in sorted(os.listdir(parent)) if name.casefold() == folded and name != fname]
    except OSError:
        return []


def _target_has_path_or_case_alias(target_root: Path, rel_posix: str) -> bool:
    if os.path.lexists(target_root / rel_posix):
        return True
    return bool(_find_case_aliases(target_root, rel_posix))


def _is_unsafe_existing_regular(target_root: Path, rel_posix: str) -> bool:
    """Return True if an existing target file is a symlink, non-regular, or multiply-linked (hardlink)."""
    dst = target_root / rel_posix
    if not os.path.lexists(dst):
        return False
    try:
        st = os.lstat(dst)
    except OSError:
        return True
    return stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode) or st.st_nlink > 1


def _validate_wave2_ownership_policy(
    release_root: Path,
    release_meta: dict[str, Any],
    release_profile: str,
) -> str | None:
    """Enforce exact two-file .claude/agents/ ownership policy independently of incoming/missing metadata."""
    owned_rules = release_meta.get("upstream_owned_paths", [])
    if not isinstance(owned_rules, list):
        owned_rules = []
    for raw_rule in owned_rules:
        if not isinstance(raw_rule, str):
            continue
        norm = raw_rule.strip().rstrip("/")
        folded = norm.casefold()
        if folded in (".claude", ".claude/agents"):
            return (
                f"wave2-policy-violation: broad ownership claim '{raw_rule}' is forbidden; "
                "only exact paths .claude/agents/carik-brain-read.md and .claude/agents/carik-brain-write.md may be claimed."
            )
        if folded.startswith(".claude/agents/"):
            if release_profile != "app-build":
                return f"wave2-policy-violation: non-app-build profile '{release_profile}' cannot claim '{raw_rule}'."
            if norm not in WAVE2_CLAUDE_AGENT_SET:
                return f"wave2-policy-violation: unapproved .claude/agents/ ownership claim '{raw_rule}'."
        if release_profile != "app-build" and "brain-lease-guard.py" in folded:
            return f"wave2-policy-violation: non-app-build profile '{release_profile}' cannot claim '{raw_rule}'."

    if release_profile != "app-build":
        if (release_root / ".claude" / "agents").exists() or (release_root / ".agents" / "hooks" / "brain-lease-guard.py").exists():
            return f"wave2-policy-violation: non-app-build profile '{release_profile}' cannot ship Wave 2 native enforcement assets."
        settings = release_root / ".claude" / "settings.json"
        if settings.is_file() and not settings.is_symlink():
            try:
                if "brain-lease-guard.py" in settings.read_text(encoding="utf-8"):
                    return f"wave2-policy-violation: non-app-build profile '{release_profile}' .claude/settings.json references brain-lease-guard.py."
            except OSError:
                pass
    return None


def _parse_agent_frontmatter(raw: bytes) -> tuple[str | None, list[str], set[str]] | None:
    """Statically parse minimal YAML frontmatter from a .claude/agents/*.md definition."""
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    end_idx = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx is None:
        return None
    fm_lines = lines[1:end_idx]
    name: str | None = None
    tools: list[str] = []
    keys: set[str] = set()
    in_tools = False
    for line in fm_lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if in_tools and stripped.startswith("- "):
            tools.append(stripped[2:].strip().strip("'\""))
            continue
        in_tools = False
        if ":" not in stripped:
            return None
        k, v = stripped.split(":", 1)
        k = k.strip()
        v = v.strip()
        keys.add(k)
        if k == "name":
            name = v.strip("'\"")
        elif k == "tools":
            if v.startswith("[") and v.endswith("]"):
                inner = v[1:-1].strip()
                tools = [item.strip().strip("'\"") for item in inner.split(",") if item.strip()] if inner else []
            elif v == "":
                in_tools = True
            else:
                tools = [v.strip("'\"")]
    return name, tools, keys


def _collect_json_commands(node: Any) -> list[str]:
    found: list[str] = []
    if isinstance(node, dict):
        for k, v in node.items():
            if k == "command" and isinstance(v, str):
                found.append(v)
            else:
                found.extend(_collect_json_commands(v))
    elif isinstance(node, list):
        for item in node:
            found.extend(_collect_json_commands(item))
    return found


def _has_main_entrypoint(tree: ast.Module) -> bool:
    for node in tree.body:
        if isinstance(node, ast.If):
            test = node.test
            if (
                isinstance(test, ast.Compare)
                and isinstance(test.left, ast.Name)
                and test.left.id == "__name__"
                and len(test.ops) == 1
                and isinstance(test.ops[0], ast.Eq)
                and len(test.comparators) == 1
                and isinstance(test.comparators[0], ast.Constant)
                and test.comparators[0].value == "__main__"
            ):
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name) and sub.func.id == "main":
                        return True
    return False


def _verify_wave2_effective_set(
    target_root: Path,
    planned_writes: list[tuple[str, bytes, bool]],
    release_root: Path | None = None,
) -> str | None:
    """Validate the complete projected post-update Wave 2 enforcement set and 4-runtime parity
    against the approved trusted release contract without executing any incoming code.
    Runs on EVERY app-build update."""
    planned_map = {rel: payload for rel, payload, _ in planned_writes}

    def effective_bytes(rel: str) -> bytes | None:
        if rel in planned_map:
            return planned_map[rel]
        if _has_symlink(target_root, rel):
            return None
        p = target_root / rel
        if p.is_file():
            try:
                return p.read_bytes()
            except OSError:
                return None
        return None

    def effective_hook_exists(hook_name: str) -> bool:
        return effective_bytes(f".agents/hooks/{hook_name}") is not None

    findings: list[str] = []

    # 1. Validate both approved native agent definitions statically (and match trusted release if present)
    for rel, (expected_name, expected_tools) in WAVE2_APPROVED_AGENT_TOOLS.items():
        data = effective_bytes(rel)
        if not data:
            findings.append(f"{rel} (missing)")
            continue
        parsed = _parse_agent_frontmatter(data)
        if parsed is None:
            findings.append(f"{rel} (invalid frontmatter)")
            continue
        name, tools, keys = parsed
        if name != expected_name or tuple(tools) != expected_tools or (keys & WAVE2_FORBIDDEN_AGENT_KEYS):
            findings.append(f"{rel} (incompatible definition: name={name!r}, tools={tools!r})")

    # 2. Validate brain-lease-guard.py against AST entrypoint contract AND exact trusted release bytes
    guard_raw = effective_bytes(".agents/hooks/brain-lease-guard.py")
    if not guard_raw:
        findings.append(".agents/hooks/brain-lease-guard.py (missing)")
    else:
        try:
            guard_text = guard_raw.decode("utf-8")
            tree = ast.parse(guard_text)
            fn_names = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}
            if (
                not {"evaluate", "main"}.issubset(fn_names)
                or not _has_main_entrypoint(tree)
                or "PreToolUse" not in guard_text
            ):
                findings.append(".agents/hooks/brain-lease-guard.py (incompatible hook or missing __main__ entrypoint)")
        except (UnicodeDecodeError, SyntaxError, ValueError):
            findings.append(".agents/hooks/brain-lease-guard.py (invalid Python syntax)")
        if release_root is not None:
            trusted_guard = release_root / ".agents" / "hooks" / "brain-lease-guard.py"
            if not trusted_guard.is_file() or trusted_guard.is_symlink():
                findings.append(".agents/hooks/brain-lease-guard.py (missing in release source)")
            elif guard_raw != trusted_guard.read_bytes():
                findings.append(".agents/hooks/brain-lease-guard.py (effective bytes differ from trusted release contract)")

    # 3. Validate .claude/settings.json exact unique synchronous dedicated command handler
    settings_raw = effective_bytes(".claude/settings.json")
    claude_hooks: set[str] = set()
    if not settings_raw:
        findings.append(".claude/settings.json (missing)")
    else:
        try:
            sdata = json.loads(settings_raw.decode("utf-8"))
            hooks_map = sdata.get("hooks", {})
            if not isinstance(hooks_map, dict):
                findings.append(".claude/settings.json (invalid hooks object)")
            else:
                total_lease_handlers = 0
                valid_dedicated_handlers = 0
                for event_name, groups in hooks_map.items():
                    if not isinstance(groups, list):
                        continue
                    for g in groups:
                        if not isinstance(g, dict):
                            continue
                        ghooks = g.get("hooks", [])
                        if not isinstance(ghooks, list):
                            continue
                        for h in ghooks:
                            if not isinstance(h, dict):
                                continue
                            cmd = str(h.get("command", ""))
                            if "brain-lease-guard.py" in cmd:
                                total_lease_handlers += 1
                                if (
                                    event_name == "PreToolUse"
                                    and g.get("matcher") == WAVE2_CLAUDE_LEASE_MATCHER
                                    and len(ghooks) == 1
                                    and h.get("type") == "command"
                                    and cmd == WAVE2_APPROVED_LAUNCHER_COMMAND
                                    and not h.get("async")
                                ):
                                    valid_dedicated_handlers += 1
                if total_lease_handlers != 1 or valid_dedicated_handlers != 1:
                    findings.append(
                        ".claude/settings.json (requires exactly one synchronous dedicated command handler "
                        f"with exact approved launcher under PreToolUse matcher '{WAVE2_CLAUDE_LEASE_MATCHER}')"
                    )
            for cmd in _collect_json_commands(sdata):
                claude_hooks.update(_HOOK_PATH_RE.findall(cmd))
        except (ValueError, UnicodeDecodeError):
            findings.append(".claude/settings.json (invalid JSON)")

    # 4. Validate parity-exemptions.json and evaluate four-runtime parity over projected registrations
    ex_raw = effective_bytes(".agents/hooks/parity-exemptions.json")
    exemptions: dict[str, Any] = {}
    if not ex_raw:
        findings.append(".agents/hooks/parity-exemptions.json (missing)")
    else:
        try:
            ex_data = json.loads(ex_raw.decode("utf-8"))
            exemptions = ex_data.get("hooks", {}) if isinstance(ex_data, dict) else {}
            entry = exemptions.get("brain-lease-guard.py") if isinstance(exemptions, dict) else None
            if not (
                isinstance(entry, dict)
                and entry.get("runtimes") == ["claude"]
                and bool(str(entry.get("reason") or "").strip())
            ):
                findings.append(".agents/hooks/parity-exemptions.json (missing valid brain-lease-guard.py exemption)")
        except (ValueError, UnicodeDecodeError):
            findings.append(".agents/hooks/parity-exemptions.json (invalid JSON)")

    def _from_json_bytes(raw: bytes | None, patterns: tuple[re.Pattern[str], ...]) -> set[str]:
        if not raw:
            return set()
        try:
            data = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return set()
        out: set[str] = set()
        for cmd in _collect_json_commands(data):
            for pat in patterns:
                out.update(pat.findall(cmd))
        return out

    def _from_adapter_bytes(raw: bytes | None) -> set[str]:
        if not raw:
            return set()
        try:
            return set(_HOOK_QUOTED_RE.findall(raw.decode("utf-8")))
        except UnicodeDecodeError:
            return set()

    snapshot_hooks = {
        "claude": claude_hooks - _NOT_A_GATE,
        "codex": (
            _from_json_bytes(effective_bytes(".codex/hooks.json"), (_HOOK_PATH_RE, _HOOK_DIRECT_RE))
            | _from_adapter_bytes(effective_bytes(".agents/hooks/codex-adapter.py"))
        ) - _NOT_A_GATE,
        "antigravity": (
            _from_json_bytes(effective_bytes(".agents/hooks.json"), (_HOOK_PATH_RE,))
            | _from_adapter_bytes(effective_bytes(".agents/hooks/antigravity-adapter.py"))
        ) - _NOT_A_GATE,
        "deepseek": _from_adapter_bytes(effective_bytes(".agents/hooks/deepseek-adapter.py")) - _NOT_A_GATE,
    }

    for rt in sorted(snapshot_hooks):
        for hname in sorted(snapshot_hooks[rt]):
            if not effective_hook_exists(hname):
                findings.append(f"projected {rt} dispatches missing hook {hname}")

    for guard in _CLASS_C_REQUIRED_GUARDS:
        missing_rt = [rt for rt in sorted(snapshot_hooks) if guard not in snapshot_hooks[rt]]
        if missing_rt:
            findings.append(f"projected Class C guard {guard} missing from {missing_rt}")

    every_hook = sorted(set().union(*snapshot_hooks.values()) - set(_CLASS_C_REQUIRED_GUARDS))
    for hook in every_hook:
        present = {rt for rt in snapshot_hooks if hook in snapshot_hooks[rt]}
        absent = [rt for rt in sorted(snapshot_hooks) if rt not in present]
        if not absent:
            continue
        rule = exemptions.get(hook) if isinstance(exemptions, dict) else None
        if not isinstance(rule, dict):
            findings.append(f"projected parity break: {hook} dispatched by {sorted(present)}, missing from {absent}")
            continue
        if not str(rule.get("reason") or "").strip():
            findings.append(f"projected parity break: {hook} exemption has no reason")
            continue
        raw_rts = rule.get("runtimes")
        if not (isinstance(raw_rts, list) and all(isinstance(r, str) for r in raw_rts)):
            findings.append(f"projected parity break: {hook} exemption has malformed runtimes")
            continue
        if set(raw_rts) != present:
            findings.append(
                f"projected parity break: {hook} exemption runtimes {sorted(set(raw_rts))} != actual {sorted(present)}"
            )

    if findings:
        return (
            "wave2-incomplete-effective-set: incompatible partial or legacy app-build installation rejected before mutation: "
            + "; ".join(findings)
        )
    return None


def _ownership_drift(
    target_root: Path,
    rels: list[str],
    release_meta: dict[str, Any],
    protected_user_paths: list[str] | tuple[str, ...] = (),
    profile_correction: bool = False,
) -> list[str]:
    """Existing target paths that the target's own metadata does not mark upstream-owned:
    planned writes, plus new ownership claims in the release metadata (even without files)."""
    meta_path = target_root / ".agents" / "carik-release.json"
    if not meta_path.is_file():
        # Even when target metadata is missing, Wave 2 native agent files require prior exact ownership
        return [
            rel
            for rel in WAVE2_CLAUDE_AGENT_PATHS
            if (rel in rels or rel in release_meta.get("upstream_owned_paths", []))
            and not _matches_prefix(rel, protected_user_paths, casefold=True)
            and _target_has_path_or_case_alias(target_root, rel)
        ]
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"Target metadata {meta_path} is unreadable: {exc}") from exc
    raw_prev_owned = list(meta.get("upstream_owned_paths", []))
    if profile_correction:
        # Never synthesize prior ownership for Wave 2 agents or Stage 1 ontology paths
        owned = [p for p in APP_BUILD_UPSTREAM_OWNED_PATHS if p not in EXACT_PRIOR_OWNED_SET] + [
            p for p in raw_prev_owned if p in EXACT_PRIOR_OWNED_SET
        ]
        skills = _verified_app_build_skills(target_root, set(meta.get("upstream_skills", [])))
    else:
        owned = raw_prev_owned
        skills = set(meta.get("upstream_skills", []))

    def _prior_owns(rel_path: str) -> bool:
        if rel_path in WAVE2_CLAUDE_AGENT_SET or rel_path.casefold().startswith(".claude/agents/"):
            return _has_prior_exact_wave2_ownership(rel_path, owned)
        return _is_upstream_allowed(rel_path, owned, skills, [])

    writes: list[str] = []
    for rel in rels:
        if rel in SEED_IF_MISSING or rel in APP_BUILD_SEED_IF_MISSING or rel == ".agents/carik-release.json":
            continue
        if _matches_prefix(rel, protected_user_paths, casefold=True):
            continue
        if rel in WAVE2_CLAUDE_AGENT_SET:
            # Reject ambiguous case aliases, symlinks/hardlinks, or missing exact prior ownership
            if _find_case_aliases(target_root, rel) or _is_unsafe_existing_regular(target_root, rel):
                writes.append(rel)
            elif os.path.lexists(target_root / rel) and not _prior_owns(rel):
                writes.append(rel)
        else:
            if os.path.lexists(target_root / rel) and not _prior_owns(rel):
                writes.append(rel)

    claimed_paths: list[str] = []
    for rule in release_meta.get("upstream_owned_paths", []):
        norm = rule.rstrip("/")
        if rule == ".agents/carik-release.json" or _matches_prefix(norm, protected_user_paths, casefold=True):
            continue
        if norm in WAVE2_CLAUDE_AGENT_SET:
            if _find_case_aliases(target_root, norm) or _is_unsafe_existing_regular(target_root, norm):
                claimed_paths.append(rule)
            elif os.path.lexists(target_root / norm) and not _prior_owns(norm):
                claimed_paths.append(rule)
        elif not _prior_owns(norm) and os.path.lexists(target_root / norm):
            claimed_paths.append(rule)

    claimed_skills = [
        f".agents/skills/{name}/"
        for name in release_meta.get("upstream_skills", [])
        if name not in skills
        and not _matches_skill_rule(name, protected_user_paths)
        and os.path.lexists(target_root / ".agents" / "skills" / name)
    ]
    return writes + [p for p in claimed_paths + claimed_skills if p not in writes]


def _effective_release_meta(
    target_root: Path,
    release_meta: dict[str, Any],
    base_protected: list[str],
    effective_protected: list[str],
    default_protected: tuple[str, ...],
    profile_correction: bool,
) -> dict[str, Any]:
    """Build release metadata to persist on target without silently adopting protected claims
    or subtracting profile/target protections."""
    prev_owned: list[str] = []
    prev_skills: set[str] = set()
    has_prev_meta = False
    meta_path = target_root / ".agents" / "carik-release.json"
    if meta_path.is_file() and not meta_path.is_symlink():
        try:
            prev = json.loads(meta_path.read_text(encoding="utf-8"))
            has_prev_meta = True
            raw_prev_owned = list(prev.get("upstream_owned_paths", []))
            if profile_correction:
                prev_owned = [p for p in APP_BUILD_UPSTREAM_OWNED_PATHS if p not in EXACT_PRIOR_OWNED_SET] + [
                    p for p in raw_prev_owned if p in EXACT_PRIOR_OWNED_SET
                ]
                prev_skills = _verified_app_build_skills(target_root, set(prev.get("upstream_skills", [])))
            else:
                prev_owned = raw_prev_owned
                prev_skills = set(prev.get("upstream_skills", []))
        except (OSError, ValueError):
            pass

    effective_owned: list[str] = []
    for rule in release_meta.get("upstream_owned_paths", []):
        norm = rule.rstrip("/")
        if _matches_prefix(norm, effective_protected, casefold=True):
            # Preserve existing upstream ownership for locally opted-out paths,
            # but never adopt newly claimed or hard-protected paths (strict exact match for Wave 2 agents).
            prior_owned_match = (
                _has_prior_exact_wave2_ownership(norm, prev_owned)
                if (norm in WAVE2_CLAUDE_AGENT_SET or norm.casefold().startswith(".claude/agents/"))
                else _is_upstream_allowed(norm, prev_owned, prev_skills, [])
            )
            if (
                has_prev_meta
                and not _matches_prefix(norm, default_protected, casefold=True)
                and not _matches_prefix(norm, DEFAULT_PROTECTED_USER_PATHS, casefold=True)
                and prior_owned_match
            ):
                effective_owned.append(rule)
            continue
        effective_owned.append(rule)

    effective_skills: list[str] = []
    for name in release_meta.get("upstream_skills", []):
        if _matches_skill_rule(name, effective_protected):
            if has_prev_meta and name in prev_skills:
                effective_skills.append(name)
            continue
        effective_skills.append(name)

    out = dict(release_meta)
    out["upstream_owned_paths"] = effective_owned
    out["upstream_skills"] = effective_skills
    out["protected_user_paths"] = base_protected
    return out


def _detect_user_custom_skills(target_root: Path, upstream_skills: set[str]) -> list[str]:
    skills_dir = target_root / ".agents" / "skills"
    if not skills_dir.is_dir():
        return []
    custom: list[str] = []
    for child in sorted(skills_dir.iterdir()):
        if child.is_dir() and (child / "SKILL.md").is_file() and child.name not in upstream_skills:
            custom.append(child.name)
    return custom


def canonical_mode(rel: str, profile: str = 'public', data: bytes = b'') -> int:
    extensions = ('.sh', '.py')
    if profile == 'app-build':
        # Vendored skills ship extensionless launchers; their shebang marks them executable.
        executable = rel.endswith(extensions) or (not Path(rel).suffix and data.startswith(b'#!'))
    else:
        executable = Path(rel).suffix in extensions
    return 0o755 if executable else 0o644


def _is_protected_release_path(rel: str, protected: list) -> bool:
    """Owner-protected paths never enter the release identity, in any casing."""
    folded = rel.casefold()
    for rule in protected:
        cand = rule.casefold()
        if folded == cand.rstrip('/') or (cand.endswith('/') and folded.startswith(cand)):
            return True
    return False


def public_release_digest(root: Path, metadata: dict) -> str:
    policy = {key: metadata[key] for key in ('schema_version', 'release_version', 'profile',
              'upstream_skills', 'upstream_owned_paths', 'protected_user_paths', 'seed_files', 'retired_skills')}
    if 'retired_skill_digests' in metadata:
        policy['retired_skill_digests'] = metadata['retired_skill_digests']
    rules = policy['upstream_owned_paths'] + policy['seed_files'] + [
        f'.agents/skills/{name}/' for name in policy['upstream_skills']]
    prefixes = tuple(rule for rule in rules if rule.endswith('/'))
    files = []
    for path in root.rglob('*'):
        rel = path.relative_to(root).as_posix()
        if rel == '.agents/carik-release.json' or not (rel in rules or rel.startswith(prefixes)):
            continue
        if rel not in policy['seed_files'] and _is_protected_release_path(rel, policy['protected_user_paths']):
            continue
        if path.is_symlink():
            raise ValueError(f'Symlink in release projection: {rel}')
        if path.is_file():
            mode = format(canonical_mode(rel), 'o')
            files.append([rel, hashlib.sha256(path.read_bytes()).hexdigest(), mode])
    raw = json.dumps({'policy': policy, 'files': sorted(files)}, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(raw.encode()).hexdigest()


FACTORY = True
META = ".agents/carik-release.json"
JOURNAL = ".agents/.update-in-progress.json"
API = "https://api.github.com/repos/eriksupit/carik-vault-public"
VERSION = re.compile(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}")


class Rejection(ValueError):
    pass


def require(condition, reason):
    if not condition:
        raise Rejection(reason)


def version(meta, installed=False):
    require(isinstance(meta, dict), "malformed-installed-metadata" if installed else "incomplete-release")
    require(type(meta.get("schema_version")) is int and meta["schema_version"] == 1, "schema-unsupported")
    if installed and "release_version" not in meta:
        return None
    value = meta.get("release_version")
    require(
        isinstance(value, str) and VERSION.fullmatch(value),
        "malformed-installed-metadata" if installed else "version-malformed",
    )
    return tuple(map(int, value.split(".")))


def validate(meta, installed=False):
    number = version(meta, installed)
    reason = "malformed-installed-metadata" if installed else "incomplete-release"
    require(meta.get("profile") in ("public", "app-build"), reason)
    if number is not None:
        digest = meta.get("release_digest")
        require(isinstance(digest, str) and re.fullmatch("[0-9a-fA-F]{64}", digest), reason)
    if not installed:
        _validate_retired_skill_digests(meta)
    return number


def transition(old, new, *, legacy_bootstrap_digests=None):
    before, after = validate(old, True), validate(new)
    if after is None:
        raise Rejection('version-malformed')
    if before is None:
        require(after[0] < 2, "cross-major-rejected")
        return "legacy-adoption"
    require(after >= before, "downgrade-rejected")
    require(after[0] < 2 or after[0] == before[0], "cross-major-rejected")
    if after == before:
        if old["release_digest"] == new["release_digest"]:
            return "idempotent-repair"
        if (
            (0, 9, 10) <= after < (1, 0, 0)
            and new.get("profile") == "app-build"
            and legacy_bootstrap_digests
            and old["release_digest"] in legacy_bootstrap_digests
        ):
            return "idempotent-repair"
        raise Rejection("same-version-conflict")
    return "upgrade"


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def state(path):
    require(not path.is_symlink(), "recovery-conflict-owner-edit")
    if not path.exists():
        return dict(kind="absent", mode=None, sha256=None)
    mode = stat.S_IMODE(path.stat().st_mode)
    if path.is_dir():
        entries = [(p.name, state(p)) for p in sorted(path.iterdir())]
        return dict(kind="dir", mode=mode, sha256=_sha256_bytes(canonical(entries)))
    require(path.is_file() and path.stat().st_nlink == 1, "recovery-conflict-owner-edit")
    return dict(kind="file", mode=mode, sha256=_sha256_bytes(path.read_bytes()))


def checked(root, rel):
    require(
        rel
        and not Path(rel).is_absolute()
        and ".." not in Path(rel).parts
        and rel == Path(rel).as_posix()
        and rel != "."
        and not _has_symlink(root, rel),
        "recovery-conflict-owner-edit",
    )
    return root / rel


def inventory(root, writes, retire):
    actions = []
    for rel, data, executable in writes:
        before = state(checked(root, rel))
        after = dict(kind="file", mode=0o755 if executable else 0o644, sha256=_sha256_bytes(data))
        actions.append(
            dict(
                path=rel,
                action="add" if before["kind"] == "absent" else "replace",
                pre_state=before,
                post_state=after,
            )
        )
    for rel in retire:
        actions.append(
            dict(
                path=rel,
                action="retire",
                pre_state=state(checked(root, rel)),
                post_state=dict(kind="absent", mode=None, sha256=None),
            )
        )
    require(
        not any(
            a["path"].casefold() in (JOURNAL, ".agents/.update.lock")
            or a["path"].casefold().startswith(".git/")
            for a in actions
        ),
        "incomplete-release",
    )
    require(len({a["path"] for a in actions}) == len(actions), "incomplete-release")
    return sorted(actions, key=lambda a: (a["path"] == META, a["path"]))


def git_check(root, affected):
    if not os.path.lexists(root / ".git"):
        return []
    try:
        p = subprocess.run(
            ["git", "--no-optional-locks", "status", "--porcelain=v1", "-z", "--untracked-files=all"],
            cwd=root,
            capture_output=True,
        )
    except OSError as exc:
        raise Rejection("git-status-failed") from exc
    require(p.returncode == 0, "git-status-failed")
    fields = iter(os.fsdecode(p.stdout).split("\0"))
    dirty = []
    for entry in fields:
        if entry:
            if entry[3:] == ".agents/.update.lock":
                continue
            dirty.append(entry[3:])
            if set(entry[:2]) & {"R", "C"}:
                dirty.append(next(fields))
    require(
        not any(d == a or d.startswith(a + "/") or a.startswith(d + "/") for d in dirty for a in affected),
        "dirty-affected-path",
    )
    return dirty


def sync_dir(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def atomic(path, data, mode=0o600):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(data)
            f.flush()
            os.fchmod(f.fileno(), mode)
            os.fsync(f.fileno())
            os.replace(temp, path)
            sync_dir(path.parent)
        finally:
            temp.unlink(missing_ok=True)


@contextlib.contextmanager
def locked(root):
    path = checked(root, ".agents/.update.lock")
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise Rejection("concurrent-apply-locked") from exc
        yield
    finally:
        os.close(fd)


def restore(root, journal, automatic=False):
    conflict = "recovery-conflict-owner-edit"
    backup = checked(root, journal["backup_dir"])
    require(backup.parent == root / "work/archive" and backup.name.startswith("update-backup-"), conflict)
    require(
        json.loads(checked(backup, "inventory.json").read_bytes()) == dict(journal, stage="applying"),
        conflict,
    )
    actions = journal["actions"]
    require(
        actions and actions[-1]["path"] == META and journal["stage"] in ("applying", "committed"), conflict
    )
    live = [state(checked(root, a["path"])) for a in actions]
    complete = all(s == a["post_state"] for s, a in zip(live, actions))
    require(journal["stage"] != "committed" or complete, conflict)
    if complete and not automatic:
        result = "applied"
    else:
        for s, a in zip(live, actions):
            require(s in (a["pre_state"], a["post_state"]), conflict)
            if a["pre_state"]["kind"] != "absent":
                require(state(checked(backup, a["path"])) == a["pre_state"], conflict)
        for a in reversed(actions):
            path = checked(root, a["path"])
            before = a["pre_state"]
            if state(path) == before:
                continue
            require(state(path) == a["post_state"], conflict)
            if before["kind"] == "absent":
                path.unlink()
            elif before["kind"] == "dir":
                moved = backup / ("moved-" + str(actions.index(a)))
                require(state(moved) == before, conflict)
                moved.rename(path)
                sync_dir(path.parent)
            else:
                atomic(path, (backup / a["path"]).read_bytes(), before["mode"])
        require(all(state(checked(root, a["path"])) == a["pre_state"] for a in actions), conflict)
        for rel in journal["new_dirs"]:
            folder = checked(root, rel)
            if folder.is_dir() and not any(folder.iterdir()):
                folder.rmdir()
        result = "rolled_back"
    (root / JOURNAL).unlink()
    sync_dir((root / JOURNAL).parent)
    return result


def commit(root, actions, payloads, report):
    require(all(state(checked(root, a["path"])) == a["pre_state"] for a in actions), "plan-drift-rejected")
    archive = checked(root, "work/archive")
    archive.mkdir(parents=True, exist_ok=True)
    backup = Path(tempfile.mkdtemp(prefix="update-backup-", dir=archive))
    report["backup_dir"] = str(backup.relative_to(root))
    additions = [a["path"] for a in actions if a["action"] == "add"]
    folders = {
        str(p.relative_to(root))
        for rel in additions
        for p in (root / rel).parents
        if root in p.parents and not p.exists()
    }
    journal = dict(
        stage="applying",
        actions=actions,
        metadata=actions[-1],
        additions=additions,
        new_dirs=sorted(folders, key=len, reverse=True),
        retirements=[a["path"] for a in actions if a["action"] == "retire"],
        **{k: report[k] for k in ("backup_dir", "prior_version", "incoming_version", "plan_digest")},
    )
    for a in actions:
        src, dest = checked(root, a["path"]), backup / a["path"]
        require(state(src) == a["pre_state"], "plan-drift-rejected")
        if src.is_dir():
            shutil.copytree(src, dest)
            for item in dest.rglob("*"):
                if item.is_file():
                    with item.open("rb") as f:
                        os.fsync(f.fileno())
                elif item.is_dir():
                    sync_dir(item)
            sync_dir(dest)
        elif src.is_file():
            atomic(dest, src.read_bytes(), a["pre_state"]["mode"])
        require(state(dest) == a["pre_state"], "plan-drift-rejected")
    atomic(backup / "added.txt", "".join(x + "\n" for x in additions).encode())
    atomic(backup / "replaced.json", canonical([a for a in actions if a["action"] != "add"]))
    atomic(backup / "inventory.json", canonical(journal))
    sync_dir(archive)
    atomic(root / JOURNAL, canonical(journal))
    try:
        for a in actions:
            path = checked(root, a["path"])
            require(state(path) == a["pre_state"], "plan-drift-rejected")
            if a["action"] == "retire":
                path.rename(backup / ("moved-" + str(actions.index(a))))
                sync_dir(path.parent)
            else:
                atomic(path, payloads[a["path"]], a["post_state"]["mode"])
        require(
            all(state(checked(root, a["path"])) == a["post_state"] for a in actions), "plan-drift-rejected"
        )
        atomic(root / JOURNAL, canonical(dict(journal, stage="committed")))
    except Exception as error:
        report["reason"] = str(error)
        try:
            return restore(root, journal, automatic=True)
        except Exception as failure:
            report["reason"] += "; rollback: " + str(failure)
            return "rollback_failed"
    (root / JOURNAL).unlink()
    sync_dir((root / JOURNAL).parent)
    return "applied"


def fetch(url):
    with urllib.request.urlopen(url, timeout=45) as response:
        return response.read()


def discover(tag, profile, folder):
    bad = "incomplete-release"
    require(not tag or tag.startswith("v") and VERSION.fullmatch(tag[1:]), bad)
    release = json.loads(fetch(API + "/releases/" + ("tags/" + tag if tag else "latest")))
    name = release["tag_name"]
    require(
        name.startswith("v")
        and VERSION.fullmatch(name[1:])
        and (not tag or name == tag)
        and not release.get("draft")
        and not release.get("prerelease"),
        bad,
    )
    ref = json.loads(fetch(API + "/git/refs/tags/" + name))["object"]
    for _ in range(8):
        require(re.fullmatch("[a-f0-9]{40}", ref["sha"]), bad)
        if ref["type"] == "commit":
            break
        require(ref["type"] == "tag", bad)
        ref = json.loads(fetch(API + "/git/tags/" + ref["sha"]))["object"]
    else:
        raise Rejection(bad)
    assets = {a["name"]: a["browser_download_url"] for a in release["assets"]}
    require(len(assets) == len(release["assets"]), bad)

    def asset(key):
        url = assets[key]
        require(
            url == "https://github.com/eriksupit/carik-vault-public/releases/download/" + name + "/" + key,
            bad,
        )
        return fetch(url)

    manifest = json.loads(asset("carik-release-manifest.json"))
    require(
        (manifest["tag"], manifest["release_version"], manifest["commit_sha"])
        == (name, name[1:], ref["sha"]),
        bad,
    )
    target = folder / "release.zip"
    for key in ("carik-vault-release.zip", "carik-claude-plugin.zip"):
        data = asset(key)
        digest = _sha256_bytes(data)
        require(
            digest == manifest["assets"][key]["sha256"]
            and asset(key + ".sha256").decode().split() == [digest, key],
            "checksum-mismatch",
        )
        if key == "carik-vault-release.zip":
            target.write_bytes(data)
            with zipfile.ZipFile(target) as archive:
                embedded = json.loads(archive.read("carik-vault/" + META))
                require(
                    embedded["release_version"] == name[1:]
                    and embedded["profile"] == "public"
                    and embedded["release_digest"] == manifest["public_release_digest"]
                    and _sha256_bytes(
                        archive.read("carik-vault/.agents/skills/update-carik/scripts/update_carik.py")
                    )
                    == manifest["public_updater_sha256"],
                    "checksum-mismatch",
                )
    if profile == "app-build":
        target.write_bytes(
            fetch("https://github.com/eriksupit/carik-vault-public/archive/" + ref["sha"] + ".zip")
        )
    return target, manifest


def run_update(
    target_root,
    source_path,
    from_github,
    github_url,
    apply,
    profile=None,
    plan_digest=None,
    recover_rollback=False,
    tag=None,
    diff_protected=False,
):
    root = target_root.resolve()
    report: dict[str, Any] = dict(
        status="rejected",
        compatibility_status="rejected",
        compatibility_reason="ok",
        source_trust="github-release-verified" if from_github else "local-owner-selected",
        prior_version=None,
        incoming_version=None,
        post_version=None,
        profile=None,
        schema_version=None,
        release_digest=None,
        plan_digest=None,
        release_built_date=None,
        protected_skips=[],
        backup_dir=None,
        target=str(root),
    )
    try:
        require(not (diff_protected and (apply or recover_rollback)), "incomplete-release")
        require(not (root / ".agents").is_symlink(), "metadata-protected")
        require((root / ".agents").is_dir(), "metadata-missing")
        with locked(root) if apply or recover_rollback else contextlib.nullcontext():
            if recover_rollback:
                require(not (apply or source_path or from_github or plan_digest), "incomplete-release")
                journal = json.loads(checked(root, JOURNAL).read_bytes())
                report.update(
                    {
                        k: journal[k]
                        for k in ("backup_dir", "prior_version", "incoming_version", "plan_digest")
                    }
                )
                report["status"] = restore(root, journal)
            else:
                require(not os.path.lexists(root / JOURNAL), "interrupted-update-detected")
                path = root / META
                require(
                    not path.is_symlink(), "metadata-protected" if apply else "malformed-installed-metadata"
                )
                require(path.exists(), "metadata-missing")
                require(path.is_file(), "malformed-installed-metadata")
                try:
                    old = json.loads(path.read_bytes())
                except ValueError as exc:
                    raise Rejection("malformed-installed-metadata") from exc
                validate(old, True)
                report.update(
                    prior_version=old.get("release_version"), profile=old["profile"], schema_version=1
                )
                markers = _find_app_build_markers(root)
                correction = old["profile"] == "public" and bool(markers)
                if correction:
                    require(
                        FACTORY
                        and "release_version" not in old
                        and profile == "app-build"
                        and all(not _has_symlink(root, r) for r in markers),
                        "profile-mismatch",
                    )
                    report["profile"] = "app-build"
                require(
                    (FACTORY or report["profile"] == "public") and profile in (None, report["profile"]),
                    "profile-mismatch",
                )
                require(
                    not github_url and bool(source_path) != bool(from_github) and (not tag or from_github),
                    "incomplete-release",
                )
                require(
                    not _has_symlink(root, LOCAL_PROTECT_FILE)
                    and path.stat().st_nlink == 1
                    and all(p.stat().st_mode & 0o222 and os.access(p, os.W_OK) for p in (path, path.parent))
                    and not _matches_prefix(META, _load_local_protected_paths(root), casefold=True),
                    "metadata-protected",
                )
                with tempfile.TemporaryDirectory(prefix="carik-update-") as tmp:
                    folder = Path(tmp)
                    manifest = None
                    if from_github:
                        source_path, manifest = discover(tag, report["profile"], folder)
                    source = _resolve_release_root(source_path.resolve(), folder)
                    if source_path.is_dir():

                        def ignore(parent, names):
                            # Case-insensitive volumes alias any casing, so compare casefolded names.
                            rel = Path(parent).relative_to(source).as_posix().casefold()
                            excluded = {".git", "__pycache__", ".lane-a-sandbox"}
                            if (source / META).is_file():
                                return [n for n in names if n in excluded or n.startswith('.env') or Path(parent)/n == folder]
                            folded = {n.casefold() for n in names}
                            if rel == ".":
                                excluded.update({"notes", "raw-kb", "handoff", ".obsidian"})
                            if rel == "work":
                                excluded.update(folded - {"build", "workflow.md"})
                            if rel == "work/build":
                                excluded.update(folded - {"carik-manifest.json"})
                            if rel == ".agents":
                                excluded.update(
                                    {"sessions", "archive", "incidents", "approvals", "harness", "debt.md", "incidents.md"}
                                )
                            if rel == ".agents/hooks":
                                excluded.add("checks")
                            return [
                                n
                                for n in names
                                if n.casefold() in excluded or n.startswith(".env") or Path(parent) / n == folder
                            ]

                        source = shutil.copytree(source, folder / "snapshot", symlinks=True, ignore=ignore)
                    result = _plan(
                        root,
                        source,
                        manifest['tag'] if manifest else str(source_path),
                        report["profile"],
                        correction,
                        old,
                        manifest,
                        apply,
                        plan_digest,
                        report,
                        diff_protected=diff_protected,
                    )
                    report.update(result)
                    if report["status"] == "rejected":
                        report.update(
                            compatibility_status="rejected", compatibility_reason="incomplete-release"
                        )
    except (OSError, ValueError, KeyError, TypeError, AttributeError, zipfile.BadZipFile) as exc:
        reason = str(exc) if isinstance(exc, Rejection) else "incomplete-release"
        report.update(
            status="rejected", compatibility_status="rejected", compatibility_reason=reason, reason=str(exc)
        )
    if not _has_symlink(root, META) and (root / META).is_file():
        with contextlib.suppress(OSError, ValueError, AttributeError):
            report["post_version"] = json.loads((root / META).read_bytes()).get("release_version")
    return report


def _plan(
    target_root,
    release_root,
    source_label,
    target_profile,
    profile_correction,
    old,
    manifest,
    apply,
    expected,
    report,
    diff_protected: bool = False,
):
    release_meta: dict[str, Any]
    meta_file = release_root / META
    synthesized_meta = False
    effective_src_manifest = None
    digests = {}
    retire = []
    if meta_file.is_file():
        require(not _has_symlink(release_root, META), "incomplete-release")
        release_meta = json.loads(meta_file.read_bytes())
        validate(release_meta)
        require(
            release_meta["profile"] == "public" and not _find_app_build_markers(release_root),
            "profile-mismatch",
        )
        require(
            public_release_digest(release_root, release_meta) == release_meta["release_digest"],
            "checksum-mismatch",
        )
    else:
        require(_is_app_build_source_root(release_root), "profile-mismatch")
        spec = json.loads((release_root / "work/build/carik-manifest.json").read_bytes())
        version(spec)
        require((release_root / "profiles/app-build/vendor/manifest.json").is_file(), "incomplete-release")
        effective_src_manifest, digests = profile_skills(release_root, "app-build")
        release_meta = profile_release_metadata(
            release_root,
            "app-build",
            effective_src_manifest,
            digests,
            dt.date(*spec["zip_timestamp"][:3]).isoformat(),
        )
        synthesized_meta = True
    release_profile = release_meta["profile"]
    require(target_profile == release_profile, "profile-mismatch")
    if manifest:
        require(
            manifest["release_version"] == release_meta["release_version"]
            and manifest[release_profile.replace("-", "_") + "_release_digest"]
            == release_meta["release_digest"],
            "checksum-mismatch",
        )
    report.update(
        incoming_version=release_meta["release_version"],
        release_digest=release_meta["release_digest"],
        release_built_date=release_meta.get("built_date"),
        commit_sha=manifest and manifest["commit_sha"],
    )
    legacy_bootstrap_digests = None
    if release_profile == "app-build" and effective_src_manifest is not None:
        legacy_bootstrap_digests = legacy_app_build_release_digests(
            release_root,
            release_meta["release_version"],
            effective_src_manifest,
            digests,
        )
    report["compatibility_status"] = transition(
        old,
        release_meta,
        legacy_bootstrap_digests=legacy_bootstrap_digests,
    )
    require(not apply or expected, "plan-digest-required")
    release_meta.pop("release_zip_url", None)
    release_meta["releases_api_url"] = API + "/releases/latest"
    base = dict(
        source=source_label,
        target=str(target_root),
        target_profile=target_profile,
        release_profile=release_profile,
    )
    policy_err = _validate_wave2_ownership_policy(release_root, release_meta, release_profile)
    if policy_err:
        return {**base, "status": "rejected", "reason": policy_err}

    upstream_skills = set(release_meta.get("upstream_skills", []))
    upstream_owned_paths = list(release_meta.get("upstream_owned_paths", []))
    for rule in upstream_owned_paths:
        path = str(rule).replace('\\', '/').casefold().rstrip('/')
        if path == '.claude' or (path + '/').startswith('.claude/skills/'):
            raise ValueError('Claude skill projections are local, not upstream-owned')
    default_protected = (
        APP_BUILD_PROTECTED_USER_PATHS if release_profile == "app-build" else DEFAULT_PROTECTED_USER_PATHS
    )
    target_protected: list[str] = []
    local_meta_path = target_root / ".agents" / "carik-release.json"
    if local_meta_path.is_file() and not local_meta_path.is_symlink():
        try:
            raw_target_prot = json.loads(local_meta_path.read_text(encoding="utf-8")).get("protected_user_paths", [])
            if isinstance(raw_target_prot, list):
                target_protected = [str(p) for p in raw_target_prot if isinstance(p, str)]
        except (OSError, ValueError):
            pass
    incoming_protected = release_meta.get("protected_user_paths", [])
    if not isinstance(incoming_protected, list):
        incoming_protected = []
    local_protected = _load_local_protected_paths(target_root)
    base_protected = _dedup_rules(default_protected, DEFAULT_PROTECTED_USER_PATHS, target_protected, incoming_protected)
    protected_user_paths = _dedup_rules(base_protected, local_protected)
    if effective_src_manifest is not None and local_meta_path.is_file() and not local_meta_path.is_symlink():
        try:
            previous = json.loads(local_meta_path.read_bytes())
        except (OSError, ValueError) as exc:
            return {**base, 'status': 'rejected', 'reason': f'Cannot verify prior vendor digests: {exc}'}
        conflicts, retire = _vendor_changes(target_root, release_root, previous, protected_user_paths,
                                            effective_src_manifest['retired'])
        legacy_conflicts, legacy_archive = _legacy_profile_changes(
            target_root, release_root, previous, protected_user_paths)
        if 'profiles/app-build/vendor' in legacy_conflicts:
            return {**base, 'status': 'rejected', 'reason': 'legacy-vendor-mirror-stale',
                    'modified_paths': legacy_conflicts,
                    'recovery': 'Review protected paths and links. Back up profiles/app-build/vendor/ '
                                'outside the vault, then move the stale folder out of the project before retrying.'}
        conflicts.extend(legacy_conflicts)
        retire.extend(legacy_archive)
        if conflicts:
            return {**base, 'status': 'rejected', 'reason': 'vendor-local-modification',
                    'modified_paths': conflicts,
                    'recovery': 'Back up your changes and restore the original skill, or protect its directory in .agents/update-protect.txt.'}
        for slug in digests:
            if _matches_skill_rule(slug, protected_user_paths):
                prior_digest = previous.get('vendor_skill_digests', {}).get(slug)
                if prior_digest:
                    release_meta['vendor_skill_digests'][slug] = prior_digest
                else:
                    release_meta['vendor_skill_digests'].pop(slug)
    persisted_meta = _effective_release_meta(
        target_root,
        release_meta,
        base_protected,
        protected_user_paths,
        default_protected,
        profile_correction,
    )
    persisted_meta_bytes = (json.dumps(persisted_meta, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    effective_upstream_skills = set(persisted_meta.get("upstream_skills", []))
    retired_skill_digests = _validate_retired_skill_digests(release_meta)
    manifest_contradictions, retired_skills_to_check = _load_manifest_retirement_state(
        release_root, target_root, upstream_skills, effective_src_manifest
    )
    retired_symlinks, retirement_conflicts, verified_retire = _inspect_retired_skills(
        target_root,
        retired_skills_to_check,
        retired_skill_digests=retired_skill_digests,
        protected_user_paths=protected_user_paths,
        already_retired=set(retire),
    )
    retire = sorted(set(retire) | set(verified_retire))

    added: list[str] = []
    updated: list[str] = []
    unchanged: list[str] = []
    skipped_protected: list[str] = []
    protected_with_upstream_changes: list[str] = []
    control_files_with_upstream_changes: list[str] = []
    owner_data_protected_with_upstream_changes: list[str] = []
    control_file_template_sources: dict[str, str] = {}
    protected_diffs: dict[str, dict[str, Any]] = {}

    planned_writes: list[tuple[str, bytes, bool]] = []
    symlinked: list[str] = [p for p in ("work", "work/archive") if _has_symlink(target_root, p)]

    projected_sys_ontology: dict[str, str] | None = None
    if release_profile == "app-build":
        ont_sys_dir = release_root / ".agents" / "ontology" / "system"
        if ont_sys_dir.is_dir() and not ont_sys_dir.is_symlink():
            ont_allowed_skills = (
                set(effective_src_manifest["harness_owned"])
                if effective_src_manifest is not None
                else set(upstream_skills)
            )
            ont_allowed_retired = (
                set(effective_src_manifest.get("retired", []))
                if effective_src_manifest is not None
                else set(release_meta.get("retired_skills", []))
            )
            projected_sys_ontology, _ = project_sys_ontology_tree(
                release_root,
                ont_sys_dir,
                target_profile=release_profile,
                allowed_skill_slugs=ont_allowed_skills,
                allowed_retired_slugs=ont_allowed_retired,
                target_anchor_overrides=app_build_anchor_overrides(release_root),
            )

    for root_s, dirnames, filenames in os.walk(release_root, followlinks=False):
        if release_profile == "app-build":
            dirnames[:] = [
                d for d in sorted(dirnames)
                if d not in (".git", "__pycache__") and not d.startswith(".carik.")
            ]
        else:
            dirnames.sort()
        filenames.sort()
        cur = Path(root_s)
        for fname in filenames:
            src_file = cur / fname
            if src_file.is_symlink():
                continue
            rel_posix = src_file.relative_to(release_root).as_posix()
            if effective_src_manifest is not None:
                if rel_posix.startswith('profiles/app-build/vendor/'):
                    destination = _vendor_destination(rel_posix, digests)
                    if destination is None:
                        continue
                    rel_posix = destination
                elif rel_posix.startswith(('.agents/agent-sources/', '.agents/licenses/')):
                    continue
                elif rel_posix.startswith('.agents/skills/') and rel_posix.split('/')[2] in digests:
                    continue
            if release_profile == "app-build" and _is_app_build_excluded(rel_posix):
                continue
            seed_set = SEED_IF_MISSING if release_profile == "public" else APP_BUILD_SEED_IF_MISSING
            if rel_posix in seed_set:
                if release_profile == "app-build" and rel_posix == ".agents/Debt.md":
                    # Always seed app-build .agents/Debt.md from profiles/app-build/templates/.agents/Debt.md,
                    # never from a local factory checkout's private .agents/Debt.md.
                    continue
                if _matches_prefix(rel_posix, local_protected, casefold=True) or os.path.lexists(target_root / rel_posix):
                    _record_protected_change(
                        target_root,
                        rel_posix,
                        src_file.read_bytes(),
                        skipped_protected,
                        protected_with_upstream_changes,
                        release_root=release_root,
                        release_profile=release_profile,
                        local_protected=local_protected,
                        control_files_with_upstream_changes=control_files_with_upstream_changes,
                        owner_data_protected_with_upstream_changes=owner_data_protected_with_upstream_changes,
                        control_file_template_sources=control_file_template_sources,
                        protected_diffs=protected_diffs,
                        diff_protected=diff_protected,
                    )
                elif _has_symlink(target_root, rel_posix):
                    symlinked.append(rel_posix)
                else:
                    added.append(rel_posix)
                    planned_writes.append((rel_posix, src_file.read_bytes(), False))
                continue
            if not _is_upstream_allowed(
                rel_posix, upstream_owned_paths, upstream_skills, protected_user_paths
            ):
                _record_protected_change(
                    target_root,
                    rel_posix,
                    src_file.read_bytes(),
                    skipped_protected,
                    protected_with_upstream_changes,
                    release_root=release_root,
                    release_profile=release_profile,
                    local_protected=local_protected,
                    control_files_with_upstream_changes=control_files_with_upstream_changes,
                    owner_data_protected_with_upstream_changes=owner_data_protected_with_upstream_changes,
                    control_file_template_sources=control_file_template_sources,
                    protected_diffs=protected_diffs,
                    diff_protected=diff_protected,
                )
                continue
            if _has_symlink(target_root, rel_posix):
                symlinked.append(rel_posix)
                continue

            dst_file = target_root / rel_posix
            if rel_posix == ".agents/carik-release.json":
                src_bytes = persisted_meta_bytes
            elif (
                release_profile == "app-build"
                and rel_posix.startswith(".agents/ontology/system/")
                and rel_posix.endswith(".yaml")
            ):
                sub_rel = rel_posix[len(".agents/ontology/system/"):]
                projected_text = (
                    projected_sys_ontology.get(sub_rel)
                    if projected_sys_ontology is not None
                    else None
                )
                if projected_text is None:
                    continue
                src_bytes = projected_text.encode("utf-8")
            else:
                src_bytes = src_file.read_bytes()
                if rel_posix == ".agents/skills/manifest.json":
                    if effective_src_manifest is not None:
                        selected = {name: rule for name, rule in effective_src_manifest['harness_owned'].items()
                                    if name in effective_upstream_skills}
                        src_bytes = json.dumps({**effective_src_manifest, 'harness_owned': selected}).encode()
                    removed = {Path(rel).name for rel in retire if rel.startswith('.agents/skills/')}
                    src_bytes = _merge_skill_manifest(src_bytes, dst_file, effective_upstream_skills | removed)
            desired_mode = canonical_mode(rel_posix, release_profile, src_bytes)
            is_exec = desired_mode == 0o755

            if not dst_file.exists():
                added.append(rel_posix)
                planned_writes.append((rel_posix, src_bytes, is_exec))
            elif (dst_file.stat().st_mode & 0o777) != desired_mode or dst_file.read_bytes() != src_bytes:
                updated.append(rel_posix)
                planned_writes.append((rel_posix, src_bytes, is_exec))
            else:
                unchanged.append(rel_posix)

    if release_profile == "app-build":
        rel_css = ".agents/previews/style.css"
        if rel_css not in added and rel_css not in skipped_protected and rel_css not in symlinked:
            css_bytes = _extract_default_preview_css(release_root)
            if css_bytes is not None:
                if _matches_prefix(rel_css, local_protected, casefold=True) or os.path.lexists(target_root / rel_css):
                    _record_protected_change(
                        target_root,
                        rel_css,
                        css_bytes,
                        skipped_protected,
                        protected_with_upstream_changes,
                        release_root=release_root,
                        release_profile=release_profile,
                        local_protected=local_protected,
                        control_files_with_upstream_changes=control_files_with_upstream_changes,
                        owner_data_protected_with_upstream_changes=owner_data_protected_with_upstream_changes,
                        control_file_template_sources=control_file_template_sources,
                        protected_diffs=protected_diffs,
                        diff_protected=diff_protected,
                    )
                elif _has_symlink(target_root, rel_css):
                    symlinked.append(rel_css)
                else:
                    added.append(rel_css)
                    planned_writes.append((rel_css, css_bytes, False))

        rel_debt = ".agents/Debt.md"
        if rel_debt not in added and rel_debt not in skipped_protected and rel_debt not in symlinked:
            debt_tpl = release_root / "profiles" / "app-build" / "templates" / ".agents" / "Debt.md"
            if debt_tpl.is_file() and not debt_tpl.is_symlink():
                debt_bytes = debt_tpl.read_text(encoding="utf-8").replace(
                    "{{DATE}}", dt.date.today().isoformat()
                ).encode("utf-8")
                if _matches_prefix(rel_debt, local_protected, casefold=True) or os.path.lexists(target_root / rel_debt):
                    _record_protected_change(
                        target_root,
                        rel_debt,
                        debt_bytes,
                        skipped_protected,
                        protected_with_upstream_changes,
                        release_root=release_root,
                        release_profile=release_profile,
                        local_protected=local_protected,
                        control_files_with_upstream_changes=control_files_with_upstream_changes,
                        owner_data_protected_with_upstream_changes=owner_data_protected_with_upstream_changes,
                        control_file_template_sources=control_file_template_sources,
                        protected_diffs=protected_diffs,
                        diff_protected=diff_protected,
                    )
                elif _has_symlink(target_root, rel_debt):
                    symlinked.append(rel_debt)
                else:
                    added.append(rel_debt)
                    planned_writes.append((rel_debt, debt_bytes, False))

    visited_rels = set(added) | set(updated) | set(unchanged) | set(skipped_protected) | set(symlinked)
    control_candidates = (
        tuple(APP_BUILD_CONTROL_TEMPLATE_MAP) if release_profile == "app-build" else PUBLIC_CONTROL_FILE_PATHS
    )
    for rel_posix in control_candidates:
        if rel_posix in visited_rels:
            continue
        if _is_upstream_allowed(rel_posix, upstream_owned_paths, upstream_skills, protected_user_paths):
            continue
        resolved = _resolve_control_template_source(release_root, release_profile, rel_posix)
        if resolved is None:
            continue
        _record_protected_change(
            target_root,
            rel_posix,
            resolved[1],
            skipped_protected,
            protected_with_upstream_changes,
            release_root=release_root,
            release_profile=release_profile,
            local_protected=local_protected,
            control_files_with_upstream_changes=control_files_with_upstream_changes,
            owner_data_protected_with_upstream_changes=owner_data_protected_with_upstream_changes,
            control_file_template_sources=control_file_template_sources,
            protected_diffs=protected_diffs,
            diff_protected=diff_protected,
        )

    control_files_with_upstream_changes = sorted(set(control_files_with_upstream_changes))
    owner_data_protected_with_upstream_changes = sorted(set(owner_data_protected_with_upstream_changes))
    protected_with_upstream_changes = sorted(
        set(control_files_with_upstream_changes) | set(owner_data_protected_with_upstream_changes)
    )
    control_file_template_sources = {
        rel: control_file_template_sources[rel] for rel in control_files_with_upstream_changes
    }
    if diff_protected:
        protected_diffs = {
            rel: protected_diffs[rel] for rel in control_files_with_upstream_changes if rel in protected_diffs
        }

    if synthesized_meta:
        rel_meta = ".agents/carik-release.json"
        if _has_symlink(target_root, rel_meta):
            symlinked.append(rel_meta)
        else:
            meta_bytes = persisted_meta_bytes
            dst_meta = target_root / rel_meta
            if not dst_meta.exists():
                added.append(rel_meta)
                planned_writes.append((rel_meta, meta_bytes, False))
            elif (dst_meta.stat().st_mode & 0o777) != canonical_mode(rel_meta) or dst_meta.read_bytes() != meta_bytes:
                updated.append(rel_meta)
                planned_writes.append((rel_meta, meta_bytes, False))
            else:
                unchanged.append(rel_meta)

    retired_set = set(retired_skills_to_check)
    planned_retired_writes = sorted(
        {
            f".agents/skills/{parts[2]}/"
            for rel_posix, _, _ in planned_writes
            if rel_posix.startswith(".agents/skills/")
            for parts in (rel_posix.split("/"),)
            if len(parts) >= 4 and parts[2] in retired_set
        }
    )
    for p in retired_symlinks:
        if p not in symlinked:
            symlinked.append(p)

    if symlinked:
        return {**base, "status": "rejected", "reason": "Target path traverses a symlink: " + ", ".join(symlinked)}

    if manifest_contradictions or planned_retired_writes:
        conflict_items = sorted(
            set(f".agents/skills/{name}/" for name in manifest_contradictions) | set(planned_retired_writes)
        )
        return {
            **base,
            "status": "rejected",
            "retirement_conflicts": conflict_items,
            "reason": (
                "retirement-conflict: incoming release has contradictory active/retired declarations "
                "or planned skill writes under retired name(s): "
                + ", ".join(conflict_items)
                + ". Refusing update before any writes."
            ),
        }

    if retirement_conflicts:
        return {
            **base,
            "status": "rejected",
            "retirement_conflicts": retirement_conflicts,
            "reason": (
                "retirement-conflict: incoming manifest marks skill(s) as retired, but active local "
                "path(s) exist without a trusted prior file-digest baseline: "
                + ", ".join(retirement_conflicts)
                + ". The updater fails closed and never auto-deletes local skill directories. "
                "Review and archive or remove these path(s) manually (e.g., move to work/archive/), "
                "or rename custom skills, then re-run the update."
            ),
        }

    drift = _ownership_drift(
        target_root,
        [p for p, _, _ in planned_writes],
        release_meta,
        protected_user_paths=protected_user_paths,
        profile_correction=profile_correction,
    )
    if drift:
        return {
            **base,
            "status": "rejected",
            "reason": (
                "Release package claims existing local paths: "
                + ", ".join(drift)
                + ". To keep your local versions untouched, add those paths to .agents/update-protect.txt."
            ),
        }

    if release_profile == "app-build":
        wave2_err = _verify_wave2_effective_set(target_root, planned_writes, release_root=release_root)
        if wave2_err:
            return {**base, "status": "rejected", "reason": wave2_err}

    custom_skills = [name for name in _detect_user_custom_skills(target_root, upstream_skills)
                     if f'.agents/skills/{name}' not in retire]
    require(not _matches_prefix(META,protected_user_paths,casefold=True),'metadata-protected')
    require(not os.path.lexists(target_root/JOURNAL), 'interrupted-update-detected')
    if not any(rel==META for rel,_,_ in planned_writes):
        planned_writes.append((META,persisted_meta_bytes,False))
    actions = inventory(target_root,planned_writes,retire)
    dirty_git = git_check(target_root, [] if diff_protected else [a['path'] for a in actions])
    report.update(protected_skips=skipped_protected,planned_actions=actions)
    plan = {k:report[k] for k in ('target','profile','source_trust','incoming_version','release_digest',
                                   'commit_sha','prior_version','planned_actions')}
    plan.update(prior_release_digest=old.get('release_digest'),
                protected_paths_digest=_sha256_bytes(canonical(protected_user_paths)),
                unchanged=[(r,state(checked(target_root,r))) for r in sorted(unchanged)])
    report['plan_digest'] = _sha256_bytes(canonical(plan))
    status='dry-run'
    if apply:
        require(expected==report['plan_digest'],'plan-drift-rejected')
        status = commit(target_root,actions,{p:data for p,data,_ in planned_writes},report)
    backup_dir_rel=report['backup_dir']
    return {
        "status": status,
        **({'cowork_notice': 'Cowork: rebuild the plugin and verify its displayed version after owner upload.'} if status == 'applied' else {}),
        **({'projection_notice': 'Run harness-aware fit to review and refresh Claude Code skills.'}
           if apply and (target_root / '.claude/skills/.carik-projection.json').is_file() else {}),
        "profile": release_profile,
        "source": source_label,
        "release_built_date": release_meta.get("built_date"),
        "target": str(target_root),
        "backup_dir": backup_dir_rel,
        "counts": {
            "added": len(added),
            "updated": len(updated),
            "unchanged": len(unchanged),
            "skipped_protected": len(skipped_protected),
            "protected_with_upstream_changes": len(protected_with_upstream_changes),
            "control_files_with_upstream_changes": len(control_files_with_upstream_changes),
        },
        "added": added,
        "updated": updated,
        "retired_to_backup": retire,
        "preserved_user_skills": custom_skills,
        "local_protected_rules": local_protected,
        "skipped_protected": skipped_protected,
        "protected_with_upstream_changes": protected_with_upstream_changes,
        "control_files_with_upstream_changes": control_files_with_upstream_changes,
        "owner_data_protected_with_upstream_changes": owner_data_protected_with_upstream_changes,
        "control_file_template_sources": control_file_template_sources,
        **({"protected_diffs": protected_diffs} if diff_protected else {}),
        "dirty_git_warning": (
            f"Target vault has {len(dirty_git)} uncommitted Git path(s); commit or stash before --apply to keep diffs clean."
            if dirty_git
            else None
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verified updater for child Carik vaults.")
    parser.add_argument("--target", default=".", help="Path to child Carik vault root (default: .)")
    parser.add_argument("--source", default=None, help="Path to release ZIP, extracted folder, or app-build repo root.")
    parser.add_argument("--from-github", action="store_true", help="Download official release ZIP from GitHub.")
    parser.add_argument("--url", default=None, help=argparse.SUPPRESS)
    parser.add_argument(
        "--profile",
        choices=("public", "app-build"),
        default=None,
        help="Override target vault profile detection (auto-detected from .agents/carik-release.json or profiles/app-build/).",
    )
    parser.add_argument("--apply", action="store_true", help="Apply update after previewing (default is dry-run).")
    parser.add_argument(
        "--diff-protected",
        action="store_true",
        help="Print read-only unified diffs for protected control files with upstream changes without mutating the target vault.",
    )
    parser.add_argument('--plan-digest')
    parser.add_argument('--tag')
    parser.add_argument('--recover-rollback',action='store_true')
    args = parser.parse_args(argv)
    result = run_update(Path(args.target),Path(args.source) if args.source else None,args.from_github,
                        args.url,args.apply,args.profile,args.plan_digest,args.recover_rollback,args.tag,
                        diff_protected=args.diff_protected)
    print(json.dumps(result,indent=2,ensure_ascii=False))
    return 0 if result['status'] in ('dry-run','applied','no-op') or (args.recover_rollback and result['status']=='rolled_back') else 1


if __name__ == '__main__':
    raise SystemExit(main())
