"""Behaviour tests for update_carik.py. Run: python3 -m unittest test_update_carik.py -v"""
from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
import os
import subprocess
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import update_carik  # noqa: E402

SEEDS = ("SCOPE.md", ".agents/Memory.md", ".agents/Context.md", ".agents/Lessons.md")


def write(path: Path, text: str, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(mode)


def legacy_target(target):
    installed = target/update_carik.META
    if installed.exists():
        return
    app=bool(update_carik._find_app_build_markers(target))
    owned = ([r for r in update_carik.APP_BUILD_UPSTREAM_OWNED_PATHS if not r.startswith('.claude/agents/')] if app
             else ['AGENTS.md','scripts/',update_carik.META,'CARIK-CHARTER.md','.agents/skills/manifest.json'])
    write(installed,json.dumps(dict(schema_version=1,profile='app-build' if app else 'public',
          upstream_owned_paths=owned,upstream_skills=['harness-aware'] if app else ['alpha'])))


def snapshot(root: Path) -> dict[str, tuple]:
    """Every entry under root: files by hash and mode, dirs, and symlinks by target."""
    out: dict[str, tuple] = {}
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        for name in dirnames + filenames:
            p = Path(dirpath) / name
            rel = p.relative_to(root).as_posix()
            if rel == ".agents/.update.lock":
                continue
            if p.is_symlink():
                out[rel] = ("link", os.readlink(p))
            elif p.is_dir():
                out[rel] = ("dir",)
            else:
                out[rel] = ("file", hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mode & 0o777)
    return out


class UpdateCarikTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.release = self.make_release("rel", agents="AGENTS v2\n")
        self.target = self.root / "target"
        write(self.target / update_carik.META, json.dumps(dict(schema_version=1,profile='public',
              upstream_owned_paths=['AGENTS.md','scripts/',update_carik.META],upstream_skills=['alpha'])))
        write(self.target / "AGENTS.md", "AGENTS v1\n")
        write(self.target / "SOURCES.md", "local sources\n")
        write(self.target / "ATURAN-LOKAL.md", "local rules\n")
        write(self.target / ".agents/skills/local-skill/SKILL.md", "local skill\n")

    def make_release(self, name: str, agents: str, owned_extra=(), skills_extra=(), ship_extra=True) -> Path:
        rel = self.root / name
        meta = {
            "schema_version": 1,
            "upstream_skills": ["alpha", *skills_extra],
            "upstream_owned_paths": ["AGENTS.md", "scripts/", ".agents/carik-release.json", *owned_extra],
        }
        write(rel / ".agents/carik-release.json", json.dumps(meta))
        write(rel / "AGENTS.md", agents)
        write(rel / "scripts/tool.py", "print('tool')\n", 0o755)
        write(rel / ".agents/skills/alpha/SKILL.md", "alpha\n")
        write(rel / "ATURAN-LOKAL.md", "release rules must never land\n")
        write(rel / "raw-kb/SOURCES.md", "release sources must never land\n")
        write(rel / "handoff/HANDOFF.md", "never\n")
        for seed in SEEDS:
            write(rel / seed, f"template {seed}\n")
        if ship_extra:
            for extra in owned_extra:
                write(rel / extra, "package claims this\n")
            for skill in skills_extra:
                write(rel / ".agents/skills" / skill / "SKILL.md", "package claims this skill\n")
        return rel

    def checked_update(self, target, source, github, url, apply, profile=None):
        # Old policy fixtures model successive releases. Hash each synthetic projection
        # after the test has finished modifying its files, then replay its preview.
        installed = target / update_carik.META
        legacy_target(target)
        previous = json.loads(installed.read_bytes())
        major, minor, patch = (int(x) for x in previous.get("release_version", "0.9.0").split("."))
        incoming = f"{major}.{minor}.{patch + 1}"
        identity = (source,target)
        if not hasattr(self,'releases'):
            self.releases={}
        incoming = self.releases.setdefault(identity,incoming)
        meta = source / update_carik.META
        if meta.is_file():
            data = json.loads(meta.read_bytes())
            for key, default in dict(schema_version=1,profile='public',seed_files=[*SEEDS,'.agents/SOUL.md'],
                                     retired_skills=[],protected_user_paths=[],upstream_owned_paths=[],upstream_skills=[]).items():
                data.setdefault(key,default)
            data['release_version'] = incoming
            data['release_digest'] = update_carik.public_release_digest(source,data)
            write(meta,json.dumps(data))
        else:
            skills=source/'.agents/skills/manifest.json'
            if skills.is_file() and not (source/'profiles/app-build/vendor/skills').exists():
                roster=json.loads(skills.read_bytes())
                for skill in skills.parent.glob('*/SKILL.md'):
                    roster['harness_owned'].setdefault(skill.parent.name,{}).setdefault('generated','universal')
                write(skills,json.dumps(roster))
            spec = source / 'work/build/carik-manifest.json'
            data = json.loads(spec.read_bytes()) if spec.exists() else {}
            write(spec,json.dumps(dict(data,schema_version=1,release_version=incoming)))
        preview = update_carik.run_update(target,source,github,url,False,profile)
        if not apply:
            return preview
        return update_carik.run_update(target,source,github,url,True,profile,preview['plan_digest'] or '0'*64)

    def run_update(self, apply: bool = False, release: Path | None = None) -> dict:
        return self.checked_update(self.target, release or self.release, False, None, apply)

    def run_main(self, *args: str) -> tuple[int, dict]:
        if '--source' in args:
            src = Path(args[args.index('--source')+1])
            if src.is_dir():
                preview = self.checked_update(Path(args[args.index('--target')+1]),src,False,None,False)
                if '--apply' in args:
                    args = (*args,'--plan-digest',preview['plan_digest'] or '0'*64)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = update_carik.main(list(args))
        return code, json.loads(buf.getvalue())

    def vendor_source(self):
        root = Path(__file__).resolve().parents[4]
        source = self.root / 'vendor-source'
        def ignore(folder, names):
            # Local vendor symlinks are rebuilt explicitly by tests that exercise them.
            return [n for n in names if n == '__pycache__' or (Path(folder) / n).is_symlink()]
        for rel in ('profiles', 'scripts', '.agents/skills', '.agents/hooks', '.claude/agents', '.codex'):
            shutil.copytree(root / rel, source / rel, ignore=ignore)
        ont_src = root / '.agents/ontology'
        if ont_src.is_dir():
            def ignore_ont(folder, names):
                return [
                    n for n in names
                    if n in ('workspace', 'private', '__pycache__') or (Path(folder) / n).is_symlink()
                ]
            shutil.copytree(ont_src, source / '.agents/ontology', ignore=ignore_ont)
        for rel in ('.agents/hooks.json', '.claude/settings.json', 'CARIK-CHARTER.md', 'CREATIVE-LAW.md', 'AGENTS.md', 'WORKFLOW.md'):
            shutil.copy2(root / rel, source / rel)
        write(source/'work/build/carik-manifest.json',(root/'work/build/carik-manifest.json').read_text())
        return source

    def vendor_child(self):
        source = self.vendor_source()
        self.target = self.root / 'vendor-target'
        subprocess.run([sys.executable, '-B', str(source / 'scripts/spawn_vault.py'), '--target',
                        str(self.target), '--allow-external'], cwd=source, check=True, capture_output=True)
        self.release = source
        return source / 'profiles/app-build/vendor'

    def test_legacy_app_build_child_migrates_via_old_updater_then_converges(self):
        self.check_legacy_migration('unchanged')

    def test_legacy_migration_converges_across_release_drift(self):
        self.check_legacy_migration('changed')

    def test_legacy_migration_converges_without_raw_mirror(self):
        self.check_legacy_migration('missing')

    def check_legacy_migration(self, mirror):
        root = Path(__file__).resolve().parents[4]
        if not shutil.which('git') or subprocess.run(
                ['git', 'cat-file', '-e', 'c7a7db0^{commit}'], cwd=root, capture_output=True).returncode:
            self.skipTest('Legacy migration requires Git baseline c7a7db0 (unavailable in shallow clones)')
        legacy = self.root / 'legacy-factory'
        archive = subprocess.check_output(['git', 'archive', '--format=zip', 'c7a7db0'], cwd=root)
        with zipfile.ZipFile(io.BytesIO(archive)) as base:
            base.extractall(legacy)
        child = self.root / 'migrating'
        subprocess.run([sys.executable, '-B', 'scripts/spawn_vault.py', '--target', str(child),
                        '--allow-external'], cwd=legacy, check=True, capture_output=True)
        skills = child / '.agents/skills'
        kw = set('catch-up restate-goal plain-language reframe-problem sharpen-brief test-premise'.split())
        kw_excluded = kw - {'restate-goal'}
        raw = child / 'profiles/app-build/vendor'
        meta = child / '.agents/carik-release.json'
        expected = set(json.loads(meta.read_bytes())['upstream_skills'])
        self.assertEqual(len(expected), 43)
        self.assertFalse(kw & expected)
        expected = (expected - {'carik-guided-goal', 'goal'}) | {'guided-goal'}
        expected.update(json.loads((root / 'profiles/app-build/vendor/manifest.json').read_bytes())['skills'])
        expected.update(('skill-eval', 'restate-goal', 'discuss', 'create-presentation', 'task-dashboard'))

        # Legacy c7a7db0 child updater predates v1.3.0 retired_skill_digests; archive pre-v1.3.0 retired dirs before Hop 1.
        for _retired_slug in ('carik-guided-goal', 'goal'):
            shutil.rmtree(skills / _retired_slug, ignore_errors=True)

        source = self.vendor_source()

        def update():
            if (child/'profiles/app-build/vendor').exists() or (child/'.agents/skills/catch-up').exists() or 'release_version' in json.loads(meta.read_bytes()):
                result = self.checked_update(child,source,False,None,True)
                self.assertEqual(result['status'],'applied',result.get('reason'))
                return result
            proc = subprocess.run([sys.executable, '-B', '.agents/skills/update-carik/scripts/update_carik.py',
                                   '--source', str(source), '--apply'], cwd=child, capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout[:500])
            return json.loads(proc.stdout)

        update()
        self.assertTrue(raw.is_dir())
        self.assertTrue(all((skills / slug).is_dir() for slug in kw))
        self.assertTrue(kw <= set(json.loads(meta.read_bytes())['upstream_skills']))
        if mirror == 'missing':
            shutil.rmtree(raw)
        if mirror == 'changed':
            vendor = source / 'profiles/app-build/vendor'
            bro = vendor / 'skills/bro'
            old = (bro / 'SKILL.md').read_bytes()
            (bro / 'SKILL.md').write_bytes(old + b'\n')
            records = json.loads((vendor / 'manifest.json').read_bytes())
            records['skills']['bro']['post_filter_sha256'] = update_carik.implementation_digest(bro)
            write(vendor / 'manifest.json', json.dumps(records))
        grandchild = self.root / 'grandchild'
        result = {}
        for stage in ('legacy', 'converged'):
            with self.subTest(stage=stage):
                proc = subprocess.run([sys.executable, '-B', 'scripts/spawn_vault.py', '--target', str(grandchild),
                                       '--allow-external'], cwd=child, capture_output=True, text=True)
                self.assertEqual(proc.returncode, 1)
                self.assertNotIn('Traceback', proc.stderr)
                self.assertIn('consumer vaults without profiles/app-build/vendor/', proc.stdout + proc.stderr)
                self.assertFalse(grandchild.exists())
            if stage == 'legacy':
                result = update()
        actual = {p.parent.name for p in skills.glob('*/SKILL.md')}
        self.assertEqual(actual, expected)
        self.assertEqual(actual, set(json.loads((skills / 'manifest.json').read_bytes())['harness_owned']))
        self.assertEqual(actual, set(json.loads(meta.read_bytes())['upstream_skills']))
        self.assertFalse(actual & kw_excluded)
        self.assertIn('restate-goal', actual)
        self.assertFalse(raw.exists())
        backup = child / result['backup_dir']
        if mirror != 'missing':
            self.assertTrue((backup / 'profiles/app-build/vendor/manifest.json').is_file())
        if mirror == 'changed':
            prior = (backup / 'profiles/app-build/vendor/skills/bro/SKILL.md').read_bytes()
            self.assertEqual((skills / 'bro/SKILL.md').read_bytes(), prior + b'\n')
        check = subprocess.run([sys.executable, '-B', 'scripts/sync-skills.py', '--check'], cwd=child,
                               capture_output=True, text=True)
        self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
        self.assertIn('project=110', check.stdout)
        self.assertIn('errors=0', check.stdout)
        self.assertTrue(all((backup / '.agents/skills' / slug / 'SKILL.md').is_file() for slug in kw_excluded))
        self.assertFalse((backup / '.agents/skills/restate-goal/SKILL.md').exists())
        repeat = update()
        self.assertEqual((repeat['added'], repeat['updated'], repeat['retired_to_backup']), ([], [], []))

    def test_legacy_migration_rejects_protected_stale_mirror(self):
        vendor = self.vendor_child()
        meta = self.target / '.agents/carik-release.json'
        previous = json.loads(meta.read_bytes())
        previous.pop('vendor_skill_digests')
        write(meta, json.dumps(previous))
        raw = self.target / 'profiles/app-build/vendor'
        shutil.copytree(vendor, raw)
        write(raw / 'manifest.json', 'stale')
        write(self.target / '.agents/update-protect.txt', 'profiles/app-build/vendor/skills/bro/LICENSE\n')
        before = snapshot(self.target)
        for apply in (False, True):
            result = self.run_update(apply)
            self.assertEqual((result['status'], result['reason']), ('rejected', 'legacy-vendor-mirror-stale'))
            self.assertIn('profiles/app-build/vendor', result['recovery'])
            self.assertEqual(snapshot(self.target), before)

    def test_legacy_migration_refuses_modified_or_linked_copies(self):
        vendor = self.vendor_child()
        raw = self.target / 'profiles/app-build/vendor'
        shutil.copytree(vendor, raw)
        local = self.target / '.agents/skills/catch-up'
        shutil.copytree(self.release / '.agents/skills/catch-up', local)
        for file in (local / 'SKILL.md', raw / 'manifest.json'):
            original = file.read_bytes()
            file.write_bytes(original + b'local edit')
            before = snapshot(self.target)
            result = self.run_update(True)
            self.assertEqual(result['status'], 'rejected')
            self.assertIn('recovery', result)
            self.assertEqual(before, snapshot(self.target))
            file.write_bytes(original)
        (raw / 'extra-link').symlink_to(local)
        self.assertEqual(self.run_update(True)['status'], 'rejected')
        (raw / 'extra-link').unlink()
        self.assertEqual(self.run_update(True)['status'], 'applied')
        self.assertFalse(raw.exists())
        self.assertFalse(local.exists())

    def test_app_build_update_excludes_carik_only_kw_and_manifest_matches_disk(self):
        self.vendor_child()
        result = self.run_update(True)
        self.assertEqual(result['status'], 'applied', result.get('reason'))
        skills = self.target / '.agents/skills'
        names = {p.parent.name for p in skills.glob('*/SKILL.md')}
        self.assertEqual(names, set(json.loads((skills / 'manifest.json').read_bytes())['harness_owned']))
        self.assertEqual(len(names), 110)
        self.assertIn('guided-goal', names)
        self.assertIn('restate-goal', names)
        self.assertFalse(names.intersection('catch-up plain-language reframe-problem sharpen-brief test-premise'.split()))
        self.assertFalse((self.target / 'profiles/app-build/vendor').exists())

    def test_app_build_update_from_factory_with_vendor_links_keeps_owner_paths_and_child_scripts(self):
        source = self.vendor_source()
        for folder in (source / 'profiles/app-build/vendor/skills').iterdir():
            (source / '.agents/skills' / folder.name).symlink_to(
                Path('../../profiles/app-build/vendor/skills') / folder.name, target_is_directory=True)
        spec = source / 'work/build/carik-manifest.json'
        write(spec, json.dumps(dict(json.loads(spec.read_bytes()), release_version='0.9.1')))
        shutil.rmtree(source / '.agents/hooks/checks', ignore_errors=True)
        write(source / '.agents/hooks/Checks/private.py', 'factory only\n')
        self.target = self.root / 'linked-target'
        subprocess.run([sys.executable, '-B', str(source / 'scripts/spawn_vault.py'), '--target',
                        str(self.target), '--allow-external'], cwd=source, check=True, capture_output=True)
        owner = {'writing-style/gaya.md': 'owner style\n', '.agents/hooks/checks/custom_check.py': 'owner check\n',
                 '.agents/approvals/auth-1.json': '{"owner": true}\n'}
        for rel, text in owner.items():
            write(self.target / rel, text)
        result = self.run_update(True, source)
        self.assertEqual(result['status'], 'applied', result.get('reason'))
        self.assertEqual((result['prior_version'], result['incoming_version']), ('0.9.1', '0.9.2'))
        for rel, text in owner.items():
            self.assertEqual((self.target / rel).read_text(), text, rel)
        self.assertEqual([], [str(p) for p in self.target.rglob('private.py')])
        self.assertEqual([p.name for p in (self.target / '.agents/hooks').iterdir() if p.name.casefold() == 'checks'],
                         ['checks'])
        self.assertEqual([], [str(p) for p in self.target.rglob('*') if p.is_symlink()])
        runtime = set(update_carik.APP_BUILD_CHILD_RUNTIME_SCRIPTS)
        self.assertEqual({p.name for p in (self.target / 'scripts').iterdir()}, runtime)
        written = result['added'] + result['updated']
        self.assertEqual([], [p for p in written if p.casefold().startswith('.agents/hooks/checks/')
                              or (p.startswith('scripts/') and Path(p).name not in runtime)])
        self.assertEqual(json.loads((self.target / update_carik.META).read_bytes())['release_version'], '0.9.2')

    def test_protected_release_files_do_not_change_public_digest(self):
        root = Path(__file__).resolve().parents[4]
        loaded = []
        for name, path in (('sterile', 'work/build/carik-source/.agents/skills/update-carik/scripts/update_carik.py'),
                           ('assemble', 'scripts/assemble_carik.py')):
            spec = importlib.util.spec_from_file_location(f'digest_{name}', root / path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            loaded.append(module)
        sterile, assemble = loaded
        for index, folder in enumerate(('checks', 'Checks')):  # distinct dirs on case-insensitive volumes
            with self.subTest(folder=folder):
                release = self.make_release(f'protected-{index}', 'AGENTS v2\n', owned_extra=['.agents/hooks/'], ship_extra=False)
                write(release / '.agents/hooks/guard.py', 'guard\n', 0o755)
                meta = dict(json.loads((release / update_carik.META).read_bytes()), schema_version=1, profile='public',
                            release_version='0.9.2', seed_files=[*SEEDS], retired_skills=[],
                            protected_user_paths=['.agents/hooks/checks/', '.agents/approvals/'])
                meta['release_digest'] = update_carik.public_release_digest(release, meta)
                write(release / update_carik.META, json.dumps(meta))
                write(release / '.agents/hooks' / folder / 'custom_check.py', 'owner check\n')
                for digest in (update_carik.public_release_digest, sterile.public_release_digest,
                               assemble.public_release_digest):
                    self.assertEqual(digest(release, meta), meta['release_digest'], digest.__module__)
                for module in (update_carik, sterile):
                    target = shutil.copytree(self.target, self.root / f'protected-{index}-{module.__name__}')
                    result = module.run_update(target, release, False, None, False)
                    self.assertEqual(result['status'], 'dry-run', result.get('reason'))
                    self.assertIn('.agents/hooks/guard.py', result['added'])
                    self.assertEqual([], [p for p in result['added'] + result['updated']
                                          if p.casefold().startswith('.agents/hooks/checks/')])

    def test_owner_policy_paths_survive_public_update_in_both_updaters(self):
        sterile_path = Path(__file__).resolve().parents[4] / 'work/build/carik-source/.agents/skills/update-carik/scripts/update_carik.py'
        spec = importlib.util.spec_from_file_location('sterile_update_carik', sterile_path)
        sterile = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sterile)
        owner = {'writing-style/gaya.md': 'owner style\n', '.agents/hooks/checks/custom_check.py': 'owner check\n',
                 '.agents/approvals/auth-1.json': '{"owner": true}\n'}
        claims = ['writing-style/', '.agents/hooks/', '.agents/approvals/']
        for module in (update_carik, sterile):
            for rule in ('writing-style/', '.agents/hooks/checks/', '.agents/approvals/'):
                self.assertIn(rule, module.DEFAULT_PROTECTED_USER_PATHS)
            name = 'sterile' if module is sterile else 'factory'
            with self.subTest(updater=name), mock.patch.object(update_carik, 'run_update', module.run_update):
                target = self.root / f'owner-{name}'
                write(target / 'AGENTS.md', 'AGENTS v1\n')
                write(target / update_carik.META, json.dumps(dict(schema_version=1, profile='public', upstream_skills=['alpha'],
                      upstream_owned_paths=['AGENTS.md', 'scripts/', update_carik.META, *claims])))
                for rel, text in owner.items():
                    write(target / rel, text)
                previous = self.make_release(f'{name}-1', 'AGENTS v2\n', owned_extra=claims, ship_extra=False)
                first = self.checked_update(target, previous, False, None, True)
                self.assertEqual(first['status'], 'applied', first)
                release = self.make_release(f'{name}-2', 'AGENTS v3\n', owned_extra=claims, ship_extra=False)
                for rel in (*owner, '.agents/hooks/checks/factory_check.py', '.agents/approvals/auth-2.json'):
                    write(release / rel, 'release claims this\n')
                meta = json.loads((release / update_carik.META).read_text())
                write(release / update_carik.META, json.dumps(dict(meta, protected_user_paths=[])))
                for apply in (False, True):
                    result = self.checked_update(target, release, False, None, apply)
                    self.assertEqual(result['status'], 'applied' if apply else 'dry-run', result)
                    self.assertEqual((result['prior_version'], result['incoming_version']), ('0.9.1', '0.9.2'))
                    written = result['added'] + result['updated']
                    self.assertEqual([], [p for p in written if p.startswith(tuple(claims))], result)
                self.assertEqual((target / 'AGENTS.md').read_text(), 'AGENTS v3\n')
                for rel, text in owner.items():
                    self.assertEqual((target / rel).read_text(), text, rel)
                for rel in ('.agents/hooks/checks/factory_check.py', '.agents/approvals/auth-2.json'):
                    self.assertFalse((target / rel).exists(), rel)

    def test_app_build_spawn_update_roundtrip_and_idempotence(self):
        vendor = self.vendor_child()
        for path in ('agents/poteto-agent.md', 'THIRD-PARTY-NOTICES.md'):
            child = self.target / '.agents' / ('agent-sources' if path.startswith('agents') else 'licenses') / Path(path).name
            child.unlink()
        result = self.run_update(True)
        self.assertEqual(result['status'], 'applied', result.get('reason'))
        self.assertEqual((vendor / 'agents/poteto-agent.md').read_bytes(), (self.target / '.agents/agent-sources/poteto-agent.md').read_bytes())
        self.assertEqual((vendor / 'THIRD-PARTY-NOTICES.md').read_bytes(), (self.target / '.agents/licenses/THIRD-PARTY-NOTICES.md').read_bytes())
        repeat = self.run_update(True)
        self.assertEqual((repeat['added'], repeat['updated']), ([], []))
        subprocess.run([sys.executable, '-B', 'scripts/sync-skills.py', '--check'], cwd=self.target, check=True)

    def test_app_build_vendor_file_refresh_and_local_mod_detection(self):
        vendor = self.vendor_child()
        source = vendor / 'skills/bro'
        child = self.target / '.agents/skills/bro'
        for name in ('SKILL.md', 'LICENSE'):
            write(source / name, (source / name).read_text() + '\nChanged upstream.\n')
        manifest = json.loads((vendor / 'manifest.json').read_bytes())
        digest = update_carik.implementation_digest(source)
        manifest['skills']['bro']['post_filter_sha256'] = digest
        write(vendor / 'manifest.json', json.dumps(manifest))
        result = self.run_update(True)
        self.assertEqual(result['status'], 'applied', result.get('reason'))
        self.assertEqual(update_carik.implementation_digest(child), digest)
        self.assertEqual(json.loads((self.target / '.agents/carik-release.json').read_bytes())['vendor_skill_digests']['bro'], digest)
        write(child / 'SKILL.md', 'edited locally')
        before = snapshot(self.target)
        for flags in ([], ['--apply']):
            code, result = self.run_main('--target', str(self.target), '--source', str(self.release), *flags)
            self.assertEqual((code, result['status'], result['reason']), (1, 'rejected', 'vendor-local-modification'))
            self.assertIn('.agents/skills/bro/SKILL.md', result['modified_paths'])
            self.assertEqual(snapshot(self.target), before)

    def test_app_build_vendor_retirement_baseline(self):
        vendor = self.vendor_child()
        manifest = json.loads((vendor / 'manifest.json').read_bytes())
        old = manifest['skills'].pop('bro')['post_filter_sha256']
        meta = self.target / '.agents/carik-release.json'
        self.assertEqual(json.loads(meta.read_bytes())['vendor_skill_digests']['bro'], old)
        manifest['retired'] = ['bro']
        write(vendor / 'manifest.json', json.dumps(manifest))
        child = self.target / '.agents/skills/bro'
        before = snapshot(child)
        self.assertEqual(self.run_update()['status'], 'dry-run')
        self.assertEqual(snapshot(child), before)
        result = self.run_update(True)
        self.assertEqual(result['status'], 'applied', result.get('reason'))
        self.assertFalse(child.exists())
        self.assertEqual(snapshot(self.target / result['backup_dir'] / '.agents/skills/bro'), before)
        self.assertIn('bro', json.loads((child.parent / 'manifest.json').read_bytes())['retired'])
        self.assertNotIn('bro', json.loads(meta.read_bytes())['vendor_skill_digests'])

    def test_local_projection_notice_and_preservation(self):
        folder = self.target / '.claude/skills'
        ledger = folder / '.carik-projection.json'
        write(folder / 'verify/SKILL.md', 'host')
        for mode in (None, 'lf-normalized-sha256', 'unverified-manual'):
            with self.subTest(mode=mode):
                if mode:
                    write(ledger, json.dumps({'digest_mode': mode}))
                    write(folder / 'alpha/SKILL.md', 'local projection')
                before = {p: p.read_bytes() for p in folder.rglob('*') if p.is_file()}
                result = self.run_update(apply=True)
                self.assertEqual(result['status'], 'applied', result)
                self.assertEqual('projection_notice' in result, bool(mode))
                self.assertIn('version', result['cowork_notice'])
                self.assertEqual(before, {p: p.read_bytes() for p in folder.rglob('*') if p.is_file()})
                self.assertEqual((self.target / '.agents/skills/local-skill/SKILL.md').read_text(), 'local skill\n')

    def test_fit_record_custom_skill_soul_and_pointer_survive_update(self) -> None:
        pointer = 'After host detection, consult .agents/harness/<host>.md if present; live evidence takes precedence.'
        source = Path(__file__).resolve().parents[4] / 'work/build/carik-source/AGENTS.md'
        release = self.make_release('fit-release', source.read_text(encoding='utf-8'))
        write(self.target / 'AGENTS.md', 'previous release\n' + pointer + '\n')
        paths = ['.agents/harness/codex-desktop.md', '.agents/skills/my-local/SKILL.md', '.agents/SOUL.md']
        for name in paths:
            write(self.target / name, f'owner: {name}\n')
        for _ in range(2):
            self.run_update(apply=True, release=release)
            for name in paths:
                self.assertEqual((self.target / name).read_bytes(), f'owner: {name}\n'.encode())
            self.assertEqual((self.target / 'AGENTS.md').read_text(), source.read_text())
            self.assertEqual((self.target / 'AGENTS.md').read_text().splitlines().count(pointer), 1)

    def test_seeds_only_when_absent_and_never_protected_paths(self) -> None:
        result = self.run_update(apply=True)
        self.assertEqual(result["status"], "applied")
        for seed in SEEDS:
            self.assertIn(seed, result["added"])
            self.assertEqual((self.target / seed).read_text(), f"template {seed}\n")
        self.assertEqual((self.target / "ATURAN-LOKAL.md").read_text(), "local rules\n")
        self.assertFalse((self.target / "raw-kb").exists())
        self.assertFalse((self.target / "handoff").exists())

    def test_existing_seeds_are_kept(self) -> None:
        for seed in SEEDS:
            write(self.target / seed, f"custom {seed}\n")
        before = {s: (self.target / s).read_bytes() for s in SEEDS}
        result = self.run_update(apply=True)
        self.assertEqual(result["status"], "applied")
        self.assertFalse(set(SEEDS) & set(result["added"] + result["updated"]))
        self.assertEqual(before, {s: (self.target / s).read_bytes() for s in SEEDS})

    def test_app_build_mode_repair_and_source_normalization(self):
        self.vendor_child()
        statechart = '.agents/skills/statechart/scripts/statechart'
        self.assertEqual((self.target / statechart).stat().st_mode & 0o777, 0o755)
        first = self.run_update(True)
        self.assertEqual(first['status'], 'applied', first.get('reason'))
        modes = {'scripts/sync-skills.py': 0o755, statechart: 0o755, 'CARIK-CHARTER.md': 0o644,
                 '.agents/skills/statechart/LICENSE': 0o644}
        sources = {rel: self.release / (rel.replace('.agents/', 'profiles/app-build/vendor/', 1)
                                        if '/statechart/' in rel else rel) for rel in modes}
        for rel, mode in modes.items():
            self.assertEqual((self.target / rel).stat().st_mode & 0o777, mode, rel)
            self.assertEqual((self.target / rel).read_bytes(), sources[rel].read_bytes())
            (self.target / rel).chmod(0o644 if mode == 0o755 else 0o755)
        preview = self.run_update()
        self.assertEqual(preview['compatibility_status'], 'idempotent-repair')
        for rel, mode in modes.items():
            self.assertIn(rel, preview['updated'])
            sources[rel].chmod(0o600 if mode == 0o755 else 0o777)
        result = update_carik.run_update(self.target, self.release, False, None, True,
                                         plan_digest=preview['plan_digest'])
        self.assertEqual(result['status'], 'applied', result.get('reason'))
        for rel, mode in modes.items():
            self.assertEqual((self.target / rel).stat().st_mode & 0o777, mode)
        self.assertFalse(self.run_update()['updated'])

    def test_idempotent(self) -> None:
        self.run_update(apply=True)
        again = self.run_update()
        self.assertEqual((again["counts"]["added"], again["counts"]["updated"]), (0, 0))

    def test_aturan_lokal_never_written_even_when_package_claims_it(self) -> None:
        claim = self.make_release("claim", "AGENTS v2\n", owned_extra=["ATURAN-LOKAL.md"])
        result = self.run_update(apply=True, release=claim)  # present, no target metadata
        self.assertNotIn("ATURAN-LOKAL.md", result["added"] + result["updated"])
        self.assertEqual((self.target / "ATURAN-LOKAL.md").read_text(), "local rules\n")
        (self.target / "ATURAN-LOKAL.md").unlink()
        result = self.run_update(apply=True, release=claim)  # absent
        self.assertNotIn("ATURAN-LOKAL.md", result["added"] + result["updated"])
        self.assertFalse((self.target / "ATURAN-LOKAL.md").exists())

    def assert_rejected_without_change(self, release: Path) -> None:
        before = snapshot(self.target)
        for apply in (False, True):
            result = self.run_update(apply=apply, release=release)
            self.assertEqual(result["status"], "rejected", result)
        self.assertEqual(before, snapshot(self.target))

    def test_package_claiming_existing_sources_is_rejected(self) -> None:
        self.run_update(apply=True)  # target now carries release metadata
        claim = self.make_release("claim", "AGENTS v3\n", owned_extra=["SOURCES.md"])
        self.assert_rejected_without_change(claim)
        self.assertEqual((self.target / "SOURCES.md").read_text(), "local sources\n")

    def test_package_claiming_existing_local_skill_is_rejected(self) -> None:
        self.run_update(apply=True)
        claim = self.make_release("claim", "AGENTS v3\n", skills_extra=["local-skill"])
        self.assert_rejected_without_change(claim)
        result = self.run_update(release=claim)
        self.assertIn(".agents/skills/local-skill/SKILL.md", result["reason"])

    def test_claim_without_file_then_file_is_rejected(self) -> None:
        self.run_update(apply=True)
        meta_before = (self.target / ".agents/carik-release.json").read_bytes()
        release_a = self.make_release("a", "AGENTS v3\n", owned_extra=["SOURCES.md"], ship_extra=False)
        self.assert_rejected_without_change(release_a)
        self.assertIn("SOURCES.md", self.run_update(release=release_a)["reason"])
        release_b = self.make_release("b", "AGENTS v4\n", owned_extra=["SOURCES.md"])
        self.assert_rejected_without_change(release_b)
        self.assertEqual((self.target / "SOURCES.md").read_text(), "local sources\n")
        self.assertEqual((self.target / ".agents/carik-release.json").read_bytes(), meta_before)

    def test_new_skill_claim_over_existing_local_folder_is_rejected(self) -> None:
        self.run_update(apply=True)
        claim = self.make_release("claim", "AGENTS v3\n", skills_extra=["local-skill"], ship_extra=False)
        self.assert_rejected_without_change(claim)
        self.assertIn(".agents/skills/local-skill/", self.run_update(release=claim)["reason"])

    def test_narrower_claim_inside_owned_folder_is_accepted(self) -> None:
        self.run_update(apply=True)  # target already owns scripts/ and has scripts/tool.py
        release = self.make_release("narrow", "AGENTS v3\n", owned_extra=["scripts/tool.py"], ship_extra=False)
        result = self.run_update(apply=True, release=release)
        self.assertEqual(result["status"], "applied", result)

    def test_new_owned_path_absent_from_target_is_accepted(self) -> None:
        self.run_update(apply=True)
        release = self.make_release("new", "AGENTS v3\n", owned_extra=["docs/guide.md"])
        result = self.run_update(apply=True, release=release)
        self.assertEqual(result["status"], "applied", result)
        self.assertIn("docs/guide.md", result["added"])
        self.assertEqual((self.target / "docs/guide.md").read_text(), "package claims this\n")

    def test_directory_symlink_is_rejected(self) -> None:
        outside = self.root / "outside"
        outside.mkdir()
        (self.target / "scripts").symlink_to(outside, target_is_directory=True)
        self.assert_rejected_without_change(self.release)
        self.assertEqual(list(outside.iterdir()), [])

    def test_file_symlink_is_rejected(self) -> None:
        outside = self.root / "outside.md"
        write(outside, "outside\n")
        (self.target / "AGENTS.md").unlink()
        (self.target / "AGENTS.md").symlink_to(outside)
        self.assert_rejected_without_change(self.release)
        self.assertEqual(outside.read_text(), "outside\n")

    def test_backup_path_symlink_is_rejected(self) -> None:
        outside = self.root / "outside"
        outside.mkdir()
        (self.target / "work").symlink_to(outside, target_is_directory=True)
        self.assert_rejected_without_change(self.release)
        self.assertEqual(list(outside.iterdir()), [])

    def test_rapid_applies_get_distinct_backups(self) -> None:
        first = self.run_update(apply=True)
        second = self.run_update(apply=True, release=self.make_release("rel2", "AGENTS v3\n"))
        self.assertEqual((first["status"], second["status"]), ("applied", "applied"))
        self.assertNotEqual(first["backup_dir"], second["backup_dir"])
        b1, b2 = self.target / first["backup_dir"], self.target / second["backup_dir"]
        self.assertEqual((b1 / "AGENTS.md").read_text(), "AGENTS v1\n")
        self.assertEqual((b2 / "AGENTS.md").read_text(), "AGENTS v2\n")
        self.assertEqual(set((b1 / "added.txt").read_text().split()), set(first["added"]))
        self.assertEqual((b2 / "added.txt").read_text(), "")

    def fail_third_target_write(self):
        atomic = update_carik.atomic
        count = 0
        def flaky(path,data,mode=0o600):
            nonlocal count
            if 'archive' not in path.parts and path.name != '.update-in-progress.json':
                count+=1
                if count==3:
                    raise OSError('disk full (simulated)')
            atomic(path,data,mode)
        return mock.patch.object(update_carik,'atomic',flaky)

    def verify_rollback(self,target,before,result):
        backup=target/result['backup_dir']
        self.assertTrue((backup/'replaced.json').is_file())
        shutil.rmtree(backup)
        for folder in (target/'work/archive',target/'work'):
            if str(folder.relative_to(target)) not in before and not any(folder.iterdir()):folder.rmdir()
        self.assertEqual(before,snapshot(target))

    def test_failure_mid_write_restores_target(self) -> None:
        (self.target / "AGENTS.md").chmod(0o600)
        before = snapshot(self.target)
        with self.fail_third_target_write():
            result = self.run_update(apply=True)
        self.assertEqual(result["status"], "rolled_back", result)
        self.assertIn("disk full", result["reason"])
        self.verify_rollback(self.target,before,result)

    def test_failure_while_backing_up_restores_target(self) -> None:
        before = snapshot(self.target)
        with mock.patch.object(update_carik, "commit", side_effect=OSError("backup disk full")):
            result = self.run_update(apply=True)
        self.assertEqual(result["status"], "rejected", result)
        self.assertIn("backup disk full", result["reason"])
        self.assertEqual(before, snapshot(self.target))  # partial backup folder removed too

    def test_directory_symlink_appearing_after_check_is_not_followed(self) -> None:
        outside = self.root / "outside"
        outside.mkdir()
        real_apply = update_carik.commit
        swapped = {}

        def swap_then_apply(target_root, *args):
            (target_root / "scripts").symlink_to(outside, target_is_directory=True)
            swapped["snap"] = snapshot(target_root)
            return real_apply(target_root, *args)

        with mock.patch.object(update_carik, "commit", swap_then_apply):
            result = self.run_update(apply=True)
        self.assertEqual(result["status"], "rejected", result)
        self.assertEqual(list(outside.iterdir()), [])
        self.assertEqual(swapped["snap"], snapshot(self.target))

    @unittest.skipUnless(hasattr(os, "O_NOFOLLOW"), "O_NOFOLLOW is POSIX-only")
    def test_final_symlink_blocked_by_nofollow_when_check_misses_it(self) -> None:
        outside = self.root / "outside.md"
        write(outside, "outside\n")
        (self.target / "AGENTS.md").unlink()
        (self.target / "AGENTS.md").symlink_to(outside)
        before = snapshot(self.target)
        with mock.patch.object(update_carik, "_has_symlink", return_value=False):
            result = self.run_update(apply=True)
        self.assertEqual(result["status"], "rejected", result)
        self.assertEqual(outside.read_text(), "outside\n")
        self.assertEqual(before, snapshot(self.target))

    def test_failed_rollback_keeps_backup_and_exits_nonzero(self) -> None:
        with self.fail_third_target_write(), mock.patch.object(
            update_carik, "restore", side_effect=OSError("restore refused")
        ):
            code, out = self.run_main("--target", str(self.target), "--source", str(self.release), "--apply")
        self.assertEqual((code, out["status"]), (1, "rollback_failed"), out)
        backup = self.target / out["backup_dir"]
        self.assertIn("restore refused",out["reason"])
        self.assertTrue((self.target/update_carik.JOURNAL).exists())
        self.assertEqual((backup / "AGENTS.md").read_text(), "AGENTS v1\n")
        self.assertIn("SCOPE.md", (backup / "added.txt").read_text().split())

    def test_exit_codes(self) -> None:
        code, out = self.run_main("--target", str(self.target), "--source", str(self.release))
        self.assertEqual((code, out["status"]), (0, "dry-run"))
        self.run_update(apply=True)
        claim = self.make_release("claim", "AGENTS v3\n", owned_extra=["SOURCES.md"])
        code, out = self.run_main("--target", str(self.target), "--source", str(claim), "--apply")
        self.assertEqual((code, out["status"]), (1, "rejected"))
        bad_zip = self.root / "broken.zip"
        bad_zip.write_bytes(b"not a zip")
        code, out = self.run_main("--target", str(self.target), "--source", str(bad_zip))
        self.assertEqual((code, out["status"]), (1, "rejected"))

    def test_persona_never_written_or_backed_up_under_any_spelling(self) -> None:
        def personas(root: Path) -> dict[str, bytes]:
            return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.name.casefold() == "persona-pemilik.md"}

        n = 0
        for spelling in ("PERSONA-PEMILIK.md", "persona-pemilik.md", "Persona-Pemilik.md"):
            claim = self.make_release(f"claim-{spelling}", "AGENTS v3\n", owned_extra=[spelling])
            meta_path = claim / ".agents/carik-release.json"
            meta = json.loads(meta_path.read_text())
            meta["protected_user_paths"] = []  # source metadata must not be able to lift the protection
            write(meta_path, json.dumps(meta))
            for present in (False, True):
                with self.subTest(spelling=spelling, present=present):
                    n += 1
                    self.target = self.root / f"persona-target-{n}"
                    write(self.target / "AGENTS.md", "AGENTS v1\n")
                    self.assertEqual(self.run_update(apply=True)["status"], "applied")
                    if present:
                        write(self.target / "PERSONA-PEMILIK.md", "SYNTHETIC-PERSONA\n")
                    before = personas(self.target)
                    for apply in (False, True):
                        result = self.run_update(apply=apply, release=claim)
                        written = result.get("added", []) + result.get("updated", [])
                        self.assertEqual([], [p for p in written if p.casefold() == "persona-pemilik.md"], result)
                        self.assertEqual(before, personas(self.target))
                    if result["status"] == "rejected":
                        result = self.run_update(apply=True, release=self.make_release(f"clean-{n}", "AGENTS v3\n"))
                    self.assertEqual(result["status"], "applied", result)
                    self.assertEqual((self.target / "AGENTS.md").read_text(), "AGENTS v3\n")
                    self.assertEqual(before, personas(self.target))
                    self.assertEqual({}, personas(self.target / result["backup_dir"]))

    def make_app_build_source(self, name: str, built_ts=(2026, 12, 2, 0, 0, 0)) -> Path:
        src = self.root / name
        write(src/'profiles/app-build/vendor/manifest.json',json.dumps({'skills':{}}))
        write(src / "profiles/app-build/profile.json", json.dumps({"name": "app-build", "pipeline": ["research"]}))
        write(src / "work/build/carik-manifest.json", json.dumps({"schema_version":1,"release_version":"0.9.0","zip_timestamp": list(built_ts)}))
        write(src / "AGENTS.md", "FACTORY AGENTS MUST NEVER OVERWRITE PROJECT\n")
        write(src / "README.md", "FACTORY README MUST NEVER OVERWRITE PROJECT\n")
        write(src / "WORKFLOW.md", "FACTORY WORKFLOW MUST NEVER OVERWRITE PROJECT\n")
        write(src / "SCOPE.md", "FACTORY SCOPE MUST NEVER SEED\n")
        write(src / "CARIK-CHARTER.md", "CHARTER v2\n")
        write(src / "CREATIVE-LAW.md", "LAW v2\n")
        write(src / ".agents/commands/owner-persona.md", "# /owner-persona\n")
        write(src / ".agents/hooks/vault-boundary-guard.py", "# guard v2\n", 0o755)
        write(src / ".agents/hooks/test_guard.py", "# test must be excluded\n")
        write(src / ".agents/skills/manifest.json", json.dumps({"schema_version": 1, "harness_owned": {"owner-persona": {"publish_user": False}}}, indent=2) + "\n")
        write(src / ".agents/skills/owner-persona/SKILL.md", "---\nname: owner-persona\ndescription: test\n---\n# owner-persona\n")
        write(src / "scripts/governance_store.py", "# store v2\n", 0o755)
        write(src / "scripts/assemble_carik.py", "# factory-only must be excluded\n")
        write(src / "scripts/test_spawn_vault.py", "# test must be excluded\n")
        repo_root = Path(__file__).resolve().parents[4]
        for rel in (
            ".claude/agents/carik-brain-read.md",
            ".claude/agents/carik-brain-write.md",
            ".agents/hooks/brain-lease-guard.py",
            ".agents/hooks/parity-exemptions.json",
            ".claude/settings.json",
            ".codex/hooks.json",
            ".agents/hooks.json",
            ".agents/hooks/lib/registry.py",
            ".agents/hooks/lib/parity.py",
            ".agents/hooks/git-scope-guard.py",
            ".agents/hooks/antigravity-adapter.py",
            ".agents/hooks/deepseek-adapter.py",
            ".agents/hooks/codex-adapter.py",
            ".agents/hooks/incident-gate.py",
            ".agents/hooks/goal-contract-gate.py",
            ".agents/hooks/discussion-intake-gate.py",
            ".agents/hooks/prose-language-gate.py",
            ".agents/hooks/artifact-research-gate.py",
            ".agents/hooks/frontmatter-reminder.py",
            ".agents/hooks/artifact-preview-gate.py",
            ".agents/hooks/governance-reminder.py",
            ".agents/hooks/wire-skills.py",
            ".agents/hooks/skill-usage-recorder.py",
            ".agents/hooks/interview_session_hook.py",
        ):
            src_real = repo_root / rel
            if src_real.is_file():
                dst = src / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(src_real.read_bytes())
                if src_real.stat().st_mode & 0o100:
                    dst.chmod(0o755)
        return src

    def test_app_build_profile_update_preserves_project_customizations(self) -> None:
        src = self.make_app_build_source("factory-src")
        kohero = self.root / "kohero-sim"
        # Existing app-build vault WITHOUT .agents/carik-release.json (like Kohero)
        write(kohero / "profiles/app-build/profile.json", json.dumps({"name": "app-build", "pipeline": ["research"]}))
        write(kohero / "AGENTS.md", "# Kohero\n## Section 8: Kohero Domain Rules\n")
        write(kohero / "README.md", "# Kohero Custom README\n")
        write(kohero / "WORKFLOW.md", "# Kohero Custom Workflow\n")
        write(kohero / "SCOPE.md", "# Kohero Scope\n")
        write(kohero / "CARIK-CHARTER.md", "CHARTER v1\n")
        write(kohero / "scripts/governance_store.py", "# store v1\n", 0o755)
        write(kohero / ".agents/skills/manifest.json", json.dumps({"schema_version": 1, "harness_owned": {"kohero-custom": {"publish_user": False}}}))
        write(kohero / ".agents/skills/kohero-custom/SKILL.md", "custom skill\n")

        dry = self.checked_update(kohero, src, False, None, False)
        self.assertEqual(dry["status"], "dry-run")
        self.assertEqual(dry["profile"], "app-build")
        self.assertEqual(dry["release_built_date"], "2026-12-02")
        self.assertIn(".agents/skills/owner-persona/SKILL.md", dry["added"])
        self.assertIn(".agents/commands/owner-persona.md", dry["added"])
        self.assertIn(".agents/carik-release.json", dry["updated"])
        self.assertIn("CARIK-CHARTER.md", dry["updated"])
        for protected in ("AGENTS.md", "README.md", "WORKFLOW.md", "SCOPE.md"):
            self.assertNotIn(protected, dry["added"] + dry["updated"])

        applied = self.checked_update(kohero, src, False, None, True)
        self.assertEqual(applied["status"], "applied")
        self.assertEqual((kohero / "AGENTS.md").read_text(), "# Kohero\n## Section 8: Kohero Domain Rules\n")
        self.assertEqual((kohero / "README.md").read_text(), "# Kohero Custom README\n")
        self.assertEqual((kohero / "WORKFLOW.md").read_text(), "# Kohero Custom Workflow\n")
        self.assertEqual((kohero / "SCOPE.md").read_text(), "# Kohero Scope\n")
        self.assertEqual((kohero / "CARIK-CHARTER.md").read_text(), "CHARTER v2\n")
        self.assertTrue((kohero / ".agents/skills/owner-persona/SKILL.md").is_file())
        self.assertTrue((kohero / ".agents/commands/owner-persona.md").is_file())
        self.assertIn("kohero-custom", applied["preserved_user_skills"])
        self.assertFalse((kohero / "scripts/assemble_carik.py").exists())
        self.assertFalse((kohero / "scripts/test_spawn_vault.py").exists())
        self.assertFalse((kohero / ".agents/hooks/test_guard.py").exists())
        meta = json.loads((kohero / ".agents/carik-release.json").read_text())
        self.assertEqual(meta["profile"], "app-build")
        self.assertEqual(meta["built_date"], "2026-12-02")
        merged_manifest = json.loads((kohero / ".agents/skills/manifest.json").read_text())
        self.assertIn("kohero-custom", merged_manifest["harness_owned"])
        self.assertIn("owner-persona", merged_manifest["harness_owned"])

    def test_profile_mismatch_rejected_both_directions(self) -> None:
        # 1. Public release applied to an app-build vault -> rejected
        app_target = self.root / "app-target"
        write(app_target / "profiles/app-build/profile.json", json.dumps({"name": "app-build"}))
        write(app_target / "AGENTS.md", "# Kohero\n")
        legacy_target(app_target)
        before_app = snapshot(app_target)
        code, out = self.run_main("--target", str(app_target), "--source", str(self.release), "--apply")
        self.assertEqual((code, out["status"]), (1, "rejected"))
        self.assertIn("profile-mismatch", out["reason"])
        self.assertEqual(before_app, snapshot(app_target))

        # 2. app-build source applied to a public vault -> rejected
        app_src = self.make_app_build_source("app-src-mismatch")
        before_pub = snapshot(self.target)
        code, out = self.run_main("--target", str(self.target), "--source", str(app_src), "--apply")
        self.assertEqual((code, out["status"]), (1, "rejected"))
        self.assertIn("profile-mismatch", out["reason"])
        self.assertEqual(before_pub, snapshot(self.target))

    def test_incidents_and_index_never_written_or_seeded_under_any_casing(self) -> None:
        # 1. Public profile: overbroad release claiming .agents/Incidents.md and .agents/incidents/ (mixed case)
        for present in (True, False):
            with self.subTest(profile="public", present=present):
                tgt = self.root / f"pub-inc-{present}"
                write(tgt / "AGENTS.md", "AGENTS v1\n")
                if present:
                    write(tgt / ".agents/Incidents.md", "LOCAL INDEX\n")
                    write(tgt / ".agents/incidents/INC-0001-local.md", "LOCAL ACTIVE\n")
                    write(tgt / ".agents/incidents/archive/INC-0002-old.md", "LOCAL ARCHIVED\n")
                rel = self.make_release(
                    f"pub-rel-{present}",
                    "AGENTS v2\n",
                    owned_extra=[".agents/Incidents.md", ".AGENTS/INCIDENTS.MD", ".agents/incidents/INC-0001-local.md", ".Agents/Incidents/INC-9999-bad.md"],
                )
                meta_path = rel / ".agents/carik-release.json"
                meta = json.loads(meta_path.read_text())
                meta["protected_user_paths"] = []  # must not lift DEFAULT_PROTECTED_USER_PATHS
                write(meta_path, json.dumps(meta))

                for apply in (False, True):
                    res = self.checked_update(tgt, rel, False, None, apply)
                    self.assertEqual(res["status"], "applied" if apply else "dry-run", res)
                    written = res["added"] + res["updated"]
                    self.assertEqual([], [p for p in written if "incidents" in p.casefold()], res)
                self.assertEqual((tgt / "AGENTS.md").read_text(), "AGENTS v2\n")
                if present:
                    self.assertEqual((tgt / ".agents/Incidents.md").read_text(), "LOCAL INDEX\n")
                    self.assertEqual((tgt / ".agents/incidents/INC-0001-local.md").read_text(), "LOCAL ACTIVE\n")
                    self.assertEqual((tgt / ".agents/incidents/archive/INC-0002-old.md").read_text(), "LOCAL ARCHIVED\n")
                else:
                    self.assertFalse((tgt / ".agents/Incidents.md").exists())
                    self.assertFalse((tgt / ".agents/incidents").exists())

        # 2. App-build profile: factory source with active/archived incidents and index never touches child
        app_src = self.make_app_build_source("app-src-inc")
        write(app_src / ".agents/Incidents.md", "FACTORY INDEX\n")
        write(app_src / ".agents/incidents/INC-0001-factory.md", "FACTORY INC\n")
        write(app_src / ".agents/incidents/archive/INC-0002-factory.md", "FACTORY ARCH\n")
        for present in (True, False):
            with self.subTest(profile="app-build", present=present):
                tgt = self.root / f"app-inc-{present}"
                write(tgt / "profiles/app-build/profile.json", json.dumps({"name": "app-build"}))
                write(tgt / "CARIK-CHARTER.md", "CHARTER v1\n")
                if present:
                    write(tgt / ".agents/Incidents.md", "CHILD INDEX\n")
                    write(tgt / ".agents/incidents/INC-0001-child.md", "CHILD ACTIVE\n")
                res = self.checked_update(tgt, app_src, False, None, True)
                self.assertEqual(res["status"], "applied", res)
                self.assertEqual((tgt / "CARIK-CHARTER.md").read_text(), "CHARTER v2\n")
                if present:
                    self.assertEqual((tgt / ".agents/Incidents.md").read_text(), "CHILD INDEX\n")
                    self.assertEqual((tgt / ".agents/incidents/INC-0001-child.md").read_text(), "CHILD ACTIVE\n")
                else:
                    self.assertFalse((tgt / ".agents/Incidents.md").exists())
                    self.assertFalse((tgt / ".agents/incidents").exists())

    def test_soul_seeded_if_missing_and_preserved_when_customized(self) -> None:
        self.assertIn(".agents/SOUL.md", update_carik.SEED_IF_MISSING)
        self.assertIn(".agents/SOUL.md", update_carik.DEFAULT_PROTECTED_USER_PATHS)
        self.assertIn(".agents/SOUL.md", update_carik.APP_BUILD_PROTECTED_USER_PATHS)

        # 1. Public profile: seeds when missing; preserves custom SOUL.md even against case-variant release entry
        for present in (False, True):
            with self.subTest(profile="public", present=present):
                tgt = self.root / f"pub-soul-{present}"
                write(tgt / "AGENTS.md", "AGENTS v1\n")
                if present:
                    write(tgt / ".agents/SOUL.md", "OWNER CUSTOM SOUL\n")
                    rel = self.make_release(
                        f"pub-rel-soul-{present}",
                        "AGENTS v2\n",
                        owned_extra=[".AGENTS/SOUL.MD"],
                    )
                else:
                    rel = self.make_release(
                        f"pub-rel-soul-{present}",
                        "AGENTS v2\n",
                    )
                    write(rel / ".agents/SOUL.md", "DEFAULT UPSTREAM SOUL\n")
                res = self.checked_update(tgt, rel, False, None, True)
                self.assertEqual(res["status"], "applied", res)
                if present:
                    self.assertEqual((tgt / ".agents/SOUL.md").read_text(), "OWNER CUSTOM SOUL\n")
                    self.assertNotIn(".agents/SOUL.md", res["updated"])
                else:
                    self.assertEqual((tgt / ".agents/SOUL.md").read_text(), "DEFAULT UPSTREAM SOUL\n")
                    self.assertIn(".agents/SOUL.md", res["added"])

        # 2. App-build profile: seeds when missing; preserves custom SOUL.md
        app_src = self.make_app_build_source("app-src-soul")
        write(app_src / ".agents/SOUL.md", "FACTORY DEFAULT SOUL\n")
        for present in (False, True):
            with self.subTest(profile="app-build", present=present):
                tgt = self.root / f"app-soul-{present}"
                write(tgt / "profiles/app-build/profile.json", json.dumps({"name": "app-build"}))
                write(tgt / "CARIK-CHARTER.md", "CHARTER v1\n")
                if present:
                    write(tgt / ".agents/SOUL.md", "CHILD CUSTOM SOUL\n")
                res = self.checked_update(tgt, app_src, False, None, True)
                self.assertEqual(res["status"], "applied", res)
                if present:
                    self.assertEqual((tgt / ".agents/SOUL.md").read_text(), "CHILD CUSTOM SOUL\n")
                else:
                    self.assertEqual((tgt / ".agents/SOUL.md").read_text(), "FACTORY DEFAULT SOUL\n")

    def test_profile_mismatch_markers_fail_closed(self) -> None:
        rel_pub = self.make_release("rel-pub-mismatch-marker", "PUBLIC AGENTS\n")
        for idx, marker in enumerate(update_carik.APP_BUILD_MARKERS):
            with self.subTest(marker=marker):
                tgt = self.root / f"misconfigured-app-{idx}"
                write(tgt / "AGENTS.md", "CUSTOM APP-BUILD AGENTS\n")
                write(
                    tgt / ".agents/carik-release.json",
                    json.dumps(
                        {
                            "profile": "public",
                            "schema_version": 1, "release_zip_url": update_carik.DEFAULT_RELEASE_ZIP_URL,
                            "upstream_owned_paths": ["AGENTS.md"],
                            "upstream_skills": [],
                        }
                    ),
                )
                write(tgt / marker, "# app-build marker\n")
                legacy_target(tgt)
                before = snapshot(tgt)
                code, out = self.run_main("--target", str(tgt), "--source", str(rel_pub), "--apply")
                self.assertEqual((code, out["status"]), (1, "rejected"))
                self.assertEqual("profile-mismatch", out["compatibility_reason"])
                self.assertEqual(before, snapshot(tgt))

    def test_profile_correction_override_fixes_url_and_bypasses_stale_public_drift(self) -> None:
        app_src = self.make_app_build_source("app-src-correction")
        orig_agy = (app_src / ".agents/hooks/antigravity-adapter.py").read_text(encoding="utf-8")
        write(app_src / ".agents/hooks/antigravity-adapter.py", orig_agy + "\n# adapter v2\n")

        tgt = self.root / "misconfigured-app-recover"
        write(tgt / "AGENTS.md", "CHILD CUSTOM AGENTS\n")
        write(tgt / "WORKFLOW.md", "CHILD CUSTOM WORKFLOW\n")
        write(tgt / "CARIK-CHARTER.md", "CHARTER v1\n")
        write(tgt / "profiles/app-build/profile.json", json.dumps({"name": "app-build"}))
        write(tgt / ".agents/hooks/antigravity-adapter.py", "# adapter v1\n")
        write(
            tgt / ".agents/carik-release.json",
            json.dumps(
                {
                    "profile": "public",
                    "schema_version": 1, "release_zip_url": update_carik.DEFAULT_RELEASE_ZIP_URL,
                    "upstream_owned_paths": ["AGENTS.md", "CARIK-CHARTER.md"],
                    "upstream_skills": [],
                }
            ),
        )

        res = self.checked_update(tgt,app_src,False,None,True,profile='app-build')
        self.assertEqual(res["status"], "applied", res)
        self.assertEqual(res["profile"], "app-build")
        self.assertEqual((tgt / "AGENTS.md").read_text(), "CHILD CUSTOM AGENTS\n")
        self.assertEqual((tgt / "WORKFLOW.md").read_text(), "CHILD CUSTOM WORKFLOW\n")
        self.assertEqual((tgt / "CARIK-CHARTER.md").read_text(), "CHARTER v2\n")
        self.assertIn("# adapter v2\n", (tgt / ".agents/hooks/antigravity-adapter.py").read_text())
        updated_meta = json.loads((tgt / ".agents/carik-release.json").read_text())
        self.assertEqual(updated_meta["profile"], "app-build")
        self.assertIn("AGENTS.md", res["protected_with_upstream_changes"])

    def test_local_update_protect_txt_preserves_modified_upstream_files_and_self(self) -> None:
        self.assertIn(".agents/update-protect.txt", update_carik.DEFAULT_PROTECTED_USER_PATHS)
        self.assertIn(".agents/update-protect.txt", update_carik.APP_BUILD_PROTECTED_USER_PATHS)

        tgt = self.root / "pub-local-protect"
        write(tgt / "AGENTS.md", "CUSTOM AGENTS\n")
        write(tgt / "CARIK-CHARTER.md", "CUSTOM CHARTER\n")
        write(tgt / ".agents/skills/demo/SKILL.md", "CUSTOM DEMO SKILL\n")
        protect_content = "# Local opt-out rules\n\nagents.md\n.agents/skills/demo/\n"
        write(tgt / ".agents/update-protect.txt", protect_content)

        rel = self.make_release(
            "pub-rel-local-protect",
            "UPSTREAM AGENTS v2\n",
            owned_extra=[".agents/update-protect.txt", "CARIK-CHARTER.md"],
        )
        write(rel / "CARIK-CHARTER.md", "UPSTREAM CHARTER v2\n")
        write(rel / ".agents/skills/demo/SKILL.md", "UPSTREAM DEMO SKILL v2\n")
        write(rel / ".agents/update-protect.txt", "OVERWRITTEN PROTECT\n")

        res = self.checked_update(tgt, rel, False, None, True)
        self.assertEqual(res["status"], "applied", res)
        self.assertEqual((tgt / "AGENTS.md").read_text(), "CUSTOM AGENTS\n")
        self.assertEqual((tgt / ".agents/skills/demo/SKILL.md").read_text(), "CUSTOM DEMO SKILL\n")
        self.assertEqual((tgt / ".agents/update-protect.txt").read_text(), protect_content)
        self.assertEqual((tgt / "CARIK-CHARTER.md").read_text(), "UPSTREAM CHARTER v2\n")
        self.assertEqual(res["local_protected_rules"], ["agents.md", ".agents/skills/demo/"])
        self.assertIn("AGENTS.md", res["protected_with_upstream_changes"])
        self.assertIn(".agents/skills/demo/SKILL.md", res["protected_with_upstream_changes"])

    def test_ownership_drift_rejection_mentions_update_protect_hint(self) -> None:
        self.run_update(apply=True)
        write(self.target / "LOCAL-ONLY.md", "MY LOCAL FILE\n")
        rel = self.make_release("rel-drift-hint", "AGENTS v2\n", owned_extra=["LOCAL-ONLY.md"])
        write(rel / "LOCAL-ONLY.md", "UPSTREAM CLAIMS THIS\n")
        res = self.checked_update(self.target, rel, False, None, False)
        self.assertEqual(res["status"], "rejected")
        self.assertIn("LOCAL-ONLY.md", res["reason"])
        self.assertIn(".agents/update-protect.txt", res["reason"])

    def test_dirty_git_warning_reports_uncommitted_changes(self) -> None:
        rel = self.make_release("rel-git-warn", "AGENTS v2\n")
        # 1. Non-git vault -> None
        res_non_git = self.checked_update(self.target, rel, False, None, False)
        self.assertIsNone(res_non_git["dirty_git_warning"])

        # 2. Clean git repo -> None; dirty git repo -> populated warning
        git_tgt = self.root / "git-vault"
        write(git_tgt / "AGENTS.md", "AGENTS v1\n")
        legacy_target(git_tgt)
        subprocess.run(["git", "init", str(git_tgt)], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(git_tgt), "config", "user.email", "test@example.com"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(git_tgt), "config", "user.name", "Test"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(git_tgt), "add", "AGENTS.md", update_carik.META], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(git_tgt), "commit", "-m", "init"], check=True, capture_output=True)

        res_clean = self.checked_update(git_tgt, rel, False, None, False)
        self.assertIsNone(res_clean["dirty_git_warning"])

        write(git_tgt / "untracked.md", "dirty\n")
        res_dirty = self.checked_update(git_tgt, rel, False, None, False)
        self.assertIsNotNone(res_dirty["dirty_git_warning"])
        self.assertIn("1 uncommitted Git path(s)", res_dirty["dirty_git_warning"])

    def test_app_build_protects_creative_law(self) -> None:
        app_src = self.make_app_build_source("app-src-law")
        write(app_src / "CREATIVE-LAW.md", "FACTORY CARIK LAW\n")
        tgt = self.root / "app-child-law"
        write(tgt / "profiles/app-build/profile.json", json.dumps({"name": "app-build"}))
        write(tgt / "CARIK-CHARTER.md", "CHARTER v1\n")
        write(tgt / "CREATIVE-LAW.md", "CHILD PROJECT CREATIVE LAW\n")

        res = self.checked_update(tgt, app_src, False, None, True)
        self.assertEqual(res["status"], "applied", res)
        self.assertEqual((tgt / "CREATIVE-LAW.md").read_text(), "CHILD PROJECT CREATIVE LAW\n")
        self.assertNotIn("CREATIVE-LAW.md", res["updated"])
        self.assertIn("CREATIVE-LAW.md", res["protected_with_upstream_changes"])

    def test_app_build_seeds_preview_css_and_protects_previews(self) -> None:
        # 1. Source without .agents/previews/style.css (like GitHub main.zip) falls back to DEFAULT_CSS AST
        app_src_git = self.make_app_build_source("app-src-preview-git")
        write(app_src_git / "scripts/preview_artifact.py", 'DEFAULT_CSS = ":root { --bg: #fff; }\\n"\n')
        tgt_missing = self.root / "app-child-preview-missing"
        write(tgt_missing / "profiles/app-build/profile.json", json.dumps({"name": "app-build"}))
        write(tgt_missing / "CARIK-CHARTER.md", "CHARTER v1\n")
        write(tgt_missing / ".agents/previews/local-note.html", "<h1>LOCAL PREVIEW</h1>\n")

        res_seed = self.checked_update(tgt_missing, app_src_git, False, None, True)
        self.assertEqual(res_seed["status"], "applied", res_seed)
        self.assertIn(".agents/previews/style.css", res_seed["added"])
        self.assertEqual((tgt_missing / ".agents/previews/style.css").read_text(), ":root { --bg: #fff; }\n")
        self.assertEqual((tgt_missing / ".agents/previews/local-note.html").read_text(), "<h1>LOCAL PREVIEW</h1>\n")

        # 2. Existing custom style.css is never overwritten (even when source has style.css on disk)
        app_src_local = self.make_app_build_source("app-src-preview-local")
        write(app_src_local / ".agents/previews/style.css", "UPSTREAM CSS\n")
        write(app_src_local / ".agents/previews/factory.html", "<h1>FACTORY HTML</h1>\n")
        tgt_custom = self.root / "app-child-preview-custom"
        write(tgt_custom / "profiles/app-build/profile.json", json.dumps({"name": "app-build"}))
        write(tgt_custom / "CARIK-CHARTER.md", "CHARTER v1\n")
        write(tgt_custom / ".agents/previews/style.css", "CUSTOM CSS\n")

        res_keep = self.checked_update(tgt_custom, app_src_local, False, None, True)
        self.assertEqual(res_keep["status"], "applied", res_keep)
        self.assertEqual((tgt_custom / ".agents/previews/style.css").read_text(), "CUSTOM CSS\n")
        self.assertIn(".agents/previews/style.css", res_keep["protected_with_upstream_changes"])
        self.assertFalse((tgt_custom / ".agents/previews/factory.html").exists())

    def test_public_protects_sessions_directory(self) -> None:
        tgt = self.root / "pub-sessions"
        write(tgt / "AGENTS.md", "AGENTS v1\n")
        write(tgt / ".agents/sessions/2026-12-12--notes-scratchpad.md", "USER SCRATCHPAD\n")
        rel = self.make_release(
            "pub-rel-sessions",
            "AGENTS v2\n",
            owned_extra=[".agents/sessions/2026-12-12--notes-scratchpad.md"],
        )
        write(rel / ".agents/sessions/2026-12-12--notes-scratchpad.md", "UPSTREAM OVERWRITE\n")

        res = self.checked_update(tgt, rel, False, None, True)
        self.assertEqual(res["status"], "applied", res)
        self.assertEqual((tgt / ".agents/sessions/2026-12-12--notes-scratchpad.md").read_text(), "USER SCRATCHPAD\n")
        self.assertNotIn(".agents/sessions/2026-12-12--notes-scratchpad.md", res["updated"])

    def test_profile_override_rejects_wrong_profile_repurposing(self) -> None:
        app_src = self.make_app_build_source("app-src-repurpose")

        # 1. Established app-build vault cannot be forced to public
        app_tgt = self.root / "established-app"
        write(app_tgt / "profiles/app-build/profile.json", json.dumps({"name": "app-build"}))
        write(app_tgt / "CARIK-CHARTER.md", "CHARTER v1\n")
        self.assertEqual(self.checked_update(app_tgt, app_src, False, None, True)["status"], "applied")
        legacy_target(app_tgt)
        before_app = snapshot(app_tgt)
        res = self.checked_update(app_tgt, self.release, False, None, True, profile="public")
        self.assertEqual(res["status"], "rejected", res)
        self.assertIn("profile-mismatch", res["reason"])
        self.assertEqual(before_app, snapshot(app_tgt))

        # 2. Established public vault (no app-build markers) cannot be forced to app-build
        pub_tgt = self.root / "established-pub"
        write(pub_tgt / "AGENTS.md", "AGENTS v1\n")
        self.assertEqual(self.checked_update(pub_tgt, self.release, False, None, True)["status"], "applied")
        legacy_target(pub_tgt)
        before_pub = snapshot(pub_tgt)
        res = self.checked_update(pub_tgt, app_src, False, None, True, profile="app-build")
        self.assertEqual(res["status"], "rejected", res)
        self.assertIn("profile-mismatch", res["reason"])
        self.assertEqual(before_pub, snapshot(pub_tgt))

        # 3. Legacy public vault (no metadata, no app-build markers) cannot be forced to app-build
        legacy_pub = self.root / "legacy-pub"
        write(legacy_pub / "AGENTS.md", "AGENTS v1\n")
        before_legacy = snapshot(legacy_pub)
        res = update_carik.run_update(legacy_pub, app_src, False, None, True, profile="app-build")
        self.assertEqual(res["status"], "rejected", res)
        self.assertEqual("metadata-missing", res["reason"])
        self.assertEqual(before_legacy, snapshot(legacy_pub))

        # 4. Misconfigured app-build vault (public meta + markers) cannot be forced to public
        mis_app = self.root / "mis-app-force-pub"
        write(mis_app / "profiles/app-build/profile.json", json.dumps({"name": "app-build"}))
        write(mis_app / ".agents/carik-release.json", json.dumps({"schema_version": 1, "profile": "public", "upstream_owned_paths": ["AGENTS.md"], "upstream_skills": []}))
        before_mis = snapshot(mis_app)
        res = self.checked_update(mis_app, self.release, False, None, True, profile="public")
        self.assertEqual(res["status"], "rejected", res)
        self.assertIn("profile-mismatch", res["reason"])
        self.assertEqual(before_mis, snapshot(mis_app))

    def test_profile_correction_verifies_app_build_provenance_and_rejects_custom_collision(self) -> None:
        app_src = self.make_app_build_source("app-src-prov")
        orig_agy = (app_src / ".agents/hooks/antigravity-adapter.py").read_text(encoding="utf-8")
        write(app_src / ".agents/hooks/antigravity-adapter.py", orig_agy + "\n# adapter v2\n")
        write(app_src / ".agents/skills/custom-local/SKILL.md", "UPSTREAM CLAIMS CUSTOM\n")

        tgt = self.root / "mis-app-collision"
        write(tgt / "AGENTS.md", "CHILD AGENTS\n")
        write(tgt / "CARIK-CHARTER.md", "CHARTER v1\n")
        write(tgt / "profiles/app-build/profile.json", json.dumps({"name": "app-build"}))
        write(tgt / ".agents/hooks/antigravity-adapter.py", "# adapter v1\n")
        write(tgt / ".agents/skills/custom-local/SKILL.md", "MY LOCAL SKILL\n")
        write(
            tgt / ".agents/carik-release.json",
            json.dumps(
                {
                    "profile": "public",
                    "schema_version": 1, "release_zip_url": update_carik.DEFAULT_RELEASE_ZIP_URL,
                    "upstream_owned_paths": ["AGENTS.md", "CARIK-CHARTER.md"],
                    "upstream_skills": [],
                }
            ),
        )

        # Unrelated custom skill collision MUST still be rejected even during --profile app-build correction
        legacy_target(tgt)
        before = snapshot(tgt)
        res_rej = self.checked_update(tgt, app_src, False, None, True, profile="app-build")
        self.assertEqual(res_rej["status"], "rejected", res_rej)
        self.assertIn(".agents/skills/custom-local/", res_rej["reason"])
        self.assertEqual(before, snapshot(tgt))

        # Protecting the colliding custom skill lets verified app-build provenance succeed without adopting it
        write(tgt / ".agents/update-protect.txt", ".agents/skills/custom-local/\n")
        res_ok = self.checked_update(tgt, app_src, False, None, True, profile="app-build")
        self.assertEqual(res_ok["status"], "applied", res_ok)
        self.assertIn("# adapter v2\n", (tgt / ".agents/hooks/antigravity-adapter.py").read_text())
        self.assertEqual((tgt / ".agents/skills/custom-local/SKILL.md").read_text(), "MY LOCAL SKILL\n")
        updated_meta = json.loads((tgt / ".agents/carik-release.json").read_text())
        self.assertEqual(updated_meta["profile"], "app-build")
        self.assertNotIn("custom-local", updated_meta["upstream_skills"])

    def test_local_update_protect_resolves_drift_without_silent_adoption(self) -> None:
        for ship_extra in (False, True):
            with self.subTest(profile="public", ship_extra=ship_extra):
                tgt = self.root / f"pub-protect-drift-{ship_extra}"
                write(tgt / "AGENTS.md", "AGENTS v1\n")
                write(tgt / "LOCAL-ONLY.md", "MY LOCAL FILE\n")
                write(tgt / "UNPROTECTED.md", "UNPROTECTED LOCAL\n")
                write(tgt / ".agents/skills/local-skill/SKILL.md", "MY LOCAL SKILL\n")
                self.assertEqual(self.checked_update(tgt, self.release, False, None, True)["status"], "applied")

                rel_both = self.make_release(
                    f"rel-both-{ship_extra}",
                    "AGENTS v3\n",
                    owned_extra=["LOCAL-ONLY.md", "UNPROTECTED.md"],
                    skills_extra=["local-skill"],
                    ship_extra=ship_extra,
                )
                # Protecting only LOCAL-ONLY.md and local-skill still rejects UNPROTECTED.md
                write(tgt / ".agents/update-protect.txt", "LOCAL-ONLY.md\n.agents/skills/local-skill/\nAGENTS.md\n")
                rej = self.checked_update(tgt, rel_both, False, None, True)
                self.assertEqual(rej["status"], "rejected", rej)
                self.assertIn("UNPROTECTED.md", rej["reason"])
                self.assertNotIn("LOCAL-ONLY.md", rej["reason"])
                self.assertNotIn("local-skill", rej["reason"])

                # Release claiming only locally protected paths succeeds without adopting them
                rel_protected_only = self.make_release(
                    f"rel-prot-{ship_extra}",
                    "AGENTS v3\n",
                    owned_extra=["LOCAL-ONLY.md"],
                    skills_extra=["local-skill"],
                    ship_extra=ship_extra,
                )
                applied = self.checked_update(tgt, rel_protected_only, False, None, True)
                self.assertEqual(applied["status"], "applied", applied)
                self.assertEqual((tgt / "LOCAL-ONLY.md").read_text(), "MY LOCAL FILE\n")
                self.assertEqual((tgt / ".agents/skills/local-skill/SKILL.md").read_text(), "MY LOCAL SKILL\n")
                self.assertEqual((tgt / "AGENTS.md").read_text(), "AGENTS v2\n")  # opted out of already-owned AGENTS.md

                meta_after = json.loads((tgt / ".agents/carik-release.json").read_text())
                self.assertNotIn("LOCAL-ONLY.md", meta_after["upstream_owned_paths"])
                self.assertNotIn("local-skill", meta_after["upstream_skills"])
                self.assertIn("AGENTS.md", meta_after["upstream_owned_paths"])  # existing ownership preserved

                # Second run with update-protect.txt intact is a clean no-op
                noop = self.checked_update(tgt, rel_protected_only, False, None, False)
                self.assertEqual(noop["status"], "dry-run", noop)
                self.assertEqual((noop["counts"]["added"], noop["counts"]["updated"]), (0, 0), noop)

                # Removing protection proves no silent adoption: next run rejects again
                (tgt / ".agents/update-protect.txt").unlink()
                after_unprotect = self.checked_update(tgt, rel_protected_only, False, None, False)
                self.assertEqual(after_unprotect["status"], "rejected", after_unprotect)
                self.assertIn("LOCAL-ONLY.md", after_unprotect["reason"])
                self.assertIn(".agents/skills/local-skill/", after_unprotect["reason"])

        # App-build profile with preexisting metadata: local opt-out resolves skill drift without adoption
        app_src_v1 = self.make_app_build_source("app-src-med1-v1")
        app_tgt = self.root / "app-tgt-med1"
        write(app_tgt / "profiles/app-build/profile.json", json.dumps({"name": "app-build"}))
        write(app_tgt / "CARIK-CHARTER.md", "CHARTER v1\n")
        write(app_tgt / ".agents/skills/team-local/SKILL.md", "LOCAL TEAM SKILL\n")
        self.assertEqual(self.checked_update(app_tgt, app_src_v1, False, None, True)["status"], "applied")

        app_src_v2 = self.make_app_build_source("app-src-med1-v2")
        write(app_src_v2 / ".agents/skills/team-local/SKILL.md", "UPSTREAM COLLIDER SKILL\n")
        write(app_src_v2 / "CARIK-CHARTER.md", "CHARTER v3\n")

        # Without protection: rejected
        rej_app = self.checked_update(app_tgt, app_src_v2, False, None, True)
        self.assertEqual(rej_app["status"], "rejected", rej_app)
        self.assertIn(".agents/skills/team-local/", rej_app["reason"])

        # With protection: applied, skill untouched, not adopted, second run is no-op
        write(app_tgt / ".agents/update-protect.txt", ".agents/skills/team-local/\n")
        ok_app = self.checked_update(app_tgt, app_src_v2, False, None, True)
        self.assertEqual(ok_app["status"], "applied", ok_app)
        self.assertEqual((app_tgt / "CARIK-CHARTER.md").read_text(), "CHARTER v3\n")
        self.assertEqual((app_tgt / ".agents/skills/team-local/SKILL.md").read_text(), "LOCAL TEAM SKILL\n")
        app_meta = json.loads((app_tgt / ".agents/carik-release.json").read_text())
        self.assertNotIn("team-local", app_meta["upstream_skills"])
        noop_app = self.checked_update(app_tgt, app_src_v2, False, None, False)
        self.assertEqual((noop_app["counts"]["added"], noop_app["counts"]["updated"]), (0, 0), noop_app)

        # Removing protection rejects again (no silent adoption)
        (app_tgt / ".agents/update-protect.txt").unlink()
        rej_again = self.checked_update(app_tgt, app_src_v2, False, None, False)
        self.assertEqual(rej_again["status"], "rejected", rej_again)
        self.assertIn(".agents/skills/team-local/", rej_again["reason"])

    def test_protected_and_ignored_symlinks_do_not_reject_or_dereference(self) -> None:
        outside = self.root / "outside-secret.md"
        write(outside, "OUTSIDE CONTENT\n")

        # 1. Public profile: symlinks in protected/ignored zones do not reject or dereference
        pub = self.root / "pub-prot-symlink"
        write(pub / "AGENTS.md", "AGENTS v1\n")
        write(pub / ".agents/update-protect.txt", "CARIK-CHARTER.md\n")
        (pub / "raw-kb").mkdir(parents=True)
        (pub / "raw-kb/SOURCES.md").symlink_to(outside)
        (pub / ".agents").mkdir(parents=True, exist_ok=True)
        (pub / ".agents/SOUL.md").symlink_to(outside)
        (pub / "CARIK-CHARTER.md").symlink_to(outside)

        rel = self.make_release("rel-prot-sym", "AGENTS v2\n", owned_extra=["CARIK-CHARTER.md"])
        write(rel / ".agents/SOUL.md", "UPSTREAM SOUL\n")
        write(rel / "CARIK-CHARTER.md", "UPSTREAM CHARTER\n")

        res = self.checked_update(pub, rel, False, None, True)
        self.assertEqual(res["status"], "applied", res)
        self.assertEqual((pub / "AGENTS.md").read_text(), "AGENTS v2\n")
        self.assertEqual(outside.read_text(), "OUTSIDE CONTENT\n")
        for sym_rel in ("raw-kb/SOURCES.md", ".agents/SOUL.md", "CARIK-CHARTER.md"):
            self.assertNotIn(sym_rel, res["protected_with_upstream_changes"])

        # 2. App-build profile: symlink at protected AGENTS.md does not reject or dereference
        app_src = self.make_app_build_source("app-src-prot-sym")
        app_tgt = self.root / "app-prot-symlink"
        write(app_tgt / "profiles/app-build/profile.json", json.dumps({"name": "app-build"}))
        write(app_tgt / "CARIK-CHARTER.md", "CHARTER v1\n")
        (app_tgt / "AGENTS.md").symlink_to(outside)

        res_app = self.checked_update(app_tgt, app_src, False, None, True)
        self.assertEqual(res_app["status"], "applied", res_app)
        self.assertEqual((app_tgt / "CARIK-CHARTER.md").read_text(), "CHARTER v2\n")
        self.assertNotIn("AGENTS.md", res_app["protected_with_upstream_changes"])
        self.assertEqual(outside.read_text(), "OUTSIDE CONTENT\n")

    def test_local_opt_out_prevents_missing_seed_and_fallback_css(self) -> None:
        # 1. Public missing seed opted out
        pub = self.root / "pub-optout-seed"
        write(pub / "AGENTS.md", "AGENTS v1\n")
        write(pub / ".agents/update-protect.txt", "SCOPE.md\n.agents/SOUL.md\n")
        rel = self.make_release("rel-optout-seed", "AGENTS v2\n")
        write(rel / ".agents/SOUL.md", "UPSTREAM SOUL\n")

        res_pub = self.checked_update(pub, rel, False, None, True)
        self.assertEqual(res_pub["status"], "applied", res_pub)
        self.assertFalse((pub / "SCOPE.md").exists())
        self.assertFalse((pub / ".agents/SOUL.md").exists())
        self.assertTrue((pub / ".agents/Memory.md").is_file())

        # 2. App-build missing seed + fallback CSS opted out
        app_src = self.make_app_build_source("app-src-optout-seed")
        write(app_src / ".agents/SOUL.md", "FACTORY SOUL\n")
        write(app_src / "scripts/preview_artifact.py", 'DEFAULT_CSS = ":root { --bg: #fff; }\\n"\n')
        app_tgt = self.root / "app-optout-seed"
        write(app_tgt / "profiles/app-build/profile.json", json.dumps({"name": "app-build"}))
        write(app_tgt / "CARIK-CHARTER.md", "CHARTER v1\n")
        write(app_tgt / ".agents/update-protect.txt", ".agents/SOUL.md\n.agents/previews/style.css\n")

        res_app = self.checked_update(app_tgt, app_src, False, None, True)
        self.assertEqual(res_app["status"], "applied", res_app)
        self.assertFalse((app_tgt / ".agents/SOUL.md").exists())
        self.assertFalse((app_tgt / ".agents/previews/style.css").exists())

    def test_incoming_empty_protected_user_paths_cannot_subtract_protections(self) -> None:
        # Packaged app-build release with empty protected_user_paths trying to claim project docs
        pkg = self.make_app_build_source("pkg-app-empty-prot")
        write(pkg / "AGENTS.md", "OVERWRITE AGENTS\n")
        write(pkg / "WORKFLOW.md", "OVERWRITE WORKFLOW\n")
        write(pkg / "CREATIVE-LAW.md", "OVERWRITE LAW\n")
        write(pkg / "docs/guide.md", "OVERWRITE DOCS\n")
        write(pkg / "CUSTOM-PROTECTED.md", "OVERWRITE CUSTOM\n")
        write(pkg / "CARIK-CHARTER.md", "CHARTER v2\n")
        write(
            pkg / ".agents/carik-release.json",
            json.dumps(
                {
                    "schema_version": 1,
                    "profile": "app-build",
                    "built_date": "2026-12-13",
                    "upstream_skills": ["owner-persona"],
                    "upstream_owned_paths": [
                        *update_carik.APP_BUILD_UPSTREAM_OWNED_PATHS,
                        "AGENTS.md",
                        "WORKFLOW.md",
                        "CREATIVE-LAW.md",
                        "docs/",
                        "CUSTOM-PROTECTED.md",
                    ],
                    "protected_user_paths": [],
                }
            ),
        )

        tgt = self.root / "app-tgt-union-prot"
        write(tgt / "profiles/app-build/profile.json", json.dumps({"name": "app-build"}))
        write(tgt / "AGENTS.md", "MY AGENTS\n")
        write(tgt / "WORKFLOW.md", "MY WORKFLOW\n")
        write(tgt / "CREATIVE-LAW.md", "MY LAW\n")
        write(tgt / "docs/guide.md", "MY DOCS\n")
        write(tgt / "CUSTOM-PROTECTED.md", "MY CUSTOM\n")
        write(tgt / "CARIK-CHARTER.md", "CHARTER v1\n")
        write(
            tgt / ".agents/carik-release.json",
            json.dumps(
                {
                    "schema_version": 1,
                    "profile": "app-build",
                    "upstream_skills": [],
                    "upstream_owned_paths": ["CARIK-CHARTER.md", ".agents/carik-release.json", "profiles/"],
                    "protected_user_paths": ["CUSTOM-PROTECTED.md"],
                }
            ),
        )

        self.assertEqual(self.checked_update(tgt,pkg,False,None,True)['status'],'rejected')
        (pkg/update_carik.META).unlink()
        res = self.checked_update(tgt, pkg, False, None, True)
        self.assertEqual(res["status"], "applied", res)
        self.assertEqual((tgt / "CARIK-CHARTER.md").read_text(), "CHARTER v2\n")
        self.assertEqual((tgt / "AGENTS.md").read_text(), "MY AGENTS\n")
        self.assertEqual((tgt / "WORKFLOW.md").read_text(), "MY WORKFLOW\n")
        self.assertEqual((tgt / "CREATIVE-LAW.md").read_text(), "MY LAW\n")
        self.assertEqual((tgt / "docs/guide.md").read_text(), "MY DOCS\n")
        self.assertEqual((tgt / "CUSTOM-PROTECTED.md").read_text(), "MY CUSTOM\n")

        # Second apply is a clean no-op
        noop = self.checked_update(tgt, pkg, False, None, False)
        self.assertEqual(noop["status"], "dry-run", noop)
        self.assertEqual((noop["counts"]["added"], noop["counts"]["updated"]), (0, 0), noop)

    def make_release_with_manifest(
        self,
        name: str,
        agents: str,
        harness_owned: dict[str, dict],
        retired: list[str],
        profile: str = "public",
    ) -> Path:
        rel = self.root / name
        skills = sorted(harness_owned.keys())
        meta = {
            "schema_version": 1,
            "profile": profile,
            "upstream_skills": skills,
            "upstream_owned_paths": [
                "AGENTS.md",
                ".agents/carik-release.json",
                ".agents/skills/manifest.json",
            ],
        }
        write(rel / ".agents/carik-release.json", json.dumps(meta))
        write(rel / "AGENTS.md", agents)
        write(
            rel / ".agents/skills/manifest.json",
            json.dumps(
                {
                    "schema_version": 1,
                    "harness_owned": harness_owned,
                    "retired": retired,
                },
                indent=2,
            )
            + "\n",
        )
        for skill in skills:
            write(rel / ".agents/skills" / skill / "SKILL.md", f"{skill} content\n")
        return rel

    def test_retired_manifest_merge_zero_collision_and_tombstone_preservation(self) -> None:
        tgt = self.root / "retire-merge-tgt"
        write(tgt / "AGENTS.md", "AGENTS v1\n")
        write(tgt / ".agents/skills/alpha/SKILL.md", "alpha v1\n")
        write(tgt / ".agents/skills/custom-local/SKILL.md", "custom local\n")
        write(
            tgt / ".agents/skills/manifest.json",
            json.dumps(
                {
                    "schema_version": 1,
                    "harness_owned": {
                        "alpha": {"generated": "universal", "publish_user": False},
                        "old-skill": {"generated": "universal", "publish_user": False},
                        "custom-local": {"generated": "custom", "publish_user": False},
                    },
                    "retired": ["ancient-tombstone"],
                },
                indent=2,
            )
            + "\n",
        )
        # Owner already removed .agents/skills/old-skill/ before applying retirement release
        rel = self.make_release_with_manifest(
            "retire-merge-rel",
            "AGENTS v2\n",
            harness_owned={"alpha": {"generated": "universal", "publish_user": False}},
            retired=["old-skill", "legacy-one"],
        )

        res = self.checked_update(tgt, rel, False, None, True)
        self.assertEqual(res["status"], "applied", res)
        merged = json.loads((tgt / ".agents/skills/manifest.json").read_text(encoding="utf-8"))
        self.assertIn("alpha", merged["harness_owned"])
        self.assertIn("custom-local", merged["harness_owned"])
        self.assertNotIn("old-skill", merged["harness_owned"])
        self.assertEqual(merged["retired"], ["old-skill", "legacy-one", "ancient-tombstone"])
        self.assertTrue(set(merged["harness_owned"]).isdisjoint(set(merged["retired"])))

        # Idempotent on second run
        noop = self.checked_update(tgt, rel, False, None, False)
        self.assertEqual(noop["status"], "dry-run", noop)
        self.assertEqual((noop["counts"]["added"], noop["counts"]["updated"]), (0, 0), noop)

    def test_retired_skill_active_dir_without_baseline_fails_closed(self) -> None:
        tgt = self.root / "retire-nobaseline-tgt"
        rel_v1 = self.make_release_with_manifest(
            "retire-nobaseline-v1",
            "AGENTS v1\n",
            harness_owned={
                "alpha": {"generated": "universal", "publish_user": False},
                "old-skill": {"generated": "universal", "publish_user": False},
            },
            retired=[],
        )
        write(tgt / "AGENTS.md", "AGENTS v0\n")
        self.assertEqual(self.checked_update(tgt, rel_v1, False, None, True)["status"], "applied")

        rel_v2 = self.make_release_with_manifest(
            "retire-nobaseline-v2",
            "AGENTS v2\n",
            harness_owned={"alpha": {"generated": "universal", "publish_user": False}},
            retired=["old-skill"],
        )
        legacy_target(tgt)
        before = snapshot(tgt)
        for apply in (False, True):
            code, out = self.run_main(
                "--target",
                str(tgt),
                "--source",
                str(rel_v2),
                *(("--apply",) if apply else ()),
            )
            self.assertEqual((code, out["status"]), (1, "rejected"), out)
            self.assertIn("retirement-conflict", out["reason"])
            self.assertIn(".agents/skills/old-skill/", out["retirement_conflicts"])
        self.assertEqual(before, snapshot(tgt))
        self.assertTrue((tgt / ".agents/skills/old-skill/SKILL.md").is_file())

    def test_retired_skill_skipped_release_fails_closed_then_succeeds_after_owner_removal(self) -> None:
        tgt = self.root / "retire-skip-tgt"
        rel_v1 = self.make_release_with_manifest(
            "retire-skip-v1",
            "AGENTS v1\n",
            harness_owned={
                "alpha": {"generated": "universal", "publish_user": False},
                "beta": {"generated": "universal", "publish_user": False},
            },
            retired=[],
        )
        write(tgt / "AGENTS.md", "AGENTS v0\n")
        self.assertEqual(self.checked_update(tgt, rel_v1, False, None, True)["status"], "applied")

        # Skip v2 (which retired beta) and jump directly to v3 (beta retired, gamma added)
        rel_v3 = self.make_release_with_manifest(
            "retire-skip-v3",
            "AGENTS v3\n",
            harness_owned={
                "alpha": {"generated": "universal", "publish_user": False},
                "gamma": {"generated": "universal", "publish_user": False},
            },
            retired=["beta"],
        )
        legacy_target(tgt)
        before = snapshot(tgt)
        rej = self.checked_update(tgt, rel_v3, False, None, True)
        self.assertEqual(rej["status"], "rejected", rej)
        self.assertIn("retirement-conflict", rej["reason"])
        self.assertEqual(before, snapshot(tgt))

        # Owner manually removes retired beta directory, then v3 applies cleanly and is idempotent
        (tgt / ".agents/skills/beta/SKILL.md").unlink()
        (tgt / ".agents/skills/beta").rmdir()
        applied = self.checked_update(tgt, rel_v3, False, None, True)
        self.assertEqual(applied["status"], "applied", applied)
        self.assertTrue((tgt / ".agents/skills/gamma/SKILL.md").is_file())
        merged = json.loads((tgt / ".agents/skills/manifest.json").read_text(encoding="utf-8"))
        self.assertNotIn("beta", merged["harness_owned"])
        self.assertIn("beta", merged["retired"])
        self.assertIn("gamma", merged["harness_owned"])

        noop = self.checked_update(tgt, rel_v3, False, None, False)
        self.assertEqual((noop["counts"]["added"], noop["counts"]["updated"]), (0, 0), noop)

    def test_retired_skill_modified_extra_file_and_custom_collision_fail_closed(self) -> None:
        for mode in ("modified", "extra_file", "custom_same_name"):
            with self.subTest(mode=mode):
                tgt = self.root / f"retire-collision-{mode}"
                write(tgt / "AGENTS.md", "AGENTS v1\n")
                if mode == "custom_same_name":
                    # Never in target upstream_skills; user authored a custom skill with the same name
                    write(tgt / ".agents/skills/old-skill/SKILL.md", "MY CUSTOM SAME-NAME SKILL\n")
                    write(
                        tgt / ".agents/carik-release.json",
                        json.dumps(
                            {
                                "schema_version": 1,
                                "profile": "public",
                                "upstream_skills": ["alpha"],
                                "upstream_owned_paths": [
                                    "AGENTS.md",
                                    ".agents/carik-release.json",
                                    ".agents/skills/manifest.json",
                                ],
                            }
                        ),
                    )
                else:
                    rel_v1 = self.make_release_with_manifest(
                        f"retire-col-v1-{mode}",
                        "AGENTS v1\n",
                        harness_owned={
                            "alpha": {"generated": "universal", "publish_user": False},
                            "old-skill": {"generated": "universal", "publish_user": False},
                        },
                        retired=[],
                    )
                    self.assertEqual(self.checked_update(tgt, rel_v1, False, None, True)["status"], "applied")
                    if mode == "modified":
                        write(tgt / ".agents/skills/old-skill/SKILL.md", "LOCALLY EDITED SKILL\n")
                    else:
                        write(tgt / ".agents/skills/old-skill/extra-notes.md", "USER EXTRA FILE\n")

                rel_v2 = self.make_release_with_manifest(
                    f"retire-col-v2-{mode}",
                    "AGENTS v2\n",
                    harness_owned={"alpha": {"generated": "universal", "publish_user": False}},
                    retired=["old-skill"],
                )
                legacy_target(tgt)
                before = snapshot(tgt)
                for apply in (False, True):
                    res = self.checked_update(tgt, rel_v2, False, None, apply)
                    self.assertEqual(res["status"], "rejected", res)
                    self.assertIn("retirement-conflict", res["reason"])
                    self.assertIn(".agents/skills/old-skill/", res["retirement_conflicts"])
                self.assertEqual(before, snapshot(tgt))

    def test_retired_skill_symlink_and_nested_symlink_rejected(self) -> None:
        for mode in ("dir_symlink", "nested_file_symlink"):
            with self.subTest(mode=mode):
                tgt = self.root / f"retire-sym-{mode}"
                outside_dir = self.root / f"outside-dir-{mode}"
                outside_dir.mkdir()
                outside_file = outside_dir / "keep.md"
                write(outside_file, "DO NOT DELETE\n")

                write(tgt / "AGENTS.md", "AGENTS v1\n")
                (tgt / ".agents/skills").mkdir(parents=True, exist_ok=True)
                if mode == "dir_symlink":
                    (tgt / ".agents/skills/old-skill").symlink_to(outside_dir, target_is_directory=True)
                else:
                    write(tgt / ".agents/skills/old-skill/SKILL.md", "old\n")
                    (tgt / ".agents/skills/old-skill/link.md").symlink_to(outside_file)

                rel = self.make_release_with_manifest(
                    f"retire-sym-rel-{mode}",
                    "AGENTS v2\n",
                    harness_owned={"alpha": {"generated": "universal", "publish_user": False}},
                    retired=["old-skill"],
                )
                legacy_target(tgt)
                before = snapshot(tgt)
                for apply in (False, True):
                    res = self.checked_update(tgt, rel, False, None, apply)
                    self.assertEqual(res["status"], "rejected", res)
                    self.assertIn("symlink", res["reason"].lower())
                self.assertEqual(before, snapshot(tgt))
                self.assertEqual(outside_file.read_text(encoding="utf-8"), "DO NOT DELETE\n")

    def test_retired_manifest_update_rolls_back_on_mid_write_failure(self) -> None:
        tgt = self.root / "retire-rollback-tgt"
        rel_v1 = self.make_release_with_manifest(
            "retire-rb-v1",
            "AGENTS v1\n",
            harness_owned={
                "alpha": {"generated": "universal", "publish_user": False},
                "old-skill": {"generated": "universal", "publish_user": False},
            },
            retired=[],
        )
        write(tgt / "AGENTS.md", "AGENTS v0\n")
        self.assertEqual(self.checked_update(tgt, rel_v1, False, None, True)["status"], "applied")
        # Owner removes old-skill so retirement merge is allowed to proceed
        (tgt / ".agents/skills/old-skill/SKILL.md").unlink()
        (tgt / ".agents/skills/old-skill").rmdir()

        rel_v2 = self.make_release_with_manifest(
            "retire-rb-v2",
            "AGENTS v2\n",
            harness_owned={
                "alpha": {"generated": "universal", "publish_user": False},
                "beta": {"generated": "universal", "publish_user": False},
            },
            retired=["old-skill"],
        )
        legacy_target(tgt)
        before = snapshot(tgt)
        with self.fail_third_target_write():
            res = self.checked_update(tgt, rel_v2, False, None, True)
        self.assertEqual(res["status"], "rolled_back", res)
        self.verify_rollback(tgt,before,res)

    def test_public_profile_manifest_keeps_empty_retired_and_repo_source_isolated(self) -> None:
        tgt = self.root / "pub-retire-iso"
        write(tgt / "AGENTS.md", "AGENTS v1\n")
        write(
            tgt / ".agents/skills/manifest.json",
            json.dumps(
                {
                    "schema_version": 1,
                    "harness_owned": {"alpha": {"generated": "universal", "publish_user": False}},
                    "retired": [],
                },
                indent=2,
            )
            + "\n",
        )
        rel = self.make_release_with_manifest(
            "pub-retire-iso-rel",
            "AGENTS v2\n",
            harness_owned={"alpha": {"generated": "universal", "publish_user": False}},
            retired=[],
            profile="public",
        )
        res = self.checked_update(tgt, rel, False, None, True)
        self.assertEqual(res["status"], "applied", res)
        merged = json.loads((tgt / ".agents/skills/manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(merged["retired"], [])
        self.assertIn("alpha", merged["harness_owned"])
        self.assertNotIn("orca-bots", merged["harness_owned"])
        self.assertTrue((tgt / ".agents/skills/alpha/SKILL.md").is_file())
        self.assertFalse((tgt / ".agents/skills/orca-bots").exists())
        rel_meta = json.loads((tgt / ".agents/carik-release.json").read_text(encoding="utf-8"))
        self.assertIn("alpha", rel_meta["upstream_skills"])
        self.assertNotIn("orca-bots", rel_meta["upstream_skills"])

        # Verify live repository public manifest remains isolated with retired: ["carik-guided-goal", "goal"] and 43 skills
        repo_root = Path(__file__).resolve().parents[4]
        public_manifest = repo_root / "work/build/carik-source/.agents/skills/manifest.json"
        if public_manifest.is_file():
            pub_data = json.loads(public_manifest.read_text(encoding="utf-8"))
            self.assertEqual(pub_data.get("retired"), ["carik-guided-goal", "goal"])
            self.assertEqual(len(pub_data.get("harness_owned", {})), 43)
            self.assertIn("subagents-management", pub_data.get("harness_owned", {}))
            self.assertIn("pane-management", pub_data.get("harness_owned", {}))
            self.assertNotIn("orca-bots", pub_data.get("harness_owned", {}))
            self.assertNotIn("skill-eval", pub_data.get("harness_owned", {}))

    def test_contradictory_source_manifest_rejected_with_absent_and_existing_dst(self) -> None:
        for has_dst_manifest in (False, True):
            for kind in ("harness_owned", "vault_owned", "upstream_skills"):
                with self.subTest(has_dst_manifest=has_dst_manifest, kind=kind):
                    tgt = self.root / f"contra-tgt-{has_dst_manifest}-{kind}"
                    write(tgt / "AGENTS.md", "AGENTS v1\n")
                    if has_dst_manifest:
                        write(
                            tgt / ".agents/skills/manifest.json",
                            json.dumps(
                                {
                                    "schema_version": 1,
                                    "harness_owned": {
                                        "alpha": {"generated": "universal", "publish_user": False}
                                    },
                                    "retired": [],
                                },
                                indent=2,
                            )
                            + "\n",
                        )

                    rel = self.root / f"contra-rel-{has_dst_manifest}-{kind}"
                    manifest_obj: dict = {
                        "schema_version": 1,
                        "harness_owned": {"alpha": {"generated": "universal", "publish_user": False}},
                        "retired": ["old-skill"],
                    }
                    rel_upstream = ["alpha"]
                    if kind == "harness_owned":
                        manifest_obj["harness_owned"]["old-skill"] = {
                            "generated": "universal",
                            "publish_user": False,
                        }
                        rel_upstream.append("old-skill")
                        write(rel / ".agents/skills/old-skill/SKILL.md", "contradictory\n")
                    elif kind == "vault_owned":
                        manifest_obj["vault_owned"] = {
                            "old-skill": {"generated": "custom", "publish_user": False}
                        }
                    else:
                        rel_upstream.append("old-skill")
                        write(rel / ".agents/skills/old-skill/SKILL.md", "contradictory\n")

                    write(
                        rel / ".agents/carik-release.json",
                        json.dumps(
                            {
                                "schema_version": 1,
                                "profile": "public",
                                "upstream_skills": rel_upstream,
                                "upstream_owned_paths": [
                                    "AGENTS.md",
                                    ".agents/carik-release.json",
                                    ".agents/skills/manifest.json",
                                ],
                            }
                        ),
                    )
                    write(rel / "AGENTS.md", "AGENTS v2\n")
                    write(rel / ".agents/skills/alpha/SKILL.md", "alpha\n")
                    write(rel / ".agents/skills/manifest.json", json.dumps(manifest_obj, indent=2) + "\n")

                    legacy_target(tgt)
                    before = snapshot(tgt)
                    for apply in (False, True):
                        res = self.checked_update(tgt, rel, False, None, apply)
                        self.assertEqual(res["status"], "rejected", res)
                        self.assertIn("retirement-conflict", res["reason"])
                        self.assertIn(".agents/skills/old-skill/", res["retirement_conflicts"])
                    self.assertEqual(before, snapshot(tgt))

    def test_planned_skill_write_under_destination_retired_tombstone_rejected(self) -> None:
        tgt = self.root / "dst-tombstone-write-tgt"
        write(tgt / "AGENTS.md", "AGENTS v1\n")
        write(
            tgt / ".agents/skills/manifest.json",
            json.dumps(
                {
                    "schema_version": 1,
                    "harness_owned": {"alpha": {"generated": "universal", "publish_user": False}},
                    "retired": ["legacy-tomb"],
                },
                indent=2,
            )
            + "\n",
        )
        rel = self.make_release_with_manifest(
            "dst-tombstone-write-rel",
            "AGENTS v2\n",
            harness_owned={
                "alpha": {"generated": "universal", "publish_user": False},
                "legacy-tomb": {"generated": "universal", "publish_user": False},
            },
            retired=[],
        )
        legacy_target(tgt)
        before = snapshot(tgt)
        for apply in (False, True):
            res = self.checked_update(tgt, rel, False, None, apply)
            self.assertEqual(res["status"], "rejected", res)
            self.assertIn("retirement-conflict", res["reason"])
            self.assertIn(".agents/skills/legacy-tomb/", res["retirement_conflicts"])
        self.assertEqual(before, snapshot(tgt))

    def test_protected_manifest_still_enforces_retirement_conflict_both_modes(self) -> None:
        tgt = self.root / "prot-manifest-retire-tgt"
        write(tgt / "AGENTS.md", "AGENTS v0\n")
        rel_v1 = self.make_release_with_manifest(
            "prot-manifest-retire-v1",
            "AGENTS v1\n",
            harness_owned={
                "alpha": {"generated": "universal", "publish_user": False},
                "old-skill": {"generated": "universal", "publish_user": False},
            },
            retired=[],
        )
        self.assertEqual(self.checked_update(tgt, rel_v1, False, None, True)["status"], "applied")

        # Locally protect .agents/skills/manifest.json
        write(tgt / ".agents/update-protect.txt", ".agents/skills/manifest.json\n")
        manifest_before_bytes = (tgt / ".agents/skills/manifest.json").read_bytes()

        rel_v2 = self.make_release_with_manifest(
            "prot-manifest-retire-v2",
            "AGENTS v2\n",
            harness_owned={"alpha": {"generated": "universal", "publish_user": False}},
            retired=["old-skill"],
        )
        legacy_target(tgt)
        before = snapshot(tgt)
        for apply in (False, True):
            res = self.checked_update(tgt, rel_v2, False, None, apply)
            self.assertEqual(res["status"], "rejected", res)
            self.assertIn("retirement-conflict", res["reason"])
            self.assertIn(".agents/skills/old-skill/", res["retirement_conflicts"])
        self.assertEqual(before, snapshot(tgt))

        # After owner removes the retired directory, update succeeds while keeping manifest.json locally protected
        (tgt / ".agents/skills/old-skill/SKILL.md").unlink()
        (tgt / ".agents/skills/old-skill").rmdir()
        applied = self.checked_update(tgt, rel_v2, False, None, True)
        self.assertEqual(applied["status"], "applied", applied)
        self.assertEqual((tgt / "AGENTS.md").read_text(encoding="utf-8"), "AGENTS v2\n")
        self.assertEqual((tgt / ".agents/skills/manifest.json").read_bytes(), manifest_before_bytes)

    def test_gitignore_remains_user_owned_during_updates(self) -> None:
        # 1. Public profile update must never overwrite user-owned .gitignore
        pub_target = self.root / "gitignore-pub-target"
        write(pub_target / "AGENTS.md", "AGENTS v1\n")
        write(pub_target / ".gitignore", "# owner custom rules\nmy-secret-dir/\n")
        rel = self.make_release("gitignore-pub-rel", "AGENTS v2\n")
        write(rel / ".gitignore", "# upstream default\ngenerated_images/\n")
        res_pub = self.checked_update(pub_target, rel, False, None, True)
        self.assertEqual(res_pub["status"], "applied", res_pub)
        self.assertNotIn(".gitignore", res_pub["added"] + res_pub["updated"])
        self.assertEqual(
            (pub_target / ".gitignore").read_text(encoding="utf-8"),
            "# owner custom rules\nmy-secret-dir/\n",
        )

        # 2. App-build profile update must also never overwrite user-owned .gitignore
        src = self.make_app_build_source("gitignore-app-src")
        write(src / ".gitignore", "# factory default\ngenerated_images/\n")
        app_target = self.root / "gitignore-app-target"
        write(app_target / "profiles/app-build/profile.json", json.dumps({"name": "app-build", "pipeline": ["research"]}))
        write(app_target / "AGENTS.md", "# App\n")
        write(app_target / ".gitignore", "# app owner rules\nlocal-cache/\n")
        res_app = self.checked_update(app_target, src, False, None, True)
        self.assertEqual(res_app["status"], "applied", res_app)
        self.assertNotIn(".gitignore", res_app["added"] + res_app["updated"])
        self.assertEqual(
            (app_target / ".gitignore").read_text(encoding="utf-8"),
            "# app owner rules\nlocal-cache/\n",
        )

    def test_app_build_debt_seed_protect_optout_and_media_propagation(self) -> None:
        src = self.make_app_build_source("debt-media-src")
        # Factory checkout may carry a private .agents/Debt.md that must NEVER leak into derived vaults
        write(src / ".agents/Debt.md", "# Private Factory Debt\nDEBT-9999 factory secret\n")
        write(
            src / "profiles/app-build/templates/.agents/Debt.md",
            "---\ntitle: Engineering Debt\ndate: {{DATE}}\nupdated: {{DATE}}\ntype: debt-ledger\nstatus: active\n---\n\n# Engineering Debt\n",
        )
        write(src / ".agents/skills/harness-aware/SKILL.md", "---\nname: harness-aware\ndescription: test\n---\n")
        write(src / ".agents/skills/harness-aware/references/generated-media.md", "# Generated Media Retention\n")
        write(src / ".agents/hooks/public-pretool.py", "# public-pretool v2\n", 0o755)
        orig_agy = (src / ".agents/hooks/antigravity-adapter.py").read_text(encoding="utf-8")
        write(src / ".agents/hooks/antigravity-adapter.py", orig_agy + "\n# agy-adapter v2\n", 0o755)
        # Register harness-aware in source skill manifest
        manifest = json.loads((src / ".agents/skills/manifest.json").read_text(encoding="utf-8"))
        manifest["harness_owned"]["harness-aware"] = {"publish_user": True}
        write(src / ".agents/skills/manifest.json", json.dumps(manifest))

        # 1. Missing .agents/Debt.md -> seeded from profiles/app-build/templates/.agents/Debt.md (NOT factory private Debt.md)
        t_seed = self.root / "debt-seed-target"
        write(t_seed / "profiles/app-build/profile.json", json.dumps({"name": "app-build"}))
        write(t_seed / "AGENTS.md", "# App\n")
        res_seed = self.checked_update(t_seed, src, False, None, True)
        self.assertEqual(res_seed["status"], "applied", res_seed)
        self.assertIn(".agents/Debt.md", res_seed["added"])
        seeded_text = (t_seed / ".agents/Debt.md").read_text(encoding="utf-8")
        self.assertIn("# Engineering Debt", seeded_text)
        self.assertNotIn("DEBT-9999", seeded_text)
        self.assertNotIn("{{DATE}}", seeded_text)
        # Also verify harness-aware/references/generated-media.md + updated hooks propagated
        self.assertIn(".agents/skills/harness-aware/references/generated-media.md", res_seed["added"])
        self.assertIn(".agents/hooks/vault-boundary-guard.py", res_seed["added"])
        self.assertIn(".agents/hooks/public-pretool.py", res_seed["added"])
        self.assertIn(".agents/hooks/antigravity-adapter.py", res_seed["added"])
        self.assertTrue((t_seed / ".agents/skills/harness-aware/references/generated-media.md").is_file())

        # 2. Existing .agents/Debt.md -> preserved in skipped_protected, never overwritten
        t_keep = self.root / "debt-keep-target"
        write(t_keep / "profiles/app-build/profile.json", json.dumps({"name": "app-build"}))
        write(t_keep / "AGENTS.md", "# App\n")
        write(t_keep / ".agents/Debt.md", "# Project Debt\nDEBT-0001 owner debt\n")
        res_keep = self.checked_update(t_keep, src, False, None, True)
        self.assertEqual(res_keep["status"], "applied", res_keep)
        self.assertNotIn(".agents/Debt.md", res_keep["added"] + res_keep["updated"])
        self.assertIn(".agents/Debt.md", res_keep["skipped_protected"])
        self.assertEqual(
            (t_keep / ".agents/Debt.md").read_text(encoding="utf-8"),
            "# Project Debt\nDEBT-0001 owner debt\n",
        )

        # 3. update-protect.txt opt-out prevents seeding .agents/Debt.md when absent
        t_optout = self.root / "debt-optout-target"
        write(t_optout / "profiles/app-build/profile.json", json.dumps({"name": "app-build"}))
        write(t_optout / "AGENTS.md", "# App\n")
        write(t_optout / ".agents/update-protect.txt", ".agents/Debt.md\n")
        res_opt = self.checked_update(t_optout, src, False, None, True)
        self.assertEqual(res_opt["status"], "applied", res_opt)
        self.assertNotIn(".agents/Debt.md", res_opt["added"] + res_opt["updated"])
        self.assertIn(".agents/Debt.md", res_opt["skipped_protected"])
        self.assertFalse((t_optout / ".agents/Debt.md").exists())

    def test_app_build_anti_translationese_retirement_conflict_and_recovery(self) -> None:
        # Simulate an app-build child vault that still has active .agents/skills/anti-translationese/
        src = self.make_app_build_source("retire-anti-trans-src")
        write(
            src / ".agents/skills/id-prose/SKILL.md",
            "---\nname: id-prose\ndescription: Consolidated Indonesian prose skill.\n---\n\n# id-prose\n",
        )
        write(
            src / ".agents/skills/manifest.json",
            json.dumps(
                {
                    "global_only": [],
                    "harness_owned": {
                        "id-prose": {"generated": "universal", "live_data": [], "publish_user": False},
                        "update-carik": {"generated": "universal", "live_data": [], "publish_user": False},
                    },
                    "retired": ["anti-translationese"],
                    "schema_version": 1,
                },
                indent=2,
            ) + "\n",
        )

        tgt = self.root / "retire-anti-trans-app-target"
        write(tgt / "profiles/app-build/profile.json", json.dumps({"name": "app-build"}))
        write(tgt / "AGENTS.md", "# App Child\n")
        write(
            tgt / ".agents/skills/anti-translationese/SKILL.md",
            "---\nname: anti-translationese\ndescription: Legacy skill.\n---\n\n# anti-translationese\n",
        )
        write(
            tgt / ".agents/skills/manifest.json",
            json.dumps(
                {
                    "global_only": [],
                    "harness_owned": {
                        "anti-translationese": {"generated": "universal", "live_data": [], "publish_user": False},
                        "id-prose": {"generated": "universal", "live_data": [], "publish_user": False},
                        "update-carik": {"generated": "universal", "live_data": [], "publish_user": False},
                    },
                    "retired": [],
                    "schema_version": 1,
                },
                indent=2,
            ) + "\n",
        )

        # (a) Fail-closed rejection before any write while .agents/skills/anti-translationese/ exists
        legacy_target(tgt)
        before = snapshot(tgt)
        for apply in (False, True):
            res = self.checked_update(tgt, src, False, None, apply)
            self.assertEqual(res["status"], "rejected", res)
            self.assertIn("retirement-conflict", res["reason"])
            self.assertIn(".agents/skills/anti-translationese/", res["retirement_conflicts"])
        self.assertEqual(before, snapshot(tgt))

        # (b) After owner archives/removes the retired skill directory, update succeeds cleanly
        (tgt / ".agents/skills/anti-translationese/SKILL.md").unlink()
        (tgt / ".agents/skills/anti-translationese").rmdir()
        applied = self.checked_update(tgt, src, False, None, True)
        self.assertEqual(applied["status"], "applied", applied)
        merged_manifest = json.loads((tgt / ".agents/skills/manifest.json").read_text(encoding="utf-8"))
        self.assertIn("anti-translationese", merged_manifest["retired"])
        self.assertNotIn("anti-translationese", merged_manifest["harness_owned"])
        self.assertIn("id-prose", merged_manifest["harness_owned"])

    def test_app_build_subagents_management_delivery_and_owner_preservation(self) -> None:
        src = self.make_app_build_source("subagents-delivery-src")
        write(src / ".agents/SOUL.md", "FACTORY DEFAULT SOUL v2\n")
        write(src / ".agents/skills/subagents-management/SKILL.md", "---\nname: subagents-management\ndescription: Tier 2 skill.\n---\n\n# subagents-management\n")
        write(src / ".agents/skills/orca-bots/SKILL.md", "---\nname: orca-bots\ndescription: Persistent Orca bot governance.\n---\n\n# orca-bots\n")
        host_cards = ("antigravity.md", "chatgpt-work.md", "claude-code.md", "orca-desktop.md")
        for card in host_cards:
            write(src / f".agents/skills/subagents-management/references/{card}", f"# {card}\n")
        write(src / ".agents/skills/harness-aware/SKILL.md", "---\nname: harness-aware\ndescription: Host detection.\n---\n\n# harness-aware\n")
        write(src / ".agents/skills/harness-aware/references/claude-code.md", "# Claude Code v2 (CLI & Code Tab)\n")
        manifest = json.loads((src / ".agents/skills/manifest.json").read_text(encoding="utf-8"))
        manifest["harness_owned"]["subagents-management"] = {
            "generated": "profile",
            "live_data": [],
            "profiles": ["app-build"],
            "publish_user": False,
        }
        manifest["harness_owned"]["orca-bots"] = {
            "generated": "profile",
            "live_data": [],
            "profiles": ["app-build"],
            "publish_user": False,
        }
        manifest["harness_owned"]["harness-aware"] = {
            "generated": "universal",
            "live_data": [],
            "publish_user": False,
        }
        write(src / ".agents/skills/manifest.json", json.dumps(manifest, indent=2) + "\n")

        tgt = self.root / "subagents-delivery-target"
        write(tgt / "profiles/app-build/profile.json", json.dumps({"name": "app-build"}))
        write(tgt / "AGENTS.md", "# Owner Custom App AGENTS\n")
        write(tgt / ".agents/SOUL.md", "# Owner Custom SOUL\n")
        write(tgt / ".agents/skills/harness-aware/references/claude-code.md", "# Claude Code v1\n")

        applied = self.checked_update(tgt, src, False, None, True)
        self.assertEqual(applied["status"], "applied", applied)
        self.assertTrue((tgt / ".agents/skills/subagents-management/SKILL.md").is_file())
        self.assertTrue((tgt / ".agents/skills/orca-bots/SKILL.md").is_file())
        for card in host_cards:
            self.assertTrue((tgt / f".agents/skills/subagents-management/references/{card}").is_file())
        self.assertEqual(
            (tgt / ".agents/skills/harness-aware/references/claude-code.md").read_text(encoding="utf-8"),
            "# Claude Code v2 (CLI & Code Tab)\n",
        )
        self.assertEqual((tgt / "AGENTS.md").read_text(encoding="utf-8"), "# Owner Custom App AGENTS\n")
        self.assertEqual((tgt / ".agents/SOUL.md").read_text(encoding="utf-8"), "# Owner Custom SOUL\n")
        merged_manifest = json.loads((tgt / ".agents/skills/manifest.json").read_text(encoding="utf-8"))
        self.assertIn("subagents-management", merged_manifest["harness_owned"])
        self.assertIn("orca-bots", merged_manifest["harness_owned"])
        rel_meta = json.loads((tgt / ".agents/carik-release.json").read_text(encoding="utf-8"))
        self.assertIn("subagents-management", rel_meta["upstream_skills"])
        self.assertIn("orca-bots", rel_meta["upstream_skills"])

    def _make_wave2_app_build_source(self, name: str) -> Path:
        src = self.make_app_build_source(name)
        write(
            src / ".agents/skills/manifest.json",
            json.dumps({"schema_version": 1, "harness_owned": {"owner-persona": {"publish_user": False}}}, indent=2) + "\n",
        )
        repo_root = Path(__file__).resolve().parents[4]
        for rel in (
            ".claude/agents/carik-brain-read.md",
            ".claude/agents/carik-brain-write.md",
            ".agents/hooks/brain-lease-guard.py",
            ".agents/hooks/parity-exemptions.json",
            ".claude/settings.json",
            ".codex/hooks.json",
            ".agents/hooks.json",
            ".agents/hooks/lib/registry.py",
            ".agents/hooks/lib/parity.py",
            ".agents/hooks/git-scope-guard.py",
            ".agents/hooks/antigravity-adapter.py",
            ".agents/hooks/deepseek-adapter.py",
            ".agents/hooks/codex-adapter.py",
            ".agents/hooks/incident-gate.py",
            ".agents/hooks/goal-contract-gate.py",
            ".agents/hooks/discussion-intake-gate.py",
            ".agents/hooks/prose-language-gate.py",
            ".agents/hooks/artifact-research-gate.py",
            ".agents/hooks/frontmatter-reminder.py",
            ".agents/hooks/artifact-preview-gate.py",
            ".agents/hooks/governance-reminder.py",
            ".agents/hooks/wire-skills.py",
            ".agents/hooks/skill-usage-recorder.py",
            ".agents/hooks/interview_session_hook.py",
        ):
            src_real = repo_root / rel
            if src_real.is_file():
                dst = src / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(src_real.read_bytes())
                if src_real.stat().st_mode & 0o100:
                    dst.chmod(0o755)
        return src

    def test_wave2_native_agents_bootstrap_policy_and_negative_controls(self) -> None:
        src = self._make_wave2_app_build_source("wave2-src")

        # 1. Trusted new-source bootstrap onto pre-Wave-2 app-build child preserves custom agent & converges
        tgt = self.root / "wave2-bootstrap-tgt"
        write(tgt / "profiles/app-build/profile.json", json.dumps({"name": "app-build"}))
        write(tgt / "AGENTS.md", "# Child App\n")
        write(tgt / ".claude/agents/my-custom.md", "# Custom Agent\n")
        write(
            tgt / ".agents/carik-release.json",
            json.dumps(
                {
                    "schema_version": 1,
                    "profile": "app-build",
                    "upstream_skills": ["owner-persona"],
                    "upstream_owned_paths": [
                        "CARIK-CHARTER.md",
                        ".agents/carik-release.json",
                        ".agents/commands/",
                        ".agents/hooks.json",
                        ".agents/hooks/",
                        ".agents/skills/manifest.json",
                        ".claude/settings.json",
                        ".codex/hooks.json",
                        "profiles/",
                        "scripts/",
                    ],
                },
                indent=2,
            ),
        )

        res1 = self.checked_update(tgt, src, False, None, True)
        self.assertEqual(res1["status"], "applied", res1)
        self.assertTrue((tgt / ".claude/agents/carik-brain-read.md").is_file())
        self.assertTrue((tgt / ".claude/agents/carik-brain-write.md").is_file())
        self.assertEqual((tgt / ".claude/agents/my-custom.md").read_text(encoding="utf-8"), "# Custom Agent\n")
        meta = json.loads((tgt / ".agents/carik-release.json").read_text(encoding="utf-8"))
        self.assertIn(".claude/agents/carik-brain-read.md", meta["upstream_owned_paths"])
        self.assertIn(".claude/agents/carik-brain-write.md", meta["upstream_owned_paths"])
        self.assertNotIn(".claude/agents/", meta["upstream_owned_paths"])

        # Repeat convergence -> 0 added, 0 updated
        res2 = self.checked_update(tgt, src, False, None, False)
        self.assertEqual(res2["status"], "dry-run", res2)
        self.assertEqual((res2["counts"]["added"], res2["counts"]["updated"]), (0, 0))

        # 2. Broad .claude/agents/ claim rejected in dry-run and apply with zero target changes
        broad_rel = self.make_release("broad-agents-claim", "AGENTS v2\n", owned_extra=[".claude/agents/"], ship_extra=False)
        write(broad_rel / ".claude/agents/carik-brain-read.md", "bad\n")
        before_t = snapshot(self.target)
        for apply in (False, True):
            r = self.checked_update(self.target, broad_rel, False, None, apply)
            self.assertEqual(r["status"], "rejected", r)
        self.assertEqual(before_t, snapshot(self.target))

        # 3. Public (non-app-build) release carrying native agent or brain-lease-guard rejected
        pub_bad = self.make_release(
            "pub-bad-wave2",
            "AGENTS v2\n",
            owned_extra=[".claude/agents/carik-brain-read.md"],
        )
        before_t = snapshot(self.target)
        for apply in (False, True):
            r = self.checked_update(self.target, pub_bad, False, None, apply)
            self.assertEqual(r["status"], "rejected", r)
        self.assertEqual(before_t, snapshot(self.target))

        # 4. Prior exact ownership required (including case alias) even when target metadata is missing
        no_meta = self.root / "wave2-no-meta-collision"
        write(no_meta / "profiles/app-build/profile.json", json.dumps({"name": "app-build"}))
        write(no_meta / "AGENTS.md", "# No Meta\n")
        write(no_meta / ".claude/agents/CARIK-BRAIN-READ.MD", "LOCAL AGENT\n")
        before_nm = snapshot(no_meta)
        for apply in (False, True):
            r = update_carik.run_update(no_meta, src, False, None, apply)
            self.assertEqual(r["status"], "rejected", r)
        self.assertEqual(before_nm, snapshot(no_meta))

        # 5. Stale-profile branch (:594/:646) must NOT synthesize prior ownership for carik-brain-*.md
        stale = self.root / "wave2-stale-profile-collision"
        write(stale / "profiles/app-build/profile.json", json.dumps({"name": "app-build"}))
        write(stale / "AGENTS.md", "# Stale\n")
        write(stale / ".claude/agents/carik-brain-write.md", "PRE-EXISTING UNOWNED\n")
        write(
            stale / ".agents/carik-release.json",
            json.dumps({"schema_version": 1, "profile": "public", "upstream_owned_paths": [], "upstream_skills": []}),
        )
        before_st = snapshot(stale)
        for apply in (False, True):
            r = self.checked_update(stale, src, False, None, apply, profile="app-build")
            self.assertEqual(r["status"], "rejected", r)
        self.assertEqual(before_st, snapshot(stale))

        # 6. Symlinked .claude ancestor rejected with zero changes
        sym_tgt = self.root / "wave2-sym-tgt"
        outside = self.root / "wave2-sym-outside"
        outside.mkdir()
        write(sym_tgt / "profiles/app-build/profile.json", json.dumps({"name": "app-build"}))
        write(sym_tgt / "AGENTS.md", "# Sym\n")
        (sym_tgt / ".claude").symlink_to(outside, target_is_directory=True)
        legacy_target(sym_tgt)
        before_sym = snapshot(sym_tgt)
        for apply in (False, True):
            r = self.checked_update(sym_tgt, src, False, None, apply)
            self.assertEqual(r["status"], "rejected", r)
        self.assertEqual(before_sym, snapshot(sym_tgt))
        self.assertEqual(list(outside.iterdir()), [])

    def test_wave2_complete_effective_set_rejects_protected_or_missing_component(self) -> None:
        src = self._make_wave2_app_build_source("wave2-complete-src")
        components = (
            ".claude/settings.json",
            ".agents/hooks/brain-lease-guard.py",
            ".claude/agents/carik-brain-read.md",
            ".claude/agents/carik-brain-write.md",
            ".agents/hooks/parity-exemptions.json",
        )
        for comp in components:
            with self.subTest(protected_component=comp):
                tgt = self.root / f"partial-{comp.replace('/', '_')}"
                write(tgt / "profiles/app-build/profile.json", json.dumps({"name": "app-build"}))
                write(tgt / "AGENTS.md", "# Partial\n")
                write(tgt / ".agents/update-protect.txt", f"{comp}\n")
                legacy_target(tgt)
                before = snapshot(tgt)
                for apply in (False, True):
                    res = self.checked_update(tgt, src, False, None, apply)
                    self.assertEqual(res["status"], "rejected", f"expected reject when {comp} is protected: {res}")
                self.assertEqual(before, snapshot(tgt))

    def test_wave2_broad_prior_metadata_hardlink_incompatible_protected_legacy_downgrade_and_rollback(self) -> None:
        src = self._make_wave2_app_build_source("wave2-r2-src")

        # 1. Broad prior metadata (.claude/agents/) does NOT grant prior exact ownership
        broad_prior = self.root / "wave2-broad-prior"
        write(broad_prior / "profiles/app-build/profile.json", json.dumps({"name": "app-build"}))
        write(broad_prior / "AGENTS.md", "# Broad Prior\n")
        write(broad_prior / ".claude/agents/carik-brain-read.md", "# OWNER LOCAL AGENT\n")
        write(
            broad_prior / ".agents/carik-release.json",
            json.dumps({
                "schema_version": 1,
                "profile": "app-build",
                "upstream_skills": ["owner-persona"],
                "upstream_owned_paths": [".claude/agents/", "CARIK-CHARTER.md"],
            }),
        )
        legacy_target(broad_prior)
        before_bp = snapshot(broad_prior)
        for apply in (False, True):
            r = self.checked_update(broad_prior, src, False, None, apply)
            self.assertEqual(r["status"], "rejected", r)
        self.assertEqual(before_bp, snapshot(broad_prior))

        # 2. Multiply-linked (hardlinked) owned native agent rejected before in-place truncation
        hl_tgt = self.root / "wave2-hardlink-tgt"
        write(hl_tgt / "profiles/app-build/profile.json", json.dumps({"name": "app-build"}))
        write(hl_tgt / "AGENTS.md", "# HL\n")
        res_init = self.checked_update(hl_tgt, src, False, None, True)
        self.assertEqual(res_init["status"], "applied", res_init)
        hl_alias = self.root / "external-hardlink-alias.md"
        os.link(hl_tgt / ".claude/agents/carik-brain-read.md", hl_alias)
        # Modify source so an update is planned
        src_v2 = self._make_wave2_app_build_source("wave2-r2-src-v2")
        write(src_v2 / ".claude/agents/carik-brain-read.md", (src / ".claude/agents/carik-brain-read.md").read_text(encoding="utf-8") + "\n# v2\n")
        legacy_target(hl_tgt)
        before_hl = snapshot(hl_tgt)
        for apply in (False, True):
            r = self.checked_update(hl_tgt, src_v2, False, None, apply)
            self.assertEqual(r["status"], "rejected", r)
        self.assertEqual(before_hl, snapshot(hl_tgt))
        hl_alias.unlink()

        # 3. Present-but-incompatible protected files rejected before backup or mutation (HIGH 3)
        live_guard_text = (src / ".agents/hooks/brain-lease-guard.py").read_text(encoding="utf-8")
        guard_without_main = live_guard_text.split('if __name__ == "__main__":', 1)[0]
        live_settings_data = json.loads((src / ".claude/settings.json").read_text(encoding="utf-8"))

        bad_type_settings = json.loads(json.dumps(live_settings_data))
        for g in bad_type_settings["hooks"]["PreToolUse"]:
            if g.get("matcher") == update_carik.WAVE2_CLAUDE_LEASE_MATCHER:
                g["hooks"][0]["type"] = "prompt"

        async_settings = json.loads(json.dumps(live_settings_data))
        for g in async_settings["hooks"]["PreToolUse"]:
            if g.get("matcher") == update_carik.WAVE2_CLAUDE_LEASE_MATCHER:
                g["hooks"][0]["async"] = True

        incompat_cases = (
            (
                ".claude/settings.json",
                json.dumps({
                    "hooks": {
                        "PreToolUse": [
                            {
                                "matcher": "Read",
                                "hooks": [{"type": "command", "command": "python3 brain-lease-guard.py"}],
                            }
                        ]
                    }
                }),
            ),
            (
                ".claude/settings.json",
                json.dumps(bad_type_settings, indent=2) + "\n",
            ),
            (
                ".claude/settings.json",
                json.dumps(async_settings, indent=2) + "\n",
            ),
            (
                ".claude/agents/carik-brain-read.md",
                "---\nname: carik-brain-read\ntools: [Read, Bash]\n---\n# bad\n",
            ),
            (
                ".agents/hooks/brain-lease-guard.py",
                "# stub incompatible\npass\n",
            ),
            (
                ".agents/hooks/brain-lease-guard.py",
                guard_without_main,
            ),
            (
                ".agents/hooks/parity-exemptions.json",
                json.dumps({"hooks": {}}),
            ),
        )
        for idx, (comp, bad_content) in enumerate(incompat_cases):
            with self.subTest(incompatible_protected=f"{idx}:{comp}"):
                t_inc = self.root / f"wave2-incompat-{idx}"
                write(t_inc / "profiles/app-build/profile.json", json.dumps({"name": "app-build"}))
                write(t_inc / "AGENTS.md", "# Incompat\n")
                write(t_inc / comp, bad_content)
                write(t_inc / ".agents/update-protect.txt", f"{comp}\n")
                legacy_target(t_inc)
                before_inc = snapshot(t_inc)
                for apply in (False, True):
                    r = self.checked_update(t_inc, src, False, None, apply)
                    self.assertEqual(r["status"], "rejected", r)
                    self.assertFalse((t_inc / "work" / "archive").exists(), "rejected update must not create backup")
                self.assertEqual(before_inc, snapshot(t_inc))

        # 4. Legacy-source downgrade (missing Wave 2 source component) rejected before mutation
        legacy_src = self._make_wave2_app_build_source("wave2-legacy-src")
        (legacy_src / ".claude/agents/carik-brain-write.md").unlink()
        t_leg = self.root / "wave2-legacy-tgt"
        write(t_leg / "profiles/app-build/profile.json", json.dumps({"name": "app-build"}))
        write(t_leg / "AGENTS.md", "# Legacy\n")
        legacy_target(t_leg)
        before_leg = snapshot(t_leg)
        for apply in (False, True):
            r = self.checked_update(t_leg, legacy_src, False, None, apply)
            self.assertEqual(r["status"], "rejected", r)
        self.assertEqual(before_leg, snapshot(t_leg))

        # 5. Normal Wave 2 upgrade with exact prior ownership succeeds, and rollback restores target on mid-write failure
        up_tgt = self.root / "wave2-normal-upgrade"
        write(up_tgt / "profiles/app-build/profile.json", json.dumps({"name": "app-build"}))
        write(up_tgt / "AGENTS.md", "# Upgrade\n")
        write(up_tgt / ".claude/agents/custom-user.md", "# Keep Me\n")
        self.assertEqual(self.checked_update(up_tgt, src, False, None, True)["status"], "applied")
        res_up = self.checked_update(up_tgt, src_v2, False, None, True)
        self.assertEqual(res_up["status"], "applied", res_up)
        self.assertIn("# v2", (up_tgt / ".claude/agents/carik-brain-read.md").read_text(encoding="utf-8"))
        self.assertEqual((up_tgt / ".claude/agents/custom-user.md").read_text(encoding="utf-8"), "# Keep Me\n")

        # Rollback on mid-write failure (3 modified files so fail_third_target_write triggers)
        src_v3 = self._make_wave2_app_build_source("wave2-r2-src-v3")
        write(src_v3 / ".claude/agents/carik-brain-read.md", (src / ".claude/agents/carik-brain-read.md").read_text(encoding="utf-8") + "\n# v3\n")
        write(src_v3 / ".claude/agents/carik-brain-write.md", (src / ".claude/agents/carik-brain-write.md").read_text(encoding="utf-8") + "\n# v3\n")
        write(src_v3 / "CARIK-CHARTER.md", "CHARTER v3\n")
        legacy_target(up_tgt)
        before_rb = snapshot(up_tgt)
        with self.fail_third_target_write():
            res_rb = self.checked_update(up_tgt, src_v3, False, None, True)
        self.assertEqual(res_rb["status"], "rolled_back", res_rb)
        self.verify_rollback(up_tgt,before_rb,res_rb)

    def test_debt_0011_hostile_release_denies_ontology_and_harness_claims(self) -> None:
        import importlib.util

        repo_root = Path(__file__).resolve().parents[4]
        pub_path = repo_root / "work/build/carik-source/.agents/skills/update-carik/scripts/update_carik.py"
        spec = importlib.util.spec_from_file_location("public_update_carik_hostile", pub_path)
        assert spec and spec.loader
        pub_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(pub_mod)

        hostile_upstream = [
            ".agents/ontology/",
            ".agents/ontology/workspace/",
            ".agents/ontology/private/",
            ".agents/harness/",
        ]
        hostile_targets = [
            ".agents/ontology/workspace/custom.yaml",
            ".agents/ontology/private/owner.yaml",
            ".agents/ontology/custom.yaml",
            ".agents/harness/local.md",
        ]
        for label, mod in (("factory", update_carik), ("public", pub_mod)):
            for rel in hostile_targets:
                with self.subTest(updater=label, rel=rel):
                    self.assertFalse(
                        mod._is_upstream_allowed(rel, hostile_upstream, set(), []),
                        f"{label} updater permitted hostile upstream claim on {rel}",
                    )

            tgt = self.root / f"hostile-tgt-{label}"
            src = self.root / f"hostile-src-{label}"
            write(tgt / "CARIK-CHARTER.md", "CHARTER v1\n")
            write(tgt / ".agents/ontology/workspace/custom.yaml", "OWNER_WS_BYTES\n")
            write(tgt / ".agents/ontology/private/owner.yaml", "OWNER_PRIVATE_BYTES\n")
            write(tgt / ".agents/harness/local.md", "OWNER_HARNESS_BYTES\n")
            meta_tgt = {
                "schema_version": 1,
                "profile": "public",
                "upstream_skills": [],
                "upstream_owned_paths": ["CARIK-CHARTER.md", ".agents/carik-release.json"],
                "protected_user_paths": list(mod.DEFAULT_PROTECTED_USER_PATHS),
            }
            write(tgt / ".agents/carik-release.json", json.dumps(meta_tgt, indent=2) + "\n")

            write(src / "CARIK-CHARTER.md", "CHARTER v2\n")
            write(src / ".agents/ontology/workspace/custom.yaml", "POISONED_WS\n")
            write(src / ".agents/ontology/private/owner.yaml", "POISONED_PRIVATE\n")
            write(src / ".agents/harness/local.md", "POISONED_HARNESS\n")
            meta_src = {
                "schema_version": 1,
                "profile": "public",
                "release_version": "0.9.9",
                "seed_files": [],
                "retired_skills": [],
                "upstream_skills": [],
                "upstream_owned_paths": [
                    "CARIK-CHARTER.md",
                    ".agents/carik-release.json",
                    *hostile_upstream,
                ],
                "protected_user_paths": [],
            }
            meta_src["release_digest"] = mod.public_release_digest(src, meta_src)
            write(src / ".agents/carik-release.json", json.dumps(meta_src, indent=2) + "\n")
            preview_blanket = mod.run_update(tgt, src, False, None, False, None, None, False)
            self.assertEqual(preview_blanket["status"], "rejected", preview_blanket)

            meta_src_sub = dict(meta_src)
            meta_src_sub["upstream_owned_paths"] = [
                "CARIK-CHARTER.md",
                ".agents/carik-release.json",
                ".agents/ontology/workspace/",
                ".agents/ontology/private/",
                ".agents/harness/",
            ]
            meta_src_sub["release_digest"] = mod.public_release_digest(src, meta_src_sub)
            write(src / ".agents/carik-release.json", json.dumps(meta_src_sub, indent=2) + "\n")
            preview = mod.run_update(tgt, src, False, None, False, None, None, False)
            self.assertEqual(preview["status"], "dry-run", preview)
            applied = mod.run_update(tgt, src, False, None, True, None, preview["plan_digest"], False)
            self.assertEqual(applied["status"], "applied", applied)
            self.assertEqual((tgt / ".agents/ontology/workspace/custom.yaml").read_text(), "OWNER_WS_BYTES\n")
            self.assertEqual((tgt / ".agents/ontology/private/owner.yaml").read_text(), "OWNER_PRIVATE_BYTES\n")
            self.assertEqual((tgt / ".agents/harness/local.md").read_text(), "OWNER_HARNESS_BYTES\n")

    def test_debt_0011_unowned_ontology_system_collision_rejected_including_profile_correction(self) -> None:
        src = self.vendor_source()
        manifest_path = src / "work/build/carik-manifest.json"
        mdata = json.loads(manifest_path.read_text(encoding="utf-8"))
        mdata["release_version"] = "0.9.11"
        manifest_path.write_text(json.dumps(mdata, indent=2) + "\n", encoding="utf-8")

        for mode_label, profile_correction in (("normal", False), ("profile-correction", True)):
            with self.subTest(mode=mode_label):
                tgt = self.root / f"ont-collision-{mode_label}"
                subprocess.run(
                    [sys.executable, "-B", str(src / "scripts/spawn_vault.py"), "--target", str(tgt), "--allow-external"],
                    cwd=src,
                    check=True,
                    capture_output=True,
                )
                shutil.rmtree(tgt / ".agents/ontology", ignore_errors=True)
                meta_p = tgt / ".agents/carik-release.json"
                meta_d = json.loads(meta_p.read_text(encoding="utf-8"))
                meta_d["release_version"] = "0.9.8"
                meta_d["upstream_owned_paths"] = [
                    p for p in meta_d["upstream_owned_paths"]
                    if p not in (".agents/ontology/README.md", ".agents/ontology/system/")
                ]
                if profile_correction:
                    meta_d["profile"] = "public"
                meta_p.write_text(json.dumps(meta_d, indent=2) + "\n", encoding="utf-8")
                unowned = tgt / ".agents/ontology/system/harness/capabilities.yaml"
                write(unowned, "OWNER_UNOWNED_ONTOLOGY\n")
                res = update_carik.run_update(tgt, src, False, None, False, None, None, False)
                self.assertEqual(res["status"], "rejected", res)
                self.assertEqual(unowned.read_text(encoding="utf-8"), "OWNER_UNOWNED_ONTOLOGY\n")

    def test_r2_med2_direct_098_to_0910_upgrade_recovers_without_same_version_conflict(self) -> None:
        repo_root = Path(__file__).resolve().parents[4]
        if not shutil.which("git") or subprocess.run(
            ["git", "cat-file", "-e", "62d5f19^{commit}"], cwd=repo_root, capture_output=True
        ).returncode:
            self.skipTest("Direct 0.9.8 -> 0.9.10 recovery test requires commit 62d5f19")

        src_098 = self.root / "factory-098-direct"
        archive = subprocess.check_output(["git", "archive", "--format=zip", "62d5f19"], cwd=repo_root)
        with zipfile.ZipFile(io.BytesIO(archive)) as zf:
            zf.extractall(src_098)

        src_0910 = self.vendor_source()
        mpath = src_0910 / "work/build/carik-manifest.json"
        mdata = json.loads(mpath.read_text(encoding="utf-8"))
        mdata["release_version"] = "0.9.10"
        mpath.write_text(json.dumps(mdata, indent=2) + "\n", encoding="utf-8")

        child = self.root / "child-098-direct"
        subprocess.run(
            [sys.executable, "-B", str(src_098 / "scripts/spawn_vault.py"), "--target", str(child), "--allow-external"],
            cwd=src_098,
            check=True,
            capture_output=True,
        )
        fresh_0910 = self.root / "fresh-0910-direct"
        subprocess.run(
            [sys.executable, "-B", str(src_0910 / "scripts/spawn_vault.py"), "--target", str(fresh_0910), "--allow-external"],
            cwd=src_0910,
            check=True,
            capture_output=True,
        )
        fresh_digest = json.loads((fresh_0910 / ".agents/carik-release.json").read_text())["release_digest"]

        # Pre-v1.3.0 child updater predates retired_skill_digests; clear v1.3.0 retired dirs before synthetic 0.9.x Hop 1.
        for _retired_slug in ("carik-guided-goal", "goal"):
            shutil.rmtree(child / ".agents/skills" / _retired_slug, ignore_errors=True)
        child_upd = child / ".agents/skills/update-carik/scripts/update_carik.py"
        h1_prev = json.loads(
            subprocess.check_output(
                [sys.executable, "-B", str(child_upd), "--target", str(child), "--source", str(src_0910)],
                cwd=child,
                text=True,
            )
        )
        self.assertEqual(h1_prev["status"], "dry-run", h1_prev)
        h1_app = json.loads(
            subprocess.check_output(
                [
                    sys.executable,
                    "-B",
                    str(child_upd),
                    "--target",
                    str(child),
                    "--source",
                    str(src_0910),
                    "--apply",
                    "--plan-digest",
                    h1_prev["plan_digest"],
                ],
                cwd=child,
                text=True,
            )
        )
        self.assertEqual(h1_app["status"], "applied", h1_app)

        h2_prev = json.loads(
            subprocess.check_output(
                [sys.executable, "-B", str(child_upd), "--target", str(child), "--source", str(src_0910)],
                cwd=child,
                text=True,
            )
        )
        self.assertEqual(h2_prev["status"], "dry-run", h2_prev)
        self.assertEqual(h2_prev["compatibility_status"], "idempotent-repair", h2_prev)
        h2_app = json.loads(
            subprocess.check_output(
                [
                    sys.executable,
                    "-B",
                    str(child_upd),
                    "--target",
                    str(child),
                    "--source",
                    str(src_0910),
                    "--apply",
                    "--plan-digest",
                    h2_prev["plan_digest"],
                ],
                cwd=child,
                text=True,
            )
        )
        self.assertEqual(h2_app["status"], "applied", h2_app)
        self.assertEqual(
            json.loads((child / ".agents/carik-release.json").read_text())["release_digest"],
            fresh_digest,
        )
        self.assertTrue((child / ".agents/ontology/README.md").is_file())
        self.assertTrue((child / ".agents/ontology/system/harness/capabilities.yaml").is_file())
        self.assertTrue((child / "scripts/ontology_check.py").is_file())

        h3_prev = json.loads(
            subprocess.check_output(
                [sys.executable, "-B", str(child_upd), "--target", str(child), "--source", str(src_0910)],
                cwd=child,
                text=True,
            )
        )
        self.assertEqual(h3_prev["compatibility_status"], "idempotent-repair", h3_prev)
        self.assertEqual(h3_prev["added"], [], h3_prev)
        self.assertEqual(h3_prev["updated"], [], h3_prev)

        # Negative control: genuinely tampered same-version digest must still reject.
        meta_path = child / ".agents/carik-release.json"
        tampered = json.loads(meta_path.read_text(encoding="utf-8"))
        tampered["release_digest"] = "0" * 64
        meta_path.write_text(json.dumps(tampered, indent=2) + "\n", encoding="utf-8")
        tampered_run = subprocess.run(
            [sys.executable, "-B", str(child_upd), "--target", str(child), "--source", str(src_0910)],
            cwd=child,
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(tampered_run.returncode, 0, tampered_run.stdout)
        tampered_out = json.loads(tampered_run.stdout)
        self.assertEqual(tampered_out["compatibility_reason"], "same-version-conflict", tampered_out)

    def test_r2_l2_non_yaml_under_ontology_system_excluded_consistently(self) -> None:
        src = self.vendor_source()
        mpath = src / "work/build/carik-manifest.json"
        mdata = json.loads(mpath.read_text(encoding="utf-8"))
        mdata["release_version"] = "0.9.10"
        mpath.write_text(json.dumps(mdata, indent=2) + "\n", encoding="utf-8")

        clean_manifest, clean_digests = update_carik.profile_skills(src, "app-build")
        clean_meta = update_carik.profile_release_metadata(src, "app-build", clean_manifest, clean_digests, "2026-12-27")

        write(src / ".agents/ontology/system/harness/NOTES.md", "# stray note\n")
        write(src / ".agents/ontology/system/harness/extra.yml", "schema_version: 1\n")

        dirty_manifest, dirty_digests = update_carik.profile_skills(src, "app-build")
        dirty_meta = update_carik.profile_release_metadata(src, "app-build", dirty_manifest, dirty_digests, "2026-12-27")
        self.assertEqual(dirty_meta["release_digest"], clean_meta["release_digest"])

        child = self.root / "child-l2-non-yaml"
        subprocess.run(
            [sys.executable, "-B", str(src / "scripts/spawn_vault.py"), "--target", str(child), "--allow-external"],
            cwd=src,
            check=True,
            capture_output=True,
        )
        self.assertFalse((child / ".agents/ontology/system/harness/NOTES.md").exists())
        self.assertFalse((child / ".agents/ontology/system/harness/extra.yml").exists())
        preview = update_carik.run_update(child, src, False, None, False, None, None, False)
        self.assertEqual(preview["status"], "dry-run", preview)
        self.assertEqual(preview["added"], [], preview)
        self.assertFalse(
            any(p.startswith(".agents/ontology/system/") and not p.endswith(".yaml") for p in preview["updated"]),
            preview["updated"],
        )

    def _prepare_0911_candidate_and_fresh_digest(self) -> tuple[Path, str]:
        src_0911 = self.vendor_source()
        mpath = src_0911 / "work/build/carik-manifest.json"
        mdata = json.loads(mpath.read_text(encoding="utf-8"))
        mdata["release_version"] = "0.9.11"
        mpath.write_text(json.dumps(mdata, indent=2) + "\n", encoding="utf-8")
        fresh_0911 = self.root / "fresh-0911-ref"
        if fresh_0911.exists():
            shutil.rmtree(fresh_0911)
        subprocess.run(
            [sys.executable, "-B", str(src_0911 / "scripts/spawn_vault.py"), "--target", str(fresh_0911), "--source", str(src_0911), "--allow-external"],
            cwd=src_0911,
            check=True,
            capture_output=True,
        )
        fresh_digest = json.loads((fresh_0911 / ".agents/carik-release.json").read_text(encoding="utf-8"))["release_digest"]
        return src_0911, fresh_digest

    def test_stage2_r2_l4_0910_to_0911_app_build_recovery(self) -> None:
        repo_root = Path(__file__).resolve().parents[4]
        if not shutil.which("git") or subprocess.run(
            ["git", "cat-file", "-e", "64f5c03^{commit}"], cwd=repo_root, capture_output=True
        ).returncode:
            self.skipTest("0.9.10 -> 0.9.11 recovery test requires commit 64f5c03")

        src_0910 = self.root / "factory-0910-base"
        archive = subprocess.check_output(["git", "archive", "--format=zip", "64f5c03"], cwd=repo_root)
        with zipfile.ZipFile(io.BytesIO(archive)) as zf:
            zf.extractall(src_0910)

        src_0911, fresh_digest = self._prepare_0911_candidate_and_fresh_digest()
        child = self.root / "child-0910-to-0911"
        subprocess.run(
            [sys.executable, "-B", str(src_0910 / "scripts/spawn_vault.py"), "--target", str(child), "--source", str(src_0910), "--allow-external"],
            cwd=src_0910,
            check=True,
            capture_output=True,
        )

        # Pre-v1.3.0 child updater predates retired_skill_digests; clear v1.3.0 retired dirs before synthetic 0.9.x Hop 1.
        for _retired_slug in ("carik-guided-goal", "goal"):
            shutil.rmtree(child / ".agents/skills" / _retired_slug, ignore_errors=True)
        child_upd = child / ".agents/skills/update-carik/scripts/update_carik.py"
        h1_prev = json.loads(
            subprocess.check_output(
                [sys.executable, "-B", str(child_upd), "--target", str(child), "--source", str(src_0911)],
                cwd=child,
                text=True,
            )
        )
        self.assertEqual(h1_prev["status"], "dry-run", h1_prev)
        self.assertEqual(h1_prev["compatibility_status"], "upgrade", h1_prev)
        h1_app = json.loads(
            subprocess.check_output(
                [
                    sys.executable,
                    "-B",
                    str(child_upd),
                    "--target",
                    str(child),
                    "--source",
                    str(src_0911),
                    "--apply",
                    "--plan-digest",
                    h1_prev["plan_digest"],
                ],
                cwd=child,
                text=True,
            )
        )
        self.assertEqual(h1_app["status"], "applied", h1_app)

        h2_proc = subprocess.run(
            [sys.executable, "-B", str(child_upd), "--target", str(child), "--source", str(src_0911)],
            cwd=child,
            capture_output=True,
            text=True,
        )
        h2_prev = json.loads(h2_proc.stdout)
        self.assertEqual(h2_proc.returncode, 0, h2_prev)
        self.assertEqual(h2_prev["status"], "dry-run", h2_prev)
        self.assertEqual(h2_prev["compatibility_status"], "idempotent-repair", h2_prev)
        h2_app = json.loads(
            subprocess.check_output(
                [
                    sys.executable,
                    "-B",
                    str(child_upd),
                    "--target",
                    str(child),
                    "--source",
                    str(src_0911),
                    "--apply",
                    "--plan-digest",
                    h2_prev["plan_digest"],
                ],
                cwd=child,
                text=True,
            )
        )
        self.assertEqual(h2_app["status"], "applied", h2_app)
        self.assertEqual(
            json.loads((child / ".agents/carik-release.json").read_text(encoding="utf-8"))["release_digest"],
            fresh_digest,
        )

        cat_text = (child / ".agents/ontology/system/skills/catalog.yaml").read_text(encoding="utf-8")
        self.assertIn("sys:skills:skill:restate-goal", cat_text)
        self.assertIn("sys:skills:skill:pane-management", cat_text)
        chk = json.loads(
            subprocess.check_output(
                [sys.executable, "-B", str(child / "scripts/ontology_check.py"), "--vault", str(child), "--mode", "child", "--json"],
                cwd=child,
                text=True,
            )
        )
        self.assertEqual(chk["class_c_count"], 0, chk)

        h3_prev = json.loads(
            subprocess.check_output(
                [sys.executable, "-B", str(child_upd), "--target", str(child), "--source", str(src_0911)],
                cwd=child,
                text=True,
            )
        )
        self.assertEqual(h3_prev["compatibility_status"], "idempotent-repair", h3_prev)
        self.assertEqual(h3_prev["added"], [], h3_prev)
        self.assertEqual(h3_prev["updated"], [], h3_prev)

    def test_stage2_r2_l4_direct_098_to_0911_app_build_recovery_and_tamper_reject(self) -> None:
        repo_root = Path(__file__).resolve().parents[4]
        if not shutil.which("git") or subprocess.run(
            ["git", "cat-file", "-e", "62d5f19^{commit}"], cwd=repo_root, capture_output=True
        ).returncode:
            self.skipTest("Direct 0.9.8 -> 0.9.11 recovery test requires commit 62d5f19")

        src_098 = self.root / "factory-098-to-0911"
        archive = subprocess.check_output(["git", "archive", "--format=zip", "62d5f19"], cwd=repo_root)
        with zipfile.ZipFile(io.BytesIO(archive)) as zf:
            zf.extractall(src_098)

        src_0911, fresh_digest = self._prepare_0911_candidate_and_fresh_digest()
        child = self.root / "child-098-to-0911"
        subprocess.run(
            [sys.executable, "-B", str(src_098 / "scripts/spawn_vault.py"), "--target", str(child), "--source", str(src_098), "--allow-external"],
            cwd=src_098,
            check=True,
            capture_output=True,
        )
        seeded = {
            ".agents/ontology/workspace/custom.yaml": "schema_version: 1\ndomain: skills\nscope: ws\n",
            ".agents/ontology/private/owner.yaml": "schema_version: 1\ndomain: owner\nscope: owner\n",
            ".agents/harness/local.md": "# Local Harness Note\n",
        }
        for rel, body in seeded.items():
            write(child / rel, body)

        # Pre-v1.3.0 child updater predates retired_skill_digests; clear v1.3.0 retired dirs before synthetic 0.9.x Hop 1.
        for _retired_slug in ("carik-guided-goal", "goal"):
            shutil.rmtree(child / ".agents/skills" / _retired_slug, ignore_errors=True)
        child_upd = child / ".agents/skills/update-carik/scripts/update_carik.py"
        for expected_compat in ("upgrade", "idempotent-repair"):
            prev = json.loads(
                subprocess.check_output(
                    [sys.executable, "-B", str(child_upd), "--target", str(child), "--source", str(src_0911)],
                    cwd=child,
                    text=True,
                )
            )
            self.assertEqual(prev["status"], "dry-run", prev)
            self.assertEqual(prev["compatibility_status"], expected_compat, prev)
            app = json.loads(
                subprocess.check_output(
                    [
                        sys.executable,
                        "-B",
                        str(child_upd),
                        "--target",
                        str(child),
                        "--source",
                        str(src_0911),
                        "--apply",
                        "--plan-digest",
                        prev["plan_digest"],
                    ],
                    cwd=child,
                    text=True,
                )
            )
            self.assertEqual(app["status"], "applied", app)

        for rel, body in seeded.items():
            self.assertEqual((child / rel).read_text(encoding="utf-8"), body, rel)
        self.assertEqual(
            json.loads((child / ".agents/carik-release.json").read_text(encoding="utf-8"))["release_digest"],
            fresh_digest,
        )
        self.assertTrue((child / ".agents/ontology/system/skills/catalog.yaml").is_file())
        self.assertTrue((child / ".agents/ontology/system/harness/capabilities.yaml").is_file())
        chk = json.loads(
            subprocess.check_output(
                [sys.executable, "-B", str(child / "scripts/ontology_check.py"), "--vault", str(child), "--mode", "child", "--json"],
                cwd=child,
                text=True,
            )
        )
        self.assertEqual(chk["class_c_count"], 0, chk)

        meta_path = child / ".agents/carik-release.json"
        tampered = json.loads(meta_path.read_text(encoding="utf-8"))
        tampered["release_digest"] = "0" * 64
        meta_path.write_text(json.dumps(tampered, indent=2) + "\n", encoding="utf-8")
        tampered_run = subprocess.run(
            [sys.executable, "-B", str(child_upd), "--target", str(child), "--source", str(src_0911)],
            cwd=child,
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(tampered_run.returncode, 0, tampered_run.stdout)
        self.assertEqual(json.loads(tampered_run.stdout)["compatibility_reason"], "same-version-conflict")

    def test_stage2_l6_transition_rejects_legacy_bootstrap_at_1_0_0(self) -> None:
        old_1_0_0 = {
            "schema_version": 1,
            "profile": "app-build",
            "release_version": "1.0.0",
            "release_digest": "a" * 64,
        }
        new_1_0_0 = {
            "schema_version": 1,
            "profile": "app-build",
            "release_version": "1.0.0",
            "release_digest": "b" * 64,
        }
        with self.assertRaises(update_carik.Rejection) as ctx:
            update_carik.transition(
                old_1_0_0,
                new_1_0_0,
                legacy_bootstrap_digests={old_1_0_0["release_digest"]},
            )
        self.assertEqual(str(ctx.exception), "same-version-conflict")

        old_0_9_12 = dict(old_1_0_0, release_version="0.9.12")
        new_0_9_12 = dict(new_1_0_0, release_version="0.9.12")
        self.assertEqual(
            update_carik.transition(
                old_0_9_12,
                new_0_9_12,
                legacy_bootstrap_digests={old_0_9_12["release_digest"]},
            ),
            "idempotent-repair",
        )

    def _prepare_0912_candidate_and_fresh_digest(self) -> tuple[Path, str]:
        src_0912 = self.vendor_source()
        mpath = src_0912 / "work/build/carik-manifest.json"
        mdata = json.loads(mpath.read_text(encoding="utf-8"))
        mdata["release_version"] = "0.9.12"
        mpath.write_text(json.dumps(mdata, indent=2) + "\n", encoding="utf-8")
        fresh_0912 = self.root / "fresh-0912-ref"
        if fresh_0912.exists():
            shutil.rmtree(fresh_0912)
        subprocess.run(
            [sys.executable, "-B", str(src_0912 / "scripts/spawn_vault.py"), "--target", str(fresh_0912), "--source", str(src_0912), "--allow-external"],
            cwd=src_0912,
            check=True,
            capture_output=True,
        )
        fresh_digest = json.loads((fresh_0912 / ".agents/carik-release.json").read_text(encoding="utf-8"))["release_digest"]
        return src_0912, fresh_digest

    def test_stage3_0911_to_0912_app_build_hop2_recovery_low_b_and_owner_divergence(self) -> None:
        repo_root = Path(__file__).resolve().parents[4]
        if not shutil.which("git") or subprocess.run(
            ["git", "cat-file", "-e", "230d6c7^{commit}"], cwd=repo_root, capture_output=True
        ).returncode:
            self.skipTest("0.9.11 -> 0.9.12 recovery test requires commit 230d6c7")

        src_0911 = self.root / "factory-0911-base"
        archive = subprocess.check_output(["git", "archive", "--format=zip", "230d6c7"], cwd=repo_root)
        with zipfile.ZipFile(io.BytesIO(archive)) as zf:
            zf.extractall(src_0911)

        src_0912, fresh_digest = self._prepare_0912_candidate_and_fresh_digest()
        child = self.root / "child-0911-to-0912"
        subprocess.run(
            [sys.executable, "-B", str(src_0911 / "scripts/spawn_vault.py"), "--target", str(child), "--source", str(src_0911), "--allow-external"],
            cwd=src_0911,
            check=True,
            capture_output=True,
        )
        seeded = {
            ".agents/ontology/workspace/custom.yaml": "schema_version: 1\ndomain: governance\nscope: ws\n",
            ".agents/ontology/private/owner.yaml": "schema_version: 1\ndomain: owner\nscope: owner\n",
            ".agents/harness/local.md": "# Local Harness Fit\n",
        }
        for rel, body in seeded.items():
            write(child / rel, body)

        # Pre-v1.3.0 child updater predates retired_skill_digests; clear v1.3.0 retired dirs before synthetic 0.9.x Hop 1.
        for _retired_slug in ("carik-guided-goal", "goal"):
            shutil.rmtree(child / ".agents/skills" / _retired_slug, ignore_errors=True)
        child_upd = child / ".agents/skills/update-carik/scripts/update_carik.py"
        h1_prev = json.loads(
            subprocess.check_output(
                [sys.executable, "-B", str(child_upd), "--target", str(child), "--source", str(src_0912)],
                cwd=child,
                text=True,
            )
        )
        self.assertEqual(h1_prev["status"], "dry-run", h1_prev)
        self.assertEqual(h1_prev["compatibility_status"], "upgrade", h1_prev)
        h1_app = json.loads(
            subprocess.check_output(
                [sys.executable, "-B", str(child_upd), "--target", str(child), "--source", str(src_0912), "--apply", "--plan-digest", h1_prev["plan_digest"]],
                cwd=child,
                text=True,
            )
        )
        self.assertEqual(h1_app["status"], "applied", h1_app)

        h1_chk_proc = subprocess.run(
            [sys.executable, "-B", str(child / "scripts/ontology_check.py"), "--vault", str(child), "--mode", "child", "--json"],
            cwd=child,
            capture_output=True,
            text=True,
        )
        h1_chk = json.loads(h1_chk_proc.stdout)
        self.assertEqual(h1_chk_proc.returncode, 1, h1_chk)
        self.assertGreater(h1_chk["class_c_count"], 0, h1_chk)

        h2_proc = subprocess.run(
            [sys.executable, "-B", str(child_upd), "--target", str(child), "--source", str(src_0912)],
            cwd=child,
            capture_output=True,
            text=True,
        )
        h2_prev = json.loads(h2_proc.stdout)
        self.assertEqual(h2_proc.returncode, 0, h2_prev)
        self.assertEqual(h2_prev["status"], "dry-run", h2_prev)
        self.assertEqual(h2_prev["compatibility_status"], "idempotent-repair", h2_prev)
        h2_app = json.loads(
            subprocess.check_output(
                [sys.executable, "-B", str(child_upd), "--target", str(child), "--source", str(src_0912), "--apply", "--plan-digest", h2_prev["plan_digest"]],
                cwd=child,
                text=True,
            )
        )
        self.assertEqual(h2_app["status"], "applied", h2_app)

        for rel, body in seeded.items():
            self.assertEqual((child / rel).read_text(encoding="utf-8"), body, rel)
        self.assertEqual(
            json.loads((child / ".agents/carik-release.json").read_text(encoding="utf-8"))["release_digest"],
            fresh_digest,
        )

        chk = json.loads(
            subprocess.check_output(
                [sys.executable, "-B", str(child / "scripts/ontology_check.py"), "--vault", str(child), "--mode", "child", "--json"],
                cwd=child,
                text=True,
            )
        )
        self.assertEqual(len(list((child / ".agents/ontology/system").rglob("*.yaml"))), 9)
        self.assertEqual(chk["files_checked"], 11, chk)
        self.assertEqual(chk["class_c_count"], 0, chk)
        self.assertEqual(chk["class_b_count"], 0, chk)

        sys.path.insert(0, str(repo_root / "scripts"))
        import ontology_check

        gov_rules_doc = ontology_check.parse_ontology_yaml(
            (child / ".agents/ontology/system/governance/rules.yaml").read_text(encoding="utf-8")
        )
        gov_links_doc = ontology_check.parse_ontology_yaml(
            (child / ".agents/ontology/system/governance/links.yaml").read_text(encoding="utf-8")
        )
        self.assertEqual(len(gov_rules_doc["entities"]), 21)
        self.assertEqual(len(gov_rules_doc["metrics"]), 1)
        self.assertEqual(len(gov_links_doc["links"]), 13)
        child_entity_by_id = {e["id"]: e for e in gov_rules_doc["entities"]}
        for interim_id in (
            "sys:governance:rule:creative-law-product-invariants",
            "sys:governance:rule:creative-law-reasoning-before-work",
            "sys:governance:rule:creative-law-dialectical-circuit-breaker",
            "sys:governance:rule:agents-monitor-first-delegation",
        ):
            self.assertNotIn(interim_id, child_entity_by_id, f"LOW-B interim record survived Hop 2: {interim_id}")
        for charter_id in (
            "sys:governance:rule:charter-file-over-app",
            "sys:governance:rule:charter-reasoning-over-mechanic",
            "sys:governance:rule:charter-creative-sovereignty",
        ):
            rec = child_entity_by_id[charter_id]
            self.assertEqual(rec["review_status"], "approved")
            self.assertEqual(rec["approval_evidence"], rec["anchors"])
            self.assertEqual(rec["approval_evidence"][0]["path"], "CARIK-CHARTER.md")

        h3_prev = json.loads(
            subprocess.check_output(
                [sys.executable, "-B", str(child_upd), "--target", str(child), "--source", str(src_0912)],
                cwd=child,
                text=True,
            )
        )
        self.assertEqual(h3_prev["compatibility_status"], "idempotent-repair", h3_prev)
        self.assertEqual(h3_prev["added"], [], h3_prev)
        self.assertEqual(h3_prev["updated"], [], h3_prev)

        one_hop_child = self.root / "child-0911-canonical-one-hop"
        subprocess.run(
            [sys.executable, "-B", str(src_0911 / "scripts/spawn_vault.py"), "--target", str(one_hop_child), "--source", str(src_0911), "--allow-external"],
            cwd=src_0911,
            check=True,
            capture_output=True,
        )
        fac_upd = src_0912 / ".agents/skills/update-carik/scripts/update_carik.py"
        c_prev = json.loads(
            subprocess.check_output(
                [sys.executable, "-B", str(fac_upd), "--target", str(one_hop_child), "--source", str(src_0912)],
                cwd=src_0912,
                text=True,
            )
        )
        self.assertEqual(c_prev["status"], "dry-run", c_prev)
        c_app = json.loads(
            subprocess.check_output(
                [sys.executable, "-B", str(fac_upd), "--target", str(one_hop_child), "--source", str(src_0912), "--apply", "--plan-digest", c_prev["plan_digest"]],
                cwd=src_0912,
                text=True,
            )
        )
        self.assertEqual(c_app["status"], "applied", c_app)
        self.assertEqual(
            json.loads((one_hop_child / ".agents/carik-release.json").read_text(encoding="utf-8"))["release_digest"],
            fresh_digest,
        )
        c_chk = json.loads(
            subprocess.check_output(
                [sys.executable, "-B", str(one_hop_child / "scripts/ontology_check.py"), "--vault", str(one_hop_child), "--mode", "child", "--json"],
                cwd=one_hop_child,
                text=True,
            )
        )
        self.assertEqual(c_chk["files_checked"], 9, c_chk)
        self.assertEqual(c_chk["class_c_count"], 0, c_chk)
        self.assertEqual(c_chk["class_b_count"], 0, c_chk)

        div_child = self.root / "child-0911-owner-diverged"
        subprocess.run(
            [sys.executable, "-B", str(src_0911 / "scripts/spawn_vault.py"), "--target", str(div_child), "--source", str(src_0911), "--allow-external"],
            cwd=src_0911,
            check=True,
            capture_output=True,
        )
        agents_path = div_child / "AGENTS.md"
        law_path = div_child / "CREATIVE-LAW.md"
        agents_edited = agents_path.read_text(encoding="utf-8").replace(
            "4. Intellectual Integrity, Mandatory Behavioral Governance & Anti-Sycophancy",
            "4. Custom Team Governance",
            1,
        )
        law_edited = law_path.read_text(encoding="utf-8").replace(
            "2.4 Architectural Philosophy: Human-Sovereign, File-First, Intelligence-First Agentic Harness Architecture",
            "2.4 Custom Project Philosophy",
            1,
        )
        self.assertIn("4. Custom Team Governance", agents_edited)
        self.assertIn("2.4 Custom Project Philosophy", law_edited)
        agents_path.write_text(agents_edited, encoding="utf-8")
        law_path.write_text(law_edited, encoding="utf-8")
        agents_bytes = agents_path.read_bytes()
        law_bytes = law_path.read_bytes()

        d_prev = json.loads(
            subprocess.check_output(
                [sys.executable, "-B", str(fac_upd), "--target", str(div_child), "--source", str(src_0912)],
                cwd=src_0912,
                text=True,
            )
        )
        d_app = json.loads(
            subprocess.check_output(
                [sys.executable, "-B", str(fac_upd), "--target", str(div_child), "--source", str(src_0912), "--apply", "--plan-digest", d_prev["plan_digest"]],
                cwd=src_0912,
                text=True,
            )
        )
        self.assertEqual(d_app["status"], "applied", d_app)
        self.assertEqual(agents_path.read_bytes(), agents_bytes)
        self.assertEqual(law_path.read_bytes(), law_bytes)

        d_chk_proc = subprocess.run(
            [sys.executable, "-B", str(div_child / "scripts/ontology_check.py"), "--vault", str(div_child), "--mode", "child", "--json"],
            cwd=div_child,
            capture_output=True,
            text=True,
        )
        self.assertEqual(d_chk_proc.returncode, 0, d_chk_proc.stdout + d_chk_proc.stderr)
        d_chk = json.loads(d_chk_proc.stdout)
        self.assertEqual(d_chk["class_c_count"], 0, d_chk)
        diverged_codes = {f["code"] for f in d_chk["findings"]}
        self.assertEqual(diverged_codes, {"OWNER_FILE_DIVERGED"}, d_chk)
        diverged_paths = {f["anchor_path"] for f in d_chk["findings"]}
        self.assertEqual(diverged_paths, {"AGENTS.md", "CREATIVE-LAW.md"}, d_chk)

        div_ev = ontology_check.inspect_record_evidence(
            ontology_check.load_ontology_records(div_child), div_child, mode="child"
        )
        div_by_id = {r["id"]: r for r in div_ev["records"]}
        self.assertEqual(div_by_id["sys:governance:rule:agents-behavioral-governance"]["derived_status"], "unverified")
        self.assertFalse(div_by_id["sys:governance:rule:agents-behavioral-governance"]["e3_eligible"])
        self.assertEqual(div_by_id["sys:governance:approval_gate:goal-contract"]["derived_status"], "unverified")
        self.assertFalse(div_by_id["sys:governance:approval_gate:goal-contract"]["e3_eligible"])
        for charter_id in (
            "sys:governance:rule:charter-file-over-app",
            "sys:governance:rule:charter-reasoning-over-mechanic",
            "sys:governance:rule:charter-creative-sovereignty",
        ):
            self.assertEqual(div_by_id[charter_id]["derived_status"], "verified")
            self.assertTrue(div_by_id[charter_id]["approved_effective"])

        meta_path = child / ".agents/carik-release.json"
        tampered = json.loads(meta_path.read_text(encoding="utf-8"))
        tampered["release_digest"] = "0" * 64
        meta_path.write_text(json.dumps(tampered, indent=2) + "\n", encoding="utf-8")
        tampered_run = subprocess.run(
            [sys.executable, "-B", str(child_upd), "--target", str(child), "--source", str(src_0912)],
            cwd=child,
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(tampered_run.returncode, 0, tampered_run.stdout)
        self.assertEqual(json.loads(tampered_run.stdout)["compatibility_reason"], "same-version-conflict")

    def test_stage3_098_and_0910_to_0912_app_build_recovery(self) -> None:
        repo_root = Path(__file__).resolve().parents[4]
        src_0912, fresh_digest = self._prepare_0912_candidate_and_fresh_digest()
        for label, commit_sha in (("098", "62d5f19"), ("0910", "64f5c03")):
            if not shutil.which("git") or subprocess.run(
                ["git", "cat-file", "-e", f"{commit_sha}^{{commit}}"], cwd=repo_root, capture_output=True
            ).returncode:
                self.skipTest(f"Recovery test requires commit {commit_sha}")
            src_old = self.root / f"factory-{label}-to-0912"
            archive = subprocess.check_output(["git", "archive", "--format=zip", commit_sha], cwd=repo_root)
            with zipfile.ZipFile(io.BytesIO(archive)) as zf:
                zf.extractall(src_old)
            child = self.root / f"child-{label}-to-0912"
            subprocess.run(
                [sys.executable, "-B", str(src_old / "scripts/spawn_vault.py"), "--target", str(child), "--source", str(src_old), "--allow-external"],
                cwd=src_old,
                check=True,
                capture_output=True,
            )
            seeded = {
                ".agents/ontology/workspace/custom.yaml": "schema_version: 1\ndomain: governance\nscope: ws\n",
                ".agents/ontology/private/owner.yaml": "schema_version: 1\ndomain: owner\nscope: owner\n",
                ".agents/harness/local.md": f"# Local {label}\n",
            }
            for rel, body in seeded.items():
                write(child / rel, body)
            # Pre-v1.3.0 child updater predates retired_skill_digests; clear v1.3.0 retired dirs before synthetic 0.9.x Hop 1.
            for _retired_slug in ("carik-guided-goal", "goal"):
                shutil.rmtree(child / ".agents/skills" / _retired_slug, ignore_errors=True)
            child_upd = child / ".agents/skills/update-carik/scripts/update_carik.py"
            for expected_compat in ("upgrade", "idempotent-repair"):
                prev = json.loads(
                    subprocess.check_output(
                        [sys.executable, "-B", str(child_upd), "--target", str(child), "--source", str(src_0912)],
                        cwd=child,
                        text=True,
                    )
                )
                self.assertEqual(prev["status"], "dry-run", (label, prev))
                self.assertEqual(prev["compatibility_status"], expected_compat, (label, prev))
                app = json.loads(
                    subprocess.check_output(
                        [sys.executable, "-B", str(child_upd), "--target", str(child), "--source", str(src_0912), "--apply", "--plan-digest", prev["plan_digest"]],
                        cwd=child,
                        text=True,
                    )
                )
                self.assertEqual(app["status"], "applied", (label, app))
            for rel, body in seeded.items():
                self.assertEqual((child / rel).read_text(encoding="utf-8"), body, (label, rel))
            self.assertEqual(
                json.loads((child / ".agents/carik-release.json").read_text(encoding="utf-8"))["release_digest"],
                fresh_digest,
                label,
            )
            chk = json.loads(
                subprocess.check_output(
                    [sys.executable, "-B", str(child / "scripts/ontology_check.py"), "--vault", str(child), "--mode", "child", "--json"],
                    cwd=child,
                    text=True,
                )
            )
            self.assertEqual(len(list((child / ".agents/ontology/system").rglob("*.yaml"))), 9, label)
            self.assertEqual(chk["files_checked"], 11, (label, chk))
            self.assertEqual(chk["class_c_count"], 0, (label, chk))
            self.assertEqual(chk["class_b_count"], 0, (label, chk))

    def _prepare_0913_candidate_and_fresh_digest(self) -> tuple[Path, str]:
        src_0913 = self.vendor_source()
        mpath = src_0913 / "work/build/carik-manifest.json"
        mdata = json.loads(mpath.read_text(encoding="utf-8"))
        mdata["release_version"] = "0.9.13"
        mpath.write_text(json.dumps(mdata, indent=2) + "\n", encoding="utf-8")
        fresh_0913 = self.root / "fresh-0913-ref"
        if fresh_0913.exists():
            shutil.rmtree(fresh_0913)
        subprocess.run(
            [sys.executable, "-B", str(src_0913 / "scripts/spawn_vault.py"), "--target", str(fresh_0913), "--source", str(src_0913), "--allow-external"],
            cwd=src_0913,
            check=True,
            capture_output=True,
        )
        fresh_digest = json.loads((fresh_0913 / ".agents/carik-release.json").read_text(encoding="utf-8"))["release_digest"]
        return src_0913, fresh_digest

    def test_stage4_8_0912_to_0913_app_build_hop2_recovery_low3_and_tamper_guard(self) -> None:
        repo_root = Path(__file__).resolve().parents[4]
        if not shutil.which("git") or subprocess.run(
            ["git", "cat-file", "-e", "368e16a^{commit}"], cwd=repo_root, capture_output=True
        ).returncode:
            self.skipTest("0.9.12 -> 0.9.13 recovery test requires commit 368e16a")

        src_0912 = self.root / "factory-0912-base"
        archive = subprocess.check_output(["git", "archive", "--format=zip", "368e16a"], cwd=repo_root)
        with zipfile.ZipFile(io.BytesIO(archive)) as zf:
            zf.extractall(src_0912)

        src_0913, fresh_digest = self._prepare_0913_candidate_and_fresh_digest()
        child = self.root / "child-0912-to-0913"
        subprocess.run(
            [sys.executable, "-B", str(src_0912 / "scripts/spawn_vault.py"), "--target", str(child), "--source", str(src_0912), "--allow-external"],
            cwd=src_0912,
            check=True,
            capture_output=True,
        )
        seeded = {
            ".agents/ontology/workspace/memory/local.yaml": "schema_version: 1\ndomain: memory\nscope: ws\nentities: []\n",
            ".agents/ontology/private/owner.yaml": "schema_version: 1\ndomain: owner\nscope: owner\nentities: []\n",
            "PERSONA-PEMILIK.md": "# Persona Pemilik\n\nPrivate owner preferences.\n",
            ".agents/harness/local.md": "# Local Harness Fit\n",
        }
        for rel, body in seeded.items():
            write(child / rel, body)

        # Pre-v1.3.0 child updater predates retired_skill_digests; clear v1.3.0 retired dirs before synthetic 0.9.x Hop 1.
        for _retired_slug in ("carik-guided-goal", "goal"):
            shutil.rmtree(child / ".agents/skills" / _retired_slug, ignore_errors=True)
        child_upd = child / ".agents/skills/update-carik/scripts/update_carik.py"
        h1_prev = json.loads(
            subprocess.check_output(
                [sys.executable, "-B", str(child_upd), "--target", str(child), "--source", str(src_0913)],
                cwd=child,
                text=True,
            )
        )
        self.assertEqual(h1_prev["status"], "dry-run", h1_prev)
        self.assertEqual(h1_prev["compatibility_status"], "upgrade", h1_prev)
        h1_app = json.loads(
            subprocess.check_output(
                [sys.executable, "-B", str(child_upd), "--target", str(child), "--source", str(src_0913), "--apply", "--plan-digest", h1_prev["plan_digest"]],
                cwd=child,
                text=True,
            )
        )
        self.assertEqual(h1_app["status"], "applied", h1_app)

        h2_proc = subprocess.run(
            [sys.executable, "-B", str(child_upd), "--target", str(child), "--source", str(src_0913)],
            cwd=child,
            capture_output=True,
            text=True,
        )
        h2_prev = json.loads(h2_proc.stdout)
        self.assertEqual(h2_proc.returncode, 0, h2_prev)
        self.assertEqual(h2_prev["status"], "dry-run", h2_prev)
        self.assertEqual(h2_prev["compatibility_status"], "idempotent-repair", h2_prev)
        h2_app = json.loads(
            subprocess.check_output(
                [sys.executable, "-B", str(child_upd), "--target", str(child), "--source", str(src_0913), "--apply", "--plan-digest", h2_prev["plan_digest"]],
                cwd=child,
                text=True,
            )
        )
        self.assertEqual(h2_app["status"], "applied", h2_app)

        for rel, body in seeded.items():
            self.assertEqual((child / rel).read_text(encoding="utf-8"), body, rel)
        self.assertEqual(
            json.loads((child / ".agents/carik-release.json").read_text(encoding="utf-8"))["release_digest"],
            fresh_digest,
        )

        chk = json.loads(
            subprocess.check_output(
                [sys.executable, "-B", str(child / "scripts/ontology_check.py"), "--vault", str(child), "--mode", "child", "--json"],
                cwd=child,
                text=True,
            )
        )
        self.assertEqual(len(list((child / ".agents/ontology/system").rglob("*.yaml"))), 9)
        self.assertEqual(chk["files_checked"], 11, chk)
        self.assertEqual(chk["class_c_count"], 0, chk)
        self.assertEqual(chk["class_b_count"], 0, chk)

        sys.path.insert(0, str(repo_root / "scripts"))
        import ontology_check

        links_doc = ontology_check.parse_ontology_yaml(
            (child / ".agents/ontology/system/governance/links.yaml").read_text(encoding="utf-8")
        )
        links_by_id = {lk["id"]: lk for lk in links_doc["links"]}
        self.assertEqual(
            links_by_id["sys:governance:link:behavioral-governance-constrains-define-goal"]["evidence"][0]["line_hint"],
            60,
        )
        readme_text = (child / ".agents/ontology/README.md").read_text(encoding="utf-8")
        for tok in ("TC-M1", "TC-P1", "TC-R1", "TC-X5", "TC-D1"):
            self.assertIn(tok, readme_text)

        h3_prev = json.loads(
            subprocess.check_output(
                [sys.executable, "-B", str(child_upd), "--target", str(child), "--source", str(src_0913)],
                cwd=child,
                text=True,
            )
        )
        self.assertEqual(h3_prev["compatibility_status"], "idempotent-repair", h3_prev)
        self.assertEqual(h3_prev["added"], [], h3_prev)
        self.assertEqual(h3_prev["updated"], [], h3_prev)

        one_hop_child = self.root / "child-0912-canonical-one-hop"
        subprocess.run(
            [sys.executable, "-B", str(src_0912 / "scripts/spawn_vault.py"), "--target", str(one_hop_child), "--source", str(src_0912), "--allow-external"],
            cwd=src_0912,
            check=True,
            capture_output=True,
        )
        fac_upd = src_0913 / ".agents/skills/update-carik/scripts/update_carik.py"
        c_prev = json.loads(
            subprocess.check_output(
                [sys.executable, "-B", str(fac_upd), "--target", str(one_hop_child), "--source", str(src_0913)],
                cwd=src_0913,
                text=True,
            )
        )
        self.assertEqual(c_prev["status"], "dry-run", c_prev)
        c_app = json.loads(
            subprocess.check_output(
                [sys.executable, "-B", str(fac_upd), "--target", str(one_hop_child), "--source", str(src_0913), "--apply", "--plan-digest", c_prev["plan_digest"]],
                cwd=src_0913,
                text=True,
            )
        )
        self.assertEqual(c_app["status"], "applied", c_app)
        self.assertEqual(
            json.loads((one_hop_child / ".agents/carik-release.json").read_text(encoding="utf-8"))["release_digest"],
            fresh_digest,
        )
        c_chk = json.loads(
            subprocess.check_output(
                [sys.executable, "-B", str(one_hop_child / "scripts/ontology_check.py"), "--vault", str(one_hop_child), "--mode", "child", "--json"],
                cwd=one_hop_child,
                text=True,
            )
        )
        self.assertEqual(c_chk["files_checked"], 9, c_chk)
        self.assertEqual(c_chk["class_c_count"], 0, c_chk)
        self.assertEqual(c_chk["class_b_count"], 0, c_chk)

        meta_path = child / ".agents/carik-release.json"
        tampered = json.loads(meta_path.read_text(encoding="utf-8"))
        tampered["release_digest"] = "0" * 64
        meta_path.write_text(json.dumps(tampered, indent=2) + "\n", encoding="utf-8")
        tampered_run = subprocess.run(
            [sys.executable, "-B", str(child_upd), "--target", str(child), "--source", str(src_0913)],
            cwd=child,
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(tampered_run.returncode, 0, tampered_run.stdout)
        self.assertEqual(json.loads(tampered_run.stdout)["compatibility_reason"], "same-version-conflict")

    def test_stage4_8_098_0910_0911_to_0913_app_build_recovery(self) -> None:
        repo_root = Path(__file__).resolve().parents[4]
        src_0913, fresh_digest = self._prepare_0913_candidate_and_fresh_digest()
        for label, commit_sha in (("098", "62d5f19"), ("0910", "64f5c03"), ("0911", "230d6c7")):
            if not shutil.which("git") or subprocess.run(
                ["git", "cat-file", "-e", f"{commit_sha}^{{commit}}"], cwd=repo_root, capture_output=True
            ).returncode:
                self.skipTest(f"Recovery test requires commit {commit_sha}")
            src_old = self.root / f"factory-{label}-to-0913"
            archive = subprocess.check_output(["git", "archive", "--format=zip", commit_sha], cwd=repo_root)
            with zipfile.ZipFile(io.BytesIO(archive)) as zf:
                zf.extractall(src_old)
            child = self.root / f"child-{label}-to-0913"
            subprocess.run(
                [sys.executable, "-B", str(src_old / "scripts/spawn_vault.py"), "--target", str(child), "--source", str(src_old), "--allow-external"],
                cwd=src_old,
                check=True,
                capture_output=True,
            )
            seeded = {
                ".agents/ontology/workspace/memory/local.yaml": "schema_version: 1\ndomain: memory\nscope: ws\nentities: []\n",
                ".agents/ontology/private/owner.yaml": "schema_version: 1\ndomain: owner\nscope: owner\nentities: []\n",
                "PERSONA-PEMILIK.md": f"# Persona Pemilik {label}\n",
                ".agents/harness/local.md": f"# Local {label}\n",
            }
            for rel, body in seeded.items():
                write(child / rel, body)
            # Pre-v1.3.0 child updater predates retired_skill_digests; clear v1.3.0 retired dirs before synthetic 0.9.x Hop 1.
            for _retired_slug in ("carik-guided-goal", "goal"):
                shutil.rmtree(child / ".agents/skills" / _retired_slug, ignore_errors=True)
            child_upd = child / ".agents/skills/update-carik/scripts/update_carik.py"
            for expected_compat in ("upgrade", "idempotent-repair"):
                prev = json.loads(
                    subprocess.check_output(
                        [sys.executable, "-B", str(child_upd), "--target", str(child), "--source", str(src_0913)],
                        cwd=child,
                        text=True,
                    )
                )
                self.assertEqual(prev["status"], "dry-run", (label, prev))
                self.assertEqual(prev["compatibility_status"], expected_compat, (label, prev))
                app = json.loads(
                    subprocess.check_output(
                        [sys.executable, "-B", str(child_upd), "--target", str(child), "--source", str(src_0913), "--apply", "--plan-digest", prev["plan_digest"]],
                        cwd=child,
                        text=True,
                    )
                )
                self.assertEqual(app["status"], "applied", (label, app))
            for rel, body in seeded.items():
                self.assertEqual((child / rel).read_text(encoding="utf-8"), body, (label, rel))
            self.assertEqual(
                json.loads((child / ".agents/carik-release.json").read_text(encoding="utf-8"))["release_digest"],
                fresh_digest,
                label,
            )
            chk = json.loads(
                subprocess.check_output(
                    [sys.executable, "-B", str(child / "scripts/ontology_check.py"), "--vault", str(child), "--mode", "child", "--json"],
                    cwd=child,
                    text=True,
                )
            )
            self.assertEqual(len(list((child / ".agents/ontology/system").rglob("*.yaml"))), 9, label)
            self.assertEqual(chk["files_checked"], 11, (label, chk))
            self.assertEqual(chk["class_c_count"], 0, (label, chk))
            self.assertEqual(chk["class_b_count"], 0, (label, chk))

    def test_debt_0012_index_protected_user_paths_and_preservation(self) -> None:
        sterile_path = Path(__file__).resolve().parents[4] / "work/build/carik-source/.agents/skills/update-carik/scripts/update_carik.py"
        spec = importlib.util.spec_from_file_location("sterile_update_carik_d12", sterile_path)
        sterile = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sterile)

        self.assertIn(".agents/index/", update_carik.DEFAULT_PROTECTED_USER_PATHS)
        self.assertIn(".agents/index/", update_carik.APP_BUILD_PROTECTED_USER_PATHS)
        self.assertIn(".agents/index/", sterile.DEFAULT_PROTECTED_USER_PATHS)

        for name, module in (("factory", update_carik), ("sterile", sterile)):
            with self.subTest(updater=name), mock.patch.object(update_carik, "run_update", module.run_update):
                target = self.root / f"idx-preserve-{name}"
                write(target / "AGENTS.md", "AGENTS v1\n")
                write(target / update_carik.META, json.dumps(dict(
                    schema_version=1,
                    profile="public",
                    upstream_skills=["alpha"],
                    upstream_owned_paths=["AGENTS.md", "scripts/", update_carik.META, ".agents/index/"],
                )))
                idx_bytes = b"SQLite format 3\x00owner-index-bytes"
                (target / ".agents/index").mkdir(parents=True, exist_ok=True)
                (target / ".agents/index/vault-fts5.sqlite").write_bytes(idx_bytes)
                rel1 = self.make_release(f"idx-{name}-1", "AGENTS v2\n", owned_extra=[".agents/index/"], ship_extra=False)
                r1 = self.checked_update(target, rel1, False, None, True)
                self.assertEqual(r1["status"], "applied", r1)
                rel2 = self.make_release(f"idx-{name}-2", "AGENTS v3\n", owned_extra=[".agents/index/"], ship_extra=False)
                write(rel2 / ".agents/index/vault-fts5.sqlite", "overwritten-by-upstream")
                meta = json.loads((rel2 / update_carik.META).read_text(encoding="utf-8"))
                write(rel2 / update_carik.META, json.dumps(dict(meta, protected_user_paths=[])))
                r2 = self.checked_update(target, rel2, False, None, True)
                self.assertEqual(r2["status"], "applied", r2)
                self.assertEqual((target / ".agents/index/vault-fts5.sqlite").read_bytes(), idx_bytes)

    def test_debt_0012_0913_to_1_0_0_public_and_app_build_upgrade_parity(self) -> None:
        repo_root = Path(__file__).resolve().parents[4]
        if not shutil.which("git") or subprocess.run(
            ["git", "cat-file", "-e", "e383647^{commit}"], cwd=repo_root, capture_output=True
        ).returncode:
            self.skipTest("0.9.13 -> 1.0.0 parity test requires commit e383647")

        seeded_text = {
            ".agents/ontology/workspace/memory/local.yaml": "schema_version: 1\ndomain: memory\nscope: ws\nentities: []\n",
            ".agents/ontology/private/owner.yaml": "schema_version: 1\ndomain: owner\nscope: owner\nentities: []\n",
            "PERSONA-PEMILIK.md": "# Persona Pemilik 1.0.0\n",
            ".agents/harness/local.md": "# Local Harness 1.0.0\n",
        }
        seeded_idx_bytes = b"SQLite format 3\x00owner-local-index-bytes"

        # 1. Public 0.9.13 (immutable e383647 ZIP) -> 1.0.0 (rebuilt ZIP) single-hop upgrade
        pub_0913_zip = subprocess.check_output(
            ["git", "show", "e383647:work/build/carik-vault-release.zip"], cwd=repo_root
        )
        pub_child = self.root / "pub-0913-to-100"
        with zipfile.ZipFile(io.BytesIO(pub_0913_zip)) as zf:
            zf.extractall(pub_child)
        pub_vault = pub_child / "carik-vault"
        for rel, body in seeded_text.items():
            write(pub_vault / rel, body)
        (pub_vault / ".agents/index").mkdir(parents=True, exist_ok=True)
        (pub_vault / ".agents/index/vault-fts5.sqlite").write_bytes(seeded_idx_bytes)

        rel_100_zip = repo_root / "work/build/carik-vault-release.zip"
        pub_upd = repo_root / "work/build/carik-source/.agents/skills/update-carik/scripts/update_carik.py"
        p_prev = json.loads(
            subprocess.check_output(
                [sys.executable, "-B", str(pub_upd), "--target", str(pub_vault), "--source", str(rel_100_zip)],
                cwd=pub_vault,
                text=True,
            )
        )
        self.assertEqual(p_prev["status"], "dry-run", p_prev)
        self.assertEqual(p_prev["compatibility_status"], "upgrade", p_prev)
        self.assertEqual(
            p_prev.get("retired_to_backup"),
            [".agents/skills/carik-guided-goal", ".agents/skills/goal"],
            p_prev,
        )
        p_app = json.loads(
            subprocess.check_output(
                [sys.executable, "-B", str(pub_upd), "--target", str(pub_vault), "--source", str(rel_100_zip), "--apply", "--plan-digest", p_prev["plan_digest"]],
                cwd=pub_vault,
                text=True,
            )
        )
        expected_version = json.loads((repo_root / "work/build/carik-manifest.json").read_text(encoding="utf-8"))["release_version"]
        self.assertEqual(p_app["status"], "applied", p_app)
        self.assertEqual(p_app["post_version"], expected_version, p_app)
        self.assertEqual(
            p_app.get("retired_to_backup"),
            [".agents/skills/carik-guided-goal", ".agents/skills/goal"],
            p_app,
        )
        self.assertTrue((pub_vault / ".agents/skills/guided-goal/SKILL.md").is_file())
        self.assertFalse((pub_vault / ".agents/skills/carik-guided-goal").exists())
        self.assertFalse((pub_vault / ".agents/skills/goal").exists())
        p_backup = pub_vault / p_app["backup_dir"]
        self.assertTrue((p_backup / ".agents/skills/carik-guided-goal/SKILL.md").is_file())
        self.assertTrue((p_backup / ".agents/skills/goal/SKILL.md").is_file())
        pub_meta = json.loads((pub_vault / ".agents/carik-release.json").read_text(encoding="utf-8"))
        self.assertIn(".agents/index/", pub_meta["protected_user_paths"])
        self.assertIn(".agents/index/", (pub_vault / ".agents/skills/backup-drive/SKILL.md").read_text(encoding="utf-8"))
        self.assertIn("owner-private-fts5.sqlite*", (pub_vault / ".agents/ontology/README.md").read_text(encoding="utf-8"))
        for rel, body in seeded_text.items():
            self.assertEqual((pub_vault / rel).read_text(encoding="utf-8"), body, rel)
        self.assertEqual((pub_vault / ".agents/index/vault-fts5.sqlite").read_bytes(), seeded_idx_bytes)
        p_chk = json.loads(
            subprocess.check_output(
                [sys.executable, "-B", str(repo_root / "scripts/ontology_check.py"), "--vault", str(pub_vault), "--mode", "child", "--json"],
                cwd=pub_vault,
                text=True,
            )
        )
        self.assertEqual(p_chk["class_c_count"], 0, p_chk)
        self.assertEqual(p_chk["class_b_count"], 0, p_chk)
        p_rep = json.loads(
            subprocess.check_output(
                [sys.executable, "-B", str(pub_upd), "--target", str(pub_vault), "--source", str(rel_100_zip)],
                cwd=pub_vault,
                text=True,
            )
        )
        self.assertEqual(p_rep["compatibility_status"], "idempotent-repair", p_rep)
        self.assertEqual(p_rep["added"], [], p_rep)
        self.assertEqual(p_rep["updated"], [], p_rep)

        # 2. app-build 0.9.13 (git archive e383647) -> 1.0.0 canonical Step-1 clean factory export
        src_0913 = self.root / "factory-0913-base"
        archive_0913 = subprocess.check_output(["git", "archive", "--format=zip", "e383647"], cwd=repo_root)
        with zipfile.ZipFile(io.BytesIO(archive_0913)) as zf:
            zf.extractall(src_0913)
        app_child = self.root / "app-0913-to-100"
        subprocess.run(
            [sys.executable, "-B", str(src_0913 / "scripts/spawn_vault.py"), "--target", str(app_child), "--source", str(src_0913), "--allow-external"],
            cwd=src_0913,
            check=True,
            capture_output=True,
        )
        for rel, body in seeded_text.items():
            write(app_child / rel, body)
        (app_child / ".agents/index").mkdir(parents=True, exist_ok=True)
        (app_child / ".agents/index/vault-fts5.sqlite").write_bytes(seeded_idx_bytes)

        src_100 = self.vendor_source()
        fresh_100 = self.root / "fresh-100-ref"
        subprocess.run(
            [sys.executable, "-B", str(src_100 / "scripts/spawn_vault.py"), "--target", str(fresh_100), "--source", str(src_100), "--allow-external"],
            cwd=src_100,
            check=True,
            capture_output=True,
        )
        fresh_100_digest = json.loads((fresh_100 / ".agents/carik-release.json").read_text(encoding="utf-8"))["release_digest"]

        fac_upd = src_100 / ".agents/skills/update-carik/scripts/update_carik.py"
        a_prev = json.loads(
            subprocess.check_output(
                [sys.executable, "-B", str(fac_upd), "--target", str(app_child), "--source", str(src_100)],
                cwd=src_100,
                text=True,
            )
        )
        self.assertEqual(a_prev["status"], "dry-run", a_prev)
        self.assertEqual(a_prev["compatibility_status"], "upgrade", a_prev)
        a_app = json.loads(
            subprocess.check_output(
                [sys.executable, "-B", str(fac_upd), "--target", str(app_child), "--source", str(src_100), "--apply", "--plan-digest", a_prev["plan_digest"]],
                cwd=src_100,
                text=True,
            )
        )
        self.assertEqual(a_app["status"], "applied", a_app)
        self.assertEqual(a_app["post_version"], expected_version, a_app)
        app_meta = json.loads((app_child / ".agents/carik-release.json").read_text(encoding="utf-8"))
        self.assertEqual(app_meta["release_digest"], fresh_100_digest)
        self.assertIn(".agents/index/", app_meta["protected_user_paths"])
        self.assertFalse((app_child / "scripts/fts5_index.py").exists())
        for rel, body in seeded_text.items():
            self.assertEqual((app_child / rel).read_text(encoding="utf-8"), body, rel)
        self.assertEqual((app_child / ".agents/index/vault-fts5.sqlite").read_bytes(), seeded_idx_bytes)
        a_chk = json.loads(
            subprocess.check_output(
                [sys.executable, "-B", str(app_child / "scripts/ontology_check.py"), "--vault", str(app_child), "--mode", "child", "--json"],
                cwd=app_child,
                text=True,
            )
        )
        self.assertEqual(a_chk["class_c_count"], 0, a_chk)
        self.assertEqual(a_chk["class_b_count"], 0, a_chk)
        a_rep = json.loads(
            subprocess.check_output(
                [sys.executable, "-B", str(fac_upd), "--target", str(app_child), "--source", str(src_100)],
                cwd=src_100,
                text=True,
            )
        )
        self.assertEqual(a_rep["compatibility_status"], "idempotent-repair", a_rep)
        self.assertEqual(a_rep["added"], [], a_rep)
        self.assertEqual(a_rep["updated"], [], a_rep)

    def _load_public_updater_module(self):
        repo_root = Path(__file__).resolve().parents[4]
        pub_path = repo_root / "work/build/carik-source/.agents/skills/update-carik/scripts/update_carik.py"
        spec = importlib.util.spec_from_file_location("public_update_carik_test_mod", pub_path)
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod, pub_path

    def _make_signed_public_release(self, name: str, version: str = "1.1.1") -> Path:
        rel = self.root / name
        write(rel / ".gitignore", "# upstream gitignore\n/.agents/index/\n/.agents/sessions/runs/\n")
        write(rel / "AGENTS.md", "# Public Upstream AGENTS v2\n")
        write(rel / "CREATIVE-LAW.md", "# Public Upstream CREATIVE-LAW\n")
        write(rel / "MULAI-DARI-SINI.md", "# Public Upstream MULAI\n")
        write(rel / "README.md", "# Public Upstream README\n")
        write(rel / "WORKFLOW.md", "# Public Upstream WORKFLOW\n")
        write(rel / "CARIK-CHARTER.md", "# Upstream Charter v2\n")
        write(rel / "SCOPE.md", "# Upstream Scope Template\n")
        write(rel / ".agents/Memory.md", "# Upstream Memory Template\n")
        write(rel / ".agents/Context.md", "# Upstream Context Template\n")
        write(rel / ".agents/Lessons.md", "# Upstream Lessons Template\n")
        write(rel / ".agents/SOUL.md", "# Upstream SOUL v2\n")
        write(rel / ".agents/Debt.md", "# Upstream Debt Template Should Stay Ignored\n")
        write(rel / ".agents/skills/demo/SKILL.md", "---\nname: demo\ndescription: demo\n---\n# demo v2\n")
        write(
            rel / ".agents/skills/manifest.json",
            json.dumps({"schema_version": 1, "harness_owned": {"demo": {"publish_user": False}}, "retired": []}) + "\n",
        )
        write(rel / "scripts/sync-skills.py", "# sync v2\n", 0o755)
        meta = {
            "schema_version": 1,
            "release_version": version,
            "profile": "public",
            "built_date": "2026-12-02",
            "upstream_skills": ["demo"],
            "upstream_owned_paths": [
                "AGENTS.md",
                "CREATIVE-LAW.md",
                "MULAI-DARI-SINI.md",
                "README.md",
                "WORKFLOW.md",
                "CARIK-CHARTER.md",
                ".agents/carik-release.json",
                ".agents/skills/manifest.json",
                "scripts/",
            ],
            "protected_user_paths": list(update_carik.DEFAULT_PROTECTED_USER_PATHS),
            "seed_files": list(update_carik.SEED_IF_MISSING),
            "retired_skills": [],
        }
        meta["release_digest"] = update_carik.public_release_digest(rel, meta)
        write(rel / update_carik.META, json.dumps(meta, indent=2) + "\n")
        return rel

    def test_app_build_classifies_9_protected_files_against_authoritative_templates(self) -> None:
        repo_root = Path(__file__).resolve().parents[4]
        src = self.vendor_source()
        for rel in (".agents/SOUL.md", ".gitignore", "MULAI-DARI-SINI.md", "README.md", "work/WORKFLOW.md"):
            if (repo_root / rel).is_file():
                dst = src / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(repo_root / rel, dst)

        child = self.root / "app-child-9files"
        subprocess.run(
            [sys.executable, "-B", str(src / "scripts/spawn_vault.py"), "--target", str(child), "--source", str(src), "--allow-external", "--profile", "app-build"],
            cwd=src,
            check=True,
            capture_output=True,
        )
        debt_text = "# Engineering Debt\n\n## DEBT-0001\nOwner project debt.\n"
        write(child / ".agents/Debt.md", debt_text)
        write(child / ".gitignore", "# child custom gitignore\n")
        write(child / ".agents/SOUL.md", "# child custom SOUL\n")

        expected_map = {
            ".gitignore": "profiles/app-build/templates/.gitignore",
            "AGENTS.md": "profiles/app-build/templates/AGENTS.md",
            "CREATIVE-LAW.md": "profiles/app-build/templates/CREATIVE-LAW.md",
            "MULAI-DARI-SINI.md": "profiles/app-build/templates/MULAI-DARI-SINI.md",
            "README.md": "profiles/app-build/templates/README.md",
            "WORKFLOW.md": "profiles/app-build/WORKFLOW.md",
            "work/WORKFLOW.md": "profiles/app-build/WORKFLOW.md",
            ".agents/SOUL.md": ".agents/SOUL.md",
        }
        res = update_carik.run_update(child, src, False, None, False, diff_protected=True)
        self.assertEqual(res["status"], "dry-run", res)
        self.assertEqual(set(res["control_files_with_upstream_changes"]), set(expected_map))
        self.assertEqual(res["control_file_template_sources"], expected_map)
        self.assertEqual(res["counts"]["control_files_with_upstream_changes"], len(expected_map))
        self.assertEqual(
            set(res["control_files_with_upstream_changes"]) & set(res["owner_data_protected_with_upstream_changes"]),
            set(),
        )
        self.assertEqual(
            sorted(set(res["control_files_with_upstream_changes"]) | set(res["owner_data_protected_with_upstream_changes"])),
            res["protected_with_upstream_changes"],
        )
        self.assertIn(".agents/Debt.md", res["skipped_protected"])
        for key in (
            "control_files_with_upstream_changes",
            "owner_data_protected_with_upstream_changes",
            "protected_with_upstream_changes",
            "protected_diffs",
        ):
            self.assertNotIn(".agents/Debt.md", res[key], key)

        # Child AGENTS.md matching authoritative template (but differing from factory root AGENTS.md) must not flag.
        tpl_agents = (src / "profiles/app-build/templates/AGENTS.md").read_bytes()
        self.assertNotEqual((src / "AGENTS.md").read_bytes(), tpl_agents)
        (child / "AGENTS.md").write_bytes(tpl_agents)
        res_match = update_carik.run_update(child, src, False, None, False)
        self.assertNotIn("AGENTS.md", res_match["control_files_with_upstream_changes"])
        self.assertNotIn("AGENTS.md", res_match["protected_with_upstream_changes"])
        self.assertNotIn("protected_diffs", res_match)

        # Removing factory root work/WORKFLOW.md still evaluates child work/WORKFLOW.md against profiles/app-build/WORKFLOW.md.
        (src / "work/WORKFLOW.md").unlink()
        res_postwalk = update_carik.run_update(child, src, False, None, False)
        self.assertIn("work/WORKFLOW.md", res_postwalk["control_files_with_upstream_changes"])
        self.assertEqual(res_postwalk["control_file_template_sources"]["work/WORKFLOW.md"], "profiles/app-build/WORKFLOW.md")

        # Strict non-fallback when profiles/app-build/templates/ exists: missing README template must not fall back to factory root README.md.
        src_spec_path = src / "work/build/carik-manifest.json"
        src_spec = json.loads(src_spec_path.read_text(encoding="utf-8"))
        maj, mino, pat = (int(x) for x in src_spec["release_version"].split("."))
        src_spec["release_version"] = f"{maj}.{mino}.{pat + 1}"
        write(src_spec_path, json.dumps(src_spec, indent=2) + "\n")
        (src / "profiles/app-build/templates/README.md").unlink()
        res_nofallback = update_carik.run_update(child, src, False, None, False)
        self.assertEqual(res_nofallback["status"], "dry-run", res_nofallback)
        self.assertNotIn("README.md", res_nofallback["control_files_with_upstream_changes"])
        self.assertNotIn("README.md", res_nofallback["protected_with_upstream_changes"])

        # Applying preserves .agents/Debt.md verbatim.
        applied = update_carik.run_update(child, src, False, None, True, plan_digest=res_nofallback["plan_digest"])
        self.assertEqual(applied["status"], "applied", applied)
        self.assertEqual((child / ".agents/Debt.md").read_text(encoding="utf-8"), debt_text)

    def test_public_classifies_control_vs_owner_data_and_optout_across_both_updaters(self) -> None:
        pub_mod, _ = self._load_public_updater_module()
        src = self._make_signed_public_release("pub-src-classify", version="1.1.1")

        for label, mod in (("factory", update_carik), ("public", pub_mod)):
            tgt = self.root / f"pub-tgt-classify-{label}"
            shutil.copytree(src, tgt)
            write(tgt / ".gitignore", "# owner custom gitignore\n")
            write(tgt / ".agents/SOUL.md", "# owner custom SOUL\n")
            write(tgt / "AGENTS.md", "# owner opted-out AGENTS\n")
            write(tgt / ".agents/skills/demo/SKILL.md", "# owner opted-out demo skill\n")
            write(tgt / "SCOPE.md", "# owner scope\n")
            write(tgt / ".agents/Debt.md", "# owner debt ledger\n")
            write(tgt / ".agents/update-protect.txt", "agents.md\n.agents/skills/demo/\n")

            preview = mod.run_update(tgt, src, False, None, False)
            self.assertEqual(preview["status"], "dry-run", (label, preview))
            self.assertNotIn("protected_diffs", preview)
            self.assertEqual(
                set(preview["control_files_with_upstream_changes"]),
                {".gitignore", ".agents/SOUL.md", "AGENTS.md"},
                (label, preview),
            )
            self.assertEqual(
                preview["control_file_template_sources"],
                {".agents/SOUL.md": ".agents/SOUL.md", ".gitignore": ".gitignore", "AGENTS.md": "AGENTS.md"},
                label,
            )
            self.assertIn(".agents/skills/demo/SKILL.md", preview["owner_data_protected_with_upstream_changes"])
            self.assertIn("SCOPE.md", preview["owner_data_protected_with_upstream_changes"])
            self.assertEqual(
                set(preview["control_files_with_upstream_changes"])
                & set(preview["owner_data_protected_with_upstream_changes"]),
                set(),
                label,
            )
            self.assertEqual(
                sorted(
                    set(preview["control_files_with_upstream_changes"])
                    | set(preview["owner_data_protected_with_upstream_changes"])
                ),
                preview["protected_with_upstream_changes"],
                label,
            )
            for key in (
                "control_files_with_upstream_changes",
                "owner_data_protected_with_upstream_changes",
                "protected_with_upstream_changes",
            ):
                self.assertNotIn(".agents/Debt.md", preview[key], (label, key))

            diff_res = mod.run_update(tgt, src, False, None, False, diff_protected=True)
            self.assertEqual(diff_res["status"], "dry-run", (label, diff_res))
            self.assertEqual(
                set(diff_res["protected_diffs"].keys()),
                {".gitignore", ".agents/SOUL.md", "AGENTS.md"},
                label,
            )
            self.assertTrue(diff_res["protected_diffs"]["AGENTS.md"]["locally_opted_out"], label)
            self.assertFalse(diff_res["protected_diffs"][".gitignore"]["locally_opted_out"], label)
            self.assertFalse(diff_res["protected_diffs"][".agents/SOUL.md"]["locally_opted_out"], label)
            self.assertNotIn(".agents/Debt.md", diff_res["protected_diffs"], label)

    def test_diff_protected_readonly_dirty_git_mutual_exclusion_symlink_and_binary(self) -> None:
        pub_mod, pub_path = self._load_public_updater_module()
        fac_path = Path(__file__).resolve().parent / "update_carik.py"
        src_v1 = self._make_signed_public_release("pub-src-v1", version="1.1.0")
        src_v2 = self._make_signed_public_release("pub-src-v2", version="1.1.1")
        write(src_v2 / "CARIK-CHARTER.md", "# Upstream Charter v2 updated\n")
        meta_v2 = json.loads((src_v2 / update_carik.META).read_text(encoding="utf-8"))
        meta_v2["release_digest"] = update_carik.public_release_digest(src_v2, meta_v2)
        write(src_v2 / update_carik.META, json.dumps(meta_v2, indent=2) + "\n")

        outside = self.root / "outside-secret.txt"
        write(outside, "OUTSIDE SECRET CONTENT\n")

        for label, mod, script_path in (("factory", update_carik, fac_path), ("public", pub_mod, pub_path)):
            tgt = self.root / f"git-diff-protected-{label}"
            shutil.copytree(src_v1, tgt)
            write(tgt / ".gitignore", "# owner gitignore v1\n")
            (tgt / ".agents/SOUL.md").write_bytes(b"\x89PNG\x00\x01\x02binary-soul")
            (tgt / "README.md").unlink()
            (tgt / "README.md").symlink_to(outside)
            write(tgt / ".agents/update-protect.txt", "README.md\n")

            subprocess.run(["git", "init", str(tgt)], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(tgt), "config", "user.email", "test@example.com"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(tgt), "config", "user.name", "Test"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(tgt), "add", "-A"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(tgt), "commit", "-m", "init"], check=True, capture_output=True)

            # Stage 1 apply leaves uncommitted Git changes (carik-release.json + CARIK-CHARTER.md).
            stage1_prev = mod.run_update(tgt, src_v2, False, None, False)
            self.assertEqual(stage1_prev["status"], "dry-run", (label, stage1_prev))
            stage1_app = mod.run_update(tgt, src_v2, False, None, True, plan_digest=stage1_prev["plan_digest"])
            self.assertEqual(stage1_app["status"], "applied", (label, stage1_app))
            (tgt / ".agents/.update.lock").unlink(missing_ok=True)
            backups_before = sorted(p.name for p in (tgt / "work/archive").glob("update-backup-*"))
            snap_before = snapshot(tgt)

            # Stage 2 --diff-protected succeeds read-only on uncommitted post-Stage-1 Git state.
            proc = subprocess.run(
                [sys.executable, "-B", str(script_path), "--target", str(tgt), "--source", str(src_v2), "--diff-protected"],
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, (label, proc.stdout, proc.stderr))
            diff_data = json.loads(proc.stdout)
            self.assertEqual(diff_data["status"], "dry-run", (label, diff_data))
            self.assertIsNotNone(diff_data["dirty_git_warning"], label)

            gi_diff = diff_data["protected_diffs"][".gitignore"]
            self.assertFalse(gi_diff["binary"], label)
            self.assertIn("--- a/.gitignore", gi_diff["diff"], label)
            self.assertIn("+++ b/.gitignore", gi_diff["diff"], label)
            self.assertEqual(gi_diff["target_sha256"], hashlib.sha256((tgt / ".gitignore").read_bytes()).hexdigest())
            self.assertEqual(gi_diff["upstream_sha256"], hashlib.sha256((src_v2 / ".gitignore").read_bytes()).hexdigest())

            soul_diff = diff_data["protected_diffs"][".agents/SOUL.md"]
            self.assertTrue(soul_diff["binary"], label)
            self.assertIsNone(soul_diff["diff"], label)

            self.assertNotIn("README.md", diff_data["control_files_with_upstream_changes"], label)
            self.assertNotIn("README.md", diff_data["protected_diffs"], label)
            self.assertEqual(outside.read_text(encoding="utf-8"), "OUTSIDE SECRET CONTENT\n")
            self.assertEqual(snapshot(tgt), snap_before, label)
            self.assertFalse((tgt / ".agents/.update.lock").exists(), label)
            self.assertEqual(sorted(p.name for p in (tgt / "work/archive").glob("update-backup-*")), backups_before, label)

            # Mutual exclusion: --diff-protected rejects --apply and --recover-rollback without lock or mutations.
            for extra_flag in ("--apply", "--recover-rollback"):
                bad = subprocess.run(
                    [
                        sys.executable,
                        "-B",
                        str(script_path),
                        "--target",
                        str(tgt),
                        "--source",
                        str(src_v2),
                        "--diff-protected",
                        extra_flag,
                    ],
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(bad.returncode, 1, (label, extra_flag, bad.stdout))
                bad_data = json.loads(bad.stdout)
                self.assertEqual(bad_data["status"], "rejected", (label, extra_flag, bad_data))
                self.assertEqual(bad_data["compatibility_reason"], "incomplete-release", (label, extra_flag, bad_data))
                self.assertFalse((tgt / ".agents/.update.lock").exists(), (label, extra_flag))
                self.assertEqual(snapshot(tgt), snap_before, (label, extra_flag))

    def test_update_carik_skill_docs_4_stage_contract_and_public_sterility(self) -> None:
        repo_root = Path(__file__).resolve().parents[4]
        scripts_dir = str(repo_root / "scripts")
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        import skill_store
        import test_assemble_carik as tac

        bad_pub_refs = (
            "work/review/",
            "allow-external",
            "VAULT_ALLOW_EXTERNAL",
            "gh api",
            "Worker Checkpoint",
            "pane-management",
            "deepseek-runner",
            "branch-scope",
            "docs/plans/",
            "sinkronkan dari pabrik",
            "verify_activation.py",
            "profiles/",
        )
        req_pub_words = (
            "Python-free",
            "read-only",
            "verified Python updater",
            "public_updater_sha256",
            "--plan-digest",
            "--recover-rollback",
        )
        for rel, is_pub in (
            (".agents/skills/update-carik/SKILL.md", False),
            ("work/build/carik-source/.agents/skills/update-carik/SKILL.md", True),
        ):
            p = repo_root / rel
            text = p.read_text(encoding="utf-8")
            lines = text.splitlines()
            self.assertEqual(lines[0], "---", rel)
            close = lines.index("---", 1)
            fm_keys = [l.split(":", 1)[0].strip() for l in lines[1:close] if ":" in l]
            self.assertEqual(fm_keys, ["name", "description"], rel)
            meta = skill_store.parse_skill_metadata(p)
            self.assertEqual(meta.name, "update-carik", rel)
            self.assertLessEqual(len(meta.description), 400, rel)
            for trig in ("Inspect", "update", "release"):
                self.assertIn(trig, meta.description, (rel, trig))
            self.assertEqual(lines[7], "## Purpose", rel)
            h2s = [l for l in lines if l.startswith("## ")]
            self.assertEqual(
                h2s,
                ["## Purpose", "## Procedure", "## Rules & Boundaries", "## Output & Verification"],
                rel,
            )
            for tok in ("--diff-protected", "control_files_with_upstream_changes", "## Goal Contract", ".agents/Debt.md", "control-merge-pre"):
                self.assertIn(tok, text, (rel, tok))
            if is_pub:
                for word in req_pub_words:
                    self.assertIn(word, text, (rel, word))
                for bad in bad_pub_refs:
                    self.assertNotIn(bad, text, (rel, bad))
                raw_skill = tac.sterility_content("carik-vault/.agents/skills/update-carik/SKILL.md", p.read_bytes())
                for tok in tac.FORBIDDEN_HOST_TOOL_BYTES:
                    self.assertNotIn(tok, raw_skill, (rel, tok))
            else:
                self.assertIn("verify_activation.py", text)
                for cf in (
                    ".gitignore",
                    "AGENTS.md",
                    "CREATIVE-LAW.md",
                    "MULAI-DARI-SINI.md",
                    "README.md",
                    "WORKFLOW.md",
                    "work/WORKFLOW.md",
                    ".agents/SOUL.md",
                ):
                    self.assertIn(cf, text, (rel, cf))

        pub_upd = repo_root / "work/build/carik-source/.agents/skills/update-carik/scripts/update_carik.py"
        pub_upd_bytes = pub_upd.read_bytes()
        raw_upd = tac.sterility_content("carik-vault/.agents/skills/update-carik/scripts/update_carik.py", pub_upd_bytes)
        for tok in tac.FORBIDDEN_HOST_TOOL_BYTES:
            self.assertNotIn(tok, raw_upd, tok)
        self.assertNotIn(b"APP_BUILD_CONTROL_TEMPLATE_MAP", pub_upd_bytes)
        self.assertNotIn(b"profiles/app-build/templates/", pub_upd_bytes)

    def test_agent_identity_protected_and_preserved_across_public_and_app_build_upgrades(self) -> None:
        sterile, _ = self._load_public_updater_module()

        self.assertIn(".agents/agent-identity.md", update_carik.DEFAULT_PROTECTED_USER_PATHS)
        self.assertIn(".agents/agent-identity.md", update_carik.APP_BUILD_PROTECTED_USER_PATHS)
        self.assertIn(".agents/agent-identity.md", sterile.DEFAULT_PROTECTED_USER_PATHS)

        for disallowed_set in (
            update_carik.SEED_IF_MISSING,
            update_carik.APP_BUILD_SEED_IF_MISSING,
            update_carik.PUBLIC_CONTROL_FILE_PATHS,
            update_carik.APP_BUILD_CONTROL_TEMPLATE_MAP,
            sterile.SEED_IF_MISSING,
            sterile.PUBLIC_CONTROL_FILE_PATHS,
        ):
            self.assertNotIn(".agents/agent-identity.md", disallowed_set)

        custom_identity = (
            "---\n"
            "type: agent-identity\n"
            "schema_version: 1\n"
            "updated: 2026-12-31\n"
            "---\n\n"
            "# Agent Identity\n\n"
            "## Agent Name\nRaka\n\n"
            "## Default Conversation Language\nIndonesian (Bahasa Indonesia)\n\n"
            "## Communication Tone & Greeting\nWarm and concise.\n"
        )

        for name, module in (("factory", update_carik), ("sterile", sterile)):
            with self.subTest(profile="public", updater=name), mock.patch.object(update_carik, "run_update", module.run_update):
                target = self.root / f"identity-pub-{name}"
                write(target / "AGENTS.md", "AGENTS v1\n")
                write(target / update_carik.META, json.dumps(dict(
                    schema_version=1,
                    profile="public",
                    upstream_skills=["alpha"],
                    upstream_owned_paths=["AGENTS.md", "scripts/", update_carik.META, ".agents/agent-identity.md"],
                )))
                write(target / ".agents/agent-identity.md", custom_identity)

                rel1 = self.make_release(f"id-{name}-1", "AGENTS v2\n", owned_extra=[".agents/agent-identity.md"], ship_extra=False)
                p1 = self.checked_update(target, rel1, False, None, False)
                self.assertEqual(p1["status"], "dry-run", p1)
                self.assertNotIn(".agents/agent-identity.md", p1["added"] + p1["updated"])
                r1 = self.checked_update(target, rel1, False, None, True)
                self.assertEqual(r1["status"], "applied", r1)

                rel2 = self.make_release(f"id-{name}-2", "AGENTS v3\n", owned_extra=[".agents/agent-identity.md"], ship_extra=False)
                write(rel2 / ".agents/agent-identity.md", "overwritten-by-upstream\n")
                meta = json.loads((rel2 / update_carik.META).read_text(encoding="utf-8"))
                write(rel2 / update_carik.META, json.dumps(dict(meta, protected_user_paths=[])))
                p2 = self.checked_update(target, rel2, False, None, False)
                self.assertEqual(p2["status"], "dry-run", p2)
                self.assertNotIn(".agents/agent-identity.md", p2["added"] + p2["updated"])
                r2 = self.checked_update(target, rel2, False, None, True)
                self.assertEqual(r2["status"], "applied", r2)
                self.assertEqual((target / ".agents/agent-identity.md").read_text(encoding="utf-8"), custom_identity)

        with self.subTest(profile="app-build"):
            src = self.make_app_build_source("factory-src-agent-identity")
            write(src / ".agents/agent-identity.md", "leaked-factory-identity\n")
            child = self.root / "app-build-identity-child"
            write(child / "profiles/app-build/profile.json", json.dumps({"name": "app-build", "pipeline": ["research"]}))
            write(child / "AGENTS.md", "# Child AGENTS\n")
            write(child / "README.md", "# Child README\n")
            write(child / "WORKFLOW.md", "# Child Workflow\n")
            write(child / "SCOPE.md", "# Child Scope\n")
            write(child / "CARIK-CHARTER.md", "CHARTER v1\n")
            write(child / "scripts/governance_store.py", "# store v1\n", 0o755)
            write(child / ".agents/agent-identity.md", custom_identity)

            dry = self.checked_update(child, src, False, None, False)
            self.assertEqual(dry["status"], "dry-run", dry)
            self.assertNotIn(".agents/agent-identity.md", dry["added"] + dry["updated"])
            applied = self.checked_update(child, src, False, None, True)
            self.assertEqual(applied["status"], "applied", applied)
            self.assertEqual((child / ".agents/agent-identity.md").read_text(encoding="utf-8"), custom_identity)


class TestDigestVerifiedRetiredSkillsCleanup(unittest.TestCase):
    """Fail-closed digest-verified retired_skills cleanup across factory and standalone public updaters."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="carik-retired-cleanup-")
        self.root = Path(self.tmp.name)
        self.repo_root = Path(__file__).resolve().parents[4]
        self.pub_updater_src = (
            self.repo_root / "work/build/carik-source/.agents/skills/update-carik/scripts/update_carik.py"
        )
        self.standalone_pub_updater = self.root / "standalone_update_carik.py"
        shutil.copy2(self.pub_updater_src, self.standalone_pub_updater)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _run_updater(self, updater: Path, target: Path, source: Path, *, apply: bool = False, plan_digest: str | None = None) -> dict:
        cmd = [sys.executable, "-B", str(updater), "--target", str(target), "--source", str(source)]
        if apply:
            cmd.extend(["--apply", "--plan-digest", str(plan_digest or "")])
        proc = subprocess.run(cmd, cwd=self.root, capture_output=True, text=True, check=False)
        return json.loads(proc.stdout)

    def _make_skill_tree(self, base: Path, slug: str, body: str) -> str:
        sdir = base / ".agents/skills" / slug
        write(sdir / "SKILL.md", body)
        return update_carik.implementation_digest(sdir)

    def _build_public_pair(
        self,
        name: str,
        *,
        goal_body_v1: str = "---\nname: goal\ndescription: v1 goal\n---\n\n# goal\n\n## Purpose\n\nv1\n",
        goal_body_v2_alt: str = "---\nname: goal\ndescription: v0.9 goal\n---\n\n# goal\n\n## Purpose\n\nv09\n",
        cgg_body: str = "---\nname: carik-guided-goal\ndescription: v1 cgg\n---\n\n# carik-guided-goal\n\n## Purpose\n\nv1\n",
        include_unbaselined: bool = False,
    ) -> tuple[Path, Path, dict[str, list[str]]]:
        child = self.root / f"{name}-child"
        rel = self.root / f"{name}-rel"
        d_cgg = self._make_skill_tree(child, "carik-guided-goal", cgg_body)
        d_goal_v1 = self._make_skill_tree(child, "goal", goal_body_v1)
        alt_dir = self.root / f"{name}-alt-goal"
        write(alt_dir / "SKILL.md", goal_body_v2_alt)
        d_goal_alt = update_carik.implementation_digest(alt_dir)
        self._make_skill_tree(child, "brave", "---\nname: brave\ndescription: brave v1\n---\n\n# brave\n")
        write(child / "AGENTS.md", "# Child AGENTS\n")
        write(child / "CARIK-CHARTER.md", "# Charter v1\n")
        write(child / "SCOPE.md", "# Owner Scope\n")
        write(child / ".agents/Memory.md", "# Memory\n")
        write(child / ".agents/Context.md", "# Context\n")
        write(child / ".agents/Lessons.md", "# Lessons\n")
        write(child / ".agents/SOUL.md", "# Soul\n")
        child_manifest = {
            "schema_version": 1,
            "global_only": [],
            "harness_owned": {
                "brave": {"category": "behavior", "generated": "universal", "live_data": [], "publish_user": False},
                "carik-guided-goal": {"category": "knowledge-work", "generated": "universal", "live_data": [], "publish_user": False},
                "goal": {"category": "behavior", "generated": "universal", "live_data": [], "publish_user": False},
            },
            "retired": [],
        }
        write(child / ".agents/skills/manifest.json", json.dumps(child_manifest, indent=2) + "\n")
        child_meta = {
            "schema_version": 1,
            "release_version": "1.2.0",
            "profile": "public",
            "built_date": "2026-12-31",
            "upstream_skills": ["brave", "carik-guided-goal", "goal"],
            "upstream_owned_paths": ["CARIK-CHARTER.md", ".agents/carik-release.json", ".agents/skills/manifest.json"],
            "protected_user_paths": list(update_carik.DEFAULT_PROTECTED_USER_PATHS),
            "seed_files": ["SCOPE.md", ".agents/Memory.md", ".agents/Context.md", ".agents/Lessons.md", ".agents/SOUL.md"],
            "retired_skills": [],
            "releases_api_url": update_carik.API + "/releases/latest",
        }
        child_meta["release_digest"] = update_carik.public_release_digest(child, child_meta)
        write(child / ".agents/carik-release.json", json.dumps(child_meta, indent=2) + "\n")

        self._make_skill_tree(rel, "brave", "---\nname: brave\ndescription: brave v2\n---\n\n# brave\n")
        self._make_skill_tree(rel, "guided-goal", "---\nname: guided-goal\ndescription: gg v2\n---\n\n# guided-goal\n")
        write(rel / "CARIK-CHARTER.md", "# Charter v2\n")
        write(rel / "SCOPE.md", "# Seed Scope\n")
        write(rel / ".agents/Memory.md", "# Seed Memory\n")
        write(rel / ".agents/Context.md", "# Seed Context\n")
        write(rel / ".agents/Lessons.md", "# Seed Lessons\n")
        write(rel / ".agents/SOUL.md", "# Seed Soul\n")
        retired_list = ["carik-guided-goal", "goal"] + (["anti-translationese"] if include_unbaselined else [])
        retired_digests = {
            "carik-guided-goal": [d_cgg],
            "goal": sorted({d_goal_v1, d_goal_alt}),
        }
        rel_manifest = {
            "schema_version": 1,
            "global_only": [],
            "harness_owned": {
                "brave": {"category": "behavior", "generated": "universal", "live_data": [], "publish_user": False},
                "guided-goal": {"category": "knowledge-work", "generated": "universal", "live_data": [], "publish_user": False},
            },
            "retired": retired_list,
            "retired_digests": retired_digests,
        }
        write(rel / ".agents/skills/manifest.json", json.dumps(rel_manifest, indent=2) + "\n")
        rel_meta = {
            "schema_version": 1,
            "release_version": "1.3.0",
            "profile": "public",
            "built_date": "2026-12-31",
            "upstream_skills": ["brave", "guided-goal"],
            "upstream_owned_paths": ["CARIK-CHARTER.md", ".agents/carik-release.json", ".agents/skills/manifest.json"],
            "protected_user_paths": list(update_carik.DEFAULT_PROTECTED_USER_PATHS),
            "seed_files": ["SCOPE.md", ".agents/Memory.md", ".agents/Context.md", ".agents/Lessons.md", ".agents/SOUL.md"],
            "retired_skills": sorted(retired_list),
            "retired_skill_digests": retired_digests,
            "releases_api_url": update_carik.API + "/releases/latest",
        }
        rel_meta["release_digest"] = update_carik.public_release_digest(rel, rel_meta)
        write(rel / ".agents/carik-release.json", json.dumps(rel_meta, indent=2) + "\n")
        return child, rel, retired_digests

    def test_public_and_factory_happy_path_and_idempotent_second_run(self) -> None:
        factory_updater = self.repo_root / ".agents/skills/update-carik/scripts/update_carik.py"
        for label, updater in (("standalone-public", self.standalone_pub_updater), ("factory", factory_updater)):
            with self.subTest(updater=label):
                child, rel, _ = self._build_public_pair(f"happy-{label}")
                prev = self._run_updater(updater, child, rel)
                self.assertEqual(prev["status"], "dry-run", prev)
                self.assertEqual(
                    prev["retired_to_backup"],
                    [".agents/skills/carik-guided-goal", ".agents/skills/goal"],
                )
                self.assertEqual(prev["preserved_user_skills"], [])

                app = self._run_updater(updater, child, rel, apply=True, plan_digest=prev["plan_digest"])
                self.assertEqual(app["status"], "applied", app)
                self.assertEqual(
                    app["retired_to_backup"],
                    [".agents/skills/carik-guided-goal", ".agents/skills/goal"],
                )
                self.assertFalse((child / ".agents/skills/carik-guided-goal").exists())
                self.assertFalse((child / ".agents/skills/goal").exists())
                self.assertTrue((child / ".agents/skills/guided-goal/SKILL.md").is_file())
                bdir = child / app["backup_dir"]
                self.assertTrue((bdir / ".agents/skills/carik-guided-goal/SKILL.md").is_file())
                self.assertTrue((bdir / ".agents/skills/goal/SKILL.md").is_file())
                merged_m = json.loads((child / ".agents/skills/manifest.json").read_text(encoding="utf-8"))
                self.assertNotIn("carik-guided-goal", merged_m["harness_owned"])
                self.assertNotIn("goal", merged_m["harness_owned"])
                self.assertIn("guided-goal", merged_m["harness_owned"])
                self.assertIn("carik-guided-goal", merged_m["retired"])
                self.assertIn("goal", merged_m["retired"])

                rep = self._run_updater(updater, child, rel)
                self.assertEqual(rep["status"], "dry-run", rep)
                self.assertEqual(rep["compatibility_status"], "idempotent-repair", rep)
                self.assertEqual(rep["retired_to_backup"], [])
                self.assertEqual(rep["added"], [])
                self.assertEqual(rep["updated"], [])

    def test_rollback_restores_retired_skills_byte_for_byte(self) -> None:
        factory_updater = self.repo_root / ".agents/skills/update-carik/scripts/update_carik.py"
        for label, updater in (("standalone-public", self.standalone_pub_updater), ("factory", factory_updater)):
            with self.subTest(updater=label):
                child, rel, _ = self._build_public_pair(f"rollback-{label}")
                orig_cgg = (child / ".agents/skills/carik-guided-goal/SKILL.md").read_bytes()
                orig_goal = (child / ".agents/skills/goal/SKILL.md").read_bytes()
                prev = self._run_updater(updater, child, rel)
                self.assertEqual(prev["status"], "dry-run", prev)
                app = self._run_updater(updater, child, rel, apply=True, plan_digest=prev["plan_digest"])
                self.assertEqual(app["status"], "applied", app)

                # Simulate mid-commit crash after retiring skills & adding guided-goal, before final metadata commit
                backup_dir = child / app["backup_dir"]
                shutil.copy2(backup_dir / update_carik.META, child / update_carik.META)
                shutil.copy2(backup_dir / "inventory.json", child / update_carik.JOURNAL)
                rec = subprocess.run(
                    [sys.executable, "-B", str(updater), "--target", str(child), "--recover-rollback"],
                    cwd=self.root,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                rec_out = json.loads(rec.stdout)
                self.assertEqual(rec_out["status"], "rolled_back", rec_out)
                self.assertEqual((child / ".agents/skills/carik-guided-goal/SKILL.md").read_bytes(), orig_cgg)
                self.assertEqual((child / ".agents/skills/goal/SKILL.md").read_bytes(), orig_goal)
                self.assertFalse((child / ".agents/skills/guided-goal").exists())

    def test_fail_closed_negative_cases_make_zero_target_mutations(self) -> None:
        factory_updater = self.repo_root / ".agents/skills/update-carik/scripts/update_carik.py"
        cases = (
            "owner-modified",
            "crlf-drift",
            "extra-file",
            "empty-subdir",
            "hardlink",
            "top-symlink",
            "nested-symlink",
            "protected-skill",
            "protected-manifest",
            "unbaselined-retired",
            "dirty-git",
            "plan-drift",
            "malformed-digests",
            "tampered-digests",
        )
        for label, updater in (("standalone-public", self.standalone_pub_updater), ("factory", factory_updater)):
            for case in cases:
                with self.subTest(updater=label, case=case):
                    child, rel, _ = self._build_public_pair(
                        f"neg-{label}-{case}",
                        include_unbaselined=(case == "unbaselined-retired"),
                    )
                    if case == "owner-modified":
                        write(child / ".agents/skills/goal/SKILL.md", "owner edited goal\n")
                    elif case == "crlf-drift":
                        p = child / ".agents/skills/goal/SKILL.md"
                        p.write_bytes(p.read_bytes().replace(b"\n", b"\r\n"))
                    elif case == "extra-file":
                        write(child / ".agents/skills/goal/notes.txt", "owner note\n")
                    elif case == "empty-subdir":
                        (child / ".agents/skills/goal/empty-sub").mkdir(parents=True)
                    elif case == "hardlink":
                        os.link(child / ".agents/skills/goal/SKILL.md", self.root / f"hardlink-{label}-{case}.md")
                    elif case == "top-symlink":
                        shutil.rmtree(child / ".agents/skills/goal")
                        ext = self.root / f"ext-goal-{label}-{case}"
                        write(ext / "SKILL.md", "external\n")
                        (child / ".agents/skills/goal").symlink_to(ext, target_is_directory=True)
                    elif case == "nested-symlink":
                        (child / ".agents/skills/goal/link.md").symlink_to(child / "AGENTS.md")
                    elif case == "protected-skill":
                        write(child / ".agents/update-protect.txt", ".agents/skills/goal/\n")
                    elif case == "protected-manifest":
                        write(child / ".agents/update-protect.txt", ".agents/skills/manifest.json\n")
                    elif case == "unbaselined-retired":
                        self._make_skill_tree(child, "anti-translationese", "---\nname: anti-translationese\ndescription: old\n---\n")
                    elif case == "dirty-git":
                        subprocess.run(["git", "init", "-q"], cwd=child, check=True)
                        subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=child, check=True)
                        subprocess.run(["git", "config", "user.name", "Test"], cwd=child, check=True)
                        subprocess.run(["git", "add", "."], cwd=child, check=True)
                        subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=child, check=True)
                        (child / ".agents/skills/goal/SKILL.md").chmod(0o755)
                    elif case == "malformed-digests":
                        mp = rel / ".agents/carik-release.json"
                        mdata = json.loads(mp.read_text(encoding="utf-8"))
                        mdata["retired_skill_digests"] = {"goal": ["not-a-sha256"]}
                        mdata["release_digest"] = update_carik.public_release_digest(rel, mdata)
                        write(mp, json.dumps(mdata, indent=2) + "\n")
                    elif case == "tampered-digests":
                        mp = rel / ".agents/carik-release.json"
                        mdata = json.loads(mp.read_text(encoding="utf-8"))
                        mdata["retired_skill_digests"]["goal"] = ["0" * 64]
                        write(mp, json.dumps(mdata, indent=2) + "\n")

                    if case == "plan-drift":
                        prev = self._run_updater(updater, child, rel)
                        self.assertEqual(prev["status"], "dry-run", prev)
                        write(child / ".agents/skills/goal/SKILL.md", "mid-flight edit\n")
                        before = snapshot(child)
                        res = self._run_updater(updater, child, rel, apply=True, plan_digest=prev["plan_digest"])
                        self.assertEqual(res["status"], "rejected", res)
                        self.assertEqual(snapshot(child), before)
                    elif case == "dirty-git":
                        before = snapshot(child)
                        prev = self._run_updater(updater, child, rel)
                        self.assertEqual(prev["status"], "rejected", prev)
                        self.assertEqual(prev.get("reason"), "dirty-affected-path", prev)
                        self.assertEqual(snapshot(child), before)
                    else:
                        before = snapshot(child)
                        res = self._run_updater(updater, child, rel)
                        self.assertEqual(res["status"], "rejected", (label, case, res))
                        if case in ("top-symlink", "nested-symlink"):
                            self.assertIn("symlink", res.get("reason", "").lower(), res)
                        elif case == "malformed-digests":
                            self.assertEqual(res.get("reason"), "incomplete-release", res)
                        elif case == "tampered-digests":
                            self.assertEqual(res.get("reason"), "checksum-mismatch", res)
                        else:
                            self.assertIn("retirement-conflict", res.get("reason", ""), (label, case, res))
                        self.assertEqual(snapshot(child), before)


if __name__ == "__main__":
    unittest.main()
