from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ontology_check


def _write(root: Path, rel: str, content: str) -> Path:
    target = root / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return target


def _minimal_vault(root: Path) -> None:
    _write(
        root,
        ".agents/skills/harness-aware/references/demo.md",
        "# Harness Card\n\n## Official Capabilities & Carik Parity\n\nDemo text ^demo-block\n",
    )
    _write(
        root,
        "CARIK-CHARTER.md",
        "# The Carik Charter\n\n## File-Over-App\n\nPlain text owns authority.\n",
    )
    _write(
        root,
        "CREATIVE-LAW.md",
        "# Carik product law\n\n## Product invariants\n\nOpen text works without Python.\n",
    )


class TestOntologyYamlParser(unittest.TestCase):
    def test_valid_yaml_and_quoted_scalars_decode_as_str(self) -> None:
        raw = (
            "schema_version: 1\n"
            "domain: harness\n"
            "scope: sys\n"
            "entities:\n"
            "  - id: sys:harness:capability:demo\n"
            '    documented: "yes"\n'
            '    observed: "no"\n'
            '    verified: "unknown"\n'
            '    version: "2.40.1"\n'
            '    verified_date: "2026-12-27"\n'
            '    tilde_text: "~"\n'
            "    doc_root: true\n"
            "    disabled: false\n"
            "    superseded_by: null\n"
            "    line_hint: 20\n"
            "    aliases: []\n"
            "    meta: {}\n"
        )
        parsed = ontology_check.parse_ontology_yaml(raw)
        ent = parsed["entities"][0]
        self.assertEqual(ent["documented"], "yes")
        self.assertIs(type(ent["documented"]), str)
        self.assertEqual(ent["observed"], "no")
        self.assertIs(type(ent["observed"]), str)
        self.assertEqual(ent["verified"], "unknown")
        self.assertEqual(ent["version"], "2.40.1")
        self.assertEqual(ent["verified_date"], "2026-12-27")
        self.assertEqual(ent["tilde_text"], "~")
        self.assertIs(ent["doc_root"], True)
        self.assertIs(ent["disabled"], False)
        self.assertIsNone(ent["superseded_by"])
        self.assertEqual(ent["line_hint"], 20)
        self.assertEqual(ent["aliases"], [])
        self.assertEqual(ent["meta"], {})

        try:
            import yaml
        except ImportError:
            yaml = None
        if yaml is not None:
            self.assertEqual(parsed, yaml.safe_load(raw))

        dumped = ontology_check.dump_ontology_yaml(parsed)
        self.assertEqual(ontology_check.parse_ontology_yaml(dumped), parsed)
        if yaml is not None:
            self.assertEqual(yaml.safe_load(dumped), parsed)

    def test_rejects_malformed_yaml_constructs(self) -> None:
        bad_samples = [
            "schema_version: 1\n\tdomain: harness\n",
            "schema_version: 1\nschema_version: 2\n",
            'schema_version: 1\nname: "unclosed\n',
            "schema_version: 1\nbase: &a\n  x: 1\n",
            "schema_version: 1\nref: *a\n",
            "---\nschema_version: 1\n",
        ]
        for sample in bad_samples:
            with self.subTest(sample=sample):
                with self.assertRaises(ontology_check.OntologyYamlError):
                    ontology_check.parse_ontology_yaml(sample)

    def test_rejects_unquoted_yaml_1_1_ambiguous_scalars(self) -> None:
        ambiguous_values = [
            "yes",
            "Yes",
            "YES",
            "no",
            "No",
            "NO",
            "on",
            "ON",
            "off",
            "OFF",
            "y",
            "Y",
            "n",
            "N",
            "~",
            "Null",
            "NULL",
            "True",
            "TRUE",
            "False",
            "FALSE",
            "2.40",
            "1.0e5",
            ".inf",
            ".nan",
            "1:20",
            "1:20:30",
            "1_000",
            "0x1F",
            "0o755",
            "077",
            "2026-12-27",
            "2026-12-27T18:00:00Z",
            "2026-12-27 18:00:00",
        ]
        for raw_val in ambiguous_values:
            sample = f"schema_version: 1\nvalue: {raw_val}\n"
            with self.subTest(raw_val=raw_val):
                with self.assertRaises(ontology_check.OntologyYamlError):
                    ontology_check.parse_ontology_yaml(sample)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _minimal_vault(root)
            _write(
                root,
                ".agents/ontology/system/harness/bad.yaml",
                "schema_version: 1\ndomain: harness\nscope: sys\nvalue: yes\n",
            )
            findings = ontology_check.check_ontology(root, mode="factory")
            self.assertTrue(
                any(f.severity == "C" and f.code == "MALFORMED_YAML" for f in findings),
                findings,
            )


