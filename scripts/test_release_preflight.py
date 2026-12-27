"""Offline Unit 0 contracts. Run with scripts/run_lane_a.py."""
import contextlib
import hashlib
import importlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zlib

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = 'work/build/carik-manifest.json'
PREFLIGHT = ROOT / 'scripts/release_preflight.py'
VAULT = 'carik-vault-release.zip'
PLUGIN = 'carik-claude-plugin.zip'
INDEX = 'carik-release-manifest.json'
# Fixture identity only; the live release version is read from the factory manifest.
TAG = 'v0.9.0'
HEADING = '## [0.9.0] - 2026-12-18\n'
GIT_ID = ('-c', 'user.name=Test', '-c', 'user.email=test@example.invalid')


class Baseline(unittest.TestCase):
    def test_live_release_metadata(self):
        self.assertTrue(PREFLIGHT.is_file(), 'Missing scripts/release_preflight.py --check-release')
        release = importlib.import_module('release_preflight')
        version = release.validate_metadata(ROOT)
        self.assertEqual(json.loads((ROOT / MANIFEST).read_bytes())['release_version'], version)
        release.validate_metadata(ROOT, 'v' + version)


class Contracts(unittest.TestCase):
    def setUp(self):
        self.api = importlib.import_module('release_preflight')

    def test_strict_version(self):
        parse = self.api.parse_version
        self.assertGreater(parse('0.10.0'), parse('0.9.9'))
        self.assertEqual(parse('10.0.12'), (10, 0, 12))
        for bad in (None, False, 1, 0.9, [], {}, '', '0.9', '0.9.0.1', 'v0.9.0', '0.9.0\n',
                    ' 0.9.0', '0.9.0 ', '00.9.0', '0.09.0', '0.9.00', '0.٩.0', '0.9.-1',
                    '0.9.0-rc1', '0.9.0+build'):
            with self.subTest(value=bad), self.assertRaises(ValueError):
                parse(bad)

    def test_publication(self):
        sha = 'a' * 40
        archives = {VAULT: b'participant', PLUGIN: b'plugin'}
        assets = self.api.release_assets('0.9.0', sha, archives, 'b' * 64, 'c' * 64, 'd' * 64)
        self.assertEqual(set(assets), {INDEX, VAULT, PLUGIN, VAULT+'.sha256', PLUGIN+'.sha256'})
        meta = json.loads(assets[INDEX])
        for key, value in dict(tag=TAG, release_version='0.9.0', commit_sha=sha,
                               public_release_digest='b'*64, public_updater_sha256='c'*64,
                               app_build_release_digest='d'*64).items():
            self.assertEqual(meta[key], value)
        for name, raw in archives.items():
            digest = hashlib.sha256(raw).hexdigest()
            self.assertEqual(assets[name], raw)
            self.assertEqual(meta['assets'][name]['sha256'], digest)
            self.assertEqual(assets[name+'.sha256'].decode().split()[0], digest)
        plan = self.api.publication_plan
        first = plan(assets, None)
        self.assertEqual(first[0], 'create-draft')
        self.assertCountEqual(first[1:-2], ['upload:'+name for name in assets])
        self.assertEqual(first[-2:], ['verify-all', 'publish'])
        existing = dict(tag=TAG, commit_sha=sha, draft=True, assets={INDEX: assets[INDEX]})
        resume = plan(assets, existing)
        self.assertCountEqual(resume[:-2], ['upload:'+name for name in assets if name != INDEX])
        self.assertEqual(resume[-2:], ['verify-all', 'publish'])
        complete = dict(existing, assets=assets, draft=False)
        self.assertEqual(plan(assets, complete), [])
        self.assertEqual(plan(assets, dict(complete, draft=True)), ['verify-all', 'publish'])
        with self.assertRaises(ValueError):
            plan(dict(assets, **{PLUGIN: b'wrong'}), None)
        for conflict in [dict(existing, commit_sha='e'*40), dict(existing, draft=False),
                         dict(existing, tag='v0.9.1'), *[dict(existing, assets={k: v+b'!'}) for k,v in assets.items()]]:
            with self.assertRaises(ValueError):
                plan(assets, conflict)
        for changed in [dict(archives, **{VAULT:b'changed'}), dict(archives, **{PLUGIN:b'changed'})]:
            with self.assertRaises(ValueError):
                plan(self.api.release_assets('0.9.0', sha, changed, 'b'*64, 'c'*64, 'd'*64), complete)


