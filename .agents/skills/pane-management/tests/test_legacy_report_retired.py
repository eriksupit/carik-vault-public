import json
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest


SKILL = Path(__file__).resolve().parents[1]
SCRIPTS = SKILL / "scripts"


class ReportingCutoverTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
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
        for key in ("PM_DENY_HERDR_SOCK", "PM_SBPL_FLOOR", "PM_MONITOR_TTY",
                    "PI_CODING_AGENT_DIR", "XDG_STATE_HOME", "XDG_CACHE_HOME"):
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

    def launch_fixture(self, engine="omp"):
        bin_dir = self.root / "bin"
        bin_dir.mkdir(exist_ok=True)
        for name, body in {
            "git": "exit 1\n", engine: "exit 0\n", "sandbox-exec": "exit 0\n",
            "herdr": """case "$1 $2" in
  'integration status') echo "$TEST_ENGINE: current" ;;
  'agent list') echo '{"result":{"agents":[]}}' ;;
  'pane split') echo '{"result":{"pane":{"pane_id":"test:p2"}}}' ;;
  'pane get') jq -n --arg cwd "$PWD" --arg engine "$TEST_ENGINE" '{result:{pane:{agent:$engine,agent_status:"idle",cwd:$cwd}}}' ;;
  'pane run') printf '%s\\n' "$4" > "$PWD/launch.txt" ;;
  'agent prompt') printf '%s\\n' "$4" > "$PWD/handshake.txt" ;;
esac
""",
        }.items():
            exe = bin_dir / name
            exe.write_text("#!/bin/bash\n" + body)
            exe.chmod(0o700)
        self.env.update(PATH=f"{bin_dir}:{os.environ['PATH']}", TEST_ENGINE=engine)
        roster = self.root / "input.json"
        roster.write_text(json.dumps({
            "prefix": "test", "state_dir": ".agents/sessions/runs/test/state", "monitor": {"write": [".agents/sessions/runs/test/state/"]},
            "allowed_global_skills": ["poteto-mode"],
            "brains": [{"id": "brain-a", "engine": engine, "skills": ["brave", "poteto-mode"], "objective": "Inspect evidence", "write": []}],
        }))
        output = self.run_script("spawn-team.sh", roster)
        card = (self.root / "records/briefs/test-brain-a.md").read_text()
        profile = (self.root / "records/sandbox/test-brain-a.sb").read_text()
        handshake = (self.root / "handshake.txt").read_text()
        launch = shlex.split((self.root / "launch.txt").read_text())
        return output, card, profile.splitlines(), handshake, launch

    def test_default_spawn_denies_only_control_paths_and_routes_read_only_worker_through_posts(self):
        run_path = ".agents/sessions/runs/test/test-brain-a"
        omp_agent = self.home / ".omp/agent"
        omp_agent.mkdir(parents=True)
        (omp_agent / "config.yml").write_text("fixture: true\n")
        resolved_sockets = []
        for name in ("herdr.sock.agent", "herdr.sock", "herdr-client.sock"):
            target = self.root / name
            target.touch()
            (self.home / ".config/herdr" / name).symlink_to(target)
            resolved_sockets.append(f'(deny network-outbound (remote unix-socket (literal "{target}")))')
        self.env["PM_MONITOR_TTY"] = "/dev/ttys099"
        output, card, profile, handshake, launch = self.launch_fixture()
        for rule in (self.sock_deny, self.inbox_write_deny, *resolved_sockets,
                     '(deny file-read* (literal "/dev/ttys099"))',
                     '(deny file-write* (literal "/dev/ttys099"))',
                     r'(deny network-outbound (remote unix-socket (regex #"^/private/tmp/com\.apple\.launchd\.[^/]+/Listeners$")))',
                     f'(allow file-write* (subpath "{self.root}/{run_path}"))',
                     f'(deny file-write* (subpath "{self.root}"))',
                     f'(deny file-write* (subpath "{self.root}/.agents/sessions/runs/test/monitor"))'):
            self.assertIn(rule, profile)
        for rule in (self.inbox_allow, self.inbox_read_deny, '(deny file-write* (subpath "/"))',
                     f'(deny file-write* (subpath "{self.home}/.omp"))',
                     f'(deny file-write* (subpath "{self.home}/.pi"))',
                     f'(deny file-write* (subpath "{self.home}/.config/herdr"))'):
            self.assertNotIn(rule, profile)
        cache = self.home / "Library/Caches/carik-runs/test/test-brain-a"
        self.assertIn(f"TMPDIR={cache / 'tmp'}", launch)
        self.assertIn("CARIK_PEER_RUN=test", launch)
        self.assertFalse(any(arg.startswith(("PI_CODING_AGENT_DIR=", "XDG_STATE_HOME=", "XDG_CACHE_HOME="))
                             for arg in launch))
        self.assertFalse((cache / "engine-state/omp/config.yml").exists())
        for text in (card, handshake):
            self.assertIn(run_path + "/posts/", text)
            self.assertNotIn("report.sh", text)
        self.assertIn("doorbell-broker.py", card)
        self.assertIn("doorbell-broker.py", output)
        self.assertNotIn("record-report.sh", output)
        self.assertTrue((self.root / ".agents/sessions/runs/test/monitor").is_dir())

    def test_explicit_legacy_opt_in_keeps_legacy_reporting_but_denies_monitor_tty(self):
        self.env["PM_DENY_HERDR_SOCK"] = "0"
        self.env["PM_MONITOR_TTY"] = "/dev/ttys099"
        output, card, profile, handshake, _ = self.launch_fixture()
        self.assertNotIn(self.sock_deny, profile)
        self.assertNotIn(self.inbox_write_deny, profile)
        self.assertFalse(any("unix-socket" in rule for rule in profile))
        self.assertIn('(deny file-read* (literal "/dev/ttys099"))', profile)
        self.assertIn('(deny file-write* (literal "/dev/ttys099"))', profile)
        self.assertIn("report.sh", card)
        self.assertIn("report.sh", handshake)
        self.assertIn("record-report.sh --inbox", output)

    def test_explicit_floor_is_independent_of_reporting_mode(self):
        self.env.update(PM_SBPL_FLOOR="1", PM_MONITOR_TTY="/dev/ttys099")
        engine_state = self.home / "Library/Caches/carik-runs/test/test-brain-a/engine-state"
        for deny_socket, engine, config in (("0", "pi", "settings.json"), ("1", "omp", "config.yml")):
            with self.subTest(deny_socket=deny_socket):
                self.env["PM_DENY_HERDR_SOCK"] = deny_socket
                source = self.home / f".{engine}/agent"
                source.mkdir(parents=True)
                (source / config).write_text("fixture\n")
                _, _, profile, _, launch = self.launch_fixture(engine)
                for rule in ('(deny file-write* (subpath "/"))',
                             f'(deny file-write* (subpath "{self.home}/.omp"))',
                             f'(deny file-write* (subpath "{self.home}/.pi"))',
                             '(deny file-read* (literal "/dev/ttys099"))',
                             '(deny file-write* (literal "/dev/ttys099"))'):
                    self.assertIn(rule, profile)
                self.assertEqual(self.sock_deny in profile, deny_socket == "1")
                self.assertEqual(self.inbox_read_deny in profile, deny_socket == "1")
                self.assertEqual(self.inbox_write_deny in profile, deny_socket == "1")
                self.assertEqual(self.inbox_allow in profile, deny_socket == "0")
                self.assertIn(f"TMPDIR={engine_state.parent / 'tmp'}", launch)
                self.assertIn(f"PI_CODING_AGENT_DIR={engine_state / engine}", launch)
                self.assertIn(f"XDG_STATE_HOME={engine_state / 'state'}", launch)
                self.assertIn(f"XDG_CACHE_HOME={engine_state / 'cache'}", launch)
                self.assertEqual((engine_state / engine / config).read_text(), "fixture\n")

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
