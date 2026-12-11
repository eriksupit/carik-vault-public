import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


SKILL = Path(__file__).resolve().parents[1]
SCRIPTS = SKILL / "scripts"


class ReportingCutoverTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.home = self.root / "home"
        (self.home / ".config/herdr").mkdir(parents=True)
        (self.home / ".local/state").mkdir(parents=True)
        (self.home / "Library/Caches/carik-runs").mkdir(parents=True)
        for name in ("run", "cache"):
            (self.root / name).mkdir()
        self.inbox = self.root / "custom-inbox"
        self.sock_deny = f'(deny network-outbound (remote unix-socket (subpath "{self.home}/.config/herdr")))'
        self.inbox_write_deny = f'(deny file-write* (subpath "{self.inbox}"))'
        self.inbox_read_deny = f'(deny file-read* (subpath "{self.inbox}"))'
        self.inbox_allow = f'(allow file-write* (subpath "{self.inbox}"))'
        self.env = dict(os.environ, HOME=str(self.home), PANE_MANAGEMENT_STATE=str(self.inbox),
                        HERDR_ENV="1", HERDR_PANE_ID="test:p1")
        for key in ("PM_DENY_HERDR_SOCK", "PM_SBPL_FLOOR"):
            self.env.pop(key, None)

    def run_script(self, script, *args):
        result = subprocess.run(["/bin/bash", str(SCRIPTS / script), *map(str, args)],
                                cwd=self.root, env=self.env, capture_output=True, text=True, timeout=40)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        return result.stdout

    def sandbox_profile(self):
        return self.run_script("sbpl-profile.sh", "--cwd", self.root,
                               "--run-dir", self.root / "run", "--host-cache", self.root / "cache")

    def test_profile_denies_socket_and_custom_inbox_when_unset_and_honors_zero(self):
        default = self.sandbox_profile().splitlines()
        for rule in (self.sock_deny, self.inbox_write_deny, self.inbox_read_deny):
            self.assertIn(rule, default)
        self.assertNotIn(self.inbox_allow, default)
        self.env["PM_DENY_HERDR_SOCK"] = "0"
        legacy = self.sandbox_profile().splitlines()
        self.assertIn(self.inbox_allow, legacy)
        for rule in (self.sock_deny, self.inbox_write_deny, self.inbox_read_deny):
            self.assertNotIn(rule, legacy)

    def launch_fixture(self):
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        for name, body in {
            "git": "exit 1\n", "omp": "exit 0\n", "sandbox-exec": "exit 0\n",
            "herdr": """case "$1 $2" in
  'integration status') echo 'omp: current' ;;
  'agent list') echo '{"result":{"agents":[]}}' ;;
  'pane split') echo '{"result":{"pane":{"pane_id":"test:p2"}}}' ;;
  'pane get') jq -n --arg cwd "$PWD" '{result:{pane:{agent:"omp",agent_status:"idle",cwd:$cwd}}}' ;;
  'agent prompt') printf '%s\\n' "$4" > "$PWD/handshake.txt" ;;
esac
""",
        }.items():
            exe = bin_dir / name
            exe.write_text("#!/bin/bash\n" + body)
            exe.chmod(0o700)
        self.env["PATH"] = f"{bin_dir}:{self.env['PATH']}"
        roster = self.root / "input.json"
        roster.write_text(json.dumps({
            "prefix": "test", "state_dir": "records", "supervisor": {"write": ["records/"]},
            "agents": [{"role": "worker", "engine": "omp", "description": "Inspect evidence", "write": []}],
        }))
        output = self.run_script("spawn-team.sh", roster)
        card = (self.root / "records/roles/test-worker.md").read_text()
        profile = (self.root / "records/sandbox/test-worker.sb").read_text()
        handshake = (self.root / "handshake.txt").read_text()
        return output, card, profile, handshake

    def test_default_spawn_denies_controls_and_routes_read_only_worker_through_posts(self):
        output, card, profile, handshake = self.launch_fixture()
        run_path = ".agents/sessions/runs/test/test-worker"
        for rule in (self.sock_deny, self.inbox_write_deny, self.inbox_read_deny,
                     f'(allow file-write* (subpath "{self.root}/{run_path}"))'):
            self.assertIn(rule, profile.splitlines())
        self.assertNotIn(self.inbox_allow, profile)
        for text in (card, handshake):
            self.assertIn(run_path + "/posts/", text)
            self.assertNotIn("report.sh", text)
        self.assertIn("doorbell-broker.py", card)
        self.assertIn("doorbell-broker.py", output)
        self.assertNotIn("record-report.sh", output)
        self.assertTrue((self.root / ".agents/sessions/runs/test/monitor").is_dir())

    def test_explicit_legacy_opt_in_keeps_legacy_role_card_handshake_and_summary(self):
        self.env["PM_DENY_HERDR_SOCK"] = "0"
        output, card, profile, handshake = self.launch_fixture()
        self.assertNotIn(self.sock_deny, profile)
        self.assertNotIn(self.inbox_write_deny, profile)
        self.assertIn("report.sh", card)
        self.assertIn("report.sh", handshake)
        self.assertIn("record-report.sh --inbox", output)

    def test_both_scripts_and_skill_mark_inbox_reporting_deprecated(self):
        for filename in ("report.sh", "record-report.sh"):
            header = (SCRIPTS / filename).read_text().splitlines()[1:5]
            notice = "\n".join(header)
            for text in ("DEPRECATED", "posts/", "doorbell-broker.py"):
                self.assertIn(text, notice)
        guide = (SKILL / "SKILL.md").read_text()
        for text in ("DEPRECATED", "PM_DENY_HERDR_SOCK=1", "PM_DENY_HERDR_SOCK=0", "posts/",
                     "report.sh", "record-report.sh", "doorbell-broker.py", "closure-gate.py"):
            self.assertIn(text, guide)
