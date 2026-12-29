#!/usr/bin/env python3
"""Validate and publish this vault's canonical portable skill store."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
import zipfile
import re
import sys
from pathlib import Path

from skill_store import (
    Diagnostic,
    SkillValidationError,
    classify_merged,
    ensure_runtime_link,
    load_manifest,
    publish_directory,
    scan_store,
    validate_skill_categories,
    validate_vault_target,
    require_harness_role,
)

BEGIN = "# >>> carik-vault skills (managed by sync-skills.py — do not edit) >>>"
END = "# <<< carik-vault skills <<<"
LEGACY_MARKERS = (
    (
        "# >>> file-over-app-harness vault skills (managed by sync-skills.py — do not edit) >>>",
        "# <<< file-over-app-harness vault skills <<<",
    ),
)


def vault_root() -> Path:
    return Path(__file__).resolve().parent.parent


def manifest_path(root: Path) -> Path:
    return root / ".agents" / "skills" / "manifest.json"


def build_codex_block(skill_paths: list[Path], disabled: set[str] = frozenset()) -> str:
    lines = [BEGIN]
    seen: set[Path] = set()
    for path in sorted(skill_paths):
        resolved = path.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        state = "false" if resolved.parent.name in disabled else "true"
        lines.extend(("[[skills.config]]", f'path = "{resolved}"', f"enabled = {state}", ""))
    lines.append(END)
    return "\n".join(lines)


SKILL_STANZA_NAME = re.compile(r"""^path\s*=\s*["'].*/\.agents/skills/([^/]+)/SKILL\.md["']\s*$""")


def strip_managed_block(text: str) -> str:
    result = text
    for begin, end in ((BEGIN, END), *LEGACY_MARKERS):
        while begin in result:
            head, _, rest = result.partition(begin)
            _, separator, tail = rest.partition(end)
            if not separator:
                raise ValueError("Codex config contains an unterminated managed skill block")
            result = (head.rstrip("\n") + "\n" + tail.lstrip("\n")).rstrip("\n")
    return result.rstrip("\n")


def drop_unmanaged_stanzas(text: str, owned: set[str]) -> str:
    """Remove loose `[[skills.config]]` stanzas for skills the managed block owns.

    A config written before the managed block existed registers skills as bare
    stanzas. Appending the block without removing those leaves two registrations
    under one name, and the runtime resolves the skill to whichever it reads
    first — so the duplicate is worse than the stale pointer it was meant to
    replace. A stanza for a name this vault does not own is left alone: it
    belongs to another vault and is not ours to unregister.
    """
    lines = text.split("\n")
    kept: list[str] = []
    index = 0
    while index < len(lines):
        if lines[index].strip() != "[[skills.config]]":
            kept.append(lines[index])
            index += 1
            continue
        end = index + 1
        while end < len(lines) and not lines[end].lstrip().startswith("["):
            end += 1
        stanza = lines[index:end]
        names = [
            match.group(1)
            for match in (SKILL_STANZA_NAME.match(line.strip()) for line in stanza)
            if match
        ]
        if not any(name in owned for name in names):
            kept.extend(stanza)
        index = end
    return "\n".join(kept).rstrip("\n")


def disabled_skills(text: str) -> set[str]:
    """Skill names the incoming config has switched off for this runtime.

    A name counts as disabled only when EVERY stanza declaring it says
    `enabled = false`; one enabled registration means the owner wants it on.
    Carrying this forward matters because the managed block rewrites the
    stanzas, and re-enabling a skill the owner turned off is a behaviour change
    that hides inside a diff full of relocated entries.
    """
    states: dict[str, list[bool]] = {}
    current: str | None = None
    for raw in text.split("\n"):
        line = raw.strip()
        match = SKILL_STANZA_NAME.match(line)
        if match:
            current = match.group(1)
        elif line.startswith("enabled") and current is not None:
            states.setdefault(current, []).append(line.split("=", 1)[1].strip() == "true")
            current = None
    return {name for name, flags in states.items() if flags and not any(flags)}


def apply_codex_block(text: str, skill_paths: list[Path]) -> str:
    owned = {path.parent.name for path in skill_paths}
    disabled = disabled_skills(text) & owned
    base = drop_unmanaged_stanzas(strip_managed_block(text), owned)
    return base + "\n\n" + build_codex_block(skill_paths, disabled) + "\n"


def print_diagnostics(diagnostics) -> int:
    errors = 0
    for item in diagnostics:
        print(f"{item.level.upper()} {item.code}: {item.path}: {item.message}")
        errors += item.level == "error"
    return errors


DESCRIPTION_BUDGET = 400


def skill_description(text: str) -> str:
    frontmatter = re.match(r'^---\n(.*?)\n---(?:\n|$)', text.replace('\r\n', '\n'), re.S)
    if not frontmatter:
        return ''
    fields = re.findall(r'^description:[ \t]*(.*?)(?=\n[A-Za-z_][A-Za-z0-9_-]*:|\Z)',
                        frontmatter.group(1), re.S | re.M)
    return fields[0].strip() if len(fields) == 1 else ''


def description_budget_errors(root: Path) -> int:
    """A skill whose frontmatter description exceeds a harness catalog's metadata budget is
    dropped from that catalog silently — the SKILL.md stays on disk, but the skill never
    fires. Observed threshold on one harness was ~505 chars; 400 keeps a margin. Full trigger
    text belongs in the body under `## Trigger reference`, not in the description."""
    errors = 0
    for path in sorted((root / ".agents" / "skills").glob("*/SKILL.md")):
        field = skill_description(path.read_text(encoding='utf-8'))
        value = re.sub(r"\s+", " ", re.sub(r"^\s*[>|][-+]?\s*", "", field)).strip()
        if len(value) > DESCRIPTION_BUDGET:
            print(
                f"ERROR description-budget: {path}: description is {len(value)} chars, "
                f"budget is {DESCRIPTION_BUDGET} — move the surplus to `## Trigger reference`"
            )
            errors += 1
    return errors


def check(
    root: Path,
    user_store: Path,
    claude_store: Path,
    canonical_root: Path | None = None,
) -> int:
    manifest = load_manifest(manifest_path(root))
    canonical = canonical_root
    try:
        project = scan_store(root / ".agents" / "skills", "harness", manifest)
        user = scan_store(user_store, "global", manifest)
        claude = scan_store(claude_store, "global", manifest)
        canonical_records = []
        canonical_diagnostics = []
        comparison_manifest = manifest
        if canonical is not None:
            require_harness_role(canonical)
            canonical_manifest = load_manifest(manifest_path(canonical))
            canonical_records = scan_store(canonical / ".agents" / "skills", "harness", canonical_manifest)
            comparison_manifest = {
                **manifest,
                "harness_owned": {
                    **manifest["harness_owned"],
                    **canonical_manifest["harness_owned"],
                },
                "retired": sorted(set(manifest.get("retired", [])) | set(canonical_manifest.get("retired", []))),
            }
            project_by_name = {record.name: record for record in project}
            canonical_by_name = {record.name: record for record in canonical_records}
            expected_names = {
                name
                for name, rule in canonical_manifest["harness_owned"].items()
                if rule.get("generated") == "universal"
                or (rule.get("generated") == "profile" and name in project_by_name)
            }
            for name, rule in sorted(canonical_manifest["harness_owned"].items()):
                if rule.get("generated") == "never" and name in project_by_name:
                    canonical_diagnostics.append(Diagnostic(
                        "error",
                        "harness-only-skill",
                        project_by_name[name].directory,
                        f"generated vault contains harness-only canonical skill: {name}",
                    ))
            for name in sorted(expected_names):
                canonical_record = canonical_by_name.get(name)
                project_record = project_by_name.get(name)
                if canonical_record is None:
                    raise SkillValidationError(f"canonical manifest declares missing skill: {name}")
                if project_record is None:
                    canonical_diagnostics.append(Diagnostic(
                        "error",
                        "missing-canonical-skill",
                        root / ".agents" / "skills" / name,
                        f"generated vault is missing canonical skill: {name}",
                    ))
                elif project_record.digest != canonical_record.digest:
                    canonical_diagnostics.append(Diagnostic(
                        "error",
                        "canonical-divergence",
                        project_record.directory,
                        f"{name} differs from canonical owner {canonical_record.directory}",
                    ))
    except SkillValidationError as error:
        print(f"ERROR invalid-skill: {error}")
        return 1
    diagnostics = (
        canonical_diagnostics
        + validate_skill_categories(root, manifest, project)
        + classify_merged(project, [*user, *claude], comparison_manifest)
    )
    errors = print_diagnostics(diagnostics)
    errors += description_budget_errors(root)
    canonical_suffix = f" canonical={canonical}" if canonical is not None else ""
    print(
        f"CHECK project={len(project)} canonical={len(canonical_records)} "
        f"user={len(user)} claude={len(claude)} errors={errors}{canonical_suffix}"
    )
    return 1 if errors else 0


def publish_user(
    root: Path,
    user_store: Path,
    claude_store: Path,
    apply: bool,
    selected_names: frozenset[str] | None = None,
) -> int:
    require_harness_role(root)
    manifest = load_manifest(manifest_path(root))
    project_store = root / ".agents" / "skills"
    scan_store(project_store, "harness", manifest)
    eligible = {
        name for name, rule in manifest["harness_owned"].items() if rule.get("publish_user") is True
    } | set(manifest.get("global_only", []))
    unknown = (selected_names or frozenset()) - eligible
    if unknown:
        raise SkillValidationError(f"skills not eligible for user publication: {', '.join(sorted(unknown))}")
    copies: list[tuple[Path, Path, tuple[str, ...]]] = []
    links: list[tuple[Path, Path]] = []
    for name, rule in sorted(manifest["harness_owned"].items()):
        if rule.get("publish_user") is True and (selected_names is None or name in selected_names):
            copies.append((project_store / name, user_store / name, tuple(rule.get("live_data", []))))
            links.append((claude_store / name, user_store / name))
    for name in manifest.get("global_only", []):
        if selected_names is not None and name not in selected_names:
            continue
        if (user_store / name).is_dir():
            links.append((claude_store / name, user_store / name))
    mode = "APPLY" if apply else "PREVIEW"
    print(f"{mode} publish-user operations={len(copies) + len(links)}")
    for source, destination, live_data in copies:
        changes = publish_directory(source, destination, live_data, apply=apply)
        if changes:
            print(f"  {source} -> {destination}: {len(changes)} changed file(s)")
            for relative in changes:
                print(f"    - {relative}")
    for link, target in links:
        for change in ensure_runtime_link(link, target, apply=apply):
            print(f"  link {link.parent}: {change}")
    return 0


def update_vault(
    root: Path,
    target: Path,
    apply: bool,
    preserve_target_metadata: bool = False,
    selected_names: frozenset[str] | None = None,
) -> int:
    require_harness_role(root)
    identity_errors = validate_vault_target(target)
    if identity_errors:
        return 1 if print_diagnostics(identity_errors) else 0
    manifest = load_manifest(manifest_path(root))
    target_store = target / ".agents" / "skills"
    existing = {p.name for p in target_store.iterdir() if p.is_dir()} if target_store.is_dir() else set()
    selected: list[tuple[str, dict]] = []
    for name, rule in sorted(manifest["harness_owned"].items()):
        distribution = rule.get("generated")
        if distribution == "universal" or (distribution == "profile" and name in existing):
            if selected_names is None or name in selected_names:
                selected.append((name, rule))
    eligible = {name for name, _ in selected}
    unknown = (selected_names or frozenset()) - eligible
    if unknown:
        raise SkillValidationError(f"skills not eligible for target update: {', '.join(sorted(unknown))}")
    mode = "APPLY" if apply else "PREVIEW"
    metadata_mode = "preserve-target" if preserve_target_metadata else "replace-from-source"
    print(f"{mode} update-vault target={target} skills={len(selected)} metadata={metadata_mode}")
    for name, rule in selected:
        source = root / ".agents" / "skills" / name
        destination = target_store / name
        changes = publish_directory(source, destination, tuple(rule.get("live_data", [])), apply=apply)
        if changes:
            print(f"  {name}: {len(changes)} changed file(s)")
    if apply and not preserve_target_metadata:
        for store_file in ("README.md", "manifest.json"):
            (target_store / store_file).write_bytes((root / ".agents" / "skills" / store_file).read_bytes())
    return 0


def codex_paths(root: Path, user_store: Path) -> list[Path]:
    manifest = load_manifest(manifest_path(root))
    paths = [user_store / name / "SKILL.md" for name, rule in manifest["harness_owned"].items() if rule.get("publish_user")]
    paths.extend(user_store / name / "SKILL.md" for name in manifest.get("global_only", []) if (user_store / name / "SKILL.md").is_file())
    return paths


def write_codex(config: Path, paths: list[Path], apply: bool) -> int:
    missing = [path for path in paths if not path.is_file()]
    if missing:
        print("ERROR Codex skill paths do not exist:")
        for path in missing:
            print(f"  - {path}")
        return 1
    if not config.is_file():
        print(f"ERROR codex config not found: {config}")
        return 1
    current = config.read_text(encoding="utf-8")
    result = apply_codex_block(current, paths)
    print(("APPLY" if apply else "PREVIEW") + f" codex paths={len(paths)} config={config}")
    if apply:
        config.with_suffix(config.suffix + ".sync-skills.bak").write_text(current, encoding="utf-8")
        config.write_text(result, encoding="utf-8")
    return 0


LEDGER = '.claude/skills/.carik-projection.json'
HASHED = 'lf-normalized-sha256'
RESERVED = {'synced', 'anthropic-skills', 'ship', 'steward'}


def digest(raw):
    if b'\0' not in raw:
        try:
            raw.decode('utf-8', errors='strict')
        except UnicodeDecodeError:
            pass
        else:
            raw = raw.replace(b'\r\n', b'\n')
    return hashlib.sha256(raw).hexdigest()


def local(root, relative):
    path = root
    for part in Path(relative).parts:
        if part == '..' or ':' in part or '/' in part or '\\' in part:
            raise ValueError(f'unsafe path: {relative}')
        path /= part
        if path.is_symlink() or getattr(path, 'is_junction', lambda: False)():
            raise ValueError(f'linked path: {path}')
    return path


def entries(folder):
    seen = set()
    for path in sorted(folder.iterdir()):
        key = path.name.casefold()
        if key in seen or path.name.rstrip(' .') != path.name:
            raise ValueError(f'nonportable or duplicate path: {path}')
        seen.add(key)
        yield path


def files(folder, *, plugin=False):
    result = {}
    def visit(directory, ignored=False):
        for item in entries(directory):
            local(directory, item.name)
            if ignored or item.name in ('__pycache__', '.DS_Store') or item.match('*.pyc') or item.match('test_*.py'):
                if item.is_dir():
                    visit(item, ignored=True)
                continue
            if plugin and (item.name.startswith('.') or item.name.casefold() in {'private', 'sessions', 'incidents', 'harness', 'openai.yaml'}):
                continue
            if item.is_dir():
                visit(item)
            elif item.is_file() and item.stat().st_nlink == 1:
                result[item.relative_to(folder).as_posix()] = item.read_bytes()
            else:
                raise ValueError(f'unsafe file: {item}')
    visit(folder)
    return result


def _is_profile_skill_link(path):
    """True only for a relative symlink to ../../profiles/<profile>/<substore>/skills/<own-name>."""
    if not path.is_symlink():
        return False
    parts = Path(os.readlink(path)).parts
    return (
        len(parts) == 7
        and parts[:2] == ('..', '..')
        and parts[2] == 'profiles'
        and bool(re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', parts[3]))
        and bool(re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', parts[4]))
        and parts[5] == 'skills'
        and parts[6] == path.name
    )


def canonical(root):
    base = local(root, '.agents/skills')
    skills = {}
    for path in entries(base):
        if _is_profile_skill_link(path):
            continue
        local(base, path.name)
        if path.is_dir() and local(path, 'SKILL.md').is_file():
            if not re.fullmatch('[a-z0-9][a-z0-9-]*', path.name) or path.name in RESERVED:
                raise ValueError(f'invalid or reserved skill: {path.name}')
            skills[path.name] = path
    if not skills:
        raise ValueError('empty canonical skill store')
    return skills


def release_date(root):
    release = local(root, '.agents/carik-release.json')
    if release.is_file():
        return json.loads(release.read_bytes()).get('built_date')
    factory = local(root, 'work/build/carik-manifest.json')
    if factory.is_file():
        y, m, d = json.loads(factory.read_bytes())['zip_timestamp'][:3]
        return f'{y:04}-{m:02}-{d:02}'
    return None


def main_projected(root):
    try:
        git = root / '.git'
        if git.is_symlink() or not git.is_file():
            return False
        match = re.fullmatch(r'gitdir: ([^\r\n]+)', git.read_text().strip())
        if not match:
            return False
        gitdir = root / match[1]
        common = (gitdir / 'commondir').read_text().strip()
        if not common or '\n' in common:
            return False
        directory = Path(os.path.abspath(gitdir / common))
        return directory.name == '.git' and (directory.parent / LEDGER).is_file()
    except (OSError, ValueError):
        return False


def legacy_links(adapter, source):
    if adapter.is_symlink():
        if source.is_dir() and adapter.resolve() == source:
            return [adapter]
        raise ValueError(f'foreign link: {adapter}')
    if not adapter.exists():
        return []
    local(adapter.parent, adapter.name)
    children = list(entries(adapter))
    if any(p.is_symlink() for p in children):
        if all(p.is_symlink() and p.resolve() == source / p.name and (source / p.name).exists() for p in children):
            return children
        raise ValueError(f'foreign or mixed links: {adapter}')
    return []


def reconcile(root, apply, check_only, exclude, include, clear, notes):
    base = local(root, '.claude')
    dst = base / 'skills'
    ledger = root / LEDGER
    commands = base / 'commands'
    skills = canonical(root)
    links = legacy_links(dst, root / '.agents/skills')
    obsolete = legacy_links(commands, root / '.agents/commands')
    if commands.exists() and not obsolete:
        raise ValueError('obsolete .claude/commands; review owner files')
    if check_only and (links or obsolete):
        raise ValueError('legacy Claude links require migration')
    existing = list(entries(dst)) if not links and dst.exists() else []
    old = None
    if not links and local(dst, ledger.name).exists():
        if not ledger.is_file() or ledger.stat().st_nlink != 1:
            raise ValueError('unsafe projection manifest')
        old = json.loads(ledger.read_bytes())
        if not isinstance(old, dict) or old.get('schema_version') != 1 or old.get('source_root') != '.agents/skills':
            raise ValueError('invalid projection manifest')
    manual = old is not None and old['digest_mode'] == 'unverified-manual'
    owned = old['skills'] if old else {}
    excluded = old.get('excluded_skills', []) if old else []
    if (not isinstance(excluded, list) or not isinstance(owned, list if manual else dict)
            or (old and not manual and old['digest_mode'] != HASHED)
            or any(not isinstance(n, str) or not re.fullmatch('[a-z0-9][a-z0-9-]*', n) for n in [*owned, *excluded])
            or len(set(owned) | set(excluded)) != len(owned) + len(excluded)):
        raise ValueError('invalid projection ownership')
    if set(exclude) - skills.keys() or set(include) - (skills.keys() | set(excluded)) or set(include) & set(exclude):
        raise ValueError('unknown or contradictory exclusion')
    excluded = ((set() if clear else set(excluded)) | set(exclude)) - set(include)
    actual = {}
    for path in existing:
        if path == ledger and path.name == ledger.name:
            continue
        if not path.is_dir() or path.name.casefold() == ledger.name:
            raise ValueError(f'unexpected projection entry: {path}')
        if path.name not in owned:
            if path.name.casefold() in skills.keys() | set(owned):
                raise ValueError(f'unmanaged projection under .claude/skills: {path.name}; run harness-aware fit')
            for parent, dirs, names in os.walk(path, onerror=lambda e: (_ for _ in ()).throw(e)):
                for child in dirs + names:
                    local(Path(parent), child)
            notes.append(f'INFO unmanaged host skills under .claude/skills: {path.name}')
            continue
        actual[path.name] = {n: digest(b) for n, b in files(path).items()}
    if not old and check_only:
        if dst.exists() and not notes:
            notes.append('INFO unmanaged host skills under .claude/skills')
        return
    data = {n: files(p) for n, p in skills.items() if n not in excluded or (manual and n in owned)}
    hashes = {n: {k: digest(v) for k, v in tree.items()} for n, tree in data.items()}
    if manual:
        if set(owned) - hashes.keys() or actual != {n: hashes[n] for n in owned}:
            raise ValueError('manual projection content drift; reconcile owner changes before upgrading')
        notes.append('WARN: the manifest lacks stored digests; re-run sync-skills.py --wire-project --apply to upgrade')
    elif actual != owned:
        raise ValueError('projection content drift; preserve and review local edits')
    desired = {n: tree for n, tree in hashes.items() if n not in excluded}
    if check_only:
        if desired != actual:
            raise ValueError('projection drift: canonical skills changed or retired')
        return
    manifest = dict(schema_version=1, source_root='.agents/skills', built_date=release_date(root),
                    digest_mode=HASHED, excluded_skills=sorted(excluded), skills=desired)
    for path in links + obsolete:
        notes.append(f'unlink legacy {path}')
        if apply:
            path.unlink()
    if apply and obsolete and commands.exists():
        commands.rmdir()
    for name in sorted(actual.keys() | desired.keys()):
        before, after = actual.get(name, {}), desired.get(name, {})
        if before == after:
            continue
        notes.append(f'update {name}' if after else f'prune {name}')
        if not apply:
            continue
        for rel in before.keys() - after.keys():
            path = dst / name / rel
            path.unlink()
            while path.parent != dst and not any(path.parent.iterdir()):
                path = path.parent
                path.rmdir()
        for rel, sha in after.items():
            if before.get(rel) != sha:
                path = dst / name / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data[name][rel])
    if apply and old != manifest:
        dst.mkdir(parents=True, exist_ok=True)
        stream = tempfile.NamedTemporaryFile(dir=dst, mode='w', encoding='utf-8', delete=False)
        try:
            with stream:
                json.dump(manifest, stream, indent=2, sort_keys=True)
                stream.write('\n')
            os.replace(stream.name, ledger)
        finally:
            Path(stream.name).unlink(missing_ok=True)


def wire_project(root, apply=False, check_only=False, json_output=False, exclude_skills=(), include_skills=(), clear_exclusions=False):
    notes = []
    error = False
    try:
        reconcile(root, apply, check_only, exclude_skills, include_skills, clear_exclusions, notes)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError) as exc:
        notes.append(f'ERROR wiring-conflict: {exc}')
        error = True
    if json_output:
        advisory = []
        if not (root / '.claude').is_symlink():
            present = not (root / '.claude/skills').is_symlink() and os.path.lexists(root / LEDGER)
            if present and error:
                advisory.append('Check Claude skill projection drift')
            if not present and main_projected(root):
                advisory.append('Main checkout has projected skills; fit this worktree separately')
            if os.path.lexists(root / '.claude/commands'):
                advisory.append('Review obsolete .claude/commands')
        print(json.dumps(dict(advisory=advisory, messages=notes, ok=not error)))
    else:
        for note in notes:
            print(note)
    return int(error)


def build_plugin(root, output, skill_set):
    skills = canonical(root)
    factory = local(root, 'work/build/carik-manifest.json')
    overrides = []
    plugin_exclude_paths = []
    version = None
    if skill_set == 'public':
        if local(root, '.agents/carik-release.json').exists():
            raise ValueError('public plugin requires a factory checkout')
        if not factory.is_file():
            raise ValueError('public plugin requires work/build/carik-manifest.json')
        spec = json.loads(factory.read_bytes())
        version = spec.get('release_version')
        if (type(spec.get('schema_version')) is not int or spec['schema_version'] != 1
                or not isinstance(version, str)
                or not re.fullmatch(r'(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}', version)):
            raise ValueError('invalid schema_version or release_version')
        skills = {name: skills[name] for name in spec['skills']}
        overrides = spec['skill_overrides']
        raw_excludes = spec.get('plugin_exclude_paths', [])
        if not isinstance(raw_excludes, list) or not all(isinstance(p, str) for p in raw_excludes):
            raise ValueError('plugin_exclude_paths must be a list of relative paths')
        for ep in raw_excludes:
            if (not ep or ep.startswith('/') or '\\' in ep
                    or '..' in ep.split('/') or not ep.startswith('skills/')):
                raise ValueError(f'invalid plugin_exclude_paths entry: {ep!r}')
        plugin_exclude_paths = raw_excludes
    payload = {f'skills/{name}/{rel}': raw for name, folder in skills.items()
               for rel, raw in files(folder, plugin=True).items()}
    if plugin_exclude_paths:
        def _is_plugin_excluded(key):
            for ep in plugin_exclude_paths:
                if ep.endswith('/'):
                    if key.startswith(ep):
                        return True
                elif key == ep:
                    return True
            return False
        payload = {k: v for k, v in payload.items() if not _is_plugin_excluded(k)}
    for entry in overrides:
        rel = entry['dst'].removeprefix('.agents/')
        if rel not in payload or entry['src'] != 'work/build/carik-source/' + entry['dst']:
            raise ValueError(f'unexpected override: {rel}')
        payload[rel] = local(root, entry['src']).read_bytes()
    for name, raw in payload.items():
        if name.endswith('/SKILL.md'):
            description = skill_description(raw.decode('utf-8'))
            if not description:
                raise ValueError(f'{name}: missing or ambiguous frontmatter description')
            if re.search(r'<[^>]+>', description):
                raise ValueError(f'{name}: description cannot contain XML tags')
    pairs = sorted((name, digest(raw)) for name, raw in payload.items())
    build_digest = digest(json.dumps(pairs).encode())[:7]
    if version is None:
        version = f'0.0.0-local.{build_digest}'
    payload['.claude-plugin/plugin.json'] = json.dumps(dict(name='carik-vault', version=version,
        description='Portable Carik Vault skills bundle for Claude Cowork.')).encode()
    parent = (root / output).parent.resolve()
    resolved_root = root.resolve()
    output = local(resolved_root, parent.relative_to(resolved_root) / output.name)
    if output.suffix != '.zip' or output.name == 'carik-vault-release.zip':
        raise ValueError('choose a separate local plugin .zip')
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        archive = Path(tmp) / 'plugin.zip'
        with zipfile.ZipFile(archive, 'w') as z:
            for name, raw in sorted(payload.items()):
                info = zipfile.ZipInfo(name, (2026, 12, 2, 0, 0, 0))
                info.create_system = 3
                info.external_attr = (0o100755 if name.endswith(('.sh', '.py')) else 0o100644) << 16
                z.writestr(info, raw, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
        archive.replace(output)
    print(f'{output} version={version} build_digest={build_digest} sha256={hashlib.sha256(output.read_bytes()).hexdigest()}')
    return 0


def self_test() -> int:
    paths = [Path("/tmp/a/SKILL.md"), Path("/tmp/b/SKILL.md")]
    sample = '[[skills.config]]\npath = "/keep/SKILL.md"\nenabled = false\n'
    once = apply_codex_block(sample, paths)
    assert apply_codex_block(once, paths) == once
    assert strip_managed_block(once).strip() == sample.strip()
    assert BEGIN in once and END in once
    # Legacy dual-stripping migration regression check
    legacy_begin, legacy_end = LEGACY_MARKERS[0]
    legacy_doc = (
        f'{sample}\n{legacy_begin}\n[[skills.config]]\npath = "/tmp/a/SKILL.md"\nenabled = true\n{legacy_end}\n'
    )
    migrated = apply_codex_block(legacy_doc, paths)
    assert legacy_begin not in migrated and legacy_end not in migrated
    assert BEGIN in migrated and END in migrated
    assert strip_managed_block(migrated).strip() == sample.strip()
    try:
        strip_managed_block(f"{sample}\n{legacy_begin}\n")
    except ValueError:
        pass
    else:
        raise AssertionError("unterminated legacy block must raise ValueError")
    print("SELF-TEST PASSED")
    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--check", action="store_true")
    action.add_argument("--publish-user", action="store_true")
    action.add_argument("--update-vault", type=Path)
    action.add_argument("--self-test", action="store_true")
    action.add_argument(
        "--wire-project",
        action="store_true",
        help="preview or apply vault-local Claude skill projection",
    )
    action.add_argument('--build-claude-plugin', type=Path, nargs='?', const=Path('work/build/carik-claude-plugin.zip'))
    parser.add_argument('--skill-set', choices=['public', 'all'], default='public')
    parser.add_argument('--check-only', action='store_true')
    parser.add_argument('--check-root', type=Path, help=argparse.SUPPRESS)
    parser.add_argument('--json', action='store_true')
    parser.add_argument('--exclude-skill', action='append', default=[])
    parser.add_argument('--include-skill', action='append', default=[])
    parser.add_argument('--clear-exclusions', action='store_true')
    parser.add_argument(
        "--skill",
        action="append",
        default=[],
        metavar="NAME",
        help="limit publication or target update to this skill; repeat for multiple skills",
    )
    parser.add_argument(
        "--preserve-target-metadata",
        action="store_true",
        help="with --update-vault, update skill directories without replacing target README.md or manifest.json",
    )
    parser.add_argument("--apply", action="store_true", help="authorize file publication")
    parser.add_argument("--apply-codex", action="store_true", help="authorize Codex config mutation")
    parser.add_argument("--codex-config", type=Path, default=Path.home() / ".codex" / "config.toml")
    parser.add_argument(
        "--canonical-root",
        type=Path,
        help="with --check in a generated vault, compare against the canonical harness store",
    )
    parser.add_argument("--dry-run", action="store_true", help="compatibility alias for the default preview mode")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    root = vault_root()
    user_store = Path.home() / ".agents" / "skills"
    claude_store = Path.home() / ".claude" / "skills"
    selected_names = frozenset(args.skill) if args.skill else None
    if selected_names is not None and not (args.publish_user or args.update_vault):
        print("ERROR --skill requires --publish-user or --update-vault")
        return 2
    if args.preserve_target_metadata and not args.update_vault:
        print("ERROR --preserve-target-metadata requires --update-vault")
        return 2
    if args.self_test:
        return self_test()
    if args.check_root:
        if not args.wire_project or not args.check_only:
            return 2
        root = args.check_root.resolve()
    if args.apply and (args.check_only or args.dry_run):
        return 2
    if args.build_claude_plugin:
        try:
            return build_plugin(root, args.build_claude_plugin, args.skill_set)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            print(f'ERROR plugin: {exc}')
            return 1
    if args.wire_project:
        return wire_project(root, args.apply, args.check_only, args.json, args.exclude_skill, args.include_skill, args.clear_exclusions)
    if not (args.publish_user or args.update_vault) and wire_project(root, check_only=True):
        return 1
    if args.check:
        canonical_root = args.canonical_root.resolve() if args.canonical_root else None
        return check(root, user_store, claude_store, canonical_root=canonical_root)
    if args.publish_user:
        if args.apply_codex and not args.apply:
            print("ERROR --apply-codex requires --apply so published paths exist before registration")
            return 2
        result = publish_user(
            root,
            user_store,
            claude_store,
            apply=args.apply,
            selected_names=selected_names,
        )
        if result or not args.apply_codex:
            return result
        return write_codex(args.codex_config, codex_paths(root, user_store), apply=True)
    if args.update_vault:
        return update_vault(
            root,
            args.update_vault.resolve(),
            apply=args.apply,
            preserve_target_metadata=args.preserve_target_metadata,
            selected_names=selected_names,
        )
    if args.apply or args.apply_codex:
        print("ERROR --apply and --apply-codex require --publish-user, --update-vault, or --wire-project")
        return 2
    canonical_root = args.canonical_root.resolve() if args.canonical_root else None
    return check(root, user_store, claude_store, canonical_root=canonical_root)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (SkillValidationError, ValueError) as error:
        print(f"ERROR {error}")
        sys.exit(1)
