"""Black-box checks for project projection and Cowork packaging."""
import json
import os
import re
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SYNC = 'scripts/sync-skills.py'
HOOK = '.agents/hooks/wire-skills.py'


class Projection(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / 'vault'
        # Local vendor symlinks (sync_vendor_skills.py) are factory-only, not canonical skills.
        links = lambda folder, names: [n for n in names if (Path(folder) / n).is_symlink()]
        ignores = {'.claude': shutil.ignore_patterns('__pycache__', 'skills'), '.agents/skills': links}
        for rel in ('.agents/skills', '.agents/hooks', '.claude', '.codex'):
            shutil.copytree(ROOT / rel, self.root / rel, ignore=ignores.get(rel))
        shutil.copy(ROOT / '.agents/hooks.json', self.root / '.agents')
        (self.root / 'scripts').mkdir()
        for name in (SYNC, 'scripts/verify_activation.py', 'scripts/skill_store.py'):
            shutil.copy(ROOT / name, self.root / name)
        self.src = self.root / '.agents/skills'
        self.dst = self.root / '.claude/skills'
        self.manifest = self.dst / '.carik-projection.json'
        self.file = self.dst / 'guided-goal/SKILL.md'

    def call(self, *args, rc=0, root=None):
        root = root or self.root
        result = subprocess.run([sys.executable, '-B', *args], cwd=root, text=True, capture_output=True,
                                env=dict(os.environ, HOME=str(self.root.parent), CLAUDE_PROJECT_DIR=str(root)))
        self.assertEqual(result.returncode, rc, result.stdout + result.stderr)
        self.assertEqual(result.stderr, '')
        return result.stdout

    def apply(self, *args, rc=0):
        return self.call(SYNC, '--wire-project', '--apply', *args, rc=rc)

    def check(self, rc=0, text=''):
        for args in [(SYNC, '--check'), ('scripts/verify_activation.py', '.')]:
            self.assertIn(text, self.call(*args, rc=rc))

    def advisory(self):
        msg = json.loads(self.call(HOOK))
        self.assertTrue(msg['systemMessage'])
        self.assertTrue(msg['hookSpecificOutput']['additionalContext'])
        self.assertEqual(msg['hookSpecificOutput']['hookEventName'], 'SessionStart')

    def test_host_and_collision(self):
        self.check()
        self.assertEqual(self.call(HOOK), '')
        for name in ['verify', 'run-smoke']:
            (self.dst / name).mkdir(parents=True)
            (self.dst / name / 'SKILL.md').write_text('host')
        self.check(text='INFO')
        self.assertEqual(self.call(HOOK), '')
        self.file.parent.mkdir()
        self.check(1, 'unmanaged projection')
        self.apply(rc=1)
        self.file.parent.rmdir()
        self.apply('--exclude-skill', 'simplify')
        self.check(text='INFO')
        self.apply()
        self.assertFalse((self.dst / 'simplify').exists())
        self.assertEqual((self.dst / 'verify/SKILL.md').read_text(), 'host')
        (self.dst / 'SIMPLIFY').mkdir()
        self.apply(rc=1)
        (self.dst / 'SIMPLIFY').rmdir()
        self.apply('--include-skill', 'simplify')
        self.assertTrue((self.dst / 'simplify/SKILL.md').is_file())

    def test_projected_cache_is_not_content(self):
        self.apply()
        before = self.manifest.read_bytes()
        (self.file.parent / '.DS_Store').write_bytes(b'finder')
        cache = self.file.parent / '__pycache__'
        cache.mkdir()
        (cache / 'x.pyc').write_bytes(b'bytecode')
        self.call(SYNC, '--wire-project', '--check-only')
        self.check()
        self.assertEqual(self.call(HOOK), '')
        self.apply()
        self.assertEqual(self.manifest.read_bytes(), before)
        self.check()

    def test_manual_drift(self):
        self.apply()
        data = json.loads(self.manifest.read_text())
        data['digest_mode'] = 'unverified-manual'
        self.manifest.write_text(json.dumps(data))
        original = self.file.read_bytes()
        self.file.write_text('modified')
        self.check(1)
        self.advisory()
        data['skills'] = list(data['skills'])
        self.manifest.write_text(json.dumps(data))
        self.check(1)
        self.advisory()
        self.file.unlink()
        self.check(1)
        self.advisory()
        self.file.write_bytes(original)
        self.check(text='WARN')
        self.assertEqual(self.call(HOOK), '')
        extra = self.file.with_name('extra')
        extra.write_text('unexpected')
        self.check(1)
        self.advisory()
        extra.unlink()
        extra.symlink_to(self.file)
        self.check(1)
        extra.unlink()
        self.apply()
        self.check()

    def test_hash_and_legacy(self):
        self.dst.symlink_to(self.src, target_is_directory=True)
        self.check(1)
        self.apply()
        self.check()
        self.assertFalse(any(p.is_symlink() for p in self.dst.rglob('*')))
        before = self.file.stat().st_mtime_ns, self.manifest.stat().st_mtime_ns
        self.assertEqual(self.call(HOOK), '')
        self.apply()
        self.assertEqual(before, (self.file.stat().st_mtime_ns, self.manifest.stat().st_mtime_ns))
        self.file.write_bytes(self.file.read_bytes().replace(b'\n', b'\r\n'))
        self.check()
        self.file.write_text('owner change')
        self.check(1)
        self.advisory()
        self.apply(rc=1)
        self.assertEqual(self.file.read_text(), 'owner change')

    def test_retire_and_binary(self):
        skill = self.src / 'guided-goal'
        for i, raw in enumerate([b'\x00\r\n', b'\xff\r\n']):
            (skill / str(i)).write_bytes(raw)
            self.apply()
            dst = self.file.with_name(str(i))
            self.assertEqual(dst.read_bytes(), raw)
            dst.write_bytes(raw.replace(b'\r\n', b'\n'))
            self.check(1)
            dst.write_bytes(raw)
        shutil.rmtree(skill)
        self.check(1)
        self.apply()
        self.assertFalse(self.file.exists())

    def test_worktree_and_commands(self):
        git = self.root / '.git'
        git.write_text('bad')
        self.assertEqual(self.call(HOOK), '')
        main = self.root.parent / 'main'
        gd = main / '.git/worktrees/linked'
        gd.mkdir(parents=True)
        git.write_text('gitdir: ../main/.git/worktrees/linked\n')
        (gd / 'commondir').write_text('../..\n')
        other = main / '.claude/skills/.carik-projection.json'
        other.parent.mkdir(parents=True)
        self.assertEqual(self.call(HOOK), '')
        other.touch()
        self.advisory()
        git.unlink()
        (self.root / '.claude/commands').mkdir()
        self.check(1)
        self.advisory()

    def test_plugin_rejects_xml_in_final_description(self):
        shutil.copytree(ROOT / 'work/build/carik-source', self.root / 'work/build/carik-source')
        shutil.copy(ROOT / 'work/build/carik-manifest.json', self.root / 'work/build')
        override = self.root / 'work/build/carik-source/.agents/skills/scratchpad/SKILL.md'
        override.write_text('---\nname: scratchpad\ndescription: >-\n  Save\n  <topic>\n---\n')
        output = self.root / 'plugin.zip'
        output.write_bytes(b'previous archive')
        log = self.call(SYNC, '--build-claude-plugin', str(output), rc=1)
        self.assertIn('skills/scratchpad/SKILL.md', log)
        self.assertIn('description cannot contain XML tags', log)
        self.assertEqual(output.read_bytes(), b'previous archive')

    def test_cowork_public_skill_set_fails_closed_without_carik_manifest(self):
        output = self.root / 'plugin.zip'
        log = self.call(SYNC, '--build-claude-plugin', str(output), '--skill-set', 'public', rc=1)
        self.assertIn('carik-manifest.json', log)
        self.assertFalse(output.exists())

    def test_plugin(self):
        shutil.copytree(ROOT / 'work/build/carik-source', self.root / 'work/build/carik-source')
        shutil.copy(ROOT / 'work/build/carik-manifest.json', self.root / 'work/build')
        output = self.root / 'plugin.zip'
        version = json.loads((ROOT / 'work/build/carik-manifest.json').read_bytes())['release_version']
        def build():
            log = self.call(SYNC, '--build-claude-plugin', str(output), '--skill-set', 'public')
            with zipfile.ZipFile(output) as z:
                meta = json.loads(z.read('.claude-plugin/plugin.json'))
                self.assertNotIn('skills', meta)
                self.assertEqual(meta['version'], version)
                self.assertRegex(log, rf'version={re.escape(version)} build_digest=[0-9a-f]{{7}} sha256=[0-9a-f]{{64}}')
                return re.findall(r'build_digest=([0-9a-f]{7})', log)[0]
        first = build()
        data = output.read_bytes()
        self.assertEqual(first, build())
        self.assertEqual(data, output.read_bytes())
        with zipfile.ZipFile(output) as z, zipfile.ZipFile(ROOT / 'work/build/carik-vault-release.zip') as release:
            plugin_skills = {n.split('/')[1] for n in z.namelist() if n.startswith('skills/')}
            self.assertEqual(len(plugin_skills), 43)
            self.assertEqual(plugin_skills, set(json.loads((ROOT / 'work/build/carik-manifest.json').read_bytes())['skills']))
            for slug in ('discuss', 'create-presentation', 'task-dashboard'):
                source = ROOT if slug == 'task-dashboard' else ROOT / 'work/build/carik-source'
                member = f'skills/{slug}/SKILL.md'
                self.assertEqual(z.read(member), (source / '.agents' / member).read_bytes())
                self.assertEqual(z.read(member), release.read('carik-vault/.agents/' + member))
            self.assertIn('pane-management', plugin_skills)
            self.assertIn('subagents-management', plugin_skills)
            self.assertFalse(any(n.startswith('skills/pane-management/scripts/') for n in z.namelist()))
            for info in z.infolist():
                self.assertFalse(stat.S_ISLNK(info.external_attr >> 16))
                if info.filename != '.claude-plugin/plugin.json':
                    self.assertTrue(info.filename.startswith('skills/'))
                    self.assertNotRegex(info.filename, r'/(sessions|incidents|harness|private)/')
                    self.assertEqual(z.read(info), release.read('carik-vault/.agents/' + info.filename), info.filename)
        skill = self.src / 'guided-goal/SKILL.md'
        skill.write_text(skill.read_text() + '\nBody placeholder <topic> is allowed.\n')
        self.assertNotEqual(first, build())
        (self.root / '.agents/carik-release.json').write_text('{"profile":"public"}')
        self.call(SYNC, '--build-claude-plugin', str(output), '--skill-set', 'public', rc=1)
        self.call(SYNC, '--build-claude-plugin', str(output), '--skill-set', 'all')
        with zipfile.ZipFile(output) as z:
            version = json.loads(z.read('.claude-plugin/plugin.json'))['version']
            self.assertRegex(version, r'^0\.0\.0-local\.[0-9a-f]{7}$')
        result = subprocess.run([sys.executable, '-B', SYNC, '--build-claude-plugin', str(output),
                                 '--skill-set', 'all', '--official'], cwd=self.root, capture_output=True)
        self.assertNotEqual(result.returncode, 0)


if __name__ == '__main__':
    unittest.main()
