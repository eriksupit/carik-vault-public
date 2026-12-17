"""Portable two-track release checks; no installed plugin or host configuration required."""
import hashlib
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from skill_store import implementation_digest, parse_skill_metadata
from test_assemble_carik import FORBIDDEN_HOST_TOOL_BYTES, ROOT, sterility_content

VENDOR = ROOT / 'profiles/app-build/vendor'
SKILLS = VENDOR / 'skills'
IDEAS = dict(zip('plain-language restate-goal catch-up reframe-problem sharpen-brief test-premise'.split(),
                 'bro in-your-own-words ketchup reframe sharpen principle-attack-the-premise'.split()))
SENSITIVE = re.compile(
    r'''(?i:(?:~|\$HOME)/\.(?:claude|codex|config|gemini|omp|pi|copilot|ssh|aws|gnupg|kube)|homedir\(\)\s*,\s*['"]\.(?:claude|codex|config|gemini|omp|pi|copilot))'''
    r'|\$\{(?:CLAUDE_CONFIG_DIR|CODEX_HOME|XDG_CONFIG_HOME|COPILOT_HOME|PI_CODING_AGENT_DIR|HOME)[^}]*\}'
    r'|\b(?:CLAUDE_CONFIG_DIR|CODEX_HOME|XDG_CONFIG_HOME|COPILOT_HOME|PI_CODING_AGENT_DIR)\b')
EXCLUDED = re.compile(r'pstack:|\b(?:setup-pstack|automate-me|ketchup-video|poteto-help|recall|reflect|show-me-your-work|babysit|get-pr-comments|what-did-i-get-done|swarm|pstack-routing|ponytail-task-to-pr|worktree-audit\.mjs|codex-session-effort\.mjs|check-playbooks\.mjs|watch-pr|bun\.lock)\b', re.I)


