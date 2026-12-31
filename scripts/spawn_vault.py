#!/usr/bin/env python3
"""Local Forge Vault Generator — Initialize a Standalone Derived Vault.

Crystallizes a clean, standalone Carik vault grounded in the CARIK-CHARTER.md
Dual Doctrine (File-Over-App and Reasoning-Over-Mechanic), supporting profiles
declared under `profiles/<name>/profile.json` (default: `app-build` for
deterministic software engineering).
"""

from __future__ import annotations

import argparse
import ast
import copy
import hashlib
import runpy
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

if __package__:
    from .skill_store import filter_profile_skills, implementation_digest
else:
    from skill_store import filter_profile_skills, implementation_digest

_BASE_COPY_IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store", "backup-*.zip")


def COPY_IGNORE(directory: str, names: list[str]) -> set[str]:
    """Ignore caches, OS metadata, private backups, local index caches, agent-identity.md, and PERSONA-PEMILIK.md (any casing)."""
    ignored = set(_BASE_COPY_IGNORE(directory, names))
    parent_is_agents = Path(directory).name.casefold() == ".agents"
    for name in names:
        lower = name.lower()
        if (
            lower == "persona-pemilik.md"
            or (lower.startswith("backup-") and lower.endswith(".zip"))
            or (parent_is_agents and lower == "index")
            or (parent_is_agents and lower == "agent-identity.md")
            or lower.startswith(("vault-fts5.sqlite", "owner-private-fts5.sqlite", "owner-private-paths.json"))
        ):
            ignored.add(name)
    return ignored

REQUIRED_OBSIDIAN_FILES = (
    "app.json",
    "appearance.json",
    "core-plugins.json",
)
STERILE_INCIDENTS_INDEX = "# Incidents\n\n## Active incidents\n\nNo active incidents.\n"
LEGACY_PRE_0_9_10_RUNTIME_SCRIPTS = (
    "governance_store.py",
    "preview_artifact.py",
    "prose_style_audit.py",
    "skill_store.py",
    "spawn_vault.py",
    "sync-skills.py",
    "verify_activation.py",
)
# The only scripts/ files an app-build child receives; every other factory script stays factory-only.
APP_BUILD_CHILD_RUNTIME_SCRIPTS = (
    "governance_store.py",
    "ontology_check.py",
    "preview_artifact.py",
    "prose_style_audit.py",
    "skill_store.py",
    "spawn_vault.py",
    "sync-skills.py",
    "verify_activation.py",
)
APP_BUILD_CLAUDE_AGENT_FILES = (
    ".claude/agents/carik-brain-read.md",
    ".claude/agents/carik-brain-write.md",
)
WAVE2_NON_APP_BUILD_FILTERED_HOOKS = (
    "brain-lease-guard.py",
    "test_brain_lease_guard.py",
)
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
WAVE2_APPROVED_AGENT_TOOLS = {
    ".claude/agents/carik-brain-read.md": ("carik-brain-read", ("Read", "Grep", "Glob")),
    ".claude/agents/carik-brain-write.md": ("carik-brain-write", ("Read", "Grep", "Glob", "Write", "Edit")),
}
WAVE2_FORBIDDEN_AGENT_KEYS = frozenset({"role", "skills", "write_envelope", "memory", "mcpServers", "permissionMode"})
_OS_ROOT_SYMLINKS = frozenset({Path("/tmp"), Path("/var"), Path("/etc")})


def _parse_agent_frontmatter(raw: bytes) -> tuple[str | None, list[str], set[str]] | None:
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
    name: str | None = None
    tools: list[str] = []
    keys: set[str] = set()
    in_tools = False
    for line in lines[1:end_idx]:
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
        k, v = k.strip(), v.strip()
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


def _validate_raw_target_path(raw_target: Path) -> tuple[Path | None, str | None]:
    """Reject '..' traversal before normalization, walk raw absolute components via lstat, and return canonical path."""
    raw_str = str(raw_target)
    if not raw_str or "\x00" in raw_str:
        return None, "Invalid empty or NUL target path"
    raw_obj = Path(raw_str)
    if ".." in raw_obj.parts:
        return None, f"Unsafe parent traversal '..' in target path: '{raw_str}'"
    raw_abs = raw_obj if raw_obj.is_absolute() else (Path(os.getcwd()) / raw_obj)
    if ".." in raw_abs.parts:
        return None, f"Unsafe parent traversal '..' in target path: '{raw_abs}'"

    parts = raw_abs.parts
    cur = Path(parts[0])
    for part in parts[1:]:
        if part == ".":
            continue
        cur = cur / part
        if cur in _OS_ROOT_SYMLINKS:
            continue
        if os.path.lexists(cur):
            try:
                st = os.lstat(cur)
            except OSError as exc:
                return None, f"Cannot inspect target ancestor '{cur}': {exc}"
            if stat.S_ISLNK(st.st_mode):
                return None, f"Unsafe symlinked target ancestor: '{cur}'"
            if not stat.S_ISDIR(st.st_mode):
                return None, f"Unsafe non-directory target ancestor: '{cur}'"

    return raw_abs.resolve(), None


def _preflight_claude_assets(
    raw_target: Path,
    vault_root: Path,
    profile: str,
) -> tuple[Path | None, str | None]:
    """Validate raw target path, all correlated source files/wiring, destination ancestors/hardlinks, and conflicts before any mkdir/copy."""
    canonical_target, path_err = _validate_raw_target_path(raw_target)
    if path_err or canonical_target is None:
        return None, path_err or "Invalid target path"

    # Validate relevant destination directory ancestors via lstat before any mkdir/copy
    for rel_anc in (
        (".claude",),
        (".claude", "agents"),
        (".agents",),
        (".agents", "hooks"),
    ):
        cur = canonical_target.joinpath(*rel_anc)
        try:
            st = os.lstat(cur)
        except FileNotFoundError:
            continue
        except OSError as exc:
            return None, f"Cannot inspect destination ancestor '{cur}': {exc}"
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
            return None, f"Unsafe destination ancestor '{cur}': symlink or non-directory"

    # Validate relevant destination file outputs for symlinks, non-regular files, and hardlinks (st_nlink > 1)
    for rel_file in (
        ".claude/settings.json",
        ".agents/hooks/parity-exemptions.json",
        ".agents/hooks/brain-lease-guard.py",
        ".agents/hooks/test_brain_lease_guard.py",
        *APP_BUILD_CLAUDE_AGENT_FILES,
    ):
        dst_f = canonical_target / rel_file
        try:
            st = os.lstat(dst_f)
        except FileNotFoundError:
            continue
        except OSError as exc:
            return None, f"Cannot inspect destination file '{dst_f}': {exc}"
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode) or st.st_nlink > 1:
            return None, f"Unsafe destination file '{dst_f}': symlink, non-regular, or multiply-linked (st_nlink={st.st_nlink})"

    if profile != "app-build":
        # Reject conflicting preexisting Wave 2 files in non-app-build targets without mutating them
        for rel_conflict in (
            ".agents/hooks/brain-lease-guard.py",
            ".agents/hooks/test_brain_lease_guard.py",
            *APP_BUILD_CLAUDE_AGENT_FILES,
        ):
            if os.path.lexists(canonical_target / rel_conflict):
                return None, f"Conflicting existing target file for non-app-build profile '{profile}': '{rel_conflict}'"
        return canonical_target, None

    # Validate complete correlated app-build source set, ancestors, content contract, and exact wiring
    for rel_anc in (".claude", ".claude/agents", ".agents", ".agents/hooks"):
        src_anc = vault_root / rel_anc
        try:
            st = os.lstat(src_anc)
        except OSError as exc:
            return None, f"Missing or unreadable source ancestor '{rel_anc}': {exc}"
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
            return None, f"Unsafe source ancestor '{rel_anc}': symlink or non-directory"

    required_sources = (
        *APP_BUILD_CLAUDE_AGENT_FILES,
        ".claude/settings.json",
        ".agents/hooks/brain-lease-guard.py",
        ".agents/hooks/parity-exemptions.json",
    )
    for rel in required_sources:
        src_file = vault_root / rel
        try:
            st = os.lstat(src_file)
        except FileNotFoundError:
            return None, f"Missing required app-build source: '{rel}'"
        except OSError as exc:
            return None, f"Cannot inspect app-build source '{rel}': {exc}"
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode) or st.st_size == 0:
            return None, f"Unsafe or empty app-build source '{rel}'"

    # Validate approved native agent definitions statically
    for rel, (expected_name, expected_tools) in WAVE2_APPROVED_AGENT_TOOLS.items():
        parsed = _parse_agent_frontmatter((vault_root / rel).read_bytes())
        if parsed is None:
            return None, f"Invalid frontmatter in app-build agent source '{rel}'"
        name, tools, keys = parsed
        if name != expected_name or tuple(tools) != expected_tools or (keys & WAVE2_FORBIDDEN_AGENT_KEYS):
            return None, f"Incompatible app-build agent source '{rel}': name={name!r}, tools={tools!r}"

    # Validate brain-lease-guard.py via AST (zero execution)
    try:
        guard_text = (vault_root / ".agents" / "hooks" / "brain-lease-guard.py").read_text(encoding="utf-8")
        guard_tree = ast.parse(guard_text)
        fn_names = {n.name for n in guard_tree.body if isinstance(n, ast.FunctionDef)}
        if not {"evaluate", "main"}.issubset(fn_names) or not _has_main_entrypoint(guard_tree) or "PreToolUse" not in guard_text:
            return None, "Incompatible source .agents/hooks/brain-lease-guard.py (missing evaluate/main entrypoint)"
    except (OSError, UnicodeDecodeError, SyntaxError, ValueError) as exc:
        return None, f"Invalid source .agents/hooks/brain-lease-guard.py: {exc}"

    # Verify exact unique synchronous dedicated launcher handler in source .claude/settings.json
    try:
        settings_data = json.loads((vault_root / ".claude" / "settings.json").read_text(encoding="utf-8"))
        hooks_map = settings_data.get("hooks", {})
        if not isinstance(hooks_map, dict):
            return None, "Invalid source .claude/settings.json hooks object"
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
            return None, (
                "Source .claude/settings.json must declare exactly one synchronous dedicated command handler "
                f"for brain-lease-guard.py under PreToolUse matcher '{WAVE2_CLAUDE_LEASE_MATCHER}'"
            )
    except (OSError, ValueError) as exc:
        return None, f"Unreadable source .claude/settings.json: {exc}"

    try:
        ex_data = json.loads((vault_root / ".agents" / "hooks" / "parity-exemptions.json").read_text(encoding="utf-8"))
        ex_entry = ex_data.get("hooks", {}).get("brain-lease-guard.py")
        if not (
            isinstance(ex_entry, dict)
            and ex_entry.get("runtimes") == ["claude"]
            and bool(str(ex_entry.get("reason") or "").strip())
        ):
            return None, "Source .agents/hooks/parity-exemptions.json missing valid brain-lease-guard.py exemption"
    except (OSError, ValueError) as exc:
        return None, f"Unreadable source .agents/hooks/parity-exemptions.json: {exc}"

    # Check target collisions (exact and case aliases) before any mkdir/copy
    dst_agents_dir = canonical_target / ".claude" / "agents"
    if os.path.lexists(dst_agents_dir):
        try:
            existing_names = os.listdir(dst_agents_dir)
        except OSError as exc:
            return None, f"Cannot inspect destination '{dst_agents_dir}': {exc}"
        existing_folded = {n.casefold(): n for n in existing_names}
        prior_owned: set[str] = set()
        meta_path = canonical_target / ".agents" / "carik-release.json"
        if meta_path.is_file() and not meta_path.is_symlink():
            try:
                raw_owned = json.loads(meta_path.read_text(encoding="utf-8")).get("upstream_owned_paths", [])
                if isinstance(raw_owned, list):
                    prior_owned = {str(p) for p in raw_owned if isinstance(p, str)}
            except (OSError, ValueError):
                prior_owned = set()
        for rel in APP_BUILD_CLAUDE_AGENT_FILES:
            fname = Path(rel).name
            if fname.casefold() in existing_folded or os.path.lexists(dst_agents_dir / fname):
                colliding = existing_folded.get(fname.casefold(), fname)
                dst_item = dst_agents_dir / colliding
                try:
                    st_dst = os.lstat(dst_item)
                except OSError as exc:
                    return None, f"Cannot inspect destination '{dst_item}': {exc}"
                is_owned_regular = (
                    colliding == fname
                    and rel in prior_owned
                    and not stat.S_ISLNK(st_dst.st_mode)
                    and stat.S_ISREG(st_dst.st_mode)
                    and st_dst.st_nlink == 1
                )
                if not is_owned_regular:
                    return None, f"Destination collision for '{rel}': existing '.claude/agents/{colliding}'"

    return canonical_target, None


