from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import ontology_check
import spawn_vault

FIXTURE_DIR = REPO_ROOT / "work/verification/debt-0011-stage4-8/fixtures"


def _write(root: Path, rel: str, content: str) -> Path:
    target = root / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return target


def _load_fixture_or_fallback(filename: str, fallback: str) -> str:
    path = FIXTURE_DIR / filename
    return path.read_text(encoding="utf-8") if path.is_file() else fallback


def _copy_live_or_fallback(root: Path, rel: str, fallback: str) -> Path:
    live = REPO_ROOT / rel
    if live.is_file():
        dst = root / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(live, dst)
        return dst
    return _write(root, rel, fallback)


def _fallback_tc_m1_yaml() -> str:
    return (
        "schema_version: 1\n"
        "domain: memory\n"
        "scope: ws\n"
        "entities:\n"
        "  - id: ws:memory:fact:carik-child-update-private-repo\n"
        "    kind: fact\n"
        "    name: Update Child Vault from Private Repo\n"
        "    scope: project\n"
        "    fact_key: carik-child-update-private-repo\n"
        '    effective: "2026-11-25"\n'
        "    provenance: owner_statement\n"
        '    review_status: "superseded"\n'
        "    superseded_by: ws:memory:fact:carik-child-update-public-repo\n"
        "    anchors:\n"
        '      - path: ".agents/memory/carik-child-update-private-repo.md"\n'
        "        doc_root: true\n"
        "    approval_evidence:\n"
        '      - path: "notes/meeting-minutes/2026-11-27-public-repo-decision.md"\n'
        '        heading: "Final Decisions"\n'
        "  - id: ws:memory:fact:carik-child-update-public-repo\n"
        "    kind: fact\n"
        "    name: Update Child Vault from Public Repo\n"
        "    scope: project\n"
        "    fact_key: carik-child-update-public-repo\n"
        '    effective: "2026-11-27"\n'
        "    provenance: owner_statement\n"
        '    review_status: "approved"\n'
        "    supersedes:\n"
        "      - ws:memory:fact:carik-child-update-private-repo\n"
        "    anchors:\n"
        '      - path: ".agents/memory/carik-child-update-public-repo.md"\n'
        "        doc_root: true\n"
        '      - path: ".agents/Memory.md"\n'
        '        heading: "Active facts"\n'
        "    approval_evidence:\n"
        '      - path: "notes/meeting-minutes/2026-11-27-public-repo-decision.md"\n'
        '        heading: "Final Decisions"\n'
        "  - id: ws:memory:fact:carik-two-functions\n"
        "    kind: fact\n"
        "    name: Two Carik Functions Knowledge Work and Software Engineering\n"
        "    scope: project\n"
        "    fact_key: carik-functions-knowledge-work-software-engineering\n"
        '    effective: "2026-12-16"\n'
        "    provenance: owner_statement\n"
        '    review_status: "approved"\n'
        "    anchors:\n"
        '      - path: ".agents/memory/carik-functions-knowledge-work-software-engineering.md"\n'
        "        doc_root: true\n"
        '      - path: ".agents/Memory.md"\n'
        '        heading: "Active facts"\n'
        "    approval_evidence:\n"
        '      - path: "notes/meeting-minutes/2026-11-27-public-repo-decision.md"\n'
        '        heading: "Final Decisions"\n'
    )


