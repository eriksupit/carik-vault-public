#!/usr/bin/env python3
"""Regression test suite for spawn_vault.py (Local Forge Vault Generator)."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
import uuid
import zipfile
from pathlib import Path

VAULT_ROOT = Path(__file__).resolve().parent.parent

import sys
SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import spawn_vault


def canonical_skills(root: Path) -> set[str]:
    """Factory-owned skills; local vendor symlinks from sync_vendor_skills.py are not canonical."""
    return {p.parent.name for p in (root / ".agents/skills").glob("*/SKILL.md") if not p.parent.is_symlink()}


def setUpModule():
    global VAULT_ROOT, SCRIPTS_DIR
    # Lane A TMPDIR must be a sibling, never a descendant of the factory under test.
    if not Path(tempfile.gettempdir()).resolve().is_relative_to(VAULT_ROOT):
        return
    from release_preflight import clean_export
    source = Path(os.environ['EXPORTS']) / 'spawn-source'
    clean_export(VAULT_ROOT, source)
    for rel in ('work/build/carik-manifest.json', 'scripts/spawn_vault.py', 'scripts/sync-skills.py',
                'scripts/release_preflight.py', 'scripts/run_lane_a.py', 'scripts/test_spawn_vault.py',
                'scripts/ontology_check.py', '.gitignore', 'profiles/app-build/templates/.gitignore',
                'work/build/carik-source/.gitignore',
                '.agents/skills/update-carik/scripts/update_carik.py', '.agents/skills/update-carik/SKILL.md'):
        if (VAULT_ROOT / rel).is_file():
            (source / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(VAULT_ROOT / rel, source / rel)
    if (VAULT_ROOT / '.agents/ontology/README.md').is_file():
        (source / '.agents/ontology').mkdir(parents=True, exist_ok=True)
        shutil.copyfile(VAULT_ROOT / '.agents/ontology/README.md', source / '.agents/ontology/README.md')
    if (VAULT_ROOT / '.agents/ontology/system').is_dir():
        shutil.copytree(VAULT_ROOT / '.agents/ontology/system', source / '.agents/ontology/system', dirs_exist_ok=True)
    VAULT_ROOT = source
    SCRIPTS_DIR = source / 'scripts'


class TestSpawnVault(unittest.TestCase):
    def setUp(self):
        self.temp_dir = Path(tempfile.mkdtemp(prefix="test-spawn-vault-"))

    def tearDown(self):
        if self.temp_dir.exists():
            shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_app_build_child_spawn_fails_closed_without_vendor_store(self):
        child = self.temp_dir / 'child'
        ok, msg = spawn_vault.spawn_vault(child, 'child', vault_source=VAULT_ROOT)
        self.assertTrue(ok, msg)
        target = self.temp_dir / 'grandchild'
        result = subprocess.run([sys.executable, '-B', 'scripts/spawn_vault.py', '--profile', 'app-build',
                                 '--target', str(target), '--allow-external'], cwd=child, capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn('consumer vaults without profiles/app-build/vendor/', result.stdout + result.stderr)
        self.assertFalse(target.exists())

    def test_release_identity(self):
        source = self._source_with_cache_litter()
        records = []
        for name, today in [('one', '2026-12-18'), ('two', '2027-02-03')]:
            target = self.temp_dir / name
            ok, message = spawn_vault.spawn_vault(target, name, source, today=today)
            self.assertTrue(ok, message)
            meta = json.loads((target / '.agents/carik-release.json').read_bytes())
            self.assertEqual(meta['release_version'], json.loads(
                (source / 'work/build/carik-manifest.json').read_bytes())['release_version'])
            self.assertRegex(meta['release_digest'], '^[a-f0-9]{64}$')
            self.assertEqual(len(meta['upstream_skills']), 110)
            self.assertIn('restate-goal', meta['upstream_skills'])
            self.assertEqual(len(meta['vendor_skill_digests']), 63)
            self.assertEqual(set(meta['retired_skill_digests'].keys()), {'carik-guided-goal', 'goal'})
            self.assertNotIn('release_zip_url', meta)
            records.append(meta['release_digest'])
            (source / '.agents/update-protect.txt').write_text('scripts/\n')
        self.assertEqual(*records)
        manifest = source / 'work/build/carik-manifest.json'
        manifest.unlink()
        for invalid in [None, '{}', '{"schema_version":true,"release_version":"0.9.0"}',
                        '{"schema_version":1,"release_version":"v0.9.0"}']:
            if invalid:
                manifest.write_text(invalid)
            dest = self.temp_dir / 'invalid'
            self.assertFalse(spawn_vault.spawn_vault(dest, 'invalid', source)[0])
            self.assertFalse(dest.exists())

    def test_generated_skill_profile_mismatch(self):
        child = self.temp_dir / 'child'
        ok, message = spawn_vault.spawn_vault(child, 'child', vault_source=VAULT_ROOT)
        self.assertTrue(ok, message)
        manifest = child / '.agents/skills/manifest.json'
        data = json.loads(manifest.read_bytes())
        data['harness_owned']['guided-goal']['profiles'] = ['carik']
        manifest.write_text(json.dumps(data))
        result = subprocess.run([sys.executable, '-B', 'scripts/sync-skills.py', '--check'], cwd=child,
                                env=dict(os.environ, HOME=str(self.temp_dir)), capture_output=True, text=True)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn('skill-profile-mismatch', result.stdout)
        self.assertIn('guided-goal', result.stdout)

    def test_invalid_vendor_inventory_returns_clean_spawn_error(self):
        source = self._source_with_cache_litter()
        (source / 'profiles/app-build/vendor/manifest.json').write_text('invalid')
        target = self.temp_dir / 'invalid'
        ok, message = spawn_vault.spawn_vault(target, 'invalid', vault_source=source)
        self.assertFalse(ok)
        self.assertIn('profile skills', message)
        self.assertFalse(target.exists())

    def test_spawned_app_build_child_passes_sync_skills_check(self):
        child = self.temp_dir / "child"
        env = dict(os.environ, HOME=str(self.temp_dir))
        subprocess.run([sys.executable, "-B", str(SCRIPTS_DIR / "spawn_vault.py"),
                        "--target", str(child), "--profile", "app-build", "--allow-external"],
                       env=env, check=True, capture_output=True)
        result = subprocess.run([sys.executable, "-B", "scripts/sync-skills.py", "--check"],
                                cwd=child, env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("errors=0", result.stdout)

    def test_module_exists(self):
        self.assertIsNotNone(spawn_vault, "spawn_vault module must exist and be importable")

    def test_validate_target(self):
        if spawn_vault is None:
            self.skipTest("spawn_vault not yet implemented")

        # 1. Valid target: non-existent directory
        target_new = self.temp_dir / "new-vault"
        is_valid, err = spawn_vault.validate_target(target_new, VAULT_ROOT)
        self.assertTrue(is_valid)
        self.assertIsNone(err)

        # 2. Valid target: empty existing directory
        target_empty = self.temp_dir / "empty-dir"
        target_empty.mkdir()
        is_valid, err = spawn_vault.validate_target(target_empty, VAULT_ROOT)
        self.assertTrue(is_valid)
        self.assertIsNone(err)

        # 3. Invalid target: directory with existing files
        target_dirty = self.temp_dir / "dirty-dir"
        target_dirty.mkdir()
        (target_dirty / "stray.txt").write_text("hello", encoding="utf-8")
        is_valid, err = spawn_vault.validate_target(target_dirty, VAULT_ROOT)
        self.assertFalse(is_valid)
        self.assertIn("not empty", str(err).lower())

        # 4. Invalid target: self recursion (vault root itself)
        is_valid, err = spawn_vault.validate_target(VAULT_ROOT, VAULT_ROOT)
        self.assertFalse(is_valid)
        self.assertIn("cannot be vault root", str(err).lower())

        # 5. Invalid target: inside current vault (sub-directory recursion)
        target_inside = VAULT_ROOT / "work" / "nested-vault"
        is_valid, err = spawn_vault.validate_target(target_inside, VAULT_ROOT)
        self.assertFalse(is_valid)
        self.assertIn("inside vault", str(err).lower())

    def test_render_template(self):
        if spawn_vault is None:
            self.skipTest("spawn_vault not yet implemented")

        template = "# {{PROJECT_NAME}}\nDate: {{DATE}}\n"
        rendered = spawn_vault.render_template(template, "Buku Sejarah Rempah", "2026-10-26")
        self.assertIn("# Buku Sejarah Rempah", rendered)
        self.assertIn("Date: 2026-10-26", rendered)
        self.assertNotIn("{{PROJECT_NAME}}", rendered)
        self.assertNotIn("{{DATE}}", rendered)

    def test_spawn_vault_structure(self):
        if spawn_vault is None:
            self.skipTest("spawn_vault not yet implemented")

        target = self.temp_dir / "proyek-esai-baru"
        project_name = "Esai Nusantara"
        today_str = "2026-10-26"

        success, msg = spawn_vault.spawn_vault(
            target_dir=target,
            project_name=project_name,
            vault_source=VAULT_ROOT,
            today=today_str,
        )
        self.assertTrue(success, f"spawn_vault failed: {msg}")

        # Check root files
        for fname in [
            "CARIK-CHARTER.md",
            "AGENTS.md",
            "README.md",
            "SCOPE.md",
            "WORKFLOW.md",
            "MULAI-DARI-SINI.md",
            "CREATIVE-LAW.md",
        ]:
            p = target / fname
            self.assertTrue(p.is_file(), f"Missing root file: {fname}")
            content = p.read_text(encoding="utf-8")
            self.assertNotIn("{{PROJECT_NAME}}", content)
            self.assertNotIn("{{DATE}}", content)
            if fname in ["AGENTS.md", "README.md", "SCOPE.md", "WORKFLOW.md", "MULAI-DARI-SINI.md", "CREATIVE-LAW.md"]:
                self.assertIn(project_name, content)

        # Check .obsidian identity files
        for obs_name in ["app.json", "appearance.json", "core-plugins.json"]:
            obs_file = target / ".obsidian" / obs_name
            self.assertTrue(obs_file.is_file(), f"Missing .obsidian file: {obs_name}")
            try:
                json.loads(obs_file.read_text(encoding="utf-8"))
            except Exception as e:
                self.fail(f"Invalid JSON in {obs_name}: {e}")

        # Default profile is app-build
        for sub in ["research", "implementation-plan", "build", "verification", "review"]:
            self.assertTrue((target / "work" / sub).is_dir(), f"Missing work/{sub}")

        self.assertTrue((target / "work" / "TODO.txt").is_file())
        self.assertTrue((target / "work" / "research" / "intake.md").is_file())

        # Check .agents directory
        agents_dir = target / ".agents"
        self.assertTrue(agents_dir.is_dir())
        self.assertTrue((agents_dir / "Context.md").is_file())
        self.assertTrue((agents_dir / "Lessons.md").is_file())
        self.assertTrue((agents_dir / "Memory.md").is_file())
        self.assertTrue((agents_dir / "policy.json").is_file())
        self.assertTrue((agents_dir / "skills.json").is_file())
        self.assertTrue((agents_dir / "hooks.json").is_file())

        # Check skills and hooks
        self.assertTrue((agents_dir / "skills" / "anti-sycophancy" / "SKILL.md").is_file())
        self.assertTrue((agents_dir / "hooks" / "vault-boundary-guard.py").is_file())
        self.assertTrue((agents_dir / "hooks" / "antigravity-adapter.py").is_file())

        # Check writing-style and scripts
        self.assertTrue((target / "writing-style" / "prose-writing-style.md").is_file())
        self.assertTrue((target / "scripts" / "prose_style_audit.py").is_file())
        self.assertTrue((target / "handoff" / "README.md").is_file())

    def test_spawned_vault_passes_continuity_integrity_gate(self):
        """A derived vault ships skills that run scripts/governance_store.py at closure
        and handoff; every gate command must succeed on a freshly spawned vault."""
        if spawn_vault is None:
            self.skipTest("spawn_vault not yet implemented")
        import subprocess

        target = self.temp_dir / "gate-vault"
        success, msg = spawn_vault.spawn_vault(
            target_dir=target,
            project_name="Gate Check",
            vault_source=VAULT_ROOT,
            today="2026-10-28",
        )
        self.assertTrue(success, f"spawn_vault failed: {msg}")
        self.assertIn("Governance Continuity Store", (target / "WORKFLOW.md").read_text(encoding="utf-8"))
        for command in ("rotate-anchors", "refresh-memory", "check", "archive-docs", "check-retention"):
            result = subprocess.run(
                [sys.executable, "scripts/governance_store.py", command],
                cwd=target, capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, f"{command}: {result.stdout}{result.stderr}")

    def test_spawned_vault_inherits_core_governance_with_executors(self):
        """A derived vault must ship standalone core governance sections (with zero
        legacy CORE_GOVERNANCE or HARNESS MANAGED markers) together with the hooks
        it says are wired; a rule without its executor is a dangling rule."""
        if spawn_vault is None:
            self.skipTest("spawn_vault not yet implemented")
        import subprocess

        target = self.temp_dir / "core-vault"
        success, msg = spawn_vault.spawn_vault(
            target_dir=target,
            project_name="Core Check",
            vault_source=VAULT_ROOT,
            today="2026-11-12",
        )
        self.assertTrue(success, f"spawn_vault failed: {msg}")
        workflow_text = (target / "WORKFLOW.md").read_text(encoding="utf-8")
        for section in (
            "## Universal Development Discipline",
            "## Summary-First Approval",
            "## Governance Continuity Store",
            "## Raw KB Source Provenance",
            "## Evidence Gates and Decision Authority",
            "## Isolated Git Commit and GitHub Push",
            "## Completion Checks",
        ):
            self.assertIn(section, workflow_text, f"WORKFLOW.md missing standalone section: {section}")
        for forbidden in ("CORE_GOVERNANCE", "HARNESS MANAGED"):
            self.assertNotIn(forbidden, workflow_text, f"WORKFLOW.md leaked legacy marker: {forbidden}")
        self.assertFalse(
            (target / "scripts" / "distribute_governance.py").exists(),
            "spawned vault must not ship retired distribute_governance.py",
        )

        agents_text = (target / "AGENTS.md").read_text(encoding="utf-8")
        for leaked in ("CORE_GOVERNANCE", "HARNESS MANAGED", "hatta", "vault-orientation", "summary-first-gate.py", "skill-gate.py"):
            self.assertNotIn(leaked.lower(), agents_text.lower(), f"AGENTS.md leaked forbidden string: {leaked}")
        result = subprocess.run(
            [sys.executable, "scripts/verify_activation.py", "."],
            cwd=target, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_no_dirty_state_leak(self):
        if spawn_vault is None:
            self.skipTest("spawn_vault not yet implemented")

        target = self.temp_dir / "clean-vault"
        success, msg = spawn_vault.spawn_vault(
            target_dir=target,
            project_name="Clean Vault",
            vault_source=VAULT_ROOT,
        )
        self.assertTrue(success, f"spawn_vault failed: {msg}")

        # Child Context.md should NOT contain parent's old session logs
        context_text = (target / ".agents" / "Context.md").read_text(encoding="utf-8")
        self.assertNotIn("Orientation completed", context_text)
        self.assertNotIn("Adversarial Review", context_text)
        self.assertIn("Clean Vault", context_text)

        # Child Memory.md and Lessons.md should be clean
        memory_text = (target / ".agents" / "Memory.md").read_text(encoding="utf-8")
        self.assertIn("Clean Vault", memory_text)

        # Child pipeline stages must not inherit the parent's artifacts
        for stage in ("build", "verification", "review"):
            leaked = [f.name for f in (target / "work" / stage).iterdir() if f.name != ".gitkeep"]
            self.assertEqual(leaked, [], f"Leaked work/{stage}: {leaked}")

    def test_archive_zip_creation(self):
        if spawn_vault is None:
            self.skipTest("spawn_vault not yet implemented")

        zip_target = self.temp_dir / "archive-test.zip"
        success, msg = spawn_vault.spawn_vault(
            target_dir=self.temp_dir / "zip-vault-staging",
            project_name="Zip Vault",
            vault_source=VAULT_ROOT,
            archive_zip_path=zip_target,
        )
        self.assertTrue(success, f"spawn_vault with zip failed: {msg}")
        self.assertTrue(zip_target.is_file(), "Archive zip was not created")
        self.assertGreater(zip_target.stat().st_size, 1000, "Archive zip is suspiciously small")


    def test_allow_existing_preserves_raw_kb(self):
        if spawn_vault is None:
            self.skipTest("spawn_vault not yet implemented")

        target = self.temp_dir / "existing-raw-kb-vault"
        user_prov = target / "raw-kb" / "user-provided"
        user_prov.mkdir(parents=True)
        seed_file = user_prov / "handoff.pdf"
        seed_file.write_bytes(b"PDF-DATA-KEEP")
        owner_skill = target / '.claude/skills/owner/SKILL.md'
        owner_skill.parent.mkdir(parents=True)
        owner_skill.write_text('preserve owner projection')

        # Without allow_existing -> rejected
        ok_default, _ = spawn_vault.spawn_vault(
            target_dir=target,
            project_name="Humas DKJ",
            vault_source=VAULT_ROOT,
        )
        self.assertFalse(ok_default)

        # With allow_existing=True -> succeeds and preserves raw-kb file
        ok_allow, msg = spawn_vault.spawn_vault(
            target_dir=target,
            project_name="Humas DKJ",
            vault_source=VAULT_ROOT,
            allow_existing=True,
        )
        self.assertTrue(ok_allow, f"spawn_vault with allow_existing failed: {msg}")
        self.assertEqual(owner_skill.read_text(), 'preserve owner projection')
        self.assertEqual(seed_file.read_bytes(), b"PDF-DATA-KEEP")
        self.assertTrue((target / "CARIK-CHARTER.md").is_file())
        self.assertTrue((target / "work" / "research").is_dir())

    def test_spawn_vault_app_build_profile(self):
        """Spawning without a profile defaults to app-build: a deterministic software-engineering
        vault with research/implementation-plan/build/verification/review stages,
        research/intake.md at research-pending, and passes all continuity & activation gates."""
        if spawn_vault is None:
            self.skipTest("spawn_vault not yet implemented")
        import subprocess

        target = self.temp_dir / "proyek-coding-baru"
        project_name = "Layanan API Nusantara"
        today_str = "2026-11-16"

        success, msg = spawn_vault.spawn_vault(
            target_dir=target,
            project_name=project_name,
            vault_source=VAULT_ROOT,
            today=today_str,
        )
        self.assertTrue(success, f"spawn_vault (app-build) failed: {msg}")

        # 1. Pipeline directories for app-build
        expected_stages = ["research", "implementation-plan", "build", "verification", "review"]
        for stage in expected_stages:
            self.assertTrue((target / "work" / stage).is_dir(), f"Missing work/{stage}")
        self.assertFalse((target / "work" / "inbox").exists(), "app-build must not create prose work/inbox")

        # 2. Entry artifact work/research/intake.md with status: research-pending
        intake = target / "work" / "research" / "intake.md"
        self.assertTrue(intake.is_file(), "Missing work/research/intake.md")
        intake_text = intake.read_text(encoding="utf-8")
        self.assertIn(project_name, intake_text)
        self.assertIn("status: research-pending", intake_text)

        # 3. Coding .gitignore and policy.json
        gitignore_text = (target / ".gitignore").read_text(encoding="utf-8")
        self.assertIn("node_modules/", gitignore_text)
        self.assertIn(".venv/", gitignore_text)
        policy_data = json.loads((target / ".agents" / "policy.json").read_text(encoding="utf-8"))
        self.assertEqual(policy_data.get("evidence_bearing"), [])

        # 4. AGENTS.md is self-contained with 110 local skills and 5 operational invariants
        agents_text = (target / "AGENTS.md").read_text(encoding="utf-8")
        for leaked in ("CORE_GOVERNANCE", "hatta", "vault-orientation", "summary-first-gate.py", "skill-gate.py"):
            self.assertNotIn(leaked.lower(), agents_text.lower(), f"AGENTS.md leaked forbidden string: {leaked}")
        child_skills = {p.parent.name for p in (target / ".agents" / "skills").glob("*/SKILL.md")}
        self.assertEqual(110, len(child_skills))
        self.assertIn("restate-goal", child_skills)
        self.assertIn("skill-eval", child_skills)
        self.assertTrue((target / ".agents" / "skills" / "skill-eval" / "SKILL.md").is_file())
        self.assertIn("subagents-management", child_skills)
        self.assertTrue((target / ".agents" / "skills" / "subagents-management" / "SKILL.md").is_file())
        self.assertIn("orca-bots", child_skills)
        self.assertTrue((target / ".agents" / "skills" / "orca-bots" / "SKILL.md").is_file())
        for host_card in ("antigravity.md", "chatgpt-work.md", "claude-code.md", "orca-desktop.md"):
            self.assertTrue(
                (target / ".agents" / "skills" / "subagents-management" / "references" / host_card).is_file(),
                f"Missing subagents-management host card: {host_card}",
            )
        self.assertTrue((target / ".agents" / "skills" / "owner-persona" / "SKILL.md").is_file())
        self.assertTrue((target / ".agents" / "commands" / "owner-persona.md").is_file())
        self.assertIn("/owner-persona", agents_text)
        self.assertIn(".agents/skills/owner-persona/SKILL.md", agents_text)
        self.assertNotIn("If you use an online AI service", agents_text)
        for skill_name in sorted(child_skills):
            self.assertIn(f"`{skill_name}`", agents_text, f"AGENTS.md missing local skill: {skill_name}")
        self.assertIn("## 7. ", agents_text, "AGENTS.md missing section 7 invariants")
        invariants_text = agents_text.split("## 7. ", 1)[1]
        for invariant_token in (
            "Orientation completed",
            "bootstrap",
            "orient",
            ".obsidian/core-plugins.json",
            "CLAUDE.md",
            "anti-prompt-injection",
            "vault-boundary-guard.py",
            "git-scope-guard.py",
            "verify_activation.py",
        ):
            self.assertIn(invariant_token, invariants_text, f"AGENTS.md section 7 missing invariant token: {invariant_token}")

        # 5. Continuity store and hook activation checks pass on spawned app-build vault
        for command in ("rotate-anchors", "refresh-memory", "check", "archive-docs", "check-retention"):
            res = subprocess.run(
                [sys.executable, "scripts/governance_store.py", command],
                cwd=target,
                capture_output=True,
                text=True,
            )
            self.assertEqual(res.returncode, 0, f"{command}: {res.stdout}{res.stderr}")

        act_res = subprocess.run(
            [sys.executable, "scripts/verify_activation.py", "."],
            cwd=target,
            capture_output=True,
            text=True,
        )
        self.assertEqual(act_res.returncode, 0, act_res.stdout + act_res.stderr)

    def test_agents_skill_parity_across_root_template_and_spawned(self):
        """Root AGENTS.md, app-build template AGENTS.md, and spawned AGENTS.md must match
        the corresponding profile's local skills in .agents/skills/ (1:1) and remain free of legacy tokens."""
        if spawn_vault is None:
            self.skipTest("spawn_vault not yet implemented")

        actual_skills = canonical_skills(VAULT_ROOT)
        self.assertEqual(52, len(actual_skills))

        target = self.temp_dir / "parity-vault"
        ok, msg = spawn_vault.spawn_vault(
            target_dir=target,
            project_name="Parity Check",
            vault_source=VAULT_ROOT,
            today="2026-12-01",
        )
        self.assertTrue(ok, f"spawn_vault failed: {msg}")

        forbidden = ("CORE_GOVERNANCE", "hatta", "vault-orientation", "summary-first-gate.py", "skill-gate.py")
        sources = {
            "root AGENTS.md": VAULT_ROOT / "AGENTS.md",
            "template AGENTS.md": VAULT_ROOT / "profiles" / "app-build" / "templates" / "AGENTS.md",
            "spawned AGENTS.md": target / "AGENTS.md",
        }
        for label, path in sources.items():
            with self.subTest(label=label):
                text = path.read_text(encoding="utf-8")
                match = re.search(
                    r"^## \d+\. (?:Roster Keahlian|Active Skill Roster)[^\n]*\n(.*?)(?=^## |\Z)",
                    text,
                    re.MULTILINE | re.DOTALL,
                )
                if match is None:
                    self.fail(f"{label}: missing Active Skill Roster / Roster Keahlian section")
                roster_skills = [
                    skill
                    for line in match.group(1).splitlines()
                    if line.startswith("- **") and ":**" in line
                    for skill in re.findall(r"`([^`]+)`", line.split(":**", 1)[1])
                ]
                self.assertEqual(len(roster_skills), len(set(roster_skills)), f"{label}: duplicate skills in roster")
                expected = actual_skills if path == VAULT_ROOT / 'AGENTS.md' else {
                    p.parent.name for p in (target / '.agents/skills').glob('*/SKILL.md')}
                self.assertEqual(set(roster_skills), expected, f"{label}: roster mismatch against .agents/skills/")
                for leaked in forbidden:
                    self.assertNotIn(leaked.lower(), text.lower(), f"{label}: leaked forbidden string {leaked}")

    def test_app_build_spawn_excludes_carik_only_kw_and_manifest_matches_disk(self):
        """Source and spawned .agents/skills/manifest.json must match actual local
        skills 1:1 with an empty global_only list."""
        if spawn_vault is None:
            self.skipTest("spawn_vault not yet implemented")

        actual_skills = canonical_skills(VAULT_ROOT)
        self.assertEqual(52, len(actual_skills))

        target = self.temp_dir / "manifest-parity-vault"
        ok, msg = spawn_vault.spawn_vault(
            target_dir=target,
            project_name="Manifest Parity",
            vault_source=VAULT_ROOT,
            today="2026-12-01",
        )
        self.assertTrue(ok, f"spawn_vault failed: {msg}")

        spawned_skills = {
            p.parent.name
            for p in (target / ".agents" / "skills").glob("*/SKILL.md")
        }
        self.assertEqual(len(spawned_skills), 110)

        self.assertEqual(actual_skills - spawned_skills, set(
            'plain-language catch-up reframe-problem sharpen-brief test-premise'.split()))
        self.assertFalse((target / 'profiles/app-build/vendor').exists())
        self.assertIn('guided-goal', spawned_skills)
        self.assertIn('restate-goal', spawned_skills)
        manifests = (
            ("source manifest.json", VAULT_ROOT / ".agents" / "skills" / "manifest.json", actual_skills),
            ("spawned manifest.json", target / ".agents" / "skills" / "manifest.json", spawned_skills),
        )
        for label, path, expected_skills in manifests:
            with self.subTest(label=label):
                data = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(
                    set(data["harness_owned"].keys()),
                    expected_skills,
                    f"{label}: harness_owned mismatch against disk",
                )
                self.assertEqual(data.get("global_only"), [], f"{label}: global_only must be empty")
                self.assertEqual(
                    data["harness_owned"].get("orca-bots"),
                    {
                        "category": "software-engineering",
                        "generated": "profile",
                        "live_data": [],
                        "profiles": ["app-build"],
                        "publish_user": False,
                    },
                    f"{label}: orca-bots manifest metadata mismatch",
                )

    def test_spawn_vault_unknown_profile_rejected(self):
        if spawn_vault is None:
            self.skipTest("spawn_vault not yet implemented")

        # 'carik' was retired with profiles/carik and templates/clean
        target = self.temp_dir / "retired-carik-vault"
        ok, msg = spawn_vault.spawn_vault(
            target_dir=target,
            project_name="Retired Profile",
            vault_source=VAULT_ROOT,
            profile="carik",
        )
        self.assertFalse(ok)
        self.assertIn("unknown profile", msg.lower())
        self.assertFalse(target.exists(), "rejected profile must leave no partial output")

    def _source_with_cache_litter(self) -> Path:
        """Copy of the vault's spawn inputs with planted __pycache__/.pyc/.DS_Store litter."""
        source = self.temp_dir / "source"
        top_level_skip = {".git", "work", "notes", "docs", "handoff", "raw-kb"}
        shutil.copytree(
            VAULT_ROOT,
            source,
            ignore=lambda d, names: [
                n for n in names
                if (Path(d) == VAULT_ROOT and n in top_level_skip)
                or (Path(d) == VAULT_ROOT / ".agents" and n == "sessions")
            ],
        )
        (source / 'work/build').mkdir(parents=True)
        shutil.copyfile(VAULT_ROOT / 'work/build/carik-manifest.json', source / 'work/build/carik-manifest.json')
        for litter_dir in (".agents/hooks", ".agents/skills/bootstrap/scripts", "profiles/app-build"):
            cache = source / litter_dir / "__pycache__"
            cache.mkdir(parents=True, exist_ok=True)
            (cache / "x.cpython-314.pyc").write_bytes(b"\0")
            (source / litter_dir / ".DS_Store").write_bytes(b"\0")
            (source / litter_dir / "stray.pyc").write_bytes(b"\0")
        return source

    def test_spawned_vault_is_complete_and_cache_free(self):
        target = self.temp_dir / "child"
        ok, msg = spawn_vault.spawn_vault(
            target_dir=target, project_name="Child", vault_source=self._source_with_cache_litter(), today="2026-11-25"
        )
        self.assertTrue(ok, msg)

        root_skills = canonical_skills(VAULT_ROOT)
        child_skills = {p.parent.name for p in (target / ".agents/skills").glob("*/SKILL.md")}
        self.assertEqual(110, len(child_skills))
        self.assertEqual(len(root_skills & child_skills), 47)
        self.assertIn("restate-goal", child_skills)
        vendor = json.loads((VAULT_ROOT / 'profiles/app-build/vendor/manifest.json').read_bytes())['skills']
        expected = root_skills - {'plain-language', 'catch-up', 'reframe-problem', 'sharpen-brief', 'test-premise'} | set(vendor)
        self.assertEqual(child_skills, expected)
        meta = json.loads((target / '.agents/carik-release.json').read_bytes())
        self.assertEqual(meta['upstream_skills'], sorted(expected))
        self.assertEqual(meta['vendor_skill_digests'], {k: v['post_filter_sha256'] for k, v in vendor.items()})
        manifest = json.loads((target / '.agents/skills/manifest.json').read_bytes())
        self.assertEqual(set(manifest['harness_owned']), expected)
        for path in (target / 'AGENTS.md', VAULT_ROOT / 'profiles/app-build/templates/AGENTS.md'):
            roster = path.read_text().split('## 6. Active Skill Roster')[1].split('On-request coexistence')[0]
            self.assertEqual(set(re.findall(r'`([a-z0-9-]+)`', roster)) - {'app-build'}, expected)
        for slug in ('discuss', 'create-presentation', 'task-dashboard'):
            rel = f'.agents/skills/{slug}/SKILL.md'
            self.assertEqual((target / rel).read_bytes(), (VAULT_ROOT / rel).read_bytes())

        litter = [str(p.relative_to(target)) for p in target.rglob("*") if p.name in ("__pycache__", ".DS_Store") or p.suffix == ".pyc"]
        self.assertEqual([], litter)

        self.assertIn(".agents/sessions/workers/", (target / ".gitignore").read_text(encoding="utf-8").splitlines())

        self.assertTrue((target / "CREATIVE-LAW.md").is_file())
        for workflow in ("WORKFLOW.md", "work/WORKFLOW.md"):
            text = (target / workflow).read_text(encoding="utf-8")
            self.assertIn("Intelligence-First", text, workflow)
            self.assertIn("[[CREATIVE-LAW]]", text, workflow)
            self.assertNotIn("](CREATIVE-LAW.md)", text, workflow)
            self.assertNotIn("](../CREATIVE-LAW.md)", text, workflow)
            self.assertNotIn("hooks-hardening-plan", text, workflow)

    def test_app_build_child_gets_sterile_checks_and_only_runtime_scripts(self):
        source = self._source_with_cache_litter()
        vendor_skills = source / 'profiles/app-build/vendor/skills'
        for folder in vendor_skills.iterdir():
            link = source / '.agents/skills' / folder.name
            if link.exists():
                shutil.rmtree(link)
            link.symlink_to(Path('../../profiles/app-build/vendor/skills') / folder.name, target_is_directory=True)
        hooks = source / '.agents/hooks'
        first = self.temp_dir / 'first'
        ok, msg = spawn_vault.spawn_vault(first, 'first', source, today='2026-12-21')
        self.assertTrue(ok, msg)
        prior = json.loads((first / '.agents/carik-release.json').read_bytes())
        (source / 'scripts/new_factory_tool.py').write_text('factory only\n')
        for index, folder in enumerate(('checks', 'Checks')):  # distinct dirs on case-insensitive volumes
            with self.subTest(folder=folder):
                for existing in [p for p in hooks.iterdir() if p.name.casefold() == 'checks']:
                    shutil.rmtree(existing)
                (hooks / folder).mkdir()
                (hooks / folder / 'private.py').write_text('factory only\n')
                child = self.temp_dir / f'child-{index}'
                ok, msg = spawn_vault.spawn_vault(child, 'child', source, today='2026-12-21')
                self.assertTrue(ok, msg)
                checks = [p for p in (child / '.agents/hooks').iterdir() if p.name.casefold() == 'checks']
                self.assertEqual([p.name for p in checks], ['checks'])
                self.assertEqual([p.name for p in checks[0].iterdir()], ['.gitkeep'])
                self.assertEqual((checks[0] / '.gitkeep').read_bytes(), b'')
                self.assertEqual([], [str(p) for p in child.rglob('private.py')])
                meta = json.loads((child / '.agents/carik-release.json').read_bytes())
                self.assertEqual({p.name for p in (child / 'scripts').iterdir()},
                                 set(spawn_vault.APP_BUILD_CHILD_RUNTIME_SCRIPTS))
                self.assertEqual([], [str(p) for p in child.rglob('*') if p.is_symlink()])
                self.assertEqual(110, len(canonical_skills(child)))
                self.assertEqual(meta['release_digest'], prior['release_digest'],
                                 'factory-only checks and scripts must not change the child release identity')
        for rule in ('.agents/hooks/checks/', '.agents/approvals/', 'writing-style/'):
            self.assertIn(rule, meta['protected_user_paths'])
        ignored = (child / '.gitignore').read_text(encoding='utf-8').splitlines()
        for rule in ('.agents/approvals/', '.agents/.update.lock', '.agents/.update-in-progress.json'):
            self.assertIn(rule, ignored)

    def _run_cli(self, *args: str, extra_env: dict[str, str] | None = None):
        import subprocess

        env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "VAULT_ALLOW_EXTERNAL": "", **(extra_env or {})}
        return subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "spawn_vault.py"), *args], env=env, capture_output=True, text=True, timeout=120
        )

    def test_outside_home_paths_are_external_too(self):
        # A path outside both the vault and the user's home; rejection must precede any mkdir.
        outside = Path("/") / f"carik-spawn-{uuid.uuid4().hex}" / "proj"
        self.assertFalse(outside.is_relative_to(Path.home().resolve()))
        result = self._run_cli("--target", str(outside))
        self.assertEqual(1, result.returncode, result.stdout + result.stderr)
        self.assertIn("Rejected", result.stderr)
        self.assertFalse(outside.parent.exists())

    def test_cli_external_target_with_zip_writes_only_zip(self):
        zip_out = self.temp_dir / "out" / "proj.zip"
        result = self._run_cli(
            "--target", str(self.temp_dir / "proj"), "--archive-zip", str(zip_out),
            extra_env={"VAULT_ALLOW_EXTERNAL": str(zip_out.parent)},
        )
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertFalse((self.temp_dir / "proj").exists())
        with zipfile.ZipFile(zip_out) as zf:
            self.assertIn("AGENTS.md", zf.namelist())

    def test_cli_refuses_external_zip_without_permission(self):
        result = self._run_cli("--target", str(self.temp_dir / "proj"), "--archive-zip", str(self.temp_dir / "x.zip"))
        self.assertEqual(1, result.returncode, result.stdout + result.stderr)
        self.assertFalse((self.temp_dir / "x.zip").exists())
        self.assertFalse((self.temp_dir / "proj").exists())

    def test_cli_external_target_with_explicit_permission(self):
        target = self.temp_dir / "proj"
        for args, env in ((("--allow-external",), None), ((), {"VAULT_ALLOW_EXTERNAL": str(self.temp_dir)})):
            with self.subTest(args=args, env=env):
                shutil.rmtree(target, ignore_errors=True)
                result = self._run_cli("--target", str(target), *args, extra_env=env)
                self.assertEqual(0, result.returncode, result.stdout + result.stderr)
                self.assertTrue((target / "AGENTS.md").is_file())

    def test_fresh_vault_ships_persona_ignores_and_no_private_files(self):
        source = self._source_with_cache_litter()
        for rel in (
            "PERSONA-PEMILIK.md",
            "profiles/app-build/templates/PERSONA-PEMILIK.md",
            ".agents/skills/bootstrap/PERSONA-PEMILIK.md",
            "profiles/app-build/backup-vault-contoh.zip",
            ".agents/skills/bootstrap/backup-lama.zip",
        ):
            (source / rel).write_text("SINTETIS-PERSONA", encoding="utf-8")
        target = self.temp_dir / "fresh"
        zip_out = self.temp_dir / "fresh.zip"
        ok, msg = spawn_vault.spawn_vault(
            target_dir=target, project_name="Fresh", vault_source=source, archive_zip_path=zip_out
        )
        self.assertTrue(ok, msg)
        self.assertTrue((target / "AGENTS.md").is_file())
        self.assertTrue((target / ".agents" / "SOUL.md").is_file())
        rel_meta_path = target / ".agents" / "carik-release.json"
        self.assertTrue(rel_meta_path.is_file())
        rel_meta = json.loads(rel_meta_path.read_text(encoding="utf-8"))
        self.assertEqual(rel_meta["profile"], "app-build")
        self.assertEqual(len(rel_meta["upstream_skills"]), 110)
        self.assertIn("restate-goal", rel_meta["upstream_skills"])
        self.assertIn("skill-eval", rel_meta["upstream_skills"])
        self.assertIn("owner-persona", rel_meta["upstream_skills"])
        self.assertIn("debt", rel_meta["upstream_skills"])
        self.assertIn("subagents-management", rel_meta["upstream_skills"])
        self.assertIn("orca-bots", rel_meta["upstream_skills"])
        for protected in ("AGENTS.md", "README.md", "WORKFLOW.md", "SCOPE.md", "PERSONA-PEMILIK.md", ".agents/SOUL.md", ".agents/Incidents.md", ".agents/incidents/", ".agents/Debt.md", ".agents/agent-identity.md"):
            self.assertIn(protected, rel_meta["protected_user_paths"])
        self.assertNotIn(".agents/Debt.md", rel_meta["upstream_owned_paths"])
        lines = (target / ".gitignore").read_text(encoding="utf-8").splitlines()
        self.assertIn("PERSONA-PEMILIK.md", lines)
        self.assertIn("backup-*.zip", lines)
        private = lambda name: name.lower() == "persona-pemilik.md" or (name.startswith("backup-") and name.endswith(".zip"))
        self.assertEqual([], [str(p) for p in target.rglob("*") if private(p.name)])
        with zipfile.ZipFile(zip_out) as zf:
            self.assertEqual([], [n for n in zf.namelist() if private(Path(n).name)])

    def test_archive_zip_rejects_nonempty_target_before_any_write(self):
        target = self.temp_dir / "dirty"
        target.mkdir()
        (target / "stray.txt").write_text("keep", encoding="utf-8")
        zip_out = self.temp_dir / "dirty.zip"
        zip_out.write_bytes(b"OLD-ZIP")
        for allow_existing in (False, True):
            with self.subTest(allow_existing=allow_existing):
                ok, msg = spawn_vault.spawn_vault(
                    target_dir=target, project_name="Dirty", vault_source=VAULT_ROOT,
                    archive_zip_path=zip_out, allow_existing=allow_existing,
                )
                self.assertFalse(ok)
                self.assertIn("archive-zip", msg)
                self.assertEqual(["stray.txt"], [p.name for p in target.iterdir()])
                self.assertEqual(b"OLD-ZIP", zip_out.read_bytes())

    def test_cli_archive_zip_rejects_nonempty_target(self):
        target = self.temp_dir / "proj"
        target.mkdir()
        (target / "stray.txt").write_text("keep", encoding="utf-8")
        zip_out = self.temp_dir / "out" / "proj.zip"
        zip_out.parent.mkdir()
        zip_out.write_bytes(b"OLD-ZIP")
        cases = {
            "external-staging": ((), {"VAULT_ALLOW_EXTERNAL": str(zip_out.parent)}),
            "local-allow-existing": (("--allow-external", "--allow-existing"), None),
        }
        for name, (args, env) in cases.items():
            with self.subTest(name):
                result = self._run_cli("--target", str(target), "--archive-zip", str(zip_out), *args, extra_env=env)
                self.assertEqual(1, result.returncode, result.stdout + result.stderr)
                self.assertIn("archive-zip", result.stderr)
                self.assertEqual(["stray.txt"], [p.name for p in target.iterdir()])
                self.assertEqual(b"OLD-ZIP", zip_out.read_bytes())
                self.assertEqual(["proj.zip"], [p.name for p in zip_out.parent.iterdir()])

    def test_spawned_vault_has_sterile_incident_store_ignoring_factory_canaries(self):
        source = self._source_with_cache_litter()
        # Plant synthetic factory incident active/archived records, non-empty .gitkeep, and dirty index
        src_inc = source / ".agents" / "incidents"
        src_inc.mkdir(parents=True, exist_ok=True)
        (src_inc / ".gitkeep").write_bytes(b"NON-EMPTY-SENTINEL")
        (src_inc / "INC-0001-canary.md").write_text("CANARY_ACTIVE_INCIDENT", encoding="utf-8")
        (src_inc / "archive").mkdir(exist_ok=True)
        (src_inc / "archive" / "INC-0002-canary.md").write_text("CANARY_ARCHIVED_INCIDENT", encoding="utf-8")
        (source / ".agents" / "Incidents.md").write_text("CANARY_FACTORY_INDEX", encoding="utf-8")

        target = self.temp_dir / "sterile-inc"
        ok, msg = spawn_vault.spawn_vault(target_dir=target, project_name="Sterile Inc", vault_source=source)
        self.assertTrue(ok, msg)

        inc_dir = target / ".agents" / "incidents"
        self.assertEqual([".gitkeep"], [p.name for p in inc_dir.iterdir()])
        self.assertEqual(b"", (inc_dir / ".gitkeep").read_bytes())
        self.assertEqual(
            b"# Incidents\n\n## Active incidents\n\nNo active incidents.\n",
            (target / ".agents" / "Incidents.md").read_bytes(),
        )
        self.assertTrue((target / ".agents" / "skills" / "incident" / "SKILL.md").is_file())
        self.assertTrue((target / ".agents" / "commands" / "incident.md").is_file())
        self.assertTrue((target / ".agents" / "hooks" / "incident-gate.py").is_file())

        # Missing source .gitkeep still creates zero-byte .gitkeep
        (src_inc / ".gitkeep").unlink()
        target2 = self.temp_dir / "sterile-inc-missing-keep"
        ok2, msg2 = spawn_vault.spawn_vault(target_dir=target2, project_name="Sterile Inc 2", vault_source=source)
        self.assertTrue(ok2, msg2)
        self.assertEqual(b"", (target2 / ".agents" / "incidents" / ".gitkeep").read_bytes())

    def test_spawn_includes_preview_assets_and_passes_preview_hooks(self):
        if spawn_vault is None:
            self.skipTest("spawn_vault not yet implemented")

        target = self.temp_dir / "preview-child-vault"
        ok, msg = spawn_vault.spawn_vault(
            target_dir=target,
            project_name="Preview Child",
            vault_source=VAULT_ROOT,
        )
        self.assertTrue(ok, msg)

        self.assertTrue((target / "scripts" / "preview_artifact.py").is_file())
        self.assertTrue((target / ".agents" / "previews" / "style.css").is_file())

        gitignore_text = (target / ".gitignore").read_text(encoding="utf-8")
        self.assertIn(".agents/previews/*", gitignore_text)
        self.assertIn("!.agents/previews/style.css", gitignore_text)

        # Initialize git in the spawned child vault to verify .gitignore rules and preview hook tests
        subprocess.run(["git", "init", "-q"], cwd=target, check=True)
        ign_html = subprocess.run(
            ["git", "check-ignore", "-q", "--no-index", ".agents/previews/preview.html"],
            cwd=target,
            check=False,
        )
        self.assertEqual(ign_html.returncode, 0, "HTML previews must remain git-ignored in child vault")
        ign_css = subprocess.run(
            ["git", "check-ignore", "-q", "--no-index", ".agents/previews/style.css"],
            cwd=target,
            check=False,
        )
        self.assertNotEqual(ign_css.returncode, 0, ".agents/previews/style.css must not be git-ignored")

        for hook_test in ("test_preview_style.py", "test_preview_artifact.py"):
            res = subprocess.run(
                [sys.executable, "-B", str(target / ".agents" / "hooks" / hook_test)],
                cwd=target,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(
                res.returncode,
                0,
                f"{hook_test} failed in spawned child vault:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}",
            )

    def test_local_preview_css_does_not_change_generated_style_or_release_digest(self):
        if spawn_vault is None:
            self.skipTest("spawn_vault not yet implemented")

        source = self.temp_dir / "fresh-clone-source"
        shutil.copytree(
            VAULT_ROOT,
            source,
            ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc", ".DS_Store", "carik", "previews", "sessions", ".lane-a-sandbox"),
        )
        self.assertFalse((source / ".agents" / "previews" / "style.css").exists())

        target = self.temp_dir / "fresh-clone-child"
        ok, msg = spawn_vault.spawn_vault(
            target_dir=target,
            project_name="Fresh Clone Child",
            vault_source=source,
        )
        self.assertTrue(ok, msg)
        css_file = target / ".agents" / "previews" / "style.css"
        self.assertTrue(css_file.is_file(), "style.css must be generated even when absent in vault_source")
        self.assertIn(":root", css_file.read_text(encoding="utf-8"))

        local_css = source / '.agents/previews/style.css'
        local_css.parent.mkdir(exist_ok=True)
        local_css.write_text('arbitrary local CSS')
        other = self.temp_dir / 'local-child'
        ok, msg = spawn_vault.spawn_vault(other, 'Local Child', source)
        self.assertTrue(ok, msg)
        self.assertEqual((other / '.agents/previews/style.css').read_bytes(), css_file.read_bytes())
        release = '.agents/carik-release.json'
        clean_meta = json.loads((target / release).read_bytes())
        local_meta = json.loads((other / release).read_bytes())
        self.assertEqual(local_meta['release_digest'], clean_meta['release_digest'])
        self.assertNotIn('.agents/previews/style.css', local_meta['seed_files'])

    def test_debt_ledger_seed_if_missing_preservation_and_safety(self):
        if spawn_vault is None:
            self.skipTest("spawn_vault not yet implemented")

        # 1. Fresh child gets sterile rendered .agents/Debt.md without factory DEBT-0001/DEBT-0002
        target = self.temp_dir / "debt-fresh"
        ok, msg = spawn_vault.spawn_vault(
            target_dir=target,
            project_name="Debt Fresh",
            vault_source=VAULT_ROOT,
            today="2026-12-13",
        )
        self.assertTrue(ok, msg)
        debt_file = target / ".agents" / "Debt.md"
        self.assertTrue(debt_file.is_file())
        debt_text = debt_file.read_text(encoding="utf-8")
        self.assertIn("date: 2026-12-13", debt_text)
        self.assertIn("# Engineering Debt", debt_text)
        self.assertNotIn("{{DATE}}", debt_text)
        self.assertNotIn("DEBT-0001", debt_text)
        self.assertNotIn("DEBT-0002", debt_text)

        # 2. --allow-existing preserves an existing real .agents/Debt.md byte-for-byte
        custom_bytes = b"---\ntitle: Engineering Debt\ndate: 2026-12-01\nupdated: 2026-12-01\ntype: debt-ledger\nstatus: active\ntags: [governance, debt]\n---\n\n# Engineering Debt\n\n## DEBT-0001\n- status: open\n"
        debt_file.write_bytes(custom_bytes)
        ok2, msg2 = spawn_vault.spawn_vault(
            target_dir=target,
            project_name="Debt Fresh",
            vault_source=VAULT_ROOT,
            today="2026-12-14",
            allow_existing=True,
        )
        self.assertTrue(ok2, msg2)
        self.assertEqual(debt_file.read_bytes(), custom_bytes)

        # 3. Symlink destination for .agents/Debt.md is rejected fail-closed
        mal_target = self.temp_dir / "debt-symlink"
        (mal_target / ".agents").mkdir(parents=True)
        outside = self.temp_dir / "outside-secret.md"
        outside.write_bytes(b"OUTSIDE-UNTOUCHED")
        os.symlink(outside, mal_target / ".agents" / "Debt.md")
        ok3, msg3 = spawn_vault.spawn_vault(
            target_dir=mal_target,
            project_name="Debt Mal",
            vault_source=VAULT_ROOT,
            allow_existing=True,
        )
        self.assertFalse(ok3)
        self.assertIn("unsafe seed target", msg3.lower())
        self.assertEqual(outside.read_bytes(), b"OUTSIDE-UNTOUCHED")

        # 4. Missing declared seed_if_missing source fails generation cleanly
        broken_source = self._source_with_cache_litter()
        (broken_source / "profiles" / "app-build" / "templates" / ".agents" / "Debt.md").unlink()
        target_missing = self.temp_dir / "debt-missing-src"
        ok4, msg4 = spawn_vault.spawn_vault(
            target_dir=target_missing,
            project_name="Debt Missing",
            vault_source=broken_source,
        )
        self.assertFalse(ok4)
        self.assertIn("missing resource_files seed source", msg4.lower())

    def test_spawn_app_build_ships_exact_claude_agents_and_ownership(self):
        target = self.temp_dir / "wave2-app-child"
        ok, msg = spawn_vault.spawn_vault(
            target_dir=target,
            project_name="Wave2 App",
            vault_source=VAULT_ROOT,
            today="2026-12-14",
        )
        self.assertTrue(ok, msg)
        for rel in (".claude/agents/carik-brain-read.md", ".claude/agents/carik-brain-write.md"):
            dst = target / rel
            self.assertTrue(dst.is_file() and not dst.is_symlink(), f"Missing regular agent file: {rel}")
            self.assertEqual(dst.read_bytes(), (VAULT_ROOT / rel).read_bytes())
        meta = json.loads((target / ".agents" / "carik-release.json").read_text(encoding="utf-8"))
        owned = meta["upstream_owned_paths"]
        self.assertIn(".claude/agents/carik-brain-read.md", owned)
        self.assertIn(".claude/agents/carik-brain-write.md", owned)
        self.assertNotIn(".claude/agents/", owned)
        act = subprocess.run(
            [sys.executable, "-B", "scripts/verify_activation.py", "."],
            cwd=target,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(act.returncode, 0, act.stdout + act.stderr)

    def test_spawn_preflight_rejects_missing_source_symlink_and_collisions_before_mutation(self):
        # 1. Each missing correlated app-build source file rejects before any mutation on existing target
        for missing_rel in (
            ".claude/agents/carik-brain-read.md",
            ".claude/agents/carik-brain-write.md",
            ".claude/settings.json",
            ".agents/hooks/brain-lease-guard.py",
            ".agents/hooks/parity-exemptions.json",
        ):
            with self.subTest(missing_source=missing_rel):
                broken_src = self._source_with_cache_litter()
                (broken_src / missing_rel).unlink()
                t_miss = self.temp_dir / f"preflight-miss-{missing_rel.replace('/', '_')}"
                t_miss.mkdir()
                (t_miss / "keep.txt").write_text("KEEP", encoding="utf-8")
                ok, msg = spawn_vault.spawn_vault(
                    target_dir=t_miss,
                    project_name="Preflight Miss",
                    vault_source=broken_src,
                    allow_existing=True,
                )
                self.assertFalse(ok, f"expected reject when {missing_rel} is missing")
                self.assertEqual([p.name for p in t_miss.iterdir()], ["keep.txt"])
                shutil.rmtree(broken_src, ignore_errors=True)

        # 2. CLI linked parent directory + parent traversal (..) reject before any mutation with unchanged sentinels
        real_parent = self.temp_dir / "real-parent"
        real_parent.mkdir()
        (real_parent / "sentinel-real.txt").write_text("REAL-SENTINEL", encoding="utf-8")
        (self.temp_dir / "sentinel-outer.txt").write_text("OUTER-SENTINEL", encoding="utf-8")
        linked_parent = self.temp_dir / "linked-parent"
        linked_parent.symlink_to(real_parent, target_is_directory=True)
        cli_res = self._run_cli("--target", str(linked_parent / "child"), "--allow-external")
        self.assertEqual(cli_res.returncode, 1, cli_res.stdout + cli_res.stderr)
        self.assertEqual([p.name for p in real_parent.iterdir()], ["sentinel-real.txt"])
        self.assertEqual((real_parent / "sentinel-real.txt").read_text(encoding="utf-8"), "REAL-SENTINEL")

        cli_trav = self._run_cli("--target", f"{linked_parent}/../trav-child", "--allow-external")
        self.assertEqual(cli_trav.returncode, 1, cli_trav.stdout + cli_trav.stderr)
        self.assertFalse((self.temp_dir / "trav-child").exists())
        self.assertEqual((real_parent / "sentinel-real.txt").read_text(encoding="utf-8"), "REAL-SENTINEL")
        self.assertEqual((self.temp_dir / "sentinel-outer.txt").read_text(encoding="utf-8"), "OUTER-SENTINEL")

        # 2b. Empty/zero-byte source files and invalid source wiring rejected before any mutation (MED 1)
        for bad_label, mutate_src in (
            ("zero-byte-guard", lambda s: (s / ".agents/hooks/brain-lease-guard.py").write_bytes(b"")),
            ("zero-byte-agent", lambda s: (s / ".claude/agents/carik-brain-read.md").write_bytes(b"")),
            (
                "invalid-handler-type",
                lambda s: (s / ".claude/settings.json").write_text(
                    (s / ".claude/settings.json").read_text(encoding="utf-8").replace(
                        '"type": "command",\n            "command": "command -v python3 >/dev/null 2>&1 || { printf \'brain-lease-guard',
                        '"type": "prompt",\n            "command": "command -v python3 >/dev/null 2>&1 || { printf \'brain-lease-guard',
                    ),
                    encoding="utf-8",
                ),
            ),
            (
                "substring-only-command",
                lambda s: (s / ".claude/settings.json").write_text(
                    json.dumps({
                        "hooks": {
                            "PreToolUse": [
                                {
                                    "matcher": "Agent|Task|Write|Edit|NotebookEdit|Bash",
                                    "hooks": [{"type": "command", "command": "python3 brain-lease-guard.py"}],
                                }
                            ]
                        }
                    }),
                    encoding="utf-8",
                ),
            ),
        ):
            with self.subTest(bad_source=bad_label):
                bad_src = self._source_with_cache_litter()
                mutate_src(bad_src)
                t_bad = self.temp_dir / f"preflight-badsrc-{bad_label}"
                t_bad.mkdir()
                (t_bad / "keep.txt").write_text("KEEP", encoding="utf-8")
                ok_b, _msg_b = spawn_vault.spawn_vault(
                    target_dir=t_bad,
                    project_name="Bad Src",
                    vault_source=bad_src,
                    allow_existing=True,
                )
                self.assertFalse(ok_b, f"expected reject for {bad_label}")
                self.assertEqual([p.name for p in t_bad.iterdir()], ["keep.txt"])
                shutil.rmtree(bad_src, ignore_errors=True)

        # 2c. Hardlinked (st_nlink > 1) correlated destination outputs rejected before any mutation (HIGH 2)
        for hl_rel, owned_meta in (
            (".claude/settings.json", False),
            (".agents/hooks/brain-lease-guard.py", False),
            (".agents/hooks/parity-exemptions.json", False),
            (".claude/agents/carik-brain-read.md", True),
        ):
            with self.subTest(hardlinked_output=hl_rel):
                ext_sentinel = self.temp_dir / f"sentinel-{hl_rel.replace('/', '_')}"
                ext_sentinel.write_bytes(b"OWNER-HARDLINK-SENTINEL")
                t_hl = self.temp_dir / f"preflight-hl-{hl_rel.replace('/', '_')}"
                dst_hl = t_hl / hl_rel
                dst_hl.parent.mkdir(parents=True, exist_ok=True)
                os.link(ext_sentinel, dst_hl)
                if owned_meta:
                    meta_p = t_hl / ".agents" / "carik-release.json"
                    meta_p.parent.mkdir(parents=True, exist_ok=True)
                    meta_p.write_text(json.dumps({"upstream_owned_paths": [hl_rel]}), encoding="utf-8")
                ok_hl, _msg_hl = spawn_vault.spawn_vault(
                    target_dir=t_hl,
                    project_name="Hardlink Target",
                    vault_source=VAULT_ROOT,
                    allow_existing=True,
                )
                self.assertFalse(ok_hl, f"expected reject for hardlinked {hl_rel}")
                self.assertEqual(ext_sentinel.read_bytes(), b"OWNER-HARDLINK-SENTINEL")
                self.assertFalse((t_hl / "CARIK-CHARTER.md").exists())

        # 3. Symlinked .claude, .agents/hooks, and .claude/settings.json reject before any mkdir/copy
        outside = self.temp_dir / "outside-claude"
        outside.mkdir()
        outside_file = self.temp_dir / "outside-settings.json"
        outside_file.write_text("OUTSIDE-SETTINGS", encoding="utf-8")

        for label, setup in (
            ("claude-dir-link", lambda t: (t / ".claude").symlink_to(outside, target_is_directory=True)),
            ("hooks-dir-link", lambda t: ((t / ".agents").mkdir(), (t / ".agents" / "hooks").symlink_to(outside, target_is_directory=True))),
            ("settings-file-link", lambda t: ((t / ".claude").mkdir(), (t / ".claude" / "settings.json").symlink_to(outside_file))),
        ):
            with self.subTest(link_case=label):
                t_sym = self.temp_dir / f"preflight-sym-{label}"
                t_sym.mkdir()
                (t_sym / "keep.txt").write_text("KEEP", encoding="utf-8")
                setup(t_sym)
                ok2, _msg2 = spawn_vault.spawn_vault(
                    target_dir=t_sym,
                    project_name="Preflight Sym",
                    vault_source=VAULT_ROOT,
                    allow_existing=True,
                )
                self.assertFalse(ok2)
                self.assertFalse((t_sym / "CARIK-CHARTER.md").exists())
                self.assertEqual(list(outside.iterdir()), [])
                self.assertEqual(outside_file.read_text(encoding="utf-8"), "OUTSIDE-SETTINGS")

        # 4. Pre-existing collision (including case alias) rejects before any mutation
        t_col = self.temp_dir / "preflight-collision"
        (t_col / ".claude" / "agents").mkdir(parents=True)
        (t_col / "keep.txt").write_text("KEEP", encoding="utf-8")
        (t_col / ".claude" / "agents" / "CARIK-BRAIN-READ.MD").write_text("LOCAL-CUSTOM", encoding="utf-8")
        ok3, _msg3 = spawn_vault.spawn_vault(
            target_dir=t_col,
            project_name="Preflight Col",
            vault_source=VAULT_ROOT,
            allow_existing=True,
        )
        self.assertFalse(ok3)
        self.assertFalse((t_col / "CARIK-CHARTER.md").exists(), "preflight must reject before writing any files")
        self.assertEqual((t_col / ".claude" / "agents" / "CARIK-BRAIN-READ.MD").read_text(encoding="utf-8"), "LOCAL-CUSTOM")

        # 5. Prepopulated non-app-build child with sentinel bytes in excluded hook is rejected unchanged
        src_alt = self._source_with_cache_litter()
        synth_dir = src_alt / "profiles" / "notes-only"
        shutil.copytree(src_alt / "profiles" / "app-build", synth_dir)
        pdata = json.loads((synth_dir / "profile.json").read_text(encoding="utf-8"))
        pdata["name"] = "notes-only"
        (synth_dir / "profile.json").write_text(json.dumps(pdata, indent=2) + "\n", encoding="utf-8")

        t_alt = self.temp_dir / "prepop-alt-child"
        (t_alt / ".agents" / "hooks").mkdir(parents=True)
        sentinel = t_alt / ".agents" / "hooks" / "brain-lease-guard.py"
        sentinel.write_bytes(b"OWNER-SENTINEL-BYTES")
        ok4, _msg4 = spawn_vault.spawn_vault(
            target_dir=t_alt,
            project_name="Notes Prepop",
            vault_source=src_alt,
            profile="notes-only",
            allow_existing=True,
        )
        self.assertFalse(ok4)
        self.assertEqual(sentinel.read_bytes(), b"OWNER-SENTINEL-BYTES")
        self.assertFalse((t_alt / "CARIK-CHARTER.md").exists())

    def test_spawn_non_app_build_filters_wave2_assets_and_preserves_parity(self):
        src = self._source_with_cache_litter()
        # Create a synthetic non-app-build profile cloned from app-build
        synth_dir = src / "profiles" / "notes-only"
        shutil.copytree(src / "profiles" / "app-build", synth_dir)
        prof_json = synth_dir / "profile.json"
        pdata = json.loads(prof_json.read_text(encoding="utf-8"))
        pdata["name"] = "notes-only"
        prof_json.write_text(json.dumps(pdata, indent=2) + "\n", encoding="utf-8")

        target = self.temp_dir / "non-app-child"
        ok, msg = spawn_vault.spawn_vault(
            target_dir=target,
            project_name="Notes Only",
            vault_source=src,
            profile="notes-only",
            today="2026-12-14",
        )
        self.assertTrue(ok, msg)
        self.assertFalse((target / ".claude" / "agents").exists())
        self.assertFalse((target / ".agents" / "hooks" / "brain-lease-guard.py").exists())
        self.assertFalse((target / ".agents" / "hooks" / "test_brain_lease_guard.py").exists())

        settings = json.loads((target / ".claude" / "settings.json").read_text(encoding="utf-8"))
        pre_matchers = [g.get("matcher") for g in settings.get("hooks", {}).get("PreToolUse", [])]
        self.assertNotIn("Agent|Task|Write|Edit|NotebookEdit|Bash", pre_matchers)
        self.assertNotIn("brain-lease-guard.py", (target / ".claude" / "settings.json").read_text(encoding="utf-8"))
        self.assertIn("vault-boundary-guard.py", (target / ".claude" / "settings.json").read_text(encoding="utf-8"))

        exemptions = json.loads((target / ".agents" / "hooks" / "parity-exemptions.json").read_text(encoding="utf-8"))
        self.assertNotIn("brain-lease-guard.py", exemptions.get("hooks", {}))

        meta = json.loads((target / ".agents" / "carik-release.json").read_text(encoding="utf-8"))
        self.assertNotIn(".claude/agents/carik-brain-read.md", meta["upstream_owned_paths"])
        self.assertNotIn(".claude/agents/carik-brain-write.md", meta["upstream_owned_paths"])

        act = subprocess.run(
            [sys.executable, "-B", "scripts/verify_activation.py", "."],
            cwd=target,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(act.returncode, 0, act.stdout + act.stderr)

    def test_debt_0011_bootstrap_version_gate_and_projected_digest(self) -> None:
        up_post, prot_post, scripts_post = spawn_vault._app_build_policy_lists()
        self.assertEqual(scripts_post, spawn_vault.APP_BUILD_CHILD_RUNTIME_SCRIPTS)
        self.assertIn("ontology_check.py", scripts_post)
        self.assertIn(".agents/ontology/README.md", up_post)
        self.assertIn(".agents/ontology/system/", up_post)
        self.assertIn(".agents/ontology/workspace/", prot_post)
        self.assertIn(".agents/ontology/private/", prot_post)
        self.assertIn(".agents/harness/", prot_post)

        src = self._source_with_cache_litter()
        mpath = src / "work/build/carik-manifest.json"
        mdata = json.loads(mpath.read_text(encoding="utf-8"))
        mdata["release_version"] = "0.9.11"
        mpath.write_text(json.dumps(mdata, indent=2) + "\n", encoding="utf-8")

        design_doc = src / "docs/design/2026-12-27-synth.md"
        design_doc.parent.mkdir(parents=True, exist_ok=True)
        design_doc.write_text("# Synth\n\n## Update History\n\n- Approved\n", encoding="utf-8")

        synth_yaml = (
            "schema_version: 1\n"
            "domain: harness\n"
            "scope: sys\n"
            "entities:\n"
            "  - id: sys:harness:capability:synth-approved\n"
            "    kind: capability\n"
            "    name: Synth Approved\n"
            "    provenance: owner_statement\n"
            '    review_status: "approved"\n'
            "    anchors:\n"
            '      - path: ".agents/skills/harness-aware/SKILL.md"\n'
            '        heading: "Procedure"\n'
            "    approval_evidence:\n"
            '      - path: "docs/design/2026-12-27-synth.md"\n'
            '        heading: "Update History"\n'
            "  - id: sys:harness:capability:synth-proposed\n"
            "    kind: capability\n"
            "    name: Synth Proposed\n"
            "    provenance: agent_inference\n"
            '    review_status: "proposed"\n'
            "    anchors:\n"
            '      - path: ".agents/skills/harness-aware/SKILL.md"\n'
            '        heading: "Procedure"\n'
            "    approval_evidence: []\n"
        )
        synth_path = src / ".agents/ontology/system/harness/synth.yaml"
        synth_path.parent.mkdir(parents=True, exist_ok=True)
        synth_path.write_text(synth_yaml, encoding="utf-8")

        projected_text, _ = spawn_vault.project_sys_ontology_yaml(
            synth_yaml, src, target_profile="app-build"
        )
        self.assertIsNotNone(projected_text)
        assert projected_text is not None
        self.assertIn(".agents/carik-release.json", projected_text)
        self.assertNotIn("docs/design/2026-12-27-synth.md", projected_text)
        self.assertIn('review_status: "proposed"', projected_text)

        child = self.temp_dir / "child-0910-proj"
        ok, msg = spawn_vault.spawn_vault(child, "child-0910", src, today="2026-12-27")
        self.assertTrue(ok, msg)
        installed_bytes = (child / ".agents/ontology/system/harness/synth.yaml").read_bytes()
        self.assertEqual(installed_bytes, projected_text.encode("utf-8"))
        self.assertNotEqual(installed_bytes, synth_yaml.encode("utf-8"))

        meta = json.loads((child / ".agents/carik-release.json").read_text(encoding="utf-8"))
        manifest, digests = spawn_vault.profile_skills(src, "app-build")
        recomputed = spawn_vault.profile_release_metadata(src, "app-build", manifest, digests, "2026-12-27")
        self.assertEqual(meta["release_digest"], recomputed["release_digest"])

    def test_debt_0011_gitignore_covers_ontology_private_and_workspace(self) -> None:
        root_gi = (VAULT_ROOT / ".gitignore").read_text(encoding="utf-8")
        self.assertIn(".agents/ontology/private/", root_gi)
        self.assertIn(".agents/ontology/workspace/", root_gi)
        self.assertIn("PERSONA-PEMILIK.md", root_gi)
        self.assertIn("backup-*.zip", root_gi)

        app_tpl_gi = (VAULT_ROOT / "profiles/app-build/templates/.gitignore").read_text(encoding="utf-8")
        self.assertIn(".agents/ontology/private/", app_tpl_gi)
        self.assertIn("PERSONA-PEMILIK.md", app_tpl_gi)
        self.assertIn("backup-*.zip", app_tpl_gi)

        pub_gi = (VAULT_ROOT / "work/build/carik-source/.gitignore").read_text(encoding="utf-8")
        self.assertIn(".agents/ontology/private/", pub_gi)
        self.assertIn("PERSONA-PEMILIK.md", pub_gi)
        self.assertIn("backup-*.zip", pub_gi)

    def test_debt_0011_0910_spawned_child_ships_stage1_ontology(self) -> None:
        child = self.temp_dir / "child-default-0910"
        ok, msg = spawn_vault.spawn_vault(child, "child-default-0910", vault_source=VAULT_ROOT, today="2026-12-27")
        self.assertTrue(ok, msg)
        expected_files = (
            ".agents/ontology/README.md",
            ".agents/ontology/system/harness/capabilities.yaml",
            ".agents/ontology/system/harness/interfaces.yaml",
            ".agents/ontology/system/harness/links.yaml",
            ".agents/ontology/system/harness/assessments.yaml",
            "scripts/ontology_check.py",
        )
        for rel in expected_files:
            self.assertTrue((child / rel).is_file(), f"Missing Stage 1 ontology file in spawned child: {rel}")
        res = subprocess.run(
            [sys.executable, "-B", "scripts/ontology_check.py", "--mode", "child", "--json"],
            cwd=child,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        payload = json.loads(res.stdout)
        self.assertEqual(payload["class_c_count"], 0, payload)
        self.assertEqual(payload["class_b_count"], 0, payload)

    def test_stage3_canonical_charter_spawn_and_anchor_overrides_parity(self) -> None:
        self.assertFalse((VAULT_ROOT / "profiles/app-build/templates/CARIK-CHARTER.md").exists())
        child = self.temp_dir / "child-canonical-charter"
        ok, msg = spawn_vault.spawn_vault(child, "child-canonical-charter", vault_source=VAULT_ROOT, today="2026-12-28")
        self.assertTrue(ok, msg)
        self.assertEqual(
            (child / "CARIK-CHARTER.md").read_bytes(),
            (VAULT_ROOT / "CARIK-CHARTER.md").read_bytes(),
        )
        overrides = spawn_vault.app_build_anchor_overrides(VAULT_ROOT)
        self.assertEqual(overrides["CARIK-CHARTER.md"], VAULT_ROOT / "CARIK-CHARTER.md")
        self.assertEqual(overrides["WORKFLOW.md"], VAULT_ROOT / "profiles/app-build/WORKFLOW.md")
        self.assertEqual(overrides["AGENTS.md"], VAULT_ROOT / "profiles/app-build/templates/AGENTS.md")
        self.assertEqual(overrides["CREATIVE-LAW.md"], VAULT_ROOT / "profiles/app-build/templates/CREATIVE-LAW.md")

    def test_debt_0012_index_hygiene_and_spawn_exclusion(self) -> None:
        for rel in (".gitignore", "profiles/app-build/templates/.gitignore", "work/build/carik-source/.gitignore"):
            lines = (VAULT_ROOT / rel).read_text(encoding="utf-8").splitlines()
            self.assertIn("/.agents/index/", lines, f"Missing /.agents/index/ in {rel}")
            self.assertNotIn("!/.agents/index/", lines, f"Negated /.agents/index/ in {rel}")

        _, prot_post, scripts_post = spawn_vault._app_build_policy_lists()
        self.assertIn(".agents/index/", prot_post)
        self.assertEqual(len(scripts_post), 8)
        self.assertNotIn("fts5_index.py", scripts_post)

        src = self._source_with_cache_litter()
        idx_dir = src / ".agents/index"
        idx_dir.mkdir(parents=True, exist_ok=True)
        (idx_dir / "vault-fts5.sqlite").write_bytes(b"SQLite format 3\x00dummy")
        (idx_dir / "owner-private-fts5.sqlite").write_bytes(b"SQLite format 3\x00priv")
        (idx_dir / "owner-private-paths.json").write_text("[]\n", encoding="utf-8")

        child = self.temp_dir / "child-no-index-leak"
        ok, msg = spawn_vault.spawn_vault(child, "child-no-index-leak", vault_source=src, today="2026-12-29")
        self.assertTrue(ok, msg)
        self.assertFalse((child / ".agents/index").exists(), ".agents/index must never be copied into spawned child")
        self.assertEqual([], list(child.rglob("*.sqlite*")))
        self.assertFalse((child / "scripts/fts5_index.py").exists())
        meta = json.loads((child / ".agents/carik-release.json").read_text(encoding="utf-8"))
        self.assertIn(".agents/index/", meta["protected_user_paths"])
        self.assertIn("/.agents/index/", (child / ".gitignore").read_text(encoding="utf-8").splitlines())

    def test_spawn_vault_excludes_factory_agent_identity_case_insensitively(self):
        src = self._source_with_cache_litter()
        for spelling in ("agent-identity.md", "Agent-Identity.md"):
            with self.subTest(spelling=spelling):
                seeded = src / ".agents" / spelling
                seeded.write_text("---\ntype: agent-identity\n---\n", encoding="utf-8")
                try:
                    child = self.temp_dir / f"child-no-identity-{spelling.lower().replace('.', '-')}"
                    if child.exists():
                        shutil.rmtree(child)
                    ok, msg = spawn_vault.spawn_vault(child, "child-no-identity", vault_source=src, today="2026-12-31")
                    self.assertTrue(ok, msg)
                    self.assertFalse((child / ".agents/agent-identity.md").exists(), f"{spelling} leaked into child")
                    self.assertFalse((child / ".agents" / spelling).exists(), f"{spelling} leaked into child")
                    meta = json.loads((child / ".agents/carik-release.json").read_text(encoding="utf-8"))
                    self.assertIn(".agents/agent-identity.md", meta["protected_user_paths"])
                    self.assertNotIn("agent-identity.md", (child / ".gitignore").read_text(encoding="utf-8"))
                finally:
                    if seeded.exists():
                        seeded.unlink()

    def test_spawn_vault_binds_retired_skill_digests_in_release_digest(self):
        src = self._source_with_cache_litter()
        manifest, digests = spawn_vault.profile_skills(src, "app-build")
        meta1 = spawn_vault.profile_release_metadata(src, "app-build", manifest, digests, "2026-12-31")
        self.assertEqual(set(meta1["retired_skill_digests"].keys()), {"carik-guided-goal", "goal"})
        mutated_manifest = json.loads(json.dumps(manifest))
        mutated_manifest["retired_digests"]["goal"] = ["0" * 64]
        meta2 = spawn_vault.profile_release_metadata(src, "app-build", mutated_manifest, digests, "2026-12-31")
        self.assertNotEqual(meta1["release_digest"], meta2["release_digest"])


if __name__ == "__main__":
    unittest.main()
