from pathlib import Path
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


class GovernanceAlignmentTest(unittest.TestCase):
    def test_each_required_document_contains_its_own_alignment_tokens(self):
        for relative, tokens in REQUIRED_TOKENS.items():
            with self.subTest(path=relative):
                content = (ROOT / relative).read_text(encoding="utf-8")
                self.assertEqual([token for token in tokens if token not in content], [], relative)

    def test_agent_documents_remain_distinct(self):
        agents = {(ROOT / relative).read_bytes() for relative in AGENT_DOCS}
        self.assertEqual(len(agents), len(AGENT_DOCS), "The three AGENTS.md copies must remain distinct")

    @unittest.skipUnless(LEGACY_DESIGN.is_file(), "Private orchestration design is absent")
    def test_legacy_design_references_approved_peer_brains_design(self):
        self.assertIn("2026-12-11-peer-brains-session-skills.md", LEGACY_DESIGN.read_text(encoding="utf-8"))