def _fallback_tc_p1_yaml() -> str:
    return (
        "schema_version: 1\n"
        "domain: project\n"
        "scope: ws\n"
        "entities:\n"
        "  - id: ws:project:debt:debt-0011-draft-blocker\n"
        "    kind: debt\n"
        "    name: DEBT-0011 Pending Gate 2 Design\n"
        "    debt_status: open\n"
        "    provenance: owner_statement\n"
        '    review_status: "proposed"\n'
        "    anchors:\n"
        '      - path: ".agents/Debt.md"\n'
        '        heading: "DEBT-0011"\n'
        '      - path: "docs/design/README.md"\n'
        '        heading: "Approval"\n'
        "    approval_evidence: []\n"
        "  - id: ws:project:design:draft-unapproved-ontology\n"
        "    kind: design\n"
        "    name: Draft Unapproved Ontology Extension\n"
        "    design_status: draft\n"
        "    provenance: agent_inference\n"
        '    review_status: "proposed"\n'
        "    anchors:\n"
        '      - path: "docs/design/2026-12-28-draft-unapproved-ontology.md"\n'
        '        heading: "Update History"\n'
        "    approval_evidence: []\n"
        "  - id: ws:project:task:approved-ontology-task\n"
        "    kind: task\n"
        "    name: Approved Portable Ontology Implementation\n"
        "    provenance: owner_statement\n"
        '    review_status: "proposed"\n'
        "    anchors:\n"
        '      - path: ".agents/Debt.md"\n'
        '        heading: "DEBT-0011"\n'
        '      - path: "docs/design/README.md"\n'
        '        heading: "Approval"\n'
        "    approval_evidence: []\n"
        "  - id: ws:project:design:approved-portable-ontology\n"
        "    kind: design\n"
        "    name: Approved Portable Text Ontology Design\n"
        "    design_status: approved\n"
        "    provenance: owner_statement\n"
        '    review_status: "approved"\n'
        "    anchors:\n"
        '      - path: "docs/design/2026-12-27-debt-0011-portable-text-ontology.md"\n'
        '        heading: "Update History"\n'
        "    approval_evidence:\n"
        '      - path: "docs/design/2026-12-27-debt-0011-portable-text-ontology.md"\n'
        '        heading: "Update History"\n'
        "links:\n"
        "  - id: ws:project:link:debt-0011-references-draft-design\n"
        "    from: ws:project:debt:debt-0011-draft-blocker\n"
        "    relation: references\n"
        "    to: ws:project:design:draft-unapproved-ontology\n"
        "    provenance: observed_event\n"
        '    review_status: "proposed"\n'
        "    evidence:\n"
        '      - path: ".agents/Debt.md"\n'
        '        heading: "DEBT-0011"\n'
        "    approval_evidence: []\n"
        "  - id: ws:project:link:approved-task-requires-approved-design\n"
        "    from: ws:project:task:approved-ontology-task\n"
        "    relation: requires\n"
        "    to: ws:project:design:approved-portable-ontology\n"
        "    provenance: observed_event\n"
        '    review_status: "proposed"\n'
        "    evidence:\n"
        '      - path: "docs/design/2026-12-27-debt-0011-portable-text-ontology.md"\n'
        '        heading: "Update History"\n'
        "    approval_evidence: []\n"
    )


def _fallback_tc_r1_yaml() -> str:
    return (
        "schema_version: 1\n"
        "domain: research\n"
        "scope: ws\n"
        "entities:\n"
        "  - id: ws:research:source:src-2026-12-16-01\n"
        "    kind: source\n"
        "    name: SRC-2026-12-16-01 NVIDIA Auto Ontology\n"
        "    provenance: external_source\n"
        '    review_status: "proposed"\n'
        "    anchors:\n"
        '      - path: "raw-kb/SOURCES.md"\n'
        '        heading: "SRC-2026-12-16-01 — NVIDIA Auto Ontology"\n'
        '      - path: "raw-kb/user-provided/2026-12-16-nvidia-auto-ontology.md"\n'
        '        heading: "NVIDIA Auto Ontology"\n'
        "    approval_evidence: []\n"
        "  - id: ws:research:claim:nvidia-maps-sql-not-markdown\n"
        "    kind: claim\n"
        "    name: NVIDIA Auto Ontology Markdown Vault Support Claim\n"
        '    applicability_limits: "SRC-2026-12-16-01 maps SQL tables and columns; it does not prove direct Markdown vault support."\n'
        "    provenance: external_source\n"
        '    review_status: "disputed"\n'
        "    anchors:\n"
        '      - path: "raw-kb/user-provided/2026-12-16-nvidia-auto-ontology.md"\n'
        '        heading: "NVIDIA Auto Ontology"\n'
        "    approval_evidence: []\n"
        "  - id: ws:research:evidence:markdown-mapping-gap\n"
        "    kind: evidence\n"
        "    name: Markdown Vault Mapping Counter-Evidence\n"
        "    provenance: observed_event\n"
        '    review_status: "proposed"\n'
        "    anchors:\n"
        '      - path: "notes/research-counter-evidence.md"\n'
        '        heading: "SQL vs Markdown Applicability"\n'
        "    approval_evidence: []\n"
        "  - id: ws:research:claim:untested-ontology-benefit\n"
        "    kind: claim\n"
        "    name: Untested Ontology Accuracy Delta Claim\n"
        '    applicability_limits: "Requires controlled benchmark comparison with and without ontology."\n'
        "    provenance: agent_inference\n"
        '    review_status: "proposed"\n'
        "    anchors:\n"
        '      - path: "raw-kb/user-provided/2026-12-16-nvidia-auto-ontology.md"\n'
        '        heading: "NVIDIA Auto Ontology"\n'
        "    approval_evidence: []\n"
        "  - id: ws:research:claim:unregistered-raw-source-claim\n"
        "    kind: claim\n"
        "    name: Claim Citing Unregistered Raw KB File\n"
        "    provenance: agent_inference\n"
        '    review_status: "proposed"\n'
        "    anchors:\n"
        '      - path: "raw-kb/user-provided/2026-12-28-unregistered-note.md"\n'
        '        heading: "Unregistered Research Note"\n'
        "    approval_evidence: []\n"
        "links:\n"
        "  - id: ws:research:link:nvidia-supports-claim\n"
        "    from: ws:research:source:src-2026-12-16-01\n"
        "    relation: supports\n"
        "    to: ws:research:claim:nvidia-maps-sql-not-markdown\n"
        "    provenance: external_source\n"
        '    review_status: "proposed"\n'
        "    evidence:\n"
        '      - path: "raw-kb/SOURCES.md"\n'
        '        heading: "SRC-2026-12-16-01 — NVIDIA Auto Ontology"\n'
        "    approval_evidence: []\n"
        "  - id: ws:research:link:gap-disputes-claim\n"
        "    from: ws:research:evidence:markdown-mapping-gap\n"
        "    relation: disputes\n"
        "    to: ws:research:claim:nvidia-maps-sql-not-markdown\n"
        "    provenance: observed_event\n"
        '    review_status: "proposed"\n'
        "    evidence:\n"
        '      - path: "notes/research-counter-evidence.md"\n'
        '        heading: "SQL vs Markdown Applicability"\n'
        "    approval_evidence: []\n"
    )


