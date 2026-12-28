from __future__ import annotations

import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import ontology_check

FIXTURE_DIR = REPO_ROOT / "work/verification/debt-0011-stage3/fixtures"


def _write(root: Path, rel: str, content: str) -> Path:
    target = root / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return target


def _load_fixture_or_fallback(filename: str, fallback: str) -> str:
    path = FIXTURE_DIR / filename
    return path.read_text(encoding="utf-8") if path.is_file() else fallback


def _fallback_tc_x1() -> str:
    return (
        "schema_version: 1\n"
        "domain: governance\n"
        "scope: ws\n"
        "entities:\n"
        "  - id: ws:governance:rule:approved-agents-verification\n"
        "    kind: rule\n"
        "    name: Approved Agents Verification Rule\n"
        "    provenance: owner_statement\n"
        '    review_status: "approved"\n'
        "    anchors:\n"
        '      - path: "AGENTS.md"\n'
        '        heading: "2. Reasoning and safety"\n'
        "    approval_evidence:\n"
        '      - path: "notes/meeting-minutes/2026-12-28-stage3-decisions.md"\n'
        '        heading: "Final Decisions"\n'
        "  - id: ws:governance:rule:approved-law-verification\n"
        "    kind: rule\n"
        "    name: Approved Creative Law Verification Rule\n"
        "    provenance: owner_statement\n"
        '    review_status: "approved"\n'
        "    anchors:\n"
        '      - path: "CREATIVE-LAW.md"\n'
        '        heading: "Reasoning before work"\n'
        "    approval_evidence:\n"
        '      - path: "notes/meeting-minutes/2026-12-28-stage3-decisions.md"\n'
        '        heading: "Final Decisions"\n'
        "  - id: ws:governance:rule:manifest-pinned-skill-rule\n"
        "    kind: rule\n"
        "    name: Manifest Pinned Confidence Rule\n"
        "    provenance: owner_statement\n"
        '    review_status: "approved"\n'
        "    anchors:\n"
        '      - path: ".agents/skills/manifest.json"\n'
        '        symbol: "harness_owned.confidence"\n'
        "    approval_evidence:\n"
        '      - path: "notes/meeting-minutes/2026-12-28-stage3-decisions.md"\n'
        '        heading: "Final Decisions"\n'
        "  - id: ws:governance:note:prose-confidence-mention\n"
        "    kind: note\n"
        "    name: Prose Mention Note\n"
        "    provenance: observed_event\n"
        '    review_status: "approved"\n'
        "    anchors:\n"
        '      - path: "notes/meeting-minutes/2026-12-28-stage3-decisions.md"\n'
        '        heading: "Final Decisions"\n'
        "    approval_evidence:\n"
        '      - path: "notes/meeting-minutes/2026-12-28-stage3-decisions.md"\n'
        '        heading: "Final Decisions"\n'
        "links:\n"
        "  - id: ws:governance:link:agents-requires-confidence\n"
        "    from: ws:governance:rule:approved-agents-verification\n"
        "    relation: requires\n"
        "    to: sys:skills:skill:confidence\n"
        "    provenance: owner_statement\n"
        '    review_status: "approved"\n'
        "    evidence:\n"
        '      - path: "AGENTS.md"\n'
        '        heading: "2. Reasoning and safety"\n'
        "    approval_evidence:\n"
        '      - path: "notes/meeting-minutes/2026-12-28-stage3-decisions.md"\n'
        '        heading: "Final Decisions"\n'
        "  - id: ws:governance:link:agents-constrains-confidence-dup\n"
        "    from: ws:governance:rule:approved-agents-verification\n"
        "    relation: constrains\n"
        "    to: sys:skills:skill:confidence\n"
        "    provenance: owner_statement\n"
        '    review_status: "approved"\n'
        "    evidence:\n"
        '      - path: "AGENTS.md"\n'
        '        heading: "2. Reasoning and safety"\n'
        "    approval_evidence:\n"
        '      - path: "notes/meeting-minutes/2026-12-28-stage3-decisions.md"\n'
        '        heading: "Final Decisions"\n'
        "  - id: ws:governance:link:law-requires-confidence\n"
        "    from: ws:governance:rule:approved-law-verification\n"
        "    relation: requires\n"
        "    to: sys:skills:skill:confidence\n"
        "    provenance: owner_statement\n"
        '    review_status: "approved"\n'
        "    evidence:\n"
        '      - path: "CREATIVE-LAW.md"\n'
        '        heading: "Reasoning before work"\n'
        "    approval_evidence:\n"
        '      - path: "notes/meeting-minutes/2026-12-28-stage3-decisions.md"\n'
        '        heading: "Final Decisions"\n'
        "  - id: ws:governance:link:manifest-constrains-confidence\n"
        "    from: ws:governance:rule:manifest-pinned-skill-rule\n"
        "    relation: constrains\n"
        "    to: sys:skills:skill:confidence\n"
        "    provenance: owner_statement\n"
        '    review_status: "approved"\n'
        "    evidence:\n"
        '      - path: ".agents/skills/manifest.json"\n'
        '        symbol: "harness_owned.confidence"\n'
        "    approval_evidence:\n"
        '      - path: "notes/meeting-minutes/2026-12-28-stage3-decisions.md"\n'
        '        heading: "Final Decisions"\n'
        "  - id: ws:governance:link:prose-cites-confidence\n"
        "    from: ws:governance:note:prose-confidence-mention\n"
        "    relation: cites\n"
        "    to: sys:skills:skill:confidence\n"
        "    provenance: observed_event\n"
        '    review_status: "approved"\n'
        "    evidence:\n"
        '      - path: "notes/meeting-minutes/2026-12-28-stage3-decisions.md"\n'
        '        heading: "Final Decisions"\n'
        "    approval_evidence:\n"
        '      - path: "notes/meeting-minutes/2026-12-28-stage3-decisions.md"\n'
        '        heading: "Final Decisions"\n'
        "  - id: ws:governance:link:prose-references-confidence\n"
        "    from: ws:governance:note:prose-confidence-mention\n"
        "    relation: references\n"
        "    to: sys:skills:skill:confidence\n"
        "    provenance: observed_event\n"
        '    review_status: "approved"\n'
        "    evidence:\n"
        '      - path: "notes/meeting-minutes/2026-12-28-stage3-decisions.md"\n'
        '        heading: "Final Decisions"\n'
        "    approval_evidence:\n"
        '      - path: "notes/meeting-minutes/2026-12-28-stage3-decisions.md"\n'
        '        heading: "Final Decisions"\n'
        "  - id: ws:governance:link:proposed-candidate-confidence\n"
        "    from: ws:governance:rule:approved-law-verification\n"
        "    relation: constrains\n"
        "    to: sys:skills:skill:confidence\n"
        "    provenance: agent_inference\n"
        '    review_status: "proposed"\n'
        "    evidence:\n"
        '      - path: "CREATIVE-LAW.md"\n'
        '        heading: "Reasoning before work"\n'
        "    approval_evidence: []\n"
        "  - id: ws:governance:link:broken-approval-confidence\n"
        "    from: ws:governance:rule:manifest-pinned-skill-rule\n"
        "    relation: requires\n"
        "    to: sys:skills:skill:confidence\n"
        "    provenance: agent_inference\n"
        '    review_status: "approved"\n'
        "    evidence:\n"
        '      - path: ".agents/skills/manifest.json"\n'
        '        symbol: "harness_owned.confidence"\n'
        "    approval_evidence: []\n"
    )


