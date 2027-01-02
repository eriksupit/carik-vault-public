#!/usr/bin/env python3
"""Unit tests for scripts/assemble_carik.py reproducibility and package sterility."""
from __future__ import annotations

import hashlib
import stat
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
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
ASSEMBLER = ROOT / "scripts" / "assemble_carik.py"
TARGET = ROOT / "work" / "build" / "carik"
ZIP_OUT = ROOT / "work" / "build" / "carik-vault-release.zip"
INITIAL_COMMITTED_ZIP_BYTES = ZIP_OUT.read_bytes() if ZIP_OUT.is_file() else None

FORBIDDEN_TOKENS = (
    "profiles/",
    ".git/",
    "orca-bots",
    "carik-brain-read",
    "carik-brain-write",
    "brain-lease-guard",
    "deepseek-runner",
    "branch-scope",
    ".agents/skills/anti-translationese",
    "cvp-team",
    ".agents/sessions",
    "openai.yaml",
    "test_pdf_ocr.py",
    "test_resolve_handoff.py",
    "skill-eval",
    "agent-eval-loop",
)


FORBIDDEN_HOST_TOOL_BYTES = (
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
    b"orca-bots",
    b"carik-brain-read",
    b"carik-brain-write",
    b"brain-lease-guard",
    b"skill-eval",
    b"agent-eval-loop",
    b"relai",
)


def sterility_content(member: str, content: bytes) -> bytes:
    """Exclude only the two exact, non-operative fit disclosures, not whole files."""
    relative = member.removeprefix('carik-vault/')
    if relative == '.agents/skills/harness-aware/SKILL.md':
        content = content.replace(b'Check `orca-bots` only where installed.', b'', 1)
    elif relative == '.agents/skills/harness-aware/references/subagent-brief-template.md':
        disclosure = (
            b'Where the factory Claude adapter is installed, preserve `CANONICAL_AGENT_TYPES = '
            b'{"carik-brain-read", "carik-brain-write"}`; redteam uses read. Only the corresponding '
            b'`.claude/agents/carik-brain-read.md` and `.claude/agents/carik-brain-write.md` are eligible '
            b'for missing-file restoration under the factory/app-build fit policy. '
            b'Participant vaults require neither file and never create them.'
        )
        content = content.replace(disclosure, b'', 1)
    return member.encode().lower() + b'\n' + content.lower()


def is_private_owner_file(name: str) -> bool:
    folded = name.casefold()
    return folded == "persona-pemilik.md" or (folded.startswith("backup-") and folded.endswith(".zip"))