def _filter_non_app_build_claude_settings(settings_path: Path) -> None:
    """Remove brain-lease-guard.py matcher group from .claude/settings.json for non-app-build profiles."""
    if not settings_path.is_file():
        return
    data = json.loads(settings_path.read_text(encoding="utf-8"))
    hooks = data.get("hooks")
    if isinstance(hooks, dict) and isinstance(hooks.get("PreToolUse"), list):
        filtered_groups = []
        for group in hooks["PreToolUse"]:
            if not isinstance(group, dict):
                filtered_groups.append(group)
                continue
            group_hooks = group.get("hooks", [])
            if isinstance(group_hooks, list):
                kept_hooks = [
                    h
                    for h in group_hooks
                    if not (isinstance(h, dict) and "brain-lease-guard.py" in str(h.get("command", "")))
                ]
                if not kept_hooks:
                    continue
                new_group = dict(group)
                new_group["hooks"] = kept_hooks
                filtered_groups.append(new_group)
            else:
                filtered_groups.append(group)
        hooks["PreToolUse"] = filtered_groups
    settings_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def _filter_non_app_build_parity_exemptions(exemptions_path: Path) -> None:
    """Remove brain-lease-guard.py exemption for non-app-build profiles."""
    if not exemptions_path.is_file():
        return
    data = json.loads(exemptions_path.read_text(encoding="utf-8"))
    hooks = data.get("hooks")
    if isinstance(hooks, dict) and "brain-lease-guard.py" in hooks:
        del hooks["brain-lease-guard.py"]
        exemptions_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def validate_target(
    target_path: Path,
    vault_root: Path,
    allow_existing: bool = False,
) -> tuple[bool, str | None]:
    """Validate that target directory is valid and non-recursive."""
    try:
        resolved_target = target_path.resolve()
        resolved_vault = vault_root.resolve()
    except (OSError, RuntimeError) as e:
        return False, f"Failed to resolve path '{target_path}': {e}"

    if resolved_target == resolved_vault:
        return False, f"Target rejects self-recursion: target cannot be vault root '{resolved_target}'"

    if resolved_vault.is_relative_to(resolved_target):
        return False, f"Target rejects ancestor recursion: target '{resolved_target}' is ancestor of vault"

    if resolved_target.is_relative_to(resolved_vault):
        return False, f"Target rejects subdirectory recursion: target '{resolved_target}' is inside vault"

    if resolved_target.is_dir() and not allow_existing:
        # Directory exists: ensure it is empty
        items = list(resolved_target.iterdir())
        if items:
            return False, f"Target directory is not empty: contains {len(items)} item(s)"

    return True, None


def archive_target_error(target_dir: Path) -> str | None:
    """An archive must capture a fresh vault only, so --archive-zip needs an absent or empty target."""
    if target_dir.exists() and (not target_dir.is_dir() or any(target_dir.iterdir())):
        return f"--archive-zip requires an empty target; '{target_dir}' is not empty"
    return None


def render_template(content: str, project_name: str, today: str) -> str:
    """Render template placeholders {{PROJECT_NAME}} and {{DATE}}."""
    return content.replace("{{PROJECT_NAME}}", project_name).replace("{{DATE}}", today)


def zip_directory(source_dir: Path, zip_path: Path) -> None:
    """Package a directory recursively into a zip archive."""
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for root, _, files in os.walk(source_dir):
            for file in files:
                p = Path(root) / file
                arcname = p.relative_to(source_dir)
                zf.write(p, arcname)


def load_profile(
    vault_root: Path,
    profile_name: str,
) -> tuple[dict[str, Any] | None, Path | None, str | None]:
    """Load profile configuration from profiles/<profile_name>/profile.json."""
    profile_dir = vault_root / "profiles" / profile_name
    profile_json = profile_dir / "profile.json"
    if profile_json.is_file():
        try:
            data = json.loads(profile_json.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            return None, None, f"Invalid profile.json for '{profile_name}': {e}"
        if data.get("name") != profile_name:
            return None, None, f"Profile name mismatch: expected '{profile_name}', got '{data.get('name')}'"
        pipeline = data.get("pipeline")
        if not isinstance(pipeline, list) or not pipeline or not all(isinstance(s, str) and s for s in pipeline):
            return None, None, f"Profile '{profile_name}' must declare a non-empty 'pipeline' list"
        entry_stage = data.get("entry_stage")
        if entry_stage not in pipeline:
            return None, None, f"Profile '{profile_name}' entry_stage '{entry_stage}' is not in pipeline"
        return data, profile_dir, None

    return None, None, f"Unknown profile '{profile_name}': missing {profile_json}"


def _seed_resource_if_missing(
    res_src: Path,
    target_dir: Path,
    res_dst_rel: str,
    project_name: str,
    today_str: str,
) -> str | None:
    """Render and exclusively create a seed-only resource, preserving any existing regular file byte-for-byte."""
    rel_path = Path(res_dst_rel)
    if rel_path.is_absolute() or not rel_path.parts or any(p in ("", ".", "..") for p in rel_path.parts):
        return f"Unsafe resource_files target path: '{res_dst_rel}'"

    cur = target_dir
    for comp in rel_path.parts[:-1]:
        cur = cur / comp
        try:
            st = os.lstat(cur)
        except FileNotFoundError:
            cur.mkdir()
            continue
        except OSError as exc:
            return f"Cannot inspect seed target ancestor '{cur}': {exc}"
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
            return f"Unsafe seed target ancestor '{cur}': symlink or non-directory"

    dst = cur / rel_path.parts[-1]
    try:
        st = os.lstat(dst)
    except FileNotFoundError:
        st = None
    except OSError as exc:
        return f"Cannot inspect seed target '{dst}': {exc}"

    if st is not None:
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
            return f"Unsafe seed target '{dst}': symlink or non-regular file"
        return None

    rendered = render_template(res_src.read_text(encoding="utf-8"), project_name, today_str)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(dst, flags, 0o644)
    except FileExistsError:
        try:
            st2 = os.lstat(dst)
        except OSError as exc:
            return f"Cannot inspect raced seed target '{dst}': {exc}"
        if stat.S_ISLNK(st2.st_mode) or not stat.S_ISREG(st2.st_mode):
            return f"Unsafe seed target '{dst}': symlink or non-regular file"
        return None
    except OSError as exc:
        return f"Failed to create seed target '{dst}': {exc}"

    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(rendered)
    return None


def _resolve_template_file(
    rel_path: str,
    profile_dir: Path | None,
    clean_templates_dir: Path,
) -> Path | None:
    """Locate a template file in profile_dir/templates, profile_dir, or templates/clean."""
    candidates: list[Path] = []
    if profile_dir is not None:
        candidates.append(profile_dir / "templates" / rel_path)
        candidates.append(profile_dir / rel_path)
    candidates.append(clean_templates_dir / rel_path)
    for c in candidates:
        if c.is_file():
            return c
    return None


def profile_skills(root: Path, profile: str) -> tuple[dict, dict]:
    source = root / '.agents/skills/manifest.json'
    manifest = filter_profile_skills(json.loads(source.read_bytes()), profile)
    if any(not re.fullmatch('[a-z0-9]+(?:-[a-z0-9]+)*', slug) for slug in manifest['harness_owned']):
        raise ValueError('Invalid profile skill name')
    if profile != 'app-build':
        return manifest, {}
    vendor = root / 'profiles/app-build/vendor'
    if vendor.is_symlink() or any(p.is_symlink() for p in vendor.rglob('*')):
        raise ValueError('Symlink in vendor source')
    records = json.loads((vendor / 'manifest.json').read_bytes())
    skills = records['skills']
    if skills.keys() & manifest['harness_owned'].keys():
        raise ValueError('Vendor skill collides with Carik skill')
    digests = {}
    for name, rule in skills.items():
        if not re.fullmatch('[a-z0-9]+(?:-[a-z0-9]+)*', name):
            raise ValueError(f'Invalid vendor skill: {name}')
        folder = vendor / 'skills' / name
        digest = implementation_digest(folder)
        if not (folder / 'SKILL.md').is_file() or digest != rule['post_filter_sha256']:
            raise ValueError(f'Vendor digest mismatch: {name}')
        digests[name] = digest
    manifest['harness_owned'].update(skills)
    manifest['retired'] = sorted(set(manifest.get('retired', [])) | set(records.get('retired', [])))
    if set(manifest['retired']) & manifest['harness_owned'].keys():
        raise ValueError('Retired skill is still active')
    return manifest, digests


LEGACY_PRE_0_9_10_UPSTREAM_OWNED_PATHS = (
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
    *APP_BUILD_CLAUDE_AGENT_FILES,
    ".agents/agent-sources/",
    ".agents/licenses/",
    ".codex/hooks.json",
    "profiles/",
    "scripts/",
)
LEGACY_PRE_0_9_10_PROTECTED_USER_PATHS = (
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
    ".agents/Incidents.md",
    ".agents/archive/",
    ".agents/previews/",
    ".agents/sessions/",
    ".agents/incidents/",
    ".agents/hooks/checks/",
    ".agents/approvals/",
    ".obsidian/",
    ".agents/Debt.md",
)


def _app_build_policy_lists() -> tuple[list[str], list[str], tuple[str, ...]]:
    upstream = [
        *LEGACY_PRE_0_9_10_UPSTREAM_OWNED_PATHS,
        ".agents/ontology/README.md",
        ".agents/ontology/system/",
    ]
    protected = [
        *LEGACY_PRE_0_9_10_PROTECTED_USER_PATHS,
        ".agents/ontology/workspace/",
        ".agents/ontology/private/",
        ".agents/harness/",
        ".agents/index/",
        ".agents/agent-identity.md",
    ]
    return upstream, protected, APP_BUILD_CHILD_RUNTIME_SCRIPTS


_ONT_RECORD_KEYS = ("entities", "links", "assessments", "metrics")
_ONT_SYS_FORBIDDEN_PREFIXES = (
    ".agents/harness/",
    "work/verification/",
    "docs/design/",
    ".agents/ontology/private/",
    ".agents/ontology/workspace/",
    ".agents/skills/subagents-management/references/",
)
_ONT_SYS_FORBIDDEN_EXACT = frozenset({
    "PERSONA-PEMILIK.md",
    ".agents/agent-identity.md",
    ".agents/ontology/private",
    ".agents/ontology/workspace",
    ".agents/Debt.md",
})
_ONT_WS_FORBIDDEN_PREFIXES = (".agents/ontology/private/",)
_ONT_WS_FORBIDDEN_EXACT = frozenset({"PERSONA-PEMILIK.md", ".agents/ontology/private"})
_ONT_PRIVATE_FORBIDDEN_PREFIXES_FOLDED = (".agents/ontology/private/",)
_ONT_PRIVATE_FORBIDDEN_EXACT_FOLDED = frozenset({"persona-pemilik.md", ".agents/ontology/private"})
_ONT_AMBIGUOUS_WORDS = frozenset({"yes", "no", "on", "off", "y", "n"})
_ONT_CASE_BOOL_NULL = frozenset({"true", "false", "null"})
_ONT_INT_RE = re.compile(r"^(?:0|-?[1-9][0-9]*)$")
_ONT_FLOAT_RE = re.compile(
    r"^(?:[+-]?(?:\d+\.\d*|\.\d+)(?:[eE][+-]?\d+)?|[+-]?\d+[eE][+-]?\d+|[+-]?\.(?:inf|nan))$",
    re.IGNORECASE,
)
_ONT_SEXA_RE = re.compile(r"^[+-]?\d+(?::\d+)+(?:\.\d+)?$")
_ONT_UNDER_RE = re.compile(r"^[+-]?\d[\d_]*_\d[\d_]*$")
_ONT_BASE_RE = re.compile(r"^[+-]?(?:0[xXoObB][0-9a-fA-F_]+|0[0-9_]+)$")
_ONT_DATE_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}(?:[Tt ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:[Zz]|[+-]\d{2}:?\d{2})?)?$"
)
_ONT_ATX_RE = re.compile(r"^(#{1,6})\s+(.*?)(?:\s+#+\s*)?$")
_ONT_FENCE_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
_ONT_CLASS5_LEDGER_RE = re.compile(
    r"^\.agents/sessions/runs/[A-Za-z0-9._-]+/monitor/(?:rec-ledger|ledger)\.jsonl$"
)
_ONT_REC_SYMBOL_RE = re.compile(r"^REC-[0-9]+$")
_ONT_MINUTES_DECISION_RE = re.compile(r"(?i)\b(decision|decisions|keputusan)\b")
_ONT_OWNER_SOURCE_RE = re.compile(
    r"(?im)^source\s*:\s*.*\b(owner|pemilik|notulen|decision|keputusan|approval|persetujuan|meeting-minutes)\b"
)


class OntologyYamlError(ValueError):
    pass


@dataclass(frozen=True)
class Anchor:
    path: str
    heading: str | None = None
    heading_path: tuple[str, ...] = ()
    block_id: str | None = None
    symbol: str | None = None
    symbol_path: tuple[str, ...] = ()
    doc_root: bool = False
    line_hint: int | None = None


def _ont_strip_comment(text: str) -> str:
    in_s = False
    in_d = False
    esc = False
    for idx, ch in enumerate(text):
        if in_d:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_d = False
        elif in_s:
            if ch == "'":
                in_s = False
        else:
            if ch == '"':
                in_d = True
            elif ch == "'":
                in_s = True
            elif ch == "#" and (idx == 0 or text[idx - 1] in (" ", "\t")):
                return text[:idx].rstrip()
    return text.rstrip()


def _ont_looks_like_kv(text: str) -> bool:
    in_s = False
    in_d = False
    esc = False
    for idx, ch in enumerate(text):
        if in_d:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_d = False
        elif in_s:
            if ch == "'":
                in_s = False
        else:
            if ch == '"':
                in_d = True
            elif ch == "'":
                in_s = True
            elif ch == ":" and (idx + 1 == len(text) or text[idx + 1] == " "):
                return idx > 0
    return False