def _fallback_tc_x2() -> str:
    return (
        "schema_version: 1\n"
        "domain: governance\n"
        "scope: ws\n"
        "entities:\n"
        "  - id: ws:governance:rule:deleted-file-anchor\n"
        "    kind: rule\n"
        "    name: Deleted File Anchor\n"
        "    provenance: observed_event\n"
        '    review_status: "proposed"\n'
        "    anchors:\n"
        '      - path: "notes/deleted-source.md"\n'
        '        heading: "Removed Section"\n'
        "    approval_evidence: []\n"
        "  - id: ws:governance:rule:renamed-heading-anchor\n"
        "    kind: rule\n"
        "    name: Renamed Heading Anchor\n"
        "    provenance: observed_event\n"
        '    review_status: "proposed"\n'
        "    anchors:\n"
        '      - path: "notes/renamed-doc.md"\n'
        '        heading: "Old Heading Name"\n'
        "    approval_evidence: []\n"
        "  - id: ws:governance:rule:ambiguous-heading-anchor\n"
        "    kind: rule\n"
        "    name: Ambiguous Heading Anchor\n"
        "    provenance: observed_event\n"
        '    review_status: "proposed"\n'
        "    anchors:\n"
        '      - path: "notes/ambiguous-doc.md"\n'
        '        heading: "Duplicate Heading"\n'
        "    approval_evidence: []\n"
        "  - id: ws:governance:rule:ineligible-approval-anchor\n"
        "    kind: rule\n"
        "    name: Ineligible Approval Anchor\n"
        "    provenance: agent_inference\n"
        '    review_status: "approved"\n'
        "    anchors:\n"
        '      - path: "AGENTS.md"\n'
        '        heading: "2. Reasoning and safety"\n'
        "    approval_evidence:\n"
        '      - path: "AGENTS.md"\n'
        '        heading: "2. Reasoning and safety"\n'
        "  - id: ws:governance:rule:valid-negative-control\n"
        "    kind: rule\n"
        "    name: Valid Anchor Negative Control\n"
        "    provenance: owner_statement\n"
        '    review_status: "approved"\n'
        "    anchors:\n"
        '      - path: "notes/valid-doc.md"\n'
        '        block_id: "^valid-rule-1"\n'
        "    approval_evidence:\n"
        '      - path: "notes/meeting-minutes/2026-12-28-stage3-decisions.md"\n'
        '        heading: "Final Decisions"\n'
    )