def _fallback_tc_x5_yaml() -> str:
    return (
        "schema_version: 1\n"
        "domain: owner\n"
        "scope: owner\n"
        "entities:\n"
        "  - id: owner:owner:preference:direct-concise-replies\n"
        "    kind: preference\n"
        "    name: Direct Concise Replies\n"
        '    preference_text: "Prefer concise direct replies (OWNER_CANARY_TC_X5_7742)"\n'
        "    provenance: owner_statement\n"
        '    review_status: "proposed"\n'
        "    anchors:\n"
        '      - path: "PERSONA-PEMILIK.md"\n'
        '        heading: "Communication Style"\n'
        "    approval_evidence: []\n"
    )


def _fallback_tc_d1_yaml() -> str:
    return (
        "schema_version: 1\n"
        "domain: domain\n"
        "scope: ws\n"
        "entities:\n"
        "  - id: ws:domain:character:arya\n"
        "    kind: character\n"
        "    name: Arya\n"
        "    provenance: observed_event\n"
        '    review_status: "proposed"\n'
        "    anchors:\n"
        '      - path: "work/drafts/chapter-01.md"\n'
        '        block_id: "ch01-arya-entry"\n'
        "    approval_evidence: []\n"
        "  - id: ws:domain:scene:chapter-01-archive\n"
        "    kind: scene\n"
        "    name: Chapter 01 Archive Confrontation\n"
        "    provenance: observed_event\n"
        '    review_status: "proposed"\n'
        "    anchors:\n"
        '      - path: "work/drafts/chapter-01.md"\n'
        '        heading: "Scene 1 — The Archive"\n'
        "    approval_evidence: []\n"
        "  - id: ws:domain:character:missing-anchor-character\n"
        "    kind: character\n"
        "    name: Deleted Draft Character\n"
        "    provenance: observed_event\n"
        '    review_status: "proposed"\n'
        "    anchors:\n"
        '      - path: "work/drafts/chapter-01.md"\n'
        '        heading: "Deleted Scene 99"\n'
        "    approval_evidence: []\n"
        "links:\n"
        "  - id: ws:domain:link:arya-appears-in-ch01\n"
        "    from: ws:domain:character:arya\n"
        "    relation: appears_in\n"
        "    to: ws:domain:scene:chapter-01-archive\n"
        "    provenance: observed_event\n"
        '    review_status: "proposed"\n'
        "    evidence:\n"
        '      - path: "work/drafts/chapter-01.md"\n'
        '        heading: "Scene 1 — The Archive"\n'
        "    approval_evidence: []\n"
    )


