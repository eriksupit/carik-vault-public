"""Stubbed-herdr behavior tests for Wave A hardening (P1, P2, P3).

Run: python3 -B -m unittest .agents/skills/pane-management/tests/test_p1_p2_p3_spawn_hardening.py -v
"""
from __future__ import annotations

import importlib.util
import json
import os
import pathlib
import subprocess
import tempfile
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[4]
SKILL_DIR = REPO_ROOT / ".agents" / "skills" / "pane-management"
SCRIPTS_DIR = SKILL_DIR / "scripts"
SPAWN_SH = SCRIPTS_DIR / "spawn-team.sh"
TEARDOWN_SH = SCRIPTS_DIR / "teardown-team.sh"
RUN_START_SH = SCRIPTS_DIR / "run-start.sh"
MONITOR_PY = SCRIPTS_DIR / "reference-monitor.py"


def _load_monitor():
    spec = importlib.util.spec_from_file_location("reference_monitor", MONITOR_PY)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


RM = _load_monitor()


def _valid_contract() -> dict:
    return {
        "objective": "Verify Wave A P1/P2/P3 spawn hardening",
        "completion_condition": "All P1, P2, and P3 checks pass",
        "evaluator": {"kind": "script", "check": "python3 -B -m unittest"},
        "out_of_scope": "No external network or host changes",
        "ultimate_goal": "Harden Tier 1 Peer-Brains spawn, approval, and teardown",
        "write_envelope": ["work/research/**"],
        "max_expansions": 1,
        "max_risk_class": "R2",
        "budget": {"posts": 12, "max_rounds": 3, "max_wall_seconds": 300},
        "enforcement_achieved": "tier1-sandbox",
        "git_delivery": "local_only",
    }


def _make_stub_bin(
    root: pathlib.Path,
    *,
    engines: tuple[str, ...] = ("omp", "agy"),
    sandbox_body: str = 'if [ "$1" = "-f" ]; then shift 2; fi; exec "$@"\n',
    git_repo: bool = False,
    fail_split_on: int = 0,
    extra_panes_json: str = "[]",
    extra_tabs_json: str = "[]",
) -> pathlib.Path:
    bin_dir = root / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    counter_file = root / ".split_count"
    counter_file.write_text("0\n", encoding="utf-8")
    herdr_log = root / "herdr.log"

    if not git_repo:
        git_body = "exit 1\n"
    else:
        git_body = """case "$1 $2" in
  'rev-parse --show-toplevel') echo "$PWD" ;;
  'rev-parse --absolute-git-dir') echo "$PWD/.git" ;;
  'rev-parse --git-common-dir') echo "$PWD/.git" ;;
  'rev-parse HEAD') echo "deadbeef" ;;
  'status '*) exit 0 ;;
  *) exit 0 ;;
esac
"""
    (bin_dir / "git").write_text("#!/bin/bash\n" + git_body, encoding="utf-8")
    (bin_dir / "git").chmod(0o700)

    for eng in engines:
        if eng == "agy":
            body = """if [ "$1" = "models" ]; then
  printf 'gemini-4-hydrogen-medium\\tGemini 4 Hydrogen\\n'
  exit 0
fi
exit 0
"""
        else:
            body = "exit 0\n"
        (bin_dir / eng).write_text("#!/bin/bash\n" + body, encoding="utf-8")
        (bin_dir / eng).chmod(0o700)

    (bin_dir / "sandbox-exec").write_text("#!/bin/bash\n" + sandbox_body, encoding="utf-8")
    (bin_dir / "sandbox-exec").chmod(0o700)

    herdr_body = f"""#!/bin/bash
printf '%s\\n' "$*" >> "{herdr_log}"
case "$1 $2" in
  'integration status')
    echo "omp: current"
    echo "pi: current"
    echo "antigravity-cli: current"
    ;;
  'agent list')
    echo '{{"result":{{"agents":[]}}}}'
    ;;
  'pane split')
    n=$(cat "{counter_file}")
    n=$((n + 1))
    echo "$n" > "{counter_file}"
    if [ "{fail_split_on}" -gt 0 ] && [ "$n" -eq "{fail_split_on}" ]; then
      echo "simulated split failure on #$n" >&2
      exit 1
    fi
    echo '{{"result":{{"pane":{{"pane_id":"p-split-'"$n"'"}}}}}}'
    ;;
  'tab create')
    echo '{{"result":{{"tab":{{"tab_id":"t-2"}},"root_pane":{{"pane_id":"p-tab2-root"}}}}}}'
    ;;
  'pane get')
    eng="${{TEST_ENGINE:-omp}}"
    jq -n --arg cwd "$PWD" --arg engine "$eng" '{{result:{{pane:{{agent:$engine,agent_status:"idle",cwd:$cwd}}}}}}'
    ;;
  'pane run')
    printf '%s\\n' "$4" >> "$PWD/launch.log"
    ;;
  'agent prompt')
    printf '%s\\n' "$4" >> "$PWD/handshake.log"
    ;;
  'pane list')
    printf '{{"result":{{"panes":%s}}}}\\n' '{extra_panes_json}'
    ;;
  'tab list')
    printf '{{"result":{{"tabs":%s}}}}\\n' '{extra_tabs_json}'
    ;;
  *)
    exit 0
    ;;
esac
"""
    (bin_dir / "herdr").write_text(herdr_body, encoding="utf-8")
    (bin_dir / "herdr").chmod(0o700)
    return bin_dir


