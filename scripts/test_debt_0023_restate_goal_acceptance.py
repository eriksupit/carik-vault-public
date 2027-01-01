#!/usr/bin/env python3
"""Layer A deterministic offline acceptance suite for DEBT-0023 (restate-goal on-request)."""
from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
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

import ontology_check
import spawn_vault
from test_assemble_carik import FORBIDDEN_HOST_TOOL_BYTES, FORBIDDEN_TOKENS, sterility_content

RESTATE_SKILL_MD = ".agents/skills/restate-goal/SKILL.md"
VENDOR_IN_YOUR_OWN_WORDS = "profiles/app-build/vendor/skills/in-your-own-words/SKILL.md"
VENDOR_INTERROGATE = "profiles/app-build/vendor/skills/interrogate/SKILL.md"
MANUAL_READ_PATH = f"manual-read:{RESTATE_SKILL_MD}"

HOOK_CONFIG_PATHS = (
    ".agents/hooks.json",
    ".claude/settings.json",
    ".codex/hooks.json",
    "work/build/carik-source/.agents/hooks.json",
    "work/build/carik-source/.claude/settings.json",
    "work/build/carik-source/.codex/hooks.json",
)

SLASH_INTERFACES = {
    "sys:harness:interface:claude-code-cli",
    "sys:harness:interface:claude-desktop-code-tab",
}
DOLLAR_INTERFACES = {
    "sys:harness:interface:codex-cli",
    "sys:harness:interface:codex-desktop",
}


