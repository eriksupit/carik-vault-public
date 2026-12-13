#!/usr/bin/env python3
"""Unit tests for goal-contract-gate.py PreToolUse gate."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HOOKS_DIR = Path(__file__).resolve().parent
VAULT_ROOT = HOOKS_DIR.parent.parent
GATE = HOOKS_DIR / "goal-contract-gate.py"


def run_gate(payload: dict, env_extra: dict | None = None) -> tuple[int, str, str]:
    """Helper to run goal-contract-gate.py with JSON payload on stdin."""
    env = os.environ.copy()
    env["CLAUDE_PROJECT_DIR"] = str(VAULT_ROOT)
    if env_extra:
        env.update(env_extra)
    proc = subprocess.run(
        [sys.executable, str(GATE)],
        input=json.dumps(payload),
        text=True,
        capture_output=True,
        cwd=VAULT_ROOT,
        env=env,
    )
    return proc.returncode, proc.stdout, proc.stderr


VALID_CONTRACT = (
    "## Goal Contract\n"
    "- **Objective:** Fix bug\n"
    "- **Completion condition:** passes tests\n"
    "- **Evaluator:** unittest\n"
    "- **Out of scope:** unrelated refactors\n"
    "- **Ultimate goal:** keep vault reliable"
)


class TestGoalContractGate(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.transcript_path = Path(self.temp_dir.name) / "transcript.jsonl"

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_allows_exempt_telemetry_and_incidents_r1(self):
        self.transcript_path.write_text(
            json.dumps({"type": "PLANNER_RESPONSE", "content": "No goal contract yet."}) + "\n",
            encoding="utf-8",
        )
        for rel in (
            ".agents/telemetry/skill-usage.jsonl",
            ".agents/incidents/2026-12-12--s/INDEX.md",
            ".agents/incidents/2026-12-12--s/INC-0008-rule.md",
            ".agents/Incidents.md",
        ):
            payload = {
                "session_id": "test-session",
                "transcript_path": str(self.transcript_path),
                "tool_input": {"file_path": str(VAULT_ROOT / rel), "content": "test"},
            }
            rc, _, stderr = run_gate(payload)
            self.assertEqual(rc, 0, f"Unexpected block on exempt path {rel}: {stderr}")

    def test_denies_substantive_write_when_transcript_has_no_goal_contract(self):
        self.transcript_path.write_text(
            json.dumps({"type": "PLANNER_RESPONSE", "content": "I will edit the file now."}) + "\n",
            encoding="utf-8",
        )
        for rel in (
            "docs/test.md",
            "work/../scripts/x.py",
            "Scripts/x.py",
            "AGENTS.md",
            "WORKFLOW.md",
            ".claude/settings.json",
            ".codex/hooks.json",
            ".agents/hooks.json",
        ):
            payload = {
                "session_id": "test-session",
                "transcript_path": str(self.transcript_path),
                "tool_input": {"file_path": rel, "content": "# Test content"},
            }
            rc, _, stderr = run_gate(payload)
            self.assertEqual(rc, 2, f"Expected block on {rel}")
            self.assertIn("Goal Contract missing", stderr)

    def test_allows_substantive_write_when_transcript_contains_full_5_label_goal_contract(self):
        self.transcript_path.write_text(
            json.dumps({"type": "PLANNER_RESPONSE", "content": VALID_CONTRACT}) + "\n",
            encoding="utf-8",
        )
        payload = {
            "session_id": "test-session",
            "transcript_path": str(self.transcript_path),
            "tool_input": {
                "file_path": str(VAULT_ROOT / "docs" / "test.md"),
                "content": "# Test content",
            },
        }
        rc, _, stderr = run_gate(payload)
        self.assertEqual(rc, 0)
        self.assertEqual(stderr, "")

    def test_rejects_partial_inline_heading_variant_and_quoted_blocks(self):
        bad_texts = [
            "I have not posted a ## Goal Contract yet.",
            "## Goal Contract & Scope\n- Objective: a\n- Completion condition: b\n- Evaluator: c\n- Out of scope: d\n- Ultimate goal: e",
            "## Goal Contract\n- Objective: only two labels\n- Completion condition: missing three",
            "> ## Goal Contract\n> - Objective: a\n> - Completion condition: b\n> - Evaluator: c\n> - Out of scope: d\n> - Ultimate goal: e",
            "```markdown\n" + VALID_CONTRACT + "\n```",
        ]
        for txt in bad_texts:
            self.transcript_path.write_text(
                json.dumps({"type": "PLANNER_RESPONSE", "content": txt}) + "\n",
                encoding="utf-8",
            )
            payload = {
                "session_id": "test-session",
                "transcript_path": str(self.transcript_path),
                "tool_input": {"file_path": "docs/test.md", "content": "x"},
            }
            rc, _, _ = run_gate(payload)
            self.assertEqual(rc, 2, f"Should have rejected: {txt[:40]}")

    def test_p3_epoch_new_turn_requires_fresh_block_or_valid_continuation_token(self):
        import hashlib
        digest = hashlib.sha256(VALID_CONTRACT.encode("utf-8")).hexdigest()
        # Turn 1 has valid block; Turn 2 (new user message) has no block -> rejected
        lines = [
            json.dumps({"type": "user", "content": "Turn 1 task"}),
            json.dumps({"type": "assistant", "content": VALID_CONTRACT}),
            json.dumps({"type": "user", "content": "Turn 2 new task"}),
            json.dumps({"type": "assistant", "content": "Editing now without contract."}),
        ]
        self.transcript_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        payload = {
            "session_id": "test-session",
            "transcript_path": str(self.transcript_path),
            "tool_input": {"file_path": "scripts/x.py", "content": "x"},
        }
        self.assertEqual(run_gate(payload)[0], 2)

        # Mismatched continuation scope -> rejected
        lines[-1] = json.dumps({
            "type": "assistant",
            "content": "<!-- goal-contract-continue: turn=t2 scope=deadbeef1234 -->",
        })
        self.transcript_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.assertEqual(run_gate(payload)[0], 2)

        # Prefix-only scope (8/16 hex) -> rejected (RT-M6, H3)
        lines[-1] = json.dumps({
            "type": "assistant",
            "content": f"<!-- goal-contract-continue: turn=t2 scope={digest[:16]} -->",
        })
        self.transcript_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.assertEqual(run_gate(payload)[0], 2)

        # Mismatched turn index with full 64-hex digest -> rejected (H3)
        lines[-1] = json.dumps({
            "type": "assistant",
            "content": f"<!-- goal-contract-continue: turn=t1 scope={digest} -->",
        })
        self.transcript_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.assertEqual(run_gate(payload)[0], 2)

        # Exact current turn + exact full 64-hex digest -> allowed
        lines[-1] = json.dumps({
            "type": "assistant",
            "content": f"<!-- goal-contract-continue: turn=t2 scope={digest} -->",
        })
        self.transcript_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.assertEqual(run_gate(payload)[0], 0)

    def test_fails_open_on_missing_transcript_or_empty_payload(self):
        payload = {}
        rc, _, stderr = run_gate(payload)
        self.assertEqual(rc, 0)
        self.assertEqual(stderr, "")

    def test_denies_bash_mutations_cp_mv_sed_tee_without_goal_contract(self):
        self.transcript_path.write_text(
            json.dumps({"type": "PLANNER_RESPONSE", "content": "I will run bash now."}) + "\n",
            encoding="utf-8",
        )
        for cmd in (
            "echo '# plan' > docs/plans/new-plan.md",
            "cp /tmp/a scripts/x.py",
            "mv /tmp/a profiles/x.md",
            "sed -i '' 's/a/b/' scripts/x.py",
            "echo hi | tee -a AGENTS.md",
        ):
            payload = {
                "session_id": "test-session",
                "transcript_path": str(self.transcript_path),
                "tool_input": {"command": cmd},
            }
            rc, _, stderr = run_gate(payload)
            self.assertEqual(rc, 2, f"Expected block on bash cmd: {cmd}")
            self.assertIn("Goal Contract missing", stderr)

    def test_allows_quoted_arrow_tokens_near_gated_paths_and_blocks_unquoted_redirections(self):
        self.transcript_path.write_text(
            json.dumps({"type": "PLANNER_RESPONSE", "content": "No contract posted."}) + "\n",
            encoding="utf-8",
        )
        for safe_cmd in (
            'herdr agent send cvp-live-brain-worker "apply b861641 -> .agents/skills/pane-management/ and verify"',
            "herdr agent prompt worker 'route findings -> docs/plans/report.md && scripts/verify_activation.py'",
            'herdr agent send worker "line1\n-> AGENTS.md\ncp a AGENTS.md"',
            'echo "arrow -> AGENTS.md" && git status',
            "ls -la 2>&1",
        ):
            payload = {
                "session_id": "test-session",
                "transcript_path": str(self.transcript_path),
                "tool_input": {"command": safe_cmd},
            }
            rc, _, stderr = run_gate(payload)
            self.assertEqual(rc, 0, f"False positive block on safe quoted cmd: {safe_cmd} ({stderr})")

        for unsafe_cmd in (
            "echo x >docs/plans/new.md",
            "echo x >> AGENTS.md",
            "echo x >| scripts/x.py",
            "echo x &> .agents/hooks/x.py",
            "echo x -> docs/plans/new.md",
            "echo a#b > AGENTS.md",
            "curl -s https://example.com/#top > AGENTS.md",
            "git log --format=%H#x | tee AGENTS.md",
            "cp a#b AGENTS.md",
            "cp a scripts/x@y.py",
            "mv a docs/AGENTS.md,bak",
            "cp a docs/plans/x:y.md",
            'echo x > AGENTS.md\necho "',
            "bash -c 'echo x > AGENTS.md'",
            'sh -lc "cp a AGENTS.md"',
            "eval 'echo x > AGENTS.md'",
            "true\ncp a AGENTS.md",
            "git status\nmv a scripts/x.py",
            "cd x\ntee AGENTS.md",
            "echo ok\nrm AGENTS.md",
            "x=1\ntouch docs/plans/a.md",
            "echo hi\nsed -i '' s/a/b/ AGENTS.md",
            "echo a\nbash -c 'echo x > AGENTS.md'",
            "true;\n\ncp a AGENTS.md",
            "(echo x)>AGENTS.md",
            "echo $(date)>AGENTS.md",
            "true\n>AGENTS.md",
            "true;>AGENTS.md",
            "x&&>AGENTS.md",
            "(cp a AGENTS.md)",
        ):
            payload = {
                "session_id": "test-session",
                "transcript_path": str(self.transcript_path),
                "tool_input": {"command": unsafe_cmd},
            }
            rc, _, stderr = run_gate(payload)
            self.assertEqual(rc, 2, f"Expected fail-closed block on cmd: {unsafe_cmd}")
            self.assertIn("Goal Contract missing", stderr)

        # Verify non-wordchars (comma, at, colon, plus) stay intact in extracted operands
        import importlib.util
        spec = importlib.util.spec_from_file_location("goal_contract_gate_mod", GATE)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertEqual(mod._extract_shell_targets("mv a AGENTS.md,bak"), ["AGENTS.md,bak"])
        self.assertEqual(mod._extract_shell_targets("cp a scripts/x@y+1:2.py"), ["scripts/x@y+1:2.py"])


if __name__ == "__main__":
    unittest.main()
