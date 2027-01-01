#!/usr/bin/env python3
"""DEBT-0022 deterministic offline acceptance suite for sterile public delegation skills."""
from __future__ import annotations

import importlib.util
import io
import json
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import assemble_carik as ac
import ontology_check as oc
import test_assemble_carik as tac


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


SYNC_SKILLS = _load_module("sync_skills_d22", SCRIPTS_DIR / "sync-skills.py")

IMMUTABLE_11_HOST_BYTES = (
    b"pstack",
    b"pstack:",
    b"poteto",
    b"principle-",
    b"thermo-nuclear",
    b"thermos",
    b"interrogate",
    b"lauren tan",
    b"michael denyer",
    b"dietrichgebert",
    b"ponytail",
)
REMAINING_7_FACTORY_BYTES = (
    b"orca-bots",
    b"carik-brain-read",
    b"carik-brain-write",
    b"brain-lease-guard",
    b"skill-eval",
    b"agent-eval-loop",
    b"relai",
)
ALL_18_FORBIDDEN_BYTES = IMMUTABLE_11_HOST_BYTES + REMAINING_7_FACTORY_BYTES


def _stage_public_zip(tmp_dir: Path, *, override_release_version: str | None = None) -> tuple[Path, Path]:
    manifest = json.loads((ROOT / "work/build/carik-manifest.json").read_text(encoding="utf-8"))
    if override_release_version is not None:
        manifest["release_version"] = override_release_version
    exclude_patterns = list(manifest.get("exclude_patterns", []))
    ts = tuple(int(x) for x in manifest.get("zip_timestamp", [2026, 12, 2, 0, 0, 0]))
    zip_prefix = str(manifest.get("zip_prefix", "carik-vault"))
    staging = tmp_dir / "stage"
    staging.mkdir(parents=True, exist_ok=True)
    ac._populate_staging(staging, manifest, exclude_patterns, ts)  # type: ignore[arg-type]
    zip_path = tmp_dir / "carik-vault-release.zip"
    ac._build_deterministic_zip(staging, zip_path, zip_prefix, ts)  # type: ignore[arg-type]
    ac._verify_zip(zip_path, staging, zip_prefix)
    return staging, zip_path


def _writable_repo_temp_parent() -> Path:
    for cand in (
        ROOT / "work/build",
        ROOT / "work/build/carik",
        ROOT / "work/verification/debt-0022",
    ):
        if cand.is_dir():
            try:
                probe = tempfile.mkdtemp(dir=cand)
                shutil.rmtree(probe)
                return cand
            except PermissionError:
                continue
    raise AssertionError("No writable temp parent directory inside repository root for plugin build")


def _extract_frontmatter_description(skill_md: Path) -> str:
    return SYNC_SKILLS.skill_description(skill_md.read_text(encoding="utf-8"))