def _load_sync_skills_module(root: Path):
    spec = importlib.util.spec_from_file_location("carik_sync_skills", root / "scripts/sync-skills.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _eight_grams(text: str) -> set[tuple[str, ...]]:
    words = re.findall(r"[^\W_]+", text.casefold())
    return set(zip(*(words[i:] for i in range(8))))


def _sha256_lf(raw: bytes) -> str:
    return hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest()


def _copy_clean_factory(src: Path, dst: Path) -> None:
    dst.mkdir(parents=True, exist_ok=True)
    for item in src.iterdir():
        name = item.name
        if name in {".git", "work", "notes", "docs", "handoff", "raw-kb", ".lane-a-sandbox"}:
            continue
        if name in {"__pycache__", ".DS_Store"} or name.endswith(".pyc"):
            continue
        target = dst / name
        if item.is_dir():
            if name == ".agents":
                shutil.copytree(
                    item,
                    target,
                    ignore=shutil.ignore_patterns("sessions", "previews", "index", "__pycache__", "*.pyc", ".DS_Store"),
                )
            elif name == ".claude":
                shutil.copytree(
                    item,
                    target,
                    ignore=shutil.ignore_patterns("skills", "__pycache__", "*.pyc", ".DS_Store"),
                )
            else:
                shutil.copytree(
                    item,
                    target,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"),
                )
        else:
            shutil.copy2(item, target)

    (dst / "work/build").mkdir(parents=True, exist_ok=True)
    shutil.copy2(src / "work/build/carik-manifest.json", dst / "work/build/carik-manifest.json")
    shutil.copytree(
        src / "work/build/carik-source",
        dst / "work/build/carik-source",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"),
    )


def _bump_patch(version: str) -> str:
    major, minor, patch = (int(part) for part in version.split("."))
    return f"{major}.{minor}.{patch + 1}"


def _extract_section(text: str, heading_prefix: str) -> str:
    match = re.search(
        rf"^{re.escape(heading_prefix)}[^\n]*\n(.*?)(?=^## |\Z)",
        text,
        re.MULTILINE | re.DOTALL,
    )
    return match.group(1) if match else ""


def _find_always_on_restate_goal_violations(root: Path) -> list[str]:
    violations: list[str] = []
    needle = "restate-goal"

    for rel in HOOK_CONFIG_PATHS:
        path = root / rel
        if path.is_file() and needle in path.read_text(encoding="utf-8").casefold():
            violations.append(f"hook-config:{rel}")

    hooks_dir = root / ".agents/hooks"
    if hooks_dir.is_dir():
        for hook_py in sorted(hooks_dir.glob("*.py")):
            if needle in hook_py.read_text(encoding="utf-8").casefold():
                violations.append(f"hook-script:{hook_py.relative_to(root).as_posix()}")

    factory_agents = root / "AGENTS.md"
    if factory_agents.is_file():
        text = factory_agents.read_text(encoding="utf-8")
        sec1 = _extract_section(text, "## 1. ")
        if needle in sec1.casefold():
            violations.append("agents-mandatory:AGENTS.md:section-1")
        sec2 = _extract_section(text, "## 2. ")
        for para in sec2.split("\n\n"):
            if para.lstrip().startswith("Mandatory behavioral governance") and needle in para.casefold():
                violations.append("agents-mandatory:AGENTS.md:mandatory-governance")

    public_agents = root / "work/build/carik-source/AGENTS.md"
    if public_agents.is_file():
        text = public_agents.read_text(encoding="utf-8")
        for label, prefix in (("section-3", "## 3. "), ("section-4", "## 4. ")):
            if needle in _extract_section(text, prefix).casefold():
                violations.append(f"agents-mandatory:work/build/carik-source/AGENTS.md:{label}")

    app_agents = root / "profiles/app-build/templates/AGENTS.md"
    if app_agents.is_file():
        text = app_agents.read_text(encoding="utf-8")
        sec4 = _extract_section(text, "## 4. ")
        sec4_mandatory = sec4.split("**Two tracks.**", 1)[0]
        if needle in sec4_mandatory.casefold():
            violations.append("agents-mandatory:profiles/app-build/templates/AGENTS.md:section-4-mandatory")
        sec7 = _extract_section(text, "## 7. ")
        for line in sec7.splitlines():
            if "Bootstrap reading order" in line and needle in line.casefold():
                violations.append("agents-mandatory:profiles/app-build/templates/AGENTS.md:bootstrap-reading-order")

    return violations


class TestDebt0023RestateGoalAcceptance(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="debt0023-layer-a-")
        self.tmp = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _build_clean_source(self, name: str = "factory") -> Path:
        dest = self.tmp / name
        _copy_clean_factory(ROOT, dest)
        return dest

    def _assemble_public(self, factory_copy: Path) -> tuple[Path, Path, Path]:
        subprocess.run(
            [sys.executable, "-B", "scripts/assemble_carik.py"],
            cwd=factory_copy,
            check=True,
            capture_output=True,
            text=True,
        )
        plugin_rel = "work/build/carik-claude-plugin.zip"
        subprocess.run(
            [
                sys.executable,
                "-B",
                "scripts/sync-skills.py",
                "--build-claude-plugin",
                plugin_rel,
                "--skill-set",
                "public",
            ],
            cwd=factory_copy,
            check=True,
            capture_output=True,
            text=True,
        )
        return (
            factory_copy / "work/build/carik",
            factory_copy / "work/build/carik-vault-release.zip",
            factory_copy / plugin_rel,
        )

    def _spawn_100_baseline_app_build(self, clean_source: Path, target: Path) -> bool:
        has_36aa684 = (
            (ROOT / ".git").exists()
            and shutil.which("git") is not None
            and subprocess.run(
                ["git", "cat-file", "-e", "36aa684^{commit}"],
                cwd=ROOT,
                capture_output=True,
            ).returncode
            == 0
        )
        base_src = self.tmp / f"base-100-{target.name}"
        if has_36aa684:
            archive = subprocess.check_output(["git", "archive", "--format=zip", "36aa684"], cwd=ROOT)
            with zipfile.ZipFile(io.BytesIO(archive)) as zf:
                zf.extractall(base_src)
        else:
            _copy_clean_factory(clean_source, base_src)
            sm_path = base_src / ".agents/skills/manifest.json"
            sm = json.loads(sm_path.read_text(encoding="utf-8"))
            sm["harness_owned"]["restate-goal"]["profiles"] = ["carik"]
            sm_path.write_text(json.dumps(sm, indent=2) + "\n", encoding="utf-8")

            cat_path = base_src / ".agents/ontology/system/skills/catalog.yaml"
            cat_text = cat_path.read_text(encoding="utf-8")
            cat_text = cat_text.replace(
                "  - id: sys:skills:skill:restate-goal\n"
                "    kind: skill\n"
                "    name: restate-goal\n"
                "    category: knowledge-work\n"
                "    profiles:\n"
                "      - factory\n"
                "      - app-build\n"
                "      - public\n",
                "  - id: sys:skills:skill:restate-goal\n"
                "    kind: skill\n"
                "    name: restate-goal\n"
                "    category: knowledge-work\n"
                "    profiles:\n"
                "      - factory\n"
                "      - public\n",
                1,
            )
            cat_path.write_text(cat_text, encoding="utf-8")

            cm_path = base_src / "work/build/carik-manifest.json"
            cm = json.loads(cm_path.read_text(encoding="utf-8"))
            cm["release_version"] = "1.0.0"
            cm_path.write_text(json.dumps(cm, indent=2) + "\n", encoding="utf-8")

        subprocess.run(
            [
                sys.executable,
                "-B",
                str(base_src / "scripts/spawn_vault.py"),
                "--target",
                str(target),
                "--source",
                str(base_src),
                "--allow-external",
            ],
            cwd=base_src,
            check=True,
            capture_output=True,
            text=True,
        )
        return has_36aa684

    def test_public_zip_and_cowork_plugin_sterility_and_oq1_verbatim(self) -> None:
        sync_skills = _load_sync_skills_module(ROOT)
        skill_text = (ROOT / RESTATE_SKILL_MD).read_text(encoding="utf-8")
        description = sync_skills.skill_description(skill_text)
        self.assertEqual(len(description), 166)
        self.assertLessEqual(len(description), sync_skills.DESCRIPTION_BUDGET)
        self.assertIsNone(re.search(r"<[^>]+>", description))
        self.assertIn("This comprehension check grants no authority to begin the underlying task.", skill_text)

        factory_copy = self._build_clean_source("public-factory")
        _, public_zip, plugin_zip = self._assemble_public(factory_copy)

        for label, archive, restate_member, restate_prefix in (
            ("public-zip", public_zip, f"carik-vault/{RESTATE_SKILL_MD}", "carik-vault/.agents/skills/restate-goal/"),
            ("cowork-plugin", plugin_zip, "skills/restate-goal/SKILL.md", "skills/restate-goal/"),
        ):
            with self.subTest(archive=label), zipfile.ZipFile(archive, "r") as zf:
                self.assertIsNone(zf.testzip(), f"{label}: ZIP CRC check failed")
                names = zf.namelist()
                self.assertIn(restate_member, names)
                restate_members = [n for n in names if n.startswith(restate_prefix) and not n.endswith("/")]
                self.assertEqual(restate_members, [restate_member])
                self.assertEqual(zf.read(restate_member), (ROOT / RESTATE_SKILL_MD).read_bytes())

                if label == "cowork-plugin":
                    plugin_meta = json.loads(zf.read(".claude-plugin/plugin.json").decode("utf-8"))
                    self.assertEqual(plugin_meta["name"], "carik-vault")

                for entry in zf.infolist():
                    folded_name = entry.filename.casefold()
                    for token in FORBIDDEN_TOKENS:
                        self.assertNotIn(token.casefold(), folded_name, f"{label} leaked forbidden path token {token!r} in {entry.filename}")
                    if entry.is_dir():
                        continue
                    raw = zf.read(entry.filename)
                    sterility_name = (
                        f".agents/{entry.filename}"
                        if label == "cowork-plugin" and entry.filename.startswith("skills/")
                        else entry.filename
                    )
                    content = sterility_content(sterility_name, raw)
                    for token in FORBIDDEN_HOST_TOOL_BYTES[:11]:
                        self.assertNotIn(token, content, f"{label} leaked 11-token sterility byte {token!r} in {entry.filename}")
                    for token in FORBIDDEN_HOST_TOOL_BYTES:
                        self.assertNotIn(token, content, f"{label} leaked host-tool byte {token!r} in {entry.filename}")

    def test_app_build_spawn_coexistence_clean_room_and_upgrade(self) -> None:
        clean_source = self._build_clean_source("app-build-factory")
        spawned = self.tmp / "app-build-spawn"
        ok, msg = spawn_vault.spawn_vault(
            target_dir=spawned,
            project_name="Debt23AppBuild",
            vault_source=clean_source,
            today="2026-12-29",
        )
        self.assertTrue(ok, msg)

        child_skills = {p.parent.name for p in (spawned / ".agents/skills").glob("*/SKILL.md")}
        self.assertEqual(len(child_skills), 110)
        self.assertIn("restate-goal", child_skills)
        self.assertIn("in-your-own-words", child_skills)

        child_manifest = json.loads((spawned / ".agents/skills/manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(set(child_manifest["harness_owned"].keys()), child_skills)

        interrogate_lines = (ROOT / VENDOR_INTERROGATE).read_text(encoding="utf-8").splitlines()
        self.assertIn("**in-your-own-words**", interrogate_lines[19])

        self.assertTrue(_eight_grams("a b c d e f g h") & _eight_grams("A, b c d e f g h!"))
        restate_text = (ROOT / RESTATE_SKILL_MD).read_text(encoding="utf-8")
        vendor_text = (ROOT / VENDOR_IN_YOUR_OWN_WORDS).read_text(encoding="utf-8")
        self.assertFalse(_eight_grams(restate_text) & _eight_grams(vendor_text))

        candidate_src = self._build_clean_source("candidate-upgrade-src")
        cm_path = candidate_src / "work/build/carik-manifest.json"
        cm = json.loads(cm_path.read_text(encoding="utf-8"))
        cm["release_version"] = _bump_patch(cm["release_version"])
        cm_path.write_text(json.dumps(cm, indent=2) + "\n", encoding="utf-8")
        updater = candidate_src / ".agents/skills/update-carik/scripts/update_carik.py"

        child_100 = self.tmp / "app-build-100-upgrade"
        has_36aa684 = self._spawn_100_baseline_app_build(clean_source, child_100)
        pre_skills = {p.parent.name for p in (child_100 / ".agents/skills").glob("*/SKILL.md")}
        self.assertEqual(len(pre_skills), 107 if has_36aa684 else 109)
        self.assertNotIn("restate-goal", pre_skills)
        iyow_before = (child_100 / ".agents/skills/in-your-own-words/SKILL.md").read_bytes()

        preview = json.loads(
            subprocess.check_output(
                [sys.executable, "-B", str(updater), "--target", str(child_100), "--source", str(candidate_src)],
                cwd=candidate_src,
                text=True,
            )
        )
        self.assertEqual(preview["status"], "dry-run", preview)
        self.assertEqual(preview["compatibility_status"], "upgrade", preview)
        applied = json.loads(
            subprocess.check_output(
                [
                    sys.executable,
                    "-B",
                    str(updater),
                    "--target",
                    str(child_100),
                    "--source",
                    str(candidate_src),
                    "--apply",
                    "--plan-digest",
                    preview["plan_digest"],
                ],
                cwd=candidate_src,
                text=True,
            )
        )
        self.assertEqual(applied["status"], "applied", applied)
        post_skills = {p.parent.name for p in (child_100 / ".agents/skills").glob("*/SKILL.md")}
        self.assertEqual(len(post_skills), 110)
        self.assertIn("restate-goal", post_skills)
        self.assertFalse(any("restate-goal" in item for item in applied.get("retired_to_backup", [])))
        self.assertEqual((child_100 / ".agents/skills/in-your-own-words/SKILL.md").read_bytes(), iyow_before)

        child_prot = self.tmp / "app-build-100-protected"
        self._spawn_100_baseline_app_build(clean_source, child_prot)
        custom_restate = b"---\nname: restate-goal\ndescription: owner custom restate-goal\n---\n\nOwner override.\n"
        (child_prot / ".agents/skills/restate-goal").mkdir(parents=True, exist_ok=True)
        (child_prot / RESTATE_SKILL_MD).write_bytes(custom_restate)
        (child_prot / ".agents/update-protect.txt").write_text(".agents/skills/restate-goal/\n", encoding="utf-8")

        p_prev = json.loads(
            subprocess.check_output(
                [sys.executable, "-B", str(updater), "--target", str(child_prot), "--source", str(candidate_src)],
                cwd=candidate_src,
                text=True,
            )
        )
        p_app = json.loads(
            subprocess.check_output(
                [
                    sys.executable,
                    "-B",
                    str(updater),
                    "--target",
                    str(child_prot),
                    "--source",
                    str(candidate_src),
                    "--apply",
                    "--plan-digest",
                    p_prev["plan_digest"],
                ],
                cwd=candidate_src,
                text=True,
            )
        )
        self.assertEqual(p_app["status"], "applied", p_app)
        self.assertEqual((child_prot / RESTATE_SKILL_MD).read_bytes(), custom_restate)

    def test_claude_projection_automated_and_manual_unverified_paths(self) -> None:
        factory_copy = self._build_clean_source("projection-factory")
        public_vault, _, _ = self._assemble_public(factory_copy)
        app_vault = self.tmp / "projection-app-build"
        ok, msg = spawn_vault.spawn_vault(
            target_dir=app_vault,
            project_name="ProjectionAppBuild",
            vault_source=factory_copy,
            today="2026-12-29",
        )
        self.assertTrue(ok, msg)

        for profile_name, vault in (("public", public_vault), ("app-build", app_vault)):
            with self.subTest(profile=profile_name):
                sync_script = vault / "scripts/sync-skills.py"
                apply_res = subprocess.run(
                    [sys.executable, "-B", str(sync_script), "--wire-project", "--apply"],
                    cwd=vault,
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(apply_res.returncode, 0, apply_res.stdout + apply_res.stderr)

                check_res = subprocess.run(
                    [sys.executable, "-B", str(sync_script), "--wire-project", "--check-only"],
                    cwd=vault,
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(check_res.returncode, 0, check_res.stdout + check_res.stderr)

                proj_dir = vault / ".claude/skills"
                self.assertEqual([], [p for p in proj_dir.rglob("*") if p.is_symlink()])
                proj_skill = proj_dir / "restate-goal/SKILL.md"
                self.assertTrue(proj_skill.is_file(), f"{profile_name}: missing projected {proj_skill}")
                self.assertFalse(proj_skill.is_symlink())

                ledger = json.loads((proj_dir / ".carik-projection.json").read_text(encoding="utf-8"))
                self.assertEqual(ledger["digest_mode"], "lf-normalized-sha256")
                expected_sha = _sha256_lf((vault / RESTATE_SKILL_MD).read_bytes())
                self.assertEqual(ledger["skills"]["restate-goal"]["SKILL.md"], expected_sha)

                shutil.rmtree(proj_dir)
                proj_dir.mkdir(parents=True, exist_ok=True)
                canonical_names = sorted(p.parent.name for p in (vault / ".agents/skills").glob("*/SKILL.md"))
                for name in canonical_names:
                    shutil.copytree(
                        vault / ".agents/skills" / name,
                        proj_dir / name,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "test_*.py", ".DS_Store"),
                    )
                manual_ledger = {
                    "schema_version": 1,
                    "source_root": ".agents/skills",
                    "digest_mode": "unverified-manual",
                    "built_date": None,
                    "excluded_skills": [],
                    "skills": canonical_names,
                }
                (proj_dir / ".carik-projection.json").write_text(
                    json.dumps(manual_ledger, indent=2) + "\n",
                    encoding="utf-8",
                )

                manual_check = subprocess.run(
                    [sys.executable, "-B", str(sync_script), "--wire-project", "--check-only"],
                    cwd=vault,
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(manual_check.returncode, 0, manual_check.stdout + manual_check.stderr)
                self.assertIn("WARN: the manifest lacks stored digests", manual_check.stdout)

    def test_ontology_34_pair_invocation_matrix_and_zero_class_c(self) -> None:
        interfaces_doc = ontology_check.parse_ontology_yaml(
            (ROOT / ".agents/ontology/system/harness/interfaces.yaml").read_text(encoding="utf-8")
        )
        expected_interfaces = sorted(
            e["id"] for e in interfaces_doc["entities"] if e.get("kind") == "interface"
        )
        self.assertEqual(len(expected_interfaces), 17)

        records = ontology_check.load_ontology_records(ROOT)
        matrix = ontology_check.query_manifest_invocation_matrix(ROOT, records, skill_name="restate-goal")

        self.assertEqual(matrix["manifest_anchors"]["skills_manifest"]["status"], "resolved")
        self.assertEqual(matrix["manifest_anchors"]["carik_manifest"]["status"], "resolved")
        self.assertEqual(
            matrix["profile_membership"],
            {"public": True, "app-build": True, "factory": True},
        )
        self.assertFalse(matrix["always_on_activation"])
        self.assertEqual(matrix["invocation_mode"], "on-request")
        self.assertEqual(matrix["sys_catalog_review_label"], "proposed/unreviewed")
        self.assertEqual(sorted(matrix["interfaces"].keys()), expected_interfaces)

        checked_pairs = 0
        for iface_id in expected_interfaces:
            entry = matrix["interfaces"][iface_id]
            self.assertEqual(entry["discovery_verified"], "unknown", iface_id)
            if iface_id in SLASH_INTERFACES:
                expected_paths = ["/restate-goal", MANUAL_READ_PATH]
            elif iface_id in DOLLAR_INTERFACES:
                expected_paths = ["$restate-goal", MANUAL_READ_PATH]
            else:
                expected_paths = [MANUAL_READ_PATH]
            for profile in ("public", "app-build"):
                cell = entry["profiles"][profile]
                self.assertTrue(cell["shipped"], (profile, iface_id))
                self.assertFalse(cell["always_on"], (profile, iface_id))
                self.assertEqual(cell["invocation_mode"], "on-request", (profile, iface_id))
                self.assertEqual(cell["on_request_paths"], expected_paths, (profile, iface_id))
                checked_pairs += 1
        self.assertEqual(checked_pairs, 34)

        factory_copy = self._build_clean_source("ontology-factory")
        public_vault, _, _ = self._assemble_public(factory_copy)
        app_vault = self.tmp / "ontology-app-build"
        ok, msg = spawn_vault.spawn_vault(
            target_dir=app_vault,
            project_name="OntologyAppBuild",
            vault_source=factory_copy,
            today="2026-12-29",
        )
        self.assertTrue(ok, msg)

        for label, vault_path, mode in (
            ("factory", ROOT, "factory"),
            ("public", public_vault, "child"),
            ("app-build", app_vault, "child"),
        ):
            with self.subTest(vault=label):
                findings = ontology_check.check_ontology(vault_path, mode=mode)
                class_c = [f for f in findings if f.severity == "C"]
                self.assertEqual(class_c, [], findings)

        self.assertNotIn("sqlite3", sys.modules)

    def test_negative_no_always_on_static_guards_and_seeded_control(self) -> None:
        self.assertEqual(_find_always_on_restate_goal_violations(ROOT), [])

        seeded = self.tmp / "seeded-negative-control"
        for rel in (
            *HOOK_CONFIG_PATHS,
            "AGENTS.md",
            "work/build/carik-source/AGENTS.md",
            "profiles/app-build/templates/AGENTS.md",
        ):
            dst = seeded / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / rel, dst)
        (seeded / ".agents/hooks").mkdir(parents=True, exist_ok=True)
        shutil.copy2(
            ROOT / ".agents/hooks/governance-reminder.py",
            seeded / ".agents/hooks/governance-reminder.py",
        )

        self.assertEqual(_find_always_on_restate_goal_violations(seeded), [])

        claude_cfg = seeded / ".claude/settings.json"
        claude_cfg.write_text(
            claude_cfg.read_text(encoding="utf-8") + "\n// restate-goal\n",
            encoding="utf-8",
        )
        hook_py = seeded / ".agents/hooks/governance-reminder.py"
        hook_py.write_text(
            hook_py.read_text(encoding="utf-8") + "\n# restate-goal\n",
            encoding="utf-8",
        )
        agents_md = seeded / "AGENTS.md"
        agents_md.write_text(
            agents_md.read_text(encoding="utf-8").replace(
                "Mandatory behavioral governance applies across all interactions: `anti-sycophancy`",
                "Mandatory behavioral governance applies across all interactions: `restate-goal`, `anti-sycophancy`",
                1,
            ),
            encoding="utf-8",
        )

        violations = _find_always_on_restate_goal_violations(seeded)
        self.assertIn("hook-config:.claude/settings.json", violations)
        self.assertIn("hook-script:.agents/hooks/governance-reminder.py", violations)
        self.assertIn("agents-mandatory:AGENTS.md:mandatory-governance", violations)

    def test_restate_goal_100_percent_python_free(self) -> None:
        skill_dir = ROOT / ".agents/skills/restate-goal"
        files = sorted(
            p.relative_to(skill_dir).as_posix()
            for p in skill_dir.rglob("*")
            if p.is_file() and p.name != ".DS_Store"
        )
        self.assertEqual(files, ["SKILL.md"])

        links_doc = ontology_check.parse_ontology_yaml(
            (ROOT / ".agents/ontology/system/skills/links.yaml").read_text(encoding="utf-8")
        )
        forbidden_caps = {
            "sys:harness:capability:python3-runtime",
            "sys:harness:capability:local-shell-exec",
        }
        restate_requires = [
            link
            for link in links_doc.get("links", [])
            if link.get("from") == "sys:skills:skill:restate-goal"
            and link.get("relation") == "requires"
            and link.get("to") in forbidden_caps
        ]
        self.assertEqual(restate_requires, [])


if __name__ == "__main__":
    unittest.main()