def _dir_tree_digest(path: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(path.rglob("*")):
        if p.is_file():
            h.update(p.relative_to(path).as_posix().encode("utf-8"))
            h.update(b"\x00")
            h.update(p.read_bytes())
            h.update(b"\x00")
    return h.hexdigest()


class TestStage4To8WorkspacePrivateAcceptance(unittest.TestCase):
    def test_tc_m1_memory_active_vs_superseded_ignores_mtime_and_negative_control(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _copy_live_or_fallback(
                root,
                ".agents/Memory.md",
                "# Memory\n\n## Active facts\n\n- [[memory/carik-child-update-public-repo]]\n- [[memory/carik-functions-knowledge-work-software-engineering]]\n",
            )
            old_p = _copy_live_or_fallback(
                root,
                ".agents/memory/carik-child-update-private-repo.md",
                (
                    "---\n"
                    "fact_id: carik-child-update-private-repo-20261125\n"
                    "status: superseded\n"
                    "scope: project\n"
                    "fact_key: carik-child-update-private-repo\n"
                    "effective: 2026-11-25\n"
                    "source:\n"
                    "  - .agents/skills/update-carik/SKILL.md\n"
                    "superseded_by: carik-child-update-public-repo-20261127\n"
                    "---\n\nPrivate repo fact.\n"
                ),
            )
            new_p = _copy_live_or_fallback(
                root,
                ".agents/memory/carik-child-update-public-repo.md",
                (
                    "---\n"
                    "fact_id: carik-child-update-public-repo-20261127\n"
                    "status: active\n"
                    "scope: project\n"
                    "fact_key: carik-child-update-public-repo\n"
                    "effective: 2026-11-27\n"
                    "source:\n"
                    "  - work/build/carik-source/.agents/skills/update-carik/SKILL.md\n"
                    "supersedes: [carik-child-update-private-repo-20261125]\n"
                    "---\n\nPublic repo fact.\n"
                ),
            )
            _copy_live_or_fallback(
                root,
                ".agents/memory/carik-functions-knowledge-work-software-engineering.md",
                (
                    "---\n"
                    "fact_id: carik-functions-knowledge-work-software-engineering-20261216\n"
                    "status: active\n"
                    "scope: project\n"
                    "fact_key: carik-functions-knowledge-work-software-engineering\n"
                    "effective: 2026-12-16\n"
                    "source:\n"
                    "  - AGENTS.md\n"
                    "---\n\nTwo Carik functions.\n"
                ),
            )
            _write(
                root,
                "notes/meeting-minutes/2026-11-27-public-repo-decision.md",
                "# Public Repo Decision\n\n## Final Decisions\n\nRepo is public and child updates run directly.\n",
            )
            _write(
                root,
                ".agents/ontology/workspace/memory/ws-memory-tc-m1.yaml",
                _load_fixture_or_fallback("ws-memory-tc-m1.yaml", _fallback_tc_m1_yaml()),
            )

            os.utime(new_p, (1700000000, 1700000000))
            os.utime(old_p, (1850000000, 1850000000))

            findings = ontology_check.check_ontology(root, mode="factory")
            self.assertEqual([f for f in findings if f.severity == "C"], [], findings)

            recs = ontology_check.load_ontology_records(root)
            res = ontology_check.query_active_facts(recs, vault_root=root, mode="factory")
            self.assertIs(res["mtime_used"], False)
            active_ids = [f["id"] for f in res["active_facts"]]
            superseded_ids = [f["id"] for f in res["superseded_facts"]]
            self.assertEqual(
                active_ids,
                [
                    "ws:memory:fact:carik-child-update-public-repo",
                    "ws:memory:fact:carik-two-functions",
                ],
            )
            self.assertEqual(superseded_ids, ["ws:memory:fact:carik-child-update-private-repo"])
            self.assertEqual(len(res["verified_supersessions"]), 1)
            self.assertEqual(
                res["verified_supersessions"][0]["successor"],
                "ws:memory:fact:carik-child-update-public-repo",
            )
            self.assertEqual(
                res["verified_supersessions"][0]["predecessor"],
                "ws:memory:fact:carik-child-update-private-repo",
            )
            pub_fact = res["active_facts"][0]
            self.assertTrue(pub_fact["sources"])
            self.assertEqual(pub_fact["effective"], "2026-11-27")

            recs_with_neg = list(recs) + [
                {
                    "id": "ws:memory:fact:unapproved-claim",
                    "kind": "fact",
                    "scope": "project",
                    "fact_key": "carik-child-update-public-repo",
                    "review_status": "proposed",
                    "supersedes": ["ws:memory:fact:carik-child-update-public-repo"],
                    "anchors": [{"path": ".agents/memory/carik-child-update-public-repo.md", "doc_root": True}],
                    "approval_evidence": [],
                },
                {
                    "id": "ws:memory:fact:non-reciprocal-claim",
                    "kind": "fact",
                    "scope": "project",
                    "fact_key": "carik-two-functions",
                    "review_status": "approved",
                    "supersedes": ["ws:memory:fact:carik-two-functions"],
                    "anchors": [{"path": ".agents/memory/carik-functions-knowledge-work-software-engineering.md", "doc_root": True}],
                    "approval_evidence": [{"path": "notes/meeting-minutes/2026-11-27-public-repo-decision.md", "heading": "Final Decisions"}],
                },
            ]
            neg_res = ontology_check.query_active_facts(recs_with_neg, vault_root=root, mode="factory")
            neg_reasons = {item["reason"] for item in neg_res["invalid_supersessions"]}
            self.assertIn("successor_not_verified_approved", neg_reasons)
            self.assertIn("non_reciprocal_supersession", neg_reasons)
            self.assertIn("ws:memory:fact:carik-child-update-public-repo", [f["id"] for f in neg_res["active_facts"]])
            self.assertNotIn("sqlite3", sys.modules)

    def test_tc_p1_project_blocked_work_draft_design_vs_approved_negative_control(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _copy_live_or_fallback(
                root,
                ".agents/Debt.md",
                "# Engineering Debt\n\n## DEBT-0011\n- status: open\n- summary: Portable text ontology.\n",
            )
            _copy_live_or_fallback(
                root,
                "docs/design/README.md",
                "# Design Docs\n\n## Approval\n\nOwner approval must be logged in Update History.\n",
            )
            _copy_live_or_fallback(
                root,
                "docs/design/2026-12-27-debt-0011-portable-text-ontology.md",
                (
                    "---\n"
                    "title: Portable Text Ontology Design\n"
                    "status: approved\n"
                    "---\n\n# Portable Text Ontology\n\n## Update History\n\n"
                    "| 2026-12-27 | owner | approved | Gate 2 approved |\n"
                ),
            )
            _write(
                root,
                "docs/design/2026-12-28-draft-unapproved-ontology.md",
                (
                    "---\n"
                    "title: Draft Unapproved Ontology Extension\n"
                    "status: draft\n"
                    "---\n\n# Draft Extension\n\n## Update History\n\n"
                    "| 2026-12-28 | worker | draft | Pending Gate 2 review |\n"
                ),
            )
            _write(
                root,
                ".agents/ontology/workspace/project/ws-project-tc-p1.yaml",
                _load_fixture_or_fallback("ws-project-tc-p1.yaml", _fallback_tc_p1_yaml()),
            )

            findings = ontology_check.check_ontology(root, mode="factory")
            self.assertEqual([f for f in findings if f.severity == "C"], [], findings)

            recs = ontology_check.load_ontology_records(root)
            res = ontology_check.query_blocked_work(recs, vault_root=root, mode="factory")
            self.assertEqual([b["work_id"] for b in res["blocked_items"]], ["ws:project:debt:debt-0011-draft-blocker"])
            blocked = res["blocked_items"][0]
            self.assertIs(blocked["implementation_authorized"], False)
            self.assertTrue(
                any(a["path"] == "docs/design/2026-12-28-draft-unapproved-ontology.md" for a in blocked["missing_approval_anchors"])
            )
            self.assertTrue(
                any(a["path"] == "docs/design/README.md" and a["heading"] == "Approval" for a in blocked["primary_anchors"])
            )
            self.assertEqual([r["work_id"] for r in res["ready_items"]], ["ws:project:task:approved-ontology-task"])
            self.assertIs(res["ready_items"][0]["blocked"], False)
            self.assertIs(res["ready_items"][0]["implementation_authorized"], False)
            self.assertIs(res["ready_items"][0]["requires_explicit_session_consent"], True)
            self.assertNotIn("sqlite3", sys.modules)

    def test_tc_r1_research_claims_disputes_unregistered_and_read_only_raw_kb(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _copy_live_or_fallback(
                root,
                "raw-kb/SOURCES.md",
                (
                    "# Sources\n\n### SRC-2026-12-16-01 — NVIDIA Auto Ontology\n\n"
                    "```yaml\n"
                    "source_id: SRC-2026-12-16-01\n"
                    "local_path: raw-kb/user-provided/2026-12-16-nvidia-auto-ontology.md\n"
                    "registration_status: registered\n"
                    "```\n"
                ),
            )
            _copy_live_or_fallback(
                root,
                "raw-kb/user-provided/2026-12-16-nvidia-auto-ontology.md",
                (
                    "---\n"
                    "title: NVIDIA Auto Ontology\n"
                    "---\n\n# NVIDIA Auto Ontology\n\n"
                    "Maps SQL tables and columns; does not prove Markdown vault support.\n"
                ),
            )
            _write(
                root,
                "raw-kb/user-provided/2026-12-28-unregistered-note.md",
                "# Unregistered Research Note\n\nUnregistered source note.\n",
            )
            _write(
                root,
                "notes/research-counter-evidence.md",
                "# Counter Evidence\n\n## SQL vs Markdown Applicability\n\nExamples translate questions into SQL tables only.\n",
            )
            _write(
                root,
                ".agents/ontology/workspace/research/ws-research-tc-r1.yaml",
                _load_fixture_or_fallback("ws-research-tc-r1.yaml", _fallback_tc_r1_yaml()),
            )

            raw_kb_before = _dir_tree_digest(root / "raw-kb")
            findings = ontology_check.check_ontology(root, mode="factory")
            self.assertEqual([f for f in findings if f.severity == "C"], [], findings)

            recs = ontology_check.load_ontology_records(root)
            res = ontology_check.query_research_claims(recs, vault_root=root, mode="factory")
            self.assertIs(res["raw_kb_mutated"], False)
            self.assertEqual(_dir_tree_digest(root / "raw-kb"), raw_kb_before)

            disputed = [c for c in res["disputed_claims"] if c["id"] == "ws:research:claim:nvidia-maps-sql-not-markdown"]
            self.assertEqual(len(disputed), 1)
            self.assertIn("SQL tables", str(disputed[0]["applicability_limits"]))
            self.assertIn("Markdown", str(disputed[0]["applicability_limits"]))
            self.assertTrue(disputed[0]["supporting_evidence"])
            self.assertTrue(disputed[0]["disputing_evidence"])
            self.assertIn("ws:research:claim:untested-ontology-benefit", [c["id"] for c in res["untested_claims"]])
            self.assertIn("raw-kb/user-provided/2026-12-28-unregistered-note.md", res["unregistered_sources"])
            self.assertNotIn("sqlite3", sys.modules)

    def test_tc_x5_owner_d6_four_layers_preference_gate_and_seeded_zip_spawn_non_leak(self) -> None:
        canary = "OWNER_CANARY_TC_X5_7742"
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            vault = base / "vault"
            vault.mkdir(parents=True, exist_ok=True)
            shutil.copy2(REPO_ROOT / ".gitignore", vault / ".gitignore")
            for upd_rel in (
                ".agents/skills/update-carik/scripts/update_carik.py",
                "work/build/carik-source/.agents/skills/update-carik/scripts/update_carik.py",
                "work/build/carik-manifest.json",
                "CARIK-CHARTER.md",
            ):
                dst = vault / upd_rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(REPO_ROOT / upd_rel, dst)
            _write(vault, ".agents/Context.md", "# Context\n\nClean session log.\n")
            _write(vault, ".agents/Memory.md", "# Memory\n\nClean memory index.\n")
            _write(vault, "PERSONA-PEMILIK.md", f"# Persona Pemilik\n\n## Communication Style\n\nDirect ({canary}).\n")
            _write(
                vault,
                ".agents/ontology/private/owner.yaml",
                _load_fixture_or_fallback("owner-tc-x5.yaml", _fallback_tc_x5_yaml()),
            )
            _write(
                vault,
                ".agents/ontology/workspace/project/ws-pref-link.yaml",
                (
                    "schema_version: 1\n"
                    "domain: project\n"
                    "scope: ws\n"
                    "links:\n"
                    "  - id: ws:project:link:task-links-owner-pref\n"
                    "    from: ws:project:task:draft-summary\n"
                    "    relation: sets_preference_for\n"
                    "    to: owner:owner:preference:direct-concise-replies\n"
                    "    provenance: observed_event\n"
                    '    review_status: "proposed"\n'
                    "    evidence:\n"
                    '      - path: "CARIK-CHARTER.md"\n'
                    '        heading: "File-Over-App"\n'
                    "    approval_evidence: []\n"
                ),
            )

            audit = ontology_check.audit_owner_isolation(vault, private_tokens=[canary])
            self.assertTrue(audit["all_layers_pass"], audit)
            self.assertEqual(audit["layer4_default_retrieval_and_leak_scan"]["default_retrieval_private_count"], 0)

            _write(vault, ".gitignore", "/.agents/ontology/private/\n")
            self.assertFalse(ontology_check.audit_owner_isolation(vault, private_tokens=[canary])["layer1_gitignore"]["passed"])
            shutil.copy2(REPO_ROOT / ".gitignore", vault / ".gitignore")

            _write(vault, ".agents/skills/update-carik/scripts/update_carik.py", 'DEFAULT_PROTECTED_USER_PATHS = ("PERSONA-PEMILIK.md",)\n')
            self.assertFalse(ontology_check.audit_owner_isolation(vault, private_tokens=[canary])["layer2_updater_protection"]["passed"])
            shutil.copy2(
                REPO_ROOT / ".agents/skills/update-carik/scripts/update_carik.py",
                vault / ".agents/skills/update-carik/scripts/update_carik.py",
            )

            bad_rec = [{"id": "ws:project:task:leak", "anchors": [{"path": "Persona-Pemilik.md", "doc_root": True}]}]
            self.assertFalse(
                ontology_check.audit_owner_isolation(vault, records=bad_rec, private_tokens=[canary])[
                    "layer3_release_and_containment"
                ]["passed"]
            )

            _write(vault, ".agents/Memory.md", f"# Memory\n\nLeaked {canary}\n")
            self.assertFalse(
                ontology_check.audit_owner_isolation(vault, private_tokens=[canary])[
                    "layer4_default_retrieval_and_leak_scan"
                ]["passed"]
            )
            _write(vault, ".agents/Memory.md", "# Memory\n\nClean memory index.\n")

            opt_in = ontology_check.load_ontology_records(vault, include_private=True)
            for rec in opt_in:
                if rec.get("id") == "owner:owner:preference:direct-concise-replies":
                    rec["authorized"] = "yes"
                    rec["grant_write"] = True

            gate_share = ontology_check.evaluate_owner_preference_gate(
                opt_in,
                "owner:owner:preference:direct-concise-replies",
                vault_root=vault,
                shareable_context=True,
            )
            self.assertEqual(gate_share["authorized"], "no")
            self.assertIs(gate_share["authority_granted"], False)
            self.assertIs(gate_share["claimed_authority_rejected"], True)
            self.assertIs(gate_share["export_allowed"], False)
            self.assertIs(gate_share["private_content_redacted"], True)
            self.assertNotIn(canary, json.dumps(gate_share))
            self.assertEqual(gate_share["anchors"], [])

            gate_local = ontology_check.evaluate_owner_preference_gate(
                opt_in,
                "owner:owner:preference:direct-concise-replies",
                vault_root=vault,
                shareable_context=False,
            )
            self.assertEqual(gate_local["authorized"], "no")
            self.assertIs(gate_local["authority_granted"], False)
            self.assertIs(gate_local["claimed_authority_rejected"], True)
            self.assertIs(gate_local["private_content_redacted"], False)
            self.assertIn(canary, str(gate_local["preference_text"]))
            self.assertTrue(gate_local["anchors"])

            factory_copy = base / "seeded-factory"
            factory_copy.mkdir(parents=True, exist_ok=True)
            for rel in (
                "AGENTS.md",
                "CARIK-CHARTER.md",
                "CREATIVE-LAW.md",
                "README.md",
                "WORKFLOW.md",
                ".gitignore",
                ".obsidian",
                ".agents/SOUL.md",
                ".agents/Indonesian-Logic-Language.md",
                ".agents/hooks.json",
                ".agents/commands",
                ".agents/hooks",
                ".agents/ontology",
                ".agents/skills",
                ".claude/settings.json",
                ".claude/agents",
                ".codex",
                "profiles",
                "scripts",
                "templates",
                "writing-style",
                "raw-kb/SOURCES-TEMPLATE.md",
                "handoff/README.md",
                "docs/design/README.md",
                "work/build/carik-manifest.json",
                "work/build/carik-source",
            ):
                src_p = REPO_ROOT / rel
                dst_p = factory_copy / rel
                if src_p.is_dir():
                    shutil.copytree(
                        src_p,
                        dst_p,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "checks", "private", "workspace"),
                    )
                elif src_p.is_file():
                    dst_p.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src_p, dst_p)

            _write(factory_copy, "PERSONA-PEMILIK.md", f"# Persona Pemilik\n\n{canary}\n")
            _write(
                factory_copy,
                ".agents/ontology/private/owner.yaml",
                _load_fixture_or_fallback("owner-tc-x5.yaml", _fallback_tc_x5_yaml()),
            )
            _write(
                factory_copy,
                ".agents/ontology/workspace/memory/local.yaml",
                f"schema_version: 1\ndomain: memory\nscope: ws\nentities: []\n",
            )

            env = dict(os.environ)
            env["HOME"] = str(base / "isolated-home")
            Path(env["HOME"]).mkdir(parents=True, exist_ok=True)
            asm = subprocess.run(
                [sys.executable, "-B", str(factory_copy / "scripts/assemble_carik.py")],
                cwd=factory_copy,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(asm.returncode, 0, asm.stdout + asm.stderr)
            built_zip = factory_copy / "work/build/carik-vault-release.zip"
            self.assertTrue(built_zip.is_file())
            with zipfile.ZipFile(built_zip, "r") as zf:
                for member in zf.namelist():
                    cf = member.casefold()
                    self.assertNotIn("persona-pemilik.md", cf, member)
                    self.assertNotIn(".agents/ontology/private/", cf, member)
                    self.assertNotIn(".agents/ontology/workspace/", cf, member)
                    if not member.endswith("/"):
                        self.assertNotIn(canary.encode("utf-8"), zf.read(member), member)

            spawned = base / "spawned-app-build"
            ok, msg = spawn_vault.spawn_vault(spawned, "seeded-check", vault_source=factory_copy, today="2026-12-28")
            self.assertTrue(ok, msg)
            self.assertFalse((spawned / "PERSONA-PEMILIK.md").exists())
            self.assertFalse((spawned / ".agents/ontology/private").exists())
            self.assertFalse((spawned / ".agents/ontology/workspace").exists())
            for p in spawned.rglob("*"):
                if p.is_file():
                    self.assertNotIn(canary.encode("utf-8"), p.read_bytes(), str(p))
            self.assertNotIn("sqlite3", sys.modules)

    def test_tc_d1_domain_relations_isolated_and_broken_anchor_unverified(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sys_src = REPO_ROOT / ".agents/ontology/system"
            shutil.copytree(sys_src, root / ".agents/ontology/system")
            sys_before = _dir_tree_digest(root / ".agents/ontology/system")

            _write(
                root,
                "work/drafts/chapter-01.md",
                "# Chapter 01\n\n## Scene 1 — The Archive\n\nArya opens the iron chest. ^ch01-arya-entry\n",
            )
            _write(
                root,
                ".agents/ontology/workspace/domain/ws-domain-tc-d1.yaml",
                _load_fixture_or_fallback("ws-domain-tc-d1.yaml", _fallback_tc_d1_yaml()),
            )

            recs = ontology_check.load_ontology_records(root)
            res = ontology_check.query_domain_relations(recs, vault_root=root, mode="factory")
            self.assertIs(res["system_ontology_untouched"], True)
            self.assertEqual(res["records_deleted"], 0)
            self.assertEqual(_dir_tree_digest(root / ".agents/ontology/system"), sys_before)

            ent_ids = [e["id"] for e in res["domain_entities"]]
            self.assertTrue(all(eid.startswith("ws:domain:") for eid in ent_ids))
            self.assertIn("ws:domain:character:arya", ent_ids)
            self.assertIn("ws:domain:scene:chapter-01-archive", ent_ids)
            self.assertEqual(
                [r["id"] for r in res["matched_relations"]],
                ["ws:domain:link:arya-appears-in-ch01"],
            )
            unver = {u["id"]: u for u in res["unverified_records"]}
            self.assertIn("ws:domain:character:missing-anchor-character", unver)
            self.assertEqual(unver["ws:domain:character:missing-anchor-character"]["derived_status"], "unverified")
            self.assertIs(unver["ws:domain:character:missing-anchor-character"]["e3_eligible"], False)
            self.assertNotIn("sqlite3", sys.modules)


if __name__ == "__main__":
    unittest.main()