class TestDebt0022PublicDelegationAcceptance(unittest.TestCase):
    def test_sterile_public_zip_and_cowork_plugin_boundaries(self) -> None:
        with tempfile.TemporaryDirectory(prefix="d22_sterile_") as tmp:
            tmp_p = Path(tmp)
            staging, zip_path = _stage_public_zip(tmp_p)

            with zipfile.ZipFile(zip_path, "r") as zf:
                names = zf.namelist()
                pub_skills = {
                    n.split("/")[3]
                    for n in names
                    if n.startswith("carik-vault/.agents/skills/") and n.endswith("/SKILL.md")
                }
                self.assertEqual(len(pub_skills), 43)
                self.assertIn("subagents-management", pub_skills)
                self.assertIn("pane-management", pub_skills)
                for excluded_skill in ("orca-bots", "skill-eval", "deepseek-runner", "branch-scope"):
                    self.assertNotIn(excluded_skill, pub_skills)

                pm_scripts = sorted(
                    n for n in names
                    if n.startswith("carik-vault/.agents/skills/pane-management/scripts/") and not n.endswith("/")
                )
                self.assertEqual(len(pm_scripts), 20, pm_scripts)
                self.assertNotIn("carik-vault/.agents/skills/pane-management/scripts/report.sh", names)
                self.assertNotIn("carik-vault/.agents/skills/pane-management/scripts/record-report.sh", names)
                self.assertEqual(
                    [],
                    [n for n in names if n.startswith("carik-vault/.agents/skills/pane-management/tests/")],
                )

                sub_files = sorted(
                    n for n in names
                    if n.startswith("carik-vault/.agents/skills/subagents-management/") and not n.endswith("/")
                )
                self.assertEqual(len(sub_files), 5, sub_files)
                self.assertTrue(all(f.endswith(".md") for f in sub_files), sub_files)
                self.assertFalse(any(f.endswith((".py", ".sh")) for f in sub_files), sub_files)

                for info in zf.infolist():
                    if info.is_dir():
                        continue
                    low = tac.sterility_content(info.filename, zf.read(info))
                    for tok in ALL_18_FORBIDDEN_BYTES:
                        self.assertNotIn(tok, low, (info.filename, tok))

                cc_text = zf.read("carik-vault/.agents/skills/subagents-management/references/claude-code.md").decode("utf-8")
                self.assertNotRegex(cc_text, re.compile(r"carik-brain-|brain-lease-guard\.py|\.claude/agents/", re.I))

            # Verify DESCRIPTION_BUDGET <= 400, zero XML, and bidirectional ontology trigger parity
            cat_doc = oc.parse_ontology_yaml(
                (staging / ".agents/ontology/system/skills/catalog.yaml").read_text(encoding="utf-8")
            )
            cat_by_name = {e["name"]: e for e in cat_doc["entities"]}
            for slug in ("subagents-management", "pane-management"):
                self.assertIn(slug, cat_by_name)
                shipped_desc = _extract_frontmatter_description(staging / ".agents/skills" / slug / "SKILL.md")
                factory_desc = _extract_frontmatter_description(ROOT / ".agents/skills" / slug / "SKILL.md")
                self.assertGreater(len(shipped_desc), 0)
                self.assertLessEqual(len(shipped_desc), SYNC_SKILLS.DESCRIPTION_BUDGET)
                self.assertIsNone(re.search(r"<[^>]+>", shipped_desc), shipped_desc)
                for trig in cat_by_name[slug].get("triggers", []):
                    self.assertIn(trig, shipped_desc, (slug, trig))
                    self.assertIn(trig, factory_desc, (slug, trig))

            # Build Cowork plugin via sync-skills.py --build-claude-plugin --skill-set public
            with tempfile.TemporaryDirectory(dir=_writable_repo_temp_parent()) as ptmp:
                plugin_zip = Path(ptmp) / "d22-plugin.zip"
                subprocess.run(
                    [
                        sys.executable,
                        "-B",
                        str(SCRIPTS_DIR / "sync-skills.py"),
                        "--build-claude-plugin",
                        str(plugin_zip),
                        "--skill-set",
                        "public",
                    ],
                    cwd=ROOT,
                    check=True,
                    capture_output=True,
                    text=True,
                )
                with zipfile.ZipFile(plugin_zip, "r") as pzf:
                    pnames = pzf.namelist()
                    plugin_skills = {
                        n.split("/")[1]
                        for n in pnames
                        if n.startswith("skills/") and n.endswith("/SKILL.md")
                    }
                    self.assertEqual(len(plugin_skills), 43)
                    self.assertIn("subagents-management", plugin_skills)
                    self.assertIn("pane-management", plugin_skills)
                    self.assertFalse(any(n.startswith("skills/pane-management/scripts/") for n in pnames))
                    self.assertIn("skills/pane-management/SKILL.md", pnames)
                    self.assertIn("skills/pane-management/references/roster-archetypes.md", pnames)
                    self.assertIn("skills/pane-management/references/handshake-templates.md", pnames)
                    plugin_sub_files = [
                        n for n in pnames if n.startswith("skills/subagents-management/") and not n.endswith("/")
                    ]
                    self.assertEqual(len(plugin_sub_files), 5, plugin_sub_files)
                    for info in pzf.infolist():
                        if info.is_dir():
                            continue
                        low = tac.sterility_content(".agents/" + info.filename, pzf.read(info))
                        for tok in ALL_18_FORBIDDEN_BYTES:
                            self.assertNotIn(tok, low, (info.filename, tok))

            # Negative test: plugin_exclude_paths targeting an overridden file MUST fail closed (ValueError)
            neg_root = tmp_p / "neg-plugin-root"
            shutil.copytree(ROOT / ".agents/skills", neg_root / ".agents/skills", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            shutil.copytree(ROOT / "work/build/carik-source", neg_root / "work/build/carik-source", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            bad_manifest = json.loads((ROOT / "work/build/carik-manifest.json").read_text(encoding="utf-8"))
            bad_manifest["plugin_exclude_paths"] = ["skills/subagents-management/SKILL.md"]
            (neg_root / "work/build/carik-manifest.json").write_text(json.dumps(bad_manifest, indent=2), encoding="utf-8")
            with self.assertRaises(ValueError):
                SYNC_SKILLS.build_plugin(neg_root, Path("out-neg.zip"), "public")

    def test_non_git_pane_management_baseline_audit_and_ds_store_parity(self) -> None:
        with tempfile.TemporaryDirectory(prefix="d22_nongit_") as tmp:
            tmp_p = Path(tmp).resolve()
            _, zip_path = _stage_public_zip(tmp_p / "build")
            extract_parent = tmp_p / "extracted"
            extract_parent.mkdir()
            with zipfile.ZipFile(zip_path, "r") as zf:
                zf.extractall(extract_parent)
            vault = (extract_parent / "carik-vault").resolve()

            # Prove extracted vault has no .git repository
            git_probe = subprocess.run(
                ["/usr/bin/git", "rev-parse", "--show-toplevel"],
                cwd=vault,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(git_probe.returncode, 0, "Extracted public vault must not be a git repository")

            (vault / "work/drafts/grant-proposal.md").write_text("# Grant Proposal\nInitial draft.\n", encoding="utf-8")
            (vault / "work/canon/approved-policy.md").write_text("# Approved Policy\nFinal.\n", encoding="utf-8")

            pm_scripts = vault / ".agents/skills/pane-management/scripts"
            brief_schema_py = pm_scripts / "brief-schema.py"
            audit_writes_sh = pm_scripts / "audit-writes.sh"
            teardown_sh = pm_scripts / "teardown-team.sh"

            state_dir = vault / ".agents/sessions/runs/scb/state"
            state_dir.mkdir(parents=True)
            roster = {
                "prefix": "scb",
                "state_dir": ".agents/sessions/runs/scb/state",
                "monitor": {"write": [".agents/sessions/runs/scb/state/"]},
                "write_envelope": ["work/concept/grant-review-dossier.md"],
                "max_expansions": 0,
                "enforcement_achieved": "tier1-sandbox",
                "budget": {"posts": 12, "max_rounds": 3, "max_wall_seconds": 900},
                "brains": [
                    {
                        "id": "claim-checker",
                        "engine": "omp",
                        "skills": ["brave", "anti-sycophancy", "confidence"],
                        "objective": "Audit grant proposal claims against raw-kb/SOURCES.md",
                        "write": [],
                        "effects": [],
                    },
                    {
                        "id": "dossier-writer",
                        "engine": "agy",
                        "skills": ["brave", "markdown", "recommend"],
                        "objective": "Write grant review dossier",
                        "write": ["work/concept/grant-review-dossier.md"],
                        "cache_write": [".tool-cache/"],
                        "effects": ["durable"],
                    },
                ],
            }
            contract = {
                "objective": "Scenario B non-coding grant red-team review",
                "completion_condition": "Verified dossier written within boundary",
                "evaluator": {"kind": "owner", "check": "Owner review"},
                "out_of_scope": "work/canon/, work/drafts/grant-proposal.md",
                "ultimate_goal": "Evidence-grounded non-coding document audit",
                "write_envelope": ["work/concept/grant-review-dossier.md"],
                "max_expansions": 0,
                "max_risk_class": "R2",
                "budget": {"posts": 12, "max_rounds": 3, "max_wall_seconds": 900},
                "enforcement_achieved": "tier1-sandbox",
                "git_delivery": "none",
            }
            roster_path = state_dir / "roster.json"
            contract_path = state_dir / "contract.json"
            roster_path.write_text(json.dumps(roster, indent=2), encoding="utf-8")
            contract_path.write_text(json.dumps(contract, indent=2), encoding="utf-8")

            # Validate roster & render briefs with git_delivery='none'
            val_res = subprocess.run(
                [sys.executable, "-B", str(brief_schema_py), "--repo-root", str(vault), "--validate-roster", str(roster_path)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(val_res.returncode, 0, val_res.stderr)

            render_res = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(brief_schema_py),
                    "--repo-root",
                    str(vault),
                    "--render-briefs",
                    str(roster_path),
                    "--contract",
                    str(contract_path),
                    "--out-dir",
                    str(state_dir / "briefs"),
                    "--cwd",
                    str(vault),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(render_res.returncode, 0, render_res.stderr)

            # Negative control: reject git_delivery='none' when any brain adds effects:['git']
            git_roster = json.loads(json.dumps(roster))
            git_roster["brains"].append(
                {
                    "id": "git-brain",
                    "engine": "omp",
                    "skills": ["brave"],
                    "objective": "Git delivery",
                    "write": [".git/"],
                    "effects": ["git"],
                }
            )
            bad_roster_path = state_dir / "bad-roster.json"
            bad_roster_path.write_text(json.dumps(git_roster, indent=2), encoding="utf-8")
            neg_render = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(brief_schema_py),
                    "--repo-root",
                    str(vault),
                    "--render-briefs",
                    str(bad_roster_path),
                    "--contract",
                    str(contract_path),
                    "--out-dir",
                    str(state_dir / "briefs"),
                    "--cwd",
                    str(vault),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(neg_render.returncode, 2, neg_render.stdout + neg_render.stderr)
            self.assertIn("git_delivery='none'", neg_render.stderr)

            # Generate non-Git baseline.tsv + run.env
            (state_dir / "run.env").write_text(f"CWD={vault}\nBASE_HEAD=\n", encoding="utf-8")
            snap = subprocess.run(
                [sys.executable, "-B", str(brief_schema_py), "--snapshot-non-git", str(roster_path), "--cwd", str(vault)],
                capture_output=True,
                text=True,
                check=True,
            )
            (state_dir / "baseline.tsv").write_text(snap.stdout, encoding="utf-8")

            # Clean owned write + ignored Finder/cache/index/run-state artifacts -> exit 0 (violations=0)
            (vault / "work/concept/grant-review-dossier.md").write_text("# Grant Review Dossier\nVerified.\n", encoding="utf-8")
            (vault / ".DS_Store").write_bytes(b"\x00\x00\x00\x01Bud1")
            (vault / "work/.DS_Store").write_bytes(b"\x00\x00\x00\x01Bud1")
            (vault / "__pycache__").mkdir()
            (vault / "__pycache__/tmp.pyc").write_bytes(b"pyc")
            (vault / ".agents/index").mkdir(parents=True)
            (vault / ".agents/index/vault-fts5.sqlite").write_bytes(b"sqlite")
            (vault / ".agents/sessions/runs/scb/monitor").mkdir(parents=True)
            (vault / ".agents/sessions/runs/scb/monitor/ledger.jsonl").write_text("{}\n", encoding="utf-8")
            (vault / ".tool-cache").mkdir()
            (vault / ".tool-cache/scratch.json").write_text("{}\n", encoding="utf-8")

            audit_ok = subprocess.run(
                ["/bin/bash", str(audit_writes_sh), str(roster_path)],
                cwd=vault,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(audit_ok.returncode, 0, audit_ok.stdout + audit_ok.stderr)
            self.assertIn("OK work/concept/grant-review-dossier.md -> dossier-writer", audit_ok.stdout)
            self.assertIn("violations=0", audit_ok.stdout)

            # Unauthorized write to work/canon/unauthorized.md -> exit 5 (VIOLATION)
            (vault / "work/canon/unauthorized.md").write_text("unauthorized\n", encoding="utf-8")
            audit_bad_canon = subprocess.run(
                ["/bin/bash", str(audit_writes_sh), str(roster_path)],
                cwd=vault,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(audit_bad_canon.returncode, 5, audit_bad_canon.stdout + audit_bad_canon.stderr)
            self.assertIn("VIOLATION work/canon/unauthorized.md", audit_bad_canon.stdout)
            (vault / "work/canon/unauthorized.md").unlink()

            # Unauthorized edit to work/drafts/grant-proposal.md -> exit 5 (VIOLATION)
            (vault / "work/drafts/grant-proposal.md").write_text("tampered\n", encoding="utf-8")
            audit_bad_draft = subprocess.run(
                ["/bin/bash", str(audit_writes_sh), str(roster_path)],
                cwd=vault,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(audit_bad_draft.returncode, 5, audit_bad_draft.stdout + audit_bad_draft.stderr)
            self.assertIn("VIOLATION work/drafts/grant-proposal.md", audit_bad_draft.stdout)

            # Shipped teardown-team.sh without flag -> exit 1 without INC-0028
            td_res = subprocess.run(
                ["/bin/bash", str(teardown_sh), str(roster_path)],
                cwd=vault,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(td_res.returncode, 1)
            self.assertNotIn("INC-0028", td_res.stderr)

    def test_non_coding_scenarios_consent_solo_and_tier3_fallback_contracts(self) -> None:
        with tempfile.TemporaryDirectory(prefix="d22_contracts_") as tmp:
            staging, _ = _stage_public_zip(Path(tmp))

            for slug in ("subagents-management", "pane-management"):
                skill_md = staging / ".agents/skills" / slug / "SKILL.md"
                self.assertTrue(skill_md.is_file(), f"Missing shipped public skill: {slug}/SKILL.md")
                md = skill_md.read_text(encoding="utf-8")
                self.assertIn("explicit owner consent", md.lower(), slug)
                self.assertIn("solo override", md.lower(), slug)
                self.assertIn("work/canon/", md, slug)
                self.assertIn("enforcement_achieved = honor", md, slug)
                self.assertIn("new chat", md.lower(), slug)
                self.assertIn("never claim delegation or independent review", md.lower(), slug)

            adapter_expectations = {
                "antigravity.md": ("status: live-verified", "2.40.1"),
                "claude-code.md": ("status: active", "enforcement_achieved = honor"),
                "chatgpt-work.md": ("status: active", "enforcement_achieved = honor"),
                "orca-desktop.md": ("status: active", "enforcement_achieved = honor"),
            }
            refs_dir = staging / ".agents/skills/subagents-management/references"
            for fname, required_snippets in adapter_expectations.items():
                txt = (refs_dir / fname).read_text(encoding="utf-8")
                for snippet in required_snippets:
                    self.assertIn(snippet, txt, (fname, snippet))
                self.assertNotIn("work/verification/", txt, fname)

            recs = oc.load_ontology_records(staging)
            tier3_interfaces = (
                "sys:harness:interface:claude-desktop-cowork",
                "sys:harness:interface:chatgpt-desktop-standard",
                "sys:harness:interface:codex-cli",
                "sys:harness:interface:codex-desktop",
                "sys:harness:interface:cursor",
                "sys:harness:interface:windsurf",
                "sys:harness:interface:kiro",
                "sys:harness:interface:zed",
                "sys:harness:interface:deepseek-harness",
            )
            for iface in tier3_interfaces:
                ev = oc.evaluate_tier_readiness(recs, iface, session_assessments=[])
                self.assertEqual(ev["recommended_tier"], "tier-3-sequential-honor", (iface, ev))
                self.assertEqual(ev["enforcement_achieved"], "honor", (iface, ev))

            # Verified Tier 1 session assessments -> tier-1-herdr / os-sandbox
            tier1_sess = [
                {
                    "id": f"ws:harness:assessment:t1-{idx}",
                    "subject": {"interface": "sys:harness:interface:omp-cli"},
                    "capability": cap,
                    "assessments": {
                        "verified": {"value": "yes"},
                        "available_now": {"value": "yes"},
                        "authorized": {"value": "yes"},
                    },
                }
                for idx, cap in enumerate(
                    (
                        "sys:harness:capability:os-sandbox-exec",
                        "ws:harness:capability:herdr-env",
                        "ws:harness:capability:local-pane-management",
                    )
                )
            ]
            t1_ev = oc.evaluate_tier_readiness(recs, "sys:harness:interface:omp-cli", session_assessments=tier1_sess)
            self.assertEqual(t1_ev["recommended_tier"], "tier-1-herdr", t1_ev)
            self.assertEqual(t1_ev["enforcement_achieved"], "os-sandbox", t1_ev)

            # Verified 6-op Tier 2 session assessments -> tier-2-native-subagent / advisory
            tier2_sess = [
                {
                    "id": f"ws:harness:assessment:t2-{idx}",
                    "subject": {"interface": "sys:harness:interface:antigravity-app"},
                    "capability": cap,
                    "assessments": {
                        "verified": {"value": "yes"},
                        "available_now": {"value": "yes"},
                        "authorized": {"value": "yes"},
                    },
                }
                for idx, cap in enumerate(oc.REQUIRED_TIER2_OPS)
            ]
            t2_ev = oc.evaluate_tier_readiness(recs, "sys:harness:interface:antigravity-app", session_assessments=tier2_sess)
            self.assertEqual(t2_ev["recommended_tier"], "tier-2-native-subagent", t2_ev)
            self.assertEqual(t2_ev["enforcement_achieved"], "advisory", t2_ev)

    def test_public_ontology_projection_child_upgrade(self) -> None:
        with tempfile.TemporaryDirectory(prefix="d22_ont_upg_") as tmp:
            tmp_p = Path(tmp).resolve()
            staging, zip_path = _stage_public_zip(tmp_p / "stage-build", override_release_version="1.1.0")
            extracted_parent = tmp_p / "extracted"
            extracted_parent.mkdir()
            with zipfile.ZipFile(zip_path, "r") as zf:
                zf.extractall(extracted_parent)
            extracted = extracted_parent / "carik-vault"

            ont_res = subprocess.run(
                [sys.executable, "-B", str(SCRIPTS_DIR / "ontology_check.py"), "--vault", str(extracted), "--mode", "child", "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(ont_res.returncode, 0, ont_res.stdout + ont_res.stderr)
            payload = json.loads(ont_res.stdout)
            self.assertEqual(payload["class_c_count"], 0, payload)
            self.assertEqual(payload["class_b_count"], 0, payload)

            recs = oc.load_ontology_records(extracted)
            skill_recs = [r for r in recs if str(r.get("id", "")).startswith("sys:skills:skill:")]
            active_skill_recs = [r for r in skill_recs if r.get("review_status") != "retired"]
            retired_skill_recs = [r for r in skill_recs if r.get("review_status") == "retired"]
            self.assertEqual(len(active_skill_recs), 43)
            self.assertEqual(len(retired_skill_recs), 2)
            links = oc.parse_ontology_yaml((extracted / '.agents/ontology/system/skills/links.yaml').read_text())['links']
            self.assertEqual({(link['relation'], link['to']) for link in links
                              if link['from'] == 'sys:skills:skill:discuss'},
                             {('requires', 'sys:skills:skill:scratchpad'), ('requires', 'sys:skills:skill:define-goal')})

            gov_links = oc.parse_ontology_yaml(
                (extracted / ".agents/ontology/system/governance/links.yaml").read_text(encoding="utf-8")
            )["links"]
            self.assertEqual(len(gov_links), 9)
            gov_hints = {lk["id"]: lk["evidence"][0]["line_hint"] for lk in gov_links}
            self.assertEqual(gov_hints.get("sys:governance:link:delegation-tier-constrains-pane-management"), 63)
            self.assertEqual(gov_hints.get("sys:governance:link:delegation-tier-constrains-subagents-management"), 63)

            skill_links = oc.parse_ontology_yaml(
                (extracted / ".agents/ontology/system/skills/links.yaml").read_text(encoding="utf-8")
            )["links"]
            delegation_cap_links = [
                lk for lk in skill_links
                if lk.get("from") in ("sys:skills:skill:pane-management", "sys:skills:skill:subagents-management")
                and str(lk.get("to", "")).startswith("sys:harness:capability:")
            ]
            self.assertEqual(len(delegation_cap_links), 8, delegation_cap_links)
            self.assertFalse(any("orca-bots-conflicts" in str(lk.get("id", "")) for lk in skill_links))
            self.assertNotIn("sqlite3", sys.modules)

            # Single-hop 1.0.1 -> 1.1.0 child-vault upgrade via update_carik.py
            child = tmp_p / "child-1.0.1"
            child.mkdir()
            loaded_from_archive = False
            try:
                old_zip_bytes = subprocess.check_output(
                    ["/usr/bin/git", "show", "d60ff50:work/build/carik-vault-release.zip"],
                    cwd=ROOT,
                    stderr=subprocess.DEVNULL,
                )
                with zipfile.ZipFile(io.BytesIO(old_zip_bytes), "r") as ozf:
                    ozf.extractall(child)
                child_root = child / "carik-vault"
                loaded_from_archive = (child_root / ".agents/carik-release.json").is_file()
            except (subprocess.CalledProcessError, OSError, zipfile.BadZipFile):
                loaded_from_archive = False

            if not loaded_from_archive:
                # Shallow history: current package minus both delegation skills.
                child_root = child / "carik-vault"
                shutil.copytree(extracted, child_root)
                for slug in ("pane-management", "subagents-management"):
                    shutil.rmtree(child_root / ".agents/skills" / slug, ignore_errors=True)
                sm_p = child_root / ".agents/skills/manifest.json"
                sm_data = json.loads(sm_p.read_text(encoding="utf-8"))
                sm_data["harness_owned"].pop("pane-management", None)
                sm_data["harness_owned"].pop("subagents-management", None)
                sm_p.write_text(json.dumps(sm_data, indent=2) + "\n", encoding="utf-8")
                rel_p = child_root / ".agents/carik-release.json"
                rel_data = json.loads(rel_p.read_text(encoding="utf-8"))
                rel_data["release_version"] = "1.0.1"
                rel_data["upstream_skills"] = sorted(
                    s for s in rel_data["upstream_skills"] if s not in ("pane-management", "subagents-management")
                )
                rel_data["release_digest"] = ac.public_release_digest(child_root, rel_data)
                rel_p.write_text(json.dumps(rel_data, indent=2) + "\n", encoding="utf-8")

            # Seed owner-owned files that must be preserved untouched across upgrade
            owner_files = {
                "work/drafts/my-memo.md": "owner memo\n",
                "notes/daily.md": "owner note\n",
                "raw-kb/user-provided/source.txt": "owner source\n",
                ".agents/SOUL.md": "# Custom Owner Soul\nKeep verbatim.\n",
                ".agents/sessions/2026-12-29--scratch.md": "owner scratchpad\n",
            }
            for rel, content in owner_files.items():
                p = child_root / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(content, encoding="utf-8")

            updater = extracted / ".agents/skills/update-carik/scripts/update_carik.py"
            dry = subprocess.run(
                [sys.executable, "-B", str(updater), "--target", str(child_root), "--source", str(zip_path)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(dry.returncode, 0, dry.stdout + dry.stderr)
            dry_report = json.loads(dry.stdout)
            self.assertEqual(dry_report["status"], "dry-run", dry_report)
            plan_digest = dry_report["plan_digest"]

            apply_res = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(updater),
                    "--target",
                    str(child_root),
                    "--source",
                    str(zip_path),
                    "--apply",
                    "--plan-digest",
                    plan_digest,
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(apply_res.returncode, 0, apply_res.stdout + apply_res.stderr)
            apply_report = json.loads(apply_res.stdout)
            self.assertEqual(apply_report["status"], "applied", apply_report)
            self.assertEqual(apply_report["post_version"], "1.1.0", apply_report)

            # Both sterile skills installed cleanly
            self.assertTrue((child_root / ".agents/skills/subagents-management/SKILL.md").is_file())
            self.assertTrue((child_root / ".agents/skills/pane-management/SKILL.md").is_file())
            self.assertFalse((child_root / ".agents/skills/pane-management/scripts/report.sh").exists())
            self.assertFalse((child_root / ".agents/skills/pane-management/scripts/record-report.sh").exists())

            # All owner-owned files preserved byte-for-byte
            for rel, content in owner_files.items():
                self.assertEqual((child_root / rel).read_text(encoding="utf-8"), content, rel)


if __name__ == "__main__":
    unittest.main()
