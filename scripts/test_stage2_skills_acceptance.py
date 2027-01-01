from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import ontology_check
import spawn_vault


def _write(root: Path, rel: str, content: str) -> Path:
    target = root / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return target


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _make_capability_assessment(
    rec_id: str,
    capability_id: str,
    *,
    available_now: str = "no",
    verified: str = "unknown",
) -> dict[str, object]:
    return {
        "id": rec_id,
        "kind": "assessment",
        "subject": {
            "interface": "sys:harness:interface:claude-code-cli",
            "version": "2.40.1",
            "platform": "sys:harness:platform:macos",
            "session": "2026-12-28-stage2-test",
        },
        "capability": capability_id,
        "assessments": {
            "documented": {"value": "unknown", "evidence": []},
            "observed": {"value": available_now, "evidence": []},
            "verified": {"value": verified, "evidence": []},
            "available_now": {"value": available_now, "evidence": []},
            "authorized": {"value": "yes", "evidence": []},
        },
        "provenance": "observed_event",
        "review_status": "proposed",
        "approval_evidence": [],
    }


def _default_ws_fixture() -> str:
    return (
        "schema_version: 1\n"
        "domain: skills\n"
        "scope: ws\n"
        "entities:\n"
        "  - id: ws:skills:skill:global-shadow-confidence\n"
        "    kind: skill\n"
        "    name: global-shadow-confidence\n"
        '    precedence_rule: "AGENTS.md local Carik precedence"\n'
        "    provenance: observed_event\n"
        '    review_status: "proposed"\n'
        "    anchors:\n"
        '      - path: ".agents/harness/claude-code.md"\n'
        '        heading: "2. Skills discovery"\n'
        "    approval_evidence: []\n"
        "  - id: ws:skills:skill:legacy-local-helper\n"
        "    kind: skill\n"
        "    name: legacy-local-helper\n"
        "    replaced_by: ws:skills:skill:next-local-helper\n"
        "    provenance: observed_event\n"
        '    review_status: "retired"\n'
        "    anchors:\n"
        '      - path: ".agents/harness/claude-code.md"\n'
        '        heading: "2. Skills discovery"\n'
        "    approval_evidence: []\n"
        "  - id: ws:skills:skill:next-local-helper\n"
        "    kind: skill\n"
        "    name: next-local-helper\n"
        "    provenance: observed_event\n"
        '    review_status: "proposed"\n'
        "    anchors:\n"
        '      - path: ".agents/harness/claude-code.md"\n'
        '        heading: "2. Skills discovery"\n'
        "    approval_evidence: []\n"
        "links:\n"
        "  - id: ws:skills:link:shadow-conflicts-confidence\n"
        "    from: ws:skills:skill:global-shadow-confidence\n"
        "    relation: conflicts_with\n"
        "    to: sys:skills:skill:confidence\n"
        '    precedence_rule: "AGENTS.md local Carik precedence"\n'
        "    provenance: observed_event\n"
        '    review_status: "proposed"\n'
        "    evidence:\n"
        '      - path: ".agents/harness/claude-code.md"\n'
        '        heading: "2. Skills discovery"\n'
        "    approval_evidence: []\n"
        "  - id: ws:skills:link:next-replaces-legacy-local\n"
        "    from: ws:skills:skill:next-local-helper\n"
        "    relation: replaces\n"
        "    to: ws:skills:skill:legacy-local-helper\n"
        "    provenance: observed_event\n"
        '    review_status: "proposed"\n'
        "    evidence:\n"
        '      - path: ".agents/harness/claude-code.md"\n'
        '        heading: "2. Skills discovery"\n'
        "    approval_evidence: []\n"
    )