def _fallback_tc_x3() -> str:
    return (
        "schema_version: 1\n"
        "domain: governance\n"
        "scope: ws\n"
        "entities:\n"
        "  - id: ws:governance:rule:decision-a\n"
        "    kind: rule\n"
        "    name: Decision A Superseded\n"
        '    date: "2026-12-20"\n'
        "    provenance: owner_statement\n"
        '    review_status: "superseded"\n'
        "    superseded_by: ws:governance:rule:decision-b\n"
        "    supersedes: []\n"
        "    anchors:\n"
        '      - path: "notes/meeting-minutes/2026-12-20-stage3-decisions.md"\n'
        '        heading: "Final Decisions"\n'
        "    approval_evidence:\n"
        '      - path: "notes/meeting-minutes/2026-12-20-stage3-decisions.md"\n'
        '        heading: "Final Decisions"\n'
        "  - id: ws:governance:rule:decision-b\n"
        "    kind: rule\n"
        "    name: Decision B Active Successor\n"
        '    date: "2026-12-28"\n'
        "    provenance: owner_statement\n"
        '    review_status: "approved"\n'
        "    supersedes:\n"
        "      - ws:governance:rule:decision-a\n"
        "    superseded_by: null\n"
        "    anchors:\n"
        '      - path: "notes/meeting-minutes/2026-12-28-stage3-decisions.md"\n'
        '        heading: "Final Decisions"\n'
        "    approval_evidence:\n"
        '      - path: "notes/meeting-minutes/2026-12-28-stage3-decisions.md"\n'
        '        heading: "Final Decisions"\n'
        "  - id: ws:governance:rule:decision-c\n"
        "    kind: rule\n"
        "    name: Decision C Older Approved\n"
        '    date: "2026-12-20"\n'
        "    provenance: owner_statement\n"
        '    review_status: "approved"\n'
        "    supersedes: []\n"
        "    superseded_by: null\n"
        "    anchors:\n"
        '      - path: "notes/meeting-minutes/2026-12-20-stage3-decisions.md"\n'
        '        heading: "Final Decisions"\n'
        "    approval_evidence:\n"
        '      - path: "notes/meeting-minutes/2026-12-20-stage3-decisions.md"\n'
        '        heading: "Final Decisions"\n'
        "  - id: ws:governance:rule:decision-d\n"
        "    kind: rule\n"
        "    name: Decision D Newer Approved\n"
        '    date: "2026-12-28"\n'
        "    provenance: owner_statement\n"
        '    review_status: "approved"\n'
        "    supersedes: []\n"
        "    superseded_by: null\n"
        "    anchors:\n"
        '      - path: "notes/meeting-minutes/2026-12-28-stage3-decisions.md"\n'
        '        heading: "Final Decisions"\n'
        "    approval_evidence:\n"
        '      - path: "notes/meeting-minutes/2026-12-28-stage3-decisions.md"\n'
        '        heading: "Final Decisions"\n'
        "  - id: ws:governance:rule:decision-unapproved-claim\n"
        "    kind: rule\n"
        "    name: Unapproved Supersession Claim\n"
        '    date: "2026-12-28"\n'
        "    provenance: agent_inference\n"
        '    review_status: "proposed"\n'
        "    supersedes:\n"
        "      - ws:governance:rule:decision-c\n"
        "    superseded_by: null\n"
        "    anchors:\n"
        '      - path: "notes/meeting-minutes/2026-12-28-stage3-decisions.md"\n'
        '        heading: "Final Decisions"\n'
        "    approval_evidence: []\n"
        "  - id: ws:governance:rule:decision-non-reciprocal-claim\n"
        "    kind: rule\n"
        "    name: Non-Reciprocal Approved Claim\n"
        '    date: "2026-12-28"\n'
        "    provenance: owner_statement\n"
        '    review_status: "approved"\n'
        "    supersedes:\n"
        "      - ws:governance:rule:decision-d\n"
        "    superseded_by: null\n"
        "    anchors:\n"
        '      - path: "notes/meeting-minutes/2026-12-28-stage3-decisions.md"\n'
        '        heading: "Final Decisions"\n'
        "    approval_evidence:\n"
        '      - path: "notes/meeting-minutes/2026-12-28-stage3-decisions.md"\n'
        '        heading: "Final Decisions"\n'
        "links:\n"
        "  - id: ws:governance:link:decision-c-conflicts-decision-d\n"
        "    from: ws:governance:rule:decision-c\n"
        "    relation: conflicts_with\n"
        "    to: ws:governance:rule:decision-d\n"
        "    provenance: owner_statement\n"
        '    review_status: "approved"\n'
        "    evidence:\n"
        '      - path: "notes/meeting-minutes/2026-12-28-stage3-decisions.md"\n'
        '        heading: "Final Decisions"\n'
        "    approval_evidence:\n"
        '      - path: "notes/meeting-minutes/2026-12-28-stage3-decisions.md"\n'
        '        heading: "Final Decisions"\n'
    )


