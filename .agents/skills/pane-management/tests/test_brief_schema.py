import importlib.util
import json
import pathlib
import subprocess
import tempfile
import unittest

SKILL_DIR = pathlib.Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_DIR / "scripts"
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
        "budget": {"posts": 12, "max_rounds": 4, "max_wall_seconds": 600},
        "enforcement_achieved": "tier1-sandbox",
        "git_delivery": "local_only",
    }


class TestBriefSchema(unittest.TestCase):
    def test_valid_goal_contract_passes(self) -> None:
        self.assertEqual(BS.validate_goal_contract(_valid_contract()), [])

    def test_goal_contract_requires_valid_git_delivery(self) -> None:
        missing = _valid_contract()
        missing.pop("git_delivery")
        self.assertTrue(any("git_delivery" in err for err in BS.validate_goal_contract(missing)))
        for bad in ("", "push", None, 123):
            invalid = _valid_contract()
            invalid["git_delivery"] = bad
            self.assertTrue(any("git_delivery" in err for err in BS.validate_goal_contract(invalid)))
        for ok in ("none", "local_only", "commit", "commit_and_push"):
            valid = _valid_contract()
            valid["git_delivery"] = ok
            self.assertEqual(BS.validate_goal_contract(valid), [])

    def test_git_delivery_none_rejected_when_brain_holds_git_effect(self) -> None:
        contract = _valid_contract()
        contract["git_delivery"] = "none"
        non_git_roster = {
            "prefix": "ng",
            "state_dir": ".agents/sessions/runs/ng/state",
            "monitor": {"write": [".agents/sessions/runs/ng/state/"]},
            "brains": [
                {
                    "id": "writer",
                    "engine": "omp",
                    "skills": ["brave"],
                    "objective": "Draft dossier",
                    "write": ["work/concept/"],
                    "effects": ["durable"],
                }
            ],
        }
        self.assertEqual(BS.validate_contract_against_roster(contract, non_git_roster), [])

        git_roster = json.loads(json.dumps(non_git_roster))
        git_roster["brains"].append(
            {
                "id": "committer",
                "engine": "omp",
                "skills": ["brave"],
                "objective": "Commit changes",
                "write": [".git/"],
                "effects": ["git"],
            }
        )
        errs = BS.validate_contract_against_roster(contract, git_roster)
        self.assertTrue(any("git_delivery='none'" in e and "committer" in e for e in errs), errs)

        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp) / "vault"
            manifest = root / ".agents" / "skills" / "manifest.json"
            manifest.parent.mkdir(parents=True, exist_ok=True)
            manifest.write_text(
                json.dumps({"schema_version": 1, "harness_owned": {"brave": {"publish_user": False}}}),
                encoding="utf-8",
            )
            rpath = pathlib.Path(tmp) / "roster.json"
            cpath = pathlib.Path(tmp) / "contract.json"
            rpath.write_text(json.dumps(git_roster), encoding="utf-8")
            cpath.write_text(json.dumps(contract), encoding="utf-8")
            out_dir = root / ".agents/sessions/runs/ng/state/briefs"
            res = subprocess.run(
                [
                    "python3",
                    "-B",
                    str(BRIEF_SCHEMA_PATH),
                    "--repo-root",
                    str(root),
                    "--render-briefs",
                    str(rpath),
                    "--contract",
                    str(cpath),
                    "--out-dir",
                    str(out_dir),
                    "--cwd",
                    str(root),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
            self.assertIn("git_delivery='none'", res.stderr)
            with self.assertRaises(ValueError):
                BS.render_roster_briefs(git_roster, out_dir=out_dir, cwd=str(root), contract=contract)

    def test_non_git_cache_write_rejects_existing_files_and_accepts_empty_or_missing_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vault = pathlib.Path(tmp).resolve()
            manifest = vault / ".agents" / "skills" / "manifest.json"
            manifest.parent.mkdir(parents=True, exist_ok=True)
            manifest.write_text(
                json.dumps({"schema_version": 1, "harness_owned": {"brave": {"publish_user": False}}}),
                encoding="utf-8",
            )
            (vault / "work/drafts").mkdir(parents=True)
            (vault / "work/drafts/existing.md").write_text("existing vault content\n", encoding="utf-8")
            (vault / ".empty-cache").mkdir()

            def _make_roster(cache_dir: str) -> dict:
                return {
                    "prefix": "ngc",
                    "state_dir": ".agents/sessions/runs/ngc/state",
                    "monitor": {"write": [".agents/sessions/runs/ngc/state/"]},
                    "brains": [
                        {
                            "id": "writer",
                            "engine": "omp",
                            "skills": ["brave"],
                            "objective": "Draft work",
                            "write": ["work/concept/"],
                            "cache_write": [cache_dir],
                            "effects": ["durable"],
                        }
                    ],
                }

            errs_existing = BS.validate_roster_extensions(_make_roster("work/drafts/"), repo_root=vault)
            self.assertTrue(
                any("existing vault files in a non-Git vault" in e for e in errs_existing),
                errs_existing,
            )
            self.assertEqual(BS.validate_roster_extensions(_make_roster(".empty-cache/"), repo_root=vault), [])
            self.assertEqual(BS.validate_roster_extensions(_make_roster(".missing-cache/"), repo_root=vault), [])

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

    def test_cli_validate_roster_and_render_briefs_enforce_skills_and_reject_legacy_roles(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fixture_root = pathlib.Path(tmp) / "fixture-vault"
            manifest_path = fixture_root / ".agents" / "skills" / "manifest.json"
            manifest_path.parent.mkdir(parents=True, exist_ok=True)
            manifest_path.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "harness_owned": {
                            "brave": {"publish_user": False},
                            "anti-sycophancy": {"publish_user": False},
                            "confidence": {"publish_user": False},
                            "branch-scope": {"publish_user": False},
                        },
                    }
                ),
                encoding="utf-8",
            )
            p = pathlib.Path(tmp) / "roster.json"
            valid_roster = {
                "prefix": "cvp",
                "state_dir": ".agents/sessions/runs/cvp/state",
                "monitor": {"write": [".agents/sessions/runs/cvp/state/"]},
                "allowed_global_skills": ["poteto-mode", "ponytail"],
                "write_envelope": ["work/research/**"],
                "max_expansions": 2,
                "enforcement_achieved": "tier1-sandbox",
                "budget": {"posts": 10, "max_rounds": 3, "max_wall_seconds": 300},
                "brains": [
                    {
                        "id": "brain-a",
                        "engine": "omp",
                        "skills": ["brave", "anti-sycophancy", "confidence", "poteto-mode", "ponytail"],
                        "objective": "Audit primary files",
                        "write": [],
                        "effects": [],
                    },
                    {
                        "id": "brain-git",
                        "engine": "omp",
                        "skills": ["brave", "branch-scope"],
                        "objective": "Commit approved public paths",
                        "write": [".git/"],
                        "effects": ["git"],
                    },
                ],
            }
            p.write_text(json.dumps(valid_roster), encoding="utf-8")
            ok = subprocess.run(
                [
                    "python3",
                    "-B",
                    str(BRIEF_SCHEMA_PATH),
                    "--repo-root",
                    str(fixture_root),
                    "--validate-roster",
                    str(p),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(ok.returncode, 0, ok.stderr)

            # Render Session Briefs into validated <repo_root>/<state_dir>/briefs and verify no legacy role/supervisor prose
            out_dir = fixture_root / ".agents/sessions/runs/cvp/state/briefs"
            render = subprocess.run(
                [
                    "python3",
                    "-B",
                    str(BRIEF_SCHEMA_PATH),
                    "--repo-root",
                    str(fixture_root),
                    "--render-briefs",
                    str(p),
                    "--out-dir",
                    str(out_dir),
                    "--cwd",
                    str(fixture_root),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(render.returncode, 0, render.stderr)

            # HIGH 5: Mismatched --out-dir must fail closed BEFORE mkdir
            bad_out = pathlib.Path(tmp) / "mismatched-briefs"
            bad_render = subprocess.run(
                [
                    "python3",
                    "-B",
                    str(BRIEF_SCHEMA_PATH),
                    "--repo-root",
                    str(fixture_root),
                    "--render-briefs",
                    str(p),
                    "--out-dir",
                    str(bad_out),
                    "--cwd",
                    str(fixture_root),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(bad_render.returncode, 2)
            self.assertFalse(bad_out.exists(), "mismatched --out-dir must fail before mkdir")

            # HIGH 5: '..' parent traversal in --out-dir must be rejected BEFORE normalization
            dotdot_out = fixture_root / ".agents/sessions/runs/cvp/state/briefs/../briefs"
            bad_dotdot = subprocess.run(
                [
                    "python3", "-B", str(BRIEF_SCHEMA_PATH),
                    "--repo-root", str(fixture_root),
                    "--render-briefs", str(p),
                    "--out-dir", str(dotdot_out),
                    "--cwd", str(fixture_root),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(bad_dotdot.returncode, 2)
            self.assertIn("parent traversal", bad_dotdot.stderr)

            # HIGH 5: Missing state_dir must fail closed
            no_sd = dict(valid_roster)
            no_sd.pop("state_dir")
            p_nosd = pathlib.Path(tmp) / "nosd.json"
            p_nosd.write_text(json.dumps(no_sd), encoding="utf-8")
            bad_nosd = subprocess.run(
                ["python3", "-B", str(BRIEF_SCHEMA_PATH), "--repo-root", str(fixture_root), "--validate-roster", str(p_nosd)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(bad_nosd.returncode, 2)
            self.assertIn("state_dir", bad_nosd.stderr)

            # HIGH 5: Symlinked briefs/ directory must fail closed before writing
            sym_root = pathlib.Path(tmp) / "sym-repo"
            (sym_root / ".agents/skills").mkdir(parents=True)
            (sym_root / ".agents/skills/manifest.json").write_text(
                (fixture_root / ".agents/skills/manifest.json").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            mem_target = sym_root / ".agents/memory/hijack"
            mem_target.mkdir(parents=True)
            sym_state = sym_root / ".agents/sessions/runs/cvp/state"
            sym_state.mkdir(parents=True)
            (sym_state / "briefs").symlink_to(mem_target)
            bad_sym = subprocess.run(
                [
                    "python3", "-B", str(BRIEF_SCHEMA_PATH),
                    "--repo-root", str(sym_root),
                    "--render-briefs", str(p),
                    "--out-dir", str(sym_state / "briefs"),
                    "--cwd", str(sym_root),
                ],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(bad_sym.returncode, 2)
            self.assertIn("symlink", bad_sym.stderr)
            self.assertEqual(list(mem_target.iterdir()), [], "symlinked briefs/ must never be written")
            md = (out_dir / "cvp-brain-a.md").read_text(encoding="utf-8")
            self.assertIn("# Session Brief: cvp-brain-a", md)
            self.assertIn("`brave`", md)
            self.assertIn("`anti-sycophancy`", md)
            self.assertIn("`poteto-mode`", md)
            self.assertNotIn("Role card", md)
            self.assertNotIn("sub-agent", md)
            self.assertNotIn("Your supervisor is", md)
            brief_json = json.loads((out_dir / "cvp-brain-git.json").read_text(encoding="utf-8"))
            self.assertEqual(brief_json["risk_class"], "R3")
            self.assertEqual(brief_json["skills"], ["brave", "branch-scope"])

            # Reject .agents/memory/ as state_dir or monitor.write (DEBT-0009)
            bad_mem_roster = dict(valid_roster)
            bad_mem_roster["state_dir"] = ".agents/memory/cvp"
            bad_mem_roster["monitor"] = {"write": [".agents/memory/cvp/"]}
            p.write_text(json.dumps(bad_mem_roster), encoding="utf-8")
            bad_mem = subprocess.run(
                ["python3", "-B", str(BRIEF_SCHEMA_PATH), "--repo-root", str(fixture_root), "--validate-roster", str(p)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(bad_mem.returncode, 0)
            self.assertIn(".agents/memory/", bad_mem.stderr)

            # Reject legacy supervisor/agents/role schema
            p.write_text(
                json.dumps(
                    {
                        "supervisor": {"write": [".agents/memory/cvp/"]},
                        "agents": [{"role": "worker", "write": []}],
                    }
                ),
                encoding="utf-8",
            )
            bad_legacy = subprocess.run(
                ["python3", "-B", str(BRIEF_SCHEMA_PATH), "--repo-root", str(fixture_root), "--validate-roster", str(p)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(bad_legacy.returncode, 0)
            self.assertIn("legacy", bad_legacy.stderr)

            # Reject missing skills, missing mandatory brave, unknown skills, and EPHEMERAL skills
            for bad_skills, expected_substr in (
                ([], "non-empty"),
                (["confidence"], "brave"),
                (["brave", "nonexistent-skill-xyz"], "not in .agents/skills/manifest.json"),
                (["brave", "ephemeral-scratch"], "EPHEMERAL"),
            ):
                bad_roster = json.loads(json.dumps(valid_roster))
                bad_roster["brains"][0]["skills"] = bad_skills
                p.write_text(json.dumps(bad_roster), encoding="utf-8")
                res = subprocess.run(
                    ["python3", "-B", str(BRIEF_SCHEMA_PATH), "--repo-root", str(fixture_root), "--validate-roster", str(p)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertNotEqual(res.returncode, 0, f"expected rejection for skills={bad_skills}")
                self.assertIn(expected_substr, res.stderr, f"expected {expected_substr!r} in stderr for skills={bad_skills}")

            # Multi-brain roster where only second brain omits brave must reject specifically on brain-git
            bad_second = json.loads(json.dumps(valid_roster))
            bad_second["brains"][1]["skills"] = ["branch-scope"]
            p.write_text(json.dumps(bad_second), encoding="utf-8")
            res_second = subprocess.run(
                ["python3", "-B", str(BRIEF_SCHEMA_PATH), "--repo-root", str(fixture_root), "--validate-roster", str(p)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(res_second.returncode, 0)
            self.assertIn("brain-git", res_second.stderr)
            self.assertIn("brave", res_second.stderr)

            # Without manifest.json, missing brave is still rejected fail-closed
            no_manifest_root = pathlib.Path(tmp) / "no-manifest-vault"
            no_manifest_root.mkdir()
            res_no_manifest = subprocess.run(
                ["python3", "-B", str(BRIEF_SCHEMA_PATH), "--repo-root", str(no_manifest_root), "--validate-roster", str(p)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(res_no_manifest.returncode, 0)
            self.assertIn("brave", res_no_manifest.stderr)

            # Partial manifest omitting brave still fails closed unconditionally
            self.assertTrue(
                any(
                    "brave" in e
                    for e in BS.validate_skills(["branch-scope"], owner="test", manifest_skills={"branch-scope"})
                )
            )
            partial_root = pathlib.Path(tmp) / "partial-manifest-vault"
            partial_manifest = partial_root / ".agents" / "skills" / "manifest.json"
            partial_manifest.parent.mkdir(parents=True, exist_ok=True)
            partial_manifest.write_text(
                json.dumps({"schema_version": 1, "harness_owned": {"branch-scope": {"publish_user": False}}}),
                encoding="utf-8",
            )
            res_partial = subprocess.run(
                ["python3", "-B", str(BRIEF_SCHEMA_PATH), "--repo-root", str(partial_root), "--validate-roster", str(p)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(res_partial.returncode, 0)
            self.assertIn("brave", res_partial.stderr)

            # Reject case-folded APFS .GIT/ write without git effect
            bad_git = json.loads(json.dumps(valid_roster))
            bad_git["brains"][0]["write"] = [".GIT/"]
            p.write_text(json.dumps(bad_git), encoding="utf-8")
            bad_git_res = subprocess.run(
                ["python3", "-B", str(BRIEF_SCHEMA_PATH), "--repo-root", str(fixture_root), "--validate-roster", str(p)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(bad_git_res.returncode, 0)

            # Reject bad write_envelope
            bad_env = json.loads(json.dumps(valid_roster))
            bad_env["write_envelope"] = [".agents/**"]
            p.write_text(json.dumps(bad_env), encoding="utf-8")
            bad = subprocess.run(
                ["python3", "-B", str(BRIEF_SCHEMA_PATH), "--repo-root", str(fixture_root), "--validate-roster", str(p)],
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