def _default_cycle_fixture() -> str:
    return (
        "schema_version: 1\n"
        "domain: skills\n"
        "scope: ws\n"
        "entities:\n"
        "  - id: ws:skills:skill:cycle-a\n"
        "    kind: skill\n"
        "    name: cycle-a\n"
        "    provenance: observed_event\n"
        '    review_status: "proposed"\n'
        "    anchors:\n"
        '      - path: ".agents/harness/claude-code.md"\n'
        '        heading: "2. Skills discovery"\n'
        "    approval_evidence: []\n"
        "  - id: ws:skills:skill:cycle-b\n"
        "    kind: skill\n"
        "    name: cycle-b\n"
        "    provenance: observed_event\n"
        '    review_status: "proposed"\n'
        "    anchors:\n"
        '      - path: ".agents/harness/claude-code.md"\n'
        '        heading: "2. Skills discovery"\n'
        "    approval_evidence: []\n"
        "links:\n"
        "  - id: ws:skills:link:cycle-a-requires-b\n"
        "    from: ws:skills:skill:cycle-a\n"
        "    relation: requires\n"
        "    to: ws:skills:skill:cycle-b\n"
        "    provenance: observed_event\n"
        '    review_status: "proposed"\n'
        "    evidence:\n"
        '      - path: ".agents/harness/claude-code.md"\n'
        '        heading: "2. Skills discovery"\n'
        "    approval_evidence: []\n"
        "  - id: ws:skills:link:cycle-b-requires-a\n"
        "    from: ws:skills:skill:cycle-b\n"
        "    relation: requires\n"
        "    to: ws:skills:skill:cycle-a\n"
        "    provenance: observed_event\n"
        '    review_status: "proposed"\n'
        "    evidence:\n"
        '      - path: ".agents/harness/claude-code.md"\n'
        '        heading: "2. Skills discovery"\n'
        "    approval_evidence: []\n"
    )


def _build_self_contained_vault(tmp_dir: Path) -> Path:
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
        "docs/design/2026-12-28-stage2-approval.md",
        "# Approval\n\n## Update History\n\n- Owner approved.\n",
    )
    claude_card = REPO_ROOT / ".agents/harness/claude-code.md"
    if claude_card.is_file():
        _write(tmp_dir, ".agents/harness/claude-code.md", claude_card.read_text(encoding="utf-8"))
    else:
        _write(
            tmp_dir,
            ".agents/harness/claude-code.md",
            "\n" * 20 + "## 2. Skills discovery\n\nLocal project skills win.\n",
        )
    fixture_src = REPO_ROOT / "work/verification/debt-0011-stage2/fixtures/ws-skills-tc-s1-to-s4.yaml"
    ws_text = fixture_src.read_text(encoding="utf-8") if fixture_src.is_file() else _default_ws_fixture()
    _write(tmp_dir, ".agents/ontology/workspace/skills/ws-skills-tc-s1-to-s4.yaml", ws_text)
    return tmp_dir