def _build_stage3_vault(tmp_dir: Path) -> Path:
    shutil.copytree(REPO_ROOT / ".agents/ontology/system", tmp_dir / ".agents/ontology/system")
    shutil.copytree(
        REPO_ROOT / ".agents/skills",
        tmp_dir / ".agents/skills",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    for root_gov in ("CARIK-CHARTER.md", "CREATIVE-LAW.md", "AGENTS.md", "WORKFLOW.md"):
        _write(tmp_dir, root_gov, (REPO_ROOT / root_gov).read_text(encoding="utf-8"))
    _write(
        tmp_dir,
        "notes/meeting-minutes/2026-12-20-stage3-decisions.md",
        "# Decisions 2026-12-20\n\n## Final Decisions\n\n- Decision A\n- Decision C\n",
    )
    _write(
        tmp_dir,
        "notes/meeting-minutes/2026-12-28-stage3-decisions.md",
        "# Decisions 2026-12-28\n\n## Final Decisions\n\n- Decision B supersedes Decision A\n- Decision D\n",
    )
    _write(tmp_dir, "notes/renamed-doc.md", "# Renamed Doc\n\n## New Heading Name\n\nMoved.\n")
    _write(
        tmp_dir,
        "notes/ambiguous-doc.md",
        "# Ambiguous Doc\n\n## Duplicate Heading\n\nFirst.\n\n## Duplicate Heading\n\nSecond.\n",
    )
    _write(tmp_dir, "notes/valid-doc.md", "# Valid Doc\n\nGrounded requirement. ^valid-rule-1\n")
    return tmp_dir


class TestStage3GovernanceAcceptance(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.vault = _build_stage3_vault(Path(self._tmp.name))

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_live_factory_governance_catalog_clean_and_strict_class_6b(self) -> None:
        findings = ontology_check.check_ontology(REPO_ROOT, mode="factory")
        self.assertEqual([f for f in findings if f.severity == "C"], [], findings)
        self.assertEqual([f for f in findings if f.severity == "B"], [], findings)

        records = ontology_check.load_ontology_records(REPO_ROOT)
        gov_entities = [
            r for r in records if str(r.get("id", "")).startswith("sys:governance:") and r.get("_record_group") == "entities"
        ]
        gov_links = [
            r for r in records if str(r.get("id", "")).startswith("sys:governance:") and r.get("_record_group") == "links"
        ]
        self.assertEqual(len(gov_entities), 25)
        self.assertEqual(len(gov_links), 19)
        approved = [r for r in gov_entities if r.get("review_status") == "approved"]
        self.assertEqual(len(approved), 6)
        for rec in approved:
            self.assertTrue(str(rec["id"]).startswith("sys:governance:rule:"))
            self.assertEqual(rec["approval_evidence"], rec["anchors"])
        self.assertTrue(all(l.get("review_status") == "proposed" for l in gov_links))
        self.assertNotIn("sqlite3", sys.modules)

    def test_tc_x1_impact_analysis_and_metric_active_rules_requiring_skill(self) -> None:
        live_records = ontology_check.load_ontology_records(REPO_ROOT)
        live_impact = ontology_check.analyze_impact(
            live_records, "sys:skills:skill:confidence", vault_root=REPO_ROOT, mode="factory"
        )
        self.assertEqual(live_impact["approved_unique_from_count"], 0)
        self.assertEqual(live_impact["approved_from_ids"], [])
        self.assertEqual(live_impact["metric_active_rules_requiring_skill"], 0)
        self.assertEqual(
            {l["id"] for l in live_impact["proposed_links"]},
            {
                "sys:governance:link:behavioral-governance-requires-confidence",
                "sys:governance:link:creative-law-reasoning-requires-confidence",
                "sys:skills:link:recommend-requires-confidence",
            },
        )
        self.assertTrue(all(l["review_label"] == "proposed/unreviewed" and l["evidence"] for l in live_impact["proposed_links"]))

        _write(
            self.vault,
            ".agents/ontology/workspace/governance/ws-governance-tc-x1-impact.yaml",
            _load_fixture_or_fallback("ws-governance-tc-x1-impact.yaml", _fallback_tc_x1()),
        )
        records = ontology_check.load_ontology_records(self.vault)
        impact = ontology_check.analyze_impact(
            records, "sys:skills:skill:confidence", vault_root=self.vault, mode="factory"
        )
        self.assertEqual(
            impact["approved_from_ids"],
            [
                "ws:governance:rule:approved-agents-verification",
                "ws:governance:rule:approved-law-verification",
                "ws:governance:rule:manifest-pinned-skill-rule",
            ],
        )
        self.assertEqual(impact["approved_unique_from_count"], 3)
        self.assertEqual(impact["metric_active_rules_requiring_skill"], 2)
        self.assertEqual(
            {e["id"] for e in impact["excluded_non_dependency_links"]},
            {"ws:governance:link:prose-cites-confidence", "ws:governance:link:prose-references-confidence"},
        )
        self.assertIn(
            "ws:governance:link:proposed-candidate-confidence",
            {e["id"] for e in impact["proposed_links"]},
        )
        self.assertEqual(
            [e["id"] for e in impact["unverified_links"]],
            ["ws:governance:link:broken-approval-confidence"],
        )
        cited_paths = {a["path"] for l in impact["approved_links"] for a in l["evidence"]}
        self.assertEqual(cited_paths, {"AGENTS.md", "CREATIVE-LAW.md", ".agents/skills/manifest.json"})

        empty_impact = ontology_check.analyze_impact(
            records, "sys:skills:skill:unreferenced-target", vault_root=self.vault, mode="factory"
        )
        self.assertEqual(empty_impact["approved_unique_from_count"], 0)
        self.assertEqual(empty_impact["proposed_links"], [])
        self.assertEqual(empty_impact["metric_active_rules_requiring_skill"], 0)
        self.assertNotIn("sqlite3", sys.modules)

    def test_tc_x2_broken_and_diverged_anchors_yield_unverified_without_deletion(self) -> None:
        ws_path = _write(
            self.vault,
            ".agents/ontology/workspace/governance/ws-governance-tc-x2-broken-anchors.yaml",
            _load_fixture_or_fallback("ws-governance-tc-x2-broken-anchors.yaml", _fallback_tc_x2()),
        )
        ws_before = ws_path.read_bytes()
        records = ontology_check.load_ontology_records(self.vault)
        target_ids = [
            "ws:governance:rule:deleted-file-anchor",
            "ws:governance:rule:renamed-heading-anchor",
            "ws:governance:rule:ambiguous-heading-anchor",
            "ws:governance:rule:ineligible-approval-anchor",
            "ws:governance:rule:valid-negative-control",
        ]
        report = ontology_check.inspect_record_evidence(
            records, self.vault, mode="factory", record_ids=target_ids
        )
        self.assertEqual(report["records_deleted"], 0)
        self.assertEqual(ws_path.read_bytes(), ws_before)
        by_id = {r["id"]: r for r in report["records"]}

        for bad_id, expected_path, expected_key in (
            ("ws:governance:rule:deleted-file-anchor", "notes/deleted-source.md", "heading"),
            ("ws:governance:rule:renamed-heading-anchor", "notes/renamed-doc.md", "heading"),
            ("ws:governance:rule:ambiguous-heading-anchor", "notes/ambiguous-doc.md", "heading"),
            ("ws:governance:rule:ineligible-approval-anchor", "AGENTS.md", "heading"),
        ):
            rec = by_id[bad_id]
            self.assertEqual(rec["derived_status"], "unverified", rec)
            self.assertFalse(rec["e3_eligible"], rec)
            self.assertFalse(rec["approved_effective"], rec)
            self.assertTrue(rec["broken_anchors"], rec)
            self.assertEqual(rec["broken_anchors"][0]["path"], expected_path)
            self.assertIn(expected_key, rec["broken_anchors"][0])
            self.assertEqual(
                rec["broken_anchors"][0]["source_file"],
                ".agents/ontology/workspace/governance/ws-governance-tc-x2-broken-anchors.yaml",
            )

        valid = by_id["ws:governance:rule:valid-negative-control"]
        self.assertEqual(valid["derived_status"], "verified")
        self.assertTrue(valid["e3_eligible"])
        self.assertTrue(valid["approved_effective"])
        self.assertEqual(valid["broken_anchors"], [])

        with tempfile.TemporaryDirectory() as child_tmp:
            child_root = Path(child_tmp)
            _write(child_root, "CARIK-CHARTER.md", (REPO_ROOT / "CARIK-CHARTER.md").read_text(encoding="utf-8"))
            _write(child_root, "AGENTS.md", "# Agents\n\n## Renamed Owner Section\n\nCustom.\n")
            _write(
                child_root,
                ".agents/carik-release.json",
                json.dumps(
                    {
                        "schema_version": 1,
                        "profile": "app-build",
                        "release_version": "0.9.12",
                        "release_digest": "b" * 64,
                        "protected_user_paths": ["AGENTS.md", "WORKFLOW.md", "CREATIVE-LAW.md"],
                    }
                ),
            )
            child_yaml = _write(
                child_root,
                ".agents/ontology/system/governance/rules.yaml",
                (
                    "schema_version: 1\n"
                    "domain: governance\n"
                    "scope: sys\n"
                    "entities:\n"
                    "  - id: sys:governance:rule:agents-behavioral-governance\n"
                    "    kind: rule\n"
                    "    name: Behavioral Governance\n"
                    "    provenance: agent_inference\n"
                    '    review_status: "proposed"\n'
                    "    anchors:\n"
                    '      - path: "AGENTS.md"\n'
                    '        heading: "4. Intellectual Integrity"\n'
                    "    approval_evidence: []\n"
                ),
            )
            child_before = child_yaml.read_bytes()
            child_findings = ontology_check.check_ontology(child_root, mode="child")
            self.assertEqual([f for f in child_findings if f.severity == "C"], [], child_findings)
            self.assertEqual([(f.severity, f.code) for f in child_findings], [("B", "OWNER_FILE_DIVERGED")])
            child_ev = ontology_check.inspect_record_evidence(
                ontology_check.load_ontology_records(child_root), child_root, mode="child"
            )
            self.assertEqual(child_ev["records_deleted"], 0)
            self.assertEqual(child_yaml.read_bytes(), child_before)
            self.assertEqual(child_ev["records"][0]["derived_status"], "unverified")
            self.assertFalse(child_ev["records"][0]["e3_eligible"])
            self.assertEqual(child_ev["records"][0]["broken_anchors"][0]["status"], "owner_file_diverged")
        self.assertNotIn("sqlite3", sys.modules)

    def test_tc_x3_reciprocal_supersession_and_coequal_conflict_hold(self) -> None:
        _write(
            self.vault,
            ".agents/ontology/workspace/governance/ws-governance-tc-x3-decisions.yaml",
            _load_fixture_or_fallback("ws-governance-tc-x3-decisions.yaml", _fallback_tc_x3()),
        )
        records = ontology_check.load_ontology_records(self.vault)
        dec_ids = [
            "ws:governance:rule:decision-a",
            "ws:governance:rule:decision-b",
            "ws:governance:rule:decision-c",
            "ws:governance:rule:decision-d",
            "ws:governance:rule:decision-unapproved-claim",
            "ws:governance:rule:decision-non-reciprocal-claim",
        ]
        result = ontology_check.evaluate_decision_status(
            records, decision_ids=dec_ids, vault_root=self.vault, mode="factory"
        )
        self.assertEqual(result["decisions"]["ws:governance:rule:decision-b"]["effective_status"], "active")
        self.assertEqual(result["decisions"]["ws:governance:rule:decision-a"]["effective_status"], "superseded")
        self.assertEqual(
            result["decisions"]["ws:governance:rule:decision-a"]["superseded_by"],
            "ws:governance:rule:decision-b",
        )
        self.assertEqual(len(result["verified_supersessions"]), 1)

        self.assertTrue(result["has_unresolved_conflicts"])
        self.assertIsNone(result["winner"])
        self.assertFalse(result["tie_broken_by_date"])
        self.assertTrue(result["hold_for_owner"])
        self.assertEqual(len(result["unresolved_conflicts"]), 1)
        conflict = result["unresolved_conflicts"][0]
        self.assertEqual(
            {r["id"] for r in conflict["records"]},
            {"ws:governance:rule:decision-c", "ws:governance:rule:decision-d"},
        )
        self.assertEqual(
            {r["date"] for r in conflict["records"]},
            {"2026-12-20", "2026-12-28"},
        )
        self.assertTrue(all(r["anchors"] for r in conflict["records"]))

        invalid_reasons = {(i["successor"], i["reason"]) for i in result["invalid_supersessions"]}
        self.assertIn(
            ("ws:governance:rule:decision-unapproved-claim", "successor_not_verified_approved"),
            invalid_reasons,
        )
        self.assertIn(
            ("ws:governance:rule:decision-non-reciprocal-claim", "non_reciprocal_supersession"),
            invalid_reasons,
        )
        self.assertEqual(result["decisions"]["ws:governance:rule:decision-c"]["effective_status"], "active")
        self.assertEqual(result["decisions"]["ws:governance:rule:decision-d"]["effective_status"], "active")
        self.assertNotIn("sqlite3", sys.modules)


if __name__ == "__main__":
    unittest.main()
