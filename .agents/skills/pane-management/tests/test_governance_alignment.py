from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[4]
AGENT_DOCS = (
    "AGENTS.md",
    "profiles/app-build/templates/AGENTS.md",
    "work/build/carik-source/AGENTS.md",
)
AGENT_TOKENS = ("Session Brief", "Reference Monitor", ".agents/sessions/runs/<run>/<brain>/")
REQUIRED_TOKENS = {
    "CARIK-CHARTER.md": ("write_set", "Reference Monitor", "REC-n"),
    "CREATIVE-LAW.md": ("Python-free", "Herdr CLI", "Session Brief"),
    **dict.fromkeys(AGENT_DOCS, AGENT_TOKENS),
    "WORKFLOW.md": ("Summary-First", "write_envelope", "EPHEMERAL", "git-children.sh"),
    ".agents/skills/CARIK-SKILLS-FORMAT.md": ("EPHEMERAL", "net:none", "sync-skills.py --check"),
    ".agents/SOUL.md": ("Session Brief", "presets", "never overwrites an existing child-vault"),
    ".agents/skills/README.md": ("Upstream-locked", "<vault>-<skill>", "EPHEMERAL", "CANDIDATE", "PROMOTED"),
    ".agents/skills/pane-management/SKILL.md": ("flat 2-way", "realpath", "Reference Monitor", "per-brain"),
}
LEGACY_DESIGN = ROOT / "docs/design/2026-12-05-soul-team-orchestration.md"
LAY_USER_GUIDES = (
    "work/build/carik-source/README.md",
    "work/build/carik-source/docs/02-PANDUAN-HARNESS-POPULER.md",
)
ADVISORY_DOCS = (".agents/SOUL.md", *AGENT_DOCS, ".agents/skills/pane-management/SKILL.md", *LAY_USER_GUIDES)
OPTIONAL_MARKER = re.compile(r"\b(?:opsional|optional)\b", re.IGNORECASE)
PYTHON_COMMAND = re.compile(r"\bpython3[ \t]+(?:--?[A-Za-z][\w-]*|[^\s`]+\.py)(?=[\s`]|$)")


class GovernanceAlignmentTest(unittest.TestCase):
    def test_each_required_document_contains_its_own_alignment_tokens(self):
        for relative, tokens in REQUIRED_TOKENS.items():
            with self.subTest(path=relative):
                content = (ROOT / relative).read_text(encoding="utf-8")
                self.assertEqual([token for token in tokens if token not in content], [], relative)

    def test_agent_documents_remain_distinct(self):
        agents = {(ROOT / relative).read_bytes() for relative in AGENT_DOCS}
        self.assertEqual(len(agents), len(AGENT_DOCS), "The three AGENTS.md copies must remain distinct")

    def test_all_advisory_documents_disclose_enforcement(self):
        for relative in ADVISORY_DOCS:
            with self.subTest(path=relative):
                content = (ROOT / relative).read_text(encoding="utf-8")
                missing = [token for token in ("enforcement_achieved", "advisory") if token not in content]
                self.assertEqual(missing, [])

    def test_lay_user_guides_mark_python3_commands_optional_within_three_lines(self):
        for relative in LAY_USER_GUIDES:
            lines = (ROOT / relative).read_text(encoding="utf-8").splitlines()
            for index, line in enumerate(lines):
                if PYTHON_COMMAND.search(line):
                    with self.subTest(path=relative, line=index + 1):
                        context = lines[max(0, index - 3):index + 4]
                        self.assertTrue(any(OPTIONAL_MARKER.search(candidate) for candidate in context),
                                        "python3 commands need an opsional or optional marker within three lines")

    @unittest.skipUnless(LEGACY_DESIGN.is_file(), "Private orchestration design is absent")
    def test_legacy_design_references_approved_peer_brains_design(self):
        self.assertIn("2026-12-11-peer-brains-session-skills.md", LEGACY_DESIGN.read_text(encoding="utf-8"))

    def test_pane_management_skill_matches_carik_skills_format_and_no_legacy_role_cards(self):
        skill_text = (ROOT / ".agents/skills/pane-management/SKILL.md").read_text(encoding="utf-8")
        # Frontmatter: exactly 2 keys (name, description)
        fm_match = re.match(r"^---\n(.*?)\n---\n", skill_text, re.DOTALL)
        self.assertIsNotNone(fm_match, "SKILL.md missing YAML frontmatter")
        fm_keys = re.findall(r"^([a-zA-Z0-9_-]+):", fm_match.group(1), re.MULTILINE)
        self.assertEqual(fm_keys, ["name", "description"])
        # Exact 4 H2 sections in canonical CARIK-SKILLS-FORMAT.md order
        h2s = re.findall(r"^## .+$", skill_text, re.MULTILINE)
        self.assertEqual(h2s, ["## Purpose", "## Procedure", "## Rules & Boundaries", "## Output & Verification"])
        # Zero global directory references in SKILL.md
        self.assertNotIn("~/.agents", skill_text)
        self.assertNotIn("~/.claude", skill_text)
        # Template AGENTS.md cleaned of legacy role cards / report.sh
        tmpl = (ROOT / "profiles/app-build/templates/AGENTS.md").read_text(encoding="utf-8")
        self.assertNotIn("role cards", tmpl)
        self.assertNotIn("report.sh", tmpl)
