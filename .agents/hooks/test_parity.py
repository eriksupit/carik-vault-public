#!/usr/bin/env python3
"""Tests for the four-runtime parity judge."""
from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
RUNTIMES = ("claude", "codex", "antigravity", "deepseek")
CLASS_C = {"vault-boundary-guard.py", "git-scope-guard.py"}
WIRING = (
    ".claude/settings.json",
    ".codex/hooks.json",
    ".agents/hooks/antigravity-adapter.py",
    ".agents/hooks/deepseek-adapter.py",
)


def load(name):
    spec = importlib.util.spec_from_file_location(name, HERE / "lib" / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def snapshot(**extra):
    """Every runtime dispatches the Class C guards plus its named extras."""
    return {r: CLASS_C | set(extra.get(r, ())) for r in RUNTIMES}


def live_exemptions():
    return json.loads((HERE / "parity-exemptions.json").read_text(encoding="utf-8"))["hooks"]


class FitHookPreservationTest(unittest.TestCase):
    @staticmethod
    def entries(config):
        events = config.get('hooks', config.get('vault-governance'))
        for event, groups in events.items():
            if not isinstance(groups, list):
                continue
            for group in groups:
                for hook in group.get('hooks', [group]):
                    yield (event.encode(), group.get('matcher', '').encode(), hook['command'].encode())

    def assert_preserved(self, before, after):
        remaining = iter(self.entries(after))
        for entry in self.entries(before):
            self.assertIn(entry, remaining)

    def test_additive_fit_preserves_existing_hooks_in_both_profiles(self):
        for root in (ROOT, ROOT / 'work/build/carik-source'):
            for name in ('.claude/settings.json', '.codex/hooks.json', '.agents/hooks.json'):
                with self.subTest(path=root / name):
                    raw = (root / name).read_bytes()
                    before, after = json.loads(raw), json.loads(raw)
                    self.assertTrue(list(self.entries(before)))
                    events = after.get('hooks', after.get('vault-governance'))
                    events['PreToolUse'].append({'matcher': 'Read', 'hooks': [
                        {'type': 'command', 'command': 'fixture-a'},
                        {'type': 'command', 'command': 'fixture-b'}]})
                    self.assert_preserved(before, json.loads(json.dumps(after)))
                    for mutation in ('event', 'matcher', 'command', 'reorder', 'delete'):
                        changed = json.loads(json.dumps(after))
                        target = changed.get('hooks', changed.get('vault-governance'))
                        group = target['PreToolUse'][-1]
                        if mutation == 'event':
                            target['Other'] = target.pop('PreToolUse')
                        elif mutation == 'matcher':
                            group['matcher'] += ' '
                        elif mutation == 'command':
                            group['hooks'][0]['command'] += ' '
                        elif mutation == 'reorder':
                            group['hooks'].reverse()
                        else:
                            group['hooks'].pop()
                        with self.assertRaises(AssertionError, msg=mutation):
                            self.assert_preserved(after, changed)


class ParityJudgeTest(unittest.TestCase):
    def setUp(self):
        self.parity = load("parity")

    def test_full_parity_yields_no_findings(self):
        snap = snapshot(**{r: {"incident-gate.py"} for r in RUNTIMES})
        self.assertEqual([], self.parity.findings(snap, exemptions={}))

    def test_undeclared_absence_is_a_finding(self):
        snap = snapshot(claude={"incident-gate.py"}, antigravity={"incident-gate.py"}, deepseek={"incident-gate.py"})
        found = self.parity.findings(snap, exemptions={})
        self.assertEqual(1, len(found))
        self.assertIn("incident-gate.py", found[0])
        self.assertIn("codex", found[0])

    def test_declared_exemption_suppresses_the_finding(self):
        exemptions = {"wire-skills.py": {"runtimes": ["claude"], "reason": "installer, not a gate"}}
        self.assertEqual([], self.parity.findings(snapshot(claude={"wire-skills.py"}), exemptions=exemptions))

    def test_exemption_without_a_reason_is_rejected(self):
        exemptions = {"wire-skills.py": {"runtimes": ["claude"], "reason": ""}}
        found = self.parity.findings(snapshot(claude={"wire-skills.py"}), exemptions=exemptions)
        self.assertEqual(1, len(found))
        self.assertIn("reason", found[0])
        self.assertIn("wire-skills.py", found[0])

    def test_exemption_narrower_than_reality_still_reports(self):
        exemptions = {"wire-skills.py": {"runtimes": ["claude"], "reason": "installer"}}
        snap = snapshot(claude={"wire-skills.py"}, codex={"wire-skills.py"})
        found = self.parity.findings(snap, exemptions=exemptions)
        self.assertEqual(1, len(found))
        self.assertIn("codex", found[0])
        self.assertIn("widen or remove", found[0])

    def test_exemption_broader_than_reality_is_reported(self):
        exemptions = {"wire-skills.py": {"runtimes": ["claude", "codex"], "reason": "installer"}}
        found = self.parity.findings(snapshot(claude={"wire-skills.py"}), exemptions=exemptions)
        self.assertEqual(1, len(found))
        self.assertIn("codex", found[0])
        self.assertIn("does not dispatch it", found[0])

    def test_exemption_both_narrower_and_broader_reports_both(self):
        exemptions = {"wire-skills.py": {"runtimes": ["codex"], "reason": "installer"}}
        found = self.parity.findings(snapshot(claude={"wire-skills.py"}), exemptions=exemptions)
        self.assertEqual(2, len(found))
        self.assertIn("claude", [f for f in found if "widen or remove" in f][0])
        self.assertIn("codex", [f for f in found if "narrow the exemption" in f][0])

    def test_malformed_exemptions_are_rejected(self):
        snap = snapshot(claude={"wire-skills.py"})
        for bad_rule in (
            None, "text", 42, ["claude"],
            {"runtimes": "claude", "reason": "installer"},
            {"runtimes": [123], "reason": "installer"},
        ):
            found = self.parity.findings(snap, exemptions={"wire-skills.py": bad_rule})
            self.assertEqual(1, len(found), f"bad_rule={bad_rule}")
            self.assertIn("malformed", found[0])

    def test_class_c_guard_removed_from_every_runtime_is_a_finding(self):
        snap = {r: {"git-scope-guard.py", "incident-gate.py"} for r in RUNTIMES}
        found = self.parity.findings(snap, exemptions={})
        self.assertEqual(1, len(found))
        self.assertIn("vault-boundary-guard.py", found[0])
        self.assertIn("mandatory", found[0])

    def test_exemption_cannot_waive_a_class_c_guard(self):
        snap = snapshot()
        snap["deepseek"].discard("git-scope-guard.py")
        exemptions = {"git-scope-guard.py": {"runtimes": ["claude", "codex", "antigravity"], "reason": "x"}}
        found = self.parity.findings(snap, exemptions=exemptions)
        self.assertEqual(1, len(found))
        self.assertIn("git-scope-guard.py", found[0])
        self.assertIn("deepseek", found[0])

    def test_live_vault_has_parity(self):
        snap = load("registry").runtime_hooks(ROOT)
        self.assertEqual([], self.parity.findings(snap, exemptions=live_exemptions()))

    def test_live_vault_negative_control_detects_removed_guard(self):
        broken = {r: set(h) for r, h in load("registry").runtime_hooks(ROOT).items()}
        broken["deepseek"].remove("vault-boundary-guard.py")
        found = self.parity.findings(broken, exemptions=live_exemptions())
        self.assertEqual(1, len(found))
        self.assertIn("vault-boundary-guard.py", found[0])
        self.assertIn("deepseek", found[0])


class ActivationIntegrationTest(unittest.TestCase):
    def verify_clone(self, files, old, new):
        """Rewrite `old` to `new` in the named files of a vault copy and run the verifier."""
        with tempfile.TemporaryDirectory() as tmp:
            clone = Path(tmp) / "vault"
            shutil.copytree(
                ROOT,
                clone,
                symlinks=True,
                ignore=shutil.ignore_patterns(".git", "__pycache__", "handoff", "raw-kb", "work"),
            )
            for rel in files:
                path = clone / rel
                path.write_text(path.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")
            return subprocess.run(
                [sys.executable, str(clone / "scripts" / "verify_activation.py"), str(clone)],
                capture_output=True,
                text=True,
            )

    def test_verifier_reports_a_parity_break(self):
        result = self.verify_clone([".agents/hooks/deepseek-adapter.py"], '"vault-boundary-guard.py"', '"incident-gate.py"')
        self.assertEqual(1, result.returncode, result.stdout + result.stderr)
        self.assertIn("vault-boundary-guard.py", result.stdout)
        self.assertIn("deepseek", result.stdout)

    def test_verifier_reports_class_c_guard_removed_from_every_runtime(self):
        # Swap for an existing hook so only the Class C rule, not a missing file, can fire.
        result = self.verify_clone(WIRING, "vault-boundary-guard.py", "frontmatter-reminder.py")
        self.assertEqual(1, result.returncode, result.stdout + result.stderr)
        self.assertIn("Class C guard vault-boundary-guard.py", result.stdout)

    def test_verifier_reports_missing_direct_form_target(self):
        result = self.verify_clone([".codex/hooks.json"], "direct incident-gate.py stop", "direct absent-gate.py stop")
        self.assertEqual(1, result.returncode, result.stdout + result.stderr)
        self.assertIn("absent-gate.py", result.stdout)


class RuntimeMediaCrossEntrypointParityTest(unittest.TestCase):
    """Assert identical allow/deny decisions for generate_image across VBG, AGA, PPT(agy), and PPT(claude)."""

    def _run_all(self, tool_name: str, args: object) -> dict[str, bool]:
        env = {"PYTHONDONTWRITEBYTECODE": "1", "PATH": "/usr/bin:/bin", "HOME": str(Path.home())}
        vbg_hard = subprocess.run(
            [sys.executable, "-B", str(HERE / "vault-boundary-guard.py")],
            input=json.dumps({"tool_name": tool_name, "tool_input": args}),
            text=True, capture_output=True, cwd=ROOT, env=env, check=False,
        )
        vbg_int = subprocess.run(
            [sys.executable, "-B", str(HERE / "vault-boundary-guard.py"), "--interactive-approval", "--runtime=antigravity"],
            input=json.dumps({"tool_name": tool_name, "tool_input": args}),
            text=True, capture_output=True, cwd=ROOT, env=env, check=False,
        )
        aga = subprocess.run(
            [sys.executable, "-B", str(HERE / "antigravity-adapter.py"), "pre-tool"],
            input=json.dumps({"conversationId": "parity-test", "toolCall": {"name": tool_name, "args": args}}),
            text=True, capture_output=True, cwd=ROOT, env=env, check=False,
        )
        ppt_agy = subprocess.run(
            [sys.executable, "-B", str(HERE / "public-pretool.py")],
            input=json.dumps({"toolCall": {"name": tool_name, "args": args}}),
            text=True, capture_output=True, cwd=ROOT, env=env, check=False,
        )
        ppt_cc = subprocess.run(
            [sys.executable, "-B", str(HERE / "public-pretool.py")],
            input=json.dumps({"tool_name": tool_name, "tool_input": args}),
            text=True, capture_output=True, cwd=ROOT, env=env, check=False,
        )
        aga_allow = aga.returncode == 0 and json.loads(aga.stdout).get("decision") == "allow"
        ppt_agy_allow = ppt_agy.returncode == 0 and json.loads(ppt_agy.stdout).get("decision") == "allow"
        return {
            "vbg_hard": vbg_hard.returncode == 0,
            "vbg_int": vbg_int.returncode == 0,
            "aga": aga_allow,
            "ppt_agy": ppt_agy_allow,
            "ppt_cc": ppt_cc.returncode == 0,
        }

    def test_cross_entrypoint_parity_matrix(self):
        home = Path.home()
        cases = [
            ("valid text-only", "generate_image", {"Prompt": "clean vector icon", "ImageName": "icon_01"}, True),
            ("valid multi-ref", "generate_image", {"Prompt": "ref", "ImagePaths": ["work/a.png", str(home / ".gemini" / "antigravity" / "brain" / "c1" / "b.png")]}, True),
            ("bad ImageName list", "generate_image", {"Prompt": "hi", "ImageName": ["../x"]}, False),
            ("bad ImageName hidden", "generate_image", {"Prompt": "hi", "ImageName": ".env"}, False),
            ("bad unknown key", "generate_image", {"Prompt": "hi", "OutputPath": "/tmp/a.png"}, False),
            ("bad ImagePaths sensitive case-alias", "generate_image", {"Prompt": "hi", "ImagePaths": [str(home / ".SSH" / "a.png")]}, False),
            ("bad non-dict list", "generate_image", ["x"], False),
            ("bad non-dict str", "generate_image", "x", False),
            ("bad non-dict null", "generate_image", None, False),
            ("unknown image_gen", "image_gen", {"Prompt": "hi"}, False),
        ]
        for label, tool_name, args, expected_allow in cases:
            outcomes = self._run_all(tool_name, args)
            for ep, allowed in outcomes.items():
                self.assertEqual(allowed, expected_allow, f"parity mismatch on {label} [{ep}]: {outcomes}")


class BrainLeaseGuardWiringTest(unittest.TestCase):
    """Pin existing Claude settings handlers/options and validate brain-lease-guard.py wiring & parity."""

    EXPECTED_MATCHER = "Agent|Task|Write|Edit|NotebookEdit|Bash"
    PINNED_EXISTING_HOOKS = {
        "SessionStart": [
            {
                "hooks": [
                    {
                        "type": "command",
                        "command": 'command -v python3 >/dev/null 2>&1 || exit 0; python3 "$CLAUDE_PROJECT_DIR/.agents/hooks/wire-skills.py"',
                    },
                    {
                        "type": "command",
                        "command": 'command -v python3 >/dev/null 2>&1 || exit 0; python3 "$CLAUDE_PROJECT_DIR/.agents/hooks/interview_session_hook.py" session-start claude-code',
                    },
                ]
            }
        ],
        "PreToolUse": [
            {
                "matcher": "Bash|Read|Write|Edit|Glob|Grep|NotebookEdit",
                "hooks": [
                    {
                        "type": "command",
                        "command": 'command -v python3 >/dev/null 2>&1 || exit 0; python3 "$CLAUDE_PROJECT_DIR/.agents/hooks/vault-boundary-guard.py" --interactive-approval --runtime=claude-code',
                    },
                    {
                        "type": "command",
                        "command": 'command -v python3 >/dev/null 2>&1 || exit 0; python3 "$CLAUDE_PROJECT_DIR/.agents/hooks/incident-gate.py"',
                    },
                ],
            },
            {
                "matcher": "Bash",
                "hooks": [
                    {
                        "type": "command",
                        "command": 'command -v python3 >/dev/null 2>&1 || exit 0; python3 "$CLAUDE_PROJECT_DIR/.agents/hooks/git-scope-guard.py"',
                    },
                    {
                        "type": "command",
                        "command": 'command -v python3 >/dev/null 2>&1 || exit 0; python3 "$CLAUDE_PROJECT_DIR/.agents/hooks/goal-contract-gate.py"',
                    },
                ],
            },
            {
                "matcher": "NotebookEdit",
                "hooks": [
                    {
                        "type": "command",
                        "command": 'command -v python3 >/dev/null 2>&1 || exit 0; python3 "$CLAUDE_PROJECT_DIR/.agents/hooks/goal-contract-gate.py"',
                    }
                ],
            },
            {
                "matcher": "MultiEdit",
                "hooks": [
                    {
                        "type": "command",
                        "command": 'command -v python3 >/dev/null 2>&1 || exit 0; python3 "$CLAUDE_PROJECT_DIR/.agents/hooks/goal-contract-gate.py"',
                    }
                ],
            },
            {
                "matcher": "Write|Edit",
                "hooks": [
                    {
                        "type": "command",
                        "command": 'command -v python3 >/dev/null 2>&1 || exit 0; python3 "$CLAUDE_PROJECT_DIR/.agents/hooks/goal-contract-gate.py"',
                    },
                    {
                        "type": "command",
                        "command": 'command -v python3 >/dev/null 2>&1 || exit 0; python3 "$CLAUDE_PROJECT_DIR/.agents/hooks/discussion-intake-gate.py"',
                    },
                    {
                        "type": "command",
                        "command": 'command -v python3 >/dev/null 2>&1 || exit 0; python3 "$CLAUDE_PROJECT_DIR/.agents/hooks/prose-language-gate.py"',
                    },
                    {
                        "type": "command",
                        "command": 'command -v python3 >/dev/null 2>&1 || exit 0; python3 "$CLAUDE_PROJECT_DIR/.agents/hooks/artifact-research-gate.py"',
                    },
                ],
            },
            {
                "matcher": "Skill",
                "hooks": [
                    {
                        "type": "command",
                        "command": 'command -v python3 >/dev/null 2>&1 || exit 0; python3 "$CLAUDE_PROJECT_DIR/.agents/hooks/skill-usage-recorder.py"',
                    }
                ],
            },
        ],
        "PostToolUse": [
            {
                "matcher": "Write|Edit",
                "hooks": [
                    {
                        "type": "command",
                        "command": 'command -v python3 >/dev/null 2>&1 || exit 0; python3 "$CLAUDE_PROJECT_DIR/.agents/hooks/frontmatter-reminder.py"',
                    },
                    {
                        "type": "command",
                        "command": 'command -v python3 >/dev/null 2>&1 || exit 0; python3 "$CLAUDE_PROJECT_DIR/.agents/hooks/artifact-preview-gate.py"',
                    },
                ],
            }
        ],
        "UserPromptSubmit": [
            {
                "hooks": [
                    {
                        "type": "command",
                        "command": 'command -v python3 >/dev/null 2>&1 || exit 0; python3 "$CLAUDE_PROJECT_DIR/.agents/hooks/governance-reminder.py"',
                    },
                    {
                        "type": "command",
                        "command": 'command -v python3 >/dev/null 2>&1 || exit 0; python3 "$CLAUDE_PROJECT_DIR/.agents/hooks/interview_session_hook.py" prompt claude-code',
                    },
                ]
            }
        ],
        "Stop": [
            {
                "hooks": [
                    {
                        "type": "command",
                        "command": 'command -v python3 >/dev/null 2>&1 || exit 0; python3 "$CLAUDE_PROJECT_DIR/.agents/hooks/incident-gate.py" stop',
                    },
                    {
                        "type": "command",
                        "command": 'command -v python3 >/dev/null 2>&1 || exit 0; python3 "$CLAUDE_PROJECT_DIR/.agents/hooks/interview_session_hook.py" verify claude-code',
                    },
                ]
            }
        ],
    }

    def _load_settings(self) -> dict:
        return json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))

    def _strip_lease_group(self, hooks: dict) -> tuple[dict, list[dict]]:
        stripped = {k: list(v) for k, v in hooks.items()}
        pre = stripped.get("PreToolUse", [])
        lease_groups = [g for g in pre if g.get("matcher") == self.EXPECTED_MATCHER]
        stripped["PreToolUse"] = [g for g in pre if g.get("matcher") != self.EXPECTED_MATCHER]
        return stripped, lease_groups

    def test_existing_claude_handlers_are_pinned_and_lease_matcher_present(self):
        data = self._load_settings()
        self.assertEqual(set(data.keys()), {"hooks"})
        hooks = data["hooks"]
        stripped, lease_groups = self._strip_lease_group(hooks)

        # Pin every existing handler group content and command option verbatim
        self.assertEqual(stripped, self.PINNED_EXISTING_HOOKS)

        # Negative control: mutating an existing handler command/option must break pinning
        mutated = json.loads(json.dumps(hooks))
        mutated["PreToolUse"][0]["hooks"][0]["command"] = mutated["PreToolUse"][0]["hooks"][0]["command"].replace(
            "--interactive-approval ", ""
        )
        mutated_stripped, _ = self._strip_lease_group(mutated)
        self.assertNotEqual(mutated_stripped, self.PINNED_EXISTING_HOOKS)

        # Validate dedicated lease matcher group
        self.assertEqual(len(lease_groups), 1)
        cmds = [h.get("command", "") for h in lease_groups[0].get("hooks", [])]
        self.assertEqual(len(cmds), 1)
        cmd = cmds[0]
        self.assertIn("brain-lease-guard.py", cmd)
        self.assertIn("command -v python3", cmd)
        self.assertIn("[ ! -L", cmd)
        self.assertIn("Stale session selector.", cmd)
        self.assertIn("brain-lease-guard: denied (fail-closed)", cmd)
        self.assertIn("exit 2", cmd)

    def test_parity_exemption_for_brain_lease_guard_is_declared(self):
        exemptions = live_exemptions()
        self.assertIn("brain-lease-guard.py", exemptions)
        entry = exemptions["brain-lease-guard.py"]
        self.assertEqual(entry.get("runtimes"), ["claude"])
        self.assertTrue(str(entry.get("reason") or "").strip())

    def test_negative_activation_missing_target_and_missing_exemption(self):
        with tempfile.TemporaryDirectory() as tmp:
            clone = Path(tmp) / "vault"
            shutil.copytree(
                ROOT,
                clone,
                symlinks=True,
                ignore=shutil.ignore_patterns(".git", "__pycache__", "handoff", "raw-kb", "work"),
            )
            settings_path = clone / ".claude" / "settings.json"
            orig_settings = settings_path.read_text(encoding="utf-8")
            self.assertIn("brain-lease-guard.py", orig_settings)

            # Missing command target
            settings_path.write_text(
                orig_settings.replace("brain-lease-guard.py", "missing-lease-guard.py"),
                encoding="utf-8",
            )
            res = subprocess.run(
                [sys.executable, "-B", str(clone / "scripts" / "verify_activation.py"), str(clone)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
            self.assertIn("missing-lease-guard.py", res.stdout)

            # Restore settings, remove exemption -> verify_activation fails
            settings_path.write_text(orig_settings, encoding="utf-8")
            ex_path = clone / ".agents" / "hooks" / "parity-exemptions.json"
            ex_data = json.loads(ex_path.read_text(encoding="utf-8"))
            ex_data["hooks"].pop("brain-lease-guard.py", None)
            ex_path.write_text(json.dumps(ex_data, indent=2) + "\n", encoding="utf-8")
            res2 = subprocess.run(
                [sys.executable, "-B", str(clone / "scripts" / "verify_activation.py"), str(clone)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res2.returncode, 1, res2.stdout + res2.stderr)
            self.assertIn("brain-lease-guard.py", res2.stdout)

            # Empty reason -> verify_activation fails
            ex_data["hooks"]["brain-lease-guard.py"] = {"runtimes": ["claude"], "reason": ""}
            ex_path.write_text(json.dumps(ex_data, indent=2) + "\n", encoding="utf-8")
            res3 = subprocess.run(
                [sys.executable, "-B", str(clone / "scripts" / "verify_activation.py"), str(clone)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res3.returncode, 1, res3.stdout + res3.stderr)
            self.assertIn("reason", res3.stdout)


if __name__ == "__main__":
    unittest.main()
