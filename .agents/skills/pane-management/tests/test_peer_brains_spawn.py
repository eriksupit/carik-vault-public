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
        "objective": "Verify Peer-Brains Session + Skills spawn",
        "completion_condition": "All peer-brain spawn checks pass",
        "evaluator": {"kind": "script", "check": "python3 -B -m unittest"},
        "out_of_scope": "No external network changes",
        "ultimate_goal": "Run skill-based peer brains cleanly",
        "write_envelope": ["work/research/**"],
        "max_expansions": 1,
        "max_risk_class": "R2",
        "budget": {"posts": 12, "max_rounds": 3, "max_wall_seconds": 300},
        "enforcement_achieved": "tier1-sandbox",
        "git_delivery": "local_only",
    }


def _make_stub_bin(root: pathlib.Path, engine: str = "omp") -> pathlib.Path:
    bin_dir = root / "bin"
    bin_dir.mkdir(exist_ok=True)
    for name, body in {
        "git": "exit 1\n",
        engine: "exit 0\n",
        "sandbox-exec": "exit 0\n",
        "herdr": """case "$1 $2" in
  'integration status') echo "$TEST_ENGINE: current" ;;
  'agent list') echo '{"result":{"agents":[]}}' ;;
  'pane split') echo '{"result":{"pane":{"pane_id":"p2"}}}' ;;
  'pane get') jq -n --arg cwd "$PWD" --arg engine "$TEST_ENGINE" '{result:{pane:{agent:$engine,agent_status:"idle",cwd:$cwd}}}' ;;
  'pane run') printf '%s\\n' "$4" > "$PWD/launch.txt" ;;
  'agent prompt') printf '%s\\n' "$4" > "$PWD/handshake.txt" ;;
esac
""",
    }.items():
        exe = bin_dir / name
        exe.write_text("#!/bin/bash\n" + body, encoding="utf-8")
        exe.chmod(0o700)
    return bin_dir