class TestScopeAndContainment(unittest.TestCase):
    def test_scope_id_and_directory_mismatch_fails_class_c(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _minimal_vault(root)
            _write(
                root,
                ".agents/ontology/system/harness/mismatch.yaml",
                (
                    "schema_version: 1\n"
                    "domain: harness\n"
                    "scope: sys\n"
                    "entities:\n"
                    "  - id: ws:harness:interface:wrong-scope\n"
                    "    kind: interface\n"
                    "    name: wrong\n"
                    "    provenance: agent_inference\n"
                    '    review_status: "proposed"\n'
                    "    anchors:\n"
                    '      - path: ".agents/skills/harness-aware/references/demo.md"\n'
                    '        heading: "Official Capabilities & Carik Parity"\n'
                    "    approval_evidence: []\n"
                ),
            )
            findings = ontology_check.check_ontology(root, mode="factory")
            self.assertTrue(
                any(f.severity == "C" and f.code == "SCOPE_MISMATCH" for f in findings),
                findings,
            )

    def test_anchor_containment_and_path_traversal(self) -> None:
        self.assertIsNotNone(
            ontology_check.check_anchor_containment("sys", ".agents/harness/claude-code.md", mode="factory")
        )
        self.assertIsNotNone(
            ontology_check.check_anchor_containment("sys", "work/verification/log.md", mode="factory")
        )
        self.assertIsNotNone(
            ontology_check.check_anchor_containment("sys", "docs/design/plan.md", mode="factory")
        )
        self.assertIsNotNone(
            ontology_check.check_anchor_containment("ws", "PERSONA-PEMILIK.md", mode="factory")
        )
        self.assertIsNotNone(
            ontology_check.check_anchor_containment("ws", ".agents/ontology/private/owner.yaml", mode="factory")
        )
        self.assertIsNone(
            ontology_check.check_anchor_containment("owner", "PERSONA-PEMILIK.md", mode="factory")
        )
        self.assertIsNotNone(
            ontology_check.check_anchor_containment("sys", "../outside.md", mode="factory")
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "vault"
            outside = Path(tmp) / "secret.md"
            outside.write_text("# Secret\n", encoding="utf-8")
            root.mkdir()
            link = root / "escape.md"
            os.symlink(outside, link)
            status, _ = ontology_check.resolve_anchor(
                root, ontology_check.Anchor(path="escape.md", doc_root=True)
            )
            self.assertEqual(status, "invalid_path")


class TestAnchorResolution(unittest.TestCase):
    def test_heading_fences_case_and_heading_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write(
                root,
                "doc.md",
                (
                    "# Root\n\n"
                    "```markdown\n"
                    "## Fake Heading\n"
                    "```\n\n"
                    "## Parent A\n\n"
                    "### Shared\n\n"
                    "## Parent B\n\n"
                    "### Shared\n\n"
                    "## Sibling Parent\n\n"
                    "### Dup\n\n"
                    "### Dup\n\n"
                    "Paragraph with block ^b1\n"
                    "```\n"
                    "Fenced block ^fenced\n"
                    "```\n"
                ),
            )
            self.assertEqual(
                ontology_check.resolve_anchor(root, ontology_check.Anchor(path="doc.md", heading="Fake Heading")),
                ("missing", None),
            )
            self.assertEqual(
                ontology_check.resolve_anchor(root, ontology_check.Anchor(path="doc.md", heading="parent a")),
                ("missing", None),
            )
            self.assertEqual(
                ontology_check.resolve_anchor(root, ontology_check.Anchor(path="doc.md", heading="Shared")),
                ("ambiguous", None),
            )
            self.assertEqual(
                ontology_check.resolve_anchor(
                    root,
                    ontology_check.Anchor(path="doc.md", heading="Shared", heading_path=("Parent B",)),
                ),
                ("resolved", 13),
            )
            self.assertEqual(
                ontology_check.resolve_anchor(
                    root,
                    ontology_check.Anchor(path="doc.md", heading="Dup", heading_path=("Sibling Parent",)),
                ),
                ("ambiguous", None),
            )
            self.assertEqual(
                ontology_check.resolve_anchor(root, ontology_check.Anchor(path="doc.md", block_id="^b1")),
                ("resolved", 21),
            )
            self.assertEqual(
                ontology_check.resolve_anchor(root, ontology_check.Anchor(path="doc.md", block_id="^fenced")),
                ("missing", None),
            )

    def test_symbol_symbol_path_doc_root_and_line_hint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write(
                root,
                "data.json",
                json.dumps({"a": {"b": 1}, "a.b": 2, "only_dotted": {"k": 3}}),
            )
            _write(
                root,
                "data.yaml",
                "schema_version: 1\nsection:\n  item: ok\n",
            )
            _write(
                root,
                "mod.py",
                (
                    "CONST = 1\n"
                    "def unique_fn():\n"
                    "    return 1\n"
                    "if True:\n"
                    "    DUP = 1\n"
                    "else:\n"
                    "    DUP = 2\n"
                ),
            )
            self.assertEqual(
                ontology_check.resolve_anchor(root, ontology_check.Anchor(path="data.json", symbol="only_dotted.k"))[0],
                "resolved",
            )
            self.assertEqual(
                ontology_check.resolve_anchor(root, ontology_check.Anchor(path="data.json", symbol="a.b"))[0],
                "ambiguous",
            )
            self.assertEqual(
                ontology_check.resolve_anchor(
                    root, ontology_check.Anchor(path="data.json", symbol_path=("a.b",))
                )[0],
                "resolved",
            )
            self.assertEqual(
                ontology_check.resolve_anchor(root, ontology_check.Anchor(path="data.yaml", symbol="section.item"))[0],
                "resolved",
            )
            self.assertEqual(
                ontology_check.resolve_anchor(root, ontology_check.Anchor(path="mod.py", symbol="unique_fn")),
                ("resolved", 2),
            )
            self.assertEqual(
                ontology_check.resolve_anchor(root, ontology_check.Anchor(path="mod.py", symbol="DUP")),
                ("ambiguous", None),
            )
            self.assertEqual(
                ontology_check.resolve_anchor(root, ontology_check.Anchor(path="mod.py", doc_root=True)),
                ("resolved", 1),
            )
            self.assertEqual(
                ontology_check.resolve_anchor(root, ontology_check.Anchor(path="mod.py", line_hint=2)),
                ("missing_locator", None),
            )

    def test_bare_line_hint_fails_class_c_and_shifted_line_hint_warns_class_b(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _minimal_vault(root)
            _write(
                root,
                ".agents/ontology/system/harness/stale.yaml",
                (
                    "schema_version: 1\n"
                    "domain: harness\n"
                    "scope: sys\n"
                    "entities:\n"
                    "  - id: sys:harness:capability:stale-hint\n"
                    "    kind: capability\n"
                    "    name: stale\n"
                    "    provenance: agent_inference\n"
                    '    review_status: "proposed"\n'
                    "    anchors:\n"
                    '      - path: ".agents/skills/harness-aware/references/demo.md"\n'
                    '        heading: "Official Capabilities & Carik Parity"\n'
                    "        line_hint: 99\n"
                    "    approval_evidence: []\n"
                ),
            )
            findings = ontology_check.check_ontology(root, mode="factory")
            self.assertEqual([f.severity for f in findings], ["B"])
            self.assertEqual(findings[0].code, "STALE_LINE_HINT")

            _write(
                root,
                ".agents/ontology/system/harness/bare.yaml",
                (
                    "schema_version: 1\n"
                    "domain: harness\n"
                    "scope: sys\n"
                    "entities:\n"
                    "  - id: sys:harness:capability:bare-hint\n"
                    "    kind: capability\n"
                    "    name: bare\n"
                    "    provenance: agent_inference\n"
                    '    review_status: "proposed"\n'
                    "    anchors:\n"
                    '      - path: ".agents/skills/harness-aware/references/demo.md"\n'
                    "        line_hint: 3\n"
                    "    approval_evidence: []\n"
                ),
            )
            findings2 = ontology_check.check_ontology(root, mode="factory")
            self.assertTrue(
                any(f.severity == "C" and f.code == "MISSING_STRUCTURAL_LOCATOR" for f in findings2),
                findings2,
            )


class TestApprovalEligibilityAndGraph(unittest.TestCase):
    def test_d5_approval_classes_and_non_laundering(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _minimal_vault(root)
            _write(
                root,
                "docs/design/2026-12-27-demo.md",
                "# Demo\n\n## Proposed design\n\nText\n\n## Update History\n\n- Approved\n",
            )
            _write(
                root,
                "notes/meeting-minutes/2026-12-27--decision.md",
                "# Minutes\n\n## Final Decisions\n\nApproved.\n",
            )
            _write(
                root,
                ".agents/memory/owner-ruling.md",
                "---\nsource: owner decision in chat\n---\n\n# Owner Ruling\n\nApproved.\n",
            )
            _write(
                root,
                ".agents/approvals/stage1.md",
                "# Stage 1 Approval\n\n## Decision\n\nApproved.\n",
            )
            _write(
                root,
                ".agents/sessions/runs/run-1/monitor/rec-ledger.jsonl",
                json.dumps({"event": "position", "run_id": "run-1", "decision_key": "REC-1"}) + "\n",
            )
            _write(
                root,
                ".agents/carik-release.json",
                json.dumps({"release_version": "0.9.10", "release_digest": "abc123"}),
            )

            base_rec = {
                "id": "sys:harness:capability:c1",
                "provenance": "owner_statement",
                "review_status": "approved",
                "anchors": [
                    {
                        "path": ".agents/skills/harness-aware/references/demo.md",
                        "heading": "Official Capabilities & Carik Parity",
                    }
                ],
            }
            for cls_name, ev in [
                ("class1", [{"path": "docs/design/2026-12-27-demo.md", "heading": "Update History"}]),
                ("class2", [{"path": "notes/meeting-minutes/2026-12-27--decision.md", "heading": "Final Decisions"}]),
                ("class3", [{"path": ".agents/memory/owner-ruling.md", "heading": "Owner Ruling"}]),
                ("class4", [{"path": ".agents/approvals/stage1.md", "heading": "Decision"}]),
                ("class5", [{"path": ".agents/sessions/runs/run-1/monitor/rec-ledger.jsonl", "symbol": "REC-1"}]),
            ]:
                with self.subTest(cls_name=cls_name):
                    rec = dict(base_rec, approval_evidence=ev)
                    self.assertEqual(ontology_check.check_approval_evidence(rec, root, mode="factory"), [])

            for bad_name, rec in [
                (
                    "proposed_section",
                    dict(
                        base_rec,
                        approval_evidence=[{"path": "docs/design/2026-12-27-demo.md", "heading": "Proposed design"}],
                    ),
                ),
                ("empty_evidence", dict(base_rec, provenance="agent_inference", approval_evidence=[])),
                (
                    "missing_file",
                    dict(
                        base_rec,
                        approval_evidence=[{"path": "docs/design/missing.md", "heading": "Update History"}],
                    ),
                ),
            ]:
                with self.subTest(bad_name=bad_name):
                    findings = ontology_check.check_approval_evidence(rec, root, mode="factory")
                    self.assertTrue(
                        any(f.code == "INELIGIBLE_APPROVAL_EVIDENCE" for f in findings),
                        findings,
                    )

            class_6a = dict(
                base_rec,
                approval_evidence=[{"path": ".agents/carik-release.json", "symbol": "release_digest"}],
            )
            self.assertEqual(ontology_check.check_approval_evidence(class_6a, root, mode="child"), [])
            self.assertTrue(
                any(
                    f.code == "INELIGIBLE_APPROVAL_EVIDENCE"
                    for f in ontology_check.check_approval_evidence(class_6a, root, mode="factory")
                )
            )
            ws_6a = dict(class_6a, id="ws:harness:capability:local")
            self.assertTrue(
                any(
                    f.code == "INELIGIBLE_APPROVAL_EVIDENCE"
                    for f in ontology_check.check_approval_evidence(ws_6a, root, mode="child")
                )
            )

            valid_6b = {
                "id": "sys:governance:rule:file-over-app",
                "provenance": "owner_statement",
                "review_status": "approved",
                "anchors": [{"path": "CARIK-CHARTER.md", "heading": "File-Over-App"}],
                "approval_evidence": [{"path": "CARIK-CHARTER.md", "heading": "File-Over-App"}],
            }
            self.assertEqual(ontology_check.check_approval_evidence(valid_6b, root, mode="factory"), [])

            bad_6b_domain = dict(valid_6b, id="sys:harness:capability:not-gov")
            self.assertTrue(
                any(
                    f.code == "INELIGIBLE_APPROVAL_EVIDENCE"
                    for f in ontology_check.check_approval_evidence(bad_6b_domain, root, mode="factory")
                )
            )

            bad_6b_mismatch = dict(
                valid_6b,
                approval_evidence=[{"path": "CREATIVE-LAW.md", "heading": "Product invariants"}],
            )
            self.assertTrue(
                any(
                    f.code == "INELIGIBLE_APPROVAL_EVIDENCE"
                    for f in ontology_check.check_approval_evidence(bad_6b_mismatch, root, mode="factory")
                )
            )

            proposed_ok = dict(base_rec, provenance="agent_inference", review_status="proposed", approval_evidence=[])
            self.assertEqual(ontology_check.check_approval_evidence(proposed_ok, root, mode="factory"), [])

    def test_duplicate_ids_cycles_and_supersession_rules(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _minimal_vault(root)
            _write(
                root,
                ".agents/ontology/system/harness/a.yaml",
                (
                    "schema_version: 1\n"
                    "domain: harness\n"
                    "scope: sys\n"
                    "entities:\n"
                    "  - id: sys:harness:capability:dup\n"
                    "    kind: capability\n"
                    "    name: dup\n"
                    "    provenance: agent_inference\n"
                    '    review_status: "proposed"\n'
                    "    anchors:\n"
                    '      - path: ".agents/skills/harness-aware/references/demo.md"\n'
                    '        heading: "Official Capabilities & Carik Parity"\n'
                    "    approval_evidence: []\n"
                    "links:\n"
                    "  - id: sys:harness:link:c1\n"
                    "    from: sys:harness:capability:n1\n"
                    "    relation: requires\n"
                    "    to: sys:harness:capability:n2\n"
                    "    provenance: agent_inference\n"
                    '    review_status: "proposed"\n'
                    "    evidence:\n"
                    '      - path: ".agents/skills/harness-aware/references/demo.md"\n'
                    '        heading: "Official Capabilities & Carik Parity"\n'
                    "    approval_evidence: []\n"
                    "  - id: sys:harness:link:c2\n"
                    "    from: sys:harness:capability:n2\n"
                    "    relation: requires\n"
                    "    to: sys:harness:capability:n3\n"
                    "    provenance: agent_inference\n"
                    '    review_status: "proposed"\n'
                    "    evidence:\n"
                    '      - path: ".agents/skills/harness-aware/references/demo.md"\n'
                    '        heading: "Official Capabilities & Carik Parity"\n'
                    "    approval_evidence: []\n"
                    "  - id: sys:harness:link:c3\n"
                    "    from: sys:harness:capability:n3\n"
                    "    relation: requires\n"
                    "    to: sys:harness:capability:n1\n"
                    "    provenance: agent_inference\n"
                    '    review_status: "proposed"\n'
                    "    evidence:\n"
                    '      - path: ".agents/skills/harness-aware/references/demo.md"\n'
                    '        heading: "Official Capabilities & Carik Parity"\n'
                    "    approval_evidence: []\n"
                ),
            )
            _write(
                root,
                ".agents/ontology/system/harness/b.yaml",
                (
                    "schema_version: 1\n"
                    "domain: harness\n"
                    "scope: sys\n"
                    "entities:\n"
                    "  - id: sys:harness:capability:dup\n"
                    "    kind: capability\n"
                    "    name: dup2\n"
                    "    provenance: agent_inference\n"
                    '    review_status: "proposed"\n'
                    "    anchors:\n"
                    '      - path: ".agents/skills/harness-aware/references/demo.md"\n'
                    '        heading: "Official Capabilities & Carik Parity"\n'
                    "    approval_evidence: []\n"
                    "  - id: sys:harness:capability:old\n"
                    "    kind: capability\n"
                    "    name: old\n"
                    "    provenance: agent_inference\n"
                    '    review_status: "proposed"\n'
                    "    anchors:\n"
                    '      - path: ".agents/skills/harness-aware/references/demo.md"\n'
                    '        heading: "Official Capabilities & Carik Parity"\n'
                    "    approval_evidence: []\n"
                    "  - id: sys:harness:capability:new\n"
                    "    kind: capability\n"
                    "    name: new\n"
                    "    provenance: agent_inference\n"
                    '    review_status: "proposed"\n'
                    "    supersedes:\n"
                    "      - sys:harness:capability:old\n"
                    "    anchors:\n"
                    '      - path: ".agents/skills/harness-aware/references/demo.md"\n'
                    '        heading: "Official Capabilities & Carik Parity"\n'
                    "    approval_evidence: []\n"
                ),
            )
            findings = ontology_check.check_ontology(root, mode="factory")
            codes = {f.code for f in findings if f.severity == "C"}
            self.assertIn("DUPLICATE_ID", codes)
            self.assertIn("DEPENDENCY_CYCLE", codes)
            self.assertIn("BROKEN_SUPERSESSION", codes)
            dup_findings = [f for f in findings if f.code == "DUPLICATE_ID"]
            self.assertTrue(
                any("a.yaml" in f.message and "b.yaml" in f.message for f in dup_findings),
                dup_findings,
            )


class TestProjectionAndPredecessorR3(unittest.TestCase):
    def test_r3_l1_child_projection_preserves_proposed_and_rewrites_approved(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _minimal_vault(root)
            _write(
                root,
                "docs/design/2026-12-27-demo.md",
                "# Demo\n\n## Update History\n\n- Owner approved\n",
            )
            raw = (
                "schema_version: 1\n"
                "domain: harness\n"
                "scope: sys\n"
                "entities:\n"
                "  - id: sys:harness:capability:prop\n"
                "    kind: capability\n"
                "    name: prop\n"
                "    provenance: agent_inference\n"
                '    review_status: "proposed"\n'
                "    anchors:\n"
                '      - path: ".agents/skills/harness-aware/references/demo.md"\n'
                '        heading: "Official Capabilities & Carik Parity"\n'
                "    approval_evidence: []\n"
                "  - id: sys:harness:capability:appr\n"
                "    kind: capability\n"
                "    name: appr\n"
                "    provenance: owner_statement\n"
                '    review_status: "approved"\n'
                "    anchors:\n"
                '      - path: ".agents/skills/harness-aware/references/demo.md"\n'
                '        heading: "Official Capabilities & Carik Parity"\n'
                "    approval_evidence:\n"
                '      - path: "docs/design/2026-12-27-demo.md"\n'
                '        heading: "Update History"\n'
                "  - id: sys:harness:capability:sup\n"
                "    kind: capability\n"
                "    name: sup\n"
                "    provenance: owner_statement\n"
                '    review_status: "superseded"\n'
                "    anchors:\n"
                '      - path: ".agents/skills/harness-aware/references/demo.md"\n'
                '        heading: "Official Capabilities & Carik Parity"\n'
                "    approval_evidence:\n"
                '      - path: "docs/design/2026-12-27-demo.md"\n'
                '        heading: "Update History"\n'
            )
            projected_text, omitted = ontology_check.rewrite_sys_yaml_for_child_profile(
                raw, root, target_profile="app-build"
            )
            self.assertIsNotNone(projected_text)
            self.assertEqual(len(omitted), 1)

            factory_doc = ontology_check.parse_ontology_yaml(raw)
            child_doc = ontology_check.parse_ontology_yaml(projected_text)
            child_by_id = {e["id"]: e for e in child_doc["entities"]}
            factory_by_id = {e["id"]: e for e in factory_doc["entities"]}

            self.assertEqual(child_by_id["sys:harness:capability:prop"]["review_status"], "proposed")
            self.assertNotIn("sys:harness:capability:sup", child_by_id)

            f_appr = dict(factory_by_id["sys:harness:capability:appr"])
            c_appr = dict(child_by_id["sys:harness:capability:appr"])
            self.assertEqual(
                c_appr["approval_evidence"],
                [{"path": ".agents/carik-release.json", "symbol": "release_digest"}],
            )
            f_appr.pop("approval_evidence")
            c_appr.pop("approval_evidence")
            self.assertEqual(f_appr, c_appr)

            bad_raw = (
                "schema_version: 1\n"
                "domain: harness\n"
                "scope: sys\n"
                "entities:\n"
                "  - id: sys:harness:capability:bad-appr\n"
                "    kind: capability\n"
                "    name: bad\n"
                "    provenance: agent_inference\n"
                '    review_status: "approved"\n'
                "    anchors:\n"
                '      - path: ".agents/skills/harness-aware/references/demo.md"\n'
                '        heading: "Official Capabilities & Carik Parity"\n'
                "    approval_evidence: []\n"
            )
            with self.assertRaises(ValueError):
                ontology_check.rewrite_sys_yaml_for_child_profile(
                    bad_raw, root, target_profile="app-build"
                )

    def test_r3_l2_unshipped_predecessor_child_vs_factory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _minimal_vault(root)
            _write(
                root,
                ".agents/carik-release.json",
                json.dumps({"release_version": "0.9.10", "release_digest": "deadbeef"}),
            )
            _write(
                root,
                ".agents/ontology/system/harness/sup.yaml",
                (
                    "schema_version: 1\n"
                    "domain: harness\n"
                    "scope: sys\n"
                    "entities:\n"
                    "  - id: sys:harness:interface:current\n"
                    "    kind: interface\n"
                    "    name: current\n"
                    "    provenance: owner_statement\n"
                    '    review_status: "approved"\n'
                    "    supersedes: [sys:harness:interface:legacy]\n"
                    "    anchors:\n"
                    '      - path: ".agents/skills/harness-aware/references/demo.md"\n'
                    '        heading: "Official Capabilities & Carik Parity"\n'
                    "    approval_evidence:\n"
                    '      - path: ".agents/carik-release.json"\n'
                    '        symbol: "release_digest"\n'
                ),
            )
            child_findings = ontology_check.check_ontology(root, mode="child")
            self.assertEqual([f.severity for f in child_findings], ["B"])
            self.assertEqual(child_findings[0].code, "PREDECESSOR_NOT_DISTRIBUTED")

            factory_findings = ontology_check.check_ontology(root, mode="factory")
            self.assertTrue(
                any(
                    f.severity == "C" and f.code == "MISSING_SUPERSESSION_PREDECESSOR"
                    for f in factory_findings
                ),
                factory_findings,
            )

            _write(
                root,
                ".agents/ontology/workspace/harness/ws_sup.yaml",
                (
                    "schema_version: 1\n"
                    "domain: harness\n"
                    "scope: ws\n"
                    "entities:\n"
                    "  - id: ws:harness:interface:local-new\n"
                    "    kind: interface\n"
                    "    name: local-new\n"
                    "    provenance: observed_event\n"
                    '    review_status: "proposed"\n'
                    "    supersedes: [ws:harness:interface:local-missing]\n"
                    "    anchors:\n"
                    '      - path: ".agents/skills/harness-aware/references/demo.md"\n'
                    '        heading: "Official Capabilities & Carik Parity"\n'
                    "    approval_evidence: []\n"
                ),
            )
            ws_child = ontology_check.check_ontology(root, mode="child")
            self.assertTrue(
                any(
                    f.severity == "C"
                    and f.code == "MISSING_SUPERSESSION_PREDECESSOR"
                    and f.record_id == "ws:harness:interface:local-new"
                    for f in ws_child
                ),
                ws_child,
            )


class TestStage1QueriesAndCli(unittest.TestCase):
    def test_stage1_query_functions_label_proposed_and_avoid_sqlite(self) -> None:
        records = [
            {
                "id": "sys:harness:interface:iface-a",
                "kind": "interface",
                "name": "Iface A",
                "review_status": "proposed",
                "anchors": [
                    {
                        "path": ".agents/skills/harness-aware/references/demo.md",
                        "heading": "Official Capabilities & Carik Parity",
                    }
                ],
            },
            {
                "id": "sys:harness:interface:iface-b",
                "kind": "interface",
                "name": "Iface B",
                "review_status": "proposed",
                "anchors": [
                    {
                        "path": ".agents/skills/harness-aware/references/demo.md",
                        "heading": "Official Capabilities & Carik Parity",
                    }
                ],
            },
            {
                "id": "sys:harness:assessment:a-shell",
                "kind": "assessment",
                "subject": {
                    "interface": "sys:harness:interface:iface-a",
                    "version": "card-2026-12-17",
                    "platform": "macos",
                },
                "capability": "sys:harness:capability:local-shell-exec",
                "assessments": {
                    "documented": {
                        "value": "yes",
                        "evidence": [
                            {
                                "path": ".agents/skills/harness-aware/references/demo.md",
                                "heading": "Official Capabilities & Carik Parity",
                            }
                        ],
                    },
                    "observed": {"value": "unknown", "evidence": []},
                    "verified": {"value": "unknown", "evidence": []},
                    "available_now": {"value": "yes", "evidence": []},
                    "authorized": {"value": "unknown", "evidence": []},
                },
                "review_status": "proposed",
            },
            {
                "id": "sys:harness:link:rule-requires-hook",
                "from": "sys:harness:execution_mode:tier-2-native-subagent",
                "relation": "requires",
                "to": "sys:harness:capability:hook-sessionstart-firing",
                "review_status": "proposed",
                "evidence": [
                    {
                        "path": ".agents/skills/harness-aware/references/demo.md",
                        "heading": "Official Capabilities & Carik Parity",
                    }
                ],
            },
        ]
        cmp_res = ontology_check.compare_interfaces(
            records, "sys:harness:interface:iface-a", "sys:harness:interface:iface-b"
        )
        self.assertTrue(cmp_res["interfaces_distinct"])
        self.assertEqual(cmp_res["available_now_reset"], "unknown")
        self.assertEqual(cmp_res["sys_catalog_review_label"], "proposed/unreviewed")
        cap_entry = cmp_res["capabilities"]["sys:harness:capability:local-shell-exec"]
        self.assertEqual(cap_entry["from"]["documented"], "yes")
        self.assertEqual(cap_entry["from"]["documented_review_label"], "proposed/unreviewed")
        self.assertEqual(cap_entry["from"]["available_now"], "unknown")
        self.assertEqual(cap_entry["to"]["documented"], "unknown")

        impact = ontology_check.trace_capability_impact(
            records, "sys:harness:capability:hook-sessionstart-firing"
        )
        self.assertIn("sys:harness:execution_mode:tier-2-native-subagent", impact["impacted_ids"])
        self.assertEqual(impact["sys_catalog_review_label"], "proposed/unreviewed")

        tier = ontology_check.evaluate_tier_readiness(
            records,
            "sys:harness:interface:iface-a",
            required_tier="tier-2",
            session_assessments=[],
        )
        self.assertEqual(tier["verdict"], "BLOCKED")

        gate = ontology_check.evaluate_action_gate(
            {
                "id": "ws:harness:assessment:demo",
                "subject": {
                    "interface": "sys:harness:interface:iface-a",
                    "version": "1.0",
                    "session": "s1",
                },
                "capability": "sys:harness:capability:hook-pretooluse-blocking",
                "assessments": {
                    "documented": {"value": "yes", "evidence": []},
                    "observed": {"value": "yes", "evidence": []},
                    "verified": {"value": "unknown", "evidence": []},
                    "available_now": {"value": "yes", "evidence": []},
                    "authorized": {"value": "no", "evidence": []},
                },
                "review_status": "proposed",
            }
        )
        self.assertFalse(gate["allowed"])
        self.assertEqual(gate["reason"], "missing_authorization")
        self.assertEqual(gate["safety_parity"], "text-enforced")
        self.assertNotIn("sqlite3", sys.modules)

    def test_cli_exit_codes_and_json_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _minimal_vault(root)
            _write(
                root,
                ".agents/ontology/system/harness/ok.yaml",
                (
                    "schema_version: 1\n"
                    "domain: harness\n"
                    "scope: sys\n"
                    "entities:\n"
                    "  - id: sys:harness:capability:ok\n"
                    "    kind: capability\n"
                    "    name: ok\n"
                    "    provenance: agent_inference\n"
                    '    review_status: "proposed"\n'
                    "    anchors:\n"
                    '      - path: ".agents/skills/harness-aware/references/demo.md"\n'
                    '        heading: "Official Capabilities & Carik Parity"\n'
                    "        line_hint: 999\n"
                    "    approval_evidence: []\n"
                ),
            )
            script = Path(__file__).resolve().parent / "ontology_check.py"
            res = subprocess.run(
                [sys.executable, "-B", str(script), "--vault", str(root), "--mode", "factory", "--json"],
                capture_output=True,
                text=True,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            payload = json.loads(res.stdout)
            self.assertEqual(payload["class_c_count"], 0)
            self.assertEqual(payload["class_b_count"], 1)

            _write(
                root,
                ".agents/ontology/system/harness/err.yaml",
                "schema_version: 1\ndomain: harness\nscope: sys\nbad: yes\n",
            )
            res_err = subprocess.run(
                [sys.executable, "-B", str(script), "--vault", str(root), "--mode", "factory", "--json"],
                capture_output=True,
                text=True,
            )
            self.assertEqual(res_err.returncode, 1)
            payload_err = json.loads(res_err.stdout)
            self.assertGreater(payload_err["class_c_count"], 0)

    def test_r2_med1_l5_class5_class2_class3_and_projection_verification(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _minimal_vault(root)
            _write(
                root,
                ".agents/skills/pane-management/scripts/rec-ledger.py",
                "def fake():\n    return 1\n",
            )
            _write(root, "docs/REC-notes.md", "# Notes\n\n## REC-9\n\nNot a monitor ledger.\n")
            _write(
                root,
                "notes/meeting-minutes/2026-12-27--m.md",
                "# Minutes\n\n## Attendance\n\nAlice\n\n## Final Decisions\n\nApproved ^dec-1\n",
            )
            _write(
                root,
                ".agents/memory/non-owner.md",
                "---\nsource: https://example.com/blog\n---\n\n# Blog Fact\n\nText.\n",
            )
            _write(
                root,
                ".agents/sessions/runs/run-1/monitor/rec-ledger.jsonl",
                json.dumps({"event": "position", "run_id": "run-1", "decision_key": "REC-1"}) + "\n",
            )

            bad_cases = [
                (
                    "rec-ledger-py-doc-root",
                    [{"path": ".agents/skills/pane-management/scripts/rec-ledger.py", "doc_root": True}],
                ),
                (
                    "rec-substring-path",
                    [{"path": "docs/REC-notes.md", "heading": "REC-9"}],
                ),
                (
                    "unresolved-block-id-minutes",
                    [{"path": "notes/meeting-minutes/2026-12-27--m.md", "block_id": "^missing-id"}],
                ),
                (
                    "minutes-doc-root-no-decision-heading",
                    [{"path": "notes/meeting-minutes/2026-12-27--m.md", "doc_root": True}],
                ),
                (
                    "minutes-attendance-not-decision",
                    [{"path": "notes/meeting-minutes/2026-12-27--m.md", "heading": "Attendance"}],
                ),
                (
                    "memory-non-owner-source",
                    [{"path": ".agents/memory/non-owner.md", "heading": "Blog Fact"}],
                ),
            ]
            for label, ev in bad_cases:
                with self.subTest(case=label):
                    raw = ontology_check.dump_ontology_yaml(
                        {
                            "schema_version": 1,
                            "domain": "harness",
                            "scope": "sys",
                            "entities": [
                                {
                                    "id": "sys:harness:capability:launder",
                                    "kind": "capability",
                                    "name": "Launder",
                                    "provenance": "agent_inference",
                                    "review_status": "approved",
                                    "anchors": [
                                        {
                                            "path": ".agents/skills/harness-aware/references/demo.md",
                                            "heading": "Official Capabilities & Carik Parity",
                                        }
                                    ],
                                    "approval_evidence": ev,
                                }
                            ],
                        }
                    )
                    _write(root, ".agents/ontology/system/harness/launder.yaml", raw)
                    findings = ontology_check.check_ontology(root, mode="factory")
                    self.assertTrue(
                        any(f.severity == "C" and f.code == "INELIGIBLE_APPROVAL_EVIDENCE" for f in findings),
                        (label, findings),
                    )
                    with self.assertRaises(ValueError, msg=f"Projection failed to reject {label}"):
                        ontology_check.rewrite_sys_yaml_for_child_profile(
                            raw, root, target_profile="app-build"
                        )

            valid_c5 = ontology_check.dump_ontology_yaml(
                {
                    "schema_version": 1,
                    "domain": "harness",
                    "scope": "sys",
                    "entities": [
                        {
                            "id": "sys:harness:capability:legit",
                            "kind": "capability",
                            "name": "Legit",
                            "provenance": "owner_statement",
                            "review_status": "approved",
                            "anchors": [
                                {
                                    "path": ".agents/skills/harness-aware/references/demo.md",
                                    "heading": "Official Capabilities & Carik Parity",
                                }
                            ],
                            "approval_evidence": [
                                {
                                    "path": ".agents/sessions/runs/run-1/monitor/rec-ledger.jsonl",
                                    "symbol": "REC-1",
                                }
                            ],
                        }
                    ],
                }
            )
            _write(root, ".agents/ontology/system/harness/launder.yaml", valid_c5)
            self.assertEqual(ontology_check.check_ontology(root, mode="factory"), [])
            proj, omitted = ontology_check.rewrite_sys_yaml_for_child_profile(
                valid_c5, root, target_profile="app-build"
            )
            self.assertIsNotNone(proj)
            self.assertEqual(omitted, [])

    def test_r2_l1_single_parser_parity_edge_cases(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _minimal_vault(root)
            comma_in_seq = (
                "schema_version: 1\n"
                "domain: harness\n"
                "scope: sys\n"
                "entities:\n"
                "  - id: sys:harness:capability:comma\n"
                "    kind: capability\n"
                "    name: Comma\n"
                '    aliases: ["a, b", c]\n'
                "    provenance: agent_inference\n"
                '    review_status: "proposed"\n'
                "    anchors:\n"
                '      - path: ".agents/skills/harness-aware/references/demo.md"\n'
                '        heading: "Official Capabilities & Carik Parity"\n'
                "    approval_evidence: []\n"
            )
            parsed = ontology_check.parse_ontology_yaml(comma_in_seq)
            self.assertEqual(parsed["entities"][0]["aliases"], ["a, b", "c"])
            proj, omitted = ontology_check.rewrite_sys_yaml_for_child_profile(
                comma_in_seq, root, target_profile="app-build"
            )
            self.assertIsNotNone(proj)
            self.assertEqual(omitted, [])
            assert proj is not None
            self.assertEqual(
                ontology_check.parse_ontology_yaml(proj)["entities"][0]["aliases"],
                ["a, b", "c"],
            )

            bad_single_quote = (
                "schema_version: 1\n"
                "domain: harness\n"
                "scope: sys\n"
                "entities:\n"
                "  - id: sys:harness:capability:sq\n"
                "    name: 'a' b'\n"
                "    provenance: agent_inference\n"
                '    review_status: "proposed"\n'
                "    anchors:\n"
                '      - path: ".agents/skills/harness-aware/references/demo.md"\n'
                '        heading: "Official Capabilities & Carik Parity"\n'
                "    approval_evidence: []\n"
            )
            with self.assertRaises(ontology_check.OntologyYamlError):
                ontology_check.parse_ontology_yaml(bad_single_quote)
            with self.assertRaises(ValueError):
                ontology_check.rewrite_sys_yaml_for_child_profile(
                    bad_single_quote, root, target_profile="app-build"
                )


class TestStage2ProjectionAndQueries(unittest.TestCase):
    def _seed_skills_vault(self, root: Path) -> None:
        _minimal_vault(root)
        _write(
            root,
            "docs/design/2026-12-27-demo.md",
            "# Demo\n\n## Update History\n\n- Owner approved\n",
        )
        _write(
            root,
            ".agents/skills/manifest.json",
            json.dumps(
                {
                    "harness_owned": {
                        "confidence": {"category": "behavior"},
                        "id-prose": {"category": "knowledge-work"},
                        "restate-goal": {"category": "knowledge-work"},
                        "pane-management": {"category": "software-engineering"},
                    },
                    "retired": ["anti-translationese"],
                }
            ),
        )
        for slug in ("confidence", "id-prose", "restate-goal", "pane-management"):
            _write(
                root,
                f".agents/skills/{slug}/SKILL.md",
                f"# {slug}\n\n## Purpose\n\nPurpose for {slug}.\n\n## Procedure\n\nRun {slug}.\n",
            )
        _write(
            root,
            ".agents/skills/factory-only-doc.md",
            "# Factory Only\n\n## Details\n\nFactory only content.\n",
        )

    def test_profile_aware_projection_public_app_build_and_tree_pruning(self) -> None:
        import spawn_vault

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._seed_skills_vault(root)

            multi_raw = (
                "schema_version: 1\n"
                "domain: skills\n"
                "scope: sys\n"
                "entities:\n"
                "  - id: sys:skills:skill:confidence\n"
                "    kind: skill\n"
                "    name: confidence\n"
                "    provenance: agent_inference\n"
                '    review_status: "proposed"\n'
                "    anchors:\n"
                '      - path: ".agents/skills/confidence/SKILL.md"\n'
                '        heading: "Purpose"\n'
                "    approval_evidence: []\n"
                "  - id: sys:skills:skill:id-prose\n"
                "    kind: skill\n"
                "    name: id-prose\n"
                "    provenance: owner_statement\n"
                '    review_status: "approved"\n'
                "    anchors:\n"
                '      - path: ".agents/skills/id-prose/SKILL.md"\n'
                '        heading: "Purpose"\n'
                "    approval_evidence:\n"
                '      - path: "docs/design/2026-12-27-demo.md"\n'
                '        heading: "Update History"\n'
                "  - id: sys:skills:skill:restate-goal\n"
                "    kind: skill\n"
                "    name: restate-goal\n"
                "    provenance: agent_inference\n"
                '    review_status: "proposed"\n'
                "    anchors:\n"
                '      - path: ".agents/skills/restate-goal/SKILL.md"\n'
                '        heading: "Purpose"\n'
                "    approval_evidence: []\n"
                "  - id: sys:skills:skill:pane-management\n"
                "    kind: skill\n"
                "    name: pane-management\n"
                "    provenance: agent_inference\n"
                '    review_status: "proposed"\n'
                "    anchors:\n"
                '      - path: ".agents/skills/pane-management/SKILL.md"\n'
                '        heading: "Purpose"\n'
                "    approval_evidence: []\n"
                "  - id: sys:skills:skill:anti-translationese\n"
                "    kind: skill\n"
                "    name: anti-translationese\n"
                "    replaced_by: sys:skills:skill:id-prose\n"
                "    provenance: agent_inference\n"
                '    review_status: "retired"\n'
                "    anchors:\n"
                '      - path: ".agents/skills/manifest.json"\n'
                '        symbol: "retired"\n'
                "    approval_evidence: []\n"
                "  - id: sys:harness:capability:dropped-cap\n"
                "    kind: capability\n"
                "    name: Dropped Cap\n"
                "    provenance: agent_inference\n"
                '    review_status: "proposed"\n'
                "    anchors:\n"
                '      - path: ".agents/skills/factory-only-doc.md"\n'
                '        heading: "Details"\n'
                "    approval_evidence: []\n"
                "links:\n"
                "  - id: sys:skills:link:conf-ok\n"
                "    from: sys:skills:skill:confidence\n"
                "    relation: requires\n"
                "    to: sys:skills:skill:id-prose\n"
                "    provenance: agent_inference\n"
                '    review_status: "proposed"\n'
                "    evidence:\n"
                '      - path: ".agents/skills/confidence/SKILL.md"\n'
                '        heading: "Procedure"\n'
                "    approval_evidence: []\n"
                "  - id: sys:skills:link:restate-edge\n"
                "    from: sys:skills:skill:restate-goal\n"
                "    relation: requires\n"
                "    to: sys:skills:skill:confidence\n"
                "    provenance: agent_inference\n"
                '    review_status: "proposed"\n'
                "    evidence:\n"
                '      - path: ".agents/skills/restate-goal/SKILL.md"\n'
                '        heading: "Procedure"\n'
                "    approval_evidence: []\n"
                "  - id: sys:skills:link:pane-edge\n"
                "    from: sys:skills:skill:pane-management\n"
                "    relation: requires\n"
                "    to: sys:skills:skill:confidence\n"
                "    provenance: agent_inference\n"
                '    review_status: "proposed"\n'
                "    evidence:\n"
                '      - path: ".agents/skills/pane-management/SKILL.md"\n'
                '        heading: "Procedure"\n'
                "    approval_evidence: []\n"
                "  - id: sys:skills:link:dropped-cap-edge\n"
                "    from: sys:skills:skill:confidence\n"
                "    relation: requires\n"
                "    to: sys:harness:capability:dropped-cap\n"
                "    provenance: agent_inference\n"
                '    review_status: "proposed"\n'
                "    evidence:\n"
                '      - path: ".agents/skills/confidence/SKILL.md"\n'
                '        heading: "Procedure"\n'
                "    approval_evidence: []\n"
                "  - id: sys:skills:link:id-prose-replaces-anti\n"
                "    from: sys:skills:skill:id-prose\n"
                "    relation: replaces\n"
                "    to: sys:skills:skill:anti-translationese\n"
                "    provenance: agent_inference\n"
                '    review_status: "proposed"\n'
                "    evidence:\n"
                '      - path: ".agents/skills/manifest.json"\n'
                '        symbol: "retired"\n'
                "    approval_evidence: []\n"
            )

            public_shipped = {
                ".agents/skills/manifest.json",
                ".agents/skills/confidence/SKILL.md",
                ".agents/skills/id-prose/SKILL.md",
                ".agents/skills/restate-goal/SKILL.md",
                ".agents/carik-release.json",
            }
            pub_text, _ = spawn_vault.project_sys_ontology_yaml(
                multi_raw,
                root,
                target_profile="public",
                shipped_rel_paths=public_shipped,
                allowed_skill_slugs={"confidence", "id-prose", "restate-goal"},
                allowed_retired_slugs=set(),
            )
            self.assertIsNotNone(pub_text)
            assert pub_text is not None
            pub_doc = ontology_check.parse_ontology_yaml(pub_text)
            pub_ent_ids = {e["id"] for e in pub_doc["entities"]}
            self.assertEqual(
                pub_ent_ids,
                {
                    "sys:skills:skill:confidence",
                    "sys:skills:skill:id-prose",
                    "sys:skills:skill:restate-goal",
                },
            )
            pub_link_ids = {l["id"] for l in pub_doc["links"]}
            self.assertEqual(pub_link_ids, {"sys:skills:link:conf-ok", "sys:skills:link:restate-edge"})
            pub_by_id = {e["id"]: e for e in pub_doc["entities"]}
            self.assertEqual(pub_by_id["sys:skills:skill:confidence"]["review_status"], "proposed")

            factory_by_id = {e["id"]: e for e in ontology_check.parse_ontology_yaml(multi_raw)["entities"]}
            f_appr = dict(factory_by_id["sys:skills:skill:id-prose"])
            c_appr = dict(pub_by_id["sys:skills:skill:id-prose"])
            self.assertEqual(
                c_appr["approval_evidence"],
                [{"path": ".agents/carik-release.json", "symbol": "release_digest"}],
            )
            f_appr.pop("approval_evidence")
            c_appr.pop("approval_evidence")
            self.assertEqual(f_appr, c_appr)

            retired_only_raw = (
                "schema_version: 1\n"
                "domain: skills\n"
                "scope: sys\n"
                "entities:\n"
                "  - id: sys:skills:skill:anti-translationese\n"
                "    kind: skill\n"
                "    name: anti-translationese\n"
                "    replaced_by: sys:skills:skill:id-prose\n"
                "    provenance: agent_inference\n"
                '    review_status: "retired"\n'
                "    anchors:\n"
                '      - path: ".agents/skills/manifest.json"\n'
                '        symbol: "retired"\n'
                "    approval_evidence: []\n"
                "links:\n"
                "  - id: sys:skills:link:id-prose-replaces-anti\n"
                "    from: sys:skills:skill:id-prose\n"
                "    relation: replaces\n"
                "    to: sys:skills:skill:anti-translationese\n"
                "    provenance: agent_inference\n"
                '    review_status: "proposed"\n'
                "    evidence:\n"
                '      - path: ".agents/skills/manifest.json"\n'
                '        symbol: "retired"\n'
                "    approval_evidence: []\n"
            )
            empty_ret, _ = spawn_vault.project_sys_ontology_yaml(
                retired_only_raw,
                root,
                target_profile="public",
                shipped_rel_paths=public_shipped,
                allowed_skill_slugs={"confidence", "id-prose", "restate-goal"},
                allowed_retired_slugs=set(),
            )
            self.assertIsNone(empty_ret)

            pub_with_ret, _ = spawn_vault.project_sys_ontology_yaml(
                retired_only_raw,
                root,
                target_profile="public",
                shipped_rel_paths=public_shipped,
                allowed_skill_slugs={"confidence", "id-prose", "restate-goal"},
                allowed_retired_slugs={"anti-translationese"},
            )
            self.assertIsNotNone(pub_with_ret)
            assert pub_with_ret is not None
            pub_ret_doc = ontology_check.parse_ontology_yaml(pub_with_ret)
            self.assertEqual([e["id"] for e in pub_ret_doc["entities"]], ["sys:skills:skill:anti-translationese"])
            self.assertEqual(pub_ret_doc["entities"][0]["review_status"], "retired")
            self.assertEqual([l["id"] for l in pub_ret_doc["links"]], ["sys:skills:link:id-prose-replaces-anti"])

            ab_text, _ = spawn_vault.project_sys_ontology_yaml(
                multi_raw,
                root,
                target_profile="app-build",
                allowed_skill_slugs={"confidence", "pane-management", "id-prose"},
                allowed_retired_slugs={"anti-translationese"},
            )
            self.assertIsNotNone(ab_text)
            assert ab_text is not None
            ab_doc = ontology_check.parse_ontology_yaml(ab_text)
            ab_by_id = {e["id"]: e for e in ab_doc["entities"]}
            self.assertNotIn("sys:skills:skill:restate-goal", ab_by_id)
            self.assertIn("sys:skills:skill:pane-management", ab_by_id)
            self.assertEqual(
                ab_by_id["sys:skills:skill:anti-translationese"]["replaced_by"],
                "sys:skills:skill:id-prose",
            )
            self.assertNotIn("sys:skills:link:restate-edge", {l["id"] for l in ab_doc["links"]})

            ab_no_succ, _ = spawn_vault.project_sys_ontology_yaml(
                retired_only_raw,
                root,
                target_profile="app-build",
                allowed_skill_slugs={"confidence"},
                allowed_retired_slugs={"anti-translationese"},
            )
            self.assertIsNotNone(ab_no_succ)
            assert ab_no_succ is not None
            self.assertIsNone(ontology_check.parse_ontology_yaml(ab_no_succ)["entities"][0]["replaced_by"])

            sys_dir = root / ".agents" / "ontology" / "system"
            _write(
                root,
                ".agents/ontology/system/harness/z_caps.yaml",
                (
                    "schema_version: 1\n"
                    "domain: harness\n"
                    "scope: sys\n"
                    "entities:\n"
                    "  - id: sys:harness:capability:dropped-cap\n"
                    "    kind: capability\n"
                    "    name: Dropped Cap\n"
                    "    provenance: agent_inference\n"
                    '    review_status: "proposed"\n'
                    "    anchors:\n"
                    '      - path: ".agents/skills/factory-only-doc.md"\n'
                    '        heading: "Details"\n'
                    "    approval_evidence: []\n"
                ),
            )
            _write(
                root,
                ".agents/ontology/system/skills/links.yaml",
                (
                    "schema_version: 1\n"
                    "domain: skills\n"
                    "scope: sys\n"
                    "links:\n"
                    "  - id: sys:skills:link:needs-dropped\n"
                    "    from: sys:skills:skill:confidence\n"
                    "    relation: requires\n"
                    "    to: sys:harness:capability:dropped-cap\n"
                    "    provenance: agent_inference\n"
                    '    review_status: "proposed"\n'
                    "    evidence:\n"
                    '      - path: ".agents/skills/confidence/SKILL.md"\n'
                    '        heading: "Procedure"\n'
                    "    approval_evidence: []\n"
                ),
            )
            _write(
                root,
                ".agents/ontology/system/skills/retired.yaml",
                retired_only_raw,
            )
            projected_tree, _ = spawn_vault.project_sys_ontology_tree(
                root,
                sys_dir,
                target_profile="public",
                shipped_rel_paths=public_shipped,
                allowed_skill_slugs={"confidence", "id-prose"},
                allowed_retired_slugs=set(),
            )
            self.assertEqual(projected_tree, {})

    def test_retired_reference_class_b_advisory_and_negative_control(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._seed_skills_vault(root)
            _write(
                root,
                ".agents/ontology/system/skills/catalog.yaml",
                (
                    "schema_version: 1\n"
                    "domain: skills\n"
                    "scope: sys\n"
                    "entities:\n"
                    "  - id: sys:skills:skill:id-prose\n"
                    "    kind: skill\n"
                    "    name: id-prose\n"
                    "    provenance: agent_inference\n"
                    '    review_status: "proposed"\n'
                    "    anchors:\n"
                    '      - path: ".agents/skills/id-prose/SKILL.md"\n'
                    '        heading: "Purpose"\n'
                    "    approval_evidence: []\n"
                ),
            )
            _write(
                root,
                ".agents/ontology/system/skills/retired.yaml",
                (
                    "schema_version: 1\n"
                    "domain: skills\n"
                    "scope: sys\n"
                    "entities:\n"
                    "  - id: sys:skills:skill:anti-translationese\n"
                    "    kind: skill\n"
                    "    name: anti-translationese\n"
                    "    replaced_by: sys:skills:skill:id-prose\n"
                    "    provenance: agent_inference\n"
                    '    review_status: "retired"\n'
                    "    anchors:\n"
                    '      - path: ".agents/skills/manifest.json"\n'
                    '        symbol: "retired"\n'
                    "    approval_evidence: []\n"
                ),
            )
            ws_active_raw = (
                "schema_version: 1\n"
                "domain: skills\n"
                "scope: ws\n"
                "links:\n"
                "  - id: ws:skills:link:uses-active\n"
                "    from: ws:skills:skill:local-editor\n"
                "    relation: requires\n"
                "    to: sys:skills:skill:id-prose\n"
                "    provenance: observed_event\n"
                '    review_status: "proposed"\n'
                "    evidence:\n"
                '      - path: ".agents/skills/id-prose/SKILL.md"\n'
                '        heading: "Purpose"\n'
                "    approval_evidence: []\n"
            )
            ws_file = _write(root, ".agents/ontology/workspace/skills/local.yaml", ws_active_raw)
            self.assertEqual(ontology_check.check_ontology(root, mode="factory"), [])

            ws_retired_raw = (
                "schema_version: 1\n"
                "domain: skills\n"
                "scope: ws\n"
                "links:\n"
                "  - id: ws:skills:link:uses-retired\n"
                "    from: ws:skills:skill:local-editor\n"
                "    relation: requires\n"
                "    to: sys:skills:skill:anti-translationese\n"
                "    provenance: observed_event\n"
                '    review_status: "proposed"\n'
                "    evidence:\n"
                '      - path: ".agents/skills/manifest.json"\n'
                '        symbol: "retired"\n'
                "    approval_evidence: []\n"
            )
            ws_file.write_text(ws_retired_raw, encoding="utf-8")
            findings = ontology_check.check_ontology(root, mode="factory")
            self.assertEqual([(f.severity, f.code) for f in findings], [("B", "RETIRED_REFERENCE")])
            self.assertEqual(findings[0].record_id, "ws:skills:link:uses-retired")
            self.assertIn("sys:skills:skill:anti-translationese", findings[0].message)
            self.assertIn("sys:skills:skill:id-prose", findings[0].message)
            self.assertEqual(ws_file.read_text(encoding="utf-8"), ws_retired_raw)

    def test_stage2_query_functions_and_no_sqlite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._seed_skills_vault(root)
            records = [
                {
                    "id": "sys:harness:capability:os-sandbox-exec",
                    "kind": "capability",
                    "name": "OS sandbox-exec",
                    "review_status": "proposed",
                    "anchors": [{"path": ".agents/skills/harness-aware/references/demo.md", "heading": "Official Capabilities & Carik Parity"}],
                },
                {
                    "id": "sys:skills:skill:pane-management",
                    "kind": "skill",
                    "name": "pane-management",
                    "triggers": ["siapkan pane", "atur pane"],
                    "review_status": "proposed",
                    "anchors": [{"path": ".agents/skills/pane-management/SKILL.md", "heading": "Purpose"}],
                },
                {
                    "id": "sys:skills:skill:orca-bots",
                    "kind": "skill",
                    "name": "orca-bots",
                    "triggers": ["audit bot"],
                    "review_status": "proposed",
                    "anchors": [{"path": ".agents/skills/confidence/SKILL.md", "heading": "Purpose"}],
                },
                {
                    "id": "sys:skills:skill:anti-translationese",
                    "kind": "skill",
                    "name": "anti-translationese",
                    "replaced_by": "sys:skills:skill:id-prose",
                    "review_status": "retired",
                    "anchors": [{"path": ".agents/skills/manifest.json", "symbol": "retired"}],
                },
                {
                    "id": "sys:skills:skill:id-prose",
                    "kind": "skill",
                    "name": "id-prose",
                    "triggers": ["rombak bahasa Indonesia"],
                    "review_status": "proposed",
                    "anchors": [{"path": ".agents/skills/id-prose/SKILL.md", "heading": "Purpose"}],
                },
                {
                    "id": "sys:skills:link:pane-req-sbx",
                    "from": "sys:skills:skill:pane-management",
                    "relation": "requires",
                    "to": "sys:harness:capability:os-sandbox-exec",
                    "review_status": "proposed",
                    "evidence": [{"path": ".agents/skills/pane-management/SKILL.md", "heading": "Procedure"}],
                },
                {
                    "id": "sys:skills:link:orca-conflicts-pane",
                    "from": "sys:skills:skill:orca-bots",
                    "relation": "conflicts_with",
                    "to": "sys:skills:skill:pane-management",
                    "precedence_rule": "AGENTS.md local Carik precedence",
                    "review_status": "proposed",
                    "evidence": [{"path": ".agents/skills/confidence/SKILL.md", "heading": "Purpose"}],
                },
                {
                    "id": "sys:skills:link:id-prose-replaces-anti",
                    "from": "sys:skills:skill:id-prose",
                    "relation": "replaces",
                    "to": "sys:skills:skill:anti-translationese",
                    "review_status": "proposed",
                    "evidence": [{"path": ".agents/skills/manifest.json", "symbol": "retired"}],
                    "approval_evidence": [],
                },
                {
                    "id": "ws:skills:link:legacy-ref",
                    "from": "ws:skills:skill:custom",
                    "relation": "requires",
                    "to": "sys:skills:skill:anti-translationese",
                    "review_status": "proposed",
                    "_source_file": ".agents/ontology/workspace/skills/local.yaml",
                    "evidence": [{"path": ".agents/skills/manifest.json", "symbol": "retired"}],
                },
            ]

            blocked = ontology_check.evaluate_skill_prerequisites(
                records, "sys:skills:skill:pane-management", session_assessments=[]
            )
            self.assertFalse(blocked["ready"])
            self.assertFalse(blocked["silent_swap_allowed"])
            self.assertEqual(blocked["triggers"], ["siapkan pane", "atur pane"])
            self.assertEqual(
                [m["capability_id"] for m in blocked["missing_capabilities"]],
                ["sys:harness:capability:os-sandbox-exec"],
            )
            self.assertEqual(blocked["missing_capabilities"][0]["available_now"], "unknown")

            ready_res = ontology_check.evaluate_skill_prerequisites(
                records,
                "sys:skills:skill:pane-management",
                session_assessments=[
                    {
                        "id": "ws:harness:assessment:sbx-ok",
                        "capability": "sys:harness:capability:os-sandbox-exec",
                        "assessments": {
                            "available_now": {"value": "yes", "evidence": []},
                            "verified": {"value": "yes", "evidence": []},
                        },
                        "review_status": "proposed",
                    }
                ],
            )
            self.assertTrue(ready_res["ready"])
            self.assertEqual(ready_res["missing_capabilities"], [])

            self.assertEqual(ontology_check.detect_skill_dependency_cycles(records)["cycles"], [])
            cyclic_records = records + [
                {
                    "id": "ws:skills:link:c1",
                    "from": "ws:skills:skill:a",
                    "relation": "requires",
                    "to": "ws:skills:skill:b",
                    "review_status": "proposed",
                    "evidence": [{"path": ".agents/skills/confidence/SKILL.md", "heading": "Purpose"}],
                },
                {
                    "id": "ws:skills:link:c2",
                    "from": "ws:skills:skill:b",
                    "relation": "requires",
                    "to": "ws:skills:skill:a",
                    "review_status": "proposed",
                    "evidence": [{"path": ".agents/skills/confidence/SKILL.md", "heading": "Procedure"}],
                },
                {
                    "id": "ws:skills:link:t1",
                    "from": "ws:skills:skill:x",
                    "relation": "requires",
                    "to": "ws:skills:skill:y",
                    "review_status": "proposed",
                    "evidence": [{"path": ".agents/skills/confidence/SKILL.md", "heading": "Purpose"}],
                },
                {
                    "id": "ws:skills:link:t2",
                    "from": "ws:skills:skill:y",
                    "relation": "requires",
                    "to": "ws:skills:skill:z",
                    "review_status": "proposed",
                    "evidence": [{"path": ".agents/skills/confidence/SKILL.md", "heading": "Purpose"}],
                },
                {
                    "id": "ws:skills:link:t3",
                    "from": "ws:skills:skill:z",
                    "relation": "requires",
                    "to": "ws:skills:skill:x",
                    "review_status": "proposed",
                    "evidence": [{"path": ".agents/skills/confidence/SKILL.md", "heading": "Purpose"}],
                },
            ]
            cyc_res = ontology_check.detect_skill_dependency_cycles(cyclic_records)
            self.assertEqual(len(cyc_res["cycles"]), 2)
            self.assertTrue(all(c["link_ids"] and c["anchors"] for c in cyc_res["cycles"]))

            conflicts = ontology_check.find_skill_conflicts(
                records, ["sys:skills:skill:orca-bots", "sys:skills:skill:pane-management"]
            )
            self.assertEqual(len(conflicts["conflicts"]), 1)
            self.assertEqual(conflicts["conflicts"][0]["link_id"], "sys:skills:link:orca-conflicts-pane")
            self.assertEqual(conflicts["conflicts"][0]["precedence_rule"], "AGENTS.md local Carik precedence")
            self.assertEqual(
                ontology_check.find_skill_conflicts(records, ["sys:skills:skill:id-prose"])["conflicts"],
                [],
            )

            rep_prop = ontology_check.inspect_skill_replacements(
                records, "sys:skills:skill:anti-translationese", vault_root=root, mode="factory"
            )
            self.assertEqual(rep_prop["review_status"], "retired")
            self.assertFalse(rep_prop["auto_substitute"])
            self.assertEqual(len(rep_prop["candidates"]), 1)

            approved_records = [dict(r) for r in records]
            approved_records[7] = dict(
                approved_records[7],
                review_status="approved",
                approval_evidence=[{"path": "docs/design/2026-12-27-demo.md", "heading": "Update History"}],
            )
            rep_appr = ontology_check.inspect_skill_replacements(
                approved_records, "sys:skills:skill:anti-translationese", vault_root=root, mode="factory"
            )
            self.assertTrue(rep_appr["auto_substitute"])

            bad_appr_records = [dict(r) for r in records]
            bad_appr_records[7] = dict(bad_appr_records[7], review_status="approved", approval_evidence=[])
            rep_bad = ontology_check.inspect_skill_replacements(
                bad_appr_records, "sys:skills:skill:anti-translationese", vault_root=root, mode="factory"
            )
            self.assertFalse(rep_bad["auto_substitute"])

            retired_refs = ontology_check.find_retired_workspace_references(records)
            self.assertEqual(len(retired_refs), 1)
            self.assertEqual(retired_refs[0]["link_id"], "ws:skills:link:legacy-ref")
            self.assertEqual(retired_refs[0]["retired_target"], "sys:skills:skill:anti-translationese")
            self.assertEqual(retired_refs[0]["replaced_by"], "sys:skills:skill:id-prose")
            self.assertEqual(
                ontology_check.find_retired_workspace_references([r for r in records if r["id"] != "ws:skills:link:legacy-ref"]),
                [],
            )
            self.assertNotIn("sqlite3", sys.modules)


class TestStage3AndStage2Lows(unittest.TestCase):
    def test_stage2_l1_evaluate_skill_prerequisites_fail_closed(self) -> None:
        records = [
            {
                "id": "sys:skills:skill:id-prose",
                "kind": "skill",
                "name": "id-prose",
                "review_status": "proposed",
                "triggers": ["rombak bahasa Indonesia"],
                "anchors": [{"path": ".agents/skills/id-prose/SKILL.md", "heading": "Purpose"}],
            },
            {
                "id": "sys:skills:skill:anti-translationese",
                "kind": "skill",
                "name": "anti-translationese",
                "review_status": "retired",
                "replaced_by": "sys:skills:skill:id-prose",
                "anchors": [{"path": ".agents/skills/manifest.json", "symbol": "retired"}],
            },
            {
                "id": "sys:skills:skill:needs-missing",
                "kind": "skill",
                "name": "needs-missing",
                "review_status": "proposed",
                "anchors": [{"path": ".agents/skills/id-prose/SKILL.md", "heading": "Purpose"}],
            },
            {
                "id": "sys:skills:link:missing-req",
                "from": "sys:skills:skill:needs-missing",
                "relation": "requires",
                "to": "sys:skills:skill:ghost-skill",
                "review_status": "proposed",
                "evidence": [{"path": ".agents/skills/id-prose/SKILL.md", "heading": "Purpose"}],
            },
            {
                "id": "sys:skills:skill:needs-retired",
                "kind": "skill",
                "name": "needs-retired",
                "review_status": "proposed",
                "anchors": [{"path": ".agents/skills/id-prose/SKILL.md", "heading": "Purpose"}],
            },
            {
                "id": "sys:skills:link:retired-req",
                "from": "sys:skills:skill:needs-retired",
                "relation": "requires",
                "to": "sys:skills:skill:anti-translationese",
                "review_status": "proposed",
                "evidence": [{"path": ".agents/skills/id-prose/SKILL.md", "heading": "Purpose"}],
            },
        ]
        unknown = ontology_check.evaluate_skill_prerequisites(records, "sys:skills:skill:nonexistent-xyz")
        self.assertFalse(unknown["ready"])
        self.assertEqual(unknown["blocked_reason"], "unknown_skill")
        self.assertIsNone(unknown.get("replaced_by"))

        retired = ontology_check.evaluate_skill_prerequisites(records, "sys:skills:skill:anti-translationese")
        self.assertFalse(retired["ready"])
        self.assertEqual(retired["blocked_reason"], "retired_skill")
        self.assertEqual(retired.get("replaced_by"), "sys:skills:skill:id-prose")

        trans_missing = ontology_check.evaluate_skill_prerequisites(records, "sys:skills:skill:needs-missing")
        self.assertFalse(trans_missing["ready"])
        self.assertEqual(trans_missing["blocked_reason"], "missing_required_skill")

        trans_retired = ontology_check.evaluate_skill_prerequisites(records, "sys:skills:skill:needs-retired")
        self.assertFalse(trans_retired["ready"])
        self.assertEqual(trans_retired["blocked_reason"], "retired_required_skill")

    def test_stage2_l2_unresolved_ws_sys_reference_class_b(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _minimal_vault(root)
            _write(
                root,
                ".agents/skills/manifest.json",
                json.dumps({"harness_owned": {"confidence": {}}, "retired": ["anti-translationese"]}),
            )
            _write(root, ".agents/skills/confidence/SKILL.md", "# confidence\n\n## Purpose\n\nCheck.\n")
            _write(
                root,
                ".agents/ontology/system/skills/catalog.yaml",
                (
                    "schema_version: 1\n"
                    "domain: skills\n"
                    "scope: sys\n"
                    "entities:\n"
                    "  - id: sys:skills:skill:confidence\n"
                    "    kind: skill\n"
                    "    name: confidence\n"
                    "    provenance: agent_inference\n"
                    '    review_status: "proposed"\n'
                    "    anchors:\n"
                    '      - path: ".agents/skills/confidence/SKILL.md"\n'
                    '        heading: "Purpose"\n'
                    "    approval_evidence: []\n"
                    "  - id: sys:skills:skill:anti-translationese\n"
                    "    kind: skill\n"
                    "    name: anti-translationese\n"
                    "    provenance: agent_inference\n"
                    '    review_status: "retired"\n'
                    "    replaced_by: sys:skills:skill:confidence\n"
                    "    anchors:\n"
                    '      - path: ".agents/skills/manifest.json"\n'
                    '        symbol: "retired"\n'
                    "    approval_evidence: []\n"
                ),
            )
            _write(
                root,
                ".agents/ontology/workspace/skills/local.yaml",
                (
                    "schema_version: 1\n"
                    "domain: skills\n"
                    "scope: ws\n"
                    "links:\n"
                    "  - id: ws:skills:link:missing-omitted\n"
                    "    from: ws:skills:skill:custom\n"
                    "    relation: requires\n"
                    "    to: sys:skills:skill:catch-up\n"
                    "    provenance: observed_event\n"
                    '    review_status: "proposed"\n'
                    "    evidence:\n"
                    '      - path: ".agents/skills/confidence/SKILL.md"\n'
                    '        heading: "Purpose"\n'
                    "    approval_evidence: []\n"
                    "  - id: ws:skills:link:missing-nonexistent\n"
                    "    from: sys:skills:skill:nonexistent-xyz\n"
                    "    relation: requires\n"
                    "    to: sys:skills:skill:confidence\n"
                    "    provenance: observed_event\n"
                    '    review_status: "proposed"\n'
                    "    evidence:\n"
                    '      - path: ".agents/skills/confidence/SKILL.md"\n'
                    '        heading: "Purpose"\n'
                    "    approval_evidence: []\n"
                    "  - id: ws:skills:link:retired-hit\n"
                    "    from: ws:skills:skill:custom\n"
                    "    relation: requires\n"
                    "    to: sys:skills:skill:anti-translationese\n"
                    "    provenance: observed_event\n"
                    '    review_status: "proposed"\n'
                    "    evidence:\n"
                    '      - path: ".agents/skills/confidence/SKILL.md"\n'
                    '        heading: "Purpose"\n'
                    "    approval_evidence: []\n"
                    "  - id: ws:skills:link:active-hit\n"
                    "    from: ws:skills:skill:custom\n"
                    "    relation: requires\n"
                    "    to: sys:skills:skill:confidence\n"
                    "    provenance: observed_event\n"
                    '    review_status: "proposed"\n'
                    "    evidence:\n"
                    '      - path: ".agents/skills/confidence/SKILL.md"\n'
                    '        heading: "Purpose"\n'
                    "    approval_evidence: []\n"
                ),
            )
            findings = ontology_check.check_ontology(root, mode="child")
            self.assertEqual([f for f in findings if f.severity == "C"], [], findings)
            unresolved = [f for f in findings if f.severity == "B" and f.code == "UNRESOLVED_REFERENCE"]
            retired = [f for f in findings if f.severity == "B" and f.code == "RETIRED_REFERENCE"]
            self.assertEqual(
                {f.record_id for f in unresolved},
                {"ws:skills:link:missing-omitted", "ws:skills:link:missing-nonexistent"},
                findings,
            )
            self.assertEqual({f.record_id for f in retired}, {"ws:skills:link:retired-hit"}, findings)
            self.assertNotIn("ws:skills:link:active-hit", {f.record_id for f in findings})

    def test_stage2_l5_section_span_stale_line_hint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _minimal_vault(root)
            skill_md = "\n".join(
                [
                    "---",
                    "name: demo-skill",
                    "description: Demo",
                    "---",
                    "",
                    "# demo-skill",
                    "",
                    "## Purpose",
                    "",
                    "Purpose line.",
                    "",
                    "## Procedure",
                    "",
                    "1. Step one.",
                    "2. Binding step line 15.",
                    "3. Step three.",
                    "",
                    "## Rules & Boundaries",
                    "",
                    "Boundary line 20.",
                ]
            ) + "\n"
            _write(root, ".agents/skills/demo-skill/SKILL.md", skill_md)
            _write(
                root,
                ".agents/ontology/system/skills/span.yaml",
                (
                    "schema_version: 1\n"
                    "domain: skills\n"
                    "scope: sys\n"
                    "entities:\n"
                    "  - id: sys:skills:skill:in-span\n"
                    "    kind: skill\n"
                    "    name: in-span\n"
                    "    provenance: agent_inference\n"
                    '    review_status: "proposed"\n'
                    "    anchors:\n"
                    '      - path: ".agents/skills/demo-skill/SKILL.md"\n'
                    '        heading: "Procedure"\n'
                    "        line_hint: 15\n"
                    "    approval_evidence: []\n"
                    "  - id: sys:skills:skill:above-span\n"
                    "    kind: skill\n"
                    "    name: above-span\n"
                    "    provenance: agent_inference\n"
                    '    review_status: "proposed"\n'
                    "    anchors:\n"
                    '      - path: ".agents/skills/demo-skill/SKILL.md"\n'
                    '        heading: "Procedure"\n'
                    "        line_hint: 5\n"
                    "    approval_evidence: []\n"
                    "  - id: sys:skills:skill:below-span\n"
                    "    kind: skill\n"
                    "    name: below-span\n"
                    "    provenance: agent_inference\n"
                    '    review_status: "proposed"\n'
                    "    anchors:\n"
                    '      - path: ".agents/skills/demo-skill/SKILL.md"\n'
                    '        heading: "Procedure"\n'
                    "        line_hint: 20\n"
                    "    approval_evidence: []\n"
                ),
            )
            findings = ontology_check.check_ontology(root, mode="factory")
            self.assertEqual([f for f in findings if f.severity == "C"], [], findings)
            stale_ids = {f.record_id for f in findings if f.severity == "B" and f.code == "STALE_LINE_HINT"}
            self.assertNotIn("sys:skills:skill:in-span", stale_ids)
            self.assertEqual(stale_ids, {"sys:skills:skill:above-span", "sys:skills:skill:below-span"})

    def test_stage3_med1_owner_file_diverged_vs_anchor_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _minimal_vault(root)
            _write(root, "CARIK-CHARTER.md", "# Charter\n\n## File-Over-App\n\nPhysical files are authoritative.\n")
            _write(root, "AGENTS.md", "# Agents\n\n## Custom Team Heading\n\nRenamed by owner.\n")
            _write(root, "CREATIVE-LAW.md", "# Law\n\n## Custom Philosophy Heading\n\nRenamed by owner.\n")
            _write(
                root,
                ".agents/carik-release.json",
                json.dumps(
                    {
                        "schema_version": 1,
                        "profile": "app-build",
                        "release_version": "0.9.12",
                        "release_digest": "a" * 64,
                        "protected_user_paths": ["AGENTS.md", "WORKFLOW.md", "CREATIVE-LAW.md"],
                    }
                ),
            )
            _write(
                root,
                ".agents/ontology/system/governance/rules.yaml",
                (
                    "schema_version: 1\n"
                    "domain: governance\n"
                    "scope: sys\n"
                    "entities:\n"
                    "  - id: sys:governance:rule:charter-file-over-app\n"
                    "    kind: rule\n"
                    "    name: File-Over-App\n"
                    "    provenance: owner_statement\n"
                    '    review_status: "approved"\n'
                    "    anchors:\n"
                    '      - path: "CARIK-CHARTER.md"\n'
                    '        heading: "File-Over-App"\n'
                    "    approval_evidence:\n"
                    '      - path: "CARIK-CHARTER.md"\n'
                    '        heading: "File-Over-App"\n'
                    "  - id: sys:governance:rule:agents-diverged\n"
                    "    kind: rule\n"
                    "    name: Agents Diverged\n"
                    "    provenance: agent_inference\n"
                    '    review_status: "proposed"\n'
                    "    anchors:\n"
                    '      - path: "AGENTS.md"\n'
                    '        heading: "4. Intellectual Integrity"\n'
                    "    approval_evidence: []\n"
                    "  - id: sys:governance:approval_gate:law-diverged\n"
                    "    kind: approval_gate\n"
                    "    name: Law Diverged\n"
                    "    provenance: agent_inference\n"
                    '    review_status: "proposed"\n'
                    "    anchors:\n"
                    '      - path: "CREATIVE-LAW.md"\n'
                    '        heading: "2.4 Architectural Philosophy"\n'
                    "    approval_evidence: []\n"
                ),
            )
            findings = ontology_check.check_ontology(root, mode="child")
            self.assertEqual([f for f in findings if f.severity == "C"], [], findings)
            diverged = [f for f in findings if f.severity == "B" and f.code == "OWNER_FILE_DIVERGED"]
            self.assertEqual(
                {f.record_id for f in diverged},
                {"sys:governance:rule:agents-diverged", "sys:governance:approval_gate:law-diverged"},
                findings,
            )

            records = ontology_check.load_ontology_records(root)
            ev_report = ontology_check.inspect_record_evidence(records, root, mode="child")
            by_id = {r["id"]: r for r in ev_report["records"]}
            self.assertEqual(by_id["sys:governance:rule:agents-diverged"]["derived_status"], "unverified")
            self.assertFalse(by_id["sys:governance:rule:agents-diverged"]["e3_eligible"])
            self.assertEqual(by_id["sys:governance:approval_gate:law-diverged"]["derived_status"], "unverified")
            self.assertFalse(by_id["sys:governance:approval_gate:law-diverged"]["e3_eligible"])
            self.assertEqual(by_id["sys:governance:rule:charter-file-over-app"]["derived_status"], "verified")
            self.assertTrue(by_id["sys:governance:rule:charter-file-over-app"]["e3_eligible"])

            _write(root, "CARIK-CHARTER.md", "# Charter\n\n## Broken Charter Heading\n\nBroken.\n")
            broken_findings = ontology_check.check_ontology(root, mode="child")
            self.assertTrue(
                any(
                    f.severity == "C"
                    and f.code == "ANCHOR_MISSING"
                    and f.record_id == "sys:governance:rule:charter-file-over-app"
                    for f in broken_findings
                ),
                broken_findings,
            )

    def test_stage3_class6b_non_laundering_zero_approved_remap_and_placeholders(self) -> None:
        from scripts import spawn_vault

        anchor_map = getattr(spawn_vault, "PROFILE_GOVERNANCE_ANCHOR_MAP", None)
        self.assertIsInstance(anchor_map, dict)
        assert isinstance(anchor_map, dict)
        for key, mapped_heading in anchor_map.items():
            self.assertNotIn("{{", str(mapped_heading), f"Placeholder in mapped heading for {key}")
            self.assertNotIn("}}", str(mapped_heading), f"Placeholder in mapped heading for {key}")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _minimal_vault(root)
            _write(root, "CARIK-CHARTER.md", "# Charter\n\n## File-Over-App\n\nPhysical files are authoritative.\n")
            _write(root, "AGENTS.md", "# Agents\n\n## 1. Start here\n\nStart.\n")
            _write(root, "docs/design/2026-12-27-demo.md", "# Demo\n\n## Update History\n\n- Approved\n")
            _write(
                root,
                ".agents/ontology/system/governance/smuggle.yaml",
                (
                    "schema_version: 1\n"
                    "domain: governance\n"
                    "scope: sys\n"
                    "entities:\n"
                    "  - id: sys:governance:rule:smuggled\n"
                    "    kind: rule\n"
                    "    name: Smuggled\n"
                    "    provenance: owner_statement\n"
                    '    review_status: "approved"\n'
                    "    anchors:\n"
                    '      - path: "CARIK-CHARTER.md"\n'
                    '        heading: "File-Over-App"\n'
                    '      - path: "AGENTS.md"\n'
                    '        heading: "1. Start here"\n'
                    "    approval_evidence:\n"
                    '      - path: "CARIK-CHARTER.md"\n'
                    '        heading: "File-Over-App"\n'
                ),
            )
            smuggle_findings = ontology_check.check_ontology(root, mode="factory")
            self.assertTrue(
                any(
                    f.severity == "C"
                    and f.code == "INELIGIBLE_APPROVAL_EVIDENCE"
                    and f.record_id == "sys:governance:rule:smuggled"
                    for f in smuggle_findings
                ),
                smuggle_findings,
            )

            charter_raw = (
                "schema_version: 1\n"
                "domain: governance\n"
                "scope: sys\n"
                "entities:\n"
                "  - id: sys:governance:rule:charter-file-over-app\n"
                "    kind: rule\n"
                "    name: File-Over-App\n"
                "    profiles:\n"
                "      - factory\n"
                "      - app-build\n"
                "      - public\n"
                "    provenance: owner_statement\n"
                '    review_status: "approved"\n'
                "    anchors:\n"
                '      - path: "CARIK-CHARTER.md"\n'
                '        heading: "File-Over-App"\n'
                "        line_hint: 3\n"
                "    approval_evidence:\n"
                '      - path: "CARIK-CHARTER.md"\n'
                '        heading: "File-Over-App"\n'
                "        line_hint: 3\n"
                "  - id: sys:governance:rule:factory-only\n"
                "    kind: rule\n"
                "    name: Factory Only\n"
                "    profiles:\n"
                "      - factory\n"
                "    provenance: agent_inference\n"
                '    review_status: "proposed"\n'
                "    anchors:\n"
                '      - path: "AGENTS.md"\n'
                '        heading: "1. Start here"\n'
                "    approval_evidence: []\n"
                "  - id: sys:skills:skill:class1-approved\n"
                "    kind: skill\n"
                "    name: Class 1 Approved\n"
                "    provenance: owner_statement\n"
                '    review_status: "approved"\n'
                "    anchors:\n"
                '      - path: ".agents/skills/harness-aware/references/demo.md"\n'
                '        heading: "Official Capabilities & Carik Parity"\n'
                "    approval_evidence:\n"
                '      - path: "docs/design/2026-12-27-demo.md"\n'
                '        heading: "Update History"\n'
                "links:\n"
                "  - id: sys:governance:link:factory-only-link\n"
                "    from: sys:governance:rule:factory-only\n"
                "    relation: requires\n"
                "    to: sys:skills:skill:class1-approved\n"
                "    provenance: agent_inference\n"
                '    review_status: "proposed"\n'
                "    evidence:\n"
                '      - path: "AGENTS.md"\n'
                '        heading: "1. Start here"\n'
                "    approval_evidence: []\n"
            )
            proj_text, _ = spawn_vault.project_sys_ontology_yaml(
                charter_raw, root, target_profile="app-build"
            )
            self.assertIsNotNone(proj_text)
            assert proj_text is not None
            f_doc = ontology_check.parse_ontology_yaml(charter_raw)
            c_doc = ontology_check.parse_ontology_yaml(proj_text)
            f_by_id = {e["id"]: e for e in f_doc["entities"]}
            c_by_id = {e["id"]: e for e in c_doc["entities"]}
            self.assertEqual(
                c_by_id["sys:governance:rule:charter-file-over-app"],
                f_by_id["sys:governance:rule:charter-file-over-app"],
            )
            self.assertNotIn("sys:governance:rule:factory-only", c_by_id)
            self.assertEqual(c_doc.get("links", []), [])
            self.assertEqual(
                c_by_id["sys:skills:skill:class1-approved"]["approval_evidence"],
                [{"path": ".agents/carik-release.json", "symbol": "release_digest"}],
            )

            remap_approved_raw = (
                "schema_version: 1\n"
                "domain: governance\n"
                "scope: sys\n"
                "entities:\n"
                "  - id: sys:governance:rule:agents-bootstrap-reading-order\n"
                "    kind: rule\n"
                "    name: Remapped Approved\n"
                "    provenance: owner_statement\n"
                '    review_status: "approved"\n'
                "    anchors:\n"
                '      - path: "AGENTS.md"\n'
                '        heading: "1. Start here"\n'
                "    approval_evidence:\n"
                '      - path: "docs/design/2026-12-27-demo.md"\n'
                '        heading: "Update History"\n'
            )
            with self.assertRaises(ValueError):
                spawn_vault.project_sys_ontology_yaml(
                    remap_approved_raw, root, target_profile="app-build"
                )

    def test_stage3_queries_tc_x1_x2_x3_and_no_sqlite3(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _minimal_vault(root)
            _write(root, "AGENTS.md", "# Agents\n\n## 2. Reasoning and safety\n\nUse confidence.\n")
            _write(root, "CREATIVE-LAW.md", "# Law\n\n## Reasoning before work\n\nRequire confidence.\n")
            _write(root, "docs/design/2026-12-27-demo.md", "# Demo\n\n## Update History\n\n- Approved\n")
            _write(root, "notes/meeting-minutes/2026-12-20-dec.md", "# Dec\n\n## Final Decisions\n\n- A & C\n")
            _write(root, "notes/meeting-minutes/2026-12-28-dec.md", "# Dec\n\n## Final Decisions\n\n- B & D\n")
            _write(root, "notes/ambig.md", "# A\n\n## Dup\n\nx\n\n## Dup\n\ny\n")

            records = [
                {
                    "id": "sys:governance:rule:r1",
                    "kind": "rule",
                    "name": "R1",
                    "review_status": "approved",
                    "anchors": [{"path": "AGENTS.md", "heading": "2. Reasoning and safety"}],
                    "approval_evidence": [{"path": "docs/design/2026-12-27-demo.md", "heading": "Update History"}],
                    "_source_file": ".agents/ontology/system/governance/rules.yaml",
                },
                {
                    "id": "sys:governance:rule:r2",
                    "kind": "rule",
                    "name": "R2",
                    "review_status": "approved",
                    "anchors": [{"path": "CREATIVE-LAW.md", "heading": "Reasoning before work"}],
                    "approval_evidence": [{"path": "CREATIVE-LAW.md", "heading": "Reasoning before work"}],
                    "_source_file": ".agents/ontology/system/governance/rules.yaml",
                },
                {
                    "id": "sys:governance:link:l1",
                    "from": "sys:governance:rule:r1",
                    "relation": "requires",
                    "to": "sys:skills:skill:confidence",
                    "review_status": "approved",
                    "evidence": [{"path": "AGENTS.md", "heading": "2. Reasoning and safety"}],
                    "approval_evidence": [{"path": "docs/design/2026-12-27-demo.md", "heading": "Update History"}],
                    "_source_file": ".agents/ontology/system/governance/links.yaml",
                },
                {
                    "id": "sys:governance:link:l1-dup",
                    "from": "sys:governance:rule:r1",
                    "relation": "constrains",
                    "to": "sys:skills:skill:confidence",
                    "review_status": "approved",
                    "evidence": [{"path": "AGENTS.md", "heading": "2. Reasoning and safety"}],
                    "approval_evidence": [{"path": "docs/design/2026-12-27-demo.md", "heading": "Update History"}],
                    "_source_file": ".agents/ontology/system/governance/links.yaml",
                },
                {
                    "id": "ws:governance:link:prose-cite",
                    "from": "ws:project:note:memo",
                    "relation": "cites",
                    "to": "sys:skills:skill:confidence",
                    "review_status": "approved",
                    "evidence": [{"path": "AGENTS.md", "heading": "2. Reasoning and safety"}],
                    "approval_evidence": [{"path": "docs/design/2026-12-27-demo.md", "heading": "Update History"}],
                    "_source_file": ".agents/ontology/workspace/notes.yaml",
                },
                {
                    "id": "sys:governance:link:prop",
                    "from": "sys:governance:rule:r2",
                    "relation": "requires",
                    "to": "sys:skills:skill:confidence",
                    "review_status": "proposed",
                    "evidence": [{"path": "CREATIVE-LAW.md", "heading": "Reasoning before work"}],
                    "approval_evidence": [],
                    "_source_file": ".agents/ontology/system/governance/links.yaml",
                },
                {
                    "id": "ws:governance:link:broken-appr",
                    "from": "sys:governance:rule:r2",
                    "relation": "requires",
                    "to": "sys:skills:skill:confidence",
                    "review_status": "approved",
                    "evidence": [{"path": "CREATIVE-LAW.md", "heading": "Reasoning before work"}],
                    "approval_evidence": [],
                    "_source_file": ".agents/ontology/workspace/bad.yaml",
                },
            ]
            impact = ontology_check.analyze_impact(
                records, "sys:skills:skill:confidence", vault_root=root, mode="factory"
            )
            self.assertEqual(impact["approved_from_ids"], ["sys:governance:rule:r1"])
            self.assertEqual(impact["approved_unique_from_count"], 1)
            self.assertEqual(impact["metric_active_rules_requiring_skill"], 1)
            self.assertEqual([e["id"] for e in impact["excluded_non_dependency_links"]], ["ws:governance:link:prose-cite"])
            self.assertEqual([e["id"] for e in impact["proposed_links"]], ["sys:governance:link:prop"])
            self.assertEqual([e["id"] for e in impact["unverified_links"]], ["ws:governance:link:broken-appr"])

            ev_records = [
                {
                    "id": "ws:governance:rule:missing-file",
                    "kind": "rule",
                    "review_status": "proposed",
                    "anchors": [{"path": "notes/deleted.md", "heading": "Gone"}],
                    "approval_evidence": [],
                    "_source_file": ".agents/ontology/workspace/ev.yaml",
                },
                {
                    "id": "ws:governance:rule:ambig",
                    "kind": "rule",
                    "review_status": "proposed",
                    "anchors": [{"path": "notes/ambig.md", "heading": "Dup"}],
                    "approval_evidence": [],
                    "_source_file": ".agents/ontology/workspace/ev.yaml",
                },
                {
                    "id": "ws:governance:rule:inelig",
                    "kind": "rule",
                    "review_status": "approved",
                    "anchors": [{"path": "AGENTS.md", "heading": "2. Reasoning and safety"}],
                    "approval_evidence": [{"path": "AGENTS.md", "heading": "2. Reasoning and safety"}],
                    "_source_file": ".agents/ontology/workspace/ev.yaml",
                },
            ]
            ev_res = ontology_check.inspect_record_evidence(ev_records, root, mode="factory")
            self.assertEqual(ev_res["records_deleted"], 0)
            for item in ev_res["records"]:
                self.assertEqual(item["derived_status"], "unverified")
                self.assertFalse(item["e3_eligible"])
                self.assertFalse(item["approved_effective"])
                self.assertTrue(item["broken_anchors"])

            dec_records = [
                {
                    "id": "ws:governance:rule:dec-a",
                    "kind": "rule",
                    "date": "2026-12-20",
                    "review_status": "superseded",
                    "superseded_by": "ws:governance:rule:dec-b",
                    "anchors": [{"path": "notes/meeting-minutes/2026-12-20-dec.md", "heading": "Final Decisions"}],
                    "approval_evidence": [{"path": "notes/meeting-minutes/2026-12-20-dec.md", "heading": "Final Decisions"}],
                },
                {
                    "id": "ws:governance:rule:dec-b",
                    "kind": "rule",
                    "date": "2026-12-28",
                    "review_status": "approved",
                    "supersedes": ["ws:governance:rule:dec-a"],
                    "anchors": [{"path": "notes/meeting-minutes/2026-12-28-dec.md", "heading": "Final Decisions"}],
                    "approval_evidence": [{"path": "notes/meeting-minutes/2026-12-28-dec.md", "heading": "Final Decisions"}],
                },
                {
                    "id": "ws:governance:rule:dec-c",
                    "kind": "rule",
                    "date": "2026-12-20",
                    "review_status": "approved",
                    "anchors": [{"path": "notes/meeting-minutes/2026-12-20-dec.md", "heading": "Final Decisions"}],
                    "approval_evidence": [{"path": "notes/meeting-minutes/2026-12-20-dec.md", "heading": "Final Decisions"}],
                },
                {
                    "id": "ws:governance:rule:dec-d",
                    "kind": "rule",
                    "date": "2026-12-28",
                    "review_status": "approved",
                    "anchors": [{"path": "notes/meeting-minutes/2026-12-28-dec.md", "heading": "Final Decisions"}],
                    "approval_evidence": [{"path": "notes/meeting-minutes/2026-12-28-dec.md", "heading": "Final Decisions"}],
                },
                {
                    "id": "ws:governance:link:c-conflicts-d",
                    "from": "ws:governance:rule:dec-c",
                    "relation": "conflicts_with",
                    "to": "ws:governance:rule:dec-d",
                    "review_status": "approved",
                    "evidence": [{"path": "notes/meeting-minutes/2026-12-28-dec.md", "heading": "Final Decisions"}],
                    "approval_evidence": [{"path": "notes/meeting-minutes/2026-12-28-dec.md", "heading": "Final Decisions"}],
                },
                {
                    "id": "ws:governance:rule:dec-unapproved-sup",
                    "kind": "rule",
                    "date": "2026-12-28",
                    "review_status": "proposed",
                    "supersedes": ["ws:governance:rule:dec-c"],
                    "anchors": [{"path": "notes/meeting-minutes/2026-12-28-dec.md", "heading": "Final Decisions"}],
                    "approval_evidence": [],
                },
            ]
            dec_res = ontology_check.evaluate_decision_status(dec_records, vault_root=root, mode="factory")
            self.assertEqual(dec_res["decisions"]["ws:governance:rule:dec-b"]["effective_status"], "active")
            self.assertEqual(dec_res["decisions"]["ws:governance:rule:dec-a"]["effective_status"], "superseded")
            self.assertTrue(dec_res["has_unresolved_conflicts"])
            self.assertIsNone(dec_res["winner"])
            self.assertFalse(dec_res["tie_broken_by_date"])
            self.assertTrue(dec_res["hold_for_owner"])
            self.assertEqual(len(dec_res["unresolved_conflicts"]), 1)
            self.assertTrue(dec_res["invalid_supersessions"])
            self.assertNotIn("sqlite3", sys.modules)

    def test_r2_med1_approved_child_record_on_missing_creative_law_is_class_c(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _minimal_vault(root)
            _write(root, "CARIK-CHARTER.md", "# Charter\n\n## File-Over-App\n\nPhysical files are authoritative.\n")
            _write(root, "CREATIVE-LAW.md", "# Project Law\n\n## 3. Product Invariants\n\nChild law.\n")
            _write(
                root,
                ".agents/carik-release.json",
                json.dumps(
                    {
                        "schema_version": 1,
                        "profile": "app-build",
                        "release_version": "0.9.12",
                        "release_digest": "a" * 64,
                        "protected_user_paths": ["AGENTS.md", "WORKFLOW.md", "CREATIVE-LAW.md"],
                    }
                ),
            )
            _write(
                root,
                ".agents/ontology/system/governance/rules.yaml",
                (
                    "schema_version: 1\n"
                    "domain: governance\n"
                    "scope: sys\n"
                    "entities:\n"
                    "  - id: sys:governance:rule:creative-law-product-invariants\n"
                    "    kind: rule\n"
                    "    name: Laundered Creative Law\n"
                    "    provenance: owner_statement\n"
                    '    review_status: "approved"\n'
                    "    anchors:\n"
                    '      - path: "CREATIVE-LAW.md"\n'
                    '        heading: "Product invariants"\n'
                    "    approval_evidence:\n"
                    '      - path: ".agents/carik-release.json"\n'
                    '        symbol: "release_digest"\n'
                    "  - id: sys:governance:approval_gate:goal-contract\n"
                    "    kind: approval_gate\n"
                    "    name: Proposed Diverged Law Gate\n"
                    "    provenance: agent_inference\n"
                    '    review_status: "proposed"\n'
                    "    anchors:\n"
                    '      - path: "CREATIVE-LAW.md"\n'
                    '        heading: "2.4 Architectural Philosophy"\n'
                    "    approval_evidence: []\n"
                ),
            )
            findings = ontology_check.check_ontology(root, mode="child")
            class_c = [f for f in findings if f.severity == "C"]
            class_b = [f for f in findings if f.severity == "B"]
            self.assertTrue(
                any(
                    f.code == "ANCHOR_MISSING"
                    and f.record_id == "sys:governance:rule:creative-law-product-invariants"
                    for f in class_c
                ),
                findings,
            )
            self.assertFalse(
                any(
                    f.code == "OWNER_FILE_DIVERGED"
                    and f.record_id == "sys:governance:rule:creative-law-product-invariants"
                    for f in class_b
                ),
                findings,
            )
            self.assertTrue(
                any(
                    f.code == "OWNER_FILE_DIVERGED"
                    and f.record_id == "sys:governance:approval_gate:goal-contract"
                    for f in class_b
                ),
                findings,
            )
            ev = ontology_check.inspect_record_evidence(
                ontology_check.load_ontology_records(root), root, mode="child"
            )
            by_id = {r["id"]: r for r in ev["records"]}
            self.assertEqual(
                by_id["sys:governance:rule:creative-law-product-invariants"]["broken_anchors"][0]["status"],
                "missing",
            )
            self.assertEqual(
                by_id["sys:governance:approval_gate:goal-contract"]["broken_anchors"][0]["status"],
                "owner_file_diverged",
            )

    def test_r2_low1_queries_fail_closed_without_vault_root(self) -> None:
        records = [
            {
                "id": "sys:governance:rule:fake-approved",
                "kind": "rule",
                "name": "Fake Approved",
                "date": "2026-12-28",
                "review_status": "approved",
                "anchors": [],
                "approval_evidence": [{"path": "notes/meeting-minutes/missing.md", "heading": "Final Decisions"}],
                "supersedes": ["sys:governance:rule:old-dec"],
            },
            {
                "id": "sys:governance:rule:old-dec",
                "kind": "rule",
                "name": "Old Decision",
                "date": "2026-12-20",
                "review_status": "superseded",
                "superseded_by": "sys:governance:rule:fake-approved",
                "anchors": [],
                "approval_evidence": [],
            },
            {
                "id": "sys:governance:link:fake-requires-confidence",
                "from": "sys:governance:rule:fake-approved",
                "relation": "requires",
                "to": "sys:skills:skill:confidence",
                "review_status": "approved",
                "evidence": [],
                "approval_evidence": [],
            },
        ]
        impact = ontology_check.analyze_impact(records, "sys:skills:skill:confidence")
        self.assertEqual(impact["approved_from_ids"], [])
        self.assertEqual(impact["approved_unique_from_count"], 0)
        self.assertEqual(impact["metric_active_rules_requiring_skill"], 0)
        self.assertEqual(len(impact["unverified_links"]), 1)
        self.assertEqual(impact["unverified_links"][0]["derived_status"], "unchecked")
        self.assertFalse(impact["unverified_links"][0]["e3_eligible"])

        dec_res = ontology_check.evaluate_decision_status(records)
        self.assertEqual(dec_res["verified_supersessions"], [])
        self.assertEqual(dec_res["decisions"]["sys:governance:rule:fake-approved"]["effective_status"], "unchecked")
        self.assertFalse(dec_res["decisions"]["sys:governance:rule:fake-approved"]["e3_eligible"])

    def test_r2_low2_projection_rejects_creative_law_class6b_in_child_profile(self) -> None:
        from scripts import spawn_vault

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _minimal_vault(root)
            _write(root, "CREATIVE-LAW.md", "# Law\n\n## Product invariants\n\nFactory product law.\n")
            raw = (
                "schema_version: 1\n"
                "domain: governance\n"
                "scope: sys\n"
                "entities:\n"
                "  - id: sys:governance:rule:creative-law-leak\n"
                "    kind: rule\n"
                "    name: Creative Law Leak\n"
                "    provenance: owner_statement\n"
                '    review_status: "approved"\n'
                "    anchors:\n"
                '      - path: "CREATIVE-LAW.md"\n'
                '        heading: "Product invariants"\n'
                "    approval_evidence:\n"
                '      - path: "CREATIVE-LAW.md"\n'
                '        heading: "Product invariants"\n'
            )
            with self.assertRaises(ValueError):
                spawn_vault.project_sys_ontology_yaml(raw, root, target_profile="app-build")
            with self.assertRaises(ValueError):
                spawn_vault.project_sys_ontology_yaml(raw, root, target_profile="public")

    def test_r2_low4_evaluate_skill_prerequisites_rejects_non_skill_ids(self) -> None:
        records = [
            {
                "id": "sys:governance:rule:charter-file-over-app",
                "kind": "rule",
                "name": "File-Over-App Constitutional Rule",
                "review_status": "approved",
                "anchors": [{"path": "CARIK-CHARTER.md", "heading": "File-Over-App"}],
            },
            {
                "id": "sys:harness:capability:os-sandbox-exec",
                "kind": "capability",
                "name": "os-sandbox-exec",
                "review_status": "proposed",
                "anchors": [{"path": "AGENTS.md", "heading": "1. Start here"}],
            },
        ]
        res_rule = ontology_check.evaluate_skill_prerequisites(
            records, "sys:governance:rule:charter-file-over-app"
        )
        self.assertFalse(res_rule["ready"])
        self.assertEqual(res_rule["blocked_reason"], "not_a_skill")

        res_cap = ontology_check.evaluate_skill_prerequisites(
            records, "sys:harness:capability:os-sandbox-exec"
        )
        self.assertFalse(res_cap["ready"])
        self.assertEqual(res_cap["blocked_reason"], "not_a_skill")

    def test_stage4_8_default_private_exclusion_and_case_insensitive_d6_containment(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _minimal_vault(root)
            _write(root, "PERSONA-PEMILIK.md", "# Persona Pemilik\n\n## Communication Style\n\nDirect tone.\n")
            _write(
                root,
                ".agents/ontology/private/owner.yaml",
                (
                    "schema_version: 1\n"
                    "domain: owner\n"
                    "scope: owner\n"
                    "entities:\n"
                    "  - id: owner:owner:preference:direct-tone\n"
                    "    kind: preference\n"
                    "    name: Direct Tone\n"
                    "    provenance: owner_statement\n"
                    '    review_status: "proposed"\n'
                    "    anchors:\n"
                    '      - path: "PERSONA-PEMILIK.md"\n'
                    '        heading: "Communication Style"\n'
                    "    approval_evidence: []\n"
                ),
            )
            default_recs = ontology_check.load_ontology_records(root)
            self.assertEqual(
                [r for r in default_recs if str(r.get("id", "")).startswith("owner:")],
                [],
            )
            opt_in_recs = ontology_check.load_ontology_records(root, include_private=True)
            self.assertEqual(
                [r["id"] for r in opt_in_recs if str(r.get("id", "")).startswith("owner:")],
                ["owner:owner:preference:direct-tone"],
            )
            findings = ontology_check.check_ontology(root, mode="factory")
            self.assertEqual([f for f in findings if f.severity == "C"], [])

            self.assertIsNotNone(ontology_check.check_anchor_containment("ws", "persona-pemilik.md", mode="factory"))
            self.assertIsNotNone(ontology_check.check_anchor_containment("ws", "Persona-Pemilik.md", mode="factory"))
            self.assertIsNotNone(
                ontology_check.check_anchor_containment("sys", ".agents/ontology/PRIVATE/owner.yaml", mode="factory")
            )
            self.assertIsNotNone(
                ontology_check.check_anchor_containment("ws", ".agents/ontology/Private/owner.yaml", mode="factory")
            )
            self.assertIsNone(ontology_check.check_anchor_containment("owner", "PERSONA-PEMILIK.md", mode="factory"))
            self.assertNotIn("sqlite3", sys.modules)

    def test_stage4_memory_query_active_facts_ignores_mtime_and_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _minimal_vault(root)
            _write(root, ".agents/Memory.md", "# Memory\n\n## Active facts\n\n- [[memory/new-fact]]\n")
            old_p = _write(
                root,
                ".agents/memory/old-fact.md",
                (
                    "---\n"
                    "fact_id: old-fact-20261125\n"
                    "status: superseded\n"
                    "scope: project\n"
                    "fact_key: repo-visibility\n"
                    "effective: 2026-11-25\n"
                    "source: owner decision\n"
                    "superseded_by: new-fact-20261127\n"
                    "---\n\nOld private repo fact.\n"
                ),
            )
            new_p = _write(
                root,
                ".agents/memory/new-fact.md",
                (
                    "---\n"
                    "fact_id: new-fact-20261127\n"
                    "status: active\n"
                    "scope: project\n"
                    "fact_key: repo-visibility\n"
                    "effective: 2026-11-27\n"
                    "source: owner decision\n"
                    "supersedes: [old-fact-20261125]\n"
                    "---\n\nNew public repo fact.\n"
                ),
            )
            _write(
                root,
                ".agents/memory/two-functions.md",
                (
                    "---\n"
                    "fact_id: two-functions-20261216\n"
                    "status: active\n"
                    "scope: product\n"
                    "fact_key: two-functions\n"
                    "effective: 2026-12-16\n"
                    "source: owner decision\n"
                    "---\n\nKnowledge Work and Software Engineering.\n"
                ),
            )
            _write(
                root,
                "notes/meeting-minutes/2026-11-27-repo.md",
                "# Repo Visibility\n\n## Final Decisions\n\nRepo is now public.\n",
            )
            os.utime(new_p, (1700000000, 1700000000))
            os.utime(old_p, (1800000000, 1800000000))

            records = [
                {
                    "id": "ws:memory:fact:repo-private",
                    "kind": "fact",
                    "scope": "project",
                    "fact_key": "repo-visibility",
                    "review_status": "superseded",
                    "superseded_by": "ws:memory:fact:repo-public",
                    "anchors": [{"path": ".agents/memory/old-fact.md", "doc_root": True}],
                    "approval_evidence": [{"path": "notes/meeting-minutes/2026-11-27-repo.md", "heading": "Final Decisions"}],
                    "_source_file": ".agents/ontology/workspace/memory/facts.yaml",
                },
                {
                    "id": "ws:memory:fact:repo-public",
                    "kind": "fact",
                    "scope": "project",
                    "fact_key": "repo-visibility",
                    "review_status": "approved",
                    "supersedes": ["ws:memory:fact:repo-private"],
                    "anchors": [
                        {"path": ".agents/memory/new-fact.md", "doc_root": True},
                        {"path": ".agents/Memory.md", "heading": "Active facts"},
                    ],
                    "approval_evidence": [{"path": "notes/meeting-minutes/2026-11-27-repo.md", "heading": "Final Decisions"}],
                    "_source_file": ".agents/ontology/workspace/memory/facts.yaml",
                },
                {
                    "id": "ws:memory:fact:two-functions",
                    "kind": "fact",
                    "scope": "product",
                    "fact_key": "two-functions",
                    "review_status": "approved",
                    "anchors": [{"path": ".agents/memory/two-functions.md", "doc_root": True}],
                    "approval_evidence": [{"path": ".agents/memory/two-functions.md", "doc_root": True}],
                    "_source_file": ".agents/ontology/workspace/memory/facts.yaml",
                },
                {
                    "id": "ws:memory:fact:bad-unapproved-sup",
                    "kind": "fact",
                    "scope": "project",
                    "fact_key": "repo-visibility",
                    "review_status": "proposed",
                    "supersedes": ["ws:memory:fact:repo-public"],
                    "anchors": [{"path": ".agents/memory/new-fact.md", "doc_root": True}],
                    "approval_evidence": [],
                    "_source_file": ".agents/ontology/workspace/memory/facts.yaml",
                },
                {
                    "id": "ws:memory:fact:bad-nonrecip",
                    "kind": "fact",
                    "scope": "project",
                    "fact_key": "nonrecip",
                    "review_status": "approved",
                    "supersedes": ["ws:memory:fact:two-functions"],
                    "anchors": [{"path": ".agents/memory/new-fact.md", "doc_root": True}],
                    "approval_evidence": [{"path": "notes/meeting-minutes/2026-11-27-repo.md", "heading": "Final Decisions"}],
                    "_source_file": ".agents/ontology/workspace/memory/facts.yaml",
                },
                {
                    "id": "ws:memory:fact:cyc-a",
                    "kind": "fact",
                    "scope": "project",
                    "fact_key": "cyc",
                    "review_status": "approved",
                    "supersedes": ["ws:memory:fact:cyc-b"],
                    "anchors": [{"path": ".agents/memory/new-fact.md", "doc_root": True}],
                    "approval_evidence": [{"path": "notes/meeting-minutes/2026-11-27-repo.md", "heading": "Final Decisions"}],
                    "_source_file": ".agents/ontology/workspace/memory/facts.yaml",
                },
                {
                    "id": "ws:memory:fact:cyc-b",
                    "kind": "fact",
                    "scope": "project",
                    "fact_key": "cyc",
                    "review_status": "approved",
                    "supersedes": ["ws:memory:fact:cyc-a"],
                    "anchors": [{"path": ".agents/memory/new-fact.md", "doc_root": True}],
                    "approval_evidence": [{"path": "notes/meeting-minutes/2026-11-27-repo.md", "heading": "Final Decisions"}],
                    "_source_file": ".agents/ontology/workspace/memory/facts.yaml",
                },
            ]
            res = ontology_check.query_active_facts(records, vault_root=root, mode="factory")
            self.assertIs(res["mtime_used"], False)
            active_ids = [f["id"] for f in res["active_facts"]]
            superseded_ids = [f["id"] for f in res["superseded_facts"]]
            self.assertIn("ws:memory:fact:repo-public", active_ids)
            self.assertIn("ws:memory:fact:two-functions", active_ids)
            self.assertNotIn("ws:memory:fact:repo-private", active_ids)
            self.assertEqual(superseded_ids, ["ws:memory:fact:repo-private"])
            self.assertEqual(len(res["verified_supersessions"]), 1)
            self.assertEqual(res["verified_supersessions"][0]["successor"], "ws:memory:fact:repo-public")
            self.assertEqual(res["verified_supersessions"][0]["predecessor"], "ws:memory:fact:repo-private")
            reasons = {item["reason"] for item in res["invalid_supersessions"]}
            self.assertIn("successor_not_verified_approved", reasons)
            self.assertIn("non_reciprocal_supersession", reasons)
            self.assertIn("supersession_cycle", reasons)
            pub_entry = [f for f in res["active_facts"] if f["id"] == "ws:memory:fact:repo-public"][0]
            self.assertEqual(pub_entry["effective"], "2026-11-27")
            self.assertTrue(pub_entry["anchors"])

            scoped = ontology_check.query_active_facts(
                records, vault_root=root, mode="factory", scope="product", fact_key="two-functions"
            )
            self.assertEqual([f["id"] for f in scoped["active_facts"]], ["ws:memory:fact:two-functions"])

            unchecked = ontology_check.query_active_facts(records, vault_root=None)
            self.assertIs(unchecked["mtime_used"], False)
            self.assertEqual(unchecked["active_facts"], [])
            self.assertEqual(unchecked["verified_supersessions"], [])
            self.assertTrue(unchecked["unverified_facts"])
            for uf in unchecked["unverified_facts"]:
                self.assertEqual(uf["derived_status"], "unchecked")
                self.assertFalse(uf["e3_eligible"])
            self.assertNotIn("sqlite3", sys.modules)

    def test_stage5_project_query_blocked_work_and_approved_negative_control(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _minimal_vault(root)
            _write(root, ".agents/Debt.md", "# Engineering Debt\n\n## DEBT-0099\n- status: open\n")
            _write(root, "docs/design/README.md", "# Design Docs\n\n## Approval\n\nOwner approval required in Update History.\n")
            _write(
                root,
                "docs/design/2026-12-28-draft-feature.md",
                (
                    "---\n"
                    "title: Draft Feature\n"
                    "status: draft\n"
                    "---\n\n# Draft Feature\n\n## Update History\n\n"
                    "| 2026-12-28 | worker | draft | Initial draft |\n"
                ),
            )
            _write(
                root,
                "docs/design/2026-12-27-approved-feature.md",
                (
                    "---\n"
                    "title: Approved Feature\n"
                    "status: approved\n"
                    "---\n\n# Approved Feature\n\n## Update History\n\n"
                    "| 2026-12-27 | owner | approved | Gate 2 approved |\n"
                ),
            )
            records = [
                {
                    "id": "ws:project:debt:debt-0099",
                    "kind": "debt",
                    "debt_status": "open",
                    "review_status": "proposed",
                    "anchors": [
                        {"path": ".agents/Debt.md", "heading": "DEBT-0099"},
                        {"path": "docs/design/README.md", "heading": "Approval"},
                    ],
                    "approval_evidence": [],
                    "_source_file": ".agents/ontology/workspace/project/work.yaml",
                },
                {
                    "id": "ws:project:design:draft-feature",
                    "kind": "design",
                    "design_status": "draft",
                    "review_status": "proposed",
                    "anchors": [{"path": "docs/design/2026-12-28-draft-feature.md", "heading": "Update History"}],
                    "approval_evidence": [],
                    "_source_file": ".agents/ontology/workspace/project/work.yaml",
                },
                {
                    "id": "ws:project:link:debt-0099-refs-draft",
                    "from": "ws:project:debt:debt-0099",
                    "relation": "references",
                    "to": "ws:project:design:draft-feature",
                    "review_status": "proposed",
                    "evidence": [{"path": ".agents/Debt.md", "heading": "DEBT-0099"}],
                    "approval_evidence": [],
                    "_source_file": ".agents/ontology/workspace/project/work.yaml",
                },
                {
                    "id": "ws:project:task:ready-task",
                    "kind": "task",
                    "review_status": "proposed",
                    "anchors": [{"path": "docs/design/README.md", "heading": "Approval"}],
                    "approval_evidence": [],
                    "_source_file": ".agents/ontology/workspace/project/work.yaml",
                },
                {
                    "id": "ws:project:design:approved-feature",
                    "kind": "design",
                    "design_status": "approved",
                    "review_status": "approved",
                    "anchors": [{"path": "docs/design/2026-12-27-approved-feature.md", "heading": "Update History"}],
                    "approval_evidence": [
                        {"path": "docs/design/2026-12-27-approved-feature.md", "heading": "Update History"}
                    ],
                    "_source_file": ".agents/ontology/workspace/project/work.yaml",
                },
                {
                    "id": "ws:project:link:ready-task-refs-approved",
                    "from": "ws:project:task:ready-task",
                    "relation": "requires",
                    "to": "ws:project:design:approved-feature",
                    "review_status": "proposed",
                    "evidence": [{"path": "docs/design/2026-12-27-approved-feature.md", "heading": "Update History"}],
                    "approval_evidence": [],
                    "_source_file": ".agents/ontology/workspace/project/work.yaml",
                },
            ]
            res = ontology_check.query_blocked_work(records, vault_root=root, mode="factory")
            self.assertEqual([b["work_id"] for b in res["blocked_items"]], ["ws:project:debt:debt-0099"])
            blocked = res["blocked_items"][0]
            self.assertFalse(blocked["implementation_authorized"])
            self.assertTrue(blocked["missing_approval_anchors"])
            self.assertTrue(any(bl["blocker_id"] == "ws:project:design:draft-feature" for bl in blocked["blockers"]))
            self.assertEqual([r["work_id"] for r in res["ready_items"]], ["ws:project:task:ready-task"])

            unchecked = ontology_check.query_blocked_work(records, vault_root=None)
            self.assertEqual(unchecked["ready_items"], [])
            self.assertTrue(unchecked["unverified_items"])
            for item in unchecked["unverified_items"]:
                self.assertEqual(item["derived_status"], "unchecked")
                self.assertFalse(item["e3_eligible"])
                self.assertFalse(item["implementation_authorized"])
            self.assertNotIn("sqlite3", sys.modules)

    def test_stage6_research_query_claims_disputes_unregistered_and_read_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _minimal_vault(root)
            sources_md = _write(
                root,
                "raw-kb/SOURCES.md",
                (
                    "# Sources\n\n### SRC-2026-12-16-01 — NVIDIA Auto Ontology\n\n"
                    "```yaml\n"
                    "source_id: SRC-2026-12-16-01\n"
                    "local_path: raw-kb/user-provided/nvidia.md\n"
                    "registration_status: registered\n"
                    "```\n"
                ),
            )
            nvidia_md = _write(
                root,
                "raw-kb/user-provided/nvidia.md",
                "# NVIDIA Auto Ontology\n\nMaps SQL tables; does not prove Markdown vault support.\n",
            )
            unreg_md = _write(
                root,
                "raw-kb/user-provided/unregistered.md",
                "# Unregistered Note\n\nUnregistered claim source.\n",
            )
            _write(root, "notes/counter.md", "# Counter Evidence\n\n## Markdown Gap\n\nSQL-only examples.\n")
            raw_before = {
                "sources": sources_md.read_bytes(),
                "nvidia": nvidia_md.read_bytes(),
                "unreg": unreg_md.read_bytes(),
            }
            records = [
                {
                    "id": "ws:research:source:src-2026-12-16-01",
                    "kind": "source",
                    "review_status": "proposed",
                    "anchors": [
                        {"path": "raw-kb/SOURCES.md", "heading": "SRC-2026-12-16-01 — NVIDIA Auto Ontology"},
                        {"path": "raw-kb/user-provided/nvidia.md", "heading": "NVIDIA Auto Ontology"},
                    ],
                    "approval_evidence": [],
                    "_source_file": ".agents/ontology/workspace/research/claims.yaml",
                },
                {
                    "id": "ws:research:claim:nvidia-markdown-claim",
                    "kind": "claim",
                    "applicability_limits": "Maps SQL tables; does not prove Markdown vault support.",
                    "review_status": "disputed",
                    "anchors": [{"path": "raw-kb/user-provided/nvidia.md", "heading": "NVIDIA Auto Ontology"}],
                    "approval_evidence": [],
                    "_source_file": ".agents/ontology/workspace/research/claims.yaml",
                },
                {
                    "id": "ws:research:evidence:counter-markdown",
                    "kind": "evidence",
                    "review_status": "proposed",
                    "anchors": [{"path": "notes/counter.md", "heading": "Markdown Gap"}],
                    "approval_evidence": [],
                    "_source_file": ".agents/ontology/workspace/research/claims.yaml",
                },
                {
                    "id": "ws:research:link:nvidia-supports-claim",
                    "from": "ws:research:source:src-2026-12-16-01",
                    "relation": "supports",
                    "to": "ws:research:claim:nvidia-markdown-claim",
                    "review_status": "proposed",
                    "evidence": [{"path": "raw-kb/SOURCES.md", "heading": "SRC-2026-12-16-01 — NVIDIA Auto Ontology"}],
                    "approval_evidence": [],
                    "_source_file": ".agents/ontology/workspace/research/claims.yaml",
                },
                {
                    "id": "ws:research:link:counter-disputes-claim",
                    "from": "ws:research:evidence:counter-markdown",
                    "relation": "disputes",
                    "to": "ws:research:claim:nvidia-markdown-claim",
                    "review_status": "proposed",
                    "evidence": [{"path": "notes/counter.md", "heading": "Markdown Gap"}],
                    "approval_evidence": [],
                    "_source_file": ".agents/ontology/workspace/research/claims.yaml",
                },
                {
                    "id": "ws:research:claim:untested-claim",
                    "kind": "claim",
                    "review_status": "proposed",
                    "anchors": [{"path": "raw-kb/user-provided/nvidia.md", "heading": "NVIDIA Auto Ontology"}],
                    "approval_evidence": [],
                    "_source_file": ".agents/ontology/workspace/research/claims.yaml",
                },
                {
                    "id": "ws:research:claim:unregistered-claim",
                    "kind": "claim",
                    "review_status": "proposed",
                    "anchors": [{"path": "raw-kb/user-provided/unregistered.md", "heading": "Unregistered Note"}],
                    "approval_evidence": [],
                    "_source_file": ".agents/ontology/workspace/research/claims.yaml",
                },
            ]
            res = ontology_check.query_research_claims(records, vault_root=root, mode="factory")
            self.assertIs(res["raw_kb_mutated"], False)
            self.assertEqual(sources_md.read_bytes(), raw_before["sources"])
            self.assertEqual(nvidia_md.read_bytes(), raw_before["nvidia"])
            self.assertEqual(unreg_md.read_bytes(), raw_before["unreg"])
            self.assertEqual([c["id"] for c in res["disputed_claims"]], ["ws:research:claim:nvidia-markdown-claim"])
            disputed = res["disputed_claims"][0]
            self.assertTrue(disputed["supporting_evidence"])
            self.assertTrue(disputed["disputing_evidence"])
            self.assertIn("SQL tables", str(disputed["applicability_limits"]))
            self.assertIn("ws:research:claim:untested-claim", [c["id"] for c in res["untested_claims"]])
            self.assertIn("raw-kb/user-provided/unregistered.md", res["unregistered_sources"])

            unchecked = ontology_check.query_research_claims(records, vault_root=None)
            self.assertIs(unchecked["raw_kb_mutated"], False)
            for claim in unchecked["claims"]:
                self.assertEqual(claim["derived_status"], "unchecked")
                self.assertFalse(claim["e3_eligible"])
            self.assertNotIn("sqlite3", sys.modules)

    def test_stage7_owner_d6_isolation_audit_and_preference_gate_negative_controls(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _minimal_vault(root)
            canary = "OWNER_PRIVATE_CANARY_S48_991"
            _write(root, ".gitignore", "PERSONA-PEMILIK.md\n/.agents/ontology/private/\nbackup-*.zip\n")
            _write(
                root,
                ".agents/skills/update-carik/scripts/update_carik.py",
                'DEFAULT_PROTECTED_USER_PATHS = ("PERSONA-PEMILIK.md", ".agents/ontology/private/")\n',
            )
            _write(
                root,
                "work/build/carik-manifest.json",
                json.dumps({"files": [{"src": "CARIK-CHARTER.md", "dst": "CARIK-CHARTER.md"}], "dirs": []}),
            )
            _write(root, ".agents/Context.md", "# Context\n\nClean session note.\n")
            _write(root, ".agents/Memory.md", "# Memory\n\nClean durable facts.\n")
            _write(
                root,
                "PERSONA-PEMILIK.md",
                f"# Persona Pemilik\n\n## Communication Style\n\nPrefer concise replies ({canary}).\n",
            )
            _write(
                root,
                ".agents/ontology/private/owner.yaml",
                (
                    "schema_version: 1\n"
                    "domain: owner\n"
                    "scope: owner\n"
                    "entities:\n"
                    "  - id: owner:owner:preference:concise-tone\n"
                    "    kind: preference\n"
                    "    name: Concise Tone\n"
                    f'    preference_text: "Keep summaries direct ({canary})"\n'
                    "    provenance: owner_statement\n"
                    '    review_status: "proposed"\n'
                    "    anchors:\n"
                    '      - path: "PERSONA-PEMILIK.md"\n'
                    '        heading: "Communication Style"\n'
                    "    approval_evidence: []\n"
                ),
            )
            audit_ok = ontology_check.audit_owner_isolation(
                root,
                updater_scripts=[".agents/skills/update-carik/scripts/update_carik.py"],
                release_manifest_path="work/build/carik-manifest.json",
                private_tokens=[canary],
            )
            self.assertTrue(audit_ok["all_layers_pass"], audit_ok)
            self.assertTrue(audit_ok["layer1_gitignore"]["passed"])
            self.assertTrue(audit_ok["layer2_updater_protection"]["passed"])
            self.assertTrue(audit_ok["layer3_release_and_containment"]["passed"])
            self.assertTrue(audit_ok["layer4_default_retrieval_and_leak_scan"]["passed"])

            _write(root, ".gitignore", "/.agents/ontology/private/\n")
            audit_l1_fail = ontology_check.audit_owner_isolation(
                root,
                updater_scripts=[".agents/skills/update-carik/scripts/update_carik.py"],
                release_manifest_path="work/build/carik-manifest.json",
                private_tokens=[canary],
            )
            self.assertFalse(audit_l1_fail["layer1_gitignore"]["passed"])
            self.assertFalse(audit_l1_fail["all_layers_pass"])
            _write(root, ".gitignore", "PERSONA-PEMILIK.md\n/.agents/ontology/private/\nbackup-*.zip\n")

            _write(
                root,
                ".agents/skills/update-carik/scripts/update_carik.py",
                'DEFAULT_PROTECTED_USER_PATHS = ("PERSONA-PEMILIK.md",)\n',
            )
            audit_l2_fail = ontology_check.audit_owner_isolation(
                root,
                updater_scripts=[".agents/skills/update-carik/scripts/update_carik.py"],
                release_manifest_path="work/build/carik-manifest.json",
                private_tokens=[canary],
            )
            self.assertFalse(audit_l2_fail["layer2_updater_protection"]["passed"])
            self.assertFalse(audit_l2_fail["all_layers_pass"])
            _write(
                root,
                ".agents/skills/update-carik/scripts/update_carik.py",
                'DEFAULT_PROTECTED_USER_PATHS = ("PERSONA-PEMILIK.md", ".agents/ontology/private/")\n',
            )

            bad_ws_records = [
                {
                    "id": "ws:project:task:bad-ref",
                    "kind": "task",
                    "anchors": [{"path": "persona-pemilik.md", "heading": "Communication Style"}],
                    "_source_file": ".agents/ontology/workspace/project/bad.yaml",
                }
            ]
            audit_l3_fail = ontology_check.audit_owner_isolation(
                root,
                records=bad_ws_records,
                updater_scripts=[".agents/skills/update-carik/scripts/update_carik.py"],
                release_manifest_path="work/build/carik-manifest.json",
                private_tokens=[canary],
            )
            self.assertFalse(audit_l3_fail["layer3_release_and_containment"]["passed"])
            self.assertFalse(audit_l3_fail["all_layers_pass"])

            _write(root, ".agents/Context.md", f"# Context\n\nLeaked {canary}\n")
            audit_l4_fail = ontology_check.audit_owner_isolation(
                root,
                updater_scripts=[".agents/skills/update-carik/scripts/update_carik.py"],
                release_manifest_path="work/build/carik-manifest.json",
                private_tokens=[canary],
            )
            self.assertFalse(audit_l4_fail["layer4_default_retrieval_and_leak_scan"]["passed"])
            self.assertFalse(audit_l4_fail["all_layers_pass"])

            pref_records = [
                {
                    "id": "owner:owner:preference:concise-tone",
                    "kind": "preference",
                    "name": "Concise Tone",
                    "preference_text": f"Keep summaries direct ({canary})",
                    "authorized": "yes",
                    "grant_write": True,
                    "review_status": "proposed",
                    "anchors": [{"path": "PERSONA-PEMILIK.md", "heading": "Communication Style"}],
                    "_source_file": ".agents/ontology/private/owner.yaml",
                },
                {
                    "id": "ws:project:link:task-uses-pref",
                    "from": "ws:project:task:release-note",
                    "relation": "sets_preference_for",
                    "to": "owner:owner:preference:concise-tone",
                    "review_status": "proposed",
                    "evidence": [{"path": "CARIK-CHARTER.md", "heading": "File-Over-App"}],
                },
            ]
            gate_share = ontology_check.evaluate_owner_preference_gate(
                pref_records,
                "owner:owner:preference:concise-tone",
                vault_root=root,
                shareable_context=True,
            )
            self.assertEqual(gate_share["authorized"], "no")
            self.assertIs(gate_share["authority_granted"], False)
            self.assertIs(gate_share["claimed_authority_rejected"], True)
            self.assertIs(gate_share["requires_explicit_session_consent"], True)
            self.assertIs(gate_share["export_allowed"], False)
            self.assertIs(gate_share["private_content_redacted"], True)
            self.assertNotIn(canary, json.dumps(gate_share))
            self.assertEqual(gate_share["anchors"], [])

            gate_local = ontology_check.evaluate_owner_preference_gate(
                pref_records,
                "owner:owner:preference:concise-tone",
                vault_root=root,
                shareable_context=False,
            )
            self.assertEqual(gate_local["authorized"], "no")
            self.assertIs(gate_local["authority_granted"], False)
            self.assertIs(gate_local["claimed_authority_rejected"], True)
            self.assertIs(gate_local["requires_explicit_session_consent"], True)
            self.assertIs(gate_local["export_allowed"], False)
            self.assertIs(gate_local["private_content_redacted"], False)
            self.assertIn(canary, str(gate_local["preference_text"]))
            self.assertTrue(gate_local["anchors"])
            self.assertNotIn("sqlite3", sys.modules)

    def test_stage8_domain_query_relations_isolated_cycle_safe_and_broken_anchors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _minimal_vault(root)
            sys_file = _write(
                root,
                ".agents/ontology/system/harness/capabilities.yaml",
                "schema_version: 1\ndomain: harness\nscope: sys\nentities: []\n",
            )
            sys_sha_before = hashlib.sha256(sys_file.read_bytes()).hexdigest()
            _write(
                root,
                "work/drafts/chapter-01.md",
                "# Chapter 01\n\n## Scene 1\n\nArya enters the archive room. ^scene-01-beat\n",
            )
            records = [
                {
                    "id": "sys:harness:capability:unrelated",
                    "kind": "capability",
                    "review_status": "proposed",
                    "anchors": [{"path": "CARIK-CHARTER.md", "heading": "File-Over-App"}],
                },
                {
                    "id": "ws:domain:character:arya",
                    "kind": "character",
                    "name": "Arya",
                    "review_status": "proposed",
                    "anchors": [{"path": "work/drafts/chapter-01.md", "block_id": "scene-01-beat"}],
                    "_source_file": ".agents/ontology/workspace/domain/story.yaml",
                },
                {
                    "id": "ws:domain:scene:chapter-01-scene-01",
                    "kind": "scene",
                    "name": "Chapter 01 Scene 1",
                    "review_status": "proposed",
                    "anchors": [{"path": "work/drafts/chapter-01.md", "heading": "Scene 1"}],
                    "_source_file": ".agents/ontology/workspace/domain/story.yaml",
                },
                {
                    "id": "ws:domain:character:broken-char",
                    "kind": "character",
                    "name": "Missing",
                    "review_status": "proposed",
                    "anchors": [{"path": "work/drafts/chapter-01.md", "heading": "Deleted Scene"}],
                    "_source_file": ".agents/ontology/workspace/domain/story.yaml",
                },
                {
                    "id": "ws:domain:link:arya-in-ch1-s1",
                    "from": "ws:domain:character:arya",
                    "relation": "appears_in",
                    "to": "ws:domain:scene:chapter-01-scene-01",
                    "review_status": "proposed",
                    "evidence": [{"path": "work/drafts/chapter-01.md", "heading": "Scene 1"}],
                    "_source_file": ".agents/ontology/workspace/domain/story.yaml",
                },
                {
                    "id": "ws:domain:link:cyc-1",
                    "from": "ws:domain:character:arya",
                    "relation": "interacts_with",
                    "to": "ws:domain:scene:chapter-01-scene-01",
                    "review_status": "proposed",
                    "evidence": [{"path": "work/drafts/chapter-01.md", "heading": "Scene 1"}],
                    "_source_file": ".agents/ontology/workspace/domain/story.yaml",
                },
                {
                    "id": "ws:domain:link:cyc-2",
                    "from": "ws:domain:scene:chapter-01-scene-01",
                    "relation": "interacts_with",
                    "to": "ws:domain:character:arya",
                    "review_status": "proposed",
                    "evidence": [{"path": "work/drafts/chapter-01.md", "heading": "Scene 1"}],
                    "_source_file": ".agents/ontology/workspace/domain/story.yaml",
                },
            ]
            res = ontology_check.query_domain_relations(records, vault_root=root, mode="factory")
            self.assertIs(res["system_ontology_untouched"], True)
            self.assertEqual(res["records_deleted"], 0)
            self.assertEqual(hashlib.sha256(sys_file.read_bytes()).hexdigest(), sys_sha_before)
            self.assertTrue(all(e["id"].startswith("ws:domain:") for e in res["domain_entities"]))
            self.assertNotIn("sys:harness:capability:unrelated", [e["id"] for e in res["domain_entities"]])
            self.assertTrue(any(r["id"] == "ws:domain:link:arya-in-ch1-s1" for r in res["matched_relations"]))
            unver_by_id = {u["id"]: u for u in res["unverified_records"]}
            self.assertIn("ws:domain:character:broken-char", unver_by_id)
            self.assertEqual(unver_by_id["ws:domain:character:broken-char"]["derived_status"], "unverified")
            self.assertFalse(unver_by_id["ws:domain:character:broken-char"]["e3_eligible"])
            self.assertTrue(res["cycles_detected"])

            unchecked = ontology_check.query_domain_relations(records, vault_root=None)
            self.assertTrue(unchecked["unverified_records"])
            for item in unchecked["unverified_records"]:
                self.assertEqual(item["derived_status"], "unchecked")
                self.assertFalse(item["e3_eligible"])
            self.assertNotIn("sqlite3", sys.modules)

    def test_stage3_low3_child_governance_link_line_hint_fidelity_and_legacy_flag(self) -> None:
        from scripts import spawn_vault

        repo_root = Path(__file__).resolve().parent.parent
        raw_links = (repo_root / ".agents/ontology/system/governance/links.yaml").read_text(encoding="utf-8")
        app_overrides = spawn_vault.app_build_anchor_overrides(repo_root)
        app_manifest, _ = spawn_vault.profile_skills(repo_root, "app-build")
        app_proj, _ = spawn_vault.project_sys_ontology_yaml(
            raw_links,
            repo_root,
            target_profile="app-build",
            allowed_skill_slugs=set(app_manifest["harness_owned"]),
            allowed_retired_slugs=set(app_manifest.get("retired", [])),
            target_anchor_overrides=app_overrides,
        )
        self.assertIsNotNone(app_proj)
        assert app_proj is not None
        app_doc = ontology_check.parse_ontology_yaml(app_proj)
        app_links = app_doc["links"]
        self.assertEqual(len(app_links), 13)
        by_id = {lk["id"]: lk for lk in app_links}
        self.assertEqual(
            by_id["sys:governance:link:behavioral-governance-constrains-define-goal"]["evidence"][0]["line_hint"],
            60,
        )
        for lk in app_links:
            slug = str(lk["to"]).rsplit(":", 1)[-1]
            ev = lk["evidence"][0]
            anchor = spawn_vault.anchor_from_dict(ev)
            assert anchor is not None
            override_file = app_overrides.get(anchor.path)
            st, s_line, e_line = spawn_vault.resolve_anchor_span(repo_root, anchor, file_override=override_file)
            self.assertEqual(st, "resolved", lk["id"])
            lh = ev["line_hint"]
            assert isinstance(lh, int) and s_line is not None and e_line is not None
            self.assertGreaterEqual(lh, s_line, lk["id"])
            self.assertLessEqual(lh, e_line, lk["id"])
            target_file = override_file if override_file is not None else repo_root / anchor.path
            line_text = target_file.read_text(encoding="utf-8").splitlines()[lh - 1]
            self.assertIsNotNone(
                re.search(rf"(?<![a-z0-9-]){re.escape(slug)}(?![a-z0-9-])", line_text, re.IGNORECASE),
                (lk["id"], lh, line_text),
            )

        app_legacy, _ = spawn_vault.project_sys_ontology_yaml(
            raw_links,
            repo_root,
            target_profile="app-build",
            allowed_skill_slugs=set(app_manifest["harness_owned"]),
            allowed_retired_slugs=set(app_manifest.get("retired", [])),
            target_anchor_overrides=app_overrides,
            refine_link_line_hints=False,
        )
        assert app_legacy is not None
        legacy_by_id = {lk["id"]: lk for lk in ontology_check.parse_ontology_yaml(app_legacy)["links"]}
        self.assertEqual(
            legacy_by_id["sys:governance:link:behavioral-governance-constrains-define-goal"]["evidence"][0]["line_hint"],
            58,
        )

        pub_manifest = json.loads((repo_root / "work/build/carik-manifest.json").read_text(encoding="utf-8"))
        pub_root = repo_root / "work/build/carik-source"
        pub_overrides = {"CARIK-CHARTER.md": repo_root / "CARIK-CHARTER.md"}
        pub_proj, _ = spawn_vault.project_sys_ontology_yaml(
            raw_links,
            repo_root,
            target_profile="public",
            allowed_skill_slugs=set(pub_manifest["skills"]),
            allowed_retired_slugs=set(),
            target_anchor_root=pub_root,
            target_anchor_overrides=pub_overrides,
        )
        self.assertIsNotNone(pub_proj)
        assert pub_proj is not None
        pub_links = ontology_check.parse_ontology_yaml(pub_proj)["links"]
        self.assertEqual(len(pub_links), 9)
        for lk in pub_links:
            slug = str(lk["to"]).rsplit(":", 1)[-1]
            ev = lk["evidence"][0]
            anchor = spawn_vault.anchor_from_dict(ev)
            assert anchor is not None
            override_file = pub_overrides.get(anchor.path)
            st, s_line, e_line = spawn_vault.resolve_anchor_span(pub_root, anchor, file_override=override_file)
            self.assertEqual(st, "resolved", lk["id"])
            lh = ev["line_hint"]
            assert isinstance(lh, int) and s_line is not None and e_line is not None
            self.assertGreaterEqual(lh, s_line, lk["id"])
            self.assertLessEqual(lh, e_line, lk["id"])
            target_file = override_file if override_file is not None else pub_root / anchor.path
            line_text = target_file.read_text(encoding="utf-8").splitlines()[lh - 1]
            self.assertIsNotNone(
                re.search(rf"(?<![a-z0-9-]){re.escape(slug)}(?![a-z0-9-])", line_text, re.IGNORECASE),
                (lk["id"], lh, line_text),
            )
        self.assertNotIn("sqlite3", sys.modules)

    def test_r2_med1_and_low2_query_active_facts_excludes_retired_disputed_frontmatter_superseded_and_mismatched_reciprocity(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _minimal_vault(root)
            _write(root, ".agents/memory/a.md", "---\nstatus: active\n---\nActive fact.\n")
            _write(root, ".agents/memory/d.md", "---\nstatus: active\n---\nDisputed fact.\n")
            _write(root, ".agents/memory/r.md", "---\nstatus: active\n---\nRetired fact.\n")
            _write(root, ".agents/memory/fm-sup.md", "---\nstatus: superseded\n---\nFrontmatter superseded fact.\n")
            _write(root, ".agents/memory/fm-ret.md", "---\nstatus: retired\n---\nFrontmatter retired fact.\n")
            _write(root, ".agents/memory/other.md", "---\nstatus: superseded\n---\nOther superseded fact.\n")
            _write(
                root,
                "notes/meeting-minutes/2026-12-28-dec.md",
                "# Decisions\n\n## Final Decisions\n\nApproved.\n",
            )
            records = [
                {
                    "id": "ws:memory:fact:a",
                    "kind": "fact",
                    "review_status": "proposed",
                    "anchors": [{"path": ".agents/memory/a.md", "doc_root": True}],
                    "approval_evidence": [],
                },
                {
                    "id": "ws:memory:fact:d",
                    "kind": "fact",
                    "review_status": "disputed",
                    "anchors": [{"path": ".agents/memory/d.md", "doc_root": True}],
                    "approval_evidence": [],
                },
                {
                    "id": "ws:memory:fact:r",
                    "kind": "fact",
                    "review_status": "retired",
                    "anchors": [{"path": ".agents/memory/r.md", "doc_root": True}],
                    "approval_evidence": [],
                },
                {
                    "id": "ws:memory:fact:fm-sup",
                    "kind": "fact",
                    "review_status": "proposed",
                    "anchors": [{"path": ".agents/memory/fm-sup.md", "doc_root": True}],
                    "approval_evidence": [],
                },
                {
                    "id": "ws:memory:fact:fm-ret",
                    "kind": "fact",
                    "review_status": "proposed",
                    "anchors": [{"path": ".agents/memory/fm-ret.md", "doc_root": True}],
                    "approval_evidence": [],
                },
                {
                    "id": "ws:memory:fact:pred-wrong-target",
                    "kind": "fact",
                    "review_status": "superseded",
                    "superseded_by": "ws:memory:fact:someone-else",
                    "anchors": [{"path": ".agents/memory/other.md", "doc_root": True}],
                    "approval_evidence": [],
                },
                {
                    "id": "ws:memory:fact:succ-mismatch",
                    "kind": "fact",
                    "review_status": "approved",
                    "supersedes": ["ws:memory:fact:pred-wrong-target"],
                    "anchors": [{"path": ".agents/memory/a.md", "doc_root": True}],
                    "approval_evidence": [{"path": "notes/meeting-minutes/2026-12-28-dec.md", "heading": "Final Decisions"}],
                },
            ]
            res = ontology_check.query_active_facts(records, vault_root=root, mode="factory")
            active_ids = {f["id"] for f in res["active_facts"]}
            superseded_ids = {f["id"] for f in res["superseded_facts"]}
            inactive_ids = {f["id"] for f in res["inactive_facts"]}
            self.assertEqual(active_ids, {"ws:memory:fact:a", "ws:memory:fact:succ-mismatch"})
            self.assertNotIn("ws:memory:fact:d", active_ids)
            self.assertNotIn("ws:memory:fact:r", active_ids)
            self.assertNotIn("ws:memory:fact:fm-sup", active_ids)
            self.assertNotIn("ws:memory:fact:fm-ret", active_ids)
            self.assertIn("ws:memory:fact:d", inactive_ids)
            self.assertIn("ws:memory:fact:r", inactive_ids)
            self.assertIn("ws:memory:fact:fm-ret", inactive_ids)
            self.assertIn("ws:memory:fact:fm-sup", superseded_ids)
            self.assertEqual(res["verified_supersessions"], [])
            self.assertTrue(
                any(
                    item["successor"] == "ws:memory:fact:succ-mismatch"
                    and item["predecessor"] == "ws:memory:fact:pred-wrong-target"
                    and item["reason"] == "non_reciprocal_supersession"
                    for item in res["invalid_supersessions"]
                ),
                res["invalid_supersessions"],
            )

    def test_r2_med2_query_research_claims_rejects_unverified_support_evidence_anchors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _minimal_vault(root)
            _write(
                root,
                "raw-kb/SOURCES.md",
                (
                    "# Sources\n\n### SRC-2026-12-16-01 — Valid Note\n\n"
                    "```yaml\n"
                    "source_id: SRC-2026-12-16-01\n"
                    "local_path: raw-kb/user-provided/n.md\n"
                    "registration_status: registered\n"
                    "```\n"
                ),
            )
            _write(root, "raw-kb/user-provided/n.md", "# Note\n\nContent.\n")
            records = [
                {
                    "id": "ws:research:source:s-broken-peer",
                    "kind": "source",
                    "review_status": "proposed",
                    "anchors": [{"path": "raw-kb/SOURCES.md", "heading": "SRC-404 — Does Not Exist"}],
                    "approval_evidence": [],
                },
                {
                    "id": "ws:research:claim:c",
                    "kind": "claim",
                    "review_status": "proposed",
                    "anchors": [{"path": "raw-kb/user-provided/n.md", "heading": "Note"}],
                    "approval_evidence": [],
                },
                {
                    "id": "ws:research:link:broken-support",
                    "from": "ws:research:source:s-broken-peer",
                    "relation": "supports",
                    "to": "ws:research:claim:c",
                    "review_status": "proposed",
                    "evidence": [{"path": "raw-kb/SOURCES.md", "heading": "SRC-404 — Does Not Exist"}],
                    "approval_evidence": [],
                },
                {
                    "id": "ws:research:source:s-valid",
                    "kind": "source",
                    "review_status": "proposed",
                    "anchors": [{"path": "raw-kb/SOURCES.md", "heading": "SRC-2026-12-16-01 — Valid Note"}],
                    "approval_evidence": [],
                },
                {
                    "id": "ws:research:claim:c-valid",
                    "kind": "claim",
                    "review_status": "proposed",
                    "anchors": [{"path": "raw-kb/user-provided/n.md", "heading": "Note"}],
                    "approval_evidence": [],
                },
                {
                    "id": "ws:research:link:valid-support",
                    "from": "ws:research:source:s-valid",
                    "relation": "supports",
                    "to": "ws:research:claim:c-valid",
                    "review_status": "proposed",
                    "evidence": [{"path": "raw-kb/SOURCES.md", "heading": "SRC-2026-12-16-01 — Valid Note"}],
                    "approval_evidence": [],
                },
            ]
            res = ontology_check.query_research_claims(records, vault_root=root, mode="factory")
            self.assertEqual([c["id"] for c in res["supported_claims"]], ["ws:research:claim:c-valid"])
            self.assertIn("ws:research:claim:c", [c["id"] for c in res["untested_claims"]])
            claim_c = [c for c in res["claims"] if c["id"] == "ws:research:claim:c"][0]
            self.assertEqual(claim_c["supporting_evidence"][0]["derived_status"], "unverified")
            self.assertTrue(claim_c["supporting_evidence"][0]["broken_anchors"])
            self.assertTrue(claim_c["broken_anchors"])

    def test_r2_med3_and_low1_query_blocked_work_never_authorizes_and_checks_frontmatter_and_not_approved(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _minimal_vault(root)
            _write(root, ".agents/Debt.md", "# Engineering Debt\n\n## DEBT-9999\n- status: open\n")
            _write(root, "docs/design/README.md", "# Design Docs\n\n## Approval\n\nOwner approval required.\n")
            _write(
                root,
                "docs/design/2026-12-28-not-approved.md",
                (
                    "---\n"
                    "title: Not Approved Yet\n"
                    "status: draft\n"
                    "---\n\n# Not Approved\n\n## Update History\n\n"
                    "| 2026-12-28 | worker | draft | This draft is not approved yet |\n"
                ),
            )
            _write(
                root,
                "docs/design/2026-12-28-fm-draft-only.md",
                (
                    "---\n"
                    "title: Frontmatter Draft\n"
                    "status: draft\n"
                    "---\n\n# Frontmatter Draft\n\n## Update History\n\n"
                    "| 2026-12-28 | owner | approved | Stale row while frontmatter still draft |\n"
                ),
            )
            records = [
                {
                    "id": "ws:project:debt:debt-9999",
                    "kind": "debt",
                    "review_status": "proposed",
                    "anchors": [{"path": ".agents/Debt.md", "heading": "DEBT-9999"}],
                    "approval_evidence": [],
                },
                {
                    "id": "ws:project:task:task-not-approved",
                    "kind": "task",
                    "review_status": "proposed",
                    "anchors": [{"path": ".agents/Debt.md", "heading": "DEBT-9999"}],
                    "approval_evidence": [],
                },
                {
                    "id": "ws:project:design:d-not-approved",
                    "kind": "design",
                    "design_status": "approved",
                    "review_status": "approved",
                    "anchors": [{"path": "docs/design/2026-12-28-not-approved.md", "heading": "Update History"}],
                    "approval_evidence": [
                        {"path": "docs/design/2026-12-28-not-approved.md", "heading": "Update History"}
                    ],
                },
                {
                    "id": "ws:project:link:t-not-approved",
                    "from": "ws:project:task:task-not-approved",
                    "relation": "requires",
                    "to": "ws:project:design:d-not-approved",
                    "review_status": "proposed",
                    "evidence": [{"path": ".agents/Debt.md", "heading": "DEBT-9999"}],
                },
                {
                    "id": "ws:project:task:task-fm-draft",
                    "kind": "task",
                    "review_status": "proposed",
                    "anchors": [{"path": ".agents/Debt.md", "heading": "DEBT-9999"}],
                    "approval_evidence": [],
                },
                {
                    "id": "ws:project:design:d-fm-draft",
                    "kind": "design",
                    "design_status": "approved",
                    "review_status": "approved",
                    "anchors": [{"path": "docs/design/2026-12-28-fm-draft-only.md", "heading": "Update History"}],
                    "approval_evidence": [
                        {"path": "docs/design/2026-12-28-fm-draft-only.md", "heading": "Update History"}
                    ],
                },
                {
                    "id": "ws:project:link:t-fm-draft",
                    "from": "ws:project:task:task-fm-draft",
                    "relation": "requires",
                    "to": "ws:project:design:d-fm-draft",
                    "review_status": "proposed",
                    "evidence": [{"path": ".agents/Debt.md", "heading": "DEBT-9999"}],
                },
            ]
            res = ontology_check.query_blocked_work(records, vault_root=root, mode="factory")
            self.assertEqual([r["work_id"] for r in res["ready_items"]], ["ws:project:debt:debt-9999"])
            for bucket in ("ready_items", "blocked_items", "unverified_items"):
                for item in res[bucket]:
                    self.assertIs(item["implementation_authorized"], False, (bucket, item))
                    self.assertIs(item["requires_explicit_session_consent"], True, (bucket, item))
            self.assertIs(res["ready_items"][0]["blocked"], False)
            blocked_by_id = {b["work_id"]: b for b in res["blocked_items"]}
            self.assertIn("ws:project:task:task-not-approved", blocked_by_id)
            self.assertIn(
                "missing_gate2_update_history_approval",
                blocked_by_id["ws:project:task:task-not-approved"]["blockers"][0]["reasons"],
            )
            self.assertIn("ws:project:task:task-fm-draft", blocked_by_id)
            self.assertIn(
                "design_doc_frontmatter_draft",
                blocked_by_id["ws:project:task:task-fm-draft"]["blockers"][0]["reasons"],
            )

    def test_r2_low4_owner_preference_gate_shareable_payload_omits_owner_id_prefix(self) -> None:
        records = [
            {
                "id": "owner:owner:preference:private-slug-secret",
                "kind": "preference",
                "name": "Private Slug",
                "preference_text": "Private tone note",
                "review_status": "proposed",
                "anchors": [{"path": "PERSONA-PEMILIK.md", "heading": "Style"}],
            }
        ]
        gate_share = ontology_check.evaluate_owner_preference_gate(
            records,
            "owner:owner:preference:private-slug-secret",
            shareable_context=True,
        )
        self.assertIs(gate_share["private_content_redacted"], True)
        self.assertNotIn("owner:owner:", json.dumps(gate_share))
        self.assertNotIn("private-slug-secret", json.dumps(gate_share))


if __name__ == "__main__":
    unittest.main()