class Repository(unittest.TestCase):
    inputs = ['CREATIVE-LAW.md', MANIFEST, 'CHANGELOG.md', 'scripts/task.py',
              'scripts/assemble_carik.py', 'scripts/sync-skills.py', 'scripts/spawn_vault.py',
              'scripts/release_preflight.py', '.agents/hooks/guard.py', '.agents/skills/manifest.json',
              'profiles/app-build/template.md', 'templates/clean/item', '.gitignore',
              'raw-kb/SOURCES-TEMPLATE.md', 'handoff/README.md', 'docs/design/README.md',
              'scripts/preview_artifact.py', 'work/build/carik-source/extra', 'custom/file',
              'tree/nested/item', '.agents/skills/example/SKILL.md', 'overrides/example']

    def put(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def git(self, *args):
        return subprocess.check_output(['git', *args], cwd=self.root)

    def setUp(self):
        self.api = importlib.import_module('release_preflight')
        tmp = tempfile.TemporaryDirectory(dir=os.environ['FIXTURES'])
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.git('init', '-q')
        for name in self.inputs:
            self.put(name, 'original\n')
        self.put('.gitignore', '*.ignored\n.agents/previews/\n')
        self.put('CHANGELOG.md', HEADING + '\n## [0.8.0] - 2026-12-01\n')
        self.spec = dict(schema_version=1, release_version='0.9.0', skills=['example'],
                         files=[dict(src='custom/file', dst='custom/file')],
                         dirs=[dict(src='tree', dst='tree')],
                         skill_overrides=[dict(src='overrides/example', dst='.agents/skills/example/SKILL.md')])
        self.put(MANIFEST, json.dumps(self.spec))
        self.put('work/build/'+VAULT, 'tracked')
        self.put('.obsidian/appearance.json', '{}')
        self.git('add', '.')
        self.git(*GIT_ID, 'commit', '-qm', 'fixture')

    def run_main(self, *extra):
        exports = self.root / 'work/build/.lane-a-sandbox/exports'
        exports.mkdir(parents=True, exist_ok=True)
        out = io.StringIO()
        with (patch.object(self.api, 'ROOT', self.root),
              patch.dict(os.environ, EXPORTS=str(exports), GIT_CEILING_DIRECTORIES=str(exports.parent)),
              patch('sys.argv', [str(PREFLIGHT), '--check-release', '--tag', TAG, *extra]),
              contextlib.redirect_stdout(out)):
            self.api.main()
        return out.getvalue()

    def test_metadata(self):
        validate = self.api.validate_metadata
        self.assertEqual(validate(self.root, TAG), '0.9.0')
        with self.assertRaises(ValueError):
            validate(self.root, 'v0.9.1')
        for change in [dict(schema_version=v) for v in [True, 1.0, '1', 2]] + [dict(release_version='0.09.0')]:
            self.put(MANIFEST, json.dumps(self.spec | change))
            with self.assertRaises(ValueError):
                validate(self.root, TAG)
        self.put(MANIFEST, json.dumps(self.spec))
        self.put('CHANGELOG.md', '## [0.10.0] - 2026-12-19\n' + HEADING)
        with self.assertRaises(ValueError):
            validate(self.root, TAG)

    def test_check_release_ignores_generated_preview_css(self):
        css = '.agents/previews/style.css'
        self.put(css, 'local preview')
        self.git('check-ignore', '-q', css)
        with patch.object(self.api, 'build_assets', return_value={}):
            self.run_main()

    def test_release_summary_without_assets_dir(self):
        assets = self.api.release_assets('0.9.0', 'a' * 40, {VAULT: b'participant', PLUGIN: b'plugin'},
                                         'b' * 64, 'c' * 64, 'd' * 64)
        with patch.object(self.api, 'build_assets', return_value=assets) as build:
            first = self.run_main()
            second = self.run_main()
        self.assertEqual(build.call_count, 2)
        self.assertEqual(first, second)
        expected = [f'{hashlib.sha256(assets[n]).hexdigest()}  {n}' for n in sorted(assets)]
        self.assertEqual(first.splitlines(), expected + ['release_version=0.9.0 tag=v0.9.0 tracked ZIP verified'])
        self.assertEqual(sorted(line.split('  ')[1] for line in expected),
                         sorted([INDEX, VAULT, PLUGIN, VAULT + '.sha256', PLUGIN + '.sha256']))
        self.assertEqual(self.git('status', '--porcelain', '--untracked-files=all'), b'')
        self.assertEqual(list((self.root / 'work/build/.lane-a-sandbox/exports').iterdir()), [])

    def test_runtime_invariant(self):
        self.api.check_runtime()
        for owner, name, value in [(sys, 'version_info', (3, 14, 5, 'final', 0)),
                                   (sys, 'version_info', (3, 13, 4, 'final', 0)),
                                   (sys, 'version_info', (3, 14, 4, 'candidate', 1)),
                                   (zlib, 'ZLIB_VERSION', '1.3.1'),
                                   (zlib, 'ZLIB_RUNTIME_VERSION', '1.3.1')]:
            err = io.StringIO()
            with (self.subTest(**{name: value}), patch.object(owner, name, value),
                  patch.object(self.api, 'validate_metadata', side_effect=AssertionError('gate bypassed')),
                  contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as stop):
                self.run_main()  # EXPORTS is faked correctly; the runtime still fails closed first.
            self.assertEqual(stop.exception.code, 1)
            self.assertIn('runtime-mismatch', err.getvalue())

    def test_dirty_closure(self):
        check = self.api.check_inputs
        self.put('.obsidian/appearance.json', '{"theme": "local"}')
        check(self.root)
        for name in self.inputs:
            with self.subTest(path=name):
                path = self.root / name
                old = path.read_bytes()
                path.write_bytes(old + b' ')
                with self.assertRaises(ValueError):
                    check(self.root)
                path.write_bytes(old)
        self.put('scripts/task.py', 'staged')
        self.git('add', 'scripts/task.py')
        with self.assertRaises(ValueError):
            check(self.root)
        self.git('restore', '--staged', '--worktree', 'scripts/task.py')
        for name in ['scripts/new.py', 'profiles/app-build/new.ignored', 'tree/deep/new.ignored']:
            self.put(name, 'new')
            with self.assertRaises(ValueError):
                check(self.root)
            (self.root / name).unlink()
        check(self.root)

    def test_untracked_release_adjacent(self):
        check = self.api.check_inputs
        (self.root / '.git/info/exclude').write_text('work/build/atlas/\n')
        self.put('.gitignore', '*.ignored\n.agents/previews/\n.obsidian/workspace.json\n'
                 '.obsidian/cache/\nwork/build/carik/\nwork/build/carik-claude-plugin.zip\n')
        self.git('add', '.gitignore')
        self.git(*GIT_ID, 'commit', '-qm', 'ignore local state')
        for name in ['.obsidian/workspace.json', '.obsidian/cache/index', 'work/build/carik/README.md',
                     'work/build/atlas/build_atlas.py', 'work/build/' + PLUGIN,
                     *(f'work/build/.lane-a-sandbox/{owned}/x' for owned in ('home', 'tmp', 'exports', 'fixtures'))]:
            self.put(name, 'local')
        check(self.root)
        for name in ['.obsidian/plugins/new/main.js', '.obsidian/stray.json', 'work/build/stray.zip',
                     'work/build/atlas.extra/x', 'work/build/nested/new.md', 'work/build/.lane-a-sandbox/rogue',
                     'work/build/.lane-a-sandbox/homework/x', 'work/build/.lane-a-sandbox/dangling']:
            with self.subTest(path=name):
                if name.endswith('dangling'):
                    os.symlink('missing-target', self.root / name)
                else:
                    self.put(name, 'new')
                with self.assertRaisesRegex(ValueError, 'untracked release-adjacent'):
                    check(self.root)
                (self.root / name).unlink()
        check(self.root)

    def test_offline_release_snapshot(self):
        sha = self.git('rev-parse', 'HEAD').decode().strip()
        export = Path(os.environ['EXPORTS']) / 'snapshot'
        self.api.clean_export(ROOT, export)
        for rel in (MANIFEST, 'scripts/assemble_carik.py', 'scripts/sync-skills.py',
                    'scripts/spawn_vault.py', 'scripts/ontology_check.py',
                    'scripts/release_preflight.py', 'scripts/run_lane_a.py',
                    'work/build/carik-source/.gitignore', 'profiles/app-build/templates/.gitignore',
                    'work/build/carik-source/.agents/ontology/README.md'):
            if (ROOT / rel).is_file():
                (export / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / rel, export / rel)
        if (ROOT / '.agents/ontology/README.md').is_file():
            (export / '.agents/ontology').mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / '.agents/ontology/README.md', export / '.agents/ontology/README.md')
        if (ROOT / '.agents/ontology/system').is_dir():
            shutil.copytree(ROOT / '.agents/ontology/system', export / '.agents/ontology/system', dirs_exist_ok=True)
        for prefix in ('', 'work/build/carik-source/'):
            folder = prefix + '.agents/skills/update-carik'
            shutil.copytree(ROOT / folder, export / folder, dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
        version = self.api.validate_metadata(ROOT)
        with tempfile.TemporaryFile(dir=os.environ['TMPDIR']) as captured:
            saved = os.dup(1)
            try:
                os.dup2(captured.fileno(), 1)  # Child builders inherit fd 1; they must not write to it.
                assets = self.api.build_assets(export, version, sha)
            finally:
                os.dup2(saved, 1)
                os.close(saved)
            captured.seek(0)
            self.assertEqual(captured.read(), b'')
        self.assertEqual(assets[VAULT], (ROOT / 'work/build' / VAULT).read_bytes())
        identity = json.loads(assets[INDEX])
        desired = self.root / 'desired'
        desired.mkdir()
        for name, data in assets.items():
            (desired / name).write_bytes(data)
        existing = self.root / 'existing'
        self.put('existing/release.json', json.dumps(dict(tag='v' + version, commit_sha=sha, draft=True)))
        (existing / 'assets').mkdir()
        (existing / 'assets' / VAULT).write_bytes(assets[VAULT])
        actions = self.api.check_snapshot(assets, desired, existing)
        self.assertNotIn('upload:' + VAULT, actions)
        self.assertIn('upload:' + PLUGIN, actions)
        # Regenerate the checksums too: a self-consistent draft still has to match the export.
        fields = ('public_release_digest', 'public_updater_sha256', 'app_build_release_digest')
        for field in (*fields, VAULT, PLUGIN, 'non-zip'):
            with self.subTest(drift=field):
                archives = {key: assets[key] for key in (VAULT, PLUGIN)}
                hashes = {key: identity[key] for key in fields}
                if field in hashes:
                    hashes[field] = '0' * 64
                elif field == 'non-zip':
                    archives[PLUGIN] = b'not a zip'
                else:
                    archives[field] += b'drift'
                changed = self.api.release_assets(version, sha, archives, **hashes)
                for name, data in changed.items():
                    (desired / name).write_bytes(data)
                with self.assertRaisesRegex(ValueError, 'clean export'):
                    self.api.check_snapshot(assets, desired, None)
        for name, data in assets.items():
            (desired / name).write_bytes(data)
        self.put('existing/assets/' + VAULT, 'changed')
        with self.assertRaisesRegex(ValueError, 'same-version-conflict'):
            self.api.check_snapshot(assets, desired, existing)

    def test_tag_target(self):
        self.api.check_tag(self.root, TAG)
        self.git(*GIT_ID, 'tag', '-a', TAG, '-m', 'release', 'HEAD')
        self.api.check_tag(self.root, TAG)
        self.git(*GIT_ID, 'commit', '--allow-empty', '-qm', 'different target')
        with self.assertRaisesRegex(ValueError, 'another commit'):
            self.api.check_tag(self.root, TAG)

    def test_tag_kind_and_message(self):
        self.git('tag', TAG)
        with self.assertRaisesRegex(ValueError, 'lightweight'):
            self.api.check_tag(self.root, TAG)
        for message in ('', ' \n\t', '\u00a0', '\u3000\u2003'):
            with self.subTest(message=message):
                self.git(*GIT_ID, 'tag', '-f', '-a', '--cleanup=verbatim', TAG, '-m', message)
                self.assertEqual(self.git('cat-file', '-t', TAG), b'tag\n')
                with self.assertRaisesRegex(ValueError, 'message is empty'):
                    self.api.check_tag(self.root, TAG)
        self.git(*GIT_ID, 'tag', '-f', '-a', TAG, '-m', 'release')
        self.api.check_tag(self.root, TAG)

    def test_tag_remote(self):
        check = self.api.check_tag
        self.git('remote', 'add', 'origin', str(self.root / 'missing-origin.git'))
        check(self.root, TAG)  # Default stays offline: an unreachable origin is never queried.
        with self.assertRaises(subprocess.CalledProcessError):
            check(self.root, TAG, check_remote=True)
        with patch.object(self.api, 'build_assets', return_value={}):
            self.run_main()
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as stop:
                self.run_main('--check-remote')
        self.assertEqual(stop.exception.code, 1)
        origin = Path(tempfile.mkdtemp(dir=os.environ['FIXTURES'])) / 'origin.git'
        self.addCleanup(shutil.rmtree, origin.parent)
        subprocess.run(['git', 'init', '-q', '--bare', str(origin)], check=True)
        self.git('remote', 'set-url', 'origin', str(origin))
        check(self.root, TAG, check_remote=True)
        self.git(*GIT_ID, 'tag', '-a', TAG, '-m', 'release')
        check(self.root, TAG, check_remote=True)
        self.git('push', '-q', 'origin', 'refs/tags/' + TAG)
        check(self.root, TAG, check_remote=True)
        self.git(*GIT_ID, 'tag', '-f', '-a', TAG, '-m', 'retagged')
        check(self.root, TAG)
        with self.assertRaisesRegex(ValueError, 'origin tag conflicts'):
            check(self.root, TAG, check_remote=True)
        self.git('tag', '-d', TAG)
        check(self.root, TAG)
        with self.assertRaisesRegex(ValueError, 'origin tag conflicts'):
            check(self.root, TAG, check_remote=True)

    def test_clean_export(self):
        dest = Path(os.environ['EXPORTS']) / 'export-a'
        self.put('untracked', 'omit')
        self.api.clean_export(self.root, dest)
        self.assertFalse((dest / 'untracked').exists())
        self.assertEqual((dest / MANIFEST).read_bytes(), self.git('show', 'HEAD:'+MANIFEST))
        self.assertNotEqual(subprocess.run(['git','rev-parse','--show-toplevel'], cwd=dest,
                                          capture_output=True).returncode, 0)
        self.api.verify_tracked_zip(self.root, dest)
        (dest / 'work/build' / VAULT).write_bytes(b'stale')
        with self.assertRaises(ValueError):
            self.api.verify_tracked_zip(self.root, dest)

    def test_debt_0011_dirty_ontology_system_fails_check_inputs(self):
        self.put('.agents/ontology/system/harness/dirty.yaml', 'schema_version: 1\n')
        with self.assertRaisesRegex(ValueError, 'dirty release input'):
            self.api.check_inputs(self.root)
        (self.root / '.agents/ontology/system/harness/dirty.yaml').unlink()
        self.api.check_inputs(self.root)


if __name__ == '__main__':
    suite = unittest.TestSuite()
    for case in ([Baseline, Contracts, Repository] if PREFLIGHT.is_file() else [Baseline]):
        suite.addTests(unittest.defaultTestLoader.loadTestsFromTestCase(case))
    result = unittest.TextTestRunner().run(suite)
    raise SystemExit(int(not result.wasSuccessful() or bool(result.skipped)))
