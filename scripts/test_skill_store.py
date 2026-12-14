#!/usr/bin/env python3
"""Executable contract for SKILL.md frontmatter parsing in skill_store."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from skill_store import (  # noqa: E402
    SkillValidationError,
    classify_merged,
    parse_skill_metadata,
    scan_store,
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


if __name__ == "__main__":
    unittest.main()