def _ont_split_kv(line: str, lineno: int) -> tuple[str, str]:
    in_s = False
    in_d = False
    esc = False
    for idx, ch in enumerate(line):
        if in_d:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_d = False
        elif in_s:
            if ch == "'":
                in_s = False
        else:
            if ch == '"':
                in_d = True
            elif ch == "'":
                in_s = True
            elif ch == ":" and (idx + 1 == len(line) or line[idx + 1] == " "):
                key_raw = line[:idx].strip()
                val_raw = line[idx + 1 :].strip()
                if not key_raw:
                    raise OntologyYamlError(f"Line {lineno}: empty mapping key")
                key_val = _ont_parse_scalar(key_raw, lineno)
                if not isinstance(key_val, str):
                    raise OntologyYamlError(f"Line {lineno}: mapping key must be string")
                if key_val == "<<":
                    raise OntologyYamlError(f"Line {lineno}: YAML merge key '<<' is forbidden")
                return key_val, val_raw
    raise OntologyYamlError(f"Line {lineno}: expected 'key: value' mapping entry")


def _ont_parse_double_quoted(raw: str, lineno: int) -> str:
    if len(raw) < 2 or not raw.endswith('"'):
        raise OntologyYamlError(f"Line {lineno}: unclosed double-quoted string")
    try:
        decoded = json.loads(raw)
    except ValueError as exc:
        raise OntologyYamlError(f"Line {lineno}: invalid double-quoted string: {exc}") from exc
    if not isinstance(decoded, str):
        raise OntologyYamlError(f"Line {lineno}: expected string")
    return decoded


def _ont_parse_single_quoted(raw: str, lineno: int) -> str:
    if len(raw) < 2 or not raw.endswith("'"):
        raise OntologyYamlError(f"Line {lineno}: unclosed single-quoted string")
    inner = raw[1:-1]
    out: list[str] = []
    idx = 0
    while idx < len(inner):
        if inner[idx] == "'":
            if idx + 1 < len(inner) and inner[idx + 1] == "'":
                out.append("'")
                idx += 2
                continue
            raise OntologyYamlError(f"Line {lineno}: unescaped single quote inside single-quoted string")
        out.append(inner[idx])
        idx += 1
    return "".join(out)


def _ont_split_inline_sequence(inner: str, lineno: int) -> list[str]:
    items: list[str] = []
    buf: list[str] = []
    in_s = False
    in_d = False
    esc = False
    for ch in inner:
        if in_d:
            buf.append(ch)
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_d = False
        elif in_s:
            buf.append(ch)
            if ch == "'":
                in_s = False
        else:
            if ch == '"':
                in_d = True
                buf.append(ch)
            elif ch == "'":
                in_s = True
                buf.append(ch)
            elif ch == ",":
                token = "".join(buf).strip()
                if not token:
                    raise OntologyYamlError(f"Line {lineno}: empty inline sequence item")
                items.append(token)
                buf = []
            else:
                buf.append(ch)
    if in_s or in_d:
        raise OntologyYamlError(f"Line {lineno}: unclosed quote in inline sequence")
    tail = "".join(buf).strip()
    if tail:
        items.append(tail)
    return items


def _ont_parse_scalar(raw: str, lineno: int) -> Any:
    if not raw:
        raise OntologyYamlError(f"Line {lineno}: empty scalar")
    if raw[0] == '"':
        return _ont_parse_double_quoted(raw, lineno)
    if raw[0] == "'":
        return _ont_parse_single_quoted(raw, lineno)
    if raw == "[]":
        return []
    if raw == "{}":
        return {}
    if raw.startswith("[") and raw.endswith("]"):
        inner = raw[1:-1].strip()
        if not inner:
            return []
        return [_ont_parse_scalar(tok, lineno) for tok in _ont_split_inline_sequence(inner, lineno)]
    if raw.startswith("[") or raw.startswith("{"):
        raise OntologyYamlError(f"Line {lineno}: unsupported inline collection '{raw}'")
    if raw[0] in ("&", "*", "!", "%", "@", "`", "|", ">"):
        raise OntologyYamlError(f"Line {lineno}: forbidden YAML construct '{raw}'")
    if raw == "~":
        raise OntologyYamlError(f"Line {lineno}: unquoted YAML 1.1 tilde null '~' is forbidden")
    if raw == "true":
        return True
    if raw == "false":
        return False
    if raw == "null":
        return None
    low = raw.lower()
    if low in _ONT_AMBIGUOUS_WORDS or low in _ONT_CASE_BOOL_NULL:
        raise OntologyYamlError(
            f"Line {lineno}: unquoted YAML 1.1 ambiguous scalar '{raw}'; wrap in double quotes"
        )
    if (
        _ONT_UNDER_RE.match(raw)
        or _ONT_BASE_RE.match(raw)
        or _ONT_FLOAT_RE.match(raw)
        or _ONT_SEXA_RE.match(raw)
        or _ONT_DATE_RE.match(raw)
    ):
        raise OntologyYamlError(
            f"Line {lineno}: unquoted YAML 1.1 ambiguous scalar '{raw}'; wrap in double quotes"
        )
    if _ONT_INT_RE.match(raw):
        return int(raw)
    if '"' in raw or "'" in raw:
        if raw.count('"') % 2 == 1 or raw.count("'") % 2 == 1:
            raise OntologyYamlError(f"Line {lineno}: unbalanced quote in scalar '{raw}'")
    return raw


def parse_ontology_yaml(text: str) -> dict[str, Any]:
    tokens: list[tuple[int, int, str]] = []
    for lineno, raw_line in enumerate(text.splitlines(), start=1):
        stripped = raw_line.lstrip(" ")
        if "\t" in raw_line[: len(raw_line) - len(stripped)] or raw_line.startswith("\t"):
            raise OntologyYamlError(f"Line {lineno}: tab indentation is forbidden")
        indent = len(raw_line) - len(stripped)
        content = _ont_strip_comment(stripped)
        if not content:
            continue
        if content in ("---", "..."):
            raise OntologyYamlError(f"Line {lineno}: multi-document marker '{content}' is forbidden")
        tokens.append((lineno, indent, content))
    if not tokens:
        raise OntologyYamlError("Empty YAML document")

    def parse_block(idx: int, min_indent: int) -> tuple[Any, int]:
        lineno, indent, content = tokens[idx]
        if indent < min_indent:
            raise OntologyYamlError(f"Line {lineno}: unexpected indentation")
        if content == "-" or content.startswith("- "):
            return parse_seq(idx, indent)
        return parse_map(idx, indent)

    def parse_seq(idx: int, seq_indent: int) -> tuple[list[Any], int]:
        out: list[Any] = []
        while idx < len(tokens):
            lineno, indent, content = tokens[idx]
            if indent < seq_indent:
                break
            if indent > seq_indent:
                raise OntologyYamlError(f"Line {lineno}: unexpected indentation in sequence")
            if not (content == "-" or content.startswith("- ")):
                break
            after = content[1:].lstrip(" ") if len(content) > 1 else ""
            item_indent = seq_indent + 2
            idx += 1
            if not after:
                if idx >= len(tokens) or tokens[idx][1] <= seq_indent:
                    raise OntologyYamlError(f"Line {lineno}: empty sequence item")
                item, idx = parse_block(idx, seq_indent + 1)
                out.append(item)
                continue
            if _ont_looks_like_kv(after):
                k, vr = _ont_split_kv(after, lineno)
                entry: dict[str, Any] = {}
                if vr:
                    entry[k] = _ont_parse_scalar(vr, lineno)
                else:
                    if idx < len(tokens) and tokens[idx][1] > item_indent:
                        entry[k], idx = parse_block(idx, item_indent + 1)
                    elif idx < len(tokens) and tokens[idx][1] == item_indent and (
                        tokens[idx][2] == "-" or tokens[idx][2].startswith("- ")
                    ):
                        entry[k], idx = parse_seq(idx, item_indent)
                    else:
                        raise OntologyYamlError(f"Line {lineno}: missing value for key '{k}'")
                while idx < len(tokens) and tokens[idx][1] >= item_indent:
                    if tokens[idx][1] > item_indent:
                        raise OntologyYamlError(f"Line {tokens[idx][0]}: unexpected indentation in sequence mapping")
                    if tokens[idx][2] == "-" or tokens[idx][2].startswith("- "):
                        break
                    k2, v2, idx = parse_entry(idx, item_indent)
                    if k2 in entry:
                        raise OntologyYamlError(f"Line {tokens[idx - 1][0]}: duplicate mapping key '{k2}'")
                    entry[k2] = v2
                out.append(entry)
            else:
                out.append(_ont_parse_scalar(after, lineno))
        return out, idx

    def parse_entry(idx: int, map_indent: int) -> tuple[str, Any, int]:
        lineno, _, content = tokens[idx]
        k, vr = _ont_split_kv(content, lineno)
        idx += 1
        if vr:
            return k, _ont_parse_scalar(vr, lineno), idx
        if idx < len(tokens) and tokens[idx][1] > map_indent:
            v, idx = parse_block(idx, map_indent + 1)
            return k, v, idx
        if idx < len(tokens) and tokens[idx][1] == map_indent and (
            tokens[idx][2] == "-" or tokens[idx][2].startswith("- ")
        ):
            v, idx = parse_seq(idx, map_indent)
            return k, v, idx
        raise OntologyYamlError(f"Line {lineno}: missing value for key '{k}'")

    def parse_map(idx: int, map_indent: int) -> tuple[dict[str, Any], int]:
        mapping: dict[str, Any] = {}
        while idx < len(tokens):
            lineno, indent, content = tokens[idx]
            if indent < map_indent:
                break
            if indent > map_indent:
                raise OntologyYamlError(f"Line {lineno}: unexpected indentation in mapping")
            if content == "-" or content.startswith("- "):
                raise OntologyYamlError(f"Line {lineno}: unexpected sequence item inside mapping")
            k, v, idx = parse_entry(idx, map_indent)
            if k in mapping:
                raise OntologyYamlError(f"Line {lineno}: duplicate mapping key '{k}'")
            mapping[k] = v
        return mapping, idx

    doc, next_idx = parse_block(0, 0)
    if next_idx != len(tokens):
        raise OntologyYamlError(f"Line {tokens[next_idx][0]}: trailing YAML content")
    if not isinstance(doc, dict):
        raise OntologyYamlError("Top-level ontology YAML must be a mapping")
    return doc


def _ont_format_scalar(val: Any) -> str:
    if val is None:
        return "null"
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, int):
        return str(val)
    if isinstance(val, str):
        low = val.lower()
        needs_q = (
            not val
            or val != val.strip()
            or val == "~"
            or low in _ONT_AMBIGUOUS_WORDS
            or low in _ONT_CASE_BOOL_NULL
            or low in ("unknown", "proposed", "approved", "disputed", "superseded", "retired")
            or bool(
                _ONT_INT_RE.match(val)
                or _ONT_FLOAT_RE.match(val)
                or _ONT_SEXA_RE.match(val)
                or _ONT_UNDER_RE.match(val)
                or _ONT_BASE_RE.match(val)
                or _ONT_DATE_RE.match(val)
            )
            or val[0] in ("&", "*", "!", "%", "@", "`", "|", ">", "-", "?", "[", "{", "]", "}", ",", "#", "'", '"')
            or any(ch in val for ch in ("\n", "\r", "\t", '"', "'"))
            or ": " in val
            or " #" in val
            or val.endswith(":")
        )
        return json.dumps(val, ensure_ascii=False) if needs_q else val
    raise OntologyYamlError(f"Unsupported scalar type: {type(val).__name__}")


def dump_ontology_yaml(data: dict[str, Any]) -> str:
    lines: list[str] = []

    def emit(obj: Any, indent: int) -> None:
        pad = " " * indent
        if isinstance(obj, dict):
            if not obj:
                lines.append(f"{pad}{{}}")
                return
            for k, v in obj.items():
                ks = _ont_format_scalar(str(k))
                if isinstance(v, dict):
                    lines.append(f"{pad}{ks}: {{}}" if not v else f"{pad}{ks}:")
                    if v:
                        emit(v, indent + 2)
                elif isinstance(v, list):
                    lines.append(f"{pad}{ks}: []" if not v else f"{pad}{ks}:")
                    if v:
                        emit(v, indent + 2)
                else:
                    lines.append(f"{pad}{ks}: {_ont_format_scalar(v)}")
        elif isinstance(obj, list):
            for item in obj:
                if isinstance(item, dict) and item:
                    first = True
                    for k, v in item.items():
                        ks = _ont_format_scalar(str(k))
                        pref = f"{pad}- " if first else f"{pad}  "
                        first = False
                        if isinstance(v, dict):
                            lines.append(f"{pref}{ks}: {{}}" if not v else f"{pref}{ks}:")
                            if v:
                                emit(v, indent + 4)
                        elif isinstance(v, list):
                            lines.append(f"{pref}{ks}: []" if not v else f"{pref}{ks}:")
                            if v:
                                emit(v, indent + 4)
                        else:
                            lines.append(f"{pref}{ks}: {_ont_format_scalar(v)}")
                elif isinstance(item, (dict, list)):
                    lines.append(f"{pad}- {'{}' if isinstance(item, dict) else '[]'}")
                else:
                    lines.append(f"{pad}- {_ont_format_scalar(item)}")

    emit(data, 0)
    return "\n".join(lines) + "\n"