def grams(text):
    words = re.findall(r'[^\W_]+', text.casefold())
    return set(zip(*(words[i:] for i in range(8))))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class TwoTrack(unittest.TestCase):
    def test_sterility_scan_catches_seeded_token_violation(self):
        content = sterility_content('notes/example.md', b'By LAUREN TAN')
        self.assertEqual([token for token in FORBIDDEN_HOST_TOOL_BYTES if token in content],
                         [b'lauren tan'])

    def test_public_updater_fork_sterile(self):
        path = ROOT / 'work/build/carik-source/.agents/skills/update-carik/scripts/update_carik.py'
        tokens = (*FORBIDDEN_HOST_TOOL_BYTES, b'vendor/manifest.json')
        for token in tokens:
            self.assertNotIn(token, path.read_bytes().lower())
            self.assertIn(token, sterility_content(path.name, token.upper()))

    def test_vendor_sensitive_path_regex_catches_seeded_fixtures(self):
        for value in ['~/.claude', '$HOME/.codex', '${HOME}/foo', '${VAR:-~/.gemini}', 'homedir(), ".codex"',
                      'CLAUDE_CONFIG_DIR', 'CODEX_HOME', 'XDG_CONFIG_HOME', 'COPILOT_HOME', 'PI_CODING_AGENT_DIR']:
            self.assertRegex(value, SENSITIVE)
        self.assertNotRegex('${homeDirectory}', SENSITIVE)

    def test_vendor_zero_dangling_links_and_excluded_refs(self):
        self.assertTrue(SKILLS.is_dir())
        errors = []
        for path in VENDOR.rglob('*'):
            self.assertFalse(path.is_symlink(), path)
            if not path.is_file() or path == VENDOR / 'manifest.json':
                continue
            rel = path.relative_to(VENDOR).as_posix()
            self.assertNotRegex(rel, EXCLUDED)
            self.assertFalse(path.match('*.test.ts') or path.match('test_*.py') or path.name == 'openai.yaml')
            for i, line in enumerate(path.read_text().splitlines(), 1):
                if rel == 'skills/statechart/scripts/run.ts' and i == 101:
                    line = line.replace('XDG_CONFIG_HOME', '')
                hit = EXCLUDED.search(line) or SENSITIVE.search(line)
                if hit:
                    errors.append((rel, i, hit.group()))
                if path.suffix == '.md':
                    for link in re.findall(r'\]\(([^\s)]+)\)', line):
                        dest = link.partition('#')[0]
                        if dest and not re.match(r'\w+:|/|<', dest) and not (path.parent / dest).exists():
                            errors.append((rel, i, dest))
        self.assertFalse(errors, errors[:20])

    def test_kw_clean_room_zero_8gram_overlap(self):
        self.assertTrue(grams('A b c d e f g h') & grams('a, b c d E f g h!'))
        records = json.loads((VENDOR / 'manifest.json').read_text())['skills']
        for name, source in IDEAS.items():
            original = SKILLS / source / 'SKILL.md'
            self.assertEqual(sha(original), records[source]['upstream_skill_md_sha256'])
            text = (ROOT / '.agents/skills' / name / 'SKILL.md').read_text()
            self.assertFalse(grams(text) & grams(original.read_text()), name)

    def test_vendor_descriptions_within_400_char_budget(self):
        paths = list(SKILLS.glob('*/SKILL.md'))
        self.assertEqual(len(paths), 63)
        for path in paths:
            meta = parse_skill_metadata(path)
            self.assertEqual(meta.name, path.parent.name)
            self.assertTrue(0 < len(meta.description) <= 400, path)

    def test_vendor_carik_precedence_clauses_present(self):
        paths = [SKILLS / slug / 'SKILL.md' for slug in ('poteto-mode', 'principle-never-block-on-the-human')]
        paths += [SKILLS / 'poteto-mode/playbooks' / (name + '.md') for name in
                  'autopilot-full autopilot-stack opening-a-pr shipping worktree-cleanup'.split()]
        for path in paths:
            text = path.read_text()
            for clause in ('Carik Precedence', 'clarify', 'owner approval', 'Reference Monitor'):
                self.assertIn(clause, text, path)

    def test_vendor_architect_renamed_to_pstack_architect(self):
        self.assertFalse((SKILLS / 'architect').exists())
        self.assertEqual(parse_skill_metadata(SKILLS / 'pstack-architect/SKILL.md').name, 'pstack-architect')
        for path in SKILLS.glob('*/SKILL.md'):
            self.assertNotEqual(parse_skill_metadata(path).name, 'architect')

    def test_vendor_mit_licenses_and_notices_parity(self):
        manifest = json.loads((VENDOR / 'manifest.json').read_text())
        self.assertEqual(set(manifest['skills']), {d.name for d in SKILLS.iterdir()})
        self.assertEqual(len(manifest['skills']), 63)
        for slug, record in manifest['skills'].items():
            folder = SKILLS / slug
            self.assertEqual(implementation_digest(folder), record['post_filter_sha256'], slug)
            self.assertRegex(record['upstream_skill_md_sha256'], '^[0-9a-f]{64}$')
            source = manifest['sources'][record['family']]
            for name, digest in source['license_sha256'].items():
                self.assertEqual(sha(folder / name), digest)
                self.assertIn('MIT License', (folder / name).read_text())

    def test_app_build_agent_sources_and_wave2_allowlist(self):
        with tempfile.TemporaryDirectory() as tmp:
            child = Path(tmp) / 'child'
            subprocess.run([sys.executable, '-B', str(ROOT / 'scripts/spawn_vault.py'), '--target', str(child),
                            '--profile', 'app-build', '--allow-external'], check=True)
            self.assertEqual({x.name for x in (child / '.claude/agents').iterdir()},
                             {'carik-brain-read.md', 'carik-brain-write.md'})
            agents = json.loads((VENDOR / 'manifest.json').read_text())['agents']
            self.assertEqual(len(agents), 4)
            self.assertEqual({x.name: sha(x) for x in (child / '.agents/agent-sources').iterdir()}, agents)
            self.assertEqual(sha(child / '.agents/licenses/THIRD-PARTY-NOTICES.md'), sha(VENDOR / 'THIRD-PARTY-NOTICES.md'))
            for path in (child / '.agents/agent-sources').iterdir():
                self.assertNotIn('subagent_type: "pstack:', path.read_text())


if __name__ == '__main__':
    unittest.main()
