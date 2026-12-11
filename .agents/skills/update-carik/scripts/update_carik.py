#!/usr/bin/env python3
"""Optional fail-open updater for child Carik vaults.

Uses Python standard library only (zero external dependencies):
- Reads official Carik release package (ZIP, extracted release folder, or GitHub URL).
- Defaults to --dry-run (preview only, zero writes).
- With --apply, updates only upstream-owned files declared in .agents/carik-release.json,
  merges .agents/skills/manifest.json to preserve user custom skills, backs up overwritten
  files to a unique work/archive/update-backup-YYYY-MM-DD-HHMMSS[-N]/ (with added.txt), and never
  overwrites protected user paths.
- Rejects the whole update on symlinks or on writes to existing paths the target does not
  own; rolls back if a write fails.
- Seeds SEED_IF_MISSING files from the release only when the target lacks them.
"""
from __future__ import annotations

import argparse
import ast
import datetime as dt
import fnmatch
import hashlib
import json
import os
import shutil
import stat
import subprocess
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

DEFAULT_RELEASE_ZIP_URL = (
    "https://raw.githubusercontent.com/eriksupit/carik-vault-public/main/work/build/carik-vault-release.zip"
)
DEFAULT_APP_BUILD_ZIP_URL = (
    "https://github.com/eriksupit/carik-vault-public/archive/refs/heads/main.zip"
)

DEFAULT_PROTECTED_USER_PATHS = (
    "SCOPE.md",
    "PERSONA-PEMILIK.md",
    "ATURAN-LOKAL.md",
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
    ".agents/Incidents.md",
    ".agents/incidents/",
    ".agents/sessions/",
    ".agents/archive/",
    ".obsidian/",
)

APP_BUILD_UPSTREAM_OWNED_PATHS = (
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
)

APP_BUILD_EXCLUDE_PATTERNS = ("test_*.py", "__pycache__", "*.pyc", ".DS_Store", "openai.yaml", ".git")
APP_BUILD_EXCLUDE_PATHS = ("scripts/assemble_carik.py",)

# Protected continuity/asset files a migrated child vault may lack; copied only if absent.
SEED_IF_MISSING = ("SCOPE.md", ".agents/Memory.md", ".agents/Context.md", ".agents/Lessons.md", ".agents/SOUL.md")
APP_BUILD_SEED_IF_MISSING = (".agents/SOUL.md", ".agents/previews/style.css")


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
    if _matches_prefix(rel_posix, upstream_owned_paths):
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
    if rel_posix in APP_BUILD_EXCLUDE_PATHS:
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
    except OSError:
        return []
    return rules


