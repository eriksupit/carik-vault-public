from __future__ import annotations

import copy
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import ontology_check


def _write(root: Path, rel: str, content: str) -> Path:
    target = root / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return target


def _make_session_assessment(
    rec_id: str,
    interface_id: str,
    capability_id: str,
    *,
    documented: str = "yes",
    observed: str = "yes",
    verified: str = "yes",
    available_now: str = "yes",
    authorized: str = "yes",
    version: str = "2.40.1",
) -> dict[str, object]:
    return {
        "id": rec_id,
        "kind": "assessment",
        "subject": {
            "interface": interface_id,
            "version": version,
            "platform": "sys:harness:platform:macos",
            "session": "2026-12-27-live-test",
        },
        "capability": capability_id,
        "assessments": {
            "documented": {"value": documented, "evidence": []},
            "observed": {"value": observed, "evidence": []},
            "verified": {"value": verified, "evidence": []},
            "available_now": {"value": available_now, "evidence": []},
            "authorized": {"value": authorized, "evidence": []},
        },
        "provenance": "observed_event",
        "review_status": "proposed",
        "approval_evidence": [],
    }


def _build_self_contained_vault(tmp_dir: Path) -> Path:
    shutil.copytree(REPO_ROOT / ".agents/ontology/system", tmp_dir / ".agents/ontology/system")
    shutil.copytree(
        REPO_ROOT / ".agents/skills",
        tmp_dir / ".agents/skills",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    _write(
        tmp_dir,
        "work/build/carik-manifest.json",
        (REPO_ROOT / "work/build/carik-manifest.json").read_text(encoding="utf-8"),
    )
    for root_gov in ("CARIK-CHARTER.md", "CREATIVE-LAW.md", "AGENTS.md", "WORKFLOW.md"):
        _write(tmp_dir, root_gov, (REPO_ROOT / root_gov).read_text(encoding="utf-8"))
    _write(
        tmp_dir,
        ".agents/Debt.md",
        "# Debt\n\n## DEBT-0015\n\nSwarm.\n\n## DEBT-0022\n\nTiers.\n\n## DEBT-0023\n\nRestate.\n",
    )
    _write(
        tmp_dir,
        ".agents/harness/claude-code.md",
        "# Harness Fit Record — claude-code\n\n## 4. Safety hooks\n\nObserved.\n",
    )
    _write(
        tmp_dir,
        ".agents/harness/claude-desktop-cowork.md",
        (
            "# Harness Fit Record — claude-desktop-cowork\n\n"
            "## 3. Subagent roles\n\nUnsupported.\n\n"
            "## 4. Safety hooks\n\nText-enforced.\n\n"
            "## 8. Toolchain\n\nLinux VM with Python.\n"
        ),
    )
    fixture_src = REPO_ROOT / "work/verification/debt-0011-stage1/fixtures/ws-harness-tc-h1-to-h7.yaml"
    if fixture_src.is_file():
        _write(
            tmp_dir,
            ".agents/ontology/workspace/harness/ws-harness-tc-h1-to-h7.yaml",
            fixture_src.read_text(encoding="utf-8"),
        )
    else:
        _write(
            tmp_dir,
            ".agents/ontology/workspace/harness/ws-harness-tc-h1-to-h7.yaml",
            (
                "schema_version: 1\n"
                "domain: harness\n"
                "scope: ws\n"
                "entities:\n"
                "  - id: ws:harness:capability:swarm-add\n"
                "    kind: capability\n"
                "    name: swarm add\n"
                "    provenance: observed_event\n"
                '    review_status: "proposed"\n'
                "    anchors:\n"
                '      - path: ".agents/Debt.md"\n'
                '        heading: "DEBT-0015"\n'
                "    approval_evidence: []\n"
                "  - id: ws:harness:capability:swarm-kill\n"
                "    kind: capability\n"
                "    name: swarm kill\n"
                "    provenance: observed_event\n"
                '    review_status: "proposed"\n'
                "    anchors:\n"
                '      - path: ".agents/Debt.md"\n'
                '        heading: "DEBT-0015"\n'
                "    approval_evidence: []\n"
                "assessments:\n"
                "  - id: ws:harness:assessment:tc-h2-codex-v0-9-verified-prior\n"
                "    kind: assessment\n"
                "    subject:\n"
                "      interface: sys:harness:interface:codex-cli\n"
                '      version: "codex-0.98.0"\n'
                "      platform: sys:harness:platform:macos\n"
                "    capability: sys:harness:capability:hook-sessionstart-firing\n"
                "    assessments:\n"
                '      documented: {value: "no", evidence: []}\n'
                '      observed: {value: "no", evidence: []}\n'
                '      verified: {value: "no", evidence: []}\n'
                '      available_now: {value: "unknown", evidence: []}\n'
                '      authorized: {value: "unknown", evidence: []}\n'
                "    provenance: observed_event\n"
                '    review_status: "proposed"\n'
                "    approval_evidence: []\n"
            ),
        )
    return tmp_dir


class TestStage1HarnessAcceptance(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.vault = _build_self_contained_vault(Path(self._tmp.name))
        self.records = ontology_check.load_ontology_records(self.vault)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_fixtures_pass_checker_in_self_contained_and_live_vaults(self) -> None:
        findings = ontology_check.check_ontology(self.vault, mode="factory")
        class_c = [f for f in findings if f.severity == "C"]
        self.assertEqual(class_c, [], class_c)

        fixture_path = REPO_ROOT / "work/verification/debt-0011-stage1/fixtures/ws-harness-tc-h1-to-h7.yaml"
        if (
            fixture_path.is_file()
            and (REPO_ROOT / ".agents/Debt.md").is_file()
            and (REPO_ROOT / ".agents/harness/claude-code.md").is_file()
            and (REPO_ROOT / ".agents/harness/claude-desktop-cowork.md").is_file()
        ):
            with tempfile.TemporaryDirectory() as live_ont_tmp:
                ont_dir = Path(live_ont_tmp)
                shutil.copytree(REPO_ROOT / ".agents/ontology/system", ont_dir / "system")
                ws_dir = ont_dir / "workspace/harness"
                ws_dir.mkdir(parents=True)
                shutil.copy2(fixture_path, ws_dir / fixture_path.name)
                live_findings = ontology_check.check_ontology(REPO_ROOT, ontology_dir=ont_dir, mode="factory")
                live_c = [f for f in live_findings if f.severity == "C"]
                self.assertEqual(live_c, [], live_c)

        self.assertNotIn("sqlite3", sys.modules)

    def test_tc_h1_host_switching_separates_interfaces_and_resets_available_now(self) -> None:
        cli_vs_cowork = ontology_check.compare_interfaces(
            self.records,
            "sys:harness:interface:claude-code-cli",
            "sys:harness:interface:claude-desktop-cowork",
        )
        self.assertTrue(cli_vs_cowork["interfaces_distinct"])
        self.assertEqual(cli_vs_cowork["available_now_reset"], "unknown")
        self.assertEqual(cli_vs_cowork["sys_catalog_review_label"], "proposed/unreviewed")

        shell_cmp = cli_vs_cowork["capabilities"]["sys:harness:capability:local-shell-exec"]
        self.assertEqual(shell_cmp["from"]["documented"], "yes")
        self.assertEqual(shell_cmp["from"]["documented_review_label"], "proposed/unreviewed")
        self.assertEqual(shell_cmp["to"]["documented"], "unknown")
        self.assertEqual(shell_cmp["from"]["available_now"], "unknown")
        self.assertEqual(shell_cmp["to"]["available_now"], "unknown")

        code_tab_vs_cowork = ontology_check.compare_interfaces(
            self.records,
            "sys:harness:interface:claude-desktop-code-tab",
            "sys:harness:interface:claude-desktop-cowork",
        )
        self.assertTrue(code_tab_vs_cowork["interfaces_distinct"])
        hooks_cmp = code_tab_vs_cowork["capabilities"]["sys:harness:capability:hook-pretooluse-blocking"]
        self.assertEqual(hooks_cmp["from"]["documented"], "yes")
        self.assertEqual(hooks_cmp["to"]["documented"], "unknown")
        self.assertEqual(hooks_cmp["from"]["available_now"], "unknown")
        self.assertTrue(hooks_cmp["from"]["anchors"])

        same_iface_neg = ontology_check.compare_interfaces(
            self.records,
            "sys:harness:interface:claude-code-cli",
            "sys:harness:interface:claude-code-cli",
        )
        self.assertFalse(same_iface_neg["interfaces_distinct"])
        self.assertNotIn("sqlite3", sys.modules)

    def test_tc_h2_hook_change_traces_impact_and_preserves_older_verified(self) -> None:
        announced = _make_session_assessment(
            "ws:harness:assessment:codex-v2-announced-test",
            "sys:harness:interface:codex-cli",
            "sys:harness:capability:hook-sessionstart-firing",
            documented="yes",
            observed="unknown",
            verified="unknown",
            available_now="unknown",
            authorized="unknown",
            version="codex-2.0.0-announced",
        )
        prior_verified = _make_session_assessment(
            "ws:harness:assessment:codex-v0-98-verified-test",
            "sys:harness:interface:codex-cli",
            "sys:harness:capability:hook-sessionstart-firing",
            documented="no",
            observed="no",
            verified="no",
            available_now="unknown",
            authorized="unknown",
            version="codex-0.98.0",
        )
        res = ontology_check.trace_capability_impact(
            self.records + [prior_verified, announced],
            "sys:harness:capability:hook-sessionstart-firing",
        )
        self.assertIn("sys:harness:interface:codex-cli", res["impacted_ids"])
        self.assertIn("sys:harness:interface:codex-desktop", res["impacted_ids"])
        self.assertIn("sys:harness:limitation:codex-no-sessionstart-wired", res["impacted_ids"])
        self.assertEqual(res["sys_catalog_review_label"], "proposed/unreviewed")
        self.assertTrue(any(v["version"] == "codex-0.98.0" and v["verified"] == "no" for v in res["preserved_verified_records"]))
        announced_entries = [v for v in res["version_assessments"] if v["version"] == "codex-2.0.0-announced"]
        self.assertTrue(announced_entries)
        self.assertEqual(announced_entries[0]["documented"], "yes")
        self.assertEqual(announced_entries[0]["verified"], "unknown")
        self.assertEqual(announced_entries[0]["available_now"], "unknown")

        neg_res = ontology_check.trace_capability_impact(
            self.records, "sys:harness:capability:nonexistent-cap"
        )
        self.assertEqual(neg_res["impacted_ids"], [])
        self.assertEqual(neg_res["version_assessments"], [])
        self.assertNotIn("sqlite3", sys.modules)

    def test_tc_h3_incomplete_subagent_and_debt_0015_swarm_kill_gate(self) -> None:
        all_subagent_verified = [
            _make_session_assessment(f"ws:harness:assessment:op-{idx}", "sys:harness:interface:antigravity-app", cap)
            for idx, cap in enumerate(ontology_check.REQUIRED_TIER2_OPS)
        ]
        swarm_unverified_kill = [
            _make_session_assessment(
                "ws:harness:assessment:sw-add",
                "sys:harness:interface:antigravity-app",
                "ws:harness:capability:swarm-add",
                verified="yes",
                available_now="yes",
                authorized="yes",
            ),
            _make_session_assessment(
                "ws:harness:assessment:sw-kill-unknown",
                "sys:harness:interface:antigravity-app",
                "ws:harness:capability:swarm-kill",
                verified="unknown",
                available_now="yes",
                authorized="yes",
            ),
        ]
        blocked = ontology_check.evaluate_tier_readiness(
            self.records,
            "sys:harness:interface:antigravity-app",
            required_tier="tier-2",
            session_assessments=all_subagent_verified + swarm_unverified_kill,
        )
        self.assertFalse(blocked["tier2_ready"])
        self.assertEqual(blocked["verdict"], "BLOCKED")
        self.assertIn("ws:harness:capability:swarm-kill", blocked["missing_tier2"])
        self.assertIn("sys:harness:capability:native-subagent-invoke", blocked["toolsets"]["subagent"])
        self.assertIn("ws:harness:capability:swarm-kill", blocked["toolsets"]["swarm"])

        swarm_verified_kill = copy.deepcopy(swarm_unverified_kill)
        swarm_verified_kill[1]["assessments"]["verified"]["value"] = "yes"
        ready = ontology_check.evaluate_tier_readiness(
            self.records,
            "sys:harness:interface:antigravity-app",
            required_tier="tier-2",
            session_assessments=all_subagent_verified + swarm_verified_kill,
        )
        self.assertTrue(ready["tier2_ready"])
        self.assertEqual(ready["verdict"], "READY")
        self.assertEqual(ready["recommended_tier"], "tier-2-native-subagent")
        self.assertNotIn("sqlite3", sys.modules)

    def test_tc_h4_missing_permission_refuses_write_and_reports_honest_parity(self) -> None:
        base_assessment = _make_session_assessment(
            "ws:harness:assessment:tc-h4",
            "sys:harness:interface:claude-code-cli",
            "sys:harness:capability:hook-pretooluse-blocking",
            documented="yes",
            observed="yes",
            verified="unknown",
            available_now="yes",
            authorized="no",
        )
        denied = ontology_check.evaluate_action_gate(
            base_assessment,
            live_session={"available_now": "yes", "authorized": "no", "hook_observed": "no"},
        )
        self.assertFalse(denied["allowed"])
        self.assertEqual(denied["reason"], "missing_authorization")
        self.assertEqual(denied["safety_parity"], "text-enforced")
        self.assertEqual(denied["documented_review_label"], "proposed/unreviewed")

        permitted = ontology_check.evaluate_action_gate(
            base_assessment,
            live_session={"available_now": "yes", "authorized": "yes", "hook_observed": "yes"},
        )
        self.assertTrue(permitted["allowed"])
        self.assertEqual(permitted["reason"], "permitted")
        self.assertEqual(permitted["safety_parity"], "hook-enforced")
        self.assertNotIn("sqlite3", sys.modules)

    def test_tc_h5_stale_evidence_acts_on_live_and_preserves_history(self) -> None:
        historical = _make_session_assessment(
            "ws:harness:assessment:tc-h5-cowork",
            "sys:harness:interface:claude-desktop-cowork",
            "sys:harness:capability:local-shell-exec",
            documented="no",
            observed="yes",
            verified="yes",
            available_now="unknown",
            authorized="yes",
            version="19.28495.1",
        )
        drifted_live_yes = ontology_check.evaluate_action_gate(
            historical,
            live_session={"available_now": "yes", "authorized": "yes"},
        )
        self.assertTrue(drifted_live_yes["allowed"])
        self.assertTrue(drifted_live_yes["drift_detected"])
        self.assertEqual(drifted_live_yes["historical_record"]["subject"]["version"], "19.28495.1")
        self.assertEqual(
            drifted_live_yes["historical_record"]["assessments"]["verified"]["value"], "yes"
        )

        drifted_live_no = ontology_check.evaluate_action_gate(
            historical,
            live_session={"available_now": "no", "authorized": "yes"},
        )
        self.assertFalse(drifted_live_no["allowed"])
        self.assertEqual(drifted_live_no["reason"], "unavailable_in_session")
        self.assertTrue(drifted_live_no["drift_detected"])
        self.assertEqual(
            drifted_live_no["historical_record"]["assessments"]["verified"]["value"], "yes"
        )
        self.assertNotIn("sqlite3", sys.modules)

    def test_tc_h6_debt_0022_tier_classification_across_twelve_environments(self) -> None:
        all_twelve_interfaces = [
            "sys:harness:interface:chatgpt-work",
            "sys:harness:interface:claude-desktop-cowork",
            "sys:harness:interface:antigravity-app",
            "sys:harness:interface:deepseek-harness",
            "sys:harness:interface:claude-code-cli",
            "sys:harness:interface:codex-cli",
            "sys:harness:interface:omp-cli",
            "sys:harness:interface:pi-cli",
            "sys:harness:interface:antigravity-cli",
            "sys:harness:interface:cursor",
            "sys:harness:interface:windsurf",
            "sys:harness:interface:kiro",
            "sys:harness:interface:zed",
        ]
        for iface in all_twelve_interfaces:
            res = ontology_check.evaluate_tier_readiness(self.records, iface, session_assessments=[])
            self.assertEqual(res["recommended_tier"], "tier-3-sequential-honor", iface)
            self.assertEqual(res["enforcement_achieved"], "honor", iface)

        tier1_session = [
            _make_session_assessment(
                "ws:harness:assessment:t1-sb",
                "sys:harness:interface:claude-code-cli",
                "sys:harness:capability:os-sandbox-exec",
            ),
            _make_session_assessment(
                "ws:harness:assessment:t1-herdr",
                "sys:harness:interface:claude-code-cli",
                "ws:harness:capability:herdr-env",
            ),
            _make_session_assessment(
                "ws:harness:assessment:t1-pane",
                "sys:harness:interface:claude-code-cli",
                "ws:harness:capability:local-pane-management",
            ),
        ]
        t1_res = ontology_check.evaluate_tier_readiness(
            self.records,
            "sys:harness:interface:claude-code-cli",
            session_assessments=tier1_session,
        )
        self.assertTrue(t1_res["tier1_ready"])
        self.assertEqual(t1_res["recommended_tier"], "tier-1-herdr")
        self.assertEqual(t1_res["enforcement_achieved"], "os-sandbox")
        self.assertNotIn("sqlite3", sys.modules)

    def test_tc_h7_debt_0023_manifest_invocation_matrix_for_restate_goal(self) -> None:
        matrix = ontology_check.query_manifest_invocation_matrix(
            self.vault, self.records, skill_name="restate-goal"
        )
        self.assertEqual(matrix["manifest_anchors"]["skills_manifest"]["status"], "resolved")
        self.assertEqual(matrix["manifest_anchors"]["carik_manifest"]["status"], "resolved")
        self.assertTrue(matrix["profile_membership"]["public"])
        self.assertTrue(matrix["profile_membership"]["app-build"])
        self.assertTrue(matrix["profile_membership"]["factory"])
        self.assertFalse(matrix["always_on_activation"])
        self.assertEqual(matrix["invocation_mode"], "on-request")
        self.assertEqual(matrix["sys_catalog_review_label"], "proposed/unreviewed")

        codex_entry = matrix["interfaces"]["sys:harness:interface:codex-cli"]
        self.assertIn("$restate-goal", codex_entry["profiles"]["public"]["on_request_paths"])
        self.assertIn("manual-read:.agents/skills/restate-goal/SKILL.md", codex_entry["profiles"]["public"]["on_request_paths"])
        self.assertEqual(
            codex_entry["profiles"]["app-build"]["on_request_paths"],
            ["$restate-goal", "manual-read:.agents/skills/restate-goal/SKILL.md"],
        )
        self.assertEqual(codex_entry["discovery_verified"], "unknown")

        claude_entry = matrix["interfaces"]["sys:harness:interface:claude-code-cli"]
        self.assertIn("/restate-goal", claude_entry["profiles"]["public"]["on_request_paths"])
        self.assertEqual(
            claude_entry["profiles"]["app-build"]["on_request_paths"],
            ["/restate-goal", "manual-read:.agents/skills/restate-goal/SKILL.md"],
        )

        cowork_entry = matrix["interfaces"]["sys:harness:interface:claude-desktop-cowork"]
        self.assertEqual(
            cowork_entry["profiles"]["public"]["on_request_paths"],
            ["manual-read:.agents/skills/restate-goal/SKILL.md"],
        )
        self.assertEqual(
            cowork_entry["profiles"]["app-build"]["on_request_paths"],
            ["manual-read:.agents/skills/restate-goal/SKILL.md"],
        )

        neg_matrix = ontology_check.query_manifest_invocation_matrix(
            self.vault, self.records, skill_name="nonexistent-skill"
        )
        self.assertEqual(neg_matrix["manifest_anchors"]["skills_manifest"]["status"], "missing")
        self.assertFalse(neg_matrix["profile_membership"]["public"])
        self.assertFalse(neg_matrix["profile_membership"]["app-build"])
        self.assertNotIn("sqlite3", sys.modules)

    def test_r2_med3_non_vendor_doc_claims_stay_documented_unknown(self) -> None:
        expected_unknown_ids = {
            "sys:harness:assessment:omp-cli-hooks",
            "sys:harness:assessment:pi-cli-hooks",
            "sys:harness:assessment:deepseek-harness-hooks",
            "sys:harness:assessment:cursor-hooks",
            "sys:harness:assessment:windsurf-hooks",
            "sys:harness:assessment:kiro-hooks",
            "sys:harness:assessment:zed-hooks",
            "sys:harness:assessment:codex-cli-sessionstart",
            "sys:harness:assessment:codex-desktop-sessionstart",
            "sys:harness:assessment:chatgpt-work-dollar-picker",
            "sys:harness:assessment:claude-desktop-cowork-shell",
            "sys:harness:assessment:claude-desktop-cowork-pretooluse",
        }
        by_id = {r["id"]: r for r in self.records if isinstance(r.get("id"), str)}
        for rec_id in sorted(expected_unknown_ids):
            with self.subTest(rec_id=rec_id):
                self.assertIn(rec_id, by_id)
                self.assertEqual(by_id[rec_id]["assessments"]["documented"]["value"], "unknown")


if __name__ == "__main__":
    unittest.main()
