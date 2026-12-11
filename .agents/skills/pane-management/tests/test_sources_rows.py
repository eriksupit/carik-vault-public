import hashlib
import pathlib
import re
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[4]
SOURCES_MD = REPO_ROOT / "raw-kb" / "SOURCES.md"

REQUIRED_FIELDS = (
    "source_id",
    "local_path",
    "provenance_class",
    "provided_or_discovered_by",
    "ingest_method",
    "original_creator_or_publisher",
    "original_url_or_attachment_record",
    "date_added",
    "file_format",
    "rights_status",
    "rights_or_access_note",
    "derived_files",
    "sha256",
    "registration_status",
)

EXPECTED_IDS = (
    "SRC-2026-12-11-01",
    "SRC-2026-12-11-02",
    "SRC-2026-12-11-03",
    "SRC-2026-12-11-04",
    "SRC-2026-12-11-05",
)


def parse_source_blocks(text: str) -> dict[str, dict[str, str]]:
    blocks: dict[str, dict[str, str]] = {}
    for match in re.finditer(r"```yaml\n(.*?)```", text, re.S):
        entry: dict[str, str] = {}
        for line in match.group(1).splitlines():
            if ":" not in line:
                continue
            key, value = line.split(":", 1)
            entry[key.strip()] = value.strip()
        source_id = entry.get("source_id")
        if source_id:
            blocks[source_id] = entry
    return blocks


@unittest.skipUnless(
    SOURCES_MD.is_file(), "private raw-kb/SOURCES.md not present in this checkout"
)
class TestSessionSkillsSourcesRows(unittest.TestCase):
    def test_five_precedent_rows_have_14_fields_and_matching_sha256(self) -> None:
        text = SOURCES_MD.read_text(encoding="utf-8")
        blocks = parse_source_blocks(text)

        for source_id in EXPECTED_IDS:
            with self.subTest(source_id=source_id):
                self.assertIn(source_id, blocks)
                entry = blocks[source_id]
                for field in REQUIRED_FIELDS:
                    self.assertIn(field, entry, f"Missing field {field} in {source_id}")
                    self.assertTrue(entry[field], f"Empty field {field} in {source_id}")

                self.assertEqual(entry["registration_status"], "registered")
                local_path = REPO_ROOT / entry["local_path"]
                self.assertTrue(
                    local_path.is_file(),
                    f"Missing local excerpt file: {entry['local_path']}",
                )
                self.assertTrue(
                    entry["local_path"].startswith("raw-kb/agent-acquired/"),
                    f"Unexpected local_path prefix: {entry['local_path']}",
                )
                digest = hashlib.sha256(local_path.read_bytes()).hexdigest()
                self.assertEqual(
                    entry["sha256"],
                    digest,
                    f"SHA-256 mismatch for {source_id}",
                )


if __name__ == "__main__":
    unittest.main()
