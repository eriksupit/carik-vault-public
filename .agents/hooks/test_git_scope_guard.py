#!/usr/bin/env python3
"""Tests for git-scope-guard.py."""
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
GUARD = ROOT / ".agents" / "hooks" / "git-scope-guard.py"

class TestGitScopeGuard(unittest.TestCase):
    def test_private_harness_paths_and_cached_commit(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(['git', 'init', '-q'], cwd=tmp, check=True)
            record = Path(tmp) / '.agents/harness/x.md'
            record.parent.mkdir(parents=True)
            record.write_text('fixture')
            for command in ('git add -f .agents/harness/x.md', 'git add .agents/HARNESS/x.md',
                            'cd .agents && git add harness/x.md', 'git add .agents/harness',
                            'git add nested/.agents/Harness', 'git add nested/.agents/harness/x.md',
                            'git commit -m fixture'):
                with self.subTest(command=command):
                    if command.startswith('git commit'):
                        subprocess.run(['git', 'add', '-f', '.agents/harness/x.md'], cwd=tmp, check=True)
                    result = subprocess.run([sys.executable, '-B', str(GUARD)], cwd=tmp,
                        input=json.dumps({'tool_name': 'Bash', 'tool_input': {'command': command}}),
                        text=True, capture_output=True)
                    self.assertEqual(result.returncode, 2, result.stderr)
                    self.assertIn('private-path release fence', result.stderr)

    def test_blocks_broad_add(self):
        commands = [
            "git add .",
            "git add -A",
            "git add --all",
            "git add -u",
            "git add -Av",
            "git add -- .",
            "git add :/",
            "git add 'docs/*.md'",
            "/usr/bin/git add -A",
            "git -C sub add .",
            "git status\ngit add -A",
        ]
        for cmd in commands:
            payload = {"tool_name": "Bash", "tool_input": {"command": cmd}}
            res = subprocess.run([sys.executable, str(GUARD)], input=json.dumps(payload), capture_output=True, text=True)
            self.assertEqual(res.returncode, 2, f"Allowed broad add: {cmd}")
            self.assertIn("broad staging", res.stderr)

    def test_allows_explicit_add(self):
        commands = [
            "git add -- file.txt",
            "git add src/main.py",
            "git add .agents/sessions/sess-1.md",
            "git add -- -odd-name.md",
        ]
        for cmd in commands:
            payload = {"tool_name": "Bash", "tool_input": {"command": cmd}}
            res = subprocess.run([sys.executable, str(GUARD)], input=json.dumps(payload), capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, f"Blocked explicit add: {cmd}")

    def test_blocks_force_push_flags(self):
        commands = [
            "git push origin main -f",
            "git push --force",
            "git push origin main --force-with-lease",
            "git push origin main --force-with-lease=main",
            "git push -uf origin main",
            "git push origin +main",
            "/usr/bin/git push --force",
        ]
        for cmd in commands:
            payload = {"tool_name": "Bash", "tool_input": {"command": cmd}}
            res = subprocess.run([sys.executable, str(GUARD)], input=json.dumps(payload), capture_output=True, text=True)
            self.assertEqual(res.returncode, 2, f"Allowed force push: {cmd}")
            self.assertIn("forced push is strictly prohibited", res.stderr)

    def test_blocks_session_path_mixing(self):
        commands = [
            "git add .agents/sessions/sess-1.md SCOPE.md",
            "git add -- .agents/sessions/sess-1.md work/task.md"
        ]
        for cmd in commands:
            payload = {"tool_name": "Bash", "tool_input": {"command": cmd}}
            res = subprocess.run([sys.executable, str(GUARD)], input=json.dumps(payload), capture_output=True, text=True)
            self.assertEqual(res.returncode, 2, f"Allowed mixed session staging: {cmd}")
            self.assertIn("session continuity files cannot be staged together", res.stderr)

    def test_blocks_git_stage_and_private_paths_and_commit_all(self):
        commands = [
            "git stage -A",
            "git stage .",
            "git add .agents/Incidents.md",
            "git add -f .agents/incidents/INC-0001-x.md",
            "git stage -- .agents/incidents/2026-12-12--s/INC-0008-x.md",
            "git add .obsidian/appearance.json",
            "git add .agents && git commit -m x",
            "git add .obsidian; git commit -m x",
            "git commit -m x -- .agents",
            "git commit -m x .obsidian",
            "sh -c \"git commit -am x\"",
            "bash -lc \"git add .obsidian && git commit -m x\"",
            "cd .obsidian && git commit -m x appearance.json",
            "cd .agents && git add Incidents.md",
            "git add '.agents/Incident?.md'",
            "git -c alias.ci='commit -a' ci -m x",
            "git commit -am 'wip'",
            "git commit --all -m 'wip'",
            "git commit -i .agents/Incidents.md -m 'wip'",
            "git commit -m 'wip' -- .agents/Incidents.md",
        ]
        for cmd in commands:
            payload = {"tool_name": "Bash", "tool_input": {"command": cmd}}
            res = subprocess.run([sys.executable, str(GUARD)], input=json.dumps(payload), capture_output=True, text=True)
            self.assertEqual(res.returncode, 2, f"Allowed forbidden command: {cmd}")

        # .agents/incidents/.gitkeep is explicitly allowed
        ok_payload = {"tool_name": "Bash", "tool_input": {"command": "git add -- .agents/incidents/.gitkeep"}}
        res_ok = subprocess.run([sys.executable, str(GUARD)], input=json.dumps(ok_payload), capture_output=True, text=True)
        self.assertEqual(res_ok.returncode, 0, res_ok.stderr)

    def test_cached_private_path_check_and_sterile_untrack_exception(self):
        import shutil, tempfile
        tmp = Path(tempfile.mkdtemp(prefix="carik_gsg_"))
        try:
            subprocess.run(["git", "init", "-q"], cwd=tmp, check=True)
            subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=tmp, check=True)
            subprocess.run(["git", "config", "user.name", "Test"], cwd=tmp, check=True)
            (tmp / ".agents").mkdir(parents=True)
            (tmp / ".agents" / "Incidents.md").write_text("# Incidents\n", encoding="utf-8")
            subprocess.run(["git", "add", ".agents/Incidents.md"], cwd=tmp, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=tmp, check=True)

            # Deletion-only sterile untrack of .agents/Incidents.md is allowed
            subprocess.run(["git", "rm", "-q", "--cached", ".agents/Incidents.md"], cwd=tmp, check=True)
            res_del = subprocess.run(
                [sys.executable, str(GUARD)],
                input=json.dumps({"tool_name": "Bash", "tool_input": {"command": "git commit -m 'untrack sterile'"}}),
                cwd=tmp,
                capture_output=True,
                text=True,
            )
            self.assertEqual(res_del.returncode, 0, res_del.stderr)

            # Wrapped bash -lc 'git commit ...' with staged private incident file is blocked
            (tmp / ".agents" / "incidents").mkdir(parents=True)
            (tmp / ".agents" / "incidents" / "INC-0001-priv.md").write_text("secret", encoding="utf-8")
            subprocess.run(["git", "add", "-f", ".agents/incidents/INC-0001-priv.md"], cwd=tmp, check=True)
            res_wrap = subprocess.run(
                [sys.executable, str(GUARD)],
                input=json.dumps({"tool_name": "Bash", "tool_input": {"command": "bash -lc 'git commit -m leak'"}}),
                cwd=tmp,
                capture_output=True,
                text=True,
            )
            self.assertEqual(res_wrap.returncode, 2)
            self.assertIn("private-path release fence", res_wrap.stderr)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

if __name__ == "__main__":
    unittest.main()