class TestWaveAP1P2P3Hardening(unittest.TestCase):
    def _base_env(self, root: pathlib.Path, bin_dir: pathlib.Path, **extra: str) -> dict[str, str]:
        home = root / "home"
        (home / ".config/herdr").mkdir(parents=True, exist_ok=True)
        (home / ".local/state").mkdir(parents=True, exist_ok=True)
        (home / "Library/Caches/carik-runs").mkdir(parents=True, exist_ok=True)
        env = dict(
            os.environ,
            HOME=str(home),
            PATH=f"{bin_dir}:{os.environ['PATH']}",
            HERDR_ENV="1",
            HERDR_PANE_ID="p-anchor",
            HERDR_WORKSPACE_ID="ws-1",
            PM_LAUNCH_AWAIT_LOOPS="3",
        )
        env.update(extra)
        env.pop("PM_SBPL_FLOOR", None)
        return env

    # ---------- P1 Tests ----------
    def test_p1_dry_run_warns_when_git_brain_uses_agy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            (root / ".git" / "objects").mkdir(parents=True)
            bin_dir = _make_stub_bin(root, git_repo=True)
            roster = root / "roster.json"
            roster.write_text(
                json.dumps(
                    {
                        "prefix": "p1warn",
                        "state_dir": ".agents/sessions/runs/p1warn/state",
                        "monitor": {"write": [".agents/sessions/runs/p1warn/state/"]},
                        "allowed_global_skills": ["poteto-mode"],
                        "brains": [
                            {
                                "id": "git-agy",
                                "engine": "agy",
                                "skills": ["brave", "poteto-mode"],
                                "objective": "Manage git branch",
                                "write": [".git/"],
                                "effects": ["git"],
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            res = subprocess.run(
                ["/bin/bash", str(SPAWN_SH), "--dry-run", str(roster)],
                cwd=root,
                env=self._base_env(root, bin_dir),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            combined = res.stdout + res.stderr
            self.assertIn("WARNING", combined)
            self.assertIn("agy", combined)
            self.assertIn("git", combined)

    def test_p1_git_write_probe_fails_closed_as_not_ready_git_write_denied(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            # Keep a sentinel index.lock to verify probe never clobbers real .git/index.lock
            (root / ".git" / "index.lock").write_text("REAL-LOCK", encoding="utf-8")

            # Simulate sandbox-exec denying the brain's SBPL profile (-f ... /bin/sh) during the .git write probe
            bin_dir = _make_stub_bin(
                root,
                git_repo=True,
                sandbox_body='if [ "$1" = "-f" ] && [ "$3" = "/bin/sh" ]; then exit 1; fi; shift 2; exec "$@"\n',
            )
            roster = root / "roster.json"
            roster.write_text(
                json.dumps(
                    {
                        "prefix": "p1deny",
                        "state_dir": ".agents/sessions/runs/p1deny/state",
                        "monitor": {"write": [".agents/sessions/runs/p1deny/state/"]},
                        "allowed_global_skills": ["poteto-mode"],
                        "brains": [
                            {
                                "id": "git-brain",
                                "engine": "omp",
                                "skills": ["brave", "poteto-mode"],
                                "objective": "Commit changes",
                                "write": [".git/"],
                                "effects": ["git"],
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            res = subprocess.run(
                ["/bin/bash", str(SPAWN_SH), str(roster)],
                cwd=root,
                env=self._base_env(root, bin_dir, TEST_ENGINE="omp"),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 3, res.stdout + res.stderr)
            self.assertIn("launch=not_ready:git_write_denied", res.stdout)
            self.assertNotIn("launch=verified", res.stdout)
            self.assertEqual((root / ".git" / "index.lock").read_text(encoding="utf-8"), "REAL-LOCK")
            self.assertFalse((root / "handshake.log").exists(), "denied git brain must not receive handshake")

    def test_p1_git_write_probe_passes_and_cleans_up_probe_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            (root / ".git" / "index.lock").write_text("REAL-LOCK", encoding="utf-8")
            bin_dir = _make_stub_bin(root, git_repo=True)
            roster = root / "roster.json"
            roster.write_text(
                json.dumps(
                    {
                        "prefix": "p1ok",
                        "state_dir": ".agents/sessions/runs/p1ok/state",
                        "monitor": {"write": [".agents/sessions/runs/p1ok/state/"]},
                        "allowed_global_skills": ["poteto-mode"],
                        "brains": [
                            {
                                "id": "git-brain",
                                "engine": "omp",
                                "skills": ["brave", "poteto-mode"],
                                "objective": "Commit changes",
                                "write": [".git/"],
                                "effects": ["git"],
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            res = subprocess.run(
                ["/bin/bash", str(SPAWN_SH), str(roster)],
                cwd=root,
                env=self._base_env(root, bin_dir, TEST_ENGINE="omp"),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("launch=verified", res.stdout)
            self.assertEqual((root / ".git" / "index.lock").read_text(encoding="utf-8"), "REAL-LOCK")
            leftovers = list((root / ".git" / "objects").glob(".pm-git-probe*"))
            self.assertEqual(leftovers, [])

    # ---------- P2 Tests ----------
    def test_p2_spawn_lock_rejects_live_pid_and_recovers_dead_pid(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            bin_dir = _make_stub_bin(root)
            roster = root / "roster.json"
            roster.write_text(
                json.dumps(
                    {
                        "prefix": "p2lock",
                        "state_dir": ".agents/sessions/runs/p2lock/state",
                        "monitor": {"write": [".agents/sessions/runs/p2lock/state/"]},
                        "allowed_global_skills": ["poteto-mode"],
                        "brains": [
                            {
                                "id": "brain-a",
                                "engine": "omp",
                                "skills": ["brave", "poteto-mode"],
                                "objective": "Test lock",
                                "write": [],
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            lock_dir = root / ".agents/sessions/runs/p2lock/state" / ".spawn.lock"
            lock_dir.mkdir(parents=True)
            # Live PID (current test process) -> MUST reject without creating any panes or removing lock
            (lock_dir / "pid").write_text(f"{os.getpid()}\n", encoding="utf-8")
            rej = subprocess.run(
                ["/bin/bash", str(SPAWN_SH), str(roster)],
                cwd=root,
                env=self._base_env(root, bin_dir),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(rej.returncode, 0, rej.stdout + rej.stderr)
            self.assertIn("lock", (rej.stdout + rej.stderr).lower())
            self.assertTrue(lock_dir.is_dir(), "rejected concurrent spawn must not delete live holder's lock")
            log_text = (root / "herdr.log").read_text(encoding="utf-8") if (root / "herdr.log").exists() else ""
            self.assertNotIn("pane split", log_text)

            # Dry-run MUST NOT be blocked by or remove the live lock
            dry = subprocess.run(
                ["/bin/bash", str(SPAWN_SH), "--dry-run", str(roster)],
                cwd=root,
                env=self._base_env(root, bin_dir),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(dry.returncode, 0, dry.stdout + dry.stderr)
            self.assertTrue(lock_dir.is_dir())

            # Dead PID -> MUST recover stale lock, succeed, and clean up lock on EXIT
            (lock_dir / "pid").write_text("999999\n", encoding="utf-8")
            ok = subprocess.run(
                ["/bin/bash", str(SPAWN_SH), str(roster)],
                cwd=root,
                env=self._base_env(root, bin_dir),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
            self.assertFalse(lock_dir.exists(), "lock must be removed on EXIT")

    def test_p2_abort_during_layout_closes_all_created_panes_and_tabs_and_releases_lock(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            # 6 brains -> 4 splits on tab 1 + tab 2 create + 1 split on tab 2; fail on split #5 (tab 2 split)
            bin_dir = _make_stub_bin(root, fail_split_on=5)
            roster = root / "roster.json"
            roster.write_text(
                json.dumps(
                    {
                        "prefix": "p2abort",
                        "state_dir": ".agents/sessions/runs/p2abort/state",
                        "monitor": {"write": [".agents/sessions/runs/p2abort/state/"]},
                        "allowed_global_skills": ["poteto-mode"],
                        "brains": [
                            {
                                "id": f"b{i}",
                                "engine": "omp",
                                "skills": ["brave", "poteto-mode"],
                                "objective": f"Brain {i}",
                                "write": [],
                            }
                            for i in range(1, 7)
                        ],
                    }
                ),
                encoding="utf-8",
            )
            res = subprocess.run(
                ["/bin/bash", str(SPAWN_SH), str(roster)],
                cwd=root,
                env=self._base_env(root, bin_dir),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(res.returncode, 0)
            herdr_log = (root / "herdr.log").read_text(encoding="utf-8")
            for idx in range(1, 5):
                self.assertIn(f"pane close p-split-{idx}", herdr_log)
            self.assertIn("tab close t-2", herdr_log)
            self.assertFalse((root / ".agents/sessions/runs/p2abort/state" / ".spawn.lock").exists())

    def _closed_run(self, root, panes=(), tabs=()):
        bin_dir = _make_stub_bin(root, extra_panes_json=json.dumps(panes),
                                 extra_tabs_json=json.dumps(tabs))
        run = root / '.agents/sessions/runs/demo'
        for directory in ('monitor', 'demo-b1', 'demo-b2'):
            (run / directory).mkdir(parents=True)
        (root / 'roster.json').write_text(json.dumps({
            'prefix': 'demo', 'state_dir': '.agents/sessions/runs/demo/state',
            'brains': [{'id': 'b1'}, {'id': 'b2'}],
        }))
        spec = importlib.util.spec_from_file_location('closure_gate', SCRIPTS_DIR / 'closure-gate.py')
        assert spec and spec.loader
        gate_module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(gate_module)
        caches = root / 'Caches'
        (root / 'proof.txt').touch()
        gate = gate_module.ClosureGate(root, 'demo', max_rounds=2, cache_home=caches)
        for brain in ('demo-b1', 'demo-b2'):
            (caches / 'carik-runs/demo' / brain).mkdir(parents=True)
            gate.close(brain, {'state': 'DONE', 'dod_paths': ['proof.txt']},
                       write_set=[], effects=[], process_exited=True)
        self.assertTrue((run / 'monitor/terminal.flag').is_file())
        # ClosureGate currently registers every visible directory except monitor.
        (run / 'state').mkdir()
        (run / 'state/run.env').write_text('ANCHOR_PANE=a\nMONITOR_PANE=m\nTAB2=t2\n')
        return self._base_env(root, bin_dir, HERDR_PANE_ID='current')

    def _teardown(self, root, env):
        return subprocess.run(['/bin/bash', str(TEARDOWN_SH), 'roster.json'], cwd=root,
                              env=env, text=True, capture_output=True, check=True)

    def test_protected_tabs(self):
        for pane in ('a', 'm', 'current'):
            for tab in ('t2', 'fallback'):
                with self.subTest(pane=pane, tab=tab), tempfile.TemporaryDirectory() as tmp:
                    root = pathlib.Path(tmp).resolve()
                    env = self._closed_run(root, [{'pane_id': pane, 'tab_id': tab}],
                                           [{'tab_id': 'fallback', 'label': 'demo-team-2'}])
                    self._teardown(root, env)
                    self.assertNotIn('tab close ' + tab, (root / 'herdr.log').read_text())

    def test_closure_backed_git_locks(self):
        for case in ('stale', 'held', 'missing-terminal', 'no-lsof', 'no-flag', 'git-live', 'pane-live'):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                root = pathlib.Path(tmp).resolve()
                panes = [{'pane_id': 'b', 'label': 'demo-b1'}] if case == 'pane-live' else []
                env = self._closed_run(root, panes)
                monitor = root / '.agents/sessions/runs/demo/monitor'
                if case == 'missing-terminal':
                    ledger = monitor / 'closure-ledger.jsonl'
                    ledger.write_text(ledger.read_text().splitlines()[0] + '\n')
                if case == 'no-flag':
                    (monitor / 'terminal.flag').unlink()
                for name, rc in [('pgrep', int(case != 'git-live')),
                                 ('lsof', 127 if case == 'no-lsof' else int(case != 'held'))]:
                    stub = root / 'bin' / name
                    stub.write_text(f'#!/bin/bash\nexit {rc}\n')
                    stub.chmod(0o700)
                (root / '.git').mkdir()
                locks = [root / '.git' / name for name in ('index.lock', 'HEAD.lock')]
                for lock in locks:
                    lock.touch()
                result = self._teardown(root, env)
                for lock in locks:
                    self.assertEqual(lock.exists(), case != 'stale')
                    if case != 'stale':
                        self.assertIn('owner-action', result.stderr)
                        self.assertIn(f'rm .git/{lock.name}', result.stderr)

    def test_p2_teardown_closes_map_panes_plus_orphan_labeled_panes_and_tabs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            extra_panes = json.dumps(
                [
                    {"pane_id": "p-anchor", "label": "p2td-monitor", "tab_id": "t-main"},
                    {"pane_id": "p-mapped", "label": "p2td-b1"},
                    {"pane_id": "p-orphan-1", "label": "p2td-orphan"},
                    {"pane_id": "p-unrelated", "label": "other-b1"},
                ]
            )
            extra_tabs = json.dumps(
                [
                    {"tab_id": "t-2", "label": "p2td-team-2"},
                    {"tab_id": "t-unrelated", "label": "other-team-2"},
                ]
            )
            bin_dir = _make_stub_bin(root, extra_panes_json=extra_panes, extra_tabs_json=extra_tabs)
            roster = root / "roster.json"
            roster.write_text(
                json.dumps(
                    {
                        "prefix": "p2td",
                        "state_dir": ".agents/sessions/runs/p2td/state",
                        "monitor": {"write": [".agents/sessions/runs/p2td/state/"]},
                        "brains": [
                            {"id": "b1", "engine": "omp", "skills": ["brave", "poteto-mode"], "objective": "b1", "write": []},
                            {"id": "orphan", "engine": "omp", "skills": ["brave", "poteto-mode"], "objective": "orphan", "write": []},
                        ],
                    }
                ),
                encoding="utf-8",
            )
            (root / ".agents/sessions/runs/p2td/state").mkdir(parents=True, exist_ok=True)
            (root / ".agents/sessions/runs/p2td/state" / "run.env").write_text("MONITOR_PANE=p-anchor\nTAB2=t-2\nMONITOR_RENAMED=0\n", encoding="utf-8")
            (root / ".agents/sessions/runs/p2td/state" / "pane-map.md").write_text(
                "# p2td pane map\n\nGenerated\n\n| Brain | Pane |\n|---|---|\n| p2td-b1 | p-mapped |\n",
                encoding="utf-8",
            )
            res = subprocess.run(
                ["/bin/bash", str(TEARDOWN_SH), str(roster)],
                cwd=root,
                env=self._base_env(root, bin_dir),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            herdr_log = (root / "herdr.log").read_text(encoding="utf-8")
            self.assertIn("pane close p-mapped", herdr_log)
            self.assertIn("pane close p-orphan-1", herdr_log)
            self.assertNotIn("pane close p-anchor", herdr_log)
            self.assertNotIn("pane close p-unrelated", herdr_log)
            self.assertIn("tab close t-2", herdr_log)
            self.assertNotIn("tab close t-unrelated", herdr_log)

    def test_p2_teardown_preserves_sibling_prefix_runs_rt_wa_h1(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            extra_panes = json.dumps(
                [
                    {"pane_id": "p-mon", "label": "cvp-monitor", "tab_id": "t-main"},
                    {"pane_id": "p-a", "label": "cvp-brain-a"},
                    {"pane_id": "p-sibling-worker", "label": "cvp-live-brain-worker"},
                    {"pane_id": "p-sibling-mon", "label": "cvp-live-monitor"},
                    {"pane_id": "p-notes", "label": "cvp-notes"},
                ]
            )
            extra_tabs = json.dumps(
                [
                    {"tab_id": "t-cvp-2", "label": "cvp-team-2"},
                    {"tab_id": "t-cvp-live-2", "label": "cvp-live-team-2"},
                    {"tab_id": "t-cvp-other", "label": "cvp-team-3"},
                ]
            )
            bin_dir = _make_stub_bin(root, extra_panes_json=extra_panes, extra_tabs_json=extra_tabs)
            roster = root / "roster.json"
            roster.write_text(
                json.dumps(
                    {
                        "prefix": "cvp",
                        "state_dir": ".agents/sessions/runs/cvp/state",
                        "monitor": {"write": [".agents/sessions/runs/cvp/state/"]},
                        "brains": [
                            {"id": "brain-a", "engine": "omp", "skills": ["brave", "poteto-mode"], "objective": "a", "write": []},
                        ],
                    }
                ),
                encoding="utf-8",
            )
            (root / ".agents/sessions/runs/cvp/state").mkdir(parents=True, exist_ok=True)
            (root / ".agents/sessions/runs/cvp/state" / "run.env").write_text("ANCHOR_PANE=p-mon\nMONITOR_PANE=p-mon\nMONITOR_RENAMED=0\n", encoding="utf-8")
            (root / ".agents/sessions/runs/cvp/state" / "pane-map.md").write_text(
                "# cvp pane map\n\nGenerated\n\n| Brain | Pane |\n|---|---|\n| cvp-brain-a | p-a |\n",
                encoding="utf-8",
            )
            res = subprocess.run(
                ["/bin/bash", str(TEARDOWN_SH), str(roster)],
                cwd=root,
                env=self._base_env(root, bin_dir, HERDR_PANE_ID="p-mon"),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            herdr_log = (root / "herdr.log").read_text(encoding="utf-8")
            self.assertIn("pane close p-a", herdr_log)
            self.assertIn("tab close t-cvp-2", herdr_log)
            self.assertNotIn("pane close p-sibling-worker", herdr_log)
            self.assertNotIn("pane close p-sibling-mon", herdr_log)
            self.assertNotIn("pane close p-notes", herdr_log)
            self.assertNotIn("tab close t-cvp-live-2", herdr_log)
            self.assertNotIn("tab close t-cvp-other", herdr_log)

    def test_p2_teardown_from_non_anchor_or_unset_herdr_pane_preserves_monitor_rt_wa_m1(self) -> None:
        for mode, env_pane, run_env_text in (
            ("non-anchor-renamed", "p-other-pane", "ANCHOR_PANE=p-mon\nMONITOR_PANE=p-mon\nMONITOR_RENAMED=1\n"),
            ("unset-herdr-pane-renamed", None, "ANCHOR_PANE=p-mon\nMONITOR_PANE=p-mon\nMONITOR_RENAMED=1\n"),
            ("legacy-run-env-non-anchor", "p-other-pane", "MONITOR_PANE=p-mon\n"),
        ):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                root = pathlib.Path(tmp).resolve()
                extra_panes = json.dumps(
                    [
                        {"pane_id": "p-mon", "label": "m1td-monitor"},
                        {"pane_id": "p-b1", "label": "m1td-b1"},
                    ]
                )
                bin_dir = _make_stub_bin(root, extra_panes_json=extra_panes)
                roster = root / "roster.json"
                roster.write_text(
                    json.dumps(
                        {
                            "prefix": "m1td",
                            "state_dir": ".agents/sessions/runs/m1td/state",
                            "monitor": {"write": [".agents/sessions/runs/m1td/state/"]},
                            "brains": [
                                {"id": "b1", "engine": "omp", "skills": ["brave", "poteto-mode"], "objective": "b1", "write": []},
                            ],
                        }
                    ),
                    encoding="utf-8",
                )
                (root / ".agents/sessions/runs/m1td/state").mkdir(parents=True, exist_ok=True)
                (root / ".agents/sessions/runs/m1td/state" / "run.env").write_text(run_env_text, encoding="utf-8")
                (root / ".agents/sessions/runs/m1td/state" / "pane-map.md").write_text(
                    "# m1td pane map\n\nGenerated\n\n| Brain | Pane |\n|---|---|\n| m1td-b1 | p-b1 |\n",
                    encoding="utf-8",
                )
                env = self._base_env(root, bin_dir)
                if env_pane is None:
                    env.pop("HERDR_PANE_ID", None)
                else:
                    env["HERDR_PANE_ID"] = env_pane
                res = subprocess.run(
                    ["/bin/bash", str(TEARDOWN_SH), str(roster)],
                    cwd=root,
                    env=env,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
                herdr_log = (root / "herdr.log").read_text(encoding="utf-8")
                self.assertIn("pane close p-b1", herdr_log)
                self.assertNotIn("pane close p-mon", herdr_log)

    def test_p2_concurrent_stale_lock_takeover_allows_at_most_one_winner_rt_wa_m2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            bin_dir = _make_stub_bin(root)
            # Slow down pane split slightly so the winner holds the lock while the loser races stale recovery
            herdr_path = bin_dir / "herdr"
            herdr_path.write_text(
                herdr_path.read_text(encoding="utf-8").replace(
                    "'pane split')",
                    "'pane split')\n    sleep 0.5",
                ),
                encoding="utf-8",
            )
            herdr_path.chmod(0o700)
            roster = root / "roster.json"
            roster.write_text(
                json.dumps(
                    {
                        "prefix": "p2race",
                        "state_dir": ".agents/sessions/runs/p2race/state",
                        "monitor": {"write": [".agents/sessions/runs/p2race/state/"]},
                        "allowed_global_skills": ["poteto-mode"],
                        "brains": [
                            {"id": "brain-a", "engine": "omp", "skills": ["brave", "poteto-mode"], "objective": "race", "write": []},
                        ],
                    }
                ),
                encoding="utf-8",
            )
            lock_dir = root / ".agents/sessions/runs/p2race/state" / ".spawn.lock"
            lock_dir.mkdir(parents=True)
            (lock_dir / "pid").write_text("999999\n", encoding="utf-8")

            env = self._base_env(root, bin_dir)
            p1 = subprocess.Popen(
                ["/bin/bash", str(SPAWN_SH), str(roster)],
                cwd=root,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            p2 = subprocess.Popen(
                ["/bin/bash", str(SPAWN_SH), str(roster)],
                cwd=root,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            out1, err1 = p1.communicate(timeout=30)
            out2, err2 = p2.communicate(timeout=30)
            codes = [p1.returncode, p2.returncode]
            self.assertEqual(codes.count(0), 1, f"expected exactly 1 winner, got codes={codes}\n1: {out1}{err1}\n2: {out2}{err2}")
            self.assertFalse(lock_dir.exists(), "lock must be cleanly released after winner exits")

    # ---------- P3 Tests ----------
    def test_p3_run_start_approve_sha_fail_closed_and_non_interactive_success(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            # Stub sandbox-exec to succeed (simulating unsandboxed owner shell)
            bin_dir = _make_stub_bin(root, sandbox_body="exit 0\n")
            cpath = root / "contract.json"
            contract = _valid_contract()
            cpath.write_text(json.dumps(contract), encoding="utf-8")
            expected_sha = RM.render_approval_block("goal_contract", contract)[1]

            # 1. Without PM_DENY_HERDR_SOCK=1 -> rejected fail-closed
            env_no_deny = self._base_env(root, bin_dir, PM_DENY_HERDR_SOCK="0")
            r_no_deny = subprocess.run(
                ["/bin/bash", str(RUN_START_SH), "p3run", str(cpath), "--approve-sha", expected_sha],
                cwd=root,
                env=env_no_deny,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(r_no_deny.returncode, 0)
            self.assertIn("PM_DENY_HERDR_SOCK=1", r_no_deny.stderr)

            # 2. Wrong SHA -> rejected fail-closed, no approval in ledger
            env_ok = self._base_env(root, bin_dir, PM_DENY_HERDR_SOCK="1")
            r_bad_sha = subprocess.run(
                ["/bin/bash", str(RUN_START_SH), "p3run", str(cpath), "--approve-sha", "0" * 64],
                cwd=root,
                env=env_ok,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(r_bad_sha.returncode, 0)
            mon_check = RM.ReferenceMonitor(root, "p3run", replay_ledger=True)
            self.assertIsNone(mon_check.approved_contract_hash)

            # 3. Matching SHA with PM_DENY_HERDR_SOCK=1 (no stdin pipe needed) -> approved!
            r_ok = subprocess.run(
                ["/bin/bash", str(RUN_START_SH), "p3run", str(cpath), "--approve-sha", expected_sha],
                cwd=root,
                env=env_ok,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(r_ok.returncode, 0, r_ok.stdout + r_ok.stderr)
            mon_after = RM.ReferenceMonitor(root, "p3run", replay_ledger=True)
            self.assertEqual(mon_after.approved_contract_hash, expected_sha)

            # 4. Inside a sandbox (sandbox-exec fails) -> rejected fail-closed
            bin_sandboxed = _make_stub_bin(root / "sb", sandbox_body="exit 71\n")
            r_sb = subprocess.run(
                ["/bin/bash", str(RUN_START_SH), "p3run-sb", str(cpath), "--approve-sha", expected_sha],
                cwd=root,
                env=self._base_env(root, bin_sandboxed, PM_DENY_HERDR_SOCK="1"),
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(r_sb.returncode, 0)
            self.assertIn("inside a sandbox", r_sb.stderr)

    def test_p3_anchor_pane_and_no_phantom_monitor_by_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            bin_dir = _make_stub_bin(root)
            roster = root / "roster.json"
            roster.write_text(
                json.dumps(
                    {
                        "prefix": "p3anc",
                        "state_dir": ".agents/sessions/runs/p3anc/state",
                        "monitor": {"write": [".agents/sessions/runs/p3anc/state/"]},
                        "allowed_global_skills": ["poteto-mode"],
                        "brains": [
                            {
                                "id": "brain-a",
                                "engine": "omp",
                                "skills": ["brave", "poteto-mode"],
                                "objective": "Test anchor pane",
                                "write": [],
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            res = subprocess.run(
                ["/bin/bash", str(SPAWN_SH), "--anchor-pane", "p-explicit-anchor", str(roster)],
                cwd=root,
                env=self._base_env(root, bin_dir),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            herdr_log = (root / "herdr.log").read_text(encoding="utf-8")
            self.assertIn("pane split --pane p-explicit-anchor", herdr_log)
            self.assertNotIn("pane rename p-explicit-anchor", herdr_log)
            self.assertNotIn("agent rename p-explicit-anchor", herdr_log)
            self.assertNotIn("p3anc-monitor", herdr_log)
            run_env = (root / ".agents/sessions/runs/p3anc/state" / "run.env").read_text(encoding="utf-8")
            self.assertIn("ANCHOR_PANE=p-explicit-anchor", run_env)
            self.assertIn("MONITOR_RENAMED=0", run_env)


if __name__ == "__main__":
    unittest.main()