class TestPeerBrainsSpawn(unittest.TestCase):
    def test_spawn_rejects_legacy_role_and_skillless_rosters(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            bin_dir = _make_stub_bin(root)
            env = dict(os.environ, PATH=f"{bin_dir}:{os.environ['PATH']}", TEST_ENGINE="omp", HERDR_ENV="1", HERDR_PANE_ID="p1")
            for label, payload in (
                (
                    "legacy-role",
                    {
                        "prefix": "pb",
                        "state_dir": "records",
                        "supervisor": {"write": ["records/"]},
                        "agents": [{"role": "worker", "engine": "omp", "description": "Old role", "write": []}],
                    },
                ),
                (
                    "missing-skills",
                    {
                        "prefix": "pb",
                        "state_dir": "records",
                        "monitor": {"write": ["records/"]},
                        "brains": [{"id": "brain-a", "engine": "omp", "objective": "No skills", "write": []}],
                    },
                ),
            ):
                rpath = root / f"{label}.json"
                rpath.write_text(json.dumps(payload), encoding="utf-8")
                res = subprocess.run(
                    ["/bin/bash", str(SPAWN_SH), "--dry-run", str(rpath)],
                    cwd=root,
                    env=env,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(res.returncode, 2, f"expected rejection for {label}: {res.stdout}{res.stderr}")

    def test_spawn_enforces_approved_contract_and_renders_session_brief(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            home = root / "home"
            (home / ".config/herdr").mkdir(parents=True)
            (home / ".local/state").mkdir(parents=True)
            (home / "Library/Caches/carik-runs").mkdir(parents=True)
            bin_dir = _make_stub_bin(root)
            env = dict(
                os.environ,
                HOME=str(home),
                PATH=f"{bin_dir}:{os.environ['PATH']}",
                TEST_ENGINE="omp",
                HERDR_ENV="1",
                HERDR_PANE_ID="p1",
            )
            env.pop("PM_DENY_HERDR_SOCK", None)
            env.pop("PM_SBPL_FLOOR", None)

            contract_path = root / "contract.json"
            contract = _valid_contract()
            contract_path.write_text(json.dumps(contract), encoding="utf-8")

            roster_path = root / "roster.json"
            roster_path.write_text(
                json.dumps(
                    {
                        "prefix": "pb",
                        "state_dir": ".agents/sessions/runs/pb/state",
                        "monitor": {"write": [".agents/sessions/runs/pb/state/"]},
                        "allowed_global_skills": ["poteto-mode", "ponytail"],
                        "brains": [
                            {
                                "id": "brain-a",
                                "engine": "omp",
                                "skills": ["brave", "poteto-mode", "ponytail"],
                                "objective": "Audit runtime wiring",
                                "write": [],
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )

            # Unapproved contract must block spawn fail-closed
            blocked = subprocess.run(
                ["/bin/bash", str(SPAWN_SH), "--contract", str(contract_path), str(roster_path)],
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(blocked.returncode, 2)
            self.assertIn("not approved", blocked.stderr)

            # Approve contract in monitor ledger, then spawn succeeds
            mon = RM.ReferenceMonitor(root, "pb")
            _, digest = mon.submit_goal_contract(contract)
            mon.submit_owner_command(f"approve {digest}")

            ok = subprocess.run(
                ["/bin/bash", str(SPAWN_SH), "--contract", str(contract_path), str(roster_path)],
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(ok.returncode, 0, ok.stderr + ok.stdout)
            brief_md = (root / ".agents/sessions/runs/pb/state/briefs/pb-brain-a.md").read_text(encoding="utf-8")
            self.assertIn("# Session Brief: pb-brain-a", brief_md)
            self.assertIn("`poteto-mode`", brief_md)
            self.assertIn("`ponytail`", brief_md)
            self.assertNotIn("Role card", brief_md)
            self.assertNotIn("sub-agent", brief_md)
            self.assertNotIn("Your supervisor is", brief_md)
            self.assertFalse((root / ".agents/sessions/runs/pb/state/roles").exists())
            self.assertFalse((root / ".agents/memory").exists(), "new pane run must write nothing under .agents/memory/")

            handshake = (root / "handshake.txt").read_text(encoding="utf-8")
            self.assertIn("Session Brief", handshake)
            self.assertIn("brave, poteto-mode, ponytail", handshake)
            self.assertNotIn("role card", handshake.lower())

            # H6/R4: Project-hardened non-floor profile denies credentials & .config/gh on non-git brains
            sb_profile = (root / ".agents/sessions/runs/pb/state/sandbox/pb-brain-a.sb").read_text(encoding="utf-8")
            self.assertIn(".ssh", sb_profile)
            self.assertIn(".config/gh", sb_profile)
            self.assertIn("Library/LaunchAgents", sb_profile)
            self.assertNotIn(".config/gh/hosts.yml", sb_profile)

            # HIGH 5: Stale state_dir (run.env present) must be refused BEFORE contract consumption
            stale_reuse = subprocess.run(
                ["/bin/bash", str(SPAWN_SH), "--contract", str(contract_path), str(roster_path)],
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(stale_reuse.returncode, 2, stale_reuse.stderr + stale_reuse.stdout)
            self.assertIn("stale state_dir", stale_reuse.stderr)

            # P5-APPROVAL: stale pane-map.md alone also refused before contract consumption
            (root / ".agents/sessions/runs/pb/state/run.env").unlink()
            (root / ".agents/sessions/runs/pb/state/baseline.tsv").unlink()
            stale_map_only = subprocess.run(
                ["/bin/bash", str(SPAWN_SH), "--contract", str(contract_path), str(roster_path)],
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(stale_map_only.returncode, 2, stale_map_only.stderr + stale_map_only.stdout)
            self.assertIn("pane-map.md", stale_map_only.stderr)

            # P5-APPROVAL: one-shot contract consumption rejects replay on clean state_dir
            (root / ".agents/sessions/runs/pb/state/pane-map.md").unlink()
            # HIGH 5: symlinked state/roster.json in stdin mode must be refused before contract consumption
            outside_target = root / "outside-roster.json"
            outside_target.write_text("ORIGINAL\n", encoding="utf-8")
            (root / ".agents/sessions/runs/pb/state/roster.json").symlink_to(outside_target)
            stdin_linked = subprocess.run(
                ["/bin/bash", str(SPAWN_SH), "--contract", str(contract_path), "-"],
                input=roster_path.read_text(encoding="utf-8"),
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(stdin_linked.returncode, 2, stdin_linked.stderr + stdin_linked.stdout)
            self.assertIn("roster.json", stdin_linked.stderr)
            self.assertEqual(outside_target.read_text(encoding="utf-8"), "ORIGINAL\n")
            (root / ".agents/sessions/runs/pb/state/roster.json").unlink()

            replay = subprocess.run(
                ["/bin/bash", str(SPAWN_SH), "--contract", str(contract_path), str(roster_path)],
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(replay.returncode, 2, replay.stderr + replay.stdout)
            self.assertIn("already consumed", replay.stderr)

    def test_spawn_allows_agy_with_sbpl_floor_1_scoped_auth_and_rejects_invalid_floor_value(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            home = root / "home"
            (home / ".config/herdr").mkdir(parents=True)
            (home / ".local/state").mkdir(parents=True)
            (home / "Library/Caches/carik-runs").mkdir(parents=True)
            bin_dir = _make_stub_bin(root, engine="agy")
            (bin_dir / "agy").write_text(
                "#!/bin/bash\nif [ \"$1\" = \"models\" ]; then printf 'gemini-4-hydrogen-medium\\tHydrogen\\n'; fi\n",
                encoding="utf-8",
            )
            (bin_dir / "agy").chmod(0o700)
            (bin_dir / "herdr").write_text(
                """#!/bin/bash
case "$1 $2" in
  'integration status') echo "antigravity-cli: current" ;;
  'agent list') echo '{"result":{"agents":[]}}' ;;
  'pane split') echo '{"result":{"pane":{"pane_id":"p2"}}}' ;;
  'pane get') jq -n --arg cwd "$PWD" '{result:{pane:{agent:"agy",agent_status:"done",cwd:$cwd}}}' ;;
  'pane run') printf '%s\\n' "$4" > "$PWD/launch.txt" ;;
  'agent prompt') printf '%s\\n' "$4" > "$PWD/handshake.txt" ;;
esac
""",
                encoding="utf-8",
            )
            (bin_dir / "herdr").chmod(0o700)
            roster_path = root / "agy-roster.json"
            roster_path.write_text(
                json.dumps(
                    {
                        "prefix": "ag",
                        "state_dir": ".agents/sessions/runs/ag/state",
                        "monitor": {"write": [".agents/sessions/runs/ag/state/"]},
                        "allowed_global_skills": ["poteto-mode"],
                        "brains": [
                            {
                                "id": "brain-a",
                                "engine": "agy",
                                "skills": ["brave", "poteto-mode"],
                                "objective": "Verify agy floor scoped auth",
                                "write": [],
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            env = dict(
                os.environ,
                HOME=str(home),
                PATH=f"{bin_dir}:{os.environ['PATH']}",
                HERDR_ENV="1",
                HERDR_PANE_ID="p1",
                PM_SBPL_FLOOR="1",
            )
            res_dry = subprocess.run(
                ["/bin/bash", str(SPAWN_SH), "--dry-run", str(roster_path)],
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res_dry.returncode, 0, res_dry.stdout + res_dry.stderr)

            res_live = subprocess.run(
                ["/bin/bash", str(SPAWN_SH), str(roster_path)],
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res_live.returncode, 0, res_live.stdout + res_live.stderr)
            prof_text = (root / ".agents/sessions/runs/ag/state/sandbox/ag-brain-a.sb").read_text(encoding="utf-8")
            self.assertIn('(deny file-write* (subpath "/"))', prof_text)
            self.assertIn(f'(allow file-read* (subpath "{home}/Library/Keychains"))', prof_text)
            self.assertIn('(allow mach-lookup (global-name "com.apple.SecurityServer")', prof_text)
            self.assertIn(f'(allow file-write* (subpath "{home}/.gemini/antigravity-cli"))', prof_text)

            env_bad = dict(env, PM_SBPL_FLOOR="2")
            res_bad = subprocess.run(
                ["/bin/bash", str(SPAWN_SH), "--dry-run", str(roster_path)],
                cwd=root,
                env=env_bad,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res_bad.returncode, 1)
            self.assertIn("PM_SBPL_FLOOR must be 0 or 1", res_bad.stderr)

    def test_spawn_rejects_memory_state_dir_before_mkdir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            bin_dir = _make_stub_bin(root)
            env = dict(os.environ, PATH=f"{bin_dir}:{os.environ['PATH']}", TEST_ENGINE="omp", HERDR_ENV="1", HERDR_PANE_ID="p1")
            rpath = root / "bad-mem-roster.json"
            rpath.write_text(
                json.dumps(
                    {
                        "prefix": "pb",
                        "state_dir": ".agents/memory/pb",
                        "monitor": {"write": [".agents/memory/pb/"]},
                        "allowed_global_skills": ["poteto-mode"],
                        "brains": [
                            {
                                "id": "brain-a",
                                "engine": "omp",
                                "skills": ["brave", "poteto-mode"],
                                "objective": "Reject memory state_dir",
                                "write": [],
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            res = subprocess.run(
                ["/bin/bash", str(SPAWN_SH), str(rpath)],
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
            self.assertIn(".agents/memory/", res.stderr)
            self.assertFalse((root / ".agents/memory").exists(), "spawn must reject before mkdir")

    def test_dry_run_parses_title_case_and_lowercase_omp_model_headers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            bin_dir = _make_stub_bin(root, engine="omp")
            (bin_dir / "omp").write_text(
                "#!/bin/bash\n"
                "if [ \"$1\" = models ]; then\n"
                "  cat <<'EOF'\n"
                "Anthropic (21)\n"
                "│ claude-opus-5-5            │    1M │    128K │ medium │ yes    │\n"
                "OpenAI Codex (9)\n"
                "│ gpt-6.2-sol                │  500K │    128K │ medium │ yes    │\n"
                "legacy-provider (1)\n"
                "│ legacy-model               │  128K │     32K │ low    │ no     │\n"
                "EOF\n"
                "fi\n",
                encoding="utf-8",
            )
            (bin_dir / "omp").chmod(0o700)
            env = dict(os.environ, PATH=f"{bin_dir}:{os.environ['PATH']}", TEST_ENGINE="omp", HERDR_ENV="1", HERDR_PANE_ID="p1")
            rpath = root / "omp-titlecase-roster.json"
            rpath.write_text(
                json.dumps(
                    {
                        "prefix": "pb",
                        "state_dir": ".agents/sessions/runs/pb/state",
                        "monitor": {"write": [".agents/sessions/runs/pb/state/"]},
                        "allowed_global_skills": ["poteto-mode"],
                        "brains": [
                            {
                                "id": "a",
                                "engine": "omp",
                                "model": "anthropic/claude-opus-5-5:medium",
                                "skills": ["brave", "poteto-mode"],
                                "objective": "Title-case single-word provider",
                                "write": [],
                            },
                            {
                                "id": "b",
                                "engine": "omp",
                                "model": "openai-codex/gpt-6.2-sol:medium",
                                "skills": ["brave", "poteto-mode"],
                                "objective": "Title-case multi-word provider",
                                "write": [],
                            },
                            {
                                "id": "c",
                                "engine": "omp",
                                "model": "legacy-provider/legacy-model:low",
                                "skills": ["brave", "poteto-mode"],
                                "objective": "Legacy lowercase provider",
                                "write": [],
                            },
                        ],
                    }
                ),
                encoding="utf-8",
            )
            res = subprocess.run(
                ["/bin/bash", str(SPAWN_SH), "--dry-run", str(rpath)],
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("ROSTER OK (dry-run)", res.stdout)

    def test_run_start_supports_spawn_flag_and_zero_legacy_role_card_text(self) -> None:
        run_start_text = RUN_START_SH.read_text(encoding="utf-8")
        self.assertIn("--spawn", run_start_text)
        self.assertIn("--contract", run_start_text)
        self.assertIn("roster_prefix", run_start_text)
        spawn_text = SPAWN_SH.read_text(encoding="utf-8")
        self.assertNotIn("# Role card:", spawn_text)
        self.assertNotIn("Your supervisor is", spawn_text)
        self.assertNotIn("a sub-agent in the multi-pane team", spawn_text)


if __name__ == "__main__":
    unittest.main()
