"""Offline Carik release gates. No tag creation or publication; network only with --check-remote."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile
import zipfile
import zlib

if __package__:
    from . import assemble_carik, spawn_vault, sync_vendor_skills
else:
    import assemble_carik
    import spawn_vault
    import sync_vendor_skills

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = 'work/build/carik-manifest.json'
VAULT = 'carik-vault-release.zip'
PLUGIN = 'carik-claude-plugin.zip'
INDEX = 'carik-release-manifest.json'


def parse_version(value):
    if not isinstance(value, str) or not re.fullmatch(r'(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}', value):
        raise ValueError('version-malformed: expected ASCII MAJOR.MINOR.PATCH')
    return tuple(map(int, value.split('.')))


def json_object(raw):
    try:
        data = json.loads(raw)
    except (ValueError, UnicodeError) as exc:
        raise ValueError('invalid release JSON') from exc
    if not isinstance(data, dict):
        raise ValueError('expected release JSON object')
    return data


def validate_metadata(root, tag=None):
    spec = json_object((root / MANIFEST).read_bytes())
    if type(spec.get('schema_version')) is not int or spec['schema_version'] != 1:
        raise ValueError('schema-unsupported')
    version = spec.get('release_version', '')
    parse_version(version)
    if tag is not None and tag != 'v' + version:
        raise ValueError('tag mismatch')
    lines = (root / 'CHANGELOG.md').read_text(encoding='utf-8').splitlines()
    latest = next((line for line in lines if line.startswith('## [') and line != '## [Unreleased]'), '')
    if not re.fullmatch(r'## \[' + re.escape(version) + r'\] - [0-9]{4}-[0-9]{2}-[0-9]{2}', latest):
        raise ValueError('CHANGELOG.md latest heading mismatch')
    return version


def git(root, *args):
    return subprocess.check_output(['git', *args], cwd=root)


def check_runtime():
    """Mirror scripts/run_lane_a.py: byte-identical ZIPs need this exact runtime."""
    if (tuple(sys.version_info[:4]) != (3, 14, 4, 'final') or zlib.ZLIB_VERSION != '1.2.12'
            or zlib.ZLIB_RUNTIME_VERSION != '1.2.12'):
        raise ValueError('runtime-mismatch: requires Python 3.14.4 and compiled/runtime zlib 1.2.12')


def check_tag(root, tag, check_remote=False):
    ref = 'refs/tags/' + tag
    local = None
    # for-each-ref distinguishes an absent tag from a failed Git query.
    if ref in git(root, 'for-each-ref', '--format=%(refname)', ref).decode().splitlines():
        if git(root, 'cat-file', '-t', ref) != b'tag\n':
            raise ValueError('release tag must be annotated, not lightweight')
        subject = git(root, 'for-each-ref', '--format=%(contents:subject)', ref)
        if not subject.decode('utf-8', 'replace').strip():  # str.strip also drops Unicode spaces.
            raise ValueError('release tag message is empty')
        if git(root, 'rev-parse', '--verify', ref + '^{commit}') != git(root, 'rev-parse', 'HEAD'):
            raise ValueError('existing tag points to another commit')
        local = git(root, 'rev-parse', '--verify', ref).decode().strip()
    if check_remote:
        listed = git(root, 'ls-remote', '--tags', 'origin', ref).decode().splitlines()
        remote = {name: sha for sha, name in (line.split('\t', 1) for line in listed)}
        if ref in remote and remote[ref] != local:
            raise ValueError('origin tag conflicts with local tag')


def check_inputs(root):
    spec = json_object((root / MANIFEST).read_bytes())
    inputs = {MANIFEST, 'CHANGELOG.md', 'CREATIVE-LAW.md', 'CARIK-CHARTER.md', '.gitignore',
              'scripts', 'profiles', 'templates/clean', 'work/build/carik-source', 'writing-style',
              'raw-kb/SOURCES-TEMPLATE.md', 'handoff/README.md', 'docs/design/README.md',
              '.agents/Indonesian-Logic-Language.md', '.agents/SOUL.md',
              '.agents/ontology/README.md', '.agents/ontology/system',
              '.agents/skills', '.agents/commands', '.agents/hooks', '.agents/skills.json',
              '.agents/hooks.json', '.codex/hooks.json', '.claude/settings.json',
              '.claude/agents/carik-brain-read.md', '.claude/agents/carik-brain-write.md'}
    for group in ('files', 'dirs', 'skill_overrides'):
        inputs.update(item['src'] for item in spec[group])
    inputs.update('.agents/skills/' + name for name in spec['skills'])
    for name in inputs:
        if not name or Path(name).is_absolute() or '..' in Path(name).parts:
            raise ValueError(f'unsafe release input: {name}')
    status = git(root, '--literal-pathspecs', 'status', '--porcelain=v1', '-z', '--no-renames',
                 '--ignored', '--untracked-files=all', '--', *sorted(inputs))
    conflicts = sync_vendor_skills.occupied_reserved_conflicts(root)
    if conflicts:
        raise ValueError(f'dirty release input (occupied reserved slot): {conflicts[0]}')
    projections = None
    for record in status.split(b'\0'):
        if not record:
            continue
        raw_rel = os.fsdecode(record[3:])
        path = Path(raw_rel)
        if record[:2] == b'!!' and ('__pycache__' in path.parts or path.suffix == '.pyc' or path.name == '.DS_Store'):
            continue
        if record[:2] == b'!!' and not raw_rel.endswith('/') and path.parent == Path('.agents/skills'):
            if projections is None:
                projections = sync_vendor_skills.verified_links(root)
            if raw_rel in projections:
                continue
        raise ValueError(f'dirty release input: {path}')
    # Not release inputs, but untracked non-ignored files here are unreviewed release-adjacent state.
    adjacent = git(root, 'status', '--porcelain=v1', '-z', '--no-renames', '--untracked-files=all', '--',
                   '.obsidian', 'work/build', *(f':(exclude)work/build/.lane-a-sandbox/{owned}/'
                                                for owned in ('home', 'tmp', 'exports', 'fixtures')))
    for record in adjacent.split(b'\0'):
        if record[:2] == b'??':
            raise ValueError(f'untracked release-adjacent file: {os.fsdecode(record[3:])}')


def clean_export(root, dest, commit='HEAD'):
    dest.mkdir()
    with tarfile.open(fileobj=io.BytesIO(git(root, 'archive', '--format=tar', commit))) as archive:
        archive.extractall(dest, filter='data')
    probe = subprocess.run(['git', 'rev-parse', '--show-toplevel'], cwd=dest, capture_output=True)
    if not probe.returncode or b'not a git repository' not in probe.stderr.lower():
        raise ValueError('clean export not isolated from parent Git repository')


def verify_tracked_zip(root, dest, commit='HEAD'):
    path = 'work/build/' + VAULT
    if (dest / path).read_bytes() != git(root, 'show', commit + ':' + path):
        raise ValueError('tracked participant ZIP is stale')


def release_assets(version, commit_sha, archives, public_release_digest, public_updater_sha256,
                   app_build_release_digest):
    parse_version(version)
    if set(archives) != {VAULT, PLUGIN} or not re.fullmatch('[0-9a-f]{40}', commit_sha):
        raise ValueError('invalid archive set or commit')
    for digest in (public_release_digest, public_updater_sha256, app_build_release_digest):
        if not re.fullmatch('[0-9a-f]{64}', digest):
            raise ValueError('invalid release digest')
    meta = dict(release_version=version, tag='v'+version, commit_sha=commit_sha,
                public_release_digest=public_release_digest, public_updater_sha256=public_updater_sha256,
                app_build_release_digest=app_build_release_digest, assets={})
    assets = dict(archives)
    for name, data in archives.items():
        digest = hashlib.sha256(data).hexdigest()
        meta['assets'][name] = {'sha256': digest}
        assets[name+'.sha256'] = f'{digest}  {name}\n'.encode()
    assets[INDEX] = (json.dumps(meta, sort_keys=True, indent=2) + '\n').encode()
    return assets


def publication_plan(assets, existing):
    """Validate desired bytes and an offline snapshot before scheduling any upload."""
    meta = json_object(assets[INDEX])
    expected = release_assets(meta['release_version'], meta['commit_sha'],
                              {name: assets[name] for name in (VAULT, PLUGIN)},
                              meta['public_release_digest'], meta['public_updater_sha256'],
                              meta['app_build_release_digest'])
    if assets != expected:
        raise ValueError('checksum-mismatch')
    actions = []
    uploaded = {}
    if existing is None:
        actions.append('create-draft')
    else:
        uploaded = existing.get('assets')
        if (existing.get('tag') != meta['tag'] or existing.get('commit_sha') != meta['commit_sha']
                or type(existing.get('draft')) is not bool or not isinstance(uploaded, dict)
                or any(k not in assets or assets[k] != v for k, v in uploaded.items())):
            raise ValueError('same-version-conflict')
        if not existing['draft']:
            if uploaded != assets:
                raise ValueError('incomplete-release')
            return []
    actions.extend('upload:'+name for name in sorted(assets.keys() - uploaded.keys()))
    return actions + ['verify-all', 'publish']


def build_assets(export, version, commit_sha):
    """Derive the five authoritative assets from one isolated source tree."""
    build = export / 'work/build'
    # Builder logs go to stderr; stdout carries only the deterministic summary.
    subprocess.run([sys.executable, '-B', 'scripts/assemble_carik.py'], cwd=export, check=True,
                   stdout=sys.stderr)
    subprocess.run([sys.executable, '-B', 'scripts/sync-skills.py', '--build-claude-plugin',
                    str(build / PLUGIN), '--skill-set', 'public'], cwd=export, check=True, stdout=sys.stderr)
    archives = {name: (build / name).read_bytes() for name in (VAULT, PLUGIN)}
    updater = '.agents/skills/update-carik/scripts/update_carik.py'
    pinned = (build / 'carik-source' / updater).read_bytes()
    with zipfile.ZipFile(io.BytesIO(archives[VAULT])) as vault:
        meta = json_object(vault.read('carik-vault/.agents/carik-release.json'))
        if vault.read('carik-vault/' + updater) != pinned:
            raise ValueError('participant updater differs from pinned source')
    public_digest = assemble_carik.public_release_digest(build / 'carik', meta)
    if (meta['profile'] != 'public' or meta['release_version'] != version
            or meta['release_digest'] != public_digest):
        raise ValueError('public release identity mismatch')
    with zipfile.ZipFile(io.BytesIO(archives[PLUGIN])) as plugin:
        if (plugin.testzip() is not None or plugin.read(updater.removeprefix('.agents/')) != pinned
                or json_object(plugin.read('.claude-plugin/plugin.json'))['version'] != version):
            raise ValueError('Cowork release identity mismatch')
    manifest, digests = spawn_vault.profile_skills(export, 'app-build')
    app = spawn_vault.profile_release_metadata(export, 'app-build', manifest, digests, meta['built_date'])
    if app['release_version'] != version:
        raise ValueError('app-build release version mismatch')
    return release_assets(version, commit_sha, archives, public_digest,
                          hashlib.sha256(pinned).hexdigest(), app['release_digest'])


def check_snapshot(expected, assets_dir, existing_dir):
    """Compare every proposed byte, including the manifest and both checksum files."""
    assets = {p.name: p.read_bytes() for p in assets_dir.iterdir()}
    if assets != expected:
        raise ValueError('proposed assets differ from clean export')
    existing = None
    if existing_dir is not None:
        existing = json_object((existing_dir / 'release.json').read_bytes())
        existing['assets'] = {p.name: p.read_bytes() for p in (existing_dir / 'assets').iterdir()}
    return publication_plan(assets, existing)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check-release', action='store_true', required=True)
    parser.add_argument('--tag')
    parser.add_argument('--assets-dir', type=Path, help='directory of five proposed release assets')
    parser.add_argument('--existing-release', type=Path, help='offline release.json and assets/ directory')
    parser.add_argument('--check-remote', action='store_true',
                        help='also query origin for a conflicting release tag (network)')
    args = parser.parse_args()
    if args.existing_release and not args.assets_dir:
        parser.error('--existing-release requires --assets-dir')
    try:
        check_runtime()
        version = validate_metadata(ROOT, args.tag)
        check_inputs(ROOT)
        check_tag(ROOT, 'v'+version, args.check_remote)
        exports = ROOT / 'work/build/.lane-a-sandbox/exports'
        if exports.resolve() != exports or os.environ.get('EXPORTS') != str(exports):
            raise ValueError('run through scripts/run_lane_a.py')
        with tempfile.TemporaryDirectory(dir=exports) as tmp:
            dest = Path(tmp) / 'release'
            commit = git(ROOT, 'rev-parse', 'HEAD').decode().strip()
            clean_export(ROOT, dest, commit)
            validate_metadata(dest, 'v'+version)
            expected = build_assets(dest, version, commit)
            verify_tracked_zip(ROOT, dest, commit)
            if args.assets_dir:
                print(json.dumps(check_snapshot(expected, args.assets_dir, args.existing_release)))
            else:
                for name in sorted(expected):
                    print(f'{hashlib.sha256(expected[name]).hexdigest()}  {name}')
    except (ValueError, TypeError, KeyError, OSError, subprocess.CalledProcessError,
            tarfile.TarError, zipfile.BadZipFile) as exc:
        parser.exit(1, f'release preflight failed: {exc}\n')
    print(f'release_version={version} tag=v{version} tracked ZIP verified')


if __name__ == '__main__':
    main()
