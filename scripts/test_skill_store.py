#!/usr/bin/env python3
"""Executable contract for SKILL.md frontmatter parsing in skill_store."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from skill_store import SkillValidationError, parse_skill_metadata  # noqa: E402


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


if __name__ == "__main__":
    unittest.main()