def _check_dirty_git_tree(target_root: Path) -> list[str]:
    if not (target_root / ".git").exists():
        return []
    try:
        proc = subprocess.run(
            ["git", "-C", str(target_root), "status", "--porcelain"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode != 0:
            return []
        return [line for line in proc.stdout.splitlines() if line.strip()]
    except (OSError, subprocess.SubprocessError):
        return []


def _detect_target_profile(target_root: Path, profile_override: str | None) -> tuple[str, str | None, str | None]:
    """Return (resolved_profile, stored_profile, mismatch_reason)."""
    stored_profile: str | None = None
    local_meta = target_root / ".agents" / "carik-release.json"
    if local_meta.is_file():
        try:
            meta = json.loads(local_meta.read_text(encoding="utf-8"))
            prof = str(meta.get("profile", "")).strip()
            if prof:
                stored_profile = prof
        except (OSError, ValueError):
            pass

    if profile_override is not None:
        if profile_override not in ("public", "app-build"):
            raise ValueError(f"Unsupported profile: {profile_override!r}")
        return profile_override, stored_profile, None

    markers = _find_app_build_markers(target_root)
    if stored_profile == "public" and markers:
        return (
            "public",
            stored_profile,
            "profile-mismatch-markers: .agents/carik-release.json declares profile 'public', "
            f"but this vault contains app-build markers ({', '.join(markers)}). "
            "Refusing to downgrade an app-build vault with a public release; re-run with --profile app-build.",
        )
    if stored_profile:
        return stored_profile, stored_profile, None
    if markers:
        return "app-build", None, None
    return "public", None, None


def _synthesize_app_build_meta(release_root: Path) -> dict[str, Any]:
    built_date = dt.date.today().isoformat()
    manifest_file = release_root / "work" / "build" / "carik-manifest.json"
    if manifest_file.is_file():
        try:
            ts = json.loads(manifest_file.read_text(encoding="utf-8")).get("zip_timestamp")
            if isinstance(ts, list) and len(ts) >= 3:
                built_date = f"{int(ts[0]):04d}-{int(ts[1]):02d}-{int(ts[2]):02d}"
        except (OSError, ValueError, TypeError):
            pass
    skills_dir = release_root / ".agents" / "skills"
    upstream_skills = sorted(
        d.name
        for d in skills_dir.iterdir()
        if d.is_dir() and (d / "SKILL.md").is_file()
    ) if skills_dir.is_dir() else []
    return {
        "schema_version": 1,
        "profile": "app-build",
        "upstream_repo": "https://github.com/eriksupit/carik-vault-public",
        "release_zip_url": DEFAULT_APP_BUILD_ZIP_URL,
        "built_date": built_date,
        "upstream_skills": upstream_skills,
        "upstream_owned_paths": list(APP_BUILD_UPSTREAM_OWNED_PATHS),
        "protected_user_paths": list(APP_BUILD_PROTECTED_USER_PATHS),
    }


def _safe_extract_zip(zip_path: Path, dest_dir: Path) -> Path:
    dest_resolved = dest_dir.resolve()
    with zipfile.ZipFile(zip_path, "r") as zf:
        for info in zf.infolist():
            member_path = Path(info.filename)
            if member_path.is_absolute() or ".." in member_path.parts:
                raise ValueError(f"Unsafe path inside ZIP archive: {info.filename!r}")
            target = (dest_dir / member_path).resolve()
            target.relative_to(dest_resolved)
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as src_f, open(target, "wb") as dst_f:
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


def _download_github_zip(url: str, tmp_dir: Path) -> Path:
    parsed = urllib.parse.urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"Invalid release URL: {url!r}")
    zip_out = tmp_dir / "carik-vault-release.zip"
    req = urllib.request.Request(  # noqa: S310 - scheme limited to http(s) above
        url.strip(),
        headers={"User-Agent": "CarikVault-Updater/1.0 (+https://github.com/eriksupit/carik-vault-public)"},
    )
    with urllib.request.urlopen(req, timeout=20.0) as resp:  # noqa: S310 - scheme limited to http(s) above
        zip_out.write_bytes(resp.read())
    return zip_out


def _merge_skill_manifest(src_bytes: bytes, dst_path: Path, upstream_skills: set[str]) -> bytes:
    src_data = json.loads(src_bytes.decode("utf-8"))
    if not dst_path.is_file():
        return src_bytes
    try:
        dst_data = json.loads(dst_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return src_bytes

    merged_ho: dict[str, Any] = dict(src_data.get("harness_owned", {}))
    for skill_name, entry in dst_data.get("harness_owned", {}).items():
        if skill_name not in upstream_skills and skill_name not in merged_ho:
            merged_ho[skill_name] = entry

    merged = dict(src_data)
    merged["harness_owned"] = dict(sorted(merged_ho.items()))
    return (json.dumps(merged, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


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


def _has_symlink(target_root: Path, rel_posix: str) -> bool:
    cur = target_root
    for part in rel_posix.split("/"):
        cur = cur / part
        if cur.is_symlink():
            return True
    return False


def _ownership_drift(target_root: Path, rels: list[str], release_meta: dict[str, Any]) -> list[str]:
    """Existing target paths that the target's own metadata does not mark upstream-owned:
    planned writes, plus new ownership claims in the release metadata (even without files)."""
    meta_path = target_root / ".agents" / "carik-release.json"
    if not meta_path.is_file():
        return []
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"Target metadata {meta_path} is unreadable: {exc}") from exc
    owned = list(meta.get("upstream_owned_paths", []))
    skills = set(meta.get("upstream_skills", []))
    writes = [
        rel
        for rel in rels
        if rel not in SEED_IF_MISSING
        and rel not in APP_BUILD_SEED_IF_MISSING
        and rel != ".agents/carik-release.json"
        and os.path.lexists(target_root / rel)
        and not _is_upstream_allowed(rel, owned, skills, [])
    ]
    claimed_paths = [
        rule
        for rule in release_meta.get("upstream_owned_paths", [])
        if not _is_upstream_allowed(rule.rstrip("/"), owned, skills, [])
        and rule != ".agents/carik-release.json"
        and os.path.lexists(target_root / rule.rstrip("/"))
    ]
    claimed_skills = [
        f".agents/skills/{name}/"
        for name in release_meta.get("upstream_skills", [])
        if name not in skills and os.path.lexists(target_root / ".agents" / "skills" / name)
    ]
    return writes + [p for p in claimed_paths + claimed_skills if p not in writes]


def _apply_writes(
    target_root: Path, planned_writes: list[tuple[str, bytes, bool]], added: list[str], updated: list[str]
) -> tuple[str, str, str | None]:
    """Back up, then write. Returns (backup_dir, status, reason); restores the target on failure."""
    archive = target_root / "work" / "archive"
    rels = [p for p, _, _ in planned_writes] + ["work/archive/x"]
    new_dirs = {
        d for rel in rels for d in (target_root / rel).parents
        if target_root in d.parents and not d.exists()
    }
    backup_root: Path | None = None
    written: list[str] = []
    try:
        archive.mkdir(parents=True, exist_ok=True)
        name = "update-backup-" + dt.datetime.now().strftime("%Y-%m-%d-%H%M%S")
        candidate, n = archive / name, 1
        while True:
            try:
                candidate.mkdir(exist_ok=False)
                break
            except FileExistsError:
                n += 1
                candidate = archive / f"{name}-{n}"
        backup_root = candidate
        (backup_root / "added.txt").write_text("".join(p + "\n" for p in added), encoding="utf-8")
        for rel in updated:
            bkp = backup_root / rel
            bkp.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(target_root / rel, bkp)

        for rel, payload, is_exec in planned_writes:
            if _has_symlink(target_root, rel):
                raise OSError(f"Symlink appeared after preflight check: {rel}")
            dst = target_root / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            mode = 0o755 if is_exec else 0o644
            # O_NOFOLLOW is POSIX-only; on Windows the per-write symlink check above remains the guard.
            flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
            fd = os.open(dst, flags, mode)
            written.append(rel)
            with os.fdopen(fd, "wb") as fh:
                fh.write(payload)
            dst.chmod(mode)
    except Exception as exc:  # noqa: BLE001 - any failure here must roll back
        try:
            for rel in reversed(written):
                if _has_symlink(target_root, rel):
                    raise OSError(f"Symlink in rollback path: {rel}")
                if rel in updated:
                    shutil.copy2(backup_root / rel, target_root / rel)  # type: ignore[operator]
                else:
                    (target_root / rel).unlink(missing_ok=True)
            if backup_root is not None:
                shutil.rmtree(backup_root)
            for d in sorted(new_dirs, key=lambda p: len(p.parts), reverse=True):
                if d.exists() and not any(d.iterdir()):
                    d.rmdir()
        except Exception as rb_exc:  # noqa: BLE001 - report, keep the backup for manual recovery
            bkp_rel = backup_root.relative_to(target_root).as_posix() if backup_root else "(none)"
            return bkp_rel, "rollback_failed", (
                f"Write failed ({exc}) and automatic rollback failed ({rb_exc}). "
                f"Restore manually: copy files back from {bkp_rel}/ and delete files listed in {bkp_rel}/added.txt."
            )
        return "", "rolled_back", f"Write failed and target was restored: {exc}"
    return backup_root.relative_to(target_root).as_posix(), "applied", None


def _detect_user_custom_skills(target_root: Path, upstream_skills: set[str]) -> list[str]:
    skills_dir = target_root / ".agents" / "skills"
    if not skills_dir.is_dir():
        return []
    custom: list[str] = []
    for child in sorted(skills_dir.iterdir()):
        if child.is_dir() and (child / "SKILL.md").is_file() and child.name not in upstream_skills:
            custom.append(child.name)
    return custom


def run_update(
    target_root: Path,
    source_path: Path | None,
    from_github: bool,
    github_url: str | None,
    apply: bool,
    profile: str | None = None,
) -> dict[str, Any]:
    target_root = target_root.resolve()
    if not target_root.is_dir():
        raise FileNotFoundError(f"Target vault directory not found: {target_root}")

    target_profile, stored_profile, mismatch_reason = _detect_target_profile(target_root, profile)
    if mismatch_reason:
        return {
            "status": "rejected",
            "target": str(target_root),
            "target_profile": target_profile,
            "reason": mismatch_reason,
        }

    profile_correction = bool(profile is not None and stored_profile and stored_profile != target_profile)
    default_url = DEFAULT_APP_BUILD_ZIP_URL if target_profile == "app-build" else DEFAULT_RELEASE_ZIP_URL

    if not github_url:
        local_meta = target_root / ".agents" / "carik-release.json"
        if local_meta.is_file() and not profile_correction:
            try:
                github_url = json.loads(local_meta.read_text(encoding="utf-8")).get(
                    "release_zip_url", default_url
                )
            except (OSError, ValueError):
                github_url = default_url
        else:
            github_url = default_url

    with tempfile.TemporaryDirectory(prefix="carik-update-") as tmp:
        tmp_dir = Path(tmp)
        if from_github:
            downloaded = _download_github_zip(str(github_url), tmp_dir)
            release_root = _resolve_release_root(downloaded, tmp_dir)
            source_label = str(github_url)
        else:
            if source_path is None:
                raise ValueError("Provide --source <zip-or-folder> or --from-github.")
            release_root = _resolve_release_root(source_path.resolve(), tmp_dir)
            source_label = str(source_path.resolve())

        meta_file = release_root / ".agents" / "carik-release.json"
        synthesized_meta = False
        if meta_file.is_file():
            release_meta = json.loads(meta_file.read_text(encoding="utf-8"))
            release_profile = str(release_meta.get("profile", "public")).strip() or "public"
        elif _is_app_build_source_root(release_root):
            release_meta = _synthesize_app_build_meta(release_root)
            release_profile = "app-build"
            synthesized_meta = True
        else:
            raise FileNotFoundError("Release metadata .agents/carik-release.json not found in source package.")

        base = {
            "source": source_label,
            "target": str(target_root),
            "target_profile": target_profile,
            "release_profile": release_profile,
        }
        if target_profile != release_profile:
            return {
                **base,
                "status": "rejected",
                "reason": (
                    f"profile-mismatch: target vault profile is '{target_profile}' "
                    f"but release source profile is '{release_profile}'."
                ),
            }

        upstream_skills = set(release_meta.get("upstream_skills", []))
        upstream_owned_paths = list(release_meta.get("upstream_owned_paths", []))
        default_protected = (
            APP_BUILD_PROTECTED_USER_PATHS if release_profile == "app-build" else DEFAULT_PROTECTED_USER_PATHS
        )
        local_protected = _load_local_protected_paths(target_root)
        protected_user_paths = list(release_meta.get("protected_user_paths", default_protected)) + local_protected

        added: list[str] = []
        updated: list[str] = []
        unchanged: list[str] = []
        skipped_protected: list[str] = []
        protected_with_upstream_changes: list[str] = []

        planned_writes: list[tuple[str, bytes, bool]] = []
        symlinked: list[str] = [p for p in ("work", "work/archive") if _has_symlink(target_root, p)]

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
                if release_profile == "app-build" and _is_app_build_excluded(rel_posix):
                    continue
                if _has_symlink(target_root, rel_posix):
                    symlinked.append(rel_posix)
                    continue
                seed_set = SEED_IF_MISSING if release_profile == "public" else APP_BUILD_SEED_IF_MISSING
                if rel_posix in seed_set:
                    if os.path.lexists(target_root / rel_posix):
                        skipped_protected.append(rel_posix)
                        dst_existing = target_root / rel_posix
                        if dst_existing.is_file() and _sha256_bytes(dst_existing.read_bytes()) != _sha256_bytes(src_file.read_bytes()):
                            protected_with_upstream_changes.append(rel_posix)
                    else:
                        added.append(rel_posix)
                        planned_writes.append((rel_posix, src_file.read_bytes(), False))
                    continue
                if not _is_upstream_allowed(
                    rel_posix, upstream_owned_paths, upstream_skills, protected_user_paths
                ):
                    skipped_protected.append(rel_posix)
                    dst_existing = target_root / rel_posix
                    if dst_existing.is_file() and _sha256_bytes(dst_existing.read_bytes()) != _sha256_bytes(src_file.read_bytes()):
                        protected_with_upstream_changes.append(rel_posix)
                    continue

                dst_file = target_root / rel_posix
                src_bytes = src_file.read_bytes()
                if rel_posix == ".agents/skills/manifest.json":
                    src_bytes = _merge_skill_manifest(src_bytes, dst_file, upstream_skills)
                is_exec = bool(src_file.stat().st_mode & stat.S_IXUSR)

                if not dst_file.exists():
                    added.append(rel_posix)
                    planned_writes.append((rel_posix, src_bytes, is_exec))
                elif _sha256_bytes(dst_file.read_bytes()) != _sha256_bytes(src_bytes):
                    updated.append(rel_posix)
                    planned_writes.append((rel_posix, src_bytes, is_exec))
                else:
                    unchanged.append(rel_posix)

        if release_profile == "app-build":
            rel_css = ".agents/previews/style.css"
            if rel_css not in added and rel_css not in skipped_protected and rel_css not in symlinked:
                css_bytes = _extract_default_preview_css(release_root)
                if css_bytes is not None:
                    if _has_symlink(target_root, rel_css):
                        symlinked.append(rel_css)
                    elif os.path.lexists(target_root / rel_css):
                        skipped_protected.append(rel_css)
                        dst_existing = target_root / rel_css
                        if dst_existing.is_file() and _sha256_bytes(dst_existing.read_bytes()) != _sha256_bytes(css_bytes):
                            protected_with_upstream_changes.append(rel_css)
                    else:
                        added.append(rel_css)
                        planned_writes.append((rel_css, css_bytes, False))

        if synthesized_meta:
            rel_meta = ".agents/carik-release.json"
            if _has_symlink(target_root, rel_meta):
                symlinked.append(rel_meta)
            else:
                meta_bytes = (json.dumps(release_meta, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
                dst_meta = target_root / rel_meta
                if not dst_meta.exists():
                    added.append(rel_meta)
                    planned_writes.append((rel_meta, meta_bytes, False))
                elif _sha256_bytes(dst_meta.read_bytes()) != _sha256_bytes(meta_bytes):
                    updated.append(rel_meta)
                    planned_writes.append((rel_meta, meta_bytes, False))
                else:
                    unchanged.append(rel_meta)

        if symlinked:
            return {**base, "status": "rejected", "reason": "Target path traverses a symlink: " + ", ".join(symlinked)}

        drift = [] if profile_correction else _ownership_drift(target_root, [p for p, _, _ in planned_writes], release_meta)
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

        custom_skills = _detect_user_custom_skills(target_root, upstream_skills)
        dirty_git = _check_dirty_git_tree(target_root)
        backup_dir_rel: str | None = None

        if apply and planned_writes:
            backup_dir_rel, status, reason = _apply_writes(target_root, planned_writes, added, updated)
            if reason:
                return {**base, "status": status, "reason": reason, "backup_dir": backup_dir_rel or None}

        return {
            "status": "applied" if apply else "dry-run",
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
            },
            "added": added,
            "updated": updated,
            "preserved_user_skills": custom_skills,
            "local_protected_rules": local_protected,
            "skipped_protected": skipped_protected,
            "protected_with_upstream_changes": protected_with_upstream_changes,
            "dirty_git_warning": (
                f"Target vault has {len(dirty_git)} uncommitted Git path(s); commit or stash before --apply to keep diffs clean."
                if dirty_git
                else None
            ),
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fail-open updater for child Carik vaults.")
    parser.add_argument("--target", default=".", help="Path to child Carik vault root (default: .)")
    parser.add_argument("--source", default=None, help="Path to release ZIP, extracted folder, or app-build repo root.")
    parser.add_argument("--from-github", action="store_true", help="Download official release ZIP from GitHub.")
    parser.add_argument("--url", default=None, help="Override GitHub release ZIP URL.")
    parser.add_argument(
        "--profile",
        choices=("public", "app-build"),
        default=None,
        help="Override target vault profile detection (auto-detected from .agents/carik-release.json or profiles/app-build/).",
    )
    parser.add_argument("--apply", action="store_true", help="Apply update after previewing (default is dry-run).")
    args = parser.parse_args(argv)

    try:
        result = run_update(
            target_root=Path(args.target),
            source_path=Path(args.source) if args.source else None,
            from_github=bool(args.from_github),
            github_url=args.url,
            apply=bool(args.apply),
            profile=args.profile,
        )
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0 if result["status"] in ("dry-run", "applied") else 1
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, zipfile.BadZipFile) as exc:
        print(
            json.dumps(
                {
                    "status": "unavailable",
                    "reason": str(exc),
                    "fallback": "Use the Python-free primary path: download carik-vault-release.zip and copy only upstream-owned files after preview and backup.",
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
