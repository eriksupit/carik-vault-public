"""Unit 1: exercise the candidate builders only inside two isolated exports."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
import zipfile

import assemble_carik
import release_preflight
import spawn_vault
from test_assemble_carik import FORBIDDEN_HOST_TOOL_BYTES, sterility_content

ROOT = Path(__file__).resolve().parents[1]
SPEC = 'work/build/carik-manifest.json'
PUBLIC = 'work/build/carik-vault-release.zip'
PLUGIN = 'work/build/carik-claude-plugin.zip'
META = '.agents/carik-release.json'


class Builders(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.exports = []
        for label, mask in [('export-a', 0o022), ('export-b', 0o077)]:
            root = Path(os.environ['EXPORTS']) / label
            release_preflight.clean_export(ROOT, root)
            # Until integration, overlay only the candidate source inputs onto archived HEAD.
            for rel in (SPEC, 'scripts/assemble_carik.py', 'scripts/sync-skills.py', 'scripts/spawn_vault.py',
                        'scripts/ontology_check.py', 'scripts/release_preflight.py', 'scripts/run_lane_a.py',
                        'work/build/carik-source/.gitignore', 'profiles/app-build/templates/.gitignore',
                        'work/build/carik-source/.agents/ontology/README.md'):
                if (ROOT / rel).is_file():
                    (root / rel).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(ROOT / rel, root / rel)
            if (ROOT / '.agents/ontology/README.md').is_file():
                (root / '.agents/ontology').mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / '.agents/ontology/README.md', root / '.agents/ontology/README.md')
            if (ROOT / '.agents/ontology/system').is_dir():
                shutil.copytree(ROOT / '.agents/ontology/system', root / '.agents/ontology/system', dirs_exist_ok=True)
            for rel in ('work/build/carik-source/.agents/skills/update-carik', '.agents/skills/update-carik'):
                shutil.copytree(ROOT / rel, root / rel, dirs_exist_ok=True,
                                ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
            (root / 'scripts/sync-skills.py').chmod(0o777 & ~mask if label == 'export-a' else 0o600)
            cls.exports.append(root)
            for args in (['scripts/assemble_carik.py'], ['scripts/sync-skills.py', '--build-claude-plugin',
                                                        PLUGIN, '--skill-set', 'public']):
                subprocess.run([sys.executable, '-B', *args], cwd=root, umask=mask, check=True)

    def test_archives(self):
        a, b = self.exports
        for archive in (PUBLIC, PLUGIN):
            self.assertEqual((a / archive).read_bytes(), (b / archive).read_bytes())
            with zipfile.ZipFile(a / archive) as z:
                self.assertIsNone(z.testzip())
                prefix = 'carik-vault/.agents/' if archive == PUBLIC else ''
                skills = {n.removeprefix(prefix+'skills/').split('/')[0] for n in z.namelist()
                          if n.startswith(prefix+'skills/') and n.endswith('/SKILL.md')}
                self.assertEqual(skills, set(json.loads((a / SPEC).read_bytes())['skills']))
                self.assertEqual(len(skills), 43)
                self.assertEqual(len(z.namelist()), len(set(z.namelist())))
                for slug in ('discuss', 'create-presentation', 'task-dashboard'):
                    source = a if slug == 'task-dashboard' else a / 'work/build/carik-source'
                    member = f'skills/{slug}/SKILL.md'
                    self.assertEqual(z.read(prefix + member), (source / '.agents' / member).read_bytes())
                self.assertIn('pane-management', skills)
                self.assertIn('subagents-management', skills)
                if archive == PUBLIC:
                    self.assertNotIn('carik-vault/.agents/skills/pane-management/scripts/report.sh', z.namelist())
                    self.assertNotIn('carik-vault/.agents/skills/pane-management/scripts/record-report.sh', z.namelist())
                else:
                    self.assertFalse(any(n.startswith('skills/pane-management/scripts/') for n in z.namelist()))
                for entry in z.infolist():
                    name = entry.filename
                    if entry.is_dir():
                        continue
                    mode = 0o100755 if name.endswith(('.sh', '.py')) else 0o100644
                    self.assertEqual(entry.external_attr >> 16, mode, name)
                    content = sterility_content(name, z.read(name))
                    for token in FORBIDDEN_HOST_TOOL_BYTES[:11]:
                        self.assertNotIn(token, content, name)
                updater = 'skills/update-carik/scripts/update_carik.py'
                self.assertEqual(z.read(prefix + updater), (a / 'work/build/carik-source/.agents' / updater).read_bytes())
                version = json.loads((a / SPEC).read_bytes())['release_version']
                if archive == PUBLIC:
                    meta = json.loads(z.read('carik-vault/' + META))
                    self.assertEqual(meta['release_version'], version)
                    self.assertRegex(meta['release_digest'], r'^[0-9a-f]{64}$')
                    self.assertNotIn('release_zip_url', meta)
                else:
                    self.assertEqual(json.loads(z.read('.claude-plugin/plugin.json'))['version'], version)

    def test_public_projection(self):
        package = self.exports[0] / 'work/build/carik'
        meta = json.loads((package / META).read_bytes())
        digest = assemble_carik.public_release_digest
        self.assertEqual(digest(package, meta), meta['release_digest'])
        self.assertNotEqual(digest(package, dict(meta, protected_user_paths=['different'])), meta['release_digest'])
        for rel in ('.agents/skills/discuss/SKILL.md', '.agents/skills/create-presentation/SKILL.md',
                    '.agents/skills/task-dashboard/SKILL.md', '.agents/skills/guided-goal/SKILL.md', 'SCOPE.md', 'AGENTS.md',
                    '.agents/ontology/system/skills/catalog.yaml',
                    '.agents/ontology/system/governance/rules.yaml'):
            path = package / rel
            raw = path.read_bytes()
            try:
                path.write_bytes(raw + b'\n')
                self.assertNotEqual(digest(package, meta), meta['release_digest'], rel)
            finally:
                path.write_bytes(raw)

    def test_app_projection(self):
        root = self.exports[0]
        manifest, digests = spawn_vault.profile_skills(root, 'app-build')
        def identity():
            return spawn_vault.profile_release_metadata(root, 'app-build', manifest, digests, '2026-12-18')['release_digest']
        original = identity()
        for rel in ('.agents/skills/discuss/SKILL.md', '.agents/skills/create-presentation/SKILL.md',
                    '.agents/skills/task-dashboard/SKILL.md', '.agents/skills/guided-goal/SKILL.md', 'profiles/app-build/templates/.agents/Debt.md',
                    'profiles/app-build/vendor/skills/bro/SKILL.md',
                    '.agents/ontology/system/governance/rules.yaml'):
            path = root / rel
            raw = path.read_bytes()
            if rel.endswith('.yaml'):
                mutated = raw.replace(b'Keep owner-controlled canon', b'Keep owner-controlled canonical', 1)
                self.assertNotEqual(mutated, raw, rel)
            else:
                mutated = raw + b'\n'
            try:
                path.write_bytes(mutated)
                self.assertNotEqual(identity(), original, rel)
            finally:
                path.write_bytes(raw)
        manifest['retired'].append('new-retirement')
        self.assertNotEqual(identity(), original)

    def test_invalid_manifest(self):
        root = self.exports[1]
        path = root / SPEC
        raw = path.read_bytes()
        spec = json.loads(raw)
        del spec['release_version']
        try:
            for changes in ({}, {'release_version': '0.09.0'}, {'release_version':'0.9.0', 'schema_version':True}):
                path.write_text(json.dumps(spec | changes))
                for args, output in [(['scripts/assemble_carik.py'], PUBLIC),
                                     (['scripts/sync-skills.py', '--build-claude-plugin', PLUGIN], PLUGIN)]:
                    before = hashlib.sha256((root / output).read_bytes()).digest()
                    run = subprocess.run([sys.executable, '-B', *args], cwd=root, capture_output=True)
                    self.assertNotEqual(run.returncode, 0)
                    self.assertIn(b'release_version', run.stdout + run.stderr)
                    self.assertEqual(before, hashlib.sha256((root / output).read_bytes()).digest())
        finally:
            path.write_bytes(raw)


if __name__ == '__main__':
    unittest.main()
