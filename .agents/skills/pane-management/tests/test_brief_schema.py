import importlib.util
import json
import pathlib
import subprocess
import tempfile
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[4]
SCRIPTS_DIR = REPO_ROOT / ".agents" / "skills" / "pane-management" / "scripts"
BRIEF_SCHEMA_PATH = SCRIPTS_DIR / "brief-schema.py"
SPAWN_TEAM_PATH = SCRIPTS_DIR / "spawn-team.sh"


def _load_brief_schema():
    spec = importlib.util.spec_from_file_location("brief_schema", BRIEF_SCHEMA_PATH)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


BS = _load_brief_schema()


def _valid_contract() -> dict:
    return {
        "objective": "Implement M1 schema validation",
        "completion_condition": "All unit tests pass",
        "evaluator": {"kind": "script", "check": "python3 -B -m unittest"},
        "out_of_scope": "No Wave 3 changes",
        "ultimate_goal": "Enforce Goal Contract mechanically",
        "write_envelope": ["work/research/**", "docs/notes/*.md"],
        "max_expansions": 3,
        "max_risk_class": "R2",
        "budget": {"max_rounds": 4, "max_wall_seconds": 600},
        "enforcement_achieved": "tier1-sandbox",
    }


class TestBriefSchema(unittest.TestCase):
    def test_valid_goal_contract_passes(self) -> None:
        self.assertEqual(BS.validate_goal_contract(_valid_contract()), [])

    def test_write_envelope_rejects_root_glob_protected_and_ancestors(self) -> None:
        for bad in (
            ["**"],
            ["*/**"],
            [".git/**"],
            [".agents/**"],
            [".agents/sessions/**"],
            [".agents/sessions/runs/**"],
            [".agents/sessions/pane-runs/**"],
            ["scripts/**"],
            ["Scripts/**"],
            ["profiles/**"],
            ["work/build/carik-source/**"],
            ["work/Build/**"],
            ["SCOPE.md"],
            ["scope.md"],
            ["agents.md"],
            ["WORKFLOW.md"],
            [".claude/**"],
            [".env.local"],
            [".envrc"],
        ):
            errs = BS.validate_write_envelope(bad)
            self.assertTrue(errs, f"expected write_envelope rejection for {bad}")
        self.assertTrue(BS.is_protected_path("work/Build/carik-source/AGENTS.md"))
        self.assertTrue(BS.is_protected_path("agents.md"))
        self.assertFalse(BS.is_safe_rel_path("work/bad\x00name.md"))

    def test_risk_class_is_monitor_derived_and_ignores_declared_value(self) -> None:
        c = _valid_contract()
        # Own run dir excluded from risk derivation -> R0
        b0 = BS.build_session_brief(
            run_id="r1",
            brain="oracle",
            contract=c,
            write_set=[".agents/sessions/runs/r1/oracle/posts/1.md"],
            effects=[],
            declared_risk_class="R3",
        )
        self.assertEqual(b0["risk_class"], "R0")

        # Scratch only -> R1
        b1 = BS.build_session_brief(
            run_id="r1",
            brain="writer",
            contract=c,
            write_set=["work/scratch/tmp.md"],
            effects=["scratch"],
            declared_risk_class="R0",
        )
        self.assertEqual(b1["risk_class"], "R1")

        # Durable vault path -> R2 even if brain claims R0
        b2 = BS.build_session_brief(
            run_id="r1",
            brain="writer",
            contract=c,
            write_set=["work/research/intake.md"],
            effects=[],
            declared_risk_class="R0",
        )
        self.assertEqual(b2["risk_class"], "R2")

        # Network or .git -> R3
        b3 = BS.build_session_brief(
            run_id="r1",
            brain="integrator",
            contract=c,
            write_set=[".git/"],
            effects=["git"],
            declared_risk_class="R0",
        )
        self.assertEqual(b3["risk_class"], "R3")

    def test_cli_validate_roster_accepts_valid_and_rejects_bad_envelope(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = pathlib.Path(tmp) / "roster.json"
            p.write_text(
                json.dumps(
                    {
                        "write_envelope": ["work/research/**"],
                        "max_expansions": 2,
                        "enforcement_achieved": "tier1-sandbox",
                        "budget": {"max_rounds": 3, "max_wall_seconds": 300},
                        "agents": [{"role": "writer", "effects": ["durable"]}],
                    }
                ),
                encoding="utf-8",
            )
            ok = subprocess.run(
                ["python3", "-B", str(BRIEF_SCHEMA_PATH), "--validate-roster", str(p)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(ok.returncode, 0, ok.stderr)

            p.write_text(json.dumps({"write_envelope": [".agents/**"], "agents": []}), encoding="utf-8")
            bad = subprocess.run(
                ["python3", "-B", str(BRIEF_SCHEMA_PATH), "--validate-roster", str(p)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(bad.returncode, 0)

    def test_spawn_team_invokes_brief_schema_validator(self) -> None:
        text = SPAWN_TEAM_PATH.read_text(encoding="utf-8")
        self.assertIn("brief-schema.py", text)
        self.assertIn("--validate-roster", text)


if __name__ == "__main__":
    unittest.main()
