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
from datetime import date
from pathlib import Path
from typing import Any

if __package__:
    from .skill_store import filter_profile_skills, implementation_digest
else:
    from skill_store import filter_profile_skills, implementation_digest

_BASE_COPY_IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store", "backup-*.zip")


def COPY_IGNORE(directory: str, names: list[str]) -> set[str]:
    """Ignore caches, OS metadata, private backups, and PERSONA-PEMILIK.md (any casing)."""
    ignored = set(_BASE_COPY_IGNORE(directory, names))
    for name in names:
        lower = name.lower()
        if lower == "persona-pemilik.md" or (lower.startswith("backup-") and lower.endswith(".zip")):
            ignored.add(name)
    return ignored

REQUIRED_OBSIDIAN_FILES = (
    "app.json",
    "appearance.json",
    "core-plugins.json",
)
STERILE_INCIDENTS_INDEX = "# Incidents\n\n## Active incidents\n\nNo active incidents.\n"
# The only scripts/ files an app-build child receives; every other factory script stays factory-only.
APP_BUILD_CHILD_RUNTIME_SCRIPTS = (
    "governance_store.py",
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
    policy = dict(schema_version=1, release_version=version, profile=profile,
                  upstream_skills=sorted(manifest['harness_owned']), vendor_skill_digests=digests,
                  retired_skills=sorted(manifest.get('retired', [])),
                  seed_files=['.agents/SOUL.md'] + (['.agents/Debt.md'] if app else []),
                  upstream_owned_paths=[
                      'CARIK-CHARTER.md', '.agents/carik-release.json', '.agents/commands/',
                      '.agents/hooks.json', '.agents/hooks/', '.agents/Indonesian-Logic-Language.md',
                      '.agents/skills/CARIK-SKILLS-FORMAT.md', '.agents/skills/README.md',
                      '.agents/skills/manifest.json', '.claude/settings.json',
                      *(APP_BUILD_CLAUDE_AGENT_FILES if app else ()),
                      *(['.agents/agent-sources/', '.agents/licenses/'] if app else []),
                      '.codex/hooks.json', 'profiles/', 'scripts/'],
                  protected_user_paths=[
                      'AGENTS.md', 'README.md', 'WORKFLOW.md', 'CREATIVE-LAW.md', 'MULAI-DARI-SINI.md',
                      'CLAUDE.md', 'SCOPE.md', 'ATURAN-LOKAL.md', 'PERSONA-PEMILIK.md', 'writing-style/', 'work/', 'notes/',
                      'raw-kb/', 'handoff/', 'docs/', '.agents/Memory.md', '.agents/memory/',
                      '.agents/Context.md', '.agents/Lessons.md', '.agents/SOUL.md', '.agents/update-protect.txt',
                      '.agents/Incidents.md', '.agents/archive/', '.agents/previews/', '.agents/sessions/',
                      '.agents/incidents/', '.agents/hooks/checks/', '.agents/approvals/', '.obsidian/']
                      + (['.agents/Debt.md'] if app else []))
    return dict(policy, built_date=built_date, upstream_repo='https://github.com/eriksupit/carik-vault-public',
                releases_api_url='https://api.github.com/repos/eriksupit/carik-vault-public/releases/latest',
                release_digest=profile_release_digest(root, policy, manifest))


def profile_release_digest(root, policy, manifest):
    vendor = 'profiles/app-build/vendor/'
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
    files = []
    for dest, source in sources.items():
        base = root / source
        if base.is_symlink() or not base.resolve().is_relative_to(root.resolve()):
            raise ValueError(f'Unsafe release source: {source}')
        for path in base.rglob('*') if source.endswith('/') else [base]:
            rel = dest + path.relative_to(base).as_posix() if path != base else dest
            folded = rel.casefold()
            if rel.startswith(vendor) or folded.startswith(('.agents/hooks/checks/', '.agents/approvals/')) or (
                    rel.startswith('scripts/') and rel[len('scripts/'):] not in APP_BUILD_CHILD_RUNTIME_SCRIPTS):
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