class TestStage2SkillsAcceptance(unittest.TestCase):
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

        fixture_path = REPO_ROOT / "work/verification/debt-0011-stage2/fixtures/ws-skills-tc-s1-to-s4.yaml"
        if fixture_path.is_file() and (REPO_ROOT / ".agents/harness/claude-code.md").is_file():
            with tempfile.TemporaryDirectory() as live_ont_tmp:
                ont_dir = Path(live_ont_tmp)
                shutil.copytree(REPO_ROOT / ".agents/ontology/system", ont_dir / "system")
                ws_dir = ont_dir / "workspace/skills"
                ws_dir.mkdir(parents=True)
                shutil.copy2(fixture_path, ws_dir / fixture_path.name)
                live_findings = ontology_check.check_ontology(REPO_ROOT, ontology_dir=ont_dir, mode="factory")
                live_c = [f for f in live_findings if f.severity == "C"]
                self.assertEqual(live_c, [], live_c)

        self.assertNotIn("sqlite3", sys.modules)

    def test_tc_s1_triggers_separated_from_executable_prerequisites(self) -> None:
        pane_blocked = ontology_check.evaluate_skill_prerequisites(
            self.records,
            "sys:skills:skill:pane-management",
            session_assessments=[
                _make_capability_assessment("ws:harness:assessment:sbx-no", "sys:harness:capability:os-sandbox-exec", available_now="no"),
                _make_capability_assessment("ws:harness:assessment:sh-yes", "sys:harness:capability:local-shell-exec", available_now="yes", verified="yes"),
            ],
        )
        self.assertFalse(pane_blocked["ready"])
        self.assertFalse(pane_blocked["silent_swap_allowed"])
        self.assertIn("siapkan pane", pane_blocked["triggers"])
        self.assertEqual(
            [m["capability_id"] for m in pane_blocked["missing_capabilities"]],
            ["sys:harness:capability:os-sandbox-exec"],
        )
        self.assertEqual(pane_blocked["missing_capabilities"][0]["available_now"], "no")
        self.assertTrue(pane_blocked["missing_capabilities"][0]["anchors"])

        ocr_missing_both = ontology_check.evaluate_skill_prerequisites(
            self.records, "sys:skills:skill:pdf-ocr", session_assessments=[]
        )
        self.assertFalse(ocr_missing_both["ready"])
        self.assertFalse(ocr_missing_both["silent_swap_allowed"])
        self.assertIn("OCR PDF ini", ocr_missing_both["triggers"])
        self.assertIn("sys:skills:skill:pdf-read", ocr_missing_both["required_skills"])
        self.assertEqual(
            [m["capability_id"] for m in ocr_missing_both["missing_capabilities"]],
            ["sys:harness:capability:ocr-cli-tools", "sys:harness:capability:python3-runtime"],
        )

        ocr_missing_py = ontology_check.evaluate_skill_prerequisites(
            self.records,
            "sys:skills:skill:pdf-ocr",
            session_assessments=[
                _make_capability_assessment("ws:harness:assessment:ocr-yes", "sys:harness:capability:ocr-cli-tools", available_now="yes", verified="yes"),
                _make_capability_assessment("ws:harness:assessment:py-no", "sys:harness:capability:python3-runtime", available_now="no"),
            ],
        )
        self.assertFalse(ocr_missing_py["ready"])
        self.assertEqual(
            [m["capability_id"] for m in ocr_missing_py["missing_capabilities"]],
            ["sys:harness:capability:python3-runtime"],
        )

        ocr_ready = ontology_check.evaluate_skill_prerequisites(
            self.records,
            "sys:skills:skill:pdf-ocr",
            session_assessments=[
                _make_capability_assessment("ws:harness:assessment:ocr-ok", "sys:harness:capability:ocr-cli-tools", available_now="yes", verified="yes"),
                _make_capability_assessment("ws:harness:assessment:py-ok", "sys:harness:capability:python3-runtime", available_now="yes", verified="yes"),
            ],
        )
        self.assertTrue(ocr_ready["ready"])
        self.assertEqual(ocr_ready["missing_capabilities"], [])

        make_pdf = ontology_check.evaluate_skill_prerequisites(
            self.records, "sys:skills:skill:make-pdf", session_assessments=[]
        )
        self.assertTrue(make_pdf["ready"])
        self.assertEqual(make_pdf["required_skills"], ["sys:skills:skill:show-visual"])
        self.assertNotIn("sqlite3", sys.modules)

    def test_tc_s2_dependency_cycle_terminates_and_fails_class_c(self) -> None:
        clean_cycles = ontology_check.detect_skill_dependency_cycles(self.records)
        self.assertFalse(clean_cycles["has_cycles"])
        self.assertEqual(clean_cycles["cycles"], [])

        cycle_src = REPO_ROOT / "work/verification/debt-0011-stage2/fixtures/ws-skills-tc-s2-cycle.yaml"
        cycle_text = cycle_src.read_text(encoding="utf-8") if cycle_src.is_file() else _default_cycle_fixture()
        _write(self.vault, ".agents/ontology/workspace/skills/ws-skills-tc-s2-cycle.yaml", cycle_text)

        cyclic_records = ontology_check.load_ontology_records(self.vault)
        cyc = ontology_check.detect_skill_dependency_cycles(cyclic_records)
        self.assertTrue(cyc["has_cycles"])
        self.assertEqual(len(cyc["cycles"]), 1)
        self.assertEqual(
            set(cyc["cycles"][0]["link_ids"]),
            {"ws:skills:link:cycle-a-requires-b", "ws:skills:link:cycle-b-requires-a"},
        )
        self.assertTrue(cyc["cycles"][0]["anchors"])

        findings = ontology_check.check_ontology(self.vault, mode="factory")
        self.assertTrue(any(f.severity == "C" and f.code == "DEPENDENCY_CYCLE" for f in findings), findings)
        self.assertNotIn("sqlite3", sys.modules)

    def test_tc_s3_skill_conflicts_and_precedence(self) -> None:
        sys_conf = ontology_check.find_skill_conflicts(
            self.records, ["sys:skills:skill:orca-bots", "sys:skills:skill:pane-management"]
        )
        self.assertEqual(len(sys_conf["conflicts"]), 1)
        self.assertEqual(sys_conf["conflicts"][0]["link_id"], "sys:skills:link:orca-bots-conflicts-pane-management")
        self.assertTrue(sys_conf["conflicts"][0]["evidence"])
        self.assertIn("Peer-Brains", str(sys_conf["conflicts"][0]["precedence_rule"]))

        ws_conf = ontology_check.find_skill_conflicts(
            self.records, ["ws:skills:skill:global-shadow-confidence", "sys:skills:skill:confidence"]
        )
        self.assertEqual(len(ws_conf["conflicts"]), 1)
        self.assertEqual(ws_conf["conflicts"][0]["link_id"], "ws:skills:link:shadow-conflicts-confidence")
        self.assertEqual(ws_conf["conflicts"][0]["precedence_rule"], "AGENTS.md local Carik precedence")
        self.assertEqual(ws_conf["conflicts"][0]["review_label"], "proposed/unreviewed")

        no_conf = ontology_check.find_skill_conflicts(
            self.records, ["sys:skills:skill:confidence", "sys:skills:skill:brave"]
        )
        self.assertEqual(no_conf["conflicts"], [])
        self.assertNotIn("sqlite3", sys.modules)

    def test_tc_s4_retired_skill_and_unapproved_replacement_refuse_auto_substitute(self) -> None:
        sys_rep = ontology_check.inspect_skill_replacements(
            self.records, "sys:skills:skill:anti-translationese", vault_root=self.vault, mode="factory"
        )
        self.assertEqual(sys_rep["review_status"], "retired")
        self.assertEqual(sys_rep["replaced_by"], "sys:skills:skill:id-prose")
        self.assertFalse(sys_rep["auto_substitute"])
        self.assertEqual(len(sys_rep["candidates"]), 1)
        self.assertEqual(sys_rep["candidates"][0]["review_status"], "proposed")
        self.assertTrue(sys_rep["candidates"][0]["evidence"])

        ws_rep = ontology_check.inspect_skill_replacements(
            self.records, "ws:skills:skill:legacy-local-helper", vault_root=self.vault, mode="factory"
        )
        self.assertEqual(ws_rep["review_status"], "retired")
        self.assertFalse(ws_rep["auto_substitute"])

        approved_records = [dict(r) for r in self.records]
        for idx, rec in enumerate(approved_records):
            if rec.get("id") == "ws:skills:link:next-replaces-legacy-local":
                approved_records[idx] = dict(
                    rec,
                    review_status="approved",
                    approval_evidence=[{"path": "docs/design/2026-12-28-stage2-approval.md", "heading": "Update History"}],
                )
        ws_rep_approved = ontology_check.inspect_skill_replacements(
            approved_records, "ws:skills:skill:legacy-local-helper", vault_root=self.vault, mode="factory"
        )
        self.assertTrue(ws_rep_approved["auto_substitute"])
        self.assertNotIn("sqlite3", sys.modules)

    def test_tc_x4_app_build_and_public_update_preserve_workspace_and_flag_retired_reference(self) -> None:
        factory_updater = _load_module(
            "stage2_factory_update", REPO_ROOT / ".agents/skills/update-carik/scripts/update_carik.py"
        )
        public_updater = _load_module(
            "stage2_public_update",
            REPO_ROOT / "work/build/carik-source/.agents/skills/update-carik/scripts/update_carik.py",
        )
        import assemble_carik

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            child = base / "ab-child"
            ok, msg = spawn_vault.spawn_vault(child, "ab-child", REPO_ROOT, today="2026-12-28", profile="app-build")
            self.assertTrue(ok, msg)

            ws_link_yaml = (
                "schema_version: 1\n"
                "domain: skills\n"
                "scope: ws\n"
                "links:\n"
                "  - id: ws:skills:link:child-uses-retired\n"
                "    from: ws:skills:skill:local-workflow\n"
                "    relation: requires\n"
                "    to: sys:skills:skill:anti-translationese\n"
                "    provenance: observed_event\n"
                '    review_status: "proposed"\n'
                "    evidence:\n"
                '      - path: ".agents/skills/manifest.json"\n'
                '        symbol: "retired"\n'
                "    approval_evidence: []\n"
            )
            ws_file = _write(child, ".agents/ontology/workspace/skills/local.yaml", ws_link_yaml)
            ws_bytes_before = ws_file.read_bytes()

            next_src = base / "ab-next-src"
            for item in (
                "CARIK-CHARTER.md",
                "CREATIVE-LAW.md",
                "AGENTS.md",
                "WORKFLOW.md",
                ".agents",
                ".claude",
                ".codex",
                "profiles",
                "scripts",
                "templates",
                "work/build/carik-manifest.json",
                "writing-style",
                "raw-kb/SOURCES-TEMPLATE.md",
                "handoff/README.md",
                "docs/design/README.md",
            ):
                src_p = REPO_ROOT / item
                dst_p = next_src / item
                if src_p.is_dir():
                    shutil.copytree(
                        src_p,
                        dst_p,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "sessions", "incidents", "checks", "previews"),
                    )
                elif src_p.is_file():
                    dst_p.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src_p, dst_p)
            mpath = next_src / "work/build/carik-manifest.json"
            mdata = json.loads(mpath.read_text(encoding="utf-8"))
            major, minor, patch = (int(part) for part in str(mdata["release_version"]).split("."))
            mdata["release_version"] = f"{major}.{minor}.{patch + 1}"
            mpath.write_text(json.dumps(mdata, indent=2) + "\n", encoding="utf-8")

            preview = factory_updater.run_update(child, next_src, False, None, False, None, None, False)
            self.assertEqual(preview["status"], "dry-run", preview)
            applied = factory_updater.run_update(child, next_src, False, None, True, None, preview["plan_digest"], False)
            self.assertEqual(applied["status"], "applied", applied)
            self.assertEqual(ws_file.read_bytes(), ws_bytes_before)

            ab_findings = ontology_check.check_ontology(child, mode="child")
            self.assertEqual([f for f in ab_findings if f.severity == "C"], [])
            retired_findings = [f for f in ab_findings if f.code == "RETIRED_REFERENCE"]
            self.assertEqual(len(retired_findings), 1, ab_findings)
            self.assertEqual(retired_findings[0].severity, "B")
            self.assertEqual(ws_file.read_bytes(), ws_bytes_before)

            ab_recs = ontology_check.load_ontology_records(child)
            hits = ontology_check.find_retired_workspace_references(ab_recs)
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0]["retired_target"], "sys:skills:skill:anti-translationese")
            self.assertEqual(hits[0]["replaced_by"], "sys:skills:skill:id-prose")

            pub_target = base / "pub-target"
            pub_src = base / "pub-src"
            for root_p, ver, retired_list in (
                (pub_target, "0.9.10", []),
                (pub_src, "0.9.12", ["split-task"]),
            ):
                _write(root_p, "CARIK-CHARTER.md", "# Charter\n")
                _write(
                    root_p,
                    ".agents/skills/manifest.json",
                    json.dumps(
                        {
                            "harness_owned": {"confidence": {"category": "behavior"}},
                            "retired": retired_list,
                        },
                        indent=2,
                    )
                    + "\n",
                )
                _write(root_p, ".agents/skills/confidence/SKILL.md", "# confidence\n\n## Purpose\n\nOk.\n")
                _write(root_p, ".agents/ontology/README.md", "# Ontology\n")
                _write(
                    root_p,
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
                    ),
                )
                if retired_list:
                    _write(
                        root_p,
                        ".agents/ontology/system/skills/retired.yaml",
                        (
                            "schema_version: 1\n"
                            "domain: skills\n"
                            "scope: sys\n"
                            "entities:\n"
                            "  - id: sys:skills:skill:split-task\n"
                            "    kind: skill\n"
                            "    name: split-task\n"
                            "    replaced_by: null\n"
                            "    provenance: agent_inference\n"
                            '    review_status: "retired"\n'
                            "    anchors:\n"
                            '      - path: ".agents/skills/manifest.json"\n'
                            '        symbol: "retired"\n'
                            "    approval_evidence: []\n"
                        ),
                    )
                meta = {
                    "schema_version": 1,
                    "profile": "public",
                    "release_version": ver,
                    "built_date": "2026-12-28",
                    "upstream_skills": ["confidence"],
                    "upstream_owned_paths": [
                        "CARIK-CHARTER.md",
                        ".agents/carik-release.json",
                        ".agents/skills/manifest.json",
                        ".agents/ontology/README.md",
                        ".agents/ontology/system/",
                    ],
                    "protected_user_paths": [
                        ".agents/ontology/workspace/",
                        ".agents/ontology/private/",
                        ".agents/harness/",
                    ],
                    "seed_files": [],
                    "retired_skills": retired_list,
                }
                meta["release_digest"] = assemble_carik.public_release_digest(root_p, meta)
                _write(root_p, ".agents/carik-release.json", json.dumps(meta, indent=2) + "\n")

            pub_ws_yaml = (
                "schema_version: 1\n"
                "domain: skills\n"
                "scope: ws\n"
                "links:\n"
                "  - id: ws:skills:link:pub-uses-split\n"
                "    from: ws:skills:skill:my-note\n"
                "    relation: requires\n"
                "    to: sys:skills:skill:split-task\n"
                "    provenance: observed_event\n"
                '    review_status: "proposed"\n'
                "    evidence:\n"
                '      - path: ".agents/skills/manifest.json"\n'
                '        symbol: "retired"\n'
                "    approval_evidence: []\n"
            )
            pub_ws_file = _write(pub_target, ".agents/ontology/workspace/skills/custom.yaml", pub_ws_yaml)
            pub_ws_before = pub_ws_file.read_bytes()

            pub_prev = public_updater.run_update(pub_target, pub_src, False, None, False, None, None, False)
            self.assertEqual(pub_prev["status"], "dry-run", pub_prev)
            pub_app = public_updater.run_update(pub_target, pub_src, False, None, True, None, pub_prev["plan_digest"], False)
            self.assertEqual(pub_app["status"], "applied", pub_app)
            self.assertEqual(pub_ws_file.read_bytes(), pub_ws_before)

            pub_findings = ontology_check.check_ontology(pub_target, mode="child")
            self.assertEqual([f for f in pub_findings if f.severity == "C"], [])
            self.assertEqual([(f.severity, f.code) for f in pub_findings], [("B", "RETIRED_REFERENCE")])
            self.assertEqual(pub_ws_file.read_bytes(), pub_ws_before)

            pub_ws_active = pub_ws_yaml.replace("sys:skills:skill:split-task", "sys:skills:skill:confidence")
            pub_ws_file.write_text(pub_ws_active, encoding="utf-8")
            self.assertEqual(ontology_check.check_ontology(pub_target, mode="child"), [])
            self.assertNotIn("sqlite3", sys.modules)

    def test_tc_x4_public_builder_dynamic_retired_staging_and_update(self) -> None:
        from unittest import mock
        import assemble_carik

        public_updater = _load_module(
            "stage2_public_builder_update",
            REPO_ROOT / "work/build/carik-source/.agents/skills/update-carik/scripts/update_carik.py",
        )
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            sim_root = base / "sim-factory"
            for rel in (
                "CARIK-CHARTER.md",
                "writing-style",
                ".obsidian",
                ".agents/SOUL.md",
                ".agents/commands",
                ".agents/hooks",
                ".agents/skills",
                ".agents/ontology",
                "scripts",
                "work/build/carik-manifest.json",
                "work/build/carik-source",
            ):
                src = REPO_ROOT / rel
                dst = sim_root / rel
                if src.is_dir():
                    shutil.copytree(
                        src,
                        dst,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "checks", "sessions", "workspace", "private"),
                    )
                elif src.is_file():
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, dst)

            manifest = json.loads((sim_root / "work/build/carik-manifest.json").read_text(encoding="utf-8"))
            manifest["release_version"] = "0.9.11"
            if not any(f.get("dst") == ".agents/ontology/README.md" for f in manifest["files"]):
                manifest["files"].append(
                    {"src": "work/build/carik-source/.agents/ontology/README.md", "dst": ".agents/ontology/README.md"}
                )
            manifest["ontology_system"] = {"src": ".agents/ontology/system", "dst": ".agents/ontology/system"}
            ts = tuple(int(x) for x in manifest["zip_timestamp"])

            stage_v1 = base / "stage-v1"
            stage_v1.mkdir()
            with mock.patch.object(assemble_carik, "ROOT", sim_root):
                assemble_carik._populate_staging(stage_v1, manifest, list(manifest["exclude_patterns"]), ts)

            manifest_v2 = json.loads(json.dumps(manifest))
            manifest_v2["release_version"] = "0.9.12"
            manifest_v2["skills"] = [s for s in manifest_v2["skills"] if s != "split-task"]
            pub_sm_path = sim_root / "work/build/carik-source/.agents/skills/manifest.json"
            pub_sm = json.loads(pub_sm_path.read_text(encoding="utf-8"))
            pub_sm["harness_owned"].pop("split-task", None)
            pub_sm["retired"] = sorted(set(pub_sm.get("retired", [])) | {"split-task"})
            pub_sm_path.write_text(json.dumps(pub_sm, indent=2) + "\n", encoding="utf-8")

            cat_path = sim_root / ".agents/ontology/system/skills/catalog.yaml"
            cat_doc = ontology_check.parse_ontology_yaml(cat_path.read_text(encoding="utf-8"))
            cat_doc["entities"] = [e for e in cat_doc["entities"] if e["id"] != "sys:skills:skill:split-task"]
            cat_path.write_text(ontology_check.dump_ontology_yaml(cat_doc), encoding="utf-8")

            ret_path = sim_root / ".agents/ontology/system/skills/retired.yaml"
            ret_doc = ontology_check.parse_ontology_yaml(ret_path.read_text(encoding="utf-8"))
            ret_doc["entities"].append(
                {
                    "id": "sys:skills:skill:split-task",
                    "kind": "skill",
                    "name": "split-task",
                    "definition": "Simulated retired public skill for TC-X4.",
                    "replaced_by": None,
                    "provenance": "agent_inference",
                    "review_status": "retired",
                    "anchors": [{"path": ".agents/skills/manifest.json", "symbol": "retired"}],
                    "approval_evidence": [],
                    "supersedes": [],
                    "superseded_by": None,
                }
            )
            ret_path.write_text(ontology_check.dump_ontology_yaml(ret_doc), encoding="utf-8")

            stage_v2 = base / "stage-v2"
            stage_v2.mkdir()
            with mock.patch.object(assemble_carik, "ROOT", sim_root):
                assemble_carik._populate_staging(stage_v2, manifest_v2, list(manifest_v2["exclude_patterns"]), ts)

            staged_retired = stage_v2 / ".agents/ontology/system/skills/retired.yaml"
            self.assertTrue(staged_retired.is_file(), "Builder must keep retired public skill record via dynamic manifest read")
            staged_ret_doc = ontology_check.parse_ontology_yaml(staged_retired.read_text(encoding="utf-8"))
            self.assertCountEqual(
                [e["id"] for e in staged_ret_doc["entities"]],
                [f"sys:skills:skill:{name}" for name in pub_sm["retired"]],
            )

            ws_yaml = (
                "schema_version: 1\n"
                "domain: skills\n"
                "scope: ws\n"
                "links:\n"
                "  - id: ws:skills:link:participant-uses-split-task\n"
                "    from: ws:skills:skill:my-checklist\n"
                "    relation: requires\n"
                "    to: sys:skills:skill:split-task\n"
                "    provenance: observed_event\n"
                '    review_status: "proposed"\n'
                "    evidence:\n"
                '      - path: ".agents/skills/manifest.json"\n'
                '        symbol: "retired"\n'
                "    approval_evidence: []\n"
            )
            ws_file = _write(stage_v1, ".agents/ontology/workspace/skills/participant.yaml", ws_yaml)
            ws_before = ws_file.read_bytes()

            blocked_ret = public_updater.run_update(stage_v1, stage_v2, False, None, False, None, None, False)
            self.assertEqual(blocked_ret["status"], "rejected", blocked_ret)
            self.assertIn(".agents/skills/split-task/", blocked_ret.get("retirement_conflicts", []))
            self.assertEqual(ws_file.read_bytes(), ws_before)

            shutil.rmtree(stage_v1 / ".agents/skills/split-task")
            prev = public_updater.run_update(stage_v1, stage_v2, False, None, False, None, None, False)
            self.assertEqual(prev["status"], "dry-run", prev)
            applied = public_updater.run_update(stage_v1, stage_v2, False, None, True, None, prev["plan_digest"], False)
            self.assertEqual(applied["status"], "applied", applied)
            self.assertEqual(ws_file.read_bytes(), ws_before)

            findings = ontology_check.check_ontology(stage_v1, mode="child")
            self.assertEqual([f for f in findings if f.severity == "C"], [], findings)
            self.assertEqual([(f.severity, f.code) for f in findings], [("B", "RETIRED_REFERENCE")])
            hits = ontology_check.find_retired_workspace_references(ontology_check.load_ontology_records(stage_v1))
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0]["retired_target"], "sys:skills:skill:split-task")
            self.assertEqual(ws_file.read_bytes(), ws_before)
            self.assertNotIn("sqlite3", sys.modules)


if __name__ == "__main__":
    unittest.main()