def anchor_from_dict(raw: Any) -> Anchor | None:
    if not isinstance(raw, dict):
        return None
    path = raw.get("path")
    if not isinstance(path, str):
        return None
    hp_raw = raw.get("heading_path") or []
    sp_raw = raw.get("symbol_path") or []
    heading_path = tuple(str(x) for x in hp_raw) if isinstance(hp_raw, list) else ()
    symbol_path = tuple(str(x) for x in sp_raw) if isinstance(sp_raw, list) else ()
    lh = raw.get("line_hint")
    line_hint = lh if isinstance(lh, int) and not isinstance(lh, bool) else None
    return Anchor(
        path=path,
        heading=raw.get("heading") if isinstance(raw.get("heading"), str) else None,
        heading_path=heading_path,
        block_id=raw.get("block_id") if isinstance(raw.get("block_id"), str) else None,
        symbol=raw.get("symbol") if isinstance(raw.get("symbol"), str) else None,
        symbol_path=symbol_path,
        doc_root=raw.get("doc_root") is True,
        line_hint=line_hint,
    )


def _ont_resolve_safe_path(vault_root: Path, rel_path: str) -> Path | None:
    if not rel_path or "\x00" in rel_path or "\\" in rel_path or rel_path.startswith("/"):
        return None
    parts = rel_path.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return None
    root_resolved = vault_root.resolve()
    cur = vault_root
    for part in parts:
        cur = cur / part
        if cur.is_symlink():
            try:
                res = cur.resolve(strict=True)
            except OSError:
                return None
            if not res.is_relative_to(root_resolved):
                return None
    try:
        final = cur.resolve(strict=True)
    except OSError:
        return None
    if not final.is_relative_to(root_resolved) or not final.is_file():
        return None
    return final


def _ont_resolve_markdown_heading_span(
    text: str, heading: str, heading_path: tuple[str, ...]
) -> tuple[str, int | None, int | None]:
    lines = text.splitlines()
    fence_char: str | None = None
    fence_len = 0
    stack: list[tuple[int, str]] = []
    headings: list[tuple[int, int, str, tuple[str, ...]]] = []
    for lineno, line in enumerate(lines, start=1):
        fm = _ONT_FENCE_RE.match(line)
        if fm:
            marker = fm.group(1)
            if fence_char is None:
                fence_char, fence_len = marker[0], len(marker)
            elif marker[0] == fence_char and len(marker) >= fence_len and line.strip() == marker:
                fence_char, fence_len = None, 0
            continue
        if fence_char is not None:
            continue
        hm = _ONT_ATX_RE.match(line)
        if not hm:
            continue
        level = len(hm.group(1))
        title = hm.group(2).strip()
        while stack and stack[-1][0] >= level:
            stack.pop()
        ancestors = tuple(t for _, t in stack)
        headings.append((lineno, level, title, ancestors))
        stack.append((level, title))

    match_indices: list[int] = []
    for idx, (_, _, title, ancestors) in enumerate(headings):
        if title == heading:
            if not heading_path or (
                len(ancestors) >= len(heading_path)
                and ancestors[-len(heading_path) :] == heading_path
            ):
                match_indices.append(idx)
    if len(match_indices) > 1:
        return ("ambiguous", None, None)
    if not match_indices:
        return ("missing", None, None)
    idx = match_indices[0]
    start_line, level, _, _ = headings[idx]
    end_line = len(lines)
    for next_line, next_level, _, _ in headings[idx + 1 :]:
        if next_level <= level:
            end_line = next_line - 1
            break
    return ("resolved", start_line, max(start_line, end_line))


def _ont_resolve_markdown_heading(
    text: str, heading: str, heading_path: tuple[str, ...]
) -> tuple[str, int | None]:
    status, start_line, _ = _ont_resolve_markdown_heading_span(text, heading, heading_path)
    return (status, start_line)


def _ont_resolve_markdown_block_id(text: str, block_id: str) -> tuple[str, int | None]:
    token = block_id if block_id.startswith("^") else f"^{block_id}"
    pattern = re.compile(rf"(?:^|\s){re.escape(token)}\s*$")
    fence_char: str | None = None
    fence_len = 0
    matches: list[int] = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        fm = _ONT_FENCE_RE.match(line)
        if fm:
            marker = fm.group(1)
            if fence_char is None:
                fence_char, fence_len = marker[0], len(marker)
            elif marker[0] == fence_char and len(marker) >= fence_len and line.strip() == marker:
                fence_char, fence_len = None, 0
            continue
        if fence_char is not None:
            continue
        if pattern.search(line):
            matches.append(lineno)
    if len(matches) == 1:
        return ("resolved", matches[0])
    return ("ambiguous", None) if len(matches) > 1 else ("missing", None)


def _ont_count_dotted_paths(obj: Any, segments: tuple[str, ...]) -> int:
    if not segments:
        return 1
    if not isinstance(obj, dict):
        return 0
    total = 0
    for split_len in range(1, len(segments) + 1):
        candidate = ".".join(segments[:split_len])
        if candidate in obj:
            total += _ont_count_dotted_paths(obj[candidate], segments[split_len:])
    return total


def _ont_walk_exact_path(obj: Any, segments: tuple[str, ...]) -> bool:
    cur = obj
    for seg in segments:
        if not isinstance(cur, dict) or seg not in cur:
            return False
        cur = cur[seg]
    return True


def _ont_collect_py_top_level_defs(stmts: list[ast.stmt], target_name: str, lines: list[int]) -> None:
    for node in stmts:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if node.name == target_name:
                lines.append(node.lineno)
        elif isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name) and tgt.id == target_name:
                    lines.append(node.lineno)
        elif isinstance(node, ast.AnnAssign):
            if isinstance(node.target, ast.Name) and node.target.id == target_name:
                lines.append(node.lineno)
        elif isinstance(node, ast.If):
            _ont_collect_py_top_level_defs(node.body, target_name, lines)
            _ont_collect_py_top_level_defs(node.orelse, target_name, lines)
        elif isinstance(node, ast.Try):
            _ont_collect_py_top_level_defs(node.body, target_name, lines)
            for handler in node.handlers:
                _ont_collect_py_top_level_defs(handler.body, target_name, lines)
            _ont_collect_py_top_level_defs(node.orelse, target_name, lines)
            _ont_collect_py_top_level_defs(node.finalbody, target_name, lines)
        elif isinstance(node, (ast.With, ast.For, ast.While)):
            _ont_collect_py_top_level_defs(node.body, target_name, lines)
            if hasattr(node, "orelse"):
                _ont_collect_py_top_level_defs(node.orelse, target_name, lines)


def resolve_anchor_span(
    vault_root: Path,
    anchor: Anchor,
    *,
    file_override: Path | None = None,
) -> tuple[str, int | None, int | None]:
    if not anchor.path or "\x00" in anchor.path or "\\" in anchor.path or anchor.path.startswith("/"):
        return ("invalid_path", None, None)
    if any(p in ("", ".", "..") for p in anchor.path.split("/")):
        return ("invalid_path", None, None)
    if not any((anchor.heading, anchor.block_id, anchor.symbol, anchor.symbol_path, anchor.doc_root)):
        return ("missing_locator", None, None)

    root_resolved = vault_root.resolve()
    if file_override is not None:
        if not file_override.exists():
            return ("missing", None, None)
        try:
            resolved = file_override.resolve(strict=True)
        except OSError:
            return ("invalid_path", None, None)
        if not resolved.is_relative_to(root_resolved) or not resolved.is_file():
            return ("invalid_path", None, None)
    else:
        target = vault_root / anchor.path
        cur = vault_root
        for part in anchor.path.split("/"):
            cur = cur / part
            if cur.is_symlink():
                try:
                    res = cur.resolve(strict=True)
                except OSError:
                    return ("invalid_path", None, None)
                if not res.is_relative_to(root_resolved):
                    return ("invalid_path", None, None)
        if not target.exists():
            return ("missing", None, None)
        try:
            resolved = target.resolve(strict=True)
        except OSError:
            return ("invalid_path", None, None)
        if not resolved.is_relative_to(root_resolved) or not resolved.is_file():
            return ("invalid_path", None, None)

    if anchor.heading:
        return _ont_resolve_markdown_heading_span(resolved.read_text(encoding="utf-8"), anchor.heading, anchor.heading_path)
    if anchor.block_id:
        st, line = _ont_resolve_markdown_block_id(resolved.read_text(encoding="utf-8"), anchor.block_id)
        return (st, line, line)
    if anchor.symbol_path or anchor.symbol:
        suffix = resolved.suffix.lower()
        text = resolved.read_text(encoding="utf-8")
        if suffix == ".json":
            try:
                doc = json.loads(text)
            except ValueError:
                return ("missing", None, None)
            if anchor.symbol_path:
                return ("resolved", None, None) if _ont_walk_exact_path(doc, anchor.symbol_path) else ("missing", None, None)
            count = _ont_count_dotted_paths(doc, tuple(anchor.symbol.split(".")))
            if count == 1:
                return ("resolved", None, None)
            return ("ambiguous", None, None) if count > 1 else ("missing", None, None)
        if suffix == ".jsonl":
            target_sym = anchor.symbol if anchor.symbol else ".".join(anchor.symbol_path)
            first_line: int | None = None
            for lineno, line in enumerate(text.splitlines(), start=1):
                stripped = line.strip()
                if not stripped:
                    continue
                try:
                    row = json.loads(stripped)
                except ValueError:
                    return ("missing", None, None)
                if isinstance(row, dict) and (
                    row.get("decision_key") == target_sym
                    or row.get("id") == target_sym
                    or row.get("rec_id") == target_sym
                ):
                    if first_line is None:
                        first_line = lineno
            return ("resolved", first_line, first_line) if first_line is not None else ("missing", None, None)
        if suffix in (".yaml", ".yml"):
            try:
                doc = parse_ontology_yaml(text)
            except OntologyYamlError:
                return ("missing", None, None)
            if anchor.symbol_path:
                return ("resolved", None, None) if _ont_walk_exact_path(doc, anchor.symbol_path) else ("missing", None, None)
            count = _ont_count_dotted_paths(doc, tuple(anchor.symbol.split(".")))
            if count == 1:
                return ("resolved", None, None)
            return ("ambiguous", None, None) if count > 1 else ("missing", None, None)
        if suffix == ".py":
            try:
                tree = ast.parse(text)
            except SyntaxError:
                return ("missing", None, None)
            target_name = anchor.symbol if anchor.symbol else ".".join(anchor.symbol_path)
            lines: list[int] = []
            _ont_collect_py_top_level_defs(tree.body, target_name, lines)
            if len(lines) == 1:
                return ("resolved", lines[0], lines[0])
            return ("ambiguous", None, None) if len(lines) > 1 else ("missing", None, None)
        return ("missing", None, None)
    if anchor.doc_root:
        return ("resolved", 1, 1)
    return ("missing_locator", None, None)


def resolve_anchor(vault_root: Path, anchor: Anchor) -> tuple[str, int | None]:
    status, start_line, _ = resolve_anchor_span(vault_root, anchor)
    return (status, start_line)


def check_anchor_containment(record_scope: str, anchor_path: str, *, mode: str) -> str | None:
    if not anchor_path or "\x00" in anchor_path or "\\" in anchor_path or anchor_path.startswith("/"):
        return f"invalid vault-relative path '{anchor_path}'"
    if any(p in ("", ".", "..") for p in anchor_path.split("/")):
        return f"path traversal forbidden in '{anchor_path}'"
    if record_scope == "owner":
        return None
    folded = anchor_path.casefold()
    is_private = (
        folded in _ONT_PRIVATE_FORBIDDEN_EXACT_FOLDED
        or folded.startswith(_ONT_PRIVATE_FORBIDDEN_PREFIXES_FOLDED)
    )
    if record_scope == "ws":
        if is_private or anchor_path in _ONT_WS_FORBIDDEN_EXACT or anchor_path.startswith(_ONT_WS_FORBIDDEN_PREFIXES):
            return f"ws record cannot anchor to private path '{anchor_path}'"
        return None
    if record_scope == "sys":
        if is_private or anchor_path in _ONT_SYS_FORBIDDEN_EXACT or anchor_path.startswith(_ONT_SYS_FORBIDDEN_PREFIXES):
            return f"sys record cannot anchor to non-system/gitignored path '{anchor_path}'"
        return None
    return f"unknown record scope '{record_scope}'"


def is_eligible_approval_anchor(
    record: dict[str, Any],
    anchor: Anchor,
    vault_root: Path,
    *,
    mode: str,
) -> bool:
    rec_id = str(record.get("id", ""))
    rec_scope = rec_id.split(":", 1)[0] if ":" in rec_id else ""
    path = anchor.path

    if path.startswith("docs/design/") and path.endswith(".md"):
        return mode == "factory" and anchor.heading == "Update History"
    if path.startswith("notes/meeting-minutes/") and path.endswith(".md"):
        return bool(anchor.heading and _ONT_MINUTES_DECISION_RE.search(anchor.heading))
    if path.startswith(".agents/memory/") and path.endswith(".md"):
        resolved = _ont_resolve_safe_path(vault_root, path)
        if resolved is None:
            return False
        text = resolved.read_text(encoding="utf-8")
        return bool(_ONT_OWNER_SOURCE_RE.search(text))
    if path.startswith(".agents/approvals/"):
        return True
    if _ONT_CLASS5_LEDGER_RE.match(path):
        return bool(anchor.symbol and _ONT_REC_SYMBOL_RE.match(anchor.symbol))
    if path == ".agents/carik-release.json" and anchor.symbol == "release_digest":
        return mode == "child" and rec_scope == "sys"
    if path in ("CARIK-CHARTER.md", "CREATIVE-LAW.md") and anchor.heading:
        if not rec_id.startswith("sys:governance:rule:"):
            return False
        primary = record.get("anchors")
        if not isinstance(primary, list) or not primary:
            return False
        if not all(
            isinstance(a, dict)
            and a.get("path") in ("CARIK-CHARTER.md", "CREATIVE-LAW.md")
            and isinstance(a.get("heading"), str)
            and bool(a.get("heading"))
            for a in primary
        ):
            return False
        return any(
            a.get("path") == path and a.get("heading") == anchor.heading
            for a in primary
        )
    return False


