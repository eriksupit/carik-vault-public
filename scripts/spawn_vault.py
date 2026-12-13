#!/usr/bin/env python3
"""Local Forge Vault Generator — Initialize a Standalone Derived Vault.

Crystallizes a clean, standalone Carik vault grounded in the CARIK-CHARTER.md
Dual Doctrine (File-Over-App and Reasoning-Over-Mechanic), supporting profiles
declared under `profiles/<name>/profile.json` (default: `app-build` for
deterministic software engineering).
"""

from __future__ import annotations

import argparse
import importlib.util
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
    vault_root = (vault_source or Path(__file__).resolve().parent.parent).resolve()
    target_dir = target_dir.resolve()
    today_str = today or date.today().isoformat()

    # 1. Validation
    if archive_zip_path and (archive_err := archive_target_error(target_dir)):
        return False, archive_err
    is_valid, err = validate_target(target_dir, vault_root, allow_existing=allow_existing)
    if not is_valid:
        return False, err or "Invalid target"

    templates_dir = vault_root / "templates" / "clean"
    profile_data, profile_dir, prof_err = load_profile(vault_root, profile)
    if prof_err or profile_data is None:
        return False, prof_err or f"Failed to load profile '{profile}'"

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
    for sname in (
        "prose_style_audit.py",
        "preview_artifact.py",
        "spawn_vault.py",
        "test_spawn_vault.py",
        "governance_store.py",
        "test_governance_store.py",
        "sync-skills.py",
        "skill_store.py",
        "verify_activation.py",
    ):
        src_s = vault_root / "scripts" / sname
        if src_s.is_file():
            shutil.copy2(src_s, scripts_dest / sname)

    # Preview stylesheet: copy from source if present, else generate via preview_artifact.py
    previews_dest = target_dir / ".agents" / "previews"
    src_preview_css = vault_root / ".agents" / "previews" / "style.css"
    if src_preview_css.is_file():
        previews_dest.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_preview_css, previews_dest / "style.css")
    else:
        preview_script = scripts_dest / "preview_artifact.py"
        if preview_script.is_file():
            spec = importlib.util.spec_from_file_location("_carik_preview_artifact", preview_script)
            if spec is not None and spec.loader is not None:
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                ensure_fn = getattr(mod, "ensure_preview_assets", None)
                if callable(ensure_fn):
                    ensure_fn(previews_dest)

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
        shutil.copytree(profiles_src, target_dir / "profiles", dirs_exist_ok=True, ignore=COPY_IGNORE)

    # 6. .agents/ structure
    agents_dir = target_dir / ".agents"
    agents_dir.mkdir(exist_ok=True)

    for subdir in ("skills", "commands", "hooks"):
        src_sub = vault_root / ".agents" / subdir
        if src_sub.is_dir():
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
    for obsolete_claude_dir in ("commands", "skills"):
        obs_path = target_dir / ".claude" / obsolete_claude_dir
        if obs_path.is_dir():
            shutil.rmtree(obs_path)

    # 6b. Profile release metadata for safe child vault updates (.agents/carik-release.json)
    copied_skills = sorted(
        d.name
        for d in (agents_dir / "skills").iterdir()
        if d.is_dir() and (d / "SKILL.md").is_file()
    ) if (agents_dir / "skills").is_dir() else []
    release_meta = {
        "schema_version": 1,
        "profile": profile,
        "upstream_repo": "https://github.com/eriksupit/carik-vault-public",
        "release_zip_url": "https://github.com/eriksupit/carik-vault-public/archive/refs/heads/main.zip",
        "built_date": today_str,
        "upstream_skills": copied_skills,
        "upstream_owned_paths": [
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
            ".codex/hooks.json",
            "profiles/",
            "scripts/",
            "writing-style/",
        ],
        "protected_user_paths": [
            "AGENTS.md",
            "README.md",
            "WORKFLOW.md",
            "CREATIVE-LAW.md",
            "MULAI-DARI-SINI.md",
            "CLAUDE.md",
            "SCOPE.md",
            "ATURAN-LOKAL.md",
            "PERSONA-PEMILIK.md",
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
            ".obsidian/",
        ] + ([".agents/Debt.md"] if profile == "app-build" else []),
    }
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
    target_dir = args.target.resolve()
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
            target_dir=target_dir,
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
