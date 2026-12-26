#!/usr/bin/env python3
"""Unit tests for antigravity-adapter.py lifecycle translations."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HOOKS_DIR = Path(__file__).resolve().parent
VAULT_ROOT = HOOKS_DIR.parent.parent
ADAPTER = HOOKS_DIR / "antigravity-adapter.py"
HOOKS_SRC = HOOKS_DIR

def _make_isolated_vault(case: unittest.TestCase, adapter_name: str) -> Path:
    """Temp vault holding only the adapter, its lib/, vault-boundary-guard.py, and incident-gate.py (never the live vault)."""
    tmp = Path(tempfile.mkdtemp(prefix="carik_adapter_iso_"))
    case.addCleanup(shutil.rmtree, tmp, True)
    hooks = tmp / ".agents" / "hooks"
    hooks.mkdir(parents=True)
    for name in (adapter_name, "vault-boundary-guard.py", "incident-gate.py"):
        shutil.copy2(HOOKS_SRC / name, hooks / name)
    if (HOOKS_SRC / "lib").is_dir():
        shutil.copytree(HOOKS_SRC / "lib", hooks / "lib", ignore=shutil.ignore_patterns("__pycache__"))
    (hooks / "checks").mkdir()
    return tmp


def _install_check_and_record(vault: Path, inc_id: str, check_id: str, body: str) -> None:
    (vault / ".agents" / "hooks" / "checks" / f"{check_id}.py").write_text(body, encoding="utf-8")
    inc_dir = vault / ".agents" / "incidents"
    inc_dir.mkdir(parents=True, exist_ok=True)
    (inc_dir / f"{inc_id}-adapter-check.md").write_text(
        f"---\nid: {inc_id}\nstatus: active\ntrigger_class: pre_tool_check\n"
        f"activation_predicate:\n  check: '{check_id}'\n  on_tool: 'Write|Edit|apply_patch'\n---\n",
        encoding="utf-8",
    )


SENTINEL_CHECK = (
    "import json, sys\n"
    "data = json.load(sys.stdin)\n"
    "sys.exit(1 if 'docs/design/adapter-check-sentinel.md' in data['paths'] else 0)\n"
)


def _dump_check_body(dump: Path) -> str:
    return (
        "import json, sys, pathlib\n"
        "data = json.load(sys.stdin)\n"
        f"pathlib.Path({str(dump)!r}).write_text(json.dumps(data['post_image']))\n"
    )


def _snapshot_tree(root: Path) -> dict:
    return {str(p.relative_to(root)): p.stat().st_mtime_ns for p in root.rglob("*") if p.is_file() and "__pycache__" not in p.parts}



def run_adapter(mode: str, payload: dict, env: dict | None = None, vault: Path | None = None) -> tuple[int, dict, str]:
    """Helper to run antigravity-adapter.py with JSON payload on stdin (optionally inside an isolated vault)."""
    adapter = (vault / ".agents" / "hooks" / "antigravity-adapter.py") if vault else ADAPTER
    if vault:
        env = {**(env or {}), "CLAUDE_PROJECT_DIR": str(vault), "AGENT_PROJECT_DIR": str(vault)}
    proc = subprocess.run(
        [sys.executable, str(adapter), mode],
        input=json.dumps(payload),
        text=True,
        capture_output=True,
        cwd=vault or VAULT_ROOT,
        env={**os.environ, **env} if env else None,
    )
    parsed = {}
    if proc.stdout.strip():
        try:
            parsed = json.loads(proc.stdout)
        except json.JSONDecodeError:
            pass
    return proc.returncode, parsed, proc.stderr


class TestAntigravityAdapter(unittest.TestCase):
    def test_pre_invocation_injects_governance(self):
        payload = {
            "conversationId": "test-session-123",
            "workspacePaths": [str(VAULT_ROOT)],
            "modelName": "gemini-3.7-flash",
        }
        rc, out, _ = run_adapter("pre-invocation", payload)
        self.assertEqual(rc, 0)
        self.assertIn("injectSteps", out)
        steps = out["injectSteps"]
        self.assertGreaterEqual(len(steps), 1)
        self.assertIn("Governance active", steps[0]["ephemeralMessage"])

    def test_pre_tool_allows_safe_command(self):
        payload = {
            "conversationId": "test-session-123",
            "toolCall": {
                "name": "run_command",
                "args": {"CommandLine": "git status", "Cwd": str(VAULT_ROOT)},
            },
        }
        rc, out, _ = run_adapter("pre-tool", payload)
        self.assertEqual(rc, 0)
        self.assertEqual(out.get("decision"), "allow")

    def test_pre_tool_denies_broad_git_add(self):
        payload = {
            "conversationId": "test-session-123",
            "toolCall": {
                "name": "run_command",
                "args": {"CommandLine": "git add .", "Cwd": str(VAULT_ROOT)},
            },
        }
        rc, out, _ = run_adapter("pre-tool", payload)
        self.assertEqual(rc, 0)
        self.assertEqual(out.get("decision"), "deny")
        self.assertIn("broad staging", out.get("reason", ""))

    def test_pre_tool_denies_write_outside_user_path(self):
        # Sensitive external paths remain hard-denied under interactive-approval mode
        payload = {
            "conversationId": "test-session-123",
            "toolCall": {
                "name": "write_to_file",
                "args": {
                    "TargetFile": str(Path.home() / ".ssh" / "id_rsa"),
                    "CodeContent": "x",
                },
            },
        }
        rc, out, _ = run_adapter("pre-tool", payload)
        self.assertEqual(rc, 0)
        self.assertEqual(out.get("decision"), "deny")
        self.assertIn("outside the vault", out.get("reason", ""))

    def test_pre_tool_denies_ordinary_external_write_without_named_authorization(self):
        # Antigravity has no verified blocking approval prompt for hook decisions, so an
        # ordinary external destination needs explicit naming in .agents/allow-external.
        payload = {
            "conversationId": "test-session-123",
            "toolCall": {
                "name": "write_to_file",
                "args": {
                    "TargetFile": str(Path.home() / "Documents" / "external-project" / "notes.md"),
                    "CodeContent": "x",
                },
            },
        }
        rc, out, _ = run_adapter("pre-tool", payload)
        self.assertEqual(rc, 0)
        self.assertEqual(out.get("decision"), "deny")
        self.assertIn(".agents/allow-external", out.get("reason", ""))

    def test_pre_tool_still_allows_antigravity_brain_artifacts(self):
        payload = {
            "conversationId": "test-session-123",
            "toolCall": {
                "name": "write_to_file",
                "args": {
                    "TargetFile": str(Path.home() / ".gemini" / "antigravity" / "brain" / "c1" / "plan.md"),
                    "CodeContent": "# plan",
                },
            },
        }
        rc, out, _ = run_adapter("pre-tool", payload)
        self.assertEqual(rc, 0)
        self.assertEqual(out.get("decision"), "allow", out)

    def test_pre_tool_denies_relative_external_script_execution(self):
        payload = {
            "conversationId": "test-session-123",
            "toolCall": {"name": "run_command", "args": {"CommandLine": "python3 ../../.claude/skills/x/run.py"}},
        }
        rc, out, _ = run_adapter("pre-tool", payload)
        self.assertEqual(rc, 0)
        self.assertEqual(out.get("decision"), "deny")
        self.assertIn("EXECUTES a script outside the vault", out.get("reason", ""))

    def test_present_hook_that_cannot_run_denies(self):
        import importlib.util

        spec = importlib.util.spec_from_file_location("agy_adapter_runner", ADAPTER)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        def _boom(*_a, **_k):
            raise subprocess.TimeoutExpired(cmd="hook", timeout=30)

        original = mod.subprocess.run
        try:
            mod.subprocess.run = _boom
            res = mod.run_canonical_hook("goal-contract-gate.py", {"tool_name": "Write", "tool_input": {}})
        finally:
            mod.subprocess.run = original
        self.assertIsNotNone(res)
        self.assertEqual(res.returncode, 2)
        self.assertIn("fails closed", res.stderr)
        self.assertIsNone(mod.run_canonical_hook("no-such-hook.py", {}))

    def test_pre_tool_denies_when_boundary_guard_is_unavailable(self):
        import importlib.util

        spec = importlib.util.spec_from_file_location("agy_adapter_guardless", ADAPTER)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        mod.run_canonical_hook = lambda *_args, **_kwargs: None
        import io
        from contextlib import redirect_stdout

        buf = io.StringIO()
        with redirect_stdout(buf):
            mod.handle_pre_tool({
                "conversationId": "test-session-123",
                "toolCall": {"name": "write_to_file", "args": {"TargetFile": str(VAULT_ROOT / "work" / "x.md"), "CodeContent": "x"}},
            })
        out = json.loads(buf.getvalue())
        self.assertEqual(out.get("decision"), "deny")
        self.assertIn("failing closed", out.get("reason", ""))

    def test_pre_tool_allows_read_outside_user_path(self):
        payload = {
            "conversationId": "test-session-123",
            "toolCall": {
                "name": "view_file",
                "args": {"AbsolutePath": str(Path.home() / "Downloads" / "reference.md")},
            },
        }
        rc, out, _ = run_adapter("pre-tool", payload)
        self.assertEqual(rc, 0)
        self.assertEqual(out.get("decision"), "allow")

    def test_pre_tool_denies_mutation_without_goal_contract(self):
        with tempfile.TemporaryDirectory() as tmp:
            transcript_path = Path(tmp) / "transcript.jsonl"
            transcript_path.write_text(
                json.dumps({"type": "PLANNER_RESPONSE", "content": "I will edit the file now."}) + "\n",
                encoding="utf-8",
            )
            payload = {
                "conversationId": "test-session-123",
                "transcriptPath": str(transcript_path),
                "toolCall": {
                    "name": "write_to_file",
                    "args": {"TargetFile": str(VAULT_ROOT / "docs" / "test.md"), "CodeContent": "# Test"},
                },
            }
            rc, out, _ = run_adapter("pre-tool", payload)
            self.assertEqual(rc, 0)
            self.assertEqual(out.get("decision"), "deny")
            self.assertIn("no approved Goal Contract recorded", out.get("reason", ""))

    def test_pre_tool_does_not_record_view_file_as_skill_invocation(self):
        session_id = "test-telemetry-session"
        telemetry_file = VAULT_ROOT / ".agents" / "telemetry" / "skill-usage.jsonl"
        skill_path = str(VAULT_ROOT / ".agents" / "skills" / "anti-sycophancy" / "SKILL.md")
        payload = {
            "conversationId": session_id,
            "toolCall": {
                "name": "view_file",
                "args": {"AbsolutePath": skill_path},
            },
        }
        rc, out, _ = run_adapter("pre-tool", payload)
        self.assertEqual(rc, 0)
        self.assertEqual(out.get("decision"), "allow")

        matched = []
        if telemetry_file.is_file():
            records = [json.loads(line) for line in telemetry_file.read_text(encoding="utf-8").splitlines() if line.strip()]
            matched = [r for r in records if r.get("session_id") == session_id and r.get("skill") == "anti-sycophancy"]
        self.assertEqual(matched, [])

    def test_post_tool_runs_cleanly(self):
        payload = {
            "conversationId": "test-session-123",
            "toolCall": {
                "name": "write_to_file",
                "args": {"TargetFile": str(VAULT_ROOT / "docs" / "test.md"), "CodeContent": "# Test"},
            },
        }
        rc, out, _ = run_adapter("post-tool", payload)
        self.assertEqual(rc, 0)
        self.assertEqual(out, {})

    def test_pre_tool_dispatches_discussion_intake_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            transcript_path = Path(tmp) / "transcript.jsonl"
            transcript_path.write_text(
                json.dumps({"type": "PLANNER_RESPONSE", "content": "## Goal Contract\nObjective: test\nCompletion condition: test"}) + "\n",
                encoding="utf-8",
            )
            payload = {
                "conversationId": "test-session-intake",
                "transcriptPath": str(transcript_path),
                "toolCall": {
                    "name": "write_to_file",
                    "args": {"TargetFile": "work/drafts/sample.md", "CodeContent": "# Draft"},
                },
            }
            rc, out, _ = run_adapter("pre-tool", payload)
            self.assertEqual(rc, 0)
            self.assertEqual(out.get("decision"), "deny")
            self.assertIn("Blocked by discussion intake discipline", out.get("reason", ""))

    def test_pre_tool_dispatches_incident_gate(self):
        vault = _make_isolated_vault(self, "antigravity-adapter.py")
        inc_dir = vault / ".agents" / "incidents"
        inc_dir.mkdir(parents=True, exist_ok=True)
        inc_file = inc_dir / "INC-8888-adapter-test.md"
        inc_file.write_text(
            "---\n"
            "id: INC-8888\n"
            "trigger_class: bash_command\n"
            "activation_predicate:\n"
            "  token: 'forbidden_adapter_token'\n"
            "status: active\n"
            "---\n",
            encoding="utf-8",
        )
        try:
            payload = {
                "conversationId": "test-session-inc",
                "toolCall": {
                    "name": "run_command",
                    "args": {"CommandLine": "sh forbidden_adapter_token.sh"},
                },
            }
            rc, out, _ = run_adapter("pre-tool", payload, vault=vault)
            self.assertEqual(rc, 0)
            self.assertEqual(out.get("decision"), "deny")
            self.assertIn("Blocked by incident gate [INC-8888]", out.get("reason", ""))
        finally:
            inc_file.unlink(missing_ok=True)

    def test_pre_tool_check_block_propagates_as_deny_in_isolated_vault(self):
        live_inc = VAULT_ROOT / ".agents" / "incidents"
        live_before = _snapshot_tree(live_inc) if live_inc.exists() else {}
        vault = _make_isolated_vault(self, "antigravity-adapter.py")
        _install_check_and_record(vault, "INC-8889", "agy-adapter-sentinel", SENTINEL_CHECK)
        payload = {
            "conversationId": "test-session-check",
            "toolCall": {"name": "write_to_file", "args": {"TargetFile": "docs/design/adapter-check-sentinel.md", "CodeContent": "x"}},
        }
        rc, out, _ = run_adapter("pre-tool", payload, env={"CARIK_PEER_RUN": ""}, vault=vault)
        self.assertEqual(rc, 0)
        self.assertEqual(out.get("decision"), "deny")
        self.assertIn("Blocked by incident gate [INC-8889] (pre_tool_check)", out.get("reason", ""))
        live_after = _snapshot_tree(live_inc) if live_inc.exists() else {}
        self.assertEqual(live_before, live_after, "tests must not touch the live vault incident store")
        self.assertFalse((VAULT_ROOT / ".agents" / "hooks" / "checks" / "agy-adapter-sentinel.py").exists())

    def test_edit_and_multi_replace_post_images_match_real_resulting_text(self):
        vault = _make_isolated_vault(self, "antigravity-adapter.py")
        dump = vault / "dump.json"
        _install_check_and_record(vault, "INC-8890", "agy-dump", _dump_check_body(dump))
        target = vault / "docs" / "design" / "x.md"
        target.parent.mkdir(parents=True)
        original = "a b a\n"
        target.write_text(original, encoding="utf-8")

        def posted(name: str, args: dict):
            if dump.exists():
                dump.unlink()
            rc, _, err = run_adapter(
                "pre-tool",
                {"conversationId": "c", "toolCall": {"name": name, "args": {"TargetFile": "docs/design/x.md", **args}}},
                env={"CARIK_PEER_RUN": ""},
                vault=vault,
            )
            self.assertEqual(rc, 0, err)
            return json.loads(dump.read_text(encoding="utf-8"))

        self.assertEqual(posted("replace_file_content", {"TargetContent": "a", "ReplacementContent": "Z", "AllowMultiple": True}), original.replace("a", "Z"))
        # Empty CodeContent default must never be taken as the whole-file post-image of an Edit.
        self.assertIsNone(posted("replace_file_content", {"TargetContent": "a", "ReplacementContent": "Z"}))
        self.assertEqual(
            posted("multi_replace_file_content", {"ReplacementChunks": [
                {"TargetContent": "a", "ReplacementContent": "1", "AllowMultiple": True},
                {"TargetContent": "b", "ReplacementContent": "2", "AllowMultiple": False},
            ]}),
            "1 2 1\n",
        )
        self.assertEqual(posted("write_to_file", {"CodeContent": "fresh\n"}), "fresh\n")

    def test_append_write_post_image_is_existing_plus_suffix(self):
        vault = _make_isolated_vault(self, "antigravity-adapter.py")
        dump = vault / "dump.json"
        _install_check_and_record(vault, "INC-8891", "agy-append", _dump_check_body(dump))
        target = vault / "docs" / "design" / "x.md"
        target.parent.mkdir(parents=True)
        target.write_text("head\n", encoding="utf-8")
        rc, _, err = run_adapter(
            "pre-tool",
            {"conversationId": "c", "toolCall": {"name": "write_to_file", "args": {
                "TargetFile": "docs/design/x.md", "CodeContent": "tail\n", "Append": True}}},
            env={"CARIK_PEER_RUN": ""},
            vault=vault,
        )
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(dump.read_text(encoding="utf-8")), "head\ntail\n")

    def test_post_tool_forwards_artifact_preview_stderr(self):
        payload = {
            "conversationId": "test-session-preview",
            "toolCall": {
                "name": "write_to_file",
                "args": {"TargetFile": "README.md", "CodeContent": "# Test"},
            },
        }
        rc, out, err = run_adapter("post-tool", payload)
        self.assertEqual(rc, 0)
        self.assertIn("Artifact preview generated:", err)

    def test_stop_token_incident_does_not_block_turn_end(self):
        vault = _make_isolated_vault(self, "antigravity-adapter.py")
        inc_dir = vault / ".agents" / "incidents"
        inc_dir.mkdir(parents=True, exist_ok=True)
        inc_file = inc_dir / "INC-8889-stop-test.md"
        inc_file.write_text(
            "---\n"
            "id: INC-8889\n"
            "trigger_class: stop_token\n"
            "activation_predicate:\n"
            "  token: 'forbidden_adapter_stop_token'\n"
            "status: active\n"
            "---\n",
            encoding="utf-8",
        )
        try:
            payload = {
                "conversationId": f"test-session-inc-stop-{os.getpid()}",
                "lastAssistantMessage": "forbidden_adapter_stop_token message",
            }
            rc, out, _ = run_adapter("stop", payload, vault=vault)
            self.assertEqual(rc, 0)
            self.assertNotEqual(out.get("decision"), "continue")
        finally:
            inc_file.unlink(missing_ok=True)


CONVERSATION_ID = "1e6c53c1-0000-4000-8000-000000000abc"
PREVIEW = (
    "Ringkasan.\n```text\nSUMMARY-FIRST PREVIEW path=\"docs/design/x.md\" operation=\"create\"\n"
    "# X\nIsi.\n```\n"
)
VALID_CONTRACT_TEXT = (
    "## Goal Contract\n- **Objective:** x\n- **Completion condition:** x\n- **Evaluator:** x\n"
    "- **Out of scope:** x\n- **Ultimate goal:** x\n"
)


class TestAntigravityTranscriptResolution(unittest.TestCase):
    """Antigravity CLI sends conversationId but no transcriptPath; the adapter must find the log."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.root = tmp / "vault"
        self.root.mkdir()
        self.logs = tmp / "home" / ".gemini" / "antigravity-cli" / "brain" / CONVERSATION_ID / ".system_generated" / "logs"
        self.logs.mkdir(parents=True)
        self.env = {"HOME": str(tmp / "home"), "CLAUDE_PROJECT_DIR": str(self.root), "AGENT_PROJECT_DIR": str(self.root)}

    def tearDown(self):
        self._tmp.cleanup()

    def write_session(self, assistant_text: str, user_text: str) -> None:
        # Rows mirror the real Antigravity CLI schema: PreInvocation runs after
        # USER_INPUT is logged, and transcript.jsonl truncates long content.
        def rows(assistant: str) -> str:
            entries = [
                {"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "<USER_REQUEST>\ntulis desain\n</USER_REQUEST>"},
                {"step_index": 1, "source": "SYSTEM_SDK", "type": "EPHEMERAL_MESSAGE", "content": "Governance active"},
                {"step_index": 2, "source": "MODEL", "type": "PLANNER_RESPONSE", "content": assistant},
                {"step_index": 3, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": f"<USER_REQUEST>\n{user_text}\n</USER_REQUEST>"},
            ]
            return "".join(json.dumps(e) + "\n" for e in entries)

        (self.logs / "transcript_full.jsonl").write_text(rows(assistant_text), encoding="utf-8")
        (self.logs / "transcript.jsonl").write_text(rows(assistant_text[:20]), encoding="utf-8")

    def write_contract(self, scope: tuple = ("docs/", "scripts/")) -> None:
        path = self.root / ".agents" / "sessions" / "contracts" / f"{CONVERSATION_ID}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        lines = ["---", f"session_id: {CONVERSATION_ID}", "revision: 1", "status: approved", "write_scope:"]
        lines += [f"  - {item}" for item in scope]
        lines += ["---", "", "## Goal Contract", "", "- **Objective:** x", "- **Completion condition:** x",
                  "- **Evaluator:** python3 -B -m unittest", "- **Out of scope:** x", "- **Ultimate goal:** x", ""]
        path.write_text("\n".join(lines), encoding="utf-8")

    def test_pre_tool_goal_contract_gate_ignores_transcript_and_reads_contract_file(self):
        # A contract present only in the resolved transcript authorizes nothing.
        self.write_session(VALID_CONTRACT_TEXT, "ya, lanjut")
        payload = {
            "conversationId": CONVERSATION_ID,
            "toolCall": {"name": "write_to_file", "args": {"TargetFile": str(self.root / "docs" / "x.md"), "CodeContent": "# X"}},
        }
        rc, out, _ = run_adapter("pre-tool", payload, self.env)
        self.assertEqual(rc, 0)
        self.assertEqual(out.get("decision"), "deny")
        self.assertIn("no approved Goal Contract recorded", out.get("reason", ""))
        self.write_contract()
        rc, out, _ = run_adapter("pre-tool", payload, self.env)
        self.assertEqual(out.get("decision"), "allow", out)

    def test_conversation_id_cannot_escape_brain_dir(self):
        self.write_session(PREVIEW, "ya, lanjut")
        payload = {
            "conversationId": f"../brain/{CONVERSATION_ID}",
            "toolCall": {"name": "write_to_file", "args": {"TargetFile": str(self.root / "docs" / "x.md"), "CodeContent": "# X"}},
        }
        rc, out, _ = run_adapter("pre-tool", payload, self.env)
        self.assertEqual(rc, 0)
        self.assertNotIn("Goal Contract missing", out.get("reason", ""))

    def test_pre_tool_allows_non_mutating_antigravity_tools(self):
        for tool_name, args in (
            ("search_web", {"query": "carik architecture"}),
            ("update_steps", {"steps": []}),
            ("ask_question", {"questions": []}),
        ):
            payload = {
                "conversationId": "test-non-mutating",
                "toolCall": {"name": tool_name, "args": args},
            }
            rc, out, _ = run_adapter("pre-tool", payload)
            self.assertEqual(rc, 0, tool_name)
            self.assertEqual(out.get("decision"), "allow", f"{tool_name}: {out}")

    def test_pre_tool_run_command_enforces_goal_contract_gate(self):
        self.write_session(PREVIEW, "ya, lanjut")
        payload = {
            "conversationId": CONVERSATION_ID,
            "toolCall": {"name": "run_command", "args": {"CommandLine": "cp /tmp/a scripts/x.py"}},
        }
        rc, out, _ = run_adapter("pre-tool", payload, self.env)
        self.assertEqual(rc, 0)
        self.assertEqual(out.get("decision"), "deny")
        self.assertIn("no approved Goal Contract recorded", out.get("reason", ""))
        self.write_contract(scope=("docs/",))
        rc, out, _ = run_adapter("pre-tool", payload, self.env)
        self.assertEqual(out.get("decision"), "deny")
        self.assertIn("outside the approved write_scope", out.get("reason", ""))

    def test_pre_tool_blocks_existing_contract_tampering_via_antigravity_tools(self):
        self.write_contract(scope=("scripts/",))
        cpath = f".agents/sessions/contracts/{CONVERSATION_ID}.md"

        # 1. edit_file silent widening (adapter sends lowercase target/replacement + content: "")
        p_edit = {
            "conversationId": CONVERSATION_ID,
            "toolCall": {
                "name": "edit_file",
                "args": {
                    "Path": cpath,
                    "Target": "  - scripts/",
                    "Replacement": "  - scripts/\n  - docs/",
                },
            },
        }
        rc, out, _ = run_adapter("pre-tool", p_edit, self.env)
        self.assertEqual(rc, 0)
        self.assertEqual(out.get("decision"), "deny", f"edit_file silent widening should deny: {out}")
        self.assertIn("Goal Contract", out.get("reason", ""))

        # 2. multi_replace_file_content silent widening (adapter sends edits[] + content: "")
        p_multi = {
            "conversationId": CONVERSATION_ID,
            "toolCall": {
                "name": "multi_replace_file_content",
                "args": {
                    "TargetFile": cpath,
                    "ReplacementChunks": [
                        {"TargetContent": "  - scripts/", "ReplacementContent": "  - scripts/\n  - docs/"},
                    ],
                },
            },
        }
        rc, out, _ = run_adapter("pre-tool", p_multi, self.env)
        self.assertEqual(rc, 0)
        self.assertEqual(out.get("decision"), "deny", f"multi_replace_file_content widening should deny: {out}")
        self.assertIn("Goal Contract", out.get("reason", ""))

        # 3. write_file with Append: true on existing contract
        p_append = {
            "conversationId": CONVERSATION_ID,
            "toolCall": {
                "name": "write_file",
                "args": {"Path": cpath, "Content": "\nextra\n", "Append": True},
            },
        }
        rc, out, _ = run_adapter("pre-tool", p_append, self.env)
        self.assertEqual(rc, 0)
        self.assertEqual(out.get("decision"), "deny", f"write_file Append:true on contract should deny: {out}")
        self.assertIn("Goal Contract", out.get("reason", ""))

    def test_stop_advisory_persisted_and_injected_on_next_pre_invocation(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("agy_adapter_mod", ADAPTER)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        sid = "test-stop-advisory-r5"
        mod._save_stop_advisory(sid, ["[incident-gate] advisory [INC-0099] (stop_token)."])
        rc, out, _ = run_adapter("pre-invocation", {"conversationId": sid, "prompt": "next turn"}, self.env)
        self.assertEqual(rc, 0)
        steps = out.get("injectSteps", [])
        self.assertTrue(any("[INC-0099]" in s.get("ephemeralMessage", "") for s in steps))
        # Consumed once: second pre-invocation does not repeat it
        rc2, out2, _ = run_adapter("pre-invocation", {"conversationId": sid, "prompt": "turn 3"}, self.env)
        self.assertEqual(rc2, 0)
        steps2 = out2.get("injectSteps", [])
        self.assertFalse(any("[INC-0099]" in s.get("ephemeralMessage", "") for s in steps2))

    def test_generate_image_allow_deny_credential_and_case_alias_matrix(self):
        test_home = Path(self.env["HOME"])
        # Valid text-only and multi-reference ImagePaths
        for args in (
            {"Prompt": "minimal architectural diagram", "ImageName": "arch_diag_1", "AspectRatio": "16:9"},
            {"Prompt": "minimal icon", "ImagePaths": ["work/ref.png"]},
            {"Prompt": "combine refs", "ImagePaths": [str(test_home / ".gemini" / "antigravity" / "brain" / "c1" / "ref.png")]},
        ):
            rc, out, _ = run_adapter(
                "pre-tool",
                {"conversationId": CONVERSATION_ID, "toolCall": {"name": "generate_image", "args": args}},
                self.env,
            )
            self.assertEqual(rc, 0)
            self.assertEqual(out.get("decision"), "allow", f"unexpected deny for {args}: {out}")

        # Invalid args (H2, M2, M3, G3)
        for bad_args in (
            ["not-a-dict"],
            "not-a-dict",
            None,
            {"Prompt": "hi", "ImageName": ["../../.ssh/x"]},
            {"Prompt": "hi", "ImageName": ".env"},
            {"Prompt": "hi", "OutputPath": "/tmp/out.png"},
            {"Prompt": "hi", "ImagePaths": [str(test_home / ".SSH" / "id.png")]},
            {"Prompt": "hi", "ImagePaths": ["work/ok.png", "work/secret.txt"]},
        ):
            rc, out, _ = run_adapter(
                "pre-tool",
                {"conversationId": CONVERSATION_ID, "toolCall": {"name": "generate_image", "args": bad_args}},
                self.env,
            )
            self.assertEqual(rc, 0)
            self.assertEqual(out.get("decision"), "deny", f"expected deny for {bad_args}: {out}")
            self.assertIn("runtime-managed artifact", out.get("reason", "").lower())

        # M4: synthetic credential in Prompt rejected fail-closed
        synth_cred = "Render this header: " + "Authorization: " + "Bearer " + ("A" * 32)
        rc_cred, out_cred, _ = run_adapter(
            "pre-tool",
            {"conversationId": CONVERSATION_ID, "toolCall": {"name": "generate_image", "args": {"Prompt": synth_cred}}},
            self.env,
        )
        self.assertEqual(rc_cred, 0)
        self.assertEqual(out_cred.get("decision"), "deny")
        self.assertIn("runtime-managed artifact", out_cred.get("reason", "").lower())

        # N1 & N2 via Antigravity adapter (use real HOME so /tmp ALWAYS_ALLOWED does not mask N1)
        real_home = Path.home()
        upper_home = str(real_home.parent).upper() + "/" + real_home.name
        n_env = {**self.env, "HOME": str(real_home)}
        for bad_target in (f"{upper_home}/.zshrc", ".agents/ALLOW-EXTERNAL"):
            rc_n, out_n, _ = run_adapter(
                "pre-tool",
                {"conversationId": CONVERSATION_ID, "toolCall": {"name": "write_to_file", "args": {"TargetFile": bad_target, "CodeContent": "x"}}},
                n_env,
            )
            self.assertEqual(rc_n, 0)
            self.assertEqual(out_n.get("decision"), "deny", f"expected deny for {bad_target}: {out_n}")

        # Fail-closed when VBG is unavailable (returns None) on generate_image
        import importlib.util
        import io
        from contextlib import redirect_stdout
        spec = importlib.util.spec_from_file_location("agy_adapter_fc", ADAPTER)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        mod.run_canonical_hook = lambda *a, **kw: None
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc_fc = mod.handle_pre_tool({"conversationId": CONVERSATION_ID, "toolCall": {"name": "generate_image", "args": {"Prompt": "hi"}}})
        self.assertEqual(rc_fc, 0)
        parsed = json.loads(buf.getvalue())
        self.assertEqual(parsed.get("decision"), "deny")
        self.assertIn("runtime-managed artifact", parsed.get("reason", "").lower())


if __name__ == "__main__":
    unittest.main()