PROFILE_GOVERNANCE_ANCHOR_MAP: dict[tuple[str, ...], str] = {
    ("app-build", "CREATIVE-LAW.md", "Reasoning before work"): "2.4 Architectural Philosophy: Human-Sovereign, File-First, Intelligence-First Agentic Harness Architecture",
    ("public", "CREATIVE-LAW.md", "Reasoning before work"): "2.9 Work Rhythm Anchors and Circuit Breaker",
    ("app-build", "AGENTS.md", "1. Start here"): "7. Core Operational Invariants",
    ("public", "AGENTS.md", "1. Start here"): "3. Mandatory Reading Order Before Substantive Work",
    ("app-build", "AGENTS.md", "2. Reasoning and safety"): "4. Intellectual Integrity, Mandatory Behavioral Governance & Anti-Sycophancy",
    ("app-build", "sys:governance:rule:agents-passive-data-and-boundary-guard", "AGENTS.md", "2. Reasoning and safety"): "7. Core Operational Invariants",
    ("app-build", "sys:governance:approval_gate:external-write-consent", "AGENTS.md", "2. Reasoning and safety"): "7. Core Operational Invariants",
    ("app-build", "sys:governance:rule:agents-three-tier-language-policy", "AGENTS.md", "2. Reasoning and safety"): "2. Agent Role, Identity, and Constitutional Language Policy",
    ("public", "AGENTS.md", "2. Reasoning and safety"): "4. Intellectual Integrity, Verification & Three-Tier Language Policy",
    ("public", "WORKFLOW.md", "Summary-First Approval"): "3. Writing & Approval Rules",
    ("app-build", "WORKFLOW.md", "Continuity"): "Governance Continuity Store",
    ("public", "WORKFLOW.md", "Continuity"): "4. Cross-Session Continuity",
    ("public", "WORKFLOW.md", "Raw KB Source Provenance"): "2. Raw Source Rules (`raw-kb/`)",
    ("app-build", "WORKFLOW.md", "Mandatory development sequence"): "Evidence Gates",
}


def app_build_anchor_overrides(factory_root: Path) -> dict[str, Path]:
    templates_dir = factory_root / "templates" / "clean"
    profile_dir = factory_root / "profiles" / "app-build"
    overrides: dict[str, Path] = {}
    charter = factory_root / "CARIK-CHARTER.md"
    if charter.is_file():
        overrides["CARIK-CHARTER.md"] = charter
    wf: Path | None = profile_dir / "WORKFLOW.md"
    if not wf.is_file():
        wf = _resolve_template_file("WORKFLOW.md", profile_dir, templates_dir)
    if wf is not None and wf.is_file():
        overrides["WORKFLOW.md"] = wf
    for name in ("AGENTS.md", "CREATIVE-LAW.md"):
        resolved = _resolve_template_file(name, profile_dir, templates_dir)
        if resolved is not None and resolved.is_file():
            overrides[name] = resolved
    return overrides


def _lookup_mapped_governance_heading(
    target_profile: str, rec_id: str, path: str, heading: str
) -> str | None:
    specific = PROFILE_GOVERNANCE_ANCHOR_MAP.get((target_profile, rec_id, path, heading))
    if specific is not None:
        return specific
    return PROFILE_GOVERNANCE_ANCHOR_MAP.get((target_profile, path, heading))


def _ont_iter_primary_anchors(rec: dict[str, Any]) -> list[Any]:
    out: list[Any] = []
    if isinstance(rec.get("anchors"), list):
        out.extend(rec["anchors"])
    if isinstance(rec.get("evidence"), list):
        out.extend(rec["evidence"])
    assessments = rec.get("assessments")
    if isinstance(assessments, dict):
        for dv in assessments.values():
            if isinstance(dv, dict) and isinstance(dv.get("evidence"), list):
                out.extend(dv["evidence"])
    return out


def _ont_skill_slug(rec_id: object) -> str | None:
    if isinstance(rec_id, str) and rec_id.startswith("sys:skills:skill:"):
        return rec_id[len("sys:skills:skill:"):]
    return None


def _project_sys_ontology_doc(
    doc: dict[str, Any],
    factory_root: Path,
    *,
    target_profile: str,
    shipped_rel_paths: set[str] | None = None,
    allowed_skill_slugs: set[str] | None = None,
    allowed_retired_slugs: set[str] | None = None,
    omitted_record_ids: set[str] | None = None,
    include_links: bool = True,
    target_anchor_root: Path | None = None,
    target_anchor_overrides: dict[str, Path] | None = None,
    filter_profiles: bool = True,
    remap_governance_anchors: bool = True,
    preserve_class_6b: bool = True,
    refine_link_line_hints: bool = True,
) -> tuple[dict[str, Any] | None, list[str], set[str]]:
    if doc.get("scope") != "sys":
        raise ValueError("project_sys_ontology_yaml accepts only scope 'sys' YAML")

    filter_skills = allowed_skill_slugs is not None or allowed_retired_slugs is not None
    active_allowed = allowed_skill_slugs if allowed_skill_slugs is not None else set()
    retired_allowed = allowed_retired_slugs if allowed_retired_slugs is not None else set()
    all_allowed_skills = active_allowed | retired_allowed
    verify_target_anchors = target_anchor_root is not None or target_anchor_overrides is not None
    anchor_check_root = target_anchor_root if target_anchor_root is not None else factory_root

    omitted_ids: set[str] = set(omitted_record_ids or ())
    omitted_reasons: list[str] = []
    projected_lists: dict[str, list[dict[str, Any]]] = {}
    kept_total = 0

    non_link_keys = ("entities", "assessments", "metrics")
    eval_order = non_link_keys + (("links",) if include_links else ())

    for list_key in eval_order:
        if list_key not in doc:
            continue
        raw_items = doc[list_key]
        if not isinstance(raw_items, list):
            raise ValueError(f"Expected sequence for '{list_key}'")
        kept_items: list[dict[str, Any]] = []
        for rec in raw_items:
            if not isinstance(rec, dict):
                raise ValueError(f"Expected mapping record in '{list_key}'")
            rec_id = str(rec.get("id", "<unknown>"))
            rec_copy = copy.deepcopy(rec)
            status = rec_copy.get("review_status")

            omit_reason: str | None = None
            if filter_profiles:
                rec_profiles = rec_copy.get("profiles")
                if isinstance(rec_profiles, list) and target_profile not in rec_profiles:
                    omit_reason = f"{rec_id}: profile '{target_profile}' not in profiles"

            if omit_reason is None and list_key == "entities" and filter_skills:
                slug = _ont_skill_slug(rec_id)
                if slug is not None:
                    if status == "retired":
                        if slug not in retired_allowed:
                            omit_reason = f"{rec_id}: retired skill not in {target_profile}"
                        else:
                            succ_slug = _ont_skill_slug(rec_copy.get("replaced_by"))
                            if succ_slug is not None and succ_slug not in active_allowed:
                                rec_copy["replaced_by"] = None
                    elif slug not in active_allowed:
                        omit_reason = f"{rec_id}: skill not in {target_profile}"

            if omit_reason is None and list_key == "links":
                src_id = rec_copy.get("from")
                dst_id = rec_copy.get("to")
                if src_id in omitted_ids or dst_id in omitted_ids:
                    omit_reason = f"{rec_id}: references omitted record"
                elif filter_skills:
                    for endpoint in (src_id, dst_id):
                        ep_slug = _ont_skill_slug(endpoint)
                        if ep_slug is not None and ep_slug not in all_allowed_skills:
                            omit_reason = f"{rec_id}: references disallowed skill '{endpoint}'"
                            break

            if omit_reason is None:
                for raw_anchor in _ont_iter_primary_anchors(rec_copy):
                    anchor = anchor_from_dict(raw_anchor)
                    if anchor is None:
                        omit_reason = f"{rec_id}: malformed primary anchor"
                        break
                    err = check_anchor_containment("sys", anchor.path, mode="child")
                    if err is not None:
                        omit_reason = f"{rec_id}: {err}"
                        break
                    if shipped_rel_paths is not None and anchor.path not in shipped_rel_paths:
                        omit_reason = f"{rec_id}: anchor '{anchor.path}' not shipped in {target_profile}"
                        break
                    mapped: str | None = None
                    if remap_governance_anchors and anchor.heading:
                        mapped = _lookup_mapped_governance_heading(
                            target_profile, rec_id, anchor.path, anchor.heading
                        )
                        if mapped is not None:
                            if status == "approved":
                                raise ValueError(
                                    f"Approved record '{rec_id}' cannot remap anchor '{anchor.path}::{anchor.heading}' for profile '{target_profile}'"
                                )
                            raw_anchor["heading"] = mapped
                            anchor = anchor_from_dict(raw_anchor)
                            assert anchor is not None
                    if verify_target_anchors:
                        override_file = (
                            target_anchor_overrides.get(anchor.path)
                            if target_anchor_overrides is not None
                            else None
                        )
                        res_status, start_line, end_line = resolve_anchor_span(
                            anchor_check_root, anchor, file_override=override_file
                        )
                        if res_status != "resolved":
                            omit_reason = (
                                f"{rec_id}: anchor '{anchor.path}' failed resolution in {target_profile} ({res_status})"
                            )
                            break
                        lh = raw_anchor.get("line_hint")
                        if status != "approved" and start_line is not None:
                            if (
                                refine_link_line_hints
                                and list_key == "links"
                                and mapped is not None
                                and anchor.heading
                                and end_line is not None
                            ):
                                target_path = (
                                    override_file
                                    if override_file is not None
                                    else _ont_resolve_safe_path(anchor_check_root, anchor.path)
                                )
                                target_slug = _ont_skill_slug(rec_copy.get("to"))
                                if (
                                    target_slug is None
                                    and isinstance(rec_copy.get("to"), str)
                                    and ":" in rec_copy["to"]
                                ):
                                    target_slug = rec_copy["to"].rsplit(":", 1)[-1] or None
                                matched_line: int | None = None
                                if target_path is not None and target_path.is_file() and target_slug:
                                    slug_pat = re.compile(
                                        rf"(?<![a-z0-9-]){re.escape(target_slug)}(?![a-z0-9-])",
                                        re.IGNORECASE,
                                    )
                                    file_lines = target_path.read_text(encoding="utf-8").splitlines()
                                    for lineno in range(max(1, start_line), min(len(file_lines), end_line) + 1):
                                        if slug_pat.search(file_lines[lineno - 1]):
                                            matched_line = lineno
                                            break
                                raw_anchor["line_hint"] = matched_line if matched_line is not None else start_line
                            elif (
                                isinstance(lh, int)
                                and not isinstance(lh, bool)
                                and (lh < start_line or (end_line is not None and lh > end_line))
                            ):
                                raw_anchor["line_hint"] = start_line

            if omit_reason is not None:
                omitted_reasons.append(omit_reason)
                omitted_ids.add(rec_id)
                continue

            if status == "approved":
                ev_list = rec_copy.get("approval_evidence")
                valid_class_6b = False
                valid_class_1_5 = False
                if isinstance(ev_list, list) and ev_list:
                    for raw_ev in ev_list:
                        ev_anchor = anchor_from_dict(raw_ev)
                        if ev_anchor is None:
                            continue
                        res_status, _ = resolve_anchor(factory_root, ev_anchor)
                        if res_status == "resolved" and is_eligible_approval_anchor(
                            rec_copy, ev_anchor, factory_root, mode="factory"
                        ):
                            if ev_anchor.path in ("CARIK-CHARTER.md", "CREATIVE-LAW.md") and ev_anchor.heading:
                                valid_class_6b = True
                            else:
                                valid_class_1_5 = True
                if not (valid_class_6b or valid_class_1_5):
                    raise ValueError(
                        f"Factory approved record '{rec_id}' lacks resolved eligible Class 1-5/6b approval_evidence"
                    )
                if valid_class_6b and preserve_class_6b:
                    if target_profile != "factory":
                        for raw_ev in ev_list:
                            ev_anchor = anchor_from_dict(raw_ev)
                            if ev_anchor is not None and ev_anchor.path == "CREATIVE-LAW.md":
                                raise ValueError(
                                    f"Class 6b CREATIVE-LAW.md approved record '{rec_id}' cannot ship to non-factory profile '{target_profile}'"
                                )
                    if verify_target_anchors:
                        for raw_ev in ev_list:
                            ev_anchor = anchor_from_dict(raw_ev)
                            if ev_anchor is None:
                                raise ValueError(f"Malformed Class 6b approval_evidence on '{rec_id}'")
                            override_file = (
                                target_anchor_overrides.get(ev_anchor.path)
                                if target_anchor_overrides is not None
                                else None
                            )
                            res_status, _, _ = resolve_anchor_span(
                                anchor_check_root, ev_anchor, file_override=override_file
                            )
                            if res_status != "resolved":
                                raise ValueError(
                                    f"Class 6b approval_evidence '{ev_anchor.path}' failed resolution in {target_profile}"
                                )
                else:
                    rec_copy["approval_evidence"] = [
                        {"path": ".agents/carik-release.json", "symbol": "release_digest"}
                    ]
            else:
                ev_list = rec_copy.get("approval_evidence") or []
                if isinstance(ev_list, list):
                    for raw_ev in ev_list:
                        ev_anchor = anchor_from_dict(raw_ev)
                        if ev_anchor is None:
                            omit_reason = f"{rec_id}: malformed approval_evidence"
                            break
                        err = check_anchor_containment("sys", ev_anchor.path, mode="child")
                        if err is not None:
                            omit_reason = f"{rec_id}: non-rewritten approval_evidence violates child containment ({ev_anchor.path})"
                            break
                        if shipped_rel_paths is not None and ev_anchor.path not in shipped_rel_paths:
                            omit_reason = f"{rec_id}: approval_evidence '{ev_anchor.path}' not shipped in {target_profile}"
                            break
                if omit_reason is not None:
                    omitted_reasons.append(omit_reason)
                    omitted_ids.add(rec_id)
                    continue

            kept_items.append(rec_copy)
            kept_total += 1
        projected_lists[list_key] = kept_items

    if not include_links or kept_total == 0:
        return None, omitted_reasons, omitted_ids

    projected: dict[str, Any] = {}
    for k, v in doc.items():
        if k in projected_lists:
            projected[k] = projected_lists[k]
        elif k not in _ONT_RECORD_KEYS:
            projected[k] = copy.deepcopy(v)
    return projected, omitted_reasons, omitted_ids