class TestAssembleCarik(unittest.TestCase):
    def test_committed_zip_freshness_and_sterility_before_assemble(self) -> None:
        self.assertIsNotNone(INITIAL_COMMITTED_ZIP_BYTES, f"Missing committed release ZIP: {ZIP_OUT}")
        assert INITIAL_COMMITTED_ZIP_BYTES is not None
        with zipfile.ZipFile(io.BytesIO(INITIAL_COMMITTED_ZIP_BYTES), "r") as zf:
            self.assertIsNone(zf.testzip(), "Committed release ZIP CRC check failed")
            names = zf.namelist()
            for arc, src_rel in (
                ("carik-vault/.agents/SOUL.md", ".agents/SOUL.md"),
                ("carik-vault/.agents/skills/harness-aware/SKILL.md", ".agents/skills/harness-aware/SKILL.md"),
                (
                    "carik-vault/.agents/skills/harness-aware/references/antigravity-app.md",
                    ".agents/skills/harness-aware/references/antigravity-app.md",
                ),
                (
                    "carik-vault/.agents/skills/harness-aware/references/chatgpt-desktop.md",
                    ".agents/skills/harness-aware/references/chatgpt-desktop.md",
                ),
                (
                    "carik-vault/.agents/skills/harness-aware/references/claude-code.md",
                    ".agents/skills/harness-aware/references/claude-code.md",
                ),
                (
                    "carik-vault/.agents/skills/harness-aware/references/claude-desktop-cowork.md",
                    ".agents/skills/harness-aware/references/claude-desktop-cowork.md",
                ),
                (
                    "carik-vault/.agents/skills/harness-aware/references/orca-desktop.md",
                    ".agents/skills/harness-aware/references/orca-desktop.md",
                ),
                ("carik-vault/.agents/hooks/git-scope-guard.py", ".agents/hooks/git-scope-guard.py"),
                ("carik-vault/.agents/hooks/incident-gate.py", ".agents/hooks/incident-gate.py"),
                ("carik-vault/.agents/hooks/public-pretool.py", ".agents/hooks/public-pretool.py"),
                ("carik-vault/.agents/hooks/vault-boundary-guard.py", ".agents/hooks/vault-boundary-guard.py"),
                (
                    "carik-vault/.claude/settings.json",
                    "work/build/carik-source/.claude/settings.json",
                ),
                (
                    "carik-vault/.agents/skills/update-carik/scripts/update_carik.py",
                    "work/build/carik-source/.agents/skills/update-carik/scripts/update_carik.py",
                ),
                (
                    "carik-vault/.agents/skills/update-carik/SKILL.md",
                    "work/build/carik-source/.agents/skills/update-carik/SKILL.md",
                ),
            ):
                with self.subTest(member=arc):
                    self.assertIn(arc, names, f"Missing expected member in committed ZIP: {arc}")
                    self.assertEqual(
                        zf.read(arc),
                        (ROOT / src_rel).read_bytes(),
                        f"Committed ZIP member {arc} is stale vs tracked source {src_rel}",
                    )
            self.assertEqual(
                zf.read("carik-vault/.agents/Incidents.md"),
                b"# Incidents\n\n## Active incidents\n\nNo active incidents.\n",
            )
            self.assertIn("carik-vault/.agents/incidents/", names)
            self.assertEqual(
                [],
                [n for n in names if n.startswith("carik-vault/.agents/incidents/") and n != "carik-vault/.agents/incidents/"],
                "Committed ZIP .agents/incidents/ must be strictly empty",
            )
            self.assertEqual(
                ["carik-vault/.agents/hooks/checks/"],
                [n for n in names if "carik-vault/.agents/hooks/checks" in n],
                "Committed ZIP .agents/hooks/checks/ must be an empty owner check store",
            )
            self.assertEqual(
                [],
                [n for n in names if "/.claude/agents/" in f"/{n.casefold()}"],
                "Committed ZIP must not contain any .claude/agents/ entries",
            )
            self.assertEqual(
                [],
                [n for n in names if "__pycache__" in n.casefold() or n.casefold().endswith(".pyc")],
                "Committed ZIP must not contain __pycache__ or .pyc files",
            )
            self.assertEqual(
                [],
                [n for n in names if n.startswith("carik-vault/raw-kb/user-provided/") and n != "carik-vault/raw-kb/user-provided/"],
                "Committed ZIP raw-kb/user-provided/ must contain no files",
            )
            extra_forbidden = (*FORBIDDEN_TOKENS, "pstack", "ponytail", "poteto-mode")
            for info in zf.infolist():
                n = info.filename
                folded = n.casefold()
                for bad in extra_forbidden:
                    self.assertNotIn(bad.casefold(), folded, f"Forbidden artifact in committed ZIP: {n}")
                self.assertFalse(
                    is_private_owner_file(n.rstrip("/").rsplit("/", 1)[-1]),
                    f"Private owner file in committed ZIP: {n}",
                )
                if not info.is_dir():
                    raw_lower = sterility_content(n, zf.read(info))
                    for tok in FORBIDDEN_HOST_TOOL_BYTES:
                        self.assertNotIn(
                            tok,
                            raw_lower,
                            f"Forbidden host-tool token {tok.decode()!r} in committed ZIP member content: {n}",
                        )

    def _run_assemble(self) -> str:
        res = subprocess.run(
            [sys.executable, "-B", str(ASSEMBLER)],
            capture_output=True,
            text=True,
            cwd=ROOT,
            timeout=60,
            check=True,
        )
        for line in res.stdout.splitlines():
            if line.startswith("ZIP_SHA256="):
                return line.split("=", 1)[1].strip()
        self.fail(f"Missing ZIP_SHA256 in output: {res.stdout}")

    def test_reproducible_zip_sha256_and_sterility(self) -> None:
        sha1 = self._run_assemble()
        sha2 = self._run_assemble()
        self.assertEqual(sha1, sha2, "ZIP SHA-256 must be 100% identical across consecutive builds")

        # Verify assembled tree sterility
        rel_paths = [p.relative_to(TARGET).as_posix() for p in TARGET.rglob("*")]
        for rp in rel_paths:
            for bad in FORBIDDEN_TOKENS:
                self.assertNotIn(bad, rp, f"Forbidden artifact in work/build/carik/: {rp}")

        # Verify exact 43 skills, 5 commands, 5 hooks, 3 scripts
        skills = sorted(
            d.name for d in (TARGET / ".agents/skills").iterdir()
            if d.is_dir() and (d / "SKILL.md").is_file()
        )
        self.assertEqual(len(skills), 43)
        self.assertIn("pane-management", skills)
        self.assertIn("subagents-management", skills)
        self.assertIn("harness-aware", skills)
        self.assertTrue((TARGET / ".agents" / "skills" / "harness-aware" / "references" / "claude-code.md").is_file())
        self.assertTrue((TARGET / ".agents" / "skills" / "harness-aware" / "references" / "chatgpt-desktop.md").is_file())
        self.assertTrue((TARGET / ".agents" / "skills" / "harness-aware" / "references" / "orca-desktop.md").is_file())
        self.assertIn("guided-goal", skills)
        self.assertIn("incident", skills)
        self.assertIn("owner-persona", skills)
        self.assertIn("scratchpad", skills)
        commands = sorted(p.name for p in (TARGET / ".agents/commands").iterdir() if p.is_file())
        self.assertEqual(commands, ["bootstrap.md", "incident.md", "orient.md", "owner-persona.md", "sepakat-atau-debat.md"])
        hooks = sorted(p.name for p in (TARGET / ".agents/hooks").iterdir() if p.is_file())
        self.assertEqual(
            hooks,
            [
                "git-scope-guard.py",
                "incident-gate.py",
                "interview_credential_redactor.py",
                "public-pretool.py",
                "vault-boundary-guard.py",
            ],
        )
        scripts = sorted(p.name for p in (TARGET / "scripts").iterdir() if p.is_file())
        self.assertEqual(scripts, ["governance_store.py", "skill_store.py", "sync-skills.py"])

        # Verify .obsidian identity files are valid JSON
        for name in ("app.json", "appearance.json", "core-plugins.json"):
            json.loads((TARGET / ".obsidian" / name).read_text(encoding="utf-8"))

        # Verify ZIP contents include dotfiles, empty dirs, and zero forbidden entries
        with zipfile.ZipFile(ZIP_OUT, "r") as zf:
            names = zf.namelist()
            for n in names:
                for bad in FORBIDDEN_TOKENS:
                    self.assertNotIn(bad, n, f"Forbidden artifact in ZIP: {n}")
            self.assertIn("carik-vault/.obsidian/app.json", names)
            self.assertIn("carik-vault/.agents/skills/manifest.json", names)
            self.assertIn("carik-vault/work/inbox/", names)
            self.assertIn("carik-vault/work/canon/", names)
            self.assertIn("carik-vault/.agents/skills/id-prose/scripts/fact_diff.py", names)
            self.assertIn("carik-vault/.agents/skills/id-prose/scripts/check_sentences.py", names)
            self.assertIn("carik-vault/.agents/skills/guided-goal/SKILL.md", names)
            self.assertIn("carik-vault/.agents/skills/incident/SKILL.md", names)
            self.assertIn("carik-vault/.agents/commands/incident.md", names)
            self.assertIn("carik-vault/.agents/hooks/incident-gate.py", names)
            self.assertIn("carik-vault/.agents/incidents/", names)
            self.assertEqual(
                [],
                [n for n in names if n.startswith("carik-vault/.agents/incidents/") and n != "carik-vault/.agents/incidents/"],
                "ZIP .agents/incidents/ must be strictly empty (no .gitkeep or factory records)",
            )
            self.assertEqual(
                ["carik-vault/.agents/hooks/checks/"],
                [n for n in names if "carik-vault/.agents/hooks/checks" in n],
                "ZIP .agents/hooks/checks/ must be an empty owner check store (factory checks never ship)",
            )
            self.assertEqual(
                [],
                [n for n in names if "/.claude/agents/" in f"/{n.casefold()}"],
                "ZIP must not contain any .claude/agents/ entries",
            )
            self.assertEqual(
                [],
                [n for n in names if "__pycache__" in n.casefold() or n.casefold().endswith(".pyc")],
                "ZIP must not contain __pycache__ or .pyc files",
            )
            self.assertEqual(
                [],
                [n for n in names if n.startswith("carik-vault/raw-kb/user-provided/") and n != "carik-vault/raw-kb/user-provided/"],
                "ZIP raw-kb/user-provided/ must contain no files",
            )
            self.assertEqual(
                zf.read("carik-vault/.agents/Incidents.md"),
                b"# Incidents\n\n## Active incidents\n\nNo active incidents.\n",
            )
            self.assertIn("carik-vault/.agents/skills/owner-persona/SKILL.md", names)
            self.assertIn("carik-vault/.agents/commands/owner-persona.md", names)
            self.assertIn("carik-vault/.agents/skills/pane-management/SKILL.md", names)
            self.assertIn("carik-vault/.agents/skills/subagents-management/SKILL.md", names)
            self.assertNotIn("carik-vault/.agents/skills/pane-management/scripts/report.sh", names)
            self.assertNotIn("carik-vault/.agents/skills/pane-management/scripts/record-report.sh", names)
            self.assertIn("carik-vault/.agents/skills/scratchpad/SKILL.md", names)
            private = [n for n in names if is_private_owner_file(n.rstrip("/").rsplit("/", 1)[-1])]
            self.assertEqual([], private, "Persona or private backup in ZIP")
        self.assertEqual([], [p for p in TARGET.rglob("*") if is_private_owner_file(p.name)])
        agents_text = (TARGET / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("/owner-persona", agents_text)
        self.assertIn(".agents/skills/owner-persona/SKILL.md", agents_text)
        self.assertNotIn("If you use an online AI service", agents_text)

    def test_proposal2_package(self):
        self._run_assemble()
        public = ROOT / 'work/build/carik-source'
        skill = '.agents/skills/harness-aware/'
        frozen = {
            'commands/orient.md': 'c6c9ea8c241b01776b5a7b25df8711685d702cbfc079ce22abd3762d96f58c44',
            'hooks/incident-gate.py': 'a6f3f9ab15e2b55c1e469ff99a2ce4c91fa953a235337856bdf8cabe6169d2c1',
            'hooks/public-pretool.py': '5118289bc059b6e555fc51597b17fe36822eed370dc3b5fdae103a5c9e09ed48',
            'hooks/vault-boundary-guard.py': '0b3727c33ccd6ceaad0890442659355d3bab74cf1c2b10cafcf68ab5bc544c29',
            'skills/orient/SKILL.md': '4d6edfb80f84a541324732e58ae962a3d9dbd17479883234046ef322ce5add94',
            'skills/update-carik/SKILL.md': '8f28d86c48ed44d98de209addfed907b2a871fbde0c74ddba90108119a4e0f03',
            'skills/update-carik/scripts/update_carik.py': '994c280222cd498448fdb822c96cf952c5d8d18b7e19130705704b49b5e61f56',
        }
        with tempfile.TemporaryDirectory(dir=TARGET) as tmp, zipfile.ZipFile(ZIP_OUT) as z:
            z.extractall(tmp)
            vault = Path(tmp) / 'carik-vault'
            meta = json.loads((vault / '.agents/carik-release.json').read_bytes())
            self.assertEqual(len(meta['upstream_skills']), 43)
            self.assertFalse(any('zero-burden-python3' in n for n in z.namelist()))
            for name, digest in frozen.items():
                data = (vault / '.agents' / name).read_bytes()
                if name in ('commands/orient.md', 'skills/orient/SKILL.md'):
                    self.assertEqual(data, (public / '.agents' / name).read_bytes())
                    self.assertEqual(data.count(b'43 public skills'), 1 if name.startswith('commands/') else 3)
                    data = data.replace(b'43 public skills', b'40 public skills')
                elif name == 'skills/update-carik/SKILL.md':
                    self.assertEqual(data, (public / '.agents' / name).read_bytes())
                    owner_data = b'owner data (`.agents/agent-identity.md`, `writing-style/`'
                    self.assertIn(owner_data, data.split(b'## Rules & Boundaries')[1].split(b'## Output & Verification')[0])
                    data = data.replace(owner_data, b'owner data (`writing-style/`', 1)
                self.assertEqual(hashlib.sha256(data).hexdigest(), digest, name)
            for name in ('README.md', 'AGENTS.md', 'MULAI-DARI-SINI.md', 'docs/01-CARA-KERJA-DAN-DIAGNOSIS.md',
                         'docs/02-PANDUAN-HARNESS-POPULER.md', 'docs/03-KATALOG-SKILL-VAULT.md'):
                self.assertEqual((vault / name).read_bytes(), (public / name).read_bytes())
                self.assertIn('Windows', (vault / name).read_text())
            for name in ('.agents/hooks.json', '.claude/settings.json', '.codex/hooks.json'):
                self.assertIn(name, meta['upstream_owned_paths'])
                self.assertEqual((vault / name).read_bytes(), (public / name).read_bytes())
                self.assertIn('|| os=unknown', (vault / name).read_text())
                self.assertIn(' -B ', (vault / name).read_text())
            plugin = Path(tmp) / 'plugin.zip'
            subprocess.run([sys.executable, '-B', 'scripts/sync-skills.py', '--build-claude-plugin',
                            str(plugin), '--skill-set', 'public'], cwd=ROOT, check=True)
            with zipfile.ZipFile(plugin) as archive:
                for suffix in ('SKILL.md', 'references/chatgpt-desktop.md', 'references/claude-desktop-cowork.md'):
                    name = skill + suffix
                    data = (ROOT / name).read_bytes()
                    self.assertEqual((vault / name).read_bytes(), data)
                    self.assertEqual(archive.read(name[len('.agents/'):]), data)
                    if suffix == 'SKILL.md':
                        self.assertIn(b'xcrun --no-cache', data)
                        self.assertIn(b'WindowsApps', data)
                    else:
                        self.assertNotIn(b'31 ', data)

    def test_public_plugin_sterility(self) -> None:
        self._run_assemble()
        try:
            tmp_ctx = tempfile.TemporaryDirectory(dir=ZIP_OUT.parent)
        except PermissionError:
            tmp_ctx = tempfile.TemporaryDirectory(dir=TARGET)
        with tmp_ctx as tmp:
            plugin = Path(tmp) / 'plugin.zip'
            subprocess.run([sys.executable, '-B', 'scripts/sync-skills.py', '--build-claude-plugin',
                            str(plugin), '--skill-set', 'public'], cwd=ROOT, check=True)
            with zipfile.ZipFile(plugin) as archive:
                for info in archive.infolist():
                    content = sterility_content('.agents/' + info.filename, archive.read(info))
                    for token in FORBIDDEN_HOST_TOOL_BYTES:
                        self.assertNotIn(token, content, info.filename)

    def test_host_engineering_tool_content_sterility(self) -> None:
        self._run_assemble()
        for p in sorted(TARGET.rglob("*")):
            if p.is_file():
                rel = p.relative_to(TARGET).as_posix()
                raw_lower = sterility_content(rel, p.read_bytes())
                for tok in FORBIDDEN_HOST_TOOL_BYTES:
                    self.assertNotIn(
                        tok,
                        raw_lower,
                        f"Forbidden host-tool token {tok.decode()!r} in work/build/carik/{rel}",
                    )
        with zipfile.ZipFile(ZIP_OUT, "r") as zf:
            for info in zf.infolist():
                if not info.is_dir():
                    raw_lower = sterility_content(info.filename, zf.read(info))
                    for tok in FORBIDDEN_HOST_TOOL_BYTES:
                        self.assertNotIn(
                            tok,
                            raw_lower,
                            f"Forbidden host-tool token {tok.decode()!r} in ZIP member {info.filename}",
                        )

    def test_sync_skills_check_passes_inside_assembled_package(self) -> None:
        self._run_assemble()
        res = subprocess.run(
            [sys.executable, "-B", "scripts/sync-skills.py", "--check"],
            capture_output=True,
            text=True,
            cwd=TARGET,
            timeout=30,
            check=False,
        )
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("CHECK project=43 ", res.stdout)
        self.assertIn("errors=0", res.stdout)

    def test_public_pretool_hook_runs_inside_assembled_package(self) -> None:
        self._run_assemble()
        hook = TARGET / ".agents/hooks/public-pretool.py"
        env = {**os.environ, "CLAUDE_PROJECT_DIR": str(TARGET), "PYTHONDONTWRITEBYTECODE": "1"}

        def run(file_path: Path, content: str = "halo") -> subprocess.CompletedProcess[bytes]:
            payload = {"hook_event_name": "PreToolUse", "tool_name": "Write", "tool_input": {"file_path": str(file_path), "content": content}}
            return subprocess.run([sys.executable, "-B", str(hook)], input=json.dumps(payload).encode(), capture_output=True, cwd=TARGET, env=env, timeout=30)

        self.assertEqual(0, run(TARGET / "work/inbox/catatan.md").returncode)
        self.assertEqual(2, run(Path.home() / ".ssh" / "id_rsa").returncode)
        secret = run(TARGET / "work/inbox/rahasia.md", "OPENAI_API_KEY=real_live_secret_value_999")
        self.assertEqual(2, secret.returncode)
        self.assertNotIn(b"real_live_secret_value_999", secret.stdout + secret.stderr)
        self.assertEqual([], [p for p in TARGET.rglob("__pycache__")])

    def test_shipped_launcher_commands_enforce_boundary(self) -> None:
        self._run_assemble()

        def commands(node):
            if isinstance(node, dict):
                for key, value in node.items():
                    if key == "command":
                        yield value
                    else:
                        yield from commands(value)
            elif isinstance(node, list):
                for item in node:
                    yield from commands(item)

        def claude(path: Path) -> dict:
            return {"hook_event_name": "PreToolUse", "tool_name": "Write", "tool_input": {"file_path": str(path), "content": "halo"}}

        def codex(path: Path) -> dict:
            return {"tool_name": "Write", "tool_input": {"file_path": str(path), "content": "halo"}}

        def antigravity(path: Path) -> dict:
            return {"toolCall": {"name": "write_to_file", "args": {"TargetFile": str(path), "CodeContent": "halo"}}}

        # Antigravity App runs hooks with cwd=<vault>/.agents; the others run from the vault root.
        runtimes = (
            (".claude/settings.json", TARGET, claude),
            (".codex/hooks.json", TARGET, codex),
            (".agents/hooks.json", TARGET / ".agents", antigravity),
        )
        env = {**os.environ, "CLAUDE_PROJECT_DIR": str(TARGET), "PYTHONDONTWRITEBYTECODE": "1"}
        for config, cwd, payload in runtimes:
            launchers = list(commands(json.loads((TARGET / config).read_text(encoding="utf-8"))))
            self.assertEqual(1, len(launchers), config)
            for target, expected in ((TARGET / "work/inbox/catatan.md", 0), (Path.home() / ".ssh" / "id_ed25519", 2)):
                with self.subTest(config=config, target=str(target)):
                    res = subprocess.run(
                        ["/bin/sh", "-c", launchers[0]], input=json.dumps(payload(target)).encode(),
                        capture_output=True, cwd=cwd, env=env, timeout=30,
                    )
                    self.assertEqual(expected, res.returncode, res.stderr.decode("utf-8", "replace"))
        self.assertEqual([], list(TARGET.rglob("__pycache__")))

    def test_public_gitignore_and_participant_creative_law(self) -> None:
        self._run_assemble()
        ignored = (TARGET / ".gitignore").read_text(encoding="utf-8").splitlines()
        self.assertIn(".agents/sessions/workers/", ignored)
        self.assertIn(".DS_Store", ignored)
        for rule in (".agents/approvals/", ".agents/.update.lock", ".agents/.update-in-progress.json", "/.agents/ontology/private/", "/.agents/index/"):
            self.assertIn(rule, ignored)

        law = (TARGET / "CREATIVE-LAW.md").read_text(encoding="utf-8")
        for principle in ("Human-Sovereign, File-First, Intelligence-First", "Three Pillars", "Four Challenge Gates", "## 3. Absolute Invariants", "Daily Work Zone", "Support Zone"):
            self.assertIn(principle, law)
        for dead in ("work/build/carik", "work/WORKFLOW.md", "docs/design/", "docs/plans/", "profiles/", "work/research/", "work/implementation-plan/", "perkakas pabrik", "rekayasa pabrik"):
            self.assertNotIn(dead, law)
        with zipfile.ZipFile(ZIP_OUT) as zf:
            self.assertEqual(law.encode("utf-8"), zf.read("carik-vault/CREATIVE-LAW.md"))
            self.assertIn("carik-vault/.gitignore", zf.namelist())

    def test_release_metadata_ownership_and_public_skill_overrides(self) -> None:
        self._run_assemble()
        meta = json.loads((TARGET / ".agents" / "carik-release.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["profile"], "public")
        self.assertEqual(meta["built_date"], "2026-12-02")
        self.assertIn("ATURAN-LOKAL.md", meta["protected_user_paths"])
        self.assertIn("PERSONA-PEMILIK.md", meta["protected_user_paths"])
        self.assertIn(".agents/SOUL.md", meta["protected_user_paths"])
        self.assertIn(".agents/Incidents.md", meta["protected_user_paths"])
        self.assertIn(".agents/incidents/", meta["protected_user_paths"])
        for rule in (
            "writing-style/",
            ".agents/hooks/checks/",
            ".agents/approvals/",
            ".agents/ontology/workspace/",
            ".agents/ontology/private/",
            ".agents/harness/",
            ".agents/agent-identity.md",
            ".agents/index/",
        ):
            self.assertIn(rule, meta["protected_user_paths"])
        self.assertTrue((TARGET / ".agents" / "SOUL.md").is_file(), "Missing assembled .agents/SOUL.md")
        self.assertEqual([], [p for p in meta["upstream_owned_paths"] if p.casefold().startswith("persona-pemilik")])
        expected_docs = (
            "docs/01-CARA-KERJA-DAN-DIAGNOSIS.md",
            "docs/02-PANDUAN-HARNESS-POPULER.md",
            "docs/03-KATALOG-SKILL-VAULT.md",
        )
        for doc_path in expected_docs:
            self.assertIn(doc_path, meta["upstream_owned_paths"])
            self.assertTrue((TARGET / doc_path).is_file(), f"Missing assembled doc: {doc_path}")
        self.assertNotIn("docs/", meta["upstream_owned_paths"])

        with zipfile.ZipFile(ZIP_OUT) as zf:
            zip_meta = json.loads(zf.read("carik-vault/.agents/carik-release.json").decode("utf-8"))
            self.assertEqual(meta, zip_meta)
            for doc_path in expected_docs:
                self.assertIn(f"carik-vault/{doc_path}", zf.namelist())
                self.assertEqual((TARGET / doc_path).read_bytes(), zf.read(f"carik-vault/{doc_path}"))

        # Verify public skill overrides are free of factory jargon and obsolete path references
        for skill_name in ("orient", "backup-drive", "update-carik", "show-visual", "make-pdf", "scratchpad", "discuss", "create-presentation", "task-dashboard"):
            body = (TARGET / ".agents" / "skills" / skill_name / "SKILL.md").read_text(encoding="utf-8")
            for bad_ref in (
                "work/review/",
                "allow-external",
                "VAULT_ALLOW_EXTERNAL",
                "gh api",
                "Worker Checkpoint",
                "pane-management",
                "deepseek-runner",
                "branch-scope",
                "docs/plans/",
                "sinkronkan dari pabrik",
                "extract-taste",
                "work/taste/",
                "work/presentations/",
                "grill-with-docs",
            ):
                self.assertNotIn(bad_ref, body, f"Forbidden token {bad_ref!r} in public skill {skill_name}")
        for slug in ('discuss', 'create-presentation', 'task-dashboard'):
            source = ROOT if slug == 'task-dashboard' else ROOT / 'work/build/carik-source'
            member = f'skills/{slug}/SKILL.md'
            self.assertEqual((TARGET / '.agents' / member).read_bytes(), (source / '.agents' / member).read_bytes())

    def _import_assembler(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        try:
            import assemble_carik
        finally:
            sys.path.pop(0)
        return assemble_carik

    def _sibling_staging_writable(self) -> bool:
        probe = TARGET.parent / ".carik.write-probe"
        try:
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
            return True
        except PermissionError:
            return False

    def _arm_live_pair(self):
        """Assemble once, mark the live tree, and return the module plus the live ZIP hash."""
        self._run_assemble()
        marker = TARGET / ".live-tree-marker"
        marker.write_text("live", encoding="utf-8")
        self.addCleanup(marker.unlink, missing_ok=True)
        return self._import_assembler(), hashlib.sha256(ZIP_OUT.read_bytes()).hexdigest()

    def _arm_sibling_promotion_pair(self):
        """Return (assemble_carik, target_dir, zip_path, manifest_path, zip_before) on a writable parent."""
        assemble_carik = self._import_assembler()
        if self._sibling_staging_writable():
            _, zip_before = self._arm_live_pair()
            return assemble_carik, TARGET, ZIP_OUT, assemble_carik.DEFAULT_MANIFEST, zip_before

        tmp = tempfile.TemporaryDirectory(prefix="carik_promo_test_")
        self.addCleanup(tmp.cleanup)
        tmp_root = Path(tmp.name).resolve()
        (tmp_root / "work" / "build" / "carik-source").mkdir(parents=True)
        (tmp_root / "work" / "build" / "carik-source" / "README.md").write_text("# Test\n", encoding="utf-8")
        manifest = tmp_root / "work" / "build" / "carik-manifest.json"
        manifest.write_text(
            json.dumps({
                "schema_version": 1,
                "release_version": "1.0.0",
                "target_dir": "work/build/carik",
                "zip_output": "work/build/carik-vault-release.zip",
                "zip_prefix": "carik-vault",
                "zip_timestamp": [2026, 11, 26, 0, 0, 0],
                "files": [{"src": "work/build/carik-source/README.md", "dst": "README.md"}],
            }),
            encoding="utf-8",
        )
        p_root = mock.patch.object(assemble_carik, "ROOT", tmp_root)
        p_build = mock.patch.object(assemble_carik, "BUILD_ROOT", (tmp_root / "work" / "build").resolve())
        p_root.start()
        p_build.start()
        self.addCleanup(p_root.stop)
        self.addCleanup(p_build.stop)
        target_dir, zip_path, zip_before = assemble_carik.assemble(manifest)
        (target_dir / ".live-tree-marker").write_text("live", encoding="utf-8")
        return assemble_carik, target_dir, zip_path, manifest, zip_before

    def _assert_old_pair_intact(self, zip_before: str, target_dir: Path = TARGET, zip_out: Path = ZIP_OUT) -> None:
        self.assertEqual(zip_before, hashlib.sha256(zip_out.read_bytes()).hexdigest())
        self.assertTrue((target_dir / ".live-tree-marker").is_file(), "live carik/ must be the pre-build tree")
        leftovers = [
            p.name for p in target_dir.parent.iterdir()
            if p.name.endswith((".staging", ".old", ".zip.tmp", ".zip.old", ".promoting", ".promoting.tmp"))
        ]
        self.assertEqual([], leftovers)

    def _crash_on_zip_promotion(self, assemble_carik, error: BaseException):
        real_replace = os.replace

        def replace(src, dst):
            if Path(src).name.endswith(".zip.tmp"):
                raise error
            return real_replace(src, dst)

        return mock.patch.object(assemble_carik.os, "replace", side_effect=replace)

    def test_failed_zip_verification_leaves_live_outputs_untouched(self) -> None:
        assemble_carik, zip_before = self._arm_live_pair()
        with mock.patch.object(assemble_carik, "_verify_zip", side_effect=ValueError("forced")):
            with self.assertRaises(ValueError):
                assemble_carik.assemble()
        self._assert_old_pair_intact(zip_before)

    def test_error_between_tree_and_zip_promotion_rolls_back_both(self) -> None:
        assemble_carik, target_dir, zip_out, manifest, zip_before = self._arm_sibling_promotion_pair()
        with self._crash_on_zip_promotion(assemble_carik, OSError("disk full")):
            with self.assertRaises(OSError):
                assemble_carik.assemble(manifest)
        self._assert_old_pair_intact(zip_before, target_dir, zip_out)

    def test_hard_crash_between_tree_and_zip_promotion_recovers_old_pair(self) -> None:
        assemble_carik, target_dir, zip_out, manifest, zip_before = self._arm_sibling_promotion_pair()
        with self._crash_on_zip_promotion(assemble_carik, KeyboardInterrupt()):
            with self.assertRaises(KeyboardInterrupt):
                assemble_carik.assemble(manifest)
        journal = target_dir.parent / ".carik.promoting"
        self.assertTrue(journal.is_file(), "a killed process leaves the promotion journal behind")
        self.assertFalse(zip_out.exists())
        self.assertFalse((target_dir / ".live-tree-marker").exists(), "new tree was promoted before the crash")
        assemble_carik._recover_promotion(
            target_dir, target_dir.parent / ".carik.old", zip_out, zip_out.with_name(zip_out.name + ".old"), journal
        )
        shutil.rmtree(target_dir.parent / ".carik.staging", ignore_errors=True)
        zip_out.with_name(zip_out.name + ".tmp").unlink(missing_ok=True)
        self._assert_old_pair_intact(zip_before, target_dir, zip_out)

    def test_tmp_fallback_rejects_symlink_targets(self) -> None:
        assemble_carik = self._import_assembler()
        tmp = tempfile.TemporaryDirectory(prefix="carik_sym_test_")
        self.addCleanup(tmp.cleanup)
        tmp_root = Path(tmp.name).resolve()
        (tmp_root / "work" / "build" / "carik-source").mkdir(parents=True)
        (tmp_root / "work" / "build" / "carik-source" / "README.md").write_text("# Test\n", encoding="utf-8")
        manifest = tmp_root / "work" / "build" / "carik-manifest.json"
        manifest.write_text(
            json.dumps({
                "schema_version": 1,
                "release_version": "1.0.0",
                "target_dir": "work/build/carik",
                "zip_output": "work/build/carik-vault-release.zip",
                "zip_prefix": "carik-vault",
                "zip_timestamp": [2026, 11, 26, 0, 0, 0],
                "files": [{"src": "work/build/carik-source/README.md", "dst": "README.md"}],
            }),
            encoding="utf-8",
        )
        outside_dir = tmp_root / "outside_dir"
        outside_dir.mkdir()
        (outside_dir / "keep.txt").write_text("safe", encoding="utf-8")
        outside_zip = tmp_root / "outside.zip"
        outside_zip.write_bytes(b"original-zip")

        with mock.patch.object(assemble_carik, "ROOT", tmp_root), mock.patch.object(
            assemble_carik, "BUILD_ROOT", (tmp_root / "work" / "build").resolve()
        ), mock.patch.object(assemble_carik, "_recover_promotion", side_effect=PermissionError("sandbox")):
            (tmp_root / "work" / "build" / "carik").symlink_to(outside_dir, target_is_directory=True)
            with self.assertRaises(ValueError):
                assemble_carik.assemble(manifest)
            self.assertEqual((outside_dir / "keep.txt").read_text(encoding="utf-8"), "safe")
            (tmp_root / "work" / "build" / "carik").unlink()

            (tmp_root / "work" / "build" / "carik-vault-release.zip").symlink_to(outside_zip)
            with self.assertRaises(ValueError):
                assemble_carik.assemble(manifest)
            self.assertEqual(outside_zip.read_bytes(), b"original-zip")

    def test_tmp_fallback_rolls_back_tree_and_zip_on_mid_write_failure(self) -> None:
        assemble_carik = self._import_assembler()
        tmp = tempfile.TemporaryDirectory(prefix="carik_rb_test_")
        self.addCleanup(tmp.cleanup)
        tmp_root = Path(tmp.name).resolve()
        (tmp_root / "work" / "build" / "carik-source").mkdir(parents=True)
        (tmp_root / "work" / "build" / "carik-source" / "README.md").write_text("# v1\n", encoding="utf-8")
        manifest = tmp_root / "work" / "build" / "carik-manifest.json"
        manifest.write_text(
            json.dumps({
                "schema_version": 1,
                "release_version": "1.0.0",
                "target_dir": "work/build/carik",
                "zip_output": "work/build/carik-vault-release.zip",
                "zip_prefix": "carik-vault",
                "zip_timestamp": [2026, 11, 26, 0, 0, 0],
                "release_version": "0.9.0",
                "empty_dirs": ["work/inbox"],
                "files": [{"src": "work/build/carik-source/README.md", "dst": "README.md"}],
            }),
            encoding="utf-8",
        )
        with mock.patch.object(assemble_carik, "ROOT", tmp_root), mock.patch.object(
            assemble_carik, "BUILD_ROOT", (tmp_root / "work" / "build").resolve()
        ):
            target_dir, zip_out, zip_before = assemble_carik.assemble(manifest)
            (target_dir / ".live-tree-marker").write_text("v1-live", encoding="utf-8")
            (tmp_root / "work" / "build" / "carik-source" / "README.md").write_text("# v2\n", encoding="utf-8")

            real_write_bytes = Path.write_bytes
            failed_once = {"done": False}

            def flaky_zip_write(self_path: Path, data: bytes):
                if self_path == zip_out and not failed_once["done"]:
                    failed_once["done"] = True
                    raise OSError("disk full during fallback zip write")
                return real_write_bytes(self_path, data)

            with mock.patch.object(
                assemble_carik, "_recover_promotion", side_effect=PermissionError("sandbox")
            ), mock.patch.object(Path, "write_bytes", flaky_zip_write):
                with self.assertRaises(OSError):
                    assemble_carik.assemble(manifest)

            self.assertEqual(zip_before, hashlib.sha256(zip_out.read_bytes()).hexdigest())
            self.assertEqual((target_dir / "README.md").read_text(encoding="utf-8"), "# v1\n")
            self.assertEqual((target_dir / ".live-tree-marker").read_text(encoding="utf-8"), "v1-live")
            self.assertTrue((target_dir / "work" / "inbox").is_dir())

    def test_private_owner_files_cannot_enter_release(self) -> None:
        assemble_carik = self._import_assembler()
        with tempfile.TemporaryDirectory(prefix="carik_private_") as tmp:
            tmp_root = Path(tmp).resolve()
            src = tmp_root / "work" / "build" / "carik-source"
            src.mkdir(parents=True)
            (src / "README.md").write_text("# Test\n", encoding="utf-8")
            manifest = tmp_root / "work" / "build" / "carik-manifest.json"

            def write_manifest(*extra: tuple[str, str]) -> None:
                files = [{"src": "work/build/carik-source/README.md", "dst": "README.md"}]
                files += [{"src": f"work/build/carik-source/{s}", "dst": d} for s, d in extra]
                manifest.write_text(json.dumps({
                    "schema_version": 1, "release_version": "0.9.0", "target_dir": "work/build/carik", "zip_output": "work/build/carik-vault-release.zip",
                    "zip_prefix": "carik-vault", "zip_timestamp": [2026, 11, 26, 0, 0, 0], "files": files,
                }), encoding="utf-8")

            with mock.patch.object(assemble_carik, "ROOT", tmp_root), mock.patch.object(
                assemble_carik, "BUILD_ROOT", (tmp_root / "work" / "build").resolve()
            ):
                write_manifest()
                target_dir, zip_out, zip_before = assemble_carik.assemble(manifest)
                for src_name, dst in (
                    ("PERSONA-PEMILIK.md", "PERSONA-PEMILIK.md"),
                    ("Persona-Pemilik.md", "notes/Persona-Pemilik.md"),
                    ("backup-vault-contoh.zip", "work/archive/backup-vault-contoh.zip"),
                ):
                    with self.subTest(dst=dst):
                        (src / src_name).write_text("SINTETIS-PERSONA", encoding="utf-8")
                        write_manifest((src_name, dst))
                        with self.assertRaisesRegex(ValueError, "Private owner file"):
                            assemble_carik.assemble(manifest)
                        self.assertEqual(zip_before, hashlib.sha256(zip_out.read_bytes()).hexdigest())
                        self.assertEqual([], [p for p in target_dir.rglob("*") if is_private_owner_file(p.name)])

    def test_verify_zip_names_each_zip_only_private_owner_leak(self) -> None:
        assemble_carik = self._import_assembler()
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            pkg_dir = tmp_root / "carik"
            pkg_dir.mkdir()
            (pkg_dir / "AGENTS.md").write_text("clean\n", encoding="utf-8")
            zip_path = tmp_root / "release.zip"
            leaks = (
                "carik-vault/PERSONA-PEMILIK.md",
                "carik-vault/work/archive/backup-2026-12-05.zip",
            )
            with zipfile.ZipFile(zip_path, "w") as zf:
                zf.writestr("carik-vault/AGENTS.md", "clean\n")
                for leak in leaks:
                    zf.writestr(leak, "LEAK")
            with self.assertRaises(ValueError) as ctx:
                assemble_carik._verify_zip(zip_path, pkg_dir, "carik-vault")
            msg = str(ctx.exception)
            self.assertIn("Private owner file in release", msg)
            for leak in leaks:
                self.assertIn(leak, msg)

    def test_verify_zip_rejects_harness_even_when_staged(self) -> None:
        assembler = self._import_assembler()
        for member in ('.agents/harness/', '.agents/harness/pi.md', '.agents/harness/nested/x.md',
                       '.agents/HARNESS/host.md', 'nested/.agents/harness/x.md'):
            with self.subTest(member=member), tempfile.TemporaryDirectory() as tmp:
                package = Path(tmp) / 'package'
                path = package / member
                if member.endswith('/'):
                    path.mkdir(parents=True)
                else:
                    path.parent.mkdir(parents=True)
                    path.write_text('local evidence')
                archive = Path(tmp) / 'release.zip'
                assembler._build_deterministic_zip(package, archive, 'carik-vault', (2026, 1, 1, 0, 0, 0))
                with self.assertRaisesRegex(ValueError, 'harness'):
                    assembler._verify_zip(archive, package, 'carik-vault')

    def test_verify_zip_requires_empty_check_store(self) -> None:
        assembler = self._import_assembler()
        for folder, leaked in ((
                'checks', None), ('checks', '.gitkeep'), ('checks', 'custom_check.py'), ('Checks', 'private.py')):
            with self.subTest(folder=folder, leaked=leaked), tempfile.TemporaryDirectory() as tmp:
                package = Path(tmp) / 'package'
                checks = package / '.agents/hooks' / folder
                checks.mkdir(parents=True)
                if leaked:
                    (checks / leaked).write_text('factory check')
                archive = Path(tmp) / 'release.zip'
                assembler._build_deterministic_zip(package, archive, 'carik-vault', (2026, 1, 1, 0, 0, 0))
                if leaked:
                    with self.assertRaisesRegex(ValueError, 'check scripts leaked'):
                        assembler._verify_zip(archive, package, 'carik-vault')
                else:
                    assembler._verify_zip(archive, package, 'carik-vault')

    def test_participant_fit_has_no_factory_heal_instructions(self) -> None:
        self._run_assemble()
        action = r'\b(?:heal|create|restore|install|wire|add|enable|register|generate)\b'
        target = r'(?:carik-brain-|brain-lease-guard\.py)'
        forbidden = re.compile(fr'{action}.*?{target}|{target}.*?{action}', re.I)
        for unsafe in ('Create .claude/agents/carik-brain-read.md', 'Wire brain-lease-guard.py'):
            self.assertRegex(unsafe, forbidden)
        skill = TARGET / '.agents/skills/harness-aware'
        refs = sorted((skill / 'references').rglob('*.md'))
        self.assertIn(skill / 'references/subagent-brief-template.md', refs)
        sub_skill = TARGET / '.agents/skills/subagents-management'
        sub_refs = sorted((sub_skill / 'references').rglob('*.md'))
        self.assertIn(sub_skill / 'references/claude-code.md', sub_refs)
        with zipfile.ZipFile(ZIP_OUT) as archive:
            for path in [skill / 'SKILL.md', *refs, sub_skill / 'SKILL.md', *sub_refs]:
                member = 'carik-vault/' + path.relative_to(TARGET).as_posix()
                text = archive.read(member).decode('utf-8')
                for sentence in re.split(r'(?<=[.!?])\s+|\n\s*[-*] ', text):
                    sentence = ' '.join(sentence.split())
                    # Negated actions are prohibitions, not participant setup steps.
                    self.assertNotRegex(re.sub(rf'\b(?:never|do not|must not) {action}', '',
                                               sentence, flags=re.I), forbidden, member)

    def test_route_a_member_delta_and_public_updater_pin(self) -> None:
        manifest = json.loads((ROOT / "work" / "build" / "carik-manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(len(manifest["skills"]), 43)
        self.assertIn("subagents-management", manifest["skills"])
        self.assertIn("pane-management", manifest["skills"])
        self.assertNotIn("orca-bots", manifest["skills"])
        self.assertNotIn("skill-eval", manifest["skills"])
        overrides = manifest.get("skill_overrides", [])
        expected_override = {
            "src": "work/build/carik-source/.agents/skills/update-carik/scripts/update_carik.py",
            "dst": ".agents/skills/update-carik/scripts/update_carik.py",
        }
        self.assertIn(expected_override, overrides, "carik-manifest.json must pin public update_carik.py snapshot")
        pinned_src = ROOT / expected_override["src"]
        self.assertTrue(pinned_src.is_file(), f"Missing pinned public update_carik.py snapshot: {pinned_src}")

        # T0 ZIP c5388a6d003ca1d847c53f31e68a21c4fbb546cd50344b83652a16877917e1d0.
        # Reverse only the approved delta, then compare the complete sorted name→digest map.
        # This includes directory entries and works without Git history or a second ZIP.
        old_hashes = {
            '.agents/skills/manifest.json': '154ab9f78423ebba4e94b461ffc19217ccb87e426fff23836b04485b33e7a054',
            'AGENTS.md': '62be6d9c1d01138cadb38f105824e91c8b49db5445618d10d400c83a85905176',
            'scripts/skill_store.py': '7f1e15408531c67caf77a8dbca4b3d3f781a8887c6e5bd7631b1020332d0f661',
            '.agents/skills/handoff/SKILL.md': '613360b5ea9223c1dddc72276e459b34849fa94760cea7c3c3dc59fc729c376b',
            '.agents/skills/remember/SKILL.md': '494c53eab5ec4a4f7fb482b02ba2333085385041d5f635ec586b62b779722e4c',
            '.agents/skills/scratchpad/SKILL.md': '6cd6725c71b0467628ef1e0e598c3bbb4b49bf574ff15651acc98cdb621e99f3',
            '.agents/skills/README.md': '20c5d7641d926ae5b28251f9c2b46255e5a9a62156e039d6908263a99f6aaa79',
            '.agents/skills/harness-aware/SKILL.md': 'c760566f69dfdab6dab35b49a03bebcfed85c0328a3545b2ad39714ef0a651d6',
            '.agents/skills/harness-aware/references/chatgpt-desktop.md': 'e7c9db57e44b216d10d306fc621213a214c42720eda482e55392174592f12a9f',
            '.agents/skills/harness-aware/references/claude-code.md': '8a62b9bff13656158378ccd38b2c48e8472c35ae2962881879ad250f3a9daf82',
            '.agents/skills/harness-aware/references/claude-desktop-cowork.md': 'ca27bc539a9ef0a420fe6434713ff3ce9f00c17f5793a03d05e80c6a25569459',
            '.agents/skills/harness-aware/references/codex-cli.md': 'c87f0503fa99fbbbbf8951c77662b31847fdb595c772f361e9c8167d36d92ced',
            '.agents/skills/harness-aware/references/codex-desktop.md': '8320b88216eec625d0fa23c468b29fe5b74b9d7a21e503ff24bf78bf40f638f3',
            '.agents/skills/update-carik/SKILL.md': '29a56ba46e14bdcb131846afc945b8cab57f63ab876005b15025e5b7c12e7bce',
            '.agents/skills/update-carik/scripts/update_carik.py': '392ad9312012a133cd59f71cc2b8d696b9efb587703f5ee5bb7a0bd85d87a99e',
            '.gitignore': 'ea81f4600941b21bd1a1734b084ce779229273bd3bd89c3031de1847c250ccfa',
            'MULAI-DARI-SINI.md': 'dc1efb1edb554343be28a0d7bdc2f7158cf39a0c1f92f16ccef3a012f862d1af',
            'docs/02-PANDUAN-HARNESS-POPULER.md': '76be23df00c1e3d50de62bafa55a001e2108747ffecdfa2f7269da3b9e65eabd',
            'docs/03-KATALOG-SKILL-VAULT.md': 'b770068ed77c6b6e694d13d16af0486a394144ca0958958530917b551f299c79',
            'scripts/sync-skills.py': 'b58527c4654aa57aa2672519f800f71d8020e17508ff28c2107d266ea48327d6',
            'README.md': '1c4d134219a6d4d3d4bc319e8341b3aec6f9452ea4eb836cff2b513b5ffc141d',
            'docs/01-CARA-KERJA-DAN-DIAGNOSIS.md': 'db549e3bbbc1ab827a861163ed6d83c509ff5690c78d363dff5c7e2a4bc8d1eb',
        }
        self.assertIsNotNone(INITIAL_COMMITTED_ZIP_BYTES, f"Missing committed release ZIP: {ZIP_OUT}")
        assert INITIAL_COMMITTED_ZIP_BYTES is not None
        expected_sha = hashlib.sha256(INITIAL_COMMITTED_ZIP_BYTES).hexdigest()
        with zipfile.ZipFile(io.BytesIO(INITIAL_COMMITTED_ZIP_BYTES), "r") as zf_init:
            init_names = zf_init.namelist()
            self.assertEqual(len(init_names), len(set(init_names)), "Initial committed ZIP must contain no duplicate entries")
            self.assertEqual(
                zf_init.read("carik-vault/.obsidian/appearance.json"),
                b"{}",
                "Release ZIP must ship sterile tracked appearance.json ({}), never dirty local state",
            )

        rebuilt_sha = self._run_assemble()
        actual_rebuilt_bytes = ZIP_OUT.read_bytes()
        actual_rebuilt_sha = hashlib.sha256(actual_rebuilt_bytes).hexdigest()
        self.assertEqual(rebuilt_sha, actual_rebuilt_sha)
        self.assertEqual(actual_rebuilt_sha, expected_sha, 'Rebuild must match the committed release')
        with zipfile.ZipFile(io.BytesIO(actual_rebuilt_bytes), "r") as zf:
            names = zf.namelist()
            self.assertEqual(len(names), len(set(names)), "Rebuilt ZIP must contain no duplicate entries")
            skill_mds = [n for n in names if n.startswith("carik-vault/.agents/skills/") and n.endswith("/SKILL.md")]
            self.assertEqual(len(skill_mds), 43)
            self.assertEqual({n.split('/')[3] for n in skill_mds}, set(manifest['skills']))
            self.assertIsNone(zf.testzip())
            self.assertTrue(all(n.startswith('carik-vault/') for n in names))
            members = {n.removeprefix('carik-vault/'): hashlib.sha256(zf.read(n)).hexdigest() for n in names}
            added = '.agents/skills/harness-aware/references/subagent-brief-template.md'
            self.assertIn(added, members)
            self.assertEqual(zf.read('carik-vault/' + added), (ROOT / added).read_bytes())
            for info in zf.infolist():
                self.assertFalse(stat.S_ISLNK(info.external_attr >> 16), info.filename)
                self.assertNotIn('/.claude/skills/', info.filename.casefold())
            new_skills = {'plain-language', 'restate-goal', 'catch-up', 'reframe-problem', 'sharpen-brief', 'test-premise'}
            for slug in new_skills:
                folder = f'.agents/skills/{slug}/'
                self.assertEqual(members.pop(folder), hashlib.sha256(b'').hexdigest())
                self.assertEqual(members.pop(folder + 'SKILL.md'),
                                 hashlib.sha256((ROOT / folder / 'SKILL.md').read_bytes()).hexdigest())
            release = '.agents/carik-release.json'
            meta = json.loads(zf.read('carik-vault/' + release))
            self.assertEqual(meta['upstream_skills'], sorted(manifest['skills']))
            additions = set(('discuss', 'create-presentation', 'task-dashboard'))
            for slug in additions:
                folder = f'.agents/skills/{slug}/'
                source = ROOT if slug == 'task-dashboard' else ROOT / 'work/build/carik-source'
                self.assertEqual(members.pop(folder), hashlib.sha256(b'').hexdigest())
                self.assertEqual(members.pop(folder + 'SKILL.md'),
                                 hashlib.sha256((source / folder / 'SKILL.md').read_bytes()).hexdigest())
            self.assertEqual(meta['release_version'], manifest['release_version'])
            self.assertRegex(meta['release_digest'], r'^[0-9a-f]{64}$')
            self.assertEqual(set(meta['retired_skill_digests'].keys()), {'carik-guided-goal', 'goal'})
            for key in ('release_version', 'release_digest', 'seed_files', 'retired_skills', 'retired_skill_digests'):
                del meta[key]
            meta['protected_user_paths'] = [
                rule for rule in meta['protected_user_paths']
                if rule not in (
                    '.agents/hooks/checks/',
                    '.agents/approvals/',
                    '.agents/ontology/workspace/',
                    '.agents/ontology/private/',
                    '.agents/harness/',
                    '.agents/agent-identity.md',
                    '.agents/index/',
                )
            ]
            meta['upstream_owned_paths'] = [
                rule for rule in meta['upstream_owned_paths']
                if rule not in (
                    '.agents/ontology/README.md',
                    '.agents/ontology/system/',
                )
            ]
            meta = {('release_zip_url' if key == 'releases_api_url' else key): value for key, value in meta.items()}
            meta['release_zip_url'] = 'https://raw.githubusercontent.com/eriksupit/carik-vault-public/main/work/build/carik-vault-release.zip'
            restored_t0_skills = {
                ('carik-guided-goal' if s == 'guided-goal' else s)
                for s in meta['upstream_skills']
            } | {'goal'}
            meta['upstream_skills'] = sorted(
                restored_t0_skills - additions - new_skills - {'pane-management', 'subagents-management'}
            )
            members[release] = hashlib.sha256((json.dumps(meta, indent=2) + '\n').encode()).hexdigest()
            # Controlled OQ2 promotion (DEBT-0011 Stage 2, release 0.9.11) intentionally adds sterile
            # .agents/ontology/README.md and profile-filtered .agents/ontology/system/{harness,skills}/*.yaml.
            expected_ont_dirs = (
                '.agents/ontology/',
                '.agents/ontology/system/',
                '.agents/ontology/system/governance/',
                '.agents/ontology/system/harness/',
                '.agents/ontology/system/skills/',
            )
            for d in expected_ont_dirs:
                self.assertEqual(members.pop(d), hashlib.sha256(b'').hexdigest(), d)
            ont_readme = '.agents/ontology/README.md'
            self.assertEqual(
                zf.read('carik-vault/' + ont_readme),
                (ROOT / 'work/build/carik-source/.agents/ontology/README.md').read_bytes(),
            )
            members.pop(ont_readme)
            expected_ont_yamls = (
                '.agents/ontology/system/governance/links.yaml',
                '.agents/ontology/system/governance/rules.yaml',
                '.agents/ontology/system/harness/assessments.yaml',
                '.agents/ontology/system/harness/capabilities.yaml',
                '.agents/ontology/system/harness/interfaces.yaml',
                '.agents/ontology/system/harness/links.yaml',
                '.agents/ontology/system/skills/catalog.yaml',
                '.agents/ontology/system/skills/links.yaml',
                '.agents/ontology/system/skills/retired.yaml',
            )
            for yrel in expected_ont_yamls:
                self.assertIn(yrel, members, yrel)
                self.assertEqual(zf.read('carik-vault/' + yrel), (TARGET / yrel).read_bytes())
                members.pop(yrel)
            self.assertEqual([], [n for n in members if n.startswith('.agents/ontology/')])
            # Incident self-healing (docs/design/2026-12-20-incident-self-healing-design.md) intentionally
            # changes these three shipped members. Each must equal its tracked source byte-for-byte; its
            # digest is then restored to the pre-change release digest so the pin below still proves
            # that nothing else was added, removed, or changed.
            incident_self_healing = {
                '.agents/hooks/incident-gate.py': '870c4021de21f82e87c45a4ffe4b7d28622e5547f71da67357d99f5d82dd7c66',
                '.agents/hooks/public-pretool.py': '4540fe95bc1858a2d1400931daf1e55fb4dd1dc516a8d89fdddcf8991d50a6d4',
                '.agents/skills/incident/SKILL.md': '7cc8b9e1b02c607db63744893b2d6d6f1e1c5df7b9db35183c23ef0ddacd6e78',
            }
            for name, pre_change_digest in incident_self_healing.items():
                self.assertIn(name, members)
                self.assertEqual(zf.read('carik-vault/' + name), (ROOT / name).read_bytes(), name)
                members[name] = pre_change_digest
            # id-prose Layer 1 authorship framing intentionally adds references/authorship-framing.md
            # and updates these three shipped id-prose members. Each must equal its tracked source
            # byte-for-byte; the added file is popped and the three modified digests are restored to
            # their pre-change HEAD digests so the pin below still proves zero unexpected drift.
            id_prose_added = '.agents/skills/id-prose/references/authorship-framing.md'
            self.assertIn(id_prose_added, members)
            self.assertEqual(zf.read('carik-vault/' + id_prose_added), (ROOT / id_prose_added).read_bytes(), id_prose_added)
            members.pop(id_prose_added)
            id_prose_layer1 = {
                '.agents/skills/id-prose/SKILL.md': (
                    'work/build/carik-source/.agents/skills/id-prose/SKILL.md',
                    'e049ccb59de39a7a68c0702f24a1a952119002aa956c5ff5a475d4f6680f1393',
                ),
                '.agents/skills/id-prose/references/corpus-protocol.md': (
                    '.agents/skills/id-prose/references/corpus-protocol.md',
                    'ac788a5f2ab88783576b76a5a53657e8f9cb0bfdaa501898aa2361fb20d1539c',
                ),
                '.agents/skills/id-prose/references/meaning-equivalence.md': (
                    '.agents/skills/id-prose/references/meaning-equivalence.md',
                    '9cd1fc80605de7a75acb5b4397ff087d7f025f53d504ffc45ec533e0e7823780',
                ),
            }
            for name, (src_rel, pre_change_digest) in id_prose_layer1.items():
                self.assertIn(name, members)
                self.assertEqual(zf.read('carik-vault/' + name), (ROOT / src_rel).read_bytes(), name)
                members[name] = pre_change_digest
            # DEBT-0027 boundary-guard contract & Round-4 hardening intentionally updates these eight
            # shipped members (in addition to public-pretool.py, incident/SKILL.md, and AGENTS.md
            # tracked above). Each must equal its tracked source byte-for-byte; its digest is restored
            # to the pre-DEBT-0027 HEAD digest so the full-archive pin still proves zero unexpected drift.
            debt_0027_boundary_guard = {
                '.agents/hooks.json': (
                    'work/build/carik-source/.agents/hooks.json',
                    '35b9d9eedd8ce927a60cdc1b90ebec7a3c5c91b658724f0a7b32a8389e7ad0f9',
                ),
                '.agents/hooks/vault-boundary-guard.py': (
                    '.agents/hooks/vault-boundary-guard.py',
                    '0aa04c5fdd3f99be03bc833a5294a6bfa868d14fc2eb226ed95c0504b5960d13',
                ),
                '.agents/skills/bootstrap/SKILL.md': (
                    '.agents/skills/bootstrap/SKILL.md',
                    'cac306c9f0a33c814426729d534427dc238af93d57c26b71c4cbc1951a48a4f7',
                ),
                '.agents/skills/bootstrap/scripts/resolve_handoff.py': (
                    '.agents/skills/bootstrap/scripts/resolve_handoff.py',
                    '313332bc12c6287ede424281528c22e0f99b81c244dfbe767788c94231845e7b',
                ),
                '.agents/skills/handoff/references/handoff-skeleton.md': (
                    '.agents/skills/handoff/references/handoff-skeleton.md',
                    'c4f97a94dabc3b7770da25c878c086051e1819aa09b3e987a3bdace6f2478618',
                ),
                '.claude/settings.json': (
                    'work/build/carik-source/.claude/settings.json',
                    '5a6a7121b32f25b68a19b87a9f43be41e391044e2e6676143cb5d13204fb4415',
                ),
                '.codex/hooks.json': (
                    'work/build/carik-source/.codex/hooks.json',
                    '6c59ce0844e55dcdc1feb9529165fc30fa5be14fa329b36b23112346c5eea245',
                ),
                'scripts/governance_store.py': (
                    'scripts/governance_store.py',
                    '40fa13eaf16101fd1e0603ba6b5020f500a58853e1f21f1b562e70b7e194859a',
                ),
            }
            for name, (src_rel, pre_change_digest) in debt_0027_boundary_guard.items():
                self.assertIn(name, members)
                self.assertEqual(zf.read('carik-vault/' + name), (ROOT / src_rel).read_bytes(), name)
                members[name] = pre_change_digest
            # Gelombang 2 (DEBT-0024 confidence rubric & DEBT-0028 deterministic behavior controls,
            # release 0.9.8) intentionally updates 14 shipped content members: AGENTS.md and
            # docs/03-KATALOG-SKILL-VAULT.md (tracked in old_hashes below), incident/SKILL.md
            # (tracked in incident_self_healing above), plus these 11 shipped members. Each must
            # equal its tracked source byte-for-byte; its digest is restored to its immutable 0.9.7
            # ZIP baseline so the full-archive pin still proves zero unexpected drift.
            gelombang_2_debt_0024_0028 = {
                '.agents/skills/confidence/SKILL.md': (
                    '.agents/skills/confidence/SKILL.md',
                    '4753dbfd4aad1b45231cebb1580ccf565e404cb0a9397edd4af636ca2a784bf0',
                ),
                '.agents/skills/recommend/SKILL.md': (
                    '.agents/skills/recommend/SKILL.md',
                    '3285ff265718f7c289d1f8800eabbe1121d16fa6a42122637b59bfb6c8653ef7',
                ),
                '.agents/skills/anti-sycophancy/SKILL.md': (
                    '.agents/skills/anti-sycophancy/SKILL.md',
                    '129f749a4dd8b616f1f977365d891472b17b7fb4e30caa7d24c2295d9fbcabfa',
                ),
                '.agents/skills/debate/SKILL.md': (
                    '.agents/skills/debate/SKILL.md',
                    '80d730167b85acda17f3cb4575f9f963f76d2c4ecbdc010d80924a694e3bff38',
                ),
                '.agents/skills/brave/SKILL.md': (
                    '.agents/skills/brave/SKILL.md',
                    'ab3e8f6e89d6c3894e688f76fdbae4d80ee149334a57a27d72c4dd4175850a93',
                ),
                '.agents/skills/simplify/SKILL.md': (
                    '.agents/skills/simplify/SKILL.md',
                    'fc06df9d58250fe019d005bd3a603b43ca8276ac94167d4ca1e437ba48e452af',
                ),
                '.agents/skills/define-goal/SKILL.md': (
                    'work/build/carik-source/.agents/skills/define-goal/SKILL.md',
                    'a8166b366a63c8fcfcdb6ceef1fd7493c8a6f9b946bfecc35c6178525fc39557',
                ),
                '.agents/skills/define-goal/references/examples.md': (
                    '.agents/skills/define-goal/references/examples.md',
                    '486c6191633fa64179f7c2d52514931158c88d57f2c750684841a4af4b3ef5b0',
                ),
                'CREATIVE-LAW.md': (
                    'work/build/carik-source/CREATIVE-LAW.md',
                    '2b59caf99d92c91857bb66f20ac5ddb972025ad5f3ca0ca73e770294a875be3f',
                ),
                '.agents/commands/sepakat-atau-debat.md': (
                    'work/build/carik-source/.agents/commands/sepakat-atau-debat.md',
                    '32ed59c35a0fea982e035bbb20c405af37bd5bb5dd0a5b6881a75a15a0e94429',
                ),
            }
            for name, (src_rel, pre_change_digest) in gelombang_2_debt_0024_0028.items():
                self.assertIn(name, members)
                self.assertEqual(zf.read('carik-vault/' + name), (ROOT / src_rel).read_bytes(), name)
                members[name] = pre_change_digest
            # Wave C DEBT-0012 (release 1.0.0) adds defensive .agents/index/ backup exclusions to
            # sterile backup-drive/SKILL.md. Restore its immutable 0.9.13 pre-change digest so the
            # full-archive pin still proves zero unexpected drift across all other members.
            debt_0012_index_hygiene = {
                '.agents/skills/backup-drive/SKILL.md': (
                    'work/build/carik-source/.agents/skills/backup-drive/SKILL.md',
                    'da6dfbf378e8ad26a36565783cff6049dbce2298e37ff177e9572e684435052e',
                ),
            }
            for name, (src_rel, pre_change_digest) in debt_0012_index_hygiene.items():
                self.assertIn(name, members)
                self.assertEqual(zf.read('carik-vault/' + name), (ROOT / src_rel).read_bytes(), name)
                members[name] = pre_change_digest
            # DEBT-0022 (release 1.1.0) adds sterile public editions of subagents-management (5 files)
            # and pane-management (25 files: 4 sterile overrides + factory handshake-templates.md + 20
            # active scripts, strictly excluding report.sh, record-report.sh, and tests/), and updates
            # .agents/SOUL.md for capability-gated Tier 3 wording.
            for d in (
                '.agents/skills/subagents-management/',
                '.agents/skills/subagents-management/references/',
                '.agents/skills/pane-management/',
                '.agents/skills/pane-management/references/',
                '.agents/skills/pane-management/scripts/',
            ):
                self.assertEqual(members.pop(d), hashlib.sha256(b'').hexdigest(), d)
            sub_expected = (
                '.agents/skills/subagents-management/SKILL.md',
                '.agents/skills/subagents-management/references/antigravity.md',
                '.agents/skills/subagents-management/references/chatgpt-work.md',
                '.agents/skills/subagents-management/references/claude-code.md',
                '.agents/skills/subagents-management/references/orca-desktop.md',
            )
            for rel in sub_expected:
                self.assertIn(rel, members, rel)
                self.assertEqual(zf.read('carik-vault/' + rel), (ROOT / 'work/build/carik-source' / rel).read_bytes(), rel)
                members.pop(rel)
            self.assertEqual([], [n for n in members if n.startswith('.agents/skills/subagents-management/')])
            pm_overrides = (
                '.agents/skills/pane-management/SKILL.md',
                '.agents/skills/pane-management/references/roster-archetypes.md',
                '.agents/skills/pane-management/references/runtime-internals.md',
                '.agents/skills/pane-management/references/redteam-baseline.md',
            )
            for rel in pm_overrides:
                self.assertIn(rel, members, rel)
                self.assertEqual(zf.read('carik-vault/' + rel), (ROOT / 'work/build/carik-source' / rel).read_bytes(), rel)
                members.pop(rel)
            pm_handshake = '.agents/skills/pane-management/references/handshake-templates.md'
            self.assertIn(pm_handshake, members)
            self.assertEqual(zf.read('carik-vault/' + pm_handshake), (ROOT / pm_handshake).read_bytes(), pm_handshake)
            members.pop(pm_handshake)
            pm_scripts = sorted(n for n in members if n.startswith('.agents/skills/pane-management/scripts/'))
            self.assertEqual(len(pm_scripts), 20, pm_scripts)
            self.assertNotIn('.agents/skills/pane-management/scripts/report.sh', pm_scripts)
            self.assertNotIn('.agents/skills/pane-management/scripts/record-report.sh', pm_scripts)
            for rel in pm_scripts:
                self.assertEqual(zf.read('carik-vault/' + rel), (ROOT / rel).read_bytes(), rel)
                members.pop(rel)
            self.assertEqual([], [n for n in members if n.startswith('.agents/skills/pane-management/')])
            self.assertEqual(zf.read('carik-vault/.agents/SOUL.md'), (ROOT / '.agents/SOUL.md').read_bytes())
            members['.agents/SOUL.md'] = 'ee7807e56002d25c9585989fc9cd6fa0fc23a14479ea3b55f07c913b86f22538'
            self.assertEqual(
                zf.read('carik-vault/.agents/skills/CARIK-SKILLS-FORMAT.md'),
                (ROOT / 'work/build/carik-source/.agents/skills/CARIK-SKILLS-FORMAT.md').read_bytes(),
            )
            members['.agents/skills/CARIK-SKILLS-FORMAT.md'] = (
                'd79ddfd513caeba6e857e1ee9f2b8a34167ac37e81617d78b02d8baa73ebb429'
            )
            self.assertEqual(['.agents/hooks/checks/'], [n for n in members if n.startswith('.agents/hooks/checks')],
                             'factory incident checks never ship; only the empty owner check store does')
            self.assertEqual(members.pop('.agents/hooks/checks/'), hashlib.sha256(b'').hexdigest())
            self.assertEqual(
                zf.read('carik-vault/.agents/skills/orient/SKILL.md'),
                (ROOT / 'work/build/carik-source/.agents/skills/orient/SKILL.md').read_bytes(),
            )
            members['.agents/skills/orient/SKILL.md'] = (
                'c362aaf4b070b321c6a64b52b6f20c9270a4210c8bc6e5f15c57b3e57da007dd'
            )
            self.assertEqual(
                zf.read('carik-vault/.agents/commands/orient.md'),
                (ROOT / 'work/build/carik-source/.agents/commands/orient.md').read_bytes(),
            )
            members['.agents/commands/orient.md'] = (
                '17c5c1024ccd72cc04b7e8d5c2efd4bbdae670dc3cd37c052d32e6f392b47528'
            )
            # v1.3.0 goal skills rename (carik-guided-goal -> guided-goal), retirement (goal -> brave),
            # and Adaptive TODO update to split-task/SKILL.md.
            self.assertNotIn('.agents/skills/goal/', members)
            self.assertNotIn('.agents/skills/goal/SKILL.md', members)
            members['.agents/skills/goal/'] = 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855'
            members['.agents/skills/goal/SKILL.md'] = (
                '4ee995ff841808faff4a5a409bd1b2d56875acdbf0cf9c81b143efbf8a5bad4c'
            )
            self.assertNotIn('.agents/skills/carik-guided-goal/', members)
            self.assertNotIn('.agents/skills/carik-guided-goal/SKILL.md', members)
            self.assertEqual(
                members.pop('.agents/skills/guided-goal/'),
                'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855',
            )
            self.assertEqual(
                zf.read('carik-vault/.agents/skills/guided-goal/SKILL.md'),
                (ROOT / '.agents/skills/guided-goal/SKILL.md').read_bytes(),
            )
            members.pop('.agents/skills/guided-goal/SKILL.md')
            members['.agents/skills/carik-guided-goal/'] = (
                'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855'
            )
            members['.agents/skills/carik-guided-goal/SKILL.md'] = (
                'f1b9765b0b907882c196a4cd08219e6a6621fd0b5ec9751854b44034897f2baf'
            )
            self.assertEqual(
                zf.read('carik-vault/.agents/skills/split-task/SKILL.md'),
                (ROOT / '.agents/skills/split-task/SKILL.md').read_bytes(),
            )
            members['.agents/skills/split-task/SKILL.md'] = (
                'ab3e0c62bcb347b3766789393c59cb0f97c3e02217e2b7ae2e3cf6dd498e0a08'
            )
            v1_3_1_kw_controls = {
                '.agents/skills/id-prose/scripts/check_sentences.py': (
                    '.agents/skills/id-prose/scripts/check_sentences.py',
                    'f473a32e06d241eba9bf80cf8a413c053d8c66128ff640af50c07a2eb4249828',
                ),
                '.agents/skills/id-prose/scripts/prose_language_lint.py': (
                    '.agents/skills/id-prose/scripts/prose_language_lint.py',
                    '81179f817a3a9c449315f47e31c429f515d412a3deff87013f71c7e0f748c306',
                ),
            }
            for name, (src_rel, pre_change_digest) in v1_3_1_kw_controls.items():
                self.assertIn(name, members)
                self.assertEqual(zf.read('carik-vault/' + name), (ROOT / src_rel).read_bytes(), name)
                members[name] = pre_change_digest
            for name, digest in old_hashes.items():
                self.assertIn(name, members)
                self.assertNotEqual(members[name], digest, f'Missing Route A change: {name}')
                canonical = name.startswith(('.agents/skills/harness-aware/', 'scripts/')) or name in {
                    '.agents/skills/handoff/SKILL.md', '.agents/skills/remember/SKILL.md',
                }
                src = ROOT / name if canonical else ROOT / 'work/build/carik-source' / name
                self.assertEqual(zf.read('carik-vault/' + name), src.read_bytes(), name)
                members[name] = digest
            self.assertEqual(hashlib.sha256(json.dumps(members, sort_keys=True).encode()).hexdigest(),
                             'f03a740b5c24adacaa8ea999340f603a8142b48c7ea907c18ad92771a666a784',
                             'Unexpected changed, added or removed member outside Route A')
            self.assertEqual(
                zf.read("carik-vault/.claude/settings.json"),
                (ROOT / "work/build/carik-source/.claude/settings.json").read_bytes(),
            )
            self.assertEqual(
                zf.read("carik-vault/.agents/skills/update-carik/scripts/update_carik.py"),
                pinned_src.read_bytes(),
            )

    def test_sterility_guards_catch_skill_eval_and_relai_payloads(self) -> None:
        self.assertIn("skill-eval", FORBIDDEN_TOKENS)
        self.assertIn("agent-eval-loop", FORBIDDEN_TOKENS)
        for token in (b"skill-eval", b"agent-eval-loop", b"relai"):
            self.assertIn(token, FORBIDDEN_HOST_TOOL_BYTES)
        synthetic_cases = (
            ("carik-vault/.agents/skills/skill-eval/SKILL.md", b"# skill-eval\n", b"skill-eval"),
            ("carik-vault/.agents/skills/CARIK-SKILLS-FORMAT.md", b"Run skill-eval before editing.\n", b"skill-eval"),
            ("carik-vault/.agents/skills/create-carik-skill/SKILL.md", b"Use Agent-Eval-Loop for testing.\n", b"agent-eval-loop"),
            ("carik-vault/AGENTS.md", b"Optional RelAI benchmark helper.\n", b"relai"),
        )
        for member, payload, expected_tok in synthetic_cases:
            with self.subTest(member=member, expected_tok=expected_tok):
                raw_lower = sterility_content(member, payload)
                matched = [tok for tok in FORBIDDEN_HOST_TOOL_BYTES if tok in raw_lower]
                self.assertIn(expected_tok, matched)
        clean_lower = sterility_content(
            "carik-vault/.agents/skills/CARIK-SKILLS-FORMAT.md",
            b"Freeze pass cases and negative controls before revising a skill.\n",
        )
        for tok in FORBIDDEN_HOST_TOOL_BYTES:
            self.assertNotIn(tok, clean_lower)

    def test_release_zip_has_zero_numeric_confidence_gates_or_dangling_inc_0027(self) -> None:
        self._run_assemble()
        thresh_pat = re.compile(r"(>95%|>98%|≤95%|<=95%|95\s*persen|98\s*persen|~70%|Confidence:\s*NN%)", re.I)
        with zipfile.ZipFile(ZIP_OUT, "r") as zf:
            for name in zf.namelist():
                if name.endswith("/") or name.endswith(".py"):
                    continue
                text = zf.read(name).decode("utf-8", errors="replace")
                self.assertIsNone(thresh_pat.search(text), f"Uncalibrated confidence gate leaked into {name}")
                self.assertNotIn("INC-0027", text, f"Dangling factory incident INC-0027 leaked into {name}")

    def test_debt_0011_public_ontology_guards_and_r3_l1_pin(self) -> None:
        sys.path.insert(0, str(ROOT / "scripts"))
        try:
            import assemble_carik as ac
            import spawn_vault as sv
            import ontology_check as oc
        finally:
            sys.path.pop(0)

        for seeded_rel in (
            ".agents/ontology/private/owner.yaml",
            ".agents/ontology/workspace/local.yaml",
            ".agents/ontology/custom.yaml",
            ".agents/ontology/system/harness/NOTES.md",
        ):
            with self.subTest(seeded=seeded_rel):
                with tempfile.TemporaryDirectory() as tmp:
                    tmp_p = Path(tmp)
                    stage = tmp_p / "stage"
                    stage.mkdir()
                    seeded = stage / seeded_rel
                    seeded.parent.mkdir(parents=True, exist_ok=True)
                    seeded.write_text("schema_version: 1\n", encoding="utf-8")
                    zip_p = tmp_p / "leak.zip"
                    ac._build_deterministic_zip(stage, zip_p, "carik-vault", (2026, 12, 2, 0, 0, 0))
                    with self.assertRaisesRegex(ValueError, "Ontology"):
                        ac._verify_zip(zip_p, stage, "carik-vault")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = Path(tmp)
            stage = tmp_p / "stage-ok"
            for ok_rel, content in (
                (".agents/ontology/README.md", "# Ontology\n"),
                (".agents/ontology/system/harness/capabilities.yaml", "schema_version: 1\n"),
                (".agents/ontology/system/skills/catalog.yaml", "schema_version: 1\n"),
            ):
                p = stage / ok_rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(content, encoding="utf-8")
            zip_p = tmp_p / "ok.zip"
            ac._build_deterministic_zip(stage, zip_p, "carik-vault", (2026, 12, 2, 0, 0, 0))
            ac._verify_zip(zip_p, stage, "carik-vault")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".agents/skills/harness-aware").mkdir(parents=True)
            (root / ".agents/skills/harness-aware/SKILL.md").write_text("# H\n\n## Procedure\n\nOk.\n", encoding="utf-8")
            (root / "docs/design").mkdir(parents=True)
            (root / "docs/design/2026-12-27-demo.md").write_text("# D\n\n## Update History\n\n- Approved\n", encoding="utf-8")
            raw = (
                "schema_version: 1\n"
                "domain: harness\n"
                "scope: sys\n"
                "entities:\n"
                "  - id: sys:harness:capability:pin\n"
                "    kind: capability\n"
                "    name: Pin\n"
                "    provenance: owner_statement\n"
                '    review_status: "approved"\n'
                "    anchors:\n"
                '      - path: ".agents/skills/harness-aware/SKILL.md"\n'
                '        heading: "Procedure"\n'
                "    approval_evidence:\n"
                '      - path: "docs/design/2026-12-27-demo.md"\n'
                '        heading: "Update History"\n'
            )
            proj_text, omitted = sv.project_sys_ontology_yaml(raw, root, target_profile="public")
            self.assertIsNotNone(proj_text)
            self.assertEqual(omitted, [])
            assert proj_text is not None
            f_rec = oc.parse_ontology_yaml(raw)["entities"][0]
            c_rec = oc.parse_ontology_yaml(proj_text)["entities"][0]
            self.assertEqual(
                c_rec["approval_evidence"],
                [{"path": ".agents/carik-release.json", "symbol": "release_digest"}],
            )
            f_rec.pop("approval_evidence")
            c_rec.pop("approval_evidence")
            self.assertEqual(f_rec, c_rec)

    def test_stage2_oq2_public_zip_ontology_promotion_sterility_and_bidirectional_triggers(self) -> None:
        sys.path.insert(0, str(ROOT / "scripts"))
        try:
            import ontology_check as oc
        finally:
            sys.path.pop(0)

        self._run_assemble()
        with zipfile.ZipFile(ZIP_OUT, "r") as zf:
            names = set(zf.namelist())
            expected_members = (
                "carik-vault/.agents/ontology/README.md",
                "carik-vault/.agents/ontology/system/governance/rules.yaml",
                "carik-vault/.agents/ontology/system/governance/links.yaml",
                "carik-vault/.agents/ontology/system/harness/capabilities.yaml",
                "carik-vault/.agents/ontology/system/harness/interfaces.yaml",
                "carik-vault/.agents/ontology/system/harness/links.yaml",
                "carik-vault/.agents/ontology/system/harness/assessments.yaml",
                "carik-vault/.agents/ontology/system/skills/catalog.yaml",
                "carik-vault/.agents/ontology/system/skills/links.yaml",
            )
            for member in expected_members:
                self.assertIn(member, names, f"Missing promoted OQ2 ontology member: {member}")
            self.assertEqual(
                zf.read("carik-vault/.agents/ontology/README.md"),
                (ROOT / "work/build/carik-source/.agents/ontology/README.md").read_bytes(),
            )
            self.assertIn("carik-vault/.agents/ontology/system/skills/retired.yaml", names)
            shipped_retired_doc = oc.parse_ontology_yaml(
                zf.read("carik-vault/.agents/ontology/system/skills/retired.yaml").decode("utf-8")
            )
            self.assertEqual(
                {e["id"] for e in shipped_retired_doc.get("entities", [])},
                {"sys:skills:skill:carik-guided-goal", "sys:skills:skill:goal"},
            )
            self.assertEqual(
                {lk["id"] for lk in shipped_retired_doc.get("links", [])},
                {"sys:skills:link:guided-goal-replaces-carik-guided-goal", "sys:skills:link:brave-replaces-goal"},
            )
            for bad_prefix in (
                "carik-vault/.agents/ontology/private/",
                "carik-vault/.agents/ontology/workspace/",
                "carik-vault/.agents/index/",
            ):
                self.assertEqual([], [n for n in names if n.casefold().startswith(bad_prefix)])
            self.assertEqual([], [n for n in names if ".sqlite" in n.casefold() or "fts5_index" in n.casefold()])

            meta = json.loads(zf.read("carik-vault/.agents/carik-release.json").decode("utf-8"))
            self.assertIn(".agents/ontology/README.md", meta["upstream_owned_paths"])
            self.assertIn(".agents/ontology/system/", meta["upstream_owned_paths"])
            for prot in (".agents/ontology/workspace/", ".agents/ontology/private/", ".agents/harness/", ".agents/agent-identity.md", ".agents/index/"):
                self.assertIn(prot, meta["protected_user_paths"])

            with tempfile.TemporaryDirectory() as tmp:
                zf.extractall(tmp)
                extracted = Path(tmp) / "carik-vault"
                res = subprocess.run(
                    [sys.executable, "-B", str(ROOT / "scripts/ontology_check.py"), "--vault", str(extracted), "--mode", "child", "--json"],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
                payload = json.loads(res.stdout)
                self.assertEqual(payload["files_checked"], 9, payload)
                self.assertEqual(payload["class_c_count"], 0, payload)
                self.assertEqual(payload["class_b_count"], 0, payload)

                recs = oc.load_ontology_records(extracted)
                skill_recs = [r for r in recs if str(r.get("id", "")).startswith("sys:skills:skill:")]
                active_skill_recs = [r for r in skill_recs if r.get("review_status") != "retired"]
                retired_skill_recs = [r for r in skill_recs if r.get("review_status") == "retired"]
                self.assertEqual(len(active_skill_recs), 43)
                self.assertEqual(len(retired_skill_recs), 2)

                gov_rules_doc = oc.parse_ontology_yaml(
                    (extracted / ".agents/ontology/system/governance/rules.yaml").read_text(encoding="utf-8")
                )
                gov_links_doc = oc.parse_ontology_yaml(
                    (extracted / ".agents/ontology/system/governance/links.yaml").read_text(encoding="utf-8")
                )
                factory_gov_rules = oc.parse_ontology_yaml(
                    (ROOT / ".agents/ontology/system/governance/rules.yaml").read_text(encoding="utf-8")
                )
                factory_by_id = {e["id"]: e for e in factory_gov_rules["entities"]}
                self.assertEqual(len(gov_rules_doc["entities"]), 17)
                self.assertEqual(len(gov_rules_doc["metrics"]), 1)
                self.assertEqual(len(gov_links_doc["links"]), 9)
                approved_recs = [r for r in recs if r.get("review_status") == "approved"]
                expected_charter_ids = {
                    "sys:governance:rule:charter-file-over-app",
                    "sys:governance:rule:charter-reasoning-over-mechanic",
                    "sys:governance:rule:charter-creative-sovereignty",
                }
                self.assertEqual({r["id"] for r in approved_recs}, expected_charter_ids)
                for pub_ent in gov_rules_doc["entities"]:
                    if pub_ent["id"] in expected_charter_ids:
                        self.assertEqual(pub_ent, factory_by_id[pub_ent["id"]])
                    self.assertFalse(pub_ent["id"].startswith("sys:governance:rule:creative-law-"))
                    self.assertNotIn("engineering", pub_ent["id"])
                for gov_rel in (
                    "carik-vault/.agents/ontology/system/governance/rules.yaml",
                    "carik-vault/.agents/ontology/system/governance/links.yaml",
                    "carik-vault/.agents/ontology/README.md",
                ):
                    raw_bytes = zf.read(gov_rel)
                    raw_lower = raw_bytes.decode("utf-8").lower()
                    for tok in FORBIDDEN_TOKENS:
                        self.assertNotIn(tok.lower(), raw_lower, (gov_rel, tok))
                    for btok in FORBIDDEN_HOST_TOOL_BYTES:
                        self.assertNotIn(btok, raw_bytes.lower(), (gov_rel, btok))

                shipped_readme = zf.read("carik-vault/.agents/ontology/README.md").decode("utf-8")
                for required_tok in (
                    "TC-M1",
                    "TC-P1",
                    "TC-R1",
                    "TC-X5",
                    "TC-D1",
                    ".gitignore",
                    "DEFAULT_PROTECTED_USER_PATHS",
                    "D2 anchor containment",
                    "include_private=False",
                    ".agents/ontology/workspace/memory/",
                    ".agents/ontology/workspace/project/",
                    ".agents/ontology/workspace/research/",
                    ".agents/ontology/workspace/domain/",
                    ".agents/ontology/private/owner.yaml",
                ):
                    self.assertIn(required_tok, shipped_readme, required_tok)
                for forbidden_ref in ("scripts/ontology_check.py", "app-build"):
                    self.assertNotIn(forbidden_ref, shipped_readme.lower(), forbidden_ref)

                expected_pub_line_hints = {
                    "sys:governance:link:behavioral-governance-requires-confidence": 82,
                    "sys:governance:link:behavioral-governance-requires-anti-sycophancy": 82,
                    "sys:governance:link:behavioral-governance-requires-recommend": 82,
                    "sys:governance:link:bootstrap-reading-order-requires-orient": 51,
                    "sys:governance:link:continuity-requires-bootstrap": 43,
                    "sys:governance:link:continuity-requires-remember": 41,
                    "sys:governance:link:continuity-requires-session-log": 42,
                    "sys:governance:link:delegation-tier-constrains-pane-management": 63,
                    "sys:governance:link:delegation-tier-constrains-subagents-management": 63,
                }
                actual_pub_line_hints = {
                    lk["id"]: lk["evidence"][0]["line_hint"] for lk in gov_links_doc["links"]
                }
                self.assertEqual(actual_pub_line_hints, expected_pub_line_hints)

                def extract_desc(path: Path) -> str:
                    text = path.read_text(encoding="utf-8")
                    _, fm, _ = text.split("---", 2)
                    lines = fm.splitlines()
                    collecting = False
                    parts: list[str] = []
                    for line in lines:
                        if line.startswith("description:"):
                            val = line.split(":", 1)[1].strip()
                            if val in (">-", ">", "|-", "|"):
                                collecting = True
                            else:
                                return val.strip("'\"")
                        elif collecting:
                            if line.startswith("  ") or line.startswith("\t"):
                                parts.append(line.strip())
                            elif line.strip():
                                break
                    return " ".join(parts)

                for rec in active_skill_recs:
                    slug = str(rec["id"]).split(":")[-1]
                    shipped_desc = extract_desc(extracted / ".agents/skills" / slug / "SKILL.md")
                    factory_desc = extract_desc(ROOT / ".agents/skills" / slug / "SKILL.md")
                    triggers = rec.get("triggers", [])
                    assert isinstance(triggers, list)
                    for trig in triggers:
                        self.assertIn(trig, shipped_desc, f"Shipped trigger mismatch for {slug}: {trig!r}")
                        self.assertIn(trig, factory_desc, f"Factory trigger mismatch for {slug}: {trig!r}")

    def test_verify_zip_rejects_index_cache_leak(self) -> None:
        ac = self._import_assembler()
        for seeded_rel in (
            ".agents/index/vault-fts5.sqlite",
            ".agents/index/owner-private-fts5.sqlite",
            ".agents/Index/owner-private-paths.json",
        ):
            with self.subTest(seeded=seeded_rel):
                with tempfile.TemporaryDirectory() as tmp:
                    tmp_p = Path(tmp)
                    stage = tmp_p / "stage"
                    stage.mkdir()
                    seeded = stage / seeded_rel
                    seeded.parent.mkdir(parents=True, exist_ok=True)
                    seeded.write_bytes(b"SQLite format 3\x00leak")
                    zip_p = tmp_p / "leak.zip"
                    ac._build_deterministic_zip(stage, zip_p, "carik-vault", (2026, 12, 2, 0, 0, 0))
                    with self.assertRaisesRegex(ValueError, "index"):
                        ac._verify_zip(zip_p, stage, "carik-vault")

    def test_verify_zip_rejects_agent_identity_leak(self) -> None:
        sys.path.insert(0, str(ROOT / "scripts"))
        try:
            import assemble_carik as ac
        finally:
            sys.path.pop(0)
        for seeded_rel in (".agents/agent-identity.md", ".agents/Agent-Identity.md"):
            with self.subTest(seeded=seeded_rel):
                with tempfile.TemporaryDirectory() as tmp:
                    tmp_p = Path(tmp)
                    stage = tmp_p / "stage"
                    stage.mkdir()
                    seeded = stage / seeded_rel
                    seeded.parent.mkdir(parents=True, exist_ok=True)
                    seeded.write_text("---\ntype: agent-identity\n---\n", encoding="utf-8")
                    zip_p = tmp_p / "leak.zip"
                    ac._build_deterministic_zip(stage, zip_p, "carik-vault", (2026, 12, 2, 0, 0, 0))
                    with self.assertRaisesRegex(ValueError, "identity"):
                        ac._verify_zip(zip_p, stage, "carik-vault")

    def test_orient_and_harness_aware_unified_setup_contracts(self) -> None:
        pub_orient = ROOT / "work/build/carik-source/.agents/skills/orient/SKILL.md"
        orient_text = pub_orient.read_text(encoding="utf-8")
        orient_lines = orient_text.splitlines()
        self.assertEqual(orient_lines[8], "## Purpose")
        self.assertEqual(
            [l for l in orient_lines if l.startswith("## ")],
            ["## Purpose", "## Procedure", "## Rules & Boundaries", "## Output & Verification"],
        )
        self.assertIn("43 public skills", orient_text)
        self.assertNotIn("32 public skills", orient_text)
        self.assertIn("10 core files", orient_text)
        self.assertNotIn("9 core files", orient_text)
        for tok in (
            "Task 1",
            "Task 2",
            "Task 3",
            "Task 4",
            "Task 5",
            ".agents/agent-identity.md",
            ".agents/skills/harness-aware/SKILL.md",
            ".agents/skills/owner-persona/SKILL.md",
            "Agent Name",
            "Default Conversation Language",
            "Communication Tone & Greeting",
        ):
            self.assertIn(tok, orient_text, tok)
        raw_orient = sterility_content("carik-vault/.agents/skills/orient/SKILL.md", pub_orient.read_bytes())
        for tok in FORBIDDEN_HOST_TOOL_BYTES:
            self.assertNotIn(tok, raw_orient, tok)

        ha_path = ROOT / ".agents/skills/harness-aware/SKILL.md"
        ha_text = ha_path.read_text(encoding="utf-8")
        ha_lines = ha_text.splitlines()
        self.assertEqual(ha_lines[8], "## Purpose")
        self.assertIn("/orient", ha_lines[40])
        self.assertIn("Task 2", ha_lines[40])
        self.assertIn("a request to inspect is not consent to write", ha_text)
        raw_ha = sterility_content("carik-vault/.agents/skills/harness-aware/SKILL.md", ha_path.read_bytes())
        for tok in FORBIDDEN_HOST_TOOL_BYTES:
            self.assertNotIn(tok, raw_ha, tok)

    def test_v1_3_0_goal_skills_adaptive_todo_and_retired_digests_contracts(self) -> None:
        self._run_assemble()
        ac = self._import_assembler()
        meta = json.loads((TARGET / ".agents/carik-release.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["retired_skills"], ["carik-guided-goal", "goal"])
        self.assertEqual(set(meta["retired_skill_digests"].keys()), {"carik-guided-goal", "goal"})
        self.assertEqual(ac.public_release_digest(TARGET, meta), meta["release_digest"])
        mutated = json.loads(json.dumps(meta))
        mutated["retired_skill_digests"]["goal"] = ["0" * 64]
        self.assertNotEqual(ac.public_release_digest(TARGET, mutated), meta["release_digest"])

        vendor_bans = ("update_steps", "TodoWrite", "update_plan", "TaskCreate", "TaskUpdate")
        for slug, token in (
            ("guided-goal", "### Adaptive TODO"),
            ("brave", "### Adaptive TODO"),
            ("define-goal", "### Adaptive TODO"),
            ("split-task", "built-in checklist/todo tool"),
        ):
            skill_p = TARGET / ".agents/skills" / slug / "SKILL.md"
            self.assertTrue(skill_p.is_file(), slug)
            text = skill_p.read_text(encoding="utf-8")
            self.assertIn(token, text, slug)
            for vb in vendor_bans:
                self.assertNotIn(vb, text, (slug, vb))
            raw = sterility_content(f"carik-vault/.agents/skills/{slug}/SKILL.md", skill_p.read_bytes())
            for ftok in FORBIDDEN_HOST_TOOL_BYTES:
                self.assertNotIn(ftok, raw, (slug, ftok))

    def test_v1_4_2_visible_progress(self) -> None:
        public = ROOT / 'work/build/carik-source'
        skills = Path('.agents/skills')
        shipped = {}
        for slug in ('brave', 'define-goal', 'guided-goal', 'split-task'):
            rel = skills / slug / 'SKILL.md'
            shipped[rel] = (public if slug == 'define-goal' else ROOT) / rel
        for path in [*shipped.values(), ROOT / skills / 'define-goal/SKILL.md']:
            with self.subTest(skill=path):
                text = path.read_text(encoding='utf-8')
                self.assertEqual(re.findall(r'^## (.+)$', text, re.M),
                                 ['Purpose', 'Procedure', 'Rules & Boundaries', 'Output & Verification'])
                procedure = text.split('## Procedure')[1].split('## Rules & Boundaries')[0]
                for phrase in ('### Adaptive TODO', 'Progress: D/N done', '[ ]', '[-]', '[x]', '[!]',
                               'all steps in chat', 'start', 'block', 'resume', 'final summary', 'mirror'):
                    self.assertIn(phrase, procedure, path)
                self.assertIn('snapshot', text.split('## Output & Verification')[1])

        for path, line in ((ROOT / 'AGENTS.md', 40), (public / 'AGENTS.md', 82),
                           (ROOT / 'profiles/app-build/templates/AGENTS.md', 55)):
            with self.subTest(reminder=path):
                self.assertTrue(path.read_text(encoding='utf-8').splitlines()[line - 1].endswith(
                    'For an approved Adaptive TODO, show the count and all steps in chat at start, every '
                    'transition, blocker, resumption and final summary, and sync the built-in checklist if available.'))

        examples = skills / 'define-goal/references/examples.md'
        shipped[examples] = ROOT / examples
        with self.subTest(lifecycle=examples):
            text = shipped[examples].read_text(encoding='utf-8')
            snapshots = text.split('\n### Adaptive TODO\n')[1:]
            states = ('   ', '-  ', 'x- ', 'x! ', 'x- ', 'xx-', 'xxx')
            self.assertEqual(len(snapshots), len(states))
            for snapshot, state in zip(snapshots, states):
                rows = snapshot.split('\n')
                self.assertEqual(rows[0], f'Progress: {state.count("x")}/3 done')
                labels = ['Read the figures', 'Compare the periods', 'Write the note']
                if '!' in state:
                    labels[1] += ' (missing comparison period)'
                self.assertEqual(rows[1:4], [f'- [{m}] {label}' for m, label in zip(state, labels)])
                self.assertIn(rows[4], ('', '```'))
            for phrase in ('Without a mirror', 'hold the original at `2/3`', 'Only after approval show `2/4`'):
                self.assertIn(phrase, text)

        vendor = (b'update_steps', b'todowrite', b'update_plan', b'taskcreate', b'taskupdate')
        self._run_assemble()
        with tempfile.TemporaryDirectory(dir=TARGET) as tmp:
            plugin = Path(tmp) / 'plugin.zip'
            subprocess.run([sys.executable, '-B', 'scripts/sync-skills.py', '--build-claude-plugin',
                            str(plugin), '--skill-set', 'public'], cwd=ROOT, check=True)
            for archive, prefix in ((ZIP_OUT, 'carik-vault/.agents/'), (plugin, '')):
                with self.subTest(archive=archive), zipfile.ZipFile(archive) as zf:
                    for rel, path in shipped.items():
                        member = prefix + rel.relative_to('.agents').as_posix()
                        self.assertEqual(zf.read(member), path.read_bytes(), member)
                    for member in zf.namelist():
                        if not member.startswith(prefix + 'skills/'):
                            continue
                        raw = sterility_content('.agents/' + member.removeprefix(prefix), zf.read(member))
                        for banned in FORBIDDEN_HOST_TOOL_BYTES + vendor:
                            self.assertNotIn(banned, raw, (member, banned))

    def test_v1_3_1_kw_controls_contracts_sterility_and_bypass(self) -> None:
        import importlib.util

        self._run_assemble()
        touched_shipped = (
            ".agents/skills/define-goal/SKILL.md",
            ".agents/skills/define-goal/references/examples.md",
            ".agents/skills/guided-goal/SKILL.md",
            ".agents/skills/confidence/SKILL.md",
            ".agents/skills/brave/SKILL.md",
            ".agents/skills/id-prose/SKILL.md",
            ".agents/skills/id-prose/scripts/check_sentences.py",
            ".agents/skills/id-prose/scripts/prose_language_lint.py",
            ".agents/skills/id-prose/scripts/fact_diff.py",
        )
        factory_only_bans = (
            "goal-contract-gate.py",
            ".agents/Indonesian-Logic-Language.md",
            "scripts/prose_style_audit.py",
        )
        vendor_bans = ("update_steps", "TodoWrite", "update_plan", "TaskCreate", "TaskUpdate")

        with zipfile.ZipFile(ZIP_OUT, "r") as zf:
            for rel in touched_shipped:
                target_bytes = (TARGET / rel).read_bytes()
                zip_bytes = zf.read("carik-vault/" + rel)
                self.assertEqual(target_bytes, zip_bytes, rel)
                text = target_bytes.decode("utf-8")
                for banned in factory_only_bans:
                    self.assertNotIn(banned, text, (rel, banned))
                raw = sterility_content("carik-vault/" + rel, target_bytes)
                for ftok in FORBIDDEN_HOST_TOOL_BYTES:
                    self.assertNotIn(ftok, raw, (rel, ftok))

        for rel in (
            ".agents/skills/define-goal/SKILL.md",
            ".agents/skills/guided-goal/SKILL.md",
            ".agents/skills/confidence/SKILL.md",
            ".agents/skills/brave/SKILL.md",
        ):
            text = (TARGET / rel).read_text(encoding="utf-8")
            for vb in vendor_bans:
                self.assertNotIn(vb, text, (rel, vb))

        # Split verification A: portable Knowledge Work schema (no runnable shell Evaluator required)
        five_labels = ("Objective", "Completion condition", "Evaluator", "Out of scope", "Ultimate goal")
        for rel in (
            ".agents/skills/define-goal/SKILL.md",
            ".agents/skills/guided-goal/SKILL.md",
        ):
            text = (TARGET / rel).read_text(encoding="utf-8")
            self.assertIsNone(re.search(r"^## Goal\s*$", text, re.M), rel)
            for label in five_labels:
                self.assertIn(label, text, (rel, label))

        ex_text = (TARGET / ".agents/skills/define-goal/references/examples.md").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"^## Goal\s*$", ex_text, re.M))
        blocks = re.findall(r"```markdown\n(## Goal Contract\n.*?)```", ex_text, re.S)
        self.assertEqual(len(blocks), 5)
        for idx in (1, 2, 4):
            self.assertIsNone(re.search(r"^## Goal\s*$", blocks[idx], re.M), idx)
            for label in five_labels:
                self.assertIn(f"- **{label}:**", blocks[idx], (idx, label))
        self.assertIn("body_plain_v1", blocks[4])
        self.assertIn("no-mention", blocks[4])

        # Split verification B: factory runnable-command gate parser via goal-contract-gate.py
        g_spec = importlib.util.spec_from_file_location("gcg", ROOT / ".agents/hooks/goal-contract-gate.py")
        assert g_spec is not None and g_spec.loader is not None
        gcg = importlib.util.module_from_spec(g_spec)
        g_spec.loader.exec_module(gcg)
        for idx in (0, 3):
            fields = gcg._extract_contract_fields(blocks[idx])
            self.assertTrue(gcg._evaluator_is_runnable_command(fields["evaluator"]), idx)
        bad_6th = blocks[0].replace("- **Out of scope:**", "- **Extra label:** stray\n- **Out of scope:**")
        self.assertFalse(gcg._evaluator_is_runnable_command(gcg._extract_contract_fields(bad_6th)["evaluator"]))

        # app-build non-prose bypass check via spawn_vault.profile_skills()
        sys.path.insert(0, str(ROOT / "scripts"))
        try:
            import spawn_vault as sv
        finally:
            sys.path.pop(0)
        app_manifest, _digests = sv.profile_skills(ROOT, "app-build")
        self.assertIn("confidence", app_manifest["harness_owned"])
        self.assertIn("brave", app_manifest["harness_owned"])
        for rel in (".agents/skills/confidence/SKILL.md", ".agents/skills/brave/SKILL.md"):
            text = (ROOT / rel).read_text(encoding="utf-8")
            low = text.lower()
            for req in (
                "post-draft mechanical verification",
                "saved prose file",
                "exempt",
                "source code",
                "scripts",
                "test logs",
                "runtime verification commands",
                "casual chat q&a",
                "unverified",
                "fact_diff.py",
                "headings",
                "tables",
                "blockquotes",
            ):
                self.assertIn(req, low, (rel, req))
            self.assertNotIn("plain-language", low, rel)
            self.assertNotIn("stop once answered", low, rel)


class TestSpawnVaultPersonaProtection(unittest.TestCase):
    def test_persona_is_excluded_case_insensitively(self) -> None:
        sys.path.insert(0, str(ROOT / "scripts"))
        try:
            import spawn_vault as sv
        finally:
            sys.path.pop(0)
        spellings = ("PERSONA-PEMILIK.md", "persona-pemilik.md", "Persona-Pemilik.md")
        allowed = ("AGENTS.md", "WORKFLOW.md", "SKILL.md")
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "src"
            dst = Path(tmp) / "dst"
            src.mkdir()
            for name in (*spellings, *allowed):
                (src / name).write_text("content", encoding="utf-8")
            names: list[str] = [*spellings, *allowed]
            ignored = sv.COPY_IGNORE(str(src), names)
            for spelling in spellings:
                with self.subTest(spelling=spelling):
                    self.assertIn(spelling, ignored)
            for name in allowed:
                with self.subTest(allowed=name):
                    self.assertNotIn(name, ignored)
            shutil.copytree(src, dst, ignore=sv.COPY_IGNORE)
            copied_names = {p.name for p in dst.iterdir()}
            for spelling in spellings:
                self.assertNotIn(spelling, copied_names)
            for name in allowed:
                self.assertIn(name, copied_names)


if __name__ == "__main__":
    unittest.main()
