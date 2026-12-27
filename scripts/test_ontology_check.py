from __future__ import annotations

import json
import os
from pathlib import Path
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


if __name__ == "__main__":
    unittest.main()