def project_sys_ontology_yaml(
    raw_text: str,
    factory_root: Path,
    *,
    target_profile: str,
    shipped_rel_paths: set[str] | None = None,
    allowed_skill_slugs: set[str] | None = None,
    allowed_retired_slugs: set[str] | None = None,
    omitted_record_ids: set[str] | None = None,
    target_anchor_root: Path | None = None,
    target_anchor_overrides: dict[str, Path] | None = None,
    filter_profiles: bool = True,
    remap_governance_anchors: bool = True,
    preserve_class_6b: bool = True,
    refine_link_line_hints: bool = True,
) -> tuple[str | None, list[str]]:
    doc = parse_ontology_yaml(raw_text)
    projected, omitted, _ = _project_sys_ontology_doc(
        doc,
        factory_root,
        target_profile=target_profile,
        shipped_rel_paths=shipped_rel_paths,
        allowed_skill_slugs=allowed_skill_slugs,
        allowed_retired_slugs=allowed_retired_slugs,
        omitted_record_ids=omitted_record_ids,
        include_links=True,
        target_anchor_root=target_anchor_root,
        target_anchor_overrides=target_anchor_overrides,
        filter_profiles=filter_profiles,
        remap_governance_anchors=remap_governance_anchors,
        preserve_class_6b=preserve_class_6b,
        refine_link_line_hints=refine_link_line_hints,
    )
    if projected is None:
        return None, omitted
    return dump_ontology_yaml(projected), omitted


def project_sys_ontology_tree(
    factory_root: Path,
    src_dir: Path,
    *,
    target_profile: str,
    shipped_rel_paths: set[str] | None = None,
    allowed_skill_slugs: set[str] | None = None,
    allowed_retired_slugs: set[str] | None = None,
    target_anchor_root: Path | None = None,
    target_anchor_overrides: dict[str, Path] | None = None,
    filter_profiles: bool = True,
    remap_governance_anchors: bool = True,
    preserve_class_6b: bool = True,
    refine_link_line_hints: bool = True,
) -> tuple[dict[str, str], list[str]]:
    if src_dir.is_symlink():
        raise ValueError(f"Symlink ontology source directory: {src_dir}")
    if not src_dir.is_dir():
        return {}, []
    parsed_files: list[tuple[str, dict[str, Any]]] = []
    for ypath in sorted(src_dir.rglob("*.yaml")):
        if ypath.is_symlink():
            raise ValueError(f"Symlink in ontology tree: {ypath}")
        if not ypath.is_file():
            continue
        rel = ypath.relative_to(src_dir).as_posix()
        parsed_files.append((rel, parse_ontology_yaml(ypath.read_text(encoding="utf-8"))))

    tree_omitted_ids: set[str] = set()
    for _, doc in parsed_files:
        _, _, omitted_ids = _project_sys_ontology_doc(
            doc,
            factory_root,
            target_profile=target_profile,
            shipped_rel_paths=shipped_rel_paths,
            allowed_skill_slugs=allowed_skill_slugs,
            allowed_retired_slugs=allowed_retired_slugs,
            include_links=False,
            target_anchor_root=target_anchor_root,
            target_anchor_overrides=target_anchor_overrides,
            filter_profiles=filter_profiles,
            remap_governance_anchors=remap_governance_anchors,
            preserve_class_6b=preserve_class_6b,
            refine_link_line_hints=refine_link_line_hints,
        )
        tree_omitted_ids.update(omitted_ids)

    projected_files: dict[str, str] = {}
    all_omitted: list[str] = []
    for rel, doc in parsed_files:
        projected_doc, omitted_reasons, _ = _project_sys_ontology_doc(
            doc,
            factory_root,
            target_profile=target_profile,
            shipped_rel_paths=shipped_rel_paths,
            allowed_skill_slugs=allowed_skill_slugs,
            allowed_retired_slugs=allowed_retired_slugs,
            omitted_record_ids=tree_omitted_ids,
            include_links=True,
            target_anchor_root=target_anchor_root,
            target_anchor_overrides=target_anchor_overrides,
            filter_profiles=filter_profiles,
            remap_governance_anchors=remap_governance_anchors,
            preserve_class_6b=preserve_class_6b,
            refine_link_line_hints=refine_link_line_hints,
        )
        all_omitted.extend(omitted_reasons)
        if projected_doc is not None:
            projected_files[rel] = dump_ontology_yaml(projected_doc)
    return projected_files, all_omitted


def legacy_app_build_release_digests(
    root: Path,
    version: str,
    manifest: dict[str, Any],
    digests: dict[str, str],
) -> frozenset[str]:
    """Compute legacy Hop-1 digests for 0.9.8/0.9.10/0.9.11/0.9.12->0.9.13 recovery strictly below 1.0.0."""
    base_policy = dict(
        schema_version=1,
        release_version=version,
        profile="app-build",
        upstream_skills=sorted(manifest["harness_owned"]),
        vendor_skill_digests=digests,
        retired_skills=sorted(manifest.get("retired", [])),
        seed_files=[".agents/SOUL.md", ".agents/Debt.md"],
    )
    pre_0_9_10_policy = dict(
        base_policy,
        upstream_owned_paths=list(LEGACY_PRE_0_9_10_UPSTREAM_OWNED_PATHS),
        protected_user_paths=list(LEGACY_PRE_0_9_10_PROTECTED_USER_PATHS),
    )
    legacy_pre_0_9_10 = profile_release_digest(
        root,
        pre_0_9_10_policy,
        manifest,
        runtime_scripts_override=LEGACY_PRE_0_9_10_RUNTIME_SCRIPTS,
    )
    current_upstream, current_protected, _ = _app_build_policy_lists()
    pre_1_0_0_protected = [p for p in current_protected if p not in (".agents/index/", ".agents/agent-identity.md")]
    current_policy = dict(
        base_policy,
        upstream_owned_paths=current_upstream,
        protected_user_paths=pre_1_0_0_protected,
    )
    legacy_0_9_10_unfiltered = profile_release_digest(
        root,
        current_policy,
        manifest,
        runtime_scripts_override=APP_BUILD_CHILD_RUNTIME_SCRIPTS,
        filter_sys_ontology=False,
        filter_profiles=False,
        remap_governance_anchors=False,
        preserve_class_6b=False,
        refine_link_line_hints=False,
    )
    legacy_0_9_11_unmapped_governance = profile_release_digest(
        root,
        current_policy,
        manifest,
        runtime_scripts_override=APP_BUILD_CHILD_RUNTIME_SCRIPTS,
        filter_sys_ontology=True,
        filter_profiles=False,
        remap_governance_anchors=False,
        preserve_class_6b=False,
        refine_link_line_hints=False,
    )
    legacy_0_9_12_coarse_line_hints = profile_release_digest(
        root,
        current_policy,
        manifest,
        runtime_scripts_override=APP_BUILD_CHILD_RUNTIME_SCRIPTS,
        filter_sys_ontology=True,
        filter_profiles=True,
        remap_governance_anchors=True,
        preserve_class_6b=True,
        refine_link_line_hints=False,
    )
    return frozenset({
        legacy_pre_0_9_10,
        legacy_0_9_10_unfiltered,
        legacy_0_9_11_unmapped_governance,
        legacy_0_9_12_coarse_line_hints,
    })


def profile_release_metadata(root, profile, manifest, digests, built_date):
    """Compute the source identity before rendering any child-specific files."""
    spec_path = root / 'work/build/carik-manifest.json'
    if spec_path.is_symlink():
        raise ValueError('Symlinked release manifest')
    try:
        spec = json.loads(spec_path.read_bytes())
    except (ValueError, OSError) as exc:
        raise ValueError('Invalid or missing carik-manifest.json') from exc
    version = spec.get('release_version')
    if (type(spec.get('schema_version')) is not int or spec['schema_version'] != 1
            or not isinstance(version, str)
            or not re.fullmatch(r'(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}', version)):
        raise ValueError('invalid schema_version or release_version')
    app = profile == 'app-build'
    if app:
        upstream_owned_paths, protected_user_paths, _ = _app_build_policy_lists()
    else:
        upstream_owned_paths = [
            'CARIK-CHARTER.md', '.agents/carik-release.json', '.agents/commands/',
            '.agents/hooks.json', '.agents/hooks/', '.agents/Indonesian-Logic-Language.md',
            '.agents/skills/CARIK-SKILLS-FORMAT.md', '.agents/skills/README.md',
            '.agents/skills/manifest.json', '.claude/settings.json',
            '.codex/hooks.json', 'profiles/', 'scripts/']
        protected_user_paths = [
            'AGENTS.md', 'README.md', 'WORKFLOW.md', 'CREATIVE-LAW.md', 'MULAI-DARI-SINI.md',
            'CLAUDE.md', 'SCOPE.md', 'ATURAN-LOKAL.md', 'PERSONA-PEMILIK.md', 'writing-style/', 'work/', 'notes/',
            'raw-kb/', 'handoff/', 'docs/', '.agents/Memory.md', '.agents/memory/',
            '.agents/Context.md', '.agents/Lessons.md', '.agents/SOUL.md', '.agents/update-protect.txt',
            '.agents/Incidents.md', '.agents/archive/', '.agents/previews/', '.agents/sessions/',
            '.agents/incidents/', '.agents/hooks/checks/', '.agents/approvals/', '.agents/index/', '.obsidian/', '.agents/agent-identity.md']
    policy = dict(schema_version=1, release_version=version, profile=profile,
                  upstream_skills=sorted(manifest['harness_owned']), vendor_skill_digests=digests,
                  retired_skills=sorted(manifest.get('retired', [])),
                  seed_files=['.agents/SOUL.md'] + (['.agents/Debt.md'] if app else []),
                  upstream_owned_paths=upstream_owned_paths,
                  protected_user_paths=protected_user_paths)
    raw_retired_digests = manifest.get('retired_digests')
    if raw_retired_digests is not None:
        if not isinstance(raw_retired_digests, dict):
            raise ValueError('Invalid retired_digests in skill manifest')
        retired_set = set(policy['retired_skills'])
        upstream_set = set(policy['upstream_skills'])
        normalized_digests = {}
        for slug, digest_list in sorted(raw_retired_digests.items()):
            if (
                not isinstance(slug, str)
                or not re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', slug)
                or slug not in retired_set
                or slug in upstream_set
            ):
                raise ValueError(f'Invalid retired_digests slug: {slug!r}')
            if not isinstance(digest_list, list) or not digest_list or not all(
                isinstance(d, str) and re.fullmatch(r'[0-9a-f]{64}', d) for d in digest_list
            ):
                raise ValueError(f'Invalid retired_digests entries for {slug!r}')
            normalized_digests[slug] = sorted(set(digest_list))
        if normalized_digests:
            policy['retired_skill_digests'] = normalized_digests
    return dict(policy, built_date=built_date, upstream_repo='https://github.com/eriksupit/carik-vault-public',
                releases_api_url='https://api.github.com/repos/eriksupit/carik-vault-public/releases/latest',
                release_digest=profile_release_digest(root, policy, manifest))


