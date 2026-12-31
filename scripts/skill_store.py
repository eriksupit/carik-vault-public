#!/usr/bin/env python3
"""Validate, compare, and publish Agent Skill directories without dependencies."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

NAME_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
MAX_DESCRIPTION_LENGTH = 1024
IDENTITY_FILES = ("app.json", "appearance.json", "core-plugins.json")
SKILL_CATEGORIES = frozenset({"behavior", "knowledge-work", "software-engineering"})


class SkillValidationError(ValueError):
    pass


@dataclass(frozen=True)
class SkillMetadata:
    name: str
    description: str


@dataclass(frozen=True)
class Diagnostic:
    level: str
    code: str
    path: Path
    message: str


@dataclass(frozen=True)
class SkillRecord:
    name: str
    directory: Path
    metadata: SkillMetadata
    digest: str
    live_digest: str
    owner: str


def _decode_quoted(value: str, path: Path) -> str:
    try:
        if value.startswith('"'):
            parsed = json.loads(value)
        else:
            if not value.endswith("'"):
                raise ValueError("unterminated single-quoted scalar")
            parsed = value[1:-1].replace("''", "'")
    except (ValueError, json.JSONDecodeError) as error:
        raise SkillValidationError(f"{path}: malformed quoted scalar: {error}") from error
    if not isinstance(parsed, str):
        raise SkillValidationError(f"{path}: routing field must be a string")
    return parsed


def _scalar(lines: list[str], index: int, raw: str, path: Path, field: str) -> tuple[str, int]:
    value = raw.strip()
    if value in {">", ">-", ">+", "|", "|-", "|+"}:
        chunks: list[str] = []
        cursor = index + 1
        while cursor < len(lines) and (lines[cursor].startswith((" ", "\t")) or not lines[cursor].strip()):
            line = lines[cursor]
            chunks.append(line[2:] if line.startswith("  ") else line.lstrip("\t"))
            cursor += 1
        if not chunks:
            raise SkillValidationError(f"{path}: {field} block scalar is empty")
        if value.startswith(">"):
            parsed = " ".join(part.strip() for part in chunks if part.strip())
        else:
            parsed = "\n".join(chunks)
        return parsed.rstrip("\n") if value.endswith("-") else parsed, cursor
    if value.startswith(("'", '"')):
        return _decode_quoted(value, path), index + 1
    # Plain scalar: YAML folds indented continuation lines into one value, joining
    # adjacent lines with a space and turning each blank line into a newline.
    parts = [value] if value else []
    cursor = index + 1
    while cursor < len(lines) and (lines[cursor].startswith((" ", "\t")) or not lines[cursor].strip()):
        parts.append(lines[cursor].strip())
        cursor += 1
    while parts and not parts[-1]:
        parts.pop()
    if not parts:
        raise SkillValidationError(f"{path}: {field} is empty")
    folded = ""
    for part in parts:
        if not part:
            folded += "\n"
        elif folded and not folded.endswith("\n"):
            folded += " " + part
        else:
            folded += part
    for part in parts:
        if ": " in part:
            raise SkillValidationError(f"{path}: plain {field} contains an unquoted ': ' sequence")
        if " #" in part:
            raise SkillValidationError(f"{path}: plain {field} contains an unquoted comment")
    return folded, cursor


def parse_skill_metadata(path: Path) -> SkillMetadata:
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0] != "---":
        raise SkillValidationError(f"{path}: missing opening frontmatter delimiter")
    try:
        close = lines.index("---", 1)
    except ValueError as error:
        raise SkillValidationError(f"{path}: missing closing frontmatter delimiter") from error
    frontmatter = lines[1:close]
    fields: dict[str, str] = {}
    index = 0
    while index < len(frontmatter):
        line = frontmatter[index]
        if not line.strip() or line.lstrip().startswith("#"):
            index += 1
            continue
        if line.startswith((" ", "\t")):
            index += 1
            continue
        match = re.match(r"^([A-Za-z0-9_-]+):(?:\s*(.*))?$", line)
        if not match:
            raise SkillValidationError(f"{path}: malformed frontmatter line {index + 2}: {line}")
        key, raw = match.group(1), match.group(2) or ""
        if key in {"name", "description"}:
            if key in fields:
                raise SkillValidationError(f"{path}: duplicate {key} field")
            fields[key], index = _scalar(frontmatter, index, raw, path, key)
        else:
            index += 1
    name = fields.get("name", "").strip()
    description = fields.get("description", "").strip()
    if not name:
        raise SkillValidationError(f"{path}: name is required")
    if not NAME_PATTERN.fullmatch(name):
        raise SkillValidationError(f"{path}: name must use lowercase letters, numbers, and single hyphens")
    if len(name) > 64:
        raise SkillValidationError(f"{path}: name exceeds 64 characters")
    if name != path.parent.name:
        raise SkillValidationError(f'{path}: name "{name}" does not match parent directory "{path.parent.name}"')
    if not description:
        raise SkillValidationError(f"{path}: description is required")
    if len(description) > MAX_DESCRIPTION_LENGTH:
        raise SkillValidationError(f"{path}: description exceeds 1024 characters ({len(description)})")
    return SkillMetadata(name=name, description=description)


def is_runtime_artifact(directory: Path, path: Path) -> bool:
    relative = path.relative_to(directory)
    return (
        "__pycache__" in relative.parts
        or path.suffix == ".pyc"
        or path.name == ".DS_Store"
    )


def implementation_digest(directory: Path, live_data: tuple[str, ...] = ()) -> str:
    excluded = set(live_data)
    for relative in excluded:
        candidate = Path(relative)
        if candidate.is_absolute() or ".." in candidate.parts or any(char in relative for char in "*?[]"):
            raise SkillValidationError(f"invalid live_data path: {relative}")
    digest = hashlib.sha256()
    for path in sorted(
        p for p in directory.rglob("*") if p.is_file() and not is_runtime_artifact(directory, p)
    ):
        relative_text = path.relative_to(directory).as_posix()
        if relative_text in excluded:
            continue
        relative = relative_text.encode("utf-8")
        data = path.read_bytes()
        digest.update(len(relative).to_bytes(8, "big"))
        digest.update(relative)
        digest.update(len(data).to_bytes(8, "big"))
        digest.update(data)
    return digest.hexdigest()


def directory_digest(directory: Path) -> str:
    return implementation_digest(directory)


def live_data_digest(directory: Path, live_data: tuple[str, ...]) -> str:
    digest = hashlib.sha256()
    for relative_text in sorted(live_data):
        path = directory / relative_text
        relative = relative_text.encode("utf-8")
        data = path.read_bytes() if path.is_file() else b"<missing>"
        digest.update(len(relative).to_bytes(8, "big"))
        digest.update(relative)
        digest.update(len(data).to_bytes(8, "big"))
        digest.update(data)
    return digest.hexdigest()


def store_role(root: Path) -> str:
    anchors = ("profiles/app-build/profile.json", "scripts/spawn_vault.py",
               "scripts/assemble_carik.py", "work/build/carik-manifest.json")
    if not all((root / path).is_file() for path in anchors):
        return "generated"
    release = root / ".agents/carik-release.json"
    if release.is_file():
        try:
            if json.loads(release.read_text(encoding="utf-8")).get("profile"):
                return "generated"
        except (OSError, ValueError, AttributeError):
            return "generated"
    return "harness"


def filter_profile_skills(manifest: dict, profile: str) -> dict:
    selected = {
        name: rule for name, rule in manifest["harness_owned"].items()
        if rule.get("generated") == "universal"
        or (rule.get("generated") == "profile" and profile in rule.get("profiles", []))
    }
    return {**manifest, "harness_owned": selected}


def require_harness_role(root: Path) -> None:
    if store_role(root) != "harness":
        raise SkillValidationError("publication must run from the canonical harness, not a generated snapshot")


def _reject_duplicate_json_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    obj: dict[str, object] = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate JSON key: {key!r}")
        obj[key] = value
    return obj


def load_manifest(path: Path) -> dict[str, Any]:
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_reject_duplicate_json_keys)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        raise SkillValidationError(f"{path}: invalid manifest: {error}") from error
    if manifest.get("schema_version") != 1 or not isinstance(manifest.get("harness_owned"), dict):
        raise SkillValidationError(f"{path}: unsupported manifest structure")
    return manifest


_SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def validate_retired_digests_map(
    manifest: dict[str, Any],
    target_path: Path,
) -> tuple[dict[str, tuple[str, ...]], list[Diagnostic]]:
    """Validate optional top-level retired_digests map in a skill manifest."""
    diagnostics: list[Diagnostic] = []
    parsed: dict[str, tuple[str, ...]] = {}
    if "retired_digests" not in manifest:
        return parsed, diagnostics
    raw = manifest.get("retired_digests")
    if not isinstance(raw, dict):
        diagnostics.append(
            Diagnostic("error", "invalid-retired-digests", target_path, "retired_digests must be a JSON object")
        )
        return parsed, diagnostics
    retired_raw = manifest.get("retired", [])
    retired_set = set(retired_raw) if isinstance(retired_raw, list) else set()
    harness_owned = manifest.get("harness_owned", {})
    harness_set = set(harness_owned.keys()) if isinstance(harness_owned, dict) else set()
    vault_owned_raw = manifest.get("vault_owned", [])
    vault_set = set(vault_owned_raw) if isinstance(vault_owned_raw, (list, dict)) else set()
    for slug, digests in sorted(raw.items()):
        if not isinstance(slug, str) or not _SLUG_RE.fullmatch(slug):
            diagnostics.append(
                Diagnostic("error", "invalid-retired-digests", target_path, f"invalid retired_digests slug: {slug!r}")
            )
            continue
        if slug not in retired_set:
            diagnostics.append(
                Diagnostic("error", "invalid-retired-digests", target_path, f"retired_digests slug {slug!r} is not listed in retired")
            )
        if slug in harness_set or slug in vault_set:
            diagnostics.append(
                Diagnostic("error", "invalid-retired-digests", target_path, f"retired_digests slug {slug!r} must not appear in harness_owned or vault_owned")
            )
        if not isinstance(digests, list) or not digests:
            diagnostics.append(
                Diagnostic("error", "invalid-retired-digests", target_path, f"retired_digests[{slug!r}] must be a non-empty list of SHA-256 hex strings")
            )
            continue
        seen_digests: list[str] = []
        seen_set: set[str] = set()
        valid_entry = True
        for item in digests:
            if not isinstance(item, str) or not _SHA256_RE.fullmatch(item):
                diagnostics.append(
                    Diagnostic("error", "invalid-retired-digests", target_path, f"retired_digests[{slug!r}] contains invalid SHA-256 digest: {item!r}")
                )
                valid_entry = False
            elif item in seen_set:
                diagnostics.append(
                    Diagnostic("error", "invalid-retired-digests", target_path, f"retired_digests[{slug!r}] contains duplicate digest: {item}")
                )
                valid_entry = False
            else:
                seen_set.add(item)
                seen_digests.append(item)
        if valid_entry:
            parsed[slug] = tuple(seen_digests)
    return parsed, diagnostics


def parse_agents_skill_roster(agents_path: Path) -> tuple[set[str], list[str]]:
    """Extract backticked skill names under `## 3. Active Skill Roster` in AGENTS.md.

    Returns (unique_names, duplicate_names).
    """
    if not agents_path.is_file():
        return set(), []
    text = agents_path.read_text(encoding="utf-8")
    m = re.search(r"^##\s+3\.\s+Active Skill Roster\b.*$", text, re.MULTILINE)
    if not m:
        return set(), []
    tail = text[m.end() :]
    next_h2 = re.search(r"^##\s+", tail, re.MULTILINE)
    section = tail[: next_h2.start()] if next_h2 else tail
    seen: set[str] = set()
    dups: list[str] = []
    for line in section.splitlines():
        if not line.lstrip().startswith("- "):
            continue
        for token in re.findall(r"`([a-z0-9]+(?:-[a-z0-9]+)*)`", line):
            if token in seen:
                dups.append(token)
            seen.add(token)
    return seen, dups


def validate_skill_categories(
    root: Path,
    manifest: dict[str, Any],
    project: list[SkillRecord],
) -> list[Diagnostic]:
    """Validate 3-category skill classification and exact-set roster coverage.

    - In canonical harness vaults (`store_role(root) == "harness"`), `category` is required on
      every `harness_owned` skill and exact-set coverage is enforced across:
      (1) 49 factory skills: `AGENTS.md §3 == installed */SKILL.md == factory manifest.json`;
      (2) 39 participant skills (when `work/build/carik-source/.agents/skills/manifest.json` and
          `work/build/carik-manifest.json` exist): `carik-source manifest.json == carik-manifest.json`
          subset of factory with identical categories (whenever participant manifest declares categories).
    - In older/custom generated vaults where no skill declares `category`, remains backward-compatible;
      if any skill declares `category` or `secondary_categories`, validates every declared entry strictly.
    """
    diagnostics: list[Diagnostic] = []
    mpath = root / ".agents" / "skills" / "manifest.json"
    harness_owned = manifest.get("harness_owned", {})
    if not isinstance(harness_owned, dict):
        return diagnostics
    retired = set(manifest.get("retired", []))
    factory_digests, factory_digest_diags = validate_retired_digests_map(manifest, mpath)
    diagnostics.extend(factory_digest_diags)
    is_harness = store_role(root) == "harness"
    profile = None
    release = root / '.agents/carik-release.json'
    if not is_harness and release.is_file():
        try:
            if release.is_symlink():
                raise ValueError('Linked release metadata')
            profile = json.loads(release.read_bytes()).get('profile')
        except (OSError, ValueError, AttributeError) as exc:
            diagnostics.append(Diagnostic('error', 'invalid-release-metadata', release, str(exc)))

    def _validate_entry_categories(
        entry_name: str,
        rule_obj: object,
        target_path: Path,
        *,
        require_category: bool,
    ) -> None:
        if not isinstance(rule_obj, dict):
            diagnostics.append(
                Diagnostic("error", "invalid-skill-entry", target_path, f"{entry_name}: manifest entry must be a JSON object")
            )
            return
        cat = rule_obj.get("category")
        if cat is None:
            if require_category:
                diagnostics.append(Diagnostic("error", "missing-skill-category", target_path, f"{entry_name}: missing required category"))
        elif not isinstance(cat, str) or cat not in SKILL_CATEGORIES:
            diagnostics.append(
                Diagnostic(
                    "error",
                    "invalid-skill-category",
                    target_path,
                    f"{entry_name}: invalid category {cat!r} (must be one of {sorted(SKILL_CATEGORIES)})",
                )
            )
        if "secondary_categories" in rule_obj:
            sec = rule_obj["secondary_categories"]
            if not isinstance(sec, list):
                diagnostics.append(Diagnostic("error", "invalid-secondary-category", target_path, f"{entry_name}: secondary_categories must be a list"))
            else:
                seen_sec: set[str] = set()
                for item in sec:
                    if not isinstance(item, str) or item not in SKILL_CATEGORIES:
                        diagnostics.append(
                            Diagnostic("error", "invalid-secondary-category", target_path, f"{entry_name}: invalid secondary category {item!r}")
                        )
                    elif item == cat:
                        diagnostics.append(
                            Diagnostic("error", "invalid-secondary-category", target_path, f"{entry_name}: secondary_categories must not repeat primary category {cat!r}")
                        )
                    elif item in seen_sec:
                        diagnostics.append(
                            Diagnostic("error", "invalid-secondary-category", target_path, f"{entry_name}: duplicate secondary category {item!r}")
                        )
                    else:
                        seen_sec.add(item)

    # In canonical harness vaults, category is required on every skill.
    # Outside canonical harness (older/custom generated vaults), validate per-entry whenever declared
    # without forcing uncategorized legacy entries to fail.
    for name, rule in sorted(harness_owned.items()):
        _validate_entry_categories(name, rule, mpath, require_category=is_harness)
        if profile and isinstance(rule, dict) and rule.get('generated') == 'profile':
            profiles = rule.get('profiles')
            if not isinstance(profiles, list) or profile not in profiles:
                diagnostics.append(Diagnostic('error', 'skill-profile-mismatch', mpath,
                                              f'{name}: not available for release profile {profile}'))

    # Exact-set coverage check 1: manifest harness_owned == installed active */SKILL.md
    manifest_names = set(harness_owned.keys())
    disk_names = {r.name for r in project if r.owner != "retired"}
    missing_on_disk = sorted(manifest_names - disk_names)
    extra_on_disk = sorted(disk_names - manifest_names)
    if missing_on_disk:
        diagnostics.append(
            Diagnostic("error", "skill-roster-coverage-mismatch", mpath, f"manifest skills missing on disk: {', '.join(missing_on_disk)}")
        )
    if extra_on_disk:
        diagnostics.append(
            Diagnostic("error", "skill-roster-coverage-mismatch", mpath, f"disk skills missing from manifest: {', '.join(extra_on_disk)}")
        )

    if is_harness:
        agents_path = root / "AGENTS.md"
        if not agents_path.is_file():
            diagnostics.append(
                Diagnostic("error", "missing-canonical-file", agents_path, "canonical harness is missing AGENTS.md")
            )
        else:
            agents_names, agents_dups = parse_agents_skill_roster(agents_path)
            if agents_dups:
                diagnostics.append(
                    Diagnostic("error", "duplicate-roster-skill", agents_path, f"duplicate skill(s) in AGENTS.md §3: {', '.join(sorted(set(agents_dups)))}")
                )
            if agents_names != manifest_names:
                only_agents = sorted(agents_names - manifest_names)
                only_manifest = sorted(manifest_names - agents_names)
                detail = []
                if not agents_names:
                    detail.append("AGENTS.md §3 Active Skill Roster is empty or missing")
                if only_agents:
                    detail.append(f"only in AGENTS.md: {', '.join(only_agents)}")
                if only_manifest:
                    detail.append(f"only in manifest.json: {', '.join(only_manifest)}")
                diagnostics.append(
                    Diagnostic("error", "skill-roster-coverage-mismatch", agents_path, "; ".join(detail))
                )

        # Exact-set coverage check 2: participant set parity (fail-closed if canonical build/participant files missing)
        part_manifest_path = root / "work" / "build" / "carik-source" / ".agents" / "skills" / "manifest.json"
        carik_manifest_path = root / "work" / "build" / "carik-manifest.json"
        if not part_manifest_path.is_file():
            diagnostics.append(
                Diagnostic("error", "missing-canonical-file", part_manifest_path, "canonical harness is missing participant manifest.json")
            )
        if not carik_manifest_path.is_file():
            diagnostics.append(
                Diagnostic("error", "missing-canonical-file", carik_manifest_path, "canonical harness is missing work/build/carik-manifest.json")
            )
        if part_manifest_path.is_file() and carik_manifest_path.is_file():
            try:
                part_manifest = load_manifest(part_manifest_path)
                carik_cfg = json.loads(carik_manifest_path.read_text(encoding="utf-8"), object_pairs_hook=_reject_duplicate_json_keys)
            except (SkillValidationError, OSError, ValueError, json.JSONDecodeError) as exc:
                diagnostics.append(Diagnostic("error", "invalid-participant-manifest", part_manifest_path, str(exc)))
            else:
                part_owned = part_manifest.get("harness_owned", {})
                part_names = set(part_owned.keys()) if isinstance(part_owned, dict) else set()
                cfg_skills_raw = carik_cfg.get("skills", [])
                cfg_skills = set(cfg_skills_raw) if isinstance(cfg_skills_raw, list) else set()
                if len(cfg_skills) != len(cfg_skills_raw):
                    diagnostics.append(Diagnostic("error", "duplicate-participant-skill", carik_manifest_path, "duplicate skill in carik-manifest.json skills[]"))
                if part_names != cfg_skills:
                    diagnostics.append(
                        Diagnostic(
                            "error",
                            "participant-roster-mismatch",
                            part_manifest_path,
                            f"carik-source manifest != carik-manifest.json skills[] (diff={sorted(part_names ^ cfg_skills)})",
                        )
                    )
                unknown_in_factory = sorted(part_names - manifest_names)
                if unknown_in_factory:
                    diagnostics.append(
                        Diagnostic("error", "participant-roster-mismatch", part_manifest_path, f"participant skills absent from factory manifest: {', '.join(unknown_in_factory)}")
                    )
                for pname, prule in sorted(part_owned.items()):
                    _validate_entry_categories(pname, prule, part_manifest_path, require_category=True)
                    pcat = prule.get("category") if isinstance(prule, dict) else None
                    fcat = harness_owned.get(pname, {}).get("category") if isinstance(harness_owned.get(pname), dict) else None
                    if pcat in SKILL_CATEGORIES and fcat and pcat != fcat:
                        diagnostics.append(Diagnostic("error", "participant-category-mismatch", part_manifest_path, f"{pname}: participant category {pcat!r} != factory {fcat!r}"))
                    elif pcat == "software-engineering":
                        diagnostics.append(Diagnostic("error", "participant-category-mismatch", part_manifest_path, f"{pname}: software-engineering skill must not ship in public participant set"))
                part_digests, part_digest_diags = validate_retired_digests_map(part_manifest, part_manifest_path)
                diagnostics.extend(part_digest_diags)
                for pslug, pdigs in sorted(part_digests.items()):
                    fdigs = factory_digests.get(pslug)
                    if fdigs is None:
                        diagnostics.append(
                            Diagnostic("error", "retired-digest-mismatch", part_manifest_path, f"participant retired_digests slug {pslug!r} missing from factory manifest")
                        )
                    elif not set(pdigs).issubset(set(fdigs)):
                        extra = sorted(set(pdigs) - set(fdigs))
                        diagnostics.append(
                            Diagnostic("error", "retired-digest-mismatch", part_manifest_path, f"participant retired_digests[{pslug!r}] not a subset of factory digests (extra={extra})")
                        )

    for rname in sorted(retired):
        if rname in manifest_names:
            diagnostics.append(Diagnostic("error", "retired-in-harness-owned", mpath, f"retired skill {rname} must not appear in harness_owned"))

    return diagnostics


def _declared_owner(name: str, source_owner: str, manifest: dict[str, Any]) -> str:
    harness = manifest.get("harness_owned", {})
    global_only = set(manifest.get("global_only", []))
    retired = set(manifest.get("retired", []))
    if name in retired:
        return "retired"
    if name in harness:
        return "harness" if source_owner == "harness" else "harness-mirror"
    if name in global_only:
        if source_owner == "harness":
            raise SkillValidationError(f"global-only skill {name} must not exist in harness store")
        return "global-only"
    if source_owner == "harness":
        raise SkillValidationError(f"undeclared harness skill: {name}")
    return "global-unmanaged"


def scan_store(store: Path, owner: str, manifest: dict[str, Any]) -> list[SkillRecord]:
    records: list[SkillRecord] = []
    try:
        if not store.is_dir():
            return records
        entries = sorted(p for p in store.iterdir() if p.is_dir() and (p / "SKILL.md").is_file())
    except (PermissionError, OSError):
        return records
    retired = set(manifest.get("retired", []))
    for directory in entries:
        if directory.name in retired:
            metadata = SkillMetadata(directory.name, "retired active directory")
            records.append(SkillRecord(
                directory.name,
                directory,
                metadata,
                directory_digest(directory),
                live_data_digest(directory, ()),
                "retired",
            ))
            continue
        metadata = parse_skill_metadata(directory / "SKILL.md")
        declared = _declared_owner(metadata.name, owner, manifest)
        rule = manifest.get("harness_owned", {}).get(metadata.name, {})
        live_data = tuple(rule.get("live_data", [])) if isinstance(rule, dict) else ()
        records.append(SkillRecord(
            metadata.name,
            directory,
            metadata,
            implementation_digest(directory, live_data),
            live_data_digest(directory, live_data),
            declared,
        ))
    return records


def _publishes(name: str, manifest: dict[str, Any]) -> bool:
    """Does THIS vault publish `name` into the user-global stores?"""
    rule = manifest.get("harness_owned", {}).get(name, {})
    return isinstance(rule, dict) and rule.get("publish_user") is True


def classify_merged(project: list[SkillRecord], user: list[SkillRecord], manifest: dict[str, Any]) -> list[Diagnostic]:
    diagnostics: list[Diagnostic] = []
    retired = set(manifest.get("retired", []))
    combined: dict[str, list[SkillRecord]] = {}
    for record in project:
        combined.setdefault(record.name, []).append(record)
        if record.name in retired:
            diagnostics.append(Diagnostic("error", "retired-active-skill", record.directory, f"retired skill is active: {record.name}"))
    for record in user:
        combined.setdefault(record.name, []).append(record)
        if record.name in retired:
            diagnostics.append(Diagnostic(
                "info", "retired-global-skill", record.directory,
                f"retired project skill also exists in user-global store: {record.name}",
            ))
    for name, records in sorted(combined.items()):
        if name in retired:
            continue
        if len(records) < 2:
            continue
        first = records[0]
        for other in records[1:]:
            if first.digest == other.digest:
                diagnostics.append(Diagnostic("info", "identical-mirror", other.directory, f"{name} has identical immutable implementation"))
                if first.live_digest != other.live_digest:
                    diagnostics.append(Diagnostic("info", "live-data-divergence", other.directory, f"{name} has different declared live data"))
            elif _publishes(name, manifest):
                diagnostics.append(Diagnostic("error", "divergent-collision", other.directory, f"{name} differs from {first.directory}"))
            else:
                diagnostics.append(Diagnostic(
                    "info", "unpublished-divergence", other.directory,
                    f"{name} differs from {first.directory} (not published to user stores by this vault; ignoring)",
                ))
    return diagnostics


def validate_vault_target(root: Path) -> list[Diagnostic]:
    diagnostics: list[Diagnostic] = []
    for name in IDENTITY_FILES:
        path = root / ".obsidian" / name
        if not path.is_file():
            diagnostics.append(Diagnostic("error", "missing-vault-identity", path, "required Obsidian identity file is missing"))
            continue
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as error:
            diagnostics.append(Diagnostic("error", "invalid-vault-identity", path, str(error)))
            continue
        if not isinstance(value, dict):
            diagnostics.append(Diagnostic("error", "invalid-vault-identity", path, "identity JSON must contain an object"))
    return diagnostics


def _relative_files(directory: Path) -> dict[str, bytes]:
    return {
        p.relative_to(directory).as_posix(): p.read_bytes()
        for p in directory.rglob("*")
        if p.is_file() and not is_runtime_artifact(directory, p)
    }


def _resolve_publication_destination(destination: Path, source: Path, apply: bool) -> Path | None:
    """Publication must never dereference a symlink into a physical copy.

    A link already resolving to the source needs no publication; a link to another
    directory is written through, leaving the link itself intact; a dangling link is
    removed before a real directory takes its place. Returns None when there is
    nothing to publish.

    A destination that does not exist yet is a physical directory by design, because
    this function serves the store where skill content actually lives. A runtime
    discovery tree that holds links instead of content is NOT that store: publish to
    it with `ensure_runtime_link`, never with `publish_directory`.
    """
    if not destination.is_symlink():
        return destination
    resolved = destination.resolve()
    if not resolved.exists():
        if apply:
            destination.unlink()
        return destination
    if resolved == source.resolve():
        return None
    if not resolved.is_dir():
        raise SkillValidationError(
            f"publication destination {destination} links to a non-directory: {resolved}"
        )
    return resolved


def publish_directory(source: Path, destination: Path, live_data: tuple[str, ...], apply: bool) -> list[str]:
    resolved_destination = _resolve_publication_destination(destination, source, apply)
    if resolved_destination is None:
        return []
    destination = resolved_destination
    source_files = _relative_files(source)
    destination_files = _relative_files(destination) if destination.is_dir() else {}
    preserved_names = {name for name in live_data if name in destination_files}
    changes = sorted(
        name
        for name in source_files.keys() | destination_files.keys()
        if name not in preserved_names and source_files.get(name) != destination_files.get(name)
    )
    if not apply or not changes:
        return changes
    preserved = {name: destination_files[name] for name in live_data if name in destination_files}
    destination.parent.mkdir(parents=True, exist_ok=True)
    backup_root = destination.parent.parent / ".skill-sync-backups"
    with tempfile.TemporaryDirectory(prefix=f".{destination.name}-publish-") as temporary:
        staged = Path(temporary) / destination.name
        shutil.copytree(
            source,
            staged,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"),
        )
        for name, data in preserved.items():
            path = staged / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        parse_skill_metadata(staged / "SKILL.md")
        backup_root.mkdir(parents=True, exist_ok=True)
        backup = backup_root / destination.name
        if backup.exists():
            shutil.rmtree(backup)
        if destination.exists():
            backup_root.mkdir(parents=True, exist_ok=True)
            destination.rename(backup)
        try:
            shutil.copytree(staged, destination)
        except Exception:
            if destination.exists():
                shutil.rmtree(destination)
            if backup.exists():
                backup.rename(destination)
            raise
    return changes


def ensure_runtime_link(link: Path, target: Path, apply: bool) -> list[str]:
    """A runtime discovery tree holds links, never copies.

    `~/.claude/skills/<name>` exists so a runtime can find a skill whose content
    lives exactly once, under `~/.agents/skills/<name>`. Publishing a copy there is
    what reintroduces the physical duplication the store is built to avoid, so this
    ensures a relative link instead. A physical directory already standing in the
    link's place is converted only when it is byte-identical to the target, and is
    never deleted when it is not.
    """
    relative = os.path.relpath(target.resolve(), link.parent.resolve())
    if link.is_symlink():
        resolved = link.resolve()
        if resolved.exists() and resolved == target.resolve():
            return []
    elif link.exists():
        if not link.is_dir():
            raise SkillValidationError(f"runtime link path {link} is occupied by a file")
        if directory_digest(link) != directory_digest(target):
            raise SkillValidationError(
                f"runtime link path {link} holds a physical directory that differs from {target}"
            )
    change = [f"{link.name} -> {relative}"]
    if not apply:
        return change
    if link.is_symlink() or link.is_file():
        link.unlink()
    elif link.is_dir():
        shutil.rmtree(link)
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(relative, target_is_directory=True)
    return change
