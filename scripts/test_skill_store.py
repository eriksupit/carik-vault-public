#!/usr/bin/env python3
"""Executable contract for SKILL.md frontmatter parsing in skill_store."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from skill_store import (  # noqa: E402
    SkillValidationError,
    classify_merged,
    load_manifest,
    parse_skill_metadata,
    scan_store,
    validate_skill_categories,
)


class ParseSkillMetadataTest(unittest.TestCase):
    def parse(self, frontmatter: str):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "demo" / "SKILL.md"
            path.parent.mkdir()
            path.write_text(f"---\nname: demo\n{frontmatter}---\n\n# Demo\n", encoding="utf-8")
            return parse_skill_metadata(path)

    def test_multi_line_plain_description_is_folded(self):
        meta = self.parse(
            "description:\n"
            "  React composition patterns that scale. Use\n"
            "  when refactoring components.\n"
            "license: MIT\n"
        )
        self.assertEqual(meta.description, "React composition patterns that scale. Use when refactoring components.")

    def test_plain_description_continues_on_indented_lines(self):
        meta = self.parse("description: First line\n  second line\nlicense: MIT\n")
        self.assertEqual(meta.description, "First line second line")

    def test_blank_line_inside_plain_description_becomes_newline(self):
        meta = self.parse("description:\n  First paragraph\n\n  second paragraph\n")
        self.assertEqual(meta.description, "First paragraph\nsecond paragraph")

    def test_single_line_and_block_descriptions_are_unchanged(self):
        self.assertEqual(self.parse("description: One line.\n").description, "One line.")
        self.assertEqual(self.parse("description: >-\n  Folded\n  block.\n").description, "Folded block.")

    def test_empty_description_is_rejected(self):
        with self.assertRaisesRegex(SkillValidationError, "description is empty"):
            self.parse("description:\nlicense: MIT\n")

    def test_unquoted_mapping_sequence_in_continuation_is_rejected(self):
        with self.assertRaisesRegex(SkillValidationError, "unquoted ': ' sequence"):
            self.parse("description:\n  Use when: anything\n")


class ClassifyMergedRetiredSkillTest(unittest.TestCase):
    def _write_skill(self, root: Path, name: str) -> Path:
        skill_dir = root / name
        skill_dir.mkdir(parents=True, exist_ok=True)
        (skill_dir / "SKILL.md").write_text(
            f"---\nname: {name}\ndescription: Test skill {name}.\n---\n\n# {name}\n",
            encoding="utf-8",
        )
        return skill_dir

    def test_retired_skill_in_user_store_emits_info_not_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            project_root = tmp_path / "project" / ".agents" / "skills"
            user_root = tmp_path / "home" / ".agents" / "skills"
            self._write_skill(project_root, "id-prose")
            retired_user_dir = self._write_skill(user_root, "anti-translationese")
            manifest = {
                "harness_owned": {"id-prose": {"publish_user": False}},
                "retired": ["anti-translationese"],
            }
            project_records = scan_store(project_root, "harness", manifest)
            user_records = scan_store(user_root, "user", manifest)
            diagnostics = classify_merged(project_records, user_records, manifest)
            errors = [d for d in diagnostics if d.level == "error"]
            self.assertEqual(errors, [])
            infos = [d for d in diagnostics if d.level == "info" and d.code == "retired-global-skill"]
            self.assertEqual(len(infos), 1)
            self.assertEqual(infos[0].path, retired_user_dir)

    def test_retired_skill_in_project_store_still_emits_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            project_root = tmp_path / "project" / ".agents" / "skills"
            user_root = tmp_path / "home" / ".agents" / "skills"
            user_root.mkdir(parents=True, exist_ok=True)
            retired_project_dir = self._write_skill(project_root, "anti-translationese")
            manifest = {
                "harness_owned": {"id-prose": {"publish_user": False}},
                "retired": ["anti-translationese"],
            }
            project_records = scan_store(project_root, "harness", manifest)
            user_records = scan_store(user_root, "user", manifest)
            diagnostics = classify_merged(project_records, user_records, manifest)
            errors = [d for d in diagnostics if d.level == "error" and d.code == "retired-active-skill"]
            self.assertEqual(len(errors), 1)
            self.assertEqual(errors[0].path, retired_project_dir)


class SkillCategoryClassificationTest(unittest.TestCase):
    def _make_vault(self, root: Path, *, harness: bool = True, seed_participant: bool = True) -> Path:
        (root / ".agents" / "skills").mkdir(parents=True, exist_ok=True)
        if harness:
            (root / "profiles" / "app-build").mkdir(parents=True, exist_ok=True)
            (root / "profiles" / "app-build" / "profile.json").write_text("{}\n", encoding="utf-8")
            (root / "scripts").mkdir(parents=True, exist_ok=True)
            (root / "scripts" / "spawn_vault.py").write_text("# stub\n", encoding="utf-8")
            if seed_participant:
                (root / "work/build/carik-source/.agents/skills").mkdir(parents=True, exist_ok=True)
                (root / "work/build/carik-manifest.json").write_text(json.dumps({"skills": ["brave"]}), encoding="utf-8")
                (root / "work/build/carik-source/.agents/skills/manifest.json").write_text(
                    json.dumps({"schema_version": 1, "harness_owned": {"brave": {"category": "behavior"}}}),
                    encoding="utf-8",
                )
        return root

    def _add_skill(self, root: Path, name: str) -> None:
        d = root / ".agents" / "skills" / name
        d.mkdir(parents=True, exist_ok=True)
        (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: Skill {name}.\n---\n\n# {name}\n", encoding="utf-8")

    def _write_agents(self, root: Path, names: list[str]) -> None:
        bullets = ", ".join(f"`{n}`" for n in names)
        (root / "AGENTS.md").write_text(
            f"# Test Agents\n\n## 3. Active Skill Roster\n\n- **All:** {bullets}.\n",
            encoding="utf-8",
        )

    def test_valid_harness_classification_and_secondary_categories(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self._make_vault(Path(tmp), harness=True)
            for name in ("brave", "remember", "debt"):
                self._add_skill(root, name)
            self._write_agents(root, ["brave", "remember", "debt"])
            manifest = {
                "schema_version": 1,
                "global_only": [],
                "retired": ["old-skill"],
                "harness_owned": {
                    "brave": {"category": "behavior", "publish_user": False},
                    "remember": {"category": "knowledge-work", "secondary_categories": ["behavior"], "publish_user": False},
                    "debt": {"category": "software-engineering", "publish_user": False},
                },
            }
            (root / ".agents/skills/manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            project = scan_store(root / ".agents/skills", "harness", manifest)
            diags = validate_skill_categories(root, manifest, project)
            self.assertEqual([d for d in diags if d.level == "error"], [])

    def test_missing_invalid_category_and_invalid_secondaries_fail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self._make_vault(Path(tmp), harness=True)
            for name in ("a", "b", "c", "d"):
                self._add_skill(root, name)
            self._write_agents(root, ["a", "b", "c", "d"])
            manifest = {
                "schema_version": 1,
                "harness_owned": {
                    "a": {"publish_user": False},  # missing category
                    "b": {"category": "misc", "publish_user": False},  # invalid category
                    "c": {"category": "behavior", "secondary_categories": ["behavior"], "publish_user": False},  # self-overlap
                    "d": {"category": "knowledge-work", "secondary_categories": ["behavior", "behavior", "bogus"], "publish_user": False},
                },
            }
            (root / ".agents/skills/manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            project = scan_store(root / ".agents/skills", "harness", manifest)
            codes = [d.code for d in validate_skill_categories(root, manifest, project) if d.level == "error"]
            self.assertIn("missing-skill-category", codes)
            self.assertIn("invalid-skill-category", codes)
            self.assertIn("invalid-secondary-category", codes)

    def test_equal_count_swap_and_duplicate_keys_and_retired_in_owned_fail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self._make_vault(Path(tmp), harness=True)
            # Duplicate JSON key in manifest.json rejected by load_manifest
            dup_path = root / ".agents/skills/manifest.json"
            dup_path.write_text('{"schema_version": 1, "harness_owned": {"a": {}, "a": {}}}\n', encoding="utf-8")
            with self.assertRaisesRegex(SkillValidationError, "duplicate JSON key"):
                load_manifest(dup_path)

            # Equal-count swap: AGENTS.md lists ("brave", "ghost") while manifest/disk have ("brave", "remember")
            for name in ("brave", "remember"):
                self._add_skill(root, name)
            self._write_agents(root, ["brave", "ghost"])
            manifest = {
                "schema_version": 1,
                "retired": ["remember"],  # retired skill illegally listed in harness_owned
                "harness_owned": {
                    "brave": {"category": "behavior", "publish_user": False},
                    "remember": {"category": "knowledge-work", "publish_user": False},
                },
            }
            dup_path.write_text(json.dumps(manifest), encoding="utf-8")
            project = scan_store(root / ".agents/skills", "harness", manifest)
            codes = [d.code for d in validate_skill_categories(root, manifest, project) if d.level == "error"]
            self.assertIn("skill-roster-coverage-mismatch", codes)
            self.assertIn("retired-in-harness-owned", codes)

    def test_older_generated_vault_without_categories_and_mixed_entries_remain_backward_compatible(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self._make_vault(Path(tmp), harness=False)
            self._add_skill(root, "brave")
            self._add_skill(root, "custom-legacy")
            manifest = {
                "schema_version": 1,
                "harness_owned": {
                    "brave": {"category": "behavior", "publish_user": False},
                    "custom-legacy": {"publish_user": False},
                },
            }
            (root / ".agents/skills/manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            project = scan_store(root / ".agents/skills", "harness", manifest)
            diags = validate_skill_categories(root, manifest, project)
            self.assertEqual([d for d in diags if d.level == "error"], [])

    def test_participant_missing_categories_invalid_secondaries_and_empty_agents_roster_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self._make_vault(Path(tmp), harness=True)
            for name in ("brave", "debt"):
                self._add_skill(root, name)
            # Empty AGENTS.md §3 must fail closed
            (root / "AGENTS.md").write_text("# Agents\n\n## 3. Active Skill Roster\n\n", encoding="utf-8")
            factory_manifest = {
                "schema_version": 1,
                "harness_owned": {
                    "brave": {"category": "behavior", "publish_user": False},
                    "debt": {"category": "software-engineering", "publish_user": False},
                },
            }
            (root / ".agents/skills/manifest.json").write_text(json.dumps(factory_manifest), encoding="utf-8")
            (root / "work/build/carik-source/.agents/skills").mkdir(parents=True, exist_ok=True)
            (root / "work/build/carik-manifest.json").write_text(json.dumps({"skills": ["brave"]}), encoding="utf-8")
            # Removing ALL participant categories must fail closed!
            (root / "work/build/carik-source/.agents/skills/manifest.json").write_text(
                json.dumps({"schema_version": 1, "harness_owned": {"brave": {"publish_user": False}}}),
                encoding="utf-8",
            )
            project = scan_store(root / ".agents/skills", "harness", factory_manifest)
            codes = [d.code for d in validate_skill_categories(root, factory_manifest, project) if d.level == "error"]
            self.assertIn("skill-roster-coverage-mismatch", codes)
            self.assertIn("missing-skill-category", codes)

            # Invalid participant secondary_categories must also fail closed
            (root / "work/build/carik-source/.agents/skills/manifest.json").write_text(
                json.dumps({
                    "schema_version": 1,
                    "harness_owned": {"brave": {"category": "behavior", "secondary_categories": ["behavior"]}},
                }),
                encoding="utf-8",
            )
            codes2 = [d.code for d in validate_skill_categories(root, factory_manifest, project) if d.level == "error"]
            self.assertIn("invalid-secondary-category", codes2)

    def test_participant_subset_parity_and_category_mismatch_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self._make_vault(Path(tmp), harness=True)
            for name in ("brave", "debt"):
                self._add_skill(root, name)
            self._write_agents(root, ["brave", "debt"])
            factory_manifest = {
                "schema_version": 1,
                "harness_owned": {
                    "brave": {"category": "behavior", "publish_user": False},
                    "debt": {"category": "software-engineering", "publish_user": False},
                },
            }
            (root / ".agents/skills/manifest.json").write_text(json.dumps(factory_manifest), encoding="utf-8")
            (root / "work/build/carik-source/.agents/skills").mkdir(parents=True, exist_ok=True)
            (root / "work/build/carik-manifest.json").write_text(json.dumps({"skills": ["brave"]}), encoding="utf-8")
            # Mismatched category in participant manifest must fail
            (root / "work/build/carik-source/.agents/skills/manifest.json").write_text(
                json.dumps({"schema_version": 1, "harness_owned": {"brave": {"category": "knowledge-work"}}}),
                encoding="utf-8",
            )
            project = scan_store(root / ".agents/skills", "harness", factory_manifest)
            codes = [d.code for d in validate_skill_categories(root, factory_manifest, project) if d.level == "error"]
            self.assertIn("participant-category-mismatch", codes)

    def test_med6_missing_canonical_files_and_null_participant_entry_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = self._make_vault(Path(tmp), harness=True, seed_participant=False)
            self._add_skill(root, "brave")
            manifest = {"schema_version": 1, "harness_owned": {"brave": {"category": "behavior", "publish_user": False}}}
            (root / ".agents/skills/manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            project = scan_store(root / ".agents/skills", "harness", manifest)
            # Missing AGENTS.md, carik-source manifest, and carik-manifest.json must all fail closed
            diags = [d for d in validate_skill_categories(root, manifest, project) if d.level == "error"]
            missing_paths = {d.path.name for d in diags if d.code == "missing-canonical-file"}
            self.assertEqual(missing_paths, {"AGENTS.md", "manifest.json", "carik-manifest.json"})

            # Null participant entry must fail closed with invalid-skill-entry
            self._write_agents(root, ["brave"])
            (root / "work/build/carik-source/.agents/skills").mkdir(parents=True, exist_ok=True)
            (root / "work/build/carik-manifest.json").write_text(json.dumps({"skills": ["brave"]}), encoding="utf-8")
            (root / "work/build/carik-source/.agents/skills/manifest.json").write_text(
                json.dumps({"schema_version": 1, "harness_owned": {"brave": None}}),
                encoding="utf-8",
            )
            codes = [d.code for d in validate_skill_categories(root, manifest, project) if d.level == "error"]
            self.assertIn("invalid-skill-entry", codes)


if __name__ == "__main__":
    unittest.main()