def profile_release_digest(
    root,
    policy,
    manifest,
    *,
    runtime_scripts_override=None,
    filter_sys_ontology=True,
    filter_profiles=True,
    remap_governance_anchors=True,
    preserve_class_6b=True,
    refine_link_line_hints=True,
):
    vendor = 'profiles/app-build/vendor/'
    runtime_scripts = (
        runtime_scripts_override
        if runtime_scripts_override is not None
        else APP_BUILD_CHILD_RUNTIME_SCRIPTS
    )
    sources = {rel: rel for rel in policy['upstream_owned_paths'] + policy['seed_files']
               if rel != '.agents/carik-release.json'}
    if policy['profile'] == 'app-build':
        sources['.agents/Debt.md'] = 'profiles/app-build/templates/.agents/Debt.md'
        sources['.agents/agent-sources/'] = vendor + 'agents/'
        del sources['.agents/licenses/']
        sources['.agents/licenses/THIRD-PARTY-NOTICES.md'] = vendor + 'THIRD-PARTY-NOTICES.md'
    for slug in policy['upstream_skills']:
        prefix = vendor if slug in policy['vendor_skill_digests'] else '.agents/'
        sources[f'.agents/skills/{slug}/'] = prefix + f'skills/{slug}/'
    projected_sys_ont: dict[str, str] | None = None
    if '.agents/ontology/system/' in sources:
        ont_src_dir = root / '.agents/ontology/system'
        if ont_src_dir.is_symlink() or not ont_src_dir.resolve().is_relative_to(root.resolve()):
            raise ValueError('Unsafe release source: .agents/ontology/system/')
        anchor_overrides = (
            app_build_anchor_overrides(root)
            if (policy['profile'] == 'app-build' and remap_governance_anchors)
            else None
        )
        projected_sys_ont, _ = project_sys_ontology_tree(
            root,
            ont_src_dir,
            target_profile=policy['profile'],
            allowed_skill_slugs=set(manifest['harness_owned']) if filter_sys_ontology else None,
            allowed_retired_slugs=set(manifest.get('retired', [])) if filter_sys_ontology else None,
            target_anchor_overrides=anchor_overrides,
            filter_profiles=filter_profiles,
            remap_governance_anchors=remap_governance_anchors,
            preserve_class_6b=preserve_class_6b,
            refine_link_line_hints=refine_link_line_hints,
        )
    files = []
    for dest, source in sources.items():
        if dest == '.agents/ontology/system/':
            assert projected_sys_ont is not None
            for sub_rel, text in sorted(projected_sys_ont.items()):
                rel = f'.agents/ontology/system/{sub_rel}'
                files.append([rel, hashlib.sha256(text.encode('utf-8')).hexdigest(), '644'])
            continue
        base = root / source
        if base.is_symlink() or not base.resolve().is_relative_to(root.resolve()):
            raise ValueError(f'Unsafe release source: {source}')
        for path in base.rglob('*') if source.endswith('/') else [base]:
            rel = dest + path.relative_to(base).as_posix() if path != base else dest
            folded = rel.casefold()
            if rel.startswith(vendor) or folded.startswith(('.agents/hooks/checks/', '.agents/approvals/', '.agents/index/')) or (
                    rel.startswith('scripts/') and rel[len('scripts/'):] not in runtime_scripts):
                continue
            if any(COPY_IGNORE('', [part]) or part in ('.git', 'openai.yaml') or part.endswith('.test.ts')
                   or (part.startswith('test_') and part.endswith('.py')) for part in Path(rel).parts):
                continue
            if path.is_symlink():
                raise ValueError(f'Symlink in release projection: {rel}')
            if not path.is_file():
                continue
            if rel == '.agents/skills/manifest.json':
                data = (json.dumps(manifest, indent=2) + '\n').encode()
            else:
                data = path.read_bytes()
            executable = rel.endswith(('.sh', '.py')) or (not Path(rel).suffix and data.startswith(b'#!'))
            mode = '755' if executable else '644'
            files.append([rel, hashlib.sha256(data).hexdigest(), mode])
    raw = json.dumps({'policy': policy, 'files': sorted(files)}, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(raw.encode()).hexdigest()


def spawn_vault(
    target_dir: Path,
    project_name: str,
    vault_source: Path | None = None,
    today: str | None = None,
    archive_zip_path: Path | None = None,
    allow_existing: bool = False,
    profile: str = "app-build",
) -> tuple[bool, str]:
    """Generate a clean, self-contained derived vault for the selected profile."""
    raw_target = target_dir
    vault_root = (vault_source or Path(__file__).resolve().parent.parent).resolve()
    today_str = today or date.today().isoformat()

    # 1. Raw-path preflight BEFORE any resolve/mkdir/copy
    templates_dir = vault_root / "templates" / "clean"
    profile_data, profile_dir, prof_err = load_profile(vault_root, profile)
    if prof_err or profile_data is None:
        return False, prof_err or f"Failed to load profile '{profile}'"

    vendor = vault_root / 'profiles/app-build/vendor'
    release = vault_root / '.agents/carik-release.json'
    try:
        if profile == 'app-build' and (
            not (vendor / 'manifest.json').is_file() or release.is_symlink()
            or (release.is_file() and json.loads(release.read_bytes()).get('profile'))
        ):
            return False, ('app-build child vaults are consumer vaults without profiles/app-build/vendor/; '
                           'spawn new app-build vaults from the factory repository.')
        manifest, digests = profile_skills(vault_root, profile)
        release_meta = profile_release_metadata(vault_root, profile, manifest, digests, today_str)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        return False, f'Cannot load profile skills: {exc}'
    validated_target, preflight_err = _preflight_claude_assets(raw_target, vault_root, profile)
    if preflight_err or validated_target is None:
        return False, preflight_err or "Target preflight failed"

    target_dir = raw_target.resolve()
    if target_dir != validated_target:
        return False, f"Validated canonical target '{validated_target}' does not match resolved target '{target_dir}'"

    if archive_zip_path and (archive_err := archive_target_error(target_dir)):
        return False, archive_err
    is_valid, err = validate_target(target_dir, vault_root, allow_existing=allow_existing)
    if not is_valid:
        return False, err or "Invalid target"

    target_dir.mkdir(parents=True, exist_ok=True)

    # 2. Constitutional & Governance Root Documents
    if profile == "app-build" and (vault_root / "CARIK-CHARTER.md").is_file():
        charter_src: Path | None = vault_root / "CARIK-CHARTER.md"
    else:
        charter_src = _resolve_template_file("CARIK-CHARTER.md", profile_dir, templates_dir)
        if charter_src is None and (vault_root / "CARIK-CHARTER.md").is_file():
            charter_src = vault_root / "CARIK-CHARTER.md"
    if charter_src is not None:
        shutil.copy2(charter_src, target_dir / "CARIK-CHARTER.md")

    root_templates = (
        ("AGENTS.md", "AGENTS.md"),
        ("README.md", "README.md"),
        ("SCOPE.md", "SCOPE.md"),
        ("WORKFLOW.md", "WORKFLOW.md"),
        ("MULAI-DARI-SINI.md", "MULAI-DARI-SINI.md"),
        ("CREATIVE-LAW.md", "CREATIVE-LAW.md"),
    )
    for src_rel, dst_rel in root_templates:
        if src_rel == "WORKFLOW.md" and profile_dir is not None and (profile_dir / "WORKFLOW.md").is_file():
            src_path: Path | None = profile_dir / "WORKFLOW.md"
        else:
            src_path = _resolve_template_file(src_rel, profile_dir, templates_dir)
        if src_path is not None and src_path.is_file():
            raw = src_path.read_text(encoding="utf-8")
            rendered = render_template(raw, project_name, today_str)
            (target_dir / dst_rel).write_text(rendered, encoding="utf-8")

    # 3. .obsidian identity files
    obsidian_dest = target_dir / ".obsidian"
    obsidian_dest.mkdir(exist_ok=True)
    obsidian_src = vault_root / ".obsidian"
    for obs_name in REQUIRED_OBSIDIAN_FILES:
        src_obs = obsidian_src / obs_name
        if src_obs.is_file():
            shutil.copy2(src_obs, obsidian_dest / obs_name)

    # .gitignore (profile-specific override or root fallback)
    gitignore_src = _resolve_template_file(".gitignore", profile_dir, templates_dir)
    if gitignore_src is None or not gitignore_src.is_file():
        gitignore_src = vault_root / ".gitignore"
    if gitignore_src.is_file():
        shutil.copy2(gitignore_src, target_dir / ".gitignore")

    # 4. work/ structure driven by profile pipeline
    work_dir = target_dir / "work"
    work_dir.mkdir(exist_ok=True)
    pipeline_stages: list[str] = profile_data["pipeline"]
    for sub in pipeline_stages:
        sub_dir = work_dir / sub
        sub_dir.mkdir(parents=True, exist_ok=True)
        gitkeep = sub_dir / ".gitkeep"
        if not gitkeep.exists():
            gitkeep.touch()

    # 4b. raw-kb/ non-destructive initialization
    raw_kb_dir = target_dir / "raw-kb"
    raw_kb_dir.mkdir(exist_ok=True)
    for rsub in ("user-provided", "agent-acquired"):
        rsub_dir = raw_kb_dir / rsub
        rsub_dir.mkdir(exist_ok=True)
        rgitkeep = rsub_dir / ".gitkeep"
        if not rgitkeep.exists():
            rgitkeep.touch()
    sources_tmpl = vault_root / "raw-kb" / "SOURCES-TEMPLATE.md"
    sources_dst = raw_kb_dir / "SOURCES.md"
    if sources_tmpl.is_file() and not sources_dst.exists():
        shutil.copy2(sources_tmpl, sources_dst)

    # 4c. handoff/ initialization
    handoff_dest = target_dir / "handoff"
    handoff_dest.mkdir(exist_ok=True)
    handoff_readme_src = vault_root / "handoff" / "README.md"
    handoff_readme_dst = handoff_dest / "README.md"
    if handoff_readme_src.is_file() and not handoff_readme_dst.exists():
        shutil.copy2(handoff_readme_src, handoff_readme_dst)
    handoff_arch_dir = handoff_dest / "archived"
    handoff_arch_dir.mkdir(exist_ok=True)
    handoff_arch_readme = handoff_arch_dir / "README.md"
    if not handoff_arch_readme.exists():
        handoff_arch_readme.write_text(
            f"""---
title: Archived Handoff Pairs
date: {today_str}
updated: {today_str}
type: documentation
status: active
tags:
  - carik-vault
  - handoff
  - archive
  - continuity
---

# Archived Handoff Pairs

Superseded `HANDOFF-*.md` / `INITIAL-PROMPT-*.txt` pairs, moved here by `python3 scripts/governance_store.py archive-handoff`.

## Arsip
""",
            encoding="utf-8",
        )

    # 4d. docs/design + docs/plans: governance_store.py archive-docs requires both
    for dsub in ("design", "plans"):
        (target_dir / "docs" / dsub).mkdir(parents=True, exist_ok=True)
    design_readme_src = vault_root / "docs" / "design" / "README.md"
    design_readme_dst = target_dir / "docs" / "design" / "README.md"
    if design_readme_src.is_file() and not design_readme_dst.exists():
        shutil.copy2(design_readme_src, design_readme_dst)
    plans_keep = target_dir / "docs" / "plans" / ".gitkeep"
    if not plans_keep.exists():
        plans_keep.touch()

    # work/WORKFLOW.md (mirror of root WORKFLOW.md)
    wf_text = (target_dir / "WORKFLOW.md").read_text(encoding="utf-8")
    (work_dir / "WORKFLOW.md").write_text(wf_text, encoding="utf-8")

    # work/TODO.txt
    todo_tmpl = _resolve_template_file("work/TODO.txt", profile_dir, templates_dir)
    if todo_tmpl is not None and todo_tmpl.is_file():
        raw_todo = todo_tmpl.read_text(encoding="utf-8")
        (work_dir / "TODO.txt").write_text(render_template(raw_todo, project_name, today_str), encoding="utf-8")

    # 4e. Profile entry_artifacts
    for art in profile_data.get("entry_artifacts", []):
        tmpl_rel = art.get("template", "")
        target_rel = art.get("target", "")
        initial_status = art.get("initial_status")
        if not tmpl_rel or not target_rel:
            continue
        art_src = _resolve_template_file(tmpl_rel, profile_dir, templates_dir)
        if art_src is None or not art_src.is_file():
            return False, f"Missing entry_artifact template '{tmpl_rel}' for profile '{profile}'"
        rendered_art = render_template(art_src.read_text(encoding="utf-8"), project_name, today_str)
        if initial_status:
            status_match = re.search(r"^status:\s*['\"]?([^'\"\n]+)['\"]?\s*$", rendered_art, re.MULTILINE)
            actual_status = status_match.group(1).strip() if status_match else None
            if actual_status != initial_status:
                return (
                    False,
                    f"Entry artifact '{target_rel}' status mismatch: expected '{initial_status}', got '{actual_status}'",
                )
        art_dst = work_dir / target_rel
        art_dst.parent.mkdir(parents=True, exist_ok=True)
        art_dst.write_text(rendered_art, encoding="utf-8")

    # 4f. Optional resource_files
    for res in profile_data.get("resource_files", []):
        res_src_rel = res.get("source", "")
        res_dst_rel = res.get("target", "")
        if not res_src_rel or not res_dst_rel or profile_dir is None:
            continue
        res_src = profile_dir / res_src_rel
        if res.get("seed_if_missing") is True:
            if not res_src.is_file() or res_src.is_symlink():
                return False, f"Missing resource_files seed source '{res_src_rel}' for profile '{profile}'"
            seed_err = _seed_resource_if_missing(res_src, target_dir, res_dst_rel, project_name, today_str)
            if seed_err is not None:
                return False, seed_err
            continue
        if res_src.is_file():
            res_dst = target_dir / res_dst_rel
            res_dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(res_src, res_dst)

    # 5. writing-style/ & scripts/
    ws_dest = target_dir / "writing-style"
    ws_dest.mkdir(exist_ok=True)
    ws_src = vault_root / "writing-style"
    if ws_src.is_dir():
        for f in ws_src.iterdir():
            if f.is_file() and f.suffix in (".md", ".txt"):
                shutil.copy2(f, ws_dest / f.name)

    scripts_dest = target_dir / "scripts"
    scripts_dest.mkdir(exist_ok=True)
    for sname in APP_BUILD_CHILD_RUNTIME_SCRIPTS:
        src_s = vault_root / "scripts" / sname
        if src_s.is_file():
            shutil.copy2(src_s, scripts_dest / sname)

    previews_dest = target_dir / ".agents" / "previews"
    preview_script = scripts_dest / "preview_artifact.py"
    src_preview_css = vault_root / ".agents" / "previews" / "style.css"
    if preview_script.is_file():
        runpy.run_path(str(preview_script))["ensure_preview_assets"](previews_dest)
    elif src_preview_css.is_file():
        previews_dest.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_preview_css, previews_dest / "style.css")

    for rel in (
        ".agents/Indonesian-Logic-Language.md",
        ".agents/SOUL.md",
        "raw-kb/SOURCES-TEMPLATE.md",
    ):
        src_r = vault_root / rel
        if src_r.is_file():
            (target_dir / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_r, target_dir / rel)

    # Sterile incident store: write b"" directly to .gitkeep and sterile index (never copy factory incidents/index)
    incidents_dir = target_dir / ".agents" / "incidents"
    incidents_dir.mkdir(parents=True, exist_ok=True)
    incidents_gitkeep = incidents_dir / ".gitkeep"
    if not incidents_gitkeep.exists():
        incidents_gitkeep.write_bytes(b"")
    incidents_index = target_dir / ".agents" / "Incidents.md"
    if not incidents_index.exists():
        incidents_index.write_bytes(STERILE_INCIDENTS_INDEX.encode("utf-8"))

    # Copy clean templates and profiles so child vault can also spawn vaults
    if templates_dir.is_dir():
        shutil.copytree(templates_dir, target_dir / "templates" / "clean", dirs_exist_ok=True, ignore=COPY_IGNORE)
    profiles_src = vault_root / "profiles"
    if profiles_src.is_dir():
        def ignore_vendor(directory, names):
            return COPY_IGNORE(directory, names) | ({'vendor'} if Path(directory) == vendor.parent else set())
        shutil.copytree(profiles_src, target_dir / "profiles", dirs_exist_ok=True, ignore=ignore_vendor)

    # 6. .agents/ structure
    agents_dir = target_dir / ".agents"
    agents_dir.mkdir(exist_ok=True)

    for subdir in ("skills", "commands", "hooks"):
        src_sub = vault_root / ".agents" / subdir
        if src_sub.is_dir():
            if subdir == 'skills':
                dest = agents_dir / 'skills'
                dest.mkdir(exist_ok=True)
                for file in src_sub.iterdir():
                    if file.is_file() and file.name != 'manifest.json' and file.name not in COPY_IGNORE(str(src_sub), [file.name]):
                        shutil.copy2(file, dest / file.name)
                for slug in manifest['harness_owned']:
                    source = vendor / 'skills' if slug in digests else src_sub
                    shutil.copytree(source / slug, dest / slug, dirs_exist_ok=True, ignore=COPY_IGNORE)
                (dest / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
                if profile == 'app-build':
                    shutil.copytree(vendor / 'agents', agents_dir / 'agent-sources', dirs_exist_ok=True)
                    (agents_dir / 'licenses').mkdir(exist_ok=True)
                    shutil.copy2(vendor / 'THIRD-PARTY-NOTICES.md', agents_dir / 'licenses')
            elif subdir == "hooks":
                # Factory incident checks never ship; the child starts with an empty check store.
                factory_only = {"checks"} | (set(WAVE2_NON_APP_BUILD_FILTERED_HOOKS) if profile != "app-build" else set())
                def _hooks_ignore(directory: str, names: list[str]) -> set[str]:
                    ignored = COPY_IGNORE(directory, names)
                    if Path(directory).resolve() == src_sub.resolve():
                        ignored.update(n for n in names if n.casefold() in factory_only)
                    return ignored
                shutil.copytree(src_sub, agents_dir / subdir, dirs_exist_ok=True, ignore=_hooks_ignore)
                checks_dir = agents_dir / subdir / "checks"
                if not os.path.lexists(checks_dir):
                    checks_dir.mkdir()
                    (checks_dir / ".gitkeep").write_bytes(b"")
            else:
                shutil.copytree(src_sub, agents_dir / subdir, dirs_exist_ok=True, ignore=COPY_IGNORE)

    # Configurations (with profile-specific .agents/policy.json override if present)
    for conf in (".agents/policy.json", ".agents/skills.json", ".agents/hooks.json", ".codex/hooks.json"):
        src_c: Path | None = None
        if conf == ".agents/policy.json":
            src_c = _resolve_template_file(".agents/policy.json", profile_dir, templates_dir)
        if src_c is None or not src_c.is_file():
            src_c = vault_root / conf
        if src_c.is_file():
            dst_c = target_dir / conf
            dst_c.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_c, dst_c)

    claude_settings = vault_root / ".claude" / "settings.json"
    if claude_settings.is_file():
        dst_cs = target_dir / ".claude" / "settings.json"
        dst_cs.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(claude_settings, dst_cs)
        if profile != "app-build":
            _filter_non_app_build_claude_settings(dst_cs)

    if profile == "app-build":
        for rel in APP_BUILD_CLAUDE_AGENT_FILES:
            src_agent = vault_root / rel
            dst_agent = target_dir / rel
            dst_agent.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_agent, dst_agent)
    else:
        _filter_non_app_build_parity_exemptions(agents_dir / "hooks" / "parity-exemptions.json")

    for obsolete_claude_dir in ("commands", "skills"):
        if allow_existing and obsolete_claude_dir == "skills":
            continue
        obs_path = target_dir / ".claude" / obsolete_claude_dir
        if obs_path.is_dir():
            shutil.rmtree(obs_path)

    if profile == "app-build":
        ont_readme_src = vault_root / ".agents" / "ontology" / "README.md"
        if ont_readme_src.is_file() and not ont_readme_src.is_symlink():
            ont_readme_dst = target_dir / ".agents" / "ontology" / "README.md"
            ont_readme_dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ont_readme_src, ont_readme_dst)
            ont_readme_dst.chmod(0o644)
        ont_sys_src = vault_root / ".agents" / "ontology" / "system"
        if ont_sys_src.is_dir() and not ont_sys_src.is_symlink():
            projected_tree, _ = project_sys_ontology_tree(
                vault_root,
                ont_sys_src,
                target_profile=profile,
                allowed_skill_slugs=set(manifest["harness_owned"]),
                allowed_retired_slugs=set(manifest.get("retired", [])),
                target_anchor_overrides=app_build_anchor_overrides(vault_root),
            )
            for sub_rel, projected_text in sorted(projected_tree.items()):
                dst_y = target_dir / ".agents" / "ontology" / "system" / sub_rel
                dst_y.parent.mkdir(parents=True, exist_ok=True)
                dst_y.write_bytes(projected_text.encode("utf-8"))
                dst_y.chmod(0o644)

    # 6b. Profile release metadata for safe child vault updates (.agents/carik-release.json)
    release_meta_path = agents_dir / "carik-release.json"
    release_meta_path.write_text(
        json.dumps(release_meta, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    release_meta_path.chmod(0o644)

    # 7. Clean Continuity Stores
    context_content = f"""---
title: Context Ledger — {project_name}
date: {today_str}
updated: {today_str}
type: context-ledger
status: active
tags:
  - context
  - session
---

# Context Ledger — {project_name}

## Initialization Session ({today_str})
- Carik vault (profile `{profile}`) initialized for project '{project_name}'.
- Governance: CARIK-CHARTER.md & Dual Doctrine active.
"""
    (agents_dir / "Context.md").write_text(context_content, encoding="utf-8")

    lessons_content = f"""---
title: Lessons Ledger — {project_name}
date: {today_str}
updated: {today_str}
type: lessons-ledger
status: active
tags:
  - lessons
  - process
---

# Lessons Ledger — {project_name}

Prose style notes, working preferences, and process corrections are recorded here.
"""
    (agents_dir / "Lessons.md").write_text(lessons_content, encoding="utf-8")

    memory_content = f"""---
title: Memory Index — {project_name}
date: {today_str}
updated: {today_str}
type: memory-index
status: active
tags:
  - memory
  - facts
---

# Memory Index — {project_name}

Index of durable facts and key decisions for project '{project_name}'.
"""
    (agents_dir / "Memory.md").write_text(memory_content, encoding="utf-8")
    memory_dir = agents_dir / "memory"
    memory_dir.mkdir(exist_ok=True)
    existing_facts = list(memory_dir.glob("*.md"))
    if existing_facts:
        archive_mem = agents_dir / "archive" / f"memory-pre-spawn-{today_str}"
        archive_mem.mkdir(parents=True, exist_ok=True)
        for f in existing_facts:
            shutil.move(str(f), str(archive_mem / f.name))
    memory_keep = memory_dir / ".gitkeep"
    if not memory_keep.exists():
        memory_keep.touch()
    # Build the index in the store's own format so the continuity gate passes at birth.
    subprocess.run(
        [sys.executable, "scripts/governance_store.py", "refresh-memory"],
        cwd=target_dir,
        check=True,
        capture_output=True,
        text=True,
    )

    # 8. Archive zip packaging (if requested)
    if archive_zip_path:
        zip_path = Path(archive_zip_path).resolve()
        zip_directory(target_dir, zip_path)

    return True, f"Vault '{project_name}' (profile={profile}) successfully spawned at {target_dir}"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Local Forge Vault Generator — Initialize a Standalone Derived Vault."
    )
    parser.add_argument("--target", required=True, type=Path, help="Target vault directory path")
    parser.add_argument("--project-name", default=None, help="Project name (default: target folder name)")
    parser.add_argument(
        "--profile",
        default="app-build",
        help="Vault profile from profiles/<name>/profile.json (default: 'app-build', software engineering)",
    )
    parser.add_argument("--source", default=None, type=Path, help="Parent generator vault root directory")
    parser.add_argument("--archive-zip", default=None, type=Path, help="Save a ZIP archive copy to this path")
    parser.add_argument(
        "--allow-existing",
        action="store_true",
        help="Allow initialization into a directory that already contains files (such as raw-kb/)",
    )
    parser.add_argument(
        "--allow-external",
        action="store_true",
        help="Explicit owner permission to write target/zip outside the vault (equivalent to VAULT_ALLOW_EXTERNAL)",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    raw_target = args.target
    validated_target, raw_err = _validate_raw_target_path(raw_target)
    if raw_err or validated_target is None:
        print(f"[!] Rejected: {raw_err}", file=sys.stderr)
        return 1
    target_dir = validated_target
    project_name = args.project_name or target_dir.name
    vault_source = args.source or Path(__file__).resolve().parent.parent
    source_root = vault_source.resolve()
    allowed_roots = [Path(p).resolve() for p in os.environ.get("VAULT_ALLOW_EXTERNAL", "").split(":") if p.strip()]

    def unauthorized_external(path: Path) -> bool:
        return (
            not path.is_relative_to(source_root)
            and not args.allow_external
            and not any(path.is_relative_to(root) for root in allowed_roots)
        )

    zip_path = args.archive_zip.resolve() if args.archive_zip else None
    if zip_path is not None and unauthorized_external(zip_path):
        print(f"[!] Rejected: zip '{zip_path}' is outside the vault without authorization (VAULT_ALLOW_EXTERNAL or --allow-external).", file=sys.stderr)
        return 1

    if zip_path is not None and (archive_err := archive_target_error(target_dir)):
        print(f"[!] Rejected: {archive_err}", file=sys.stderr)
        return 1

    if unauthorized_external(target_dir):
        if zip_path is None:
            print(
                f"[!] Rejected: target '{target_dir}' is outside the vault without explicit authorization.\n"
                "    Authorize via VAULT_ALLOW_EXTERNAL=<path> or --allow-external, or pass\n"
                f"    --archive-zip work/archive/{target_dir.name}.zip to export a ZIP without writing to target.",
                file=sys.stderr,
            )
            return 1
        # validate_target rejects in-vault targets, so the vault is staged in a private OS temp
        # dir that is deleted after zipping; only the (authorized) ZIP path is written.
        print(f"[*] Target '{target_dir}' is outside the vault: staging in a temporary directory; only the ZIP will be written.")
        with tempfile.TemporaryDirectory(prefix="carik-spawn-") as staging:
            success, msg = spawn_vault(
                target_dir=Path(staging) / target_dir.name,
                project_name=project_name,
                vault_source=vault_source,
                archive_zip_path=zip_path,
                profile=args.profile,
            )
        if success:
            msg = f"Vault '{project_name}' assembled in a temporary staging directory and cleaned up; target '{target_dir}' was not written"
    else:
        print(f"[*] Initializing vault '{project_name}' (profile: {args.profile}) at: {target_dir}...")
        success, msg = spawn_vault(
            target_dir=raw_target,
            project_name=project_name,
            vault_source=vault_source,
            archive_zip_path=zip_path,
            allow_existing=args.allow_existing,
            profile=args.profile,
        )

    if not success:
        print(f"[!] Failed: {msg}", file=sys.stderr)
        return 1
    print(f"[✓] {msg}")
    if zip_path is not None:
        print(f"[✓] Archive ZIP ready at: {zip_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
