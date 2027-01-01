"""Exercise the released CLI and replay contract with both packaged standalone copies."""
import hashlib
import io
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import assemble_carik
import release_preflight as release

ROOT = Path(__file__).resolve().parents[1]
UPDATER = '.agents/skills/update-carik/scripts/update_carik.py'
META = '.agents/carik-release.json'
SPEC = 'work/build/carik-manifest.json'
BUILD = 'work/build/'


def load(path):
    spec = importlib.util.spec_from_file_location('tested_update',path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def read(path):
    return json.loads(path.read_bytes())


def save(path, value):
    path.write_text(json.dumps(value,indent=2)+'\n')


def run(root,*args):
    return subprocess.run(args,cwd=root,check=True,capture_output=True)


class Contract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = Path(os.environ['FIXTURES'])/'release'
        cls.base.mkdir()
        cls.repo = Path(os.environ['EXPORTS'])/'candidate'
        release.clean_export(ROOT,cls.repo)
        for rel in (SPEC,'scripts/spawn_vault.py','scripts/assemble_carik.py','scripts/sync-skills.py',
                    'scripts/ontology_check.py','scripts/release_preflight.py','scripts/run_lane_a.py',
                    'work/build/carik-source/.gitignore','profiles/app-build/templates/.gitignore',
                    'work/build/carik-source/.agents/ontology/README.md',
                    UPDATER,BUILD+'carik-source/'+UPDATER,
                    '.agents/skills/update-carik/SKILL.md',BUILD+'carik-source/.agents/skills/update-carik/SKILL.md'):
            if (ROOT/rel).is_file():
                (cls.repo/rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT/rel,cls.repo/rel)
        if (ROOT/'.agents/ontology/README.md').is_file():
            (cls.repo/'.agents/ontology').mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT/'.agents/ontology/README.md',cls.repo/'.agents/ontology/README.md')
        if (ROOT/'.agents/ontology/system').is_dir():
            shutil.copytree(ROOT/'.agents/ontology/system',cls.repo/'.agents/ontology/system',dirs_exist_ok=True)
        for rel in ('README.md', 'MULAI-DARI-SINI.md', 'AGENTS.md', 'docs/01-CARA-KERJA-DAN-DIAGNOSIS.md',
                    'docs/02-PANDUAN-HARNESS-POPULER.md', 'docs/03-KATALOG-SKILL-VAULT.md',
                    '.agents/hooks.json', '.claude/settings.json', '.codex/hooks.json'):
            path = Path(BUILD) / 'carik-source' / rel
            shutil.copyfile(ROOT / path, cls.repo / path)
        for rel in ('SKILL.md', 'references/chatgpt-desktop.md', 'references/claude-desktop-cowork.md'):
            path = Path('.agents/skills/harness-aware') / rel
            shutil.copyfile(ROOT / path, cls.repo / path)
        run(cls.repo,sys.executable,'-B','scripts/assemble_carik.py')
        run(cls.repo,sys.executable,'-B','scripts/sync-skills.py','--build-claude-plugin',BUILD+release.PLUGIN,'--skill-set','public')
        cls.mods = [load(ROOT/UPDATER)]
        for name,prefix in [(release.VAULT,'carik-vault/.agents/'),(release.PLUGIN,'')]:
            with zipfile.ZipFile(cls.repo/BUILD/name) as archive:
                dest = cls.base/(name+'.py')
                dest.write_bytes(archive.read(prefix+'skills/update-carik/scripts/update_carik.py'))
                assert dest.read_bytes()==(ROOT/BUILD/'carik-source'/UPDATER).read_bytes()
                cls.mods.append(load(dest))
                skill = archive.read(prefix+'skills/update-carik/SKILL.md').decode()
                for word in ('Python-free','read-only','verified Python updater','public_updater_sha256','--plan-digest','--recover-rollback'):
                    assert word in skill
        major, minor, _ = map(int, read(cls.repo/SPEC)['release_version'].split('.'))
        cls.next_minor = f'{major}.{minor + 1}.0'
        cls.next_major = f'{major + 1}.0.0'
        cls.public = cls.repo/BUILD/'carik'
        cls.child = cls.base/'app'
        run(cls.repo,sys.executable,'-B','scripts/spawn_vault.py','--target',str(cls.child),'--allow-external','--profile','app-build')

    def test_proposal2_migration(self):
        old = run(ROOT, 'git', 'show', '8c91d75:' + BUILD + release.VAULT).stdout
        self.assertEqual(hashlib.sha256(old).hexdigest(), '117a5becc7c883b0f3f932d8fb4ac9ed734df485af98d824b8ef78b6eddd1d69')
        incoming = read(self.public / META)
        self.assertEqual(incoming['release_version'], '1.4.1')
        hooks = ('.agents/hooks.json', '.claude/settings.json', '.codex/hooks.json')
        fit = (self.public / '.agents/skills/harness-aware/SKILL.md').read_text()
        self.assertIn('Legacy or customized commands are present', fit)
        self.assertIn('never rewrite or duplicate', fit)
        runtimes = [sys.executable]
        if os.environ.get('P2_PY39'):
            runtimes.append(os.environ['P2_PY39'])
            self.assertEqual(run(ROOT, runtimes[-1], '-V').stdout.strip(), b'Python 3.9.6')
        for py in runtimes:
            for mod in self.mods:
                for protected in (False, True):
                    with self.subTest(py=py, updater=mod.__file__, protected=protected), tempfile.TemporaryDirectory(dir=self.base) as tmp:
                        with zipfile.ZipFile(io.BytesIO(old)) as archive:
                            archive.extractall(tmp)
                        child = Path(tmp) / 'carik-vault'
                        note = child / 'work/inbox/keep.md'
                        note.write_text('participant')
                        if protected:
                            (child / '.agents/update-protect.txt').write_text(hooks[0] + '\n')
                        before = {p: (child / p).read_bytes() for p in (*hooks, META)}
                        args = [py, '-B', mod.__file__, '--target', str(child), '--source', str(self.repo / BUILD / release.VAULT)]
                        preview = json.loads(run(ROOT, *args).stdout)
                        self.assertEqual((preview['status'], preview['prior_version'], preview['incoming_version']), ('dry-run', '1.3.1', '1.4.1'))
                        self.assertEqual(preview['release_digest'], incoming['release_digest'])
                        eligible = hooks[1:] if protected else hooks
                        self.assertEqual(hooks[0] in preview['protected_skips'], protected)
                        self.assertTrue(set(eligible) <= {a['path'] for a in preview['planned_actions']})
                        stale = subprocess.run(args + ['--apply', '--plan-digest', '0'*64], capture_output=True)
                        self.assertEqual(json.loads(stale.stdout)['reason'], 'plan-drift-rejected')
                        self.assertEqual(before, {p: (child / p).read_bytes() for p in before})
                        digest = json.loads(run(ROOT, *args).stdout)['plan_digest']
                        self.assertEqual(digest, preview['plan_digest'])
                        result = json.loads(run(ROOT, *args, '--apply', '--plan-digest', digest).stdout)
                        self.assertEqual((result['status'], result['post_version']), ('applied', '1.4.1'))
                        backup = child / result['backup_dir']
                        for p in ('added.txt', 'replaced.json'):
                            self.assertTrue((backup / p).is_file())
                        for p in eligible:
                            self.assertEqual((backup / p).read_bytes(), before[p])
                            self.assertEqual((child / p).read_bytes(), (self.public / p).read_bytes())
                        self.assertEqual(note.read_text(), 'participant')
                        if protected:
                            self.assertEqual((child / hooks[0]).read_bytes(), before[hooks[0]])
                        repeat = json.loads(run(ROOT, *args).stdout)
                        self.assertFalse(set(hooks) & {a['path'] for a in repeat['planned_actions']})
                        if not protected and mod is self.mods[1]:
                            subprocess.run([py, '-B', '.agents/hooks/test_public_pretool.py', '-k', 'proposal2_live'],
                                           cwd=ROOT, env=dict(os.environ, P2_CHILD=str(child)), check=True)

    def test_new_skills_upgrade(self):
        old = run(ROOT, 'git', 'show', '379b63d:' + BUILD + release.VAULT).stdout
        self.assertEqual(hashlib.sha256(old).hexdigest(), '137302bfc8206c10cd5dc567e63c27587ecd5a0308a3ad4b7620754b263e59e4')
        prior = self.base / 'prior-source'
        release.clean_export(ROOT, prior, '379b63d')
        app = self.base / 'prior-app'
        run(prior, sys.executable, '-B', 'scripts/spawn_vault.py', '--profile', 'app-build',
            '--target', str(app), '--allow-external')
        for mod in self.mods:
            self.assertEqual(Path(mod.__file__).read_bytes(),
                             ((ROOT if mod.FACTORY else ROOT / BUILD / 'carik-source') / UPDATER).read_bytes())
            for profile in ('public', 'app-build'):
                cases = ('clean', 'protected', 'collision', 'rollback', 'owner-edit')
                if profile == 'app-build' and not mod.FACTORY:
                    cases = ('unsupported',)
                for case in cases:
                    with self.subTest(updater=mod.__file__, profile=profile, case=case), tempfile.TemporaryDirectory(dir=self.base) as tmp:
                        if profile == 'public':
                            with zipfile.ZipFile(io.BytesIO(old)) as archive:
                                archive.extractall(tmp)
                            child = Path(tmp) / 'carik-vault'
                            source, reference = self.repo / BUILD / release.VAULT, self.public
                        else:
                            child = shutil.copytree(app, Path(tmp) / 'child')
                            source, reference = self.repo, self.child
                        self.check_upgrade(mod, child, source, reference, case)

    def check_upgrade(self, mod, child, source, reference, case):
        prior, incoming = read(child / META), read(reference / META)
        public = prior['profile'] == 'public'
        self.assertEqual((prior['release_version'], len(prior['upstream_skills'])), ('1.3.2', 40 if public else 107))
        additions = {f'.agents/skills/{slug}/SKILL.md' for slug in ('discuss', 'create-presentation', 'task-dashboard')}
        protected = '.agents/ontology/system/skills/catalog.yaml'
        owners = ['notes/keep.md', '.agents/sessions/test-scratchpad.md', '.agents/sessions/test-task-dashboard.html',
                  'work/drafts/test-presentation.html', 'AGENTS.md']
        for rel in owners:
            path = child / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open('a') as file:
                file.write('Owner note\n')
        rules = ['AGENTS.md'] if public else []
        if case == 'protected':
            rules.append(protected)
            owners.append(protected)
        if rules:
            (child / '.agents/update-protect.txt').write_text('\n'.join(rules) + '\n')
            owners.append('.agents/update-protect.txt')
        if case == 'collision':
            local = child / '.agents/skills/discuss'
            local.mkdir()
            (local / 'sentinel').write_text('local')

        def snapshot():
            return {p.relative_to(child).as_posix(): (p.stat().st_mode, p.read_bytes())
                    for p in child.rglob('*') if p.is_file() and p.name != '.update.lock'
                    and not p.relative_to(child).as_posix().startswith('work/archive/update-backup-')}

        def cli(*extra, rc=0):
            args = [sys.executable, '-B', mod.__file__, '--target', str(child)]
            if '--recover-rollback' not in extra:
                args.extend(['--source', str(source)])
            proc = subprocess.run([*args, *extra], capture_output=True)
            result = json.loads(proc.stdout)
            self.assertEqual(proc.returncode, rc, result.get('reason'))
            return result

        before = snapshot()
        if case in ('unsupported', 'collision'):
            result = cli(rc=1)
            self.assertEqual(result['status'], 'rejected')
            self.assertIn('profile-mismatch' if case == 'unsupported' else '.agents/skills/discuss/', result['reason'])
            self.assertEqual(snapshot(), before)
            self.assertFalse(list(child.glob('work/archive/update-backup-*')))
            return
        preview = cli('--diff-protected')
        self.assertIn('AGENTS.md', preview['protected_diffs'])
        self.assertEqual((preview['status'], preview['prior_version'], preview['incoming_version']), ('dry-run', '1.3.2', '1.4.1'))
        self.assertEqual(preview['release_digest'], incoming['release_digest'])
        self.assertTrue(additions <= set(preview['added']))
        self.assertEqual(protected in preview['protected_skips'], case == 'protected')
        self.assertEqual(snapshot(), before)
        self.assertEqual(cli('--apply', '--plan-digest', '0'*64, rc=1)['reason'], 'plan-drift-rejected')
        self.assertFalse(list(child.glob('work/archive/update-backup-*')))
        self.assertEqual(snapshot(), before)
        digest = cli()['plan_digest']
        self.assertEqual(digest, preview['plan_digest'])
        if case in ('rollback', 'owner-edit'):
            class Crash(BaseException): pass
            atomic = mod.atomic

            def interrupt(path, data, mode=0o600):
                if path == child / META:
                    raise Crash()
                atomic(path, data, mode)

            with patch.object(mod, 'atomic', interrupt), self.assertRaises(Crash):
                mod.run_update(child, source, False, None, True, plan_digest=digest)
            self.assertTrue((child / mod.JOURNAL).is_file())
            self.assertEqual(cli(rc=1)['reason'], 'interrupted-update-detected')
            if case == 'owner-edit':
                edited = child / '.agents/skills/discuss/SKILL.md'
                edited.write_text('Owner edit')
                self.assertEqual(cli('--recover-rollback', rc=1)['reason'], 'recovery-conflict-owner-edit')
                self.assertTrue((child / mod.JOURNAL).is_file())
                self.assertEqual(edited.read_text(), 'Owner edit')
            else:
                self.assertEqual(cli('--recover-rollback')['status'], 'rolled_back')
                self.assertFalse((child / mod.JOURNAL).exists())
                self.assertEqual(snapshot(), before)
            return
        result = cli('--apply', '--plan-digest', digest)
        self.assertEqual((result['status'], result['post_version']), ('applied', '1.4.1'))
        backup = child / result['backup_dir']
        self.assertTrue(additions <= set((backup / 'added.txt').read_text().splitlines()))
        self.assertEqual((backup / META).read_bytes(), before[META][1])
        self.assertTrue(read(backup / 'replaced.json'))
        after = snapshot()
        for rel in owners:
            self.assertEqual(after[rel], before[rel], rel)
        for rel in additions:
            self.assertEqual(after[rel][1], (reference / rel).read_bytes())
        installed = read(child / META)
        self.assertEqual(installed['release_digest'], incoming['release_digest'])
        self.assertEqual(installed['upstream_skills'], incoming['upstream_skills'])
        self.assertEqual(len(installed['upstream_skills']), 43 if public else 110)
        self.assertEqual(sorted(p.parent.name for p in (child / '.agents/skills').glob('*/SKILL.md')), installed['upstream_skills'])
        if case == 'clean':
            for path in (reference / '.agents/ontology/system').rglob('*.yaml'):
                self.assertEqual((child / path.relative_to(reference)).read_bytes(), path.read_bytes())
        repeat = cli()
        self.assertFalse(repeat['added'] or repeat['updated'])
        self.assertIn('AGENTS.md', repeat['control_files_with_upstream_changes'])
        self.assertEqual(protected in repeat['protected_skips'], case == 'protected')

    def fixture(self,module,app=False):
        tmp = tempfile.TemporaryDirectory(dir=self.base)
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        self.mod = module
        self.target = shutil.copytree(self.child if app else self.public,folder/'target')
        self.source = self.repo if app else shutil.copytree(self.public,folder/'source')
        self.meta = self.target/META
        self.journal = self.target/module.JOURNAL
        self.tool = self.target/'scripts/sync-skills.py'

    def invoke(self,digest=None,*,apply=False,recover=False,github=False,profile=None):
        return self.mod.run_update(self.target,None if github or recover else self.source,github,None,
                                   apply or digest is not None,profile,digest,recover)

    def preview(self):
        result=self.invoke()
        self.assertEqual(result['status'],'dry-run',result.get('reason'))
        self.assertEqual(result['source_trust'],'local-owner-selected')
        return result['plan_digest']

    def reject(self,reason,**kwargs):
        before=self.meta.read_bytes() if self.meta.exists() else None
        backups=list(self.target.glob('work/archive/update-backup-*'))
        result=self.invoke(**kwargs)
        self.assertEqual((result['status'],result['compatibility_reason']),('rejected',reason),result.get('reason'))
        self.assertEqual(before,self.meta.read_bytes() if self.meta.exists() else None)
        self.assertEqual(backups,list(self.target.glob('work/archive/update-backup-*')))

    def stamp(self,version):
        src=self.source/META
        data=dict(read(src),release_version=version)
        data['release_digest']=assemble_carik.public_release_digest(self.source,data)
        save(src,data)

    def test_matrix(self):
        for mod in self.mods:
            self.fixture(mod)
            old=read(self.meta)
            for prior,incoming,expected in [('0.9.0','0.10.0','upgrade'),('0.9.0','1.0.0','upgrade'),
                    ('1.9.0','1.10.0','upgrade'),('2.0.0','2.1.0','upgrade'),('1.0.0','2.0.0','cross-major-rejected'),
                    ('0.9.0','2.0.0','cross-major-rejected'),('0.10.0','0.9.0','downgrade-rejected'),
                    (None,'0.9.0','legacy-adoption'),(None,'1.0.0','legacy-adoption'),(None,'2.0.0','cross-major-rejected')]:
                self.stamp(incoming)
                installed=dict(old,release_version=prior)
                if not prior:
                    del installed['release_version'],installed['release_digest']
                    installed['release_zip_url']='legacy'
                save(self.meta,installed)
                if expected.endswith('rejected'):
                    for apply in (False,True): self.reject(expected,apply=apply)
                else:
                    preview=self.invoke()
                    self.assertEqual(preview['compatibility_status'],expected,preview.get('reason'))
                    self.reject('plan-digest-required',apply=True)
                    result=self.invoke(preview['plan_digest'])
                    self.assertEqual((result['status'],result['post_version']),('applied',incoming),result.get('reason'))
                    self.assertNotIn('release_zip_url',read(self.meta))
                    self.assertEqual(self.invoke()['compatibility_status'],'idempotent-repair')
                    save(self.meta,dict(read(self.meta),release_digest='a'*64))
                    self.reject('same-version-conflict')

    def test_cli_baselines(self):
        spec=self.repo/SPEC
        original=spec.read_bytes()
        self.addCleanup(spec.write_bytes,original)
        for mod in self.mods:
            app=mod.FACTORY
            self.fixture(mod,app)
            for before,after in [('0.10.0','0.9.0'),('0.9.0','0.10.0')]:
                save(self.meta,dict(read(self.meta),release_version=before))
                if app:
                    save(spec,dict(read(spec),release_version=after))
                else:
                    self.stamp(after)
                for apply in (False,True):
                    args=[sys.executable,'-I','-B',mod.__file__,'--target',str(self.target),'--source',str(self.source)]
                    proc=subprocess.run(args+(['--apply'] if apply else []),capture_output=True)
                    self.assertEqual(proc.returncode,int(apply or after=='0.9.0'),proc.stderr)
                    self.assertEqual(json.loads(proc.stdout)['compatibility_reason'], 'downgrade-rejected' if after=='0.9.0' else 'plan-digest-required' if apply else 'ok')
                    self.assertEqual(read(self.meta)['release_version'],before)
                    self.assertFalse(list(self.target.glob('work/archive/update-backup-*')))
            spec.write_bytes(original)

    def test_app_build_graduation_and_digest_parity(self):
        self.fixture(self.mods[0], True)
        spec = self.repo/SPEC
        original = spec.read_bytes()
        self.addCleanup(spec.write_bytes,original)
        installed = read(self.meta)
        for prior, upgrades in [('0.9.0', ('0.10.0', '1.0.0')), (installed['release_version'], (self.next_minor,))]:
            save(self.meta, dict(installed, release_version=prior))
            for incoming in upgrades:
                save(spec, dict(read(spec), release_version=incoming))
                self.assertEqual(self.invoke()['compatibility_status'], 'upgrade')
                result = self.invoke(self.preview())
                self.assertEqual(result['status'], 'applied', result.get('reason'))
                self.assertEqual(result['post_version'], incoming)
                child = self.target.parent / incoming
                run(self.repo, sys.executable, '-B', 'scripts/spawn_vault.py', '--target', str(child), '--allow-external', '--profile', 'app-build')
                self.assertEqual(read(self.meta)['release_digest'], read(child / META)['release_digest'])
        save(spec, dict(read(spec), release_version=self.next_major))
        self.reject('cross-major-rejected')

    def test_validation_and_profiles(self):
        for mod in self.mods:
            self.fixture(mod)
            old=read(self.meta)
            for key,value in [('schema_version',True),('schema_version',1.0),('release_version',None),
                              ('release_version','０.９.０'),('release_version','0.09.0'),('release_digest','g'*64),('release_digest',None)]:
                save(self.meta,dict(old,**{key:value}))
                self.reject('schema-unsupported' if key=='schema_version' else 'malformed-installed-metadata')
            old.pop('release_digest');save(self.meta,old);self.reject('malformed-installed-metadata')
            self.meta.unlink();self.reject('metadata-missing')
            save(self.meta,read(self.source/META))
            incoming=read(self.meta)
            for key,value,reason in [('schema_version',True,'schema-unsupported'),('profile','app-build','profile-mismatch'),
                    ('release_digest','a'*64,'checksum-mismatch'),('release_version','0.9.0-rc','version-malformed')]:
                save(self.source/META,dict(incoming,**{key:value}));self.reject(reason)
            incoming.pop('release_version');save(self.source/META,incoming);self.reject('version-malformed')
            self.fixture(mod,True)
            data=dict(read(self.meta),profile='public');save(self.meta,data)
            self.reject('profile-mismatch',profile='app-build')
            del data['release_version'],data['release_digest'];save(self.meta,data)
            self.reject('profile-mismatch')
            if mod.FACTORY:
                result=self.invoke(profile='app-build')
                self.assertEqual(result['compatibility_status'],'legacy-adoption',result.get('reason'))
                self.assertEqual(self.invoke(result['plan_digest'],profile='app-build')['status'],'applied')
            else:
                self.reject('profile-mismatch',profile='app-build')

    def test_mode_only_repair_and_source_normalization(self):
        for mod in self.mods:
            with self.subTest(updater=mod.__file__):
                self.fixture(mod)
                modes = {'scripts/sync-skills.py': 0o755, '.agents/skills/update-carik/SKILL.md': 0o644}
                for rel, mode in modes.items():
                    self.assertEqual((self.source / rel).read_bytes(), (self.target / rel).read_bytes())
                    (self.target / rel).chmod(0o644 if mode == 0o755 else 0o755)
                preview = self.invoke()
                self.assertEqual(preview['compatibility_status'], 'idempotent-repair')
                actions = {a['path']: a for a in preview['planned_actions']}
                for rel, mode in modes.items():
                    self.assertIn(rel, preview['updated'])
                    self.assertEqual(actions[rel]['post_state']['mode'], mode)
                    self.assertEqual(actions[rel]['pre_state']['sha256'], actions[rel]['post_state']['sha256'])
                    (self.source / rel).chmod(0o600 if mode == 0o755 else 0o777)
                result = self.invoke(preview['plan_digest'])
                self.assertEqual(result['status'], 'applied', result.get('reason'))
                for rel, mode in modes.items():
                    self.assertEqual((self.target / rel).stat().st_mode & 0o777, mode)
                    self.assertEqual((self.target / rel).read_bytes(), (self.source / rel).read_bytes())
                self.assertFalse(self.invoke()['updated'])

    def test_lock_and_drift(self):
        for mod in self.mods:
            self.fixture(mod)
            self.tool.write_bytes(b'old')
            digest=self.preview()
            with mod.locked(self.target): self.reject('concurrent-apply-locked',digest=digest)
            original=self.target
            self.target=shutil.copytree(original,original.parent/'other')
            self.reject('plan-drift-rejected',digest=digest);self.target=original
            self.tool.chmod(0o600);self.reject('plan-drift-rejected',digest=digest)
            digest=self.preview();self.tool.rename(self.tool.with_suffix('.old'));self.reject('plan-drift-rejected',digest=digest)
            digest=self.preview();self.stamp(self.next_minor);self.reject('plan-drift-rejected',digest=digest)
            digest=self.preview()
            lock=mod.locked
            def changed(root):
                (root/'.agents/update-protect.txt').write_text(META)
                return lock(root)
            with patch.object(mod,'locked',changed):self.reject('metadata-protected',digest=digest)
            self.reject('metadata-protected')

    def test_failures_and_recovery(self):
        class Crash(BaseException): pass
        for mod in self.mods:
            for point in ('payload','metadata','failed','applying','before-marker','committed','owner','retry','identical'):
                with self.subTest(module=mod.__file__,point=point):
                    self.fixture(mod)
                    if point=='identical':
                        self.invoke(self.preview())
                    else:
                        self.stamp(self.next_minor)
                    self.tool.write_bytes(b'prior')
                    digest=self.preview()
                    atomic=mod.atomic
                    def fault(path,data,mode=0o600):
                        if path==self.meta:
                            if point in ('metadata','failed'):raise OSError('disk')
                            if point in ('applying','owner','retry'):raise Crash()
                        if path==self.tool and (point=='payload' and data!=b'prior' or point=='failed' and data==b'prior'):
                            raise OSError('write')
                        atomic(path,data,mode)
                        if path==self.meta and point=='before-marker':raise Crash()
                        if path==self.journal and read(path)['stage']=='committed' and point in ('committed','identical'):raise Crash()
                    with patch.object(mod,'atomic',fault):
                        if point in ('metadata','payload','failed'):
                            result=self.invoke(digest)
                            self.assertEqual(result['status'],'rollback_failed' if point=='failed' else 'rolled_back',result.get('reason'))
                            if point!='failed':
                                self.assertFalse(self.journal.exists());self.assertEqual(self.tool.read_bytes(),b'prior');continue
                        else:
                            with self.assertRaises(Crash):self.invoke(digest)
                    record=read(self.journal)
                    for name in ('added.txt','replaced.json',META):self.assertTrue((self.target/record['backup_dir']/name).exists())
                    self.reject('interrupted-update-detected')
                    if point=='owner':
                        self.tool.write_bytes(b'owner');self.reject('recovery-conflict-owner-edit',recover=True)
                        self.assertTrue(self.journal.exists());continue
                    if point=='retry':
                        with patch.object(mod,'atomic',side_effect=Crash),self.assertRaises(Crash):self.invoke(recover=True)
                    result=self.invoke(recover=True)
                    committed=point in ('before-marker','committed','identical')
                    self.assertEqual(result['status'],'applied' if committed else 'rolled_back',result.get('reason'))
                    self.assertEqual(self.tool.read_bytes()==b'prior',not committed)
                    self.assertFalse(self.journal.exists())

    def test_dirty_retirement(self):
        self.fixture(self.mods[0],True)
        self.source=shutil.copytree(self.repo,self.target.parent/'next')
        manifest=self.source/'profiles/app-build/vendor/manifest.json'
        data=read(manifest)
        del data['skills']['bro']
        data['retired']=['bro']
        save(manifest,data)
        save(self.source/SPEC,dict(read(self.source/SPEC),release_version=self.next_minor))
        run(self.target,'git','init')
        run(self.target,'git','add','-f','.')
        run(self.target,'git','-c','user.name=Fixture','-c','user.email=test@example.org','commit','-m','baseline')
        digest=self.preview()
        path=self.target/'.agents/skills/bro/SKILL.md'
        original=path.read_bytes()
        path.write_bytes(b'staged owner change')
        run(self.target,'git','add','-f',str(path))
        path.write_bytes(original)
        self.reject('dirty-affected-path',digest=digest)
        self.assertEqual(path.read_bytes(),original)

    def test_git(self):
        for mod in self.mods:
            self.fixture(mod)
            git=lambda *cmd:run(self.target,'git',*cmd)
            git('init','--separate-git-dir',str(self.target.parent/'store'))
            git('add','-f','.')
            git('-c','user.name=Fixture','-c','user.email=test@example.org','commit','-m','base')
            (self.target/'notes/local').write_text('owner')
            self.preview()
            git('mv','scripts/sync-skills.py','renamed')
            self.reject('dirty-affected-path')
            for path in ('scripts','renamed'):
                with self.assertRaisesRegex(mod.Rejection,'dirty-affected-path'):mod.git_check(self.target,[path])
            (self.target/'.git').write_text('invalid')
            self.reject('git-status-failed')
            self.assertEqual((self.target/'notes/local').read_text(),'owner')

    def test_discovery(self):
        for mod in self.mods:
            self.fixture(mod,mod.FACTORY)
            sha='a'*40
            version=read(self.repo/SPEC)['release_version']
            tag='v'+version
            assets=release.release_assets(version,sha,{k:(self.repo/BUILD/k).read_bytes() for k in (release.VAULT,release.PLUGIN)},
                    read(self.public/META)['release_digest'],hashlib.sha256((self.public/UPDATER).read_bytes()).hexdigest(),read(self.child/META)['release_digest'])
            prefix='https://github.com/eriksupit/carik-vault-public/'
            url=prefix+'releases/download/'+tag+'/'
            api=mod.API
            latest=api+'/releases/latest'
            ref=api+'/git/tags/'+'b'*40
            urls={latest:json.dumps(dict(tag_name=tag,assets=[dict(name=k,browser_download_url=url+k) for k in assets])).encode(),
                  api+'/git/refs/tags/'+tag:json.dumps(dict(object=dict(type='tag',sha='b'*40))).encode(),
                  ref:json.dumps(dict(object=dict(type='commit',sha=sha))).encode(),**{url+k:v for k,v in assets.items()}}
            if mod.FACTORY:
                urls[prefix+'archive/'+sha+'.zip']=Path(shutil.make_archive(str(self.base/'commit'),'zip',self.repo)).read_bytes()
            with patch.object(mod,'fetch',side_effect=urls.__getitem__):
                result=self.invoke(github=True)
                self.assertEqual(result['status'],'dry-run',result.get('reason'))
                self.assertEqual(result['source_trust'],'github-release-verified')
                for key,value,reason in [(ref,urls[ref].replace(sha.encode(),b'c'*40),'incomplete-release'),
                       (latest,b'{"tag_name":"v0.9.0","assets":[]}', 'incomplete-release'),
                       (url+release.PLUGIN,b'mixed','checksum-mismatch'),(url+release.VAULT+'.sha256',b'bad','checksum-mismatch'),
                       (url+release.INDEX,urls[url+release.INDEX].replace(read(self.meta)['release_digest'].encode(),b'0'*64),'checksum-mismatch')]:
                    with patch.dict(urls,{key:value}):self.reject(reason,github=True)


if __name__=='__main__':unittest.main()
