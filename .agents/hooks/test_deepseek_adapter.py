#!/usr/bin/env python3
"""Unit tests for deepseek-adapter.py lifecycle translations."""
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
ADAPTER = HOOKS_DIR / "deepseek-adapter.py"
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



def run_adapter(mode: str, payload: dict, env_extra: dict | None = None, vault: Path | None = None) -> tuple[int, dict, str]:
    """Helper to run deepseek-adapter.py with JSON payload on stdin (optionally inside an isolated vault)."""
    adapter = (vault / ".agents" / "hooks" / "deepseek-adapter.py") if vault else ADAPTER
    env = os.environ.copy()
    env["CLAUDE_PROJECT_DIR"] = str(vault or VAULT_ROOT)
    env["AGENT_PROJECT_DIR"] = str(vault or VAULT_ROOT)
    env.setdefault("DSH_SESSION_ID", "test-dsh-session")
    if env_extra:
        env.update(env_extra)
    proc = subprocess.run(
        [sys.executable, str(adapter), mode],
        input=json.dumps(payload),
        text=True,
        capture_output=True,
        cwd=vault or VAULT_ROOT,
        env=env,
    )
    parsed = {}
    if proc.stdout.strip():
        try:
            parsed = json.loads(proc.stdout)
        except json.JSONDecodeError:
            pass
    return proc.returncode, parsed, proc.stderr


class approved_contract:
    """Record a temporary approved Goal Contract file for a unique session id; always removed."""

    def __init__(self, scope: tuple = ("docs/",)):
        import uuid

        self.session_id = f"test-dsh-{uuid.uuid4().hex[:12]}"
        self.path = VAULT_ROOT / ".agents" / "sessions" / "contracts" / f"{self.session_id}.md"
        self.scope = scope

    def __enter__(self) -> str:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lines = ["---", f"session_id: {self.session_id}", "revision: 1", "status: approved", "write_scope:"]
        lines += [f"  - {item}" for item in self.scope]
        lines += [
            "---", "", "## Goal Contract", "",
            "- **Objective:** Test", "- **Completion condition:** tests pass", "- **Evaluator:** python3 -B -m unittest",
            "- **Out of scope:** none", "- **Ultimate goal:** keep vault verified", "",
        ]
        self.path.write_text("\n".join(lines), encoding="utf-8")
        return self.session_id

    def __exit__(self, *_exc) -> None:
        self.path.unlink(missing_ok=True)


def stripped_env() -> dict:
    env = os.environ.copy()
    for marker in ("DSH_SESSION_ID", "DSH_HOME", "DSH_SESSION_JSONL"):
        env.pop(marker, None)
    return env


class TestDeepseekAdapter(unittest.TestCase):
    def test_inert_without_dsh_markers(self):
        """DeepSeek-keyed: refuses to act when no DSH environment marker is present."""
        env = stripped_env()
        env["CLAUDE_PROJECT_DIR"] = str(VAULT_ROOT)
        proc = subprocess.run(
            [sys.executable, str(ADAPTER), "pre-prompt"],
            input=json.dumps({"session_id": "x", "prompt": "halo"}),
            text=True,
            capture_output=True,
            cwd=VAULT_ROOT,
            env=env,
        )
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(proc.stdout.strip(), "")

    def test_pre_prompt_injects_governance(self):
        payload = {"session_id": "test-session-123", "prompt": "kerjakan riset ini"}
        rc, out, _ = run_adapter("pre-prompt", payload)
        self.assertEqual(rc, 0)
        self.assertIn("injectSteps", out)
        steps = out["injectSteps"]
        self.assertGreaterEqual(len(steps), 1)
        self.assertIn("Governance active", steps[0]["ephemeralMessage"])
        self.assertIn("Goal Contract", steps[0]["ephemeralMessage"])

    def test_pre_tool_allows_safe_read(self):
        payload = {
            "session_id": "test-session-123",
            "tool_name": "read",
            "tool_input": {"file_path": str(VAULT_ROOT / "SCOPE.md")},
        }
        rc, out, _ = run_adapter("pre-tool", payload)
        self.assertEqual(rc, 0)
        self.assertEqual(out.get("decision"), "allow")

    def test_pre_tool_denies_write_without_goal_contract(self):
        with tempfile.TemporaryDirectory() as tmp:
            transcript_path = Path(tmp) / "transcript.jsonl"
            transcript_path.write_text(
                json.dumps({"type": "assistant/message", "content": "## Goal Contract\n- **Objective:** x"}) + "\n",
                encoding="utf-8",
            )
            payload = {
                "session_id": "test-dsh-no-contract",
                "tool_name": "write",
                "tool_input": {"file_path": str(VAULT_ROOT / "docs" / "test.md"), "content": "# Test"},
            }
            rc, out, _ = run_adapter("pre-tool", payload, env_extra={"DSH_SESSION_JSONL": str(transcript_path)})
            self.assertEqual(rc, 0)
            self.assertEqual(out.get("decision"), "deny")
            self.assertIn("no approved Goal Contract recorded", out.get("reason", ""))

    def test_pre_tool_allows_write_with_recorded_contract_file(self):
        with approved_contract(scope=("docs/",)) as session_id:
            payload = {
                "session_id": session_id,
                "tool_name": "write",
                "tool_input": {"file_path": str(VAULT_ROOT / "docs" / "test.md"), "content": "# Test"},
            }
            rc, out, _ = run_adapter("pre-tool", payload)
            self.assertEqual(rc, 0)
            self.assertEqual(out.get("decision"), "allow")
            payload["tool_input"]["file_path"] = str(VAULT_ROOT / "scripts" / "x.py")
            rc, out, _ = run_adapter("pre-tool", payload)
            self.assertEqual(out.get("decision"), "deny")
            self.assertIn("outside the approved write_scope", out.get("reason", ""))

    def test_pre_tool_denies_broad_git_add(self):
        payload = {
            "session_id": "test-session-123",
            "tool_name": "bash",
            "tool_input": {"command": "git add ."},
        }
        rc, out, _ = run_adapter("pre-tool", payload)
        self.assertEqual(rc, 0)
        self.assertEqual(out.get("decision"), "deny")
        self.assertIn("broad staging", out.get("reason", ""))

    def test_pre_tool_denies_write_outside_user_path(self):
        # Sensitive external paths remain hard-denied under interactive-approval mode
        payload = {
            "session_id": "test-session-123",
            "tool_name": "write",
            "tool_input": {
                "file_path": str(Path.home() / ".ssh" / "id_rsa"),
                "content": "x",
            },
        }
        rc, out, _ = run_adapter("pre-tool", payload)
        self.assertEqual(rc, 0)
        self.assertEqual(out.get("decision"), "deny")
        self.assertIn("outside the vault", out.get("reason", ""))

    def test_pre_tool_allows_read_outside_user_path(self):
        payload = {
            "session_id": "test-session-123",
            "tool_name": "read",
            "tool_input": {"file_path": str(Path.home() / "Downloads" / "reference.md")},
        }
        rc, out, _ = run_adapter("pre-tool", payload)
        self.assertEqual(rc, 0)
        self.assertEqual(out.get("decision"), "allow")

    def test_pre_tool_denies_shell_write_outside_vault(self):
        payload = {
            "session_id": "test-session-123",
            "tool_name": "bash",
            "tool_input": {"command": f"rm -rf {Path.home()}/.ssh"},
        }
        rc, out, _ = run_adapter("pre-tool", payload)
        self.assertEqual(rc, 0)
        self.assertEqual(out.get("decision"), "deny")
        self.assertIn("outside the vault", out.get("reason", ""))

    def test_pre_tool_denies_ordinary_external_write_without_named_authorization(self):
        payload = {
            "session_id": "test-session-123",
            "tool_name": "write",
            "tool_input": {
                "file_path": str(Path.home() / "Documents" / "external-project" / "notes.md"),
                "content": "x",
            },
        }
        rc, out, _ = run_adapter("pre-tool", payload)
        self.assertEqual(rc, 0)
        self.assertEqual(out.get("decision"), "deny")
        self.assertIn("VAULT_ALLOW_EXTERNAL", out.get("reason", ""))

    def test_present_hook_that_cannot_run_denies(self):
        import importlib.util

        spec = importlib.util.spec_from_file_location("deepseek_adapter_runner", ADAPTER)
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
        self.assertIsNotNone(res, "a shipped hook that cannot run must not look like an absent hook")
        self.assertEqual(res.returncode, 2)
        self.assertIn("fails closed", res.stderr)
        self.assertIsNone(mod.run_canonical_hook("no-such-hook.py", {}))

    def test_pre_tool_denies_when_boundary_guard_is_unavailable(self):
        import importlib.util

        spec = importlib.util.spec_from_file_location("deepseek_adapter_mod", ADAPTER)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        mod.run_canonical_hook = lambda *_args, **_kwargs: None
        import io
        from contextlib import redirect_stdout

        buf = io.StringIO()
        with redirect_stdout(buf):
            mod.handle_pre_tool({
                "session_id": "test-session-123",
                "tool_name": "write",
                "tool_input": {"file_path": str(VAULT_ROOT / "work" / "x.md"), "content": "x"},
            })
        out = json.loads(buf.getvalue())
        self.assertEqual(out.get("decision"), "deny")
        self.assertIn("failing closed", out.get("reason", ""))

    def test_pre_tool_dispatches_discussion_intake_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            transcript_path = Path(tmp) / "transcript.jsonl"
            transcript_path.write_text(
                json.dumps({"type": "assistant/message", "content": "## Goal Contract\nObjective: test\nCompletion condition: test"}) + "\n",
                encoding="utf-8",
            )
            payload = {
                "session_id": "test-session-intake",
                "tool_name": "write",
                "tool_input": {"file_path": "work/drafts/sample.md", "content": "# Draft"},
            }
            rc, out, _ = run_adapter("pre-tool", payload, env_extra={"DSH_SESSION_JSONL": str(transcript_path)})
            self.assertEqual(rc, 0)
            self.assertEqual(out.get("decision"), "deny")
            self.assertIn("Blocked by discussion intake discipline", out.get("reason", ""))

    def test_pre_tool_dispatches_incident_gate(self):
        vault = _make_isolated_vault(self, "deepseek-adapter.py")
        inc_dir = vault / ".agents" / "incidents"
        inc_dir.mkdir(parents=True, exist_ok=True)
        inc_file = inc_dir / "INC-6666-dsh-test.md"
        inc_file.write_text(
            "---\n"
            "id: INC-6666\n"
            "trigger_class: bash_command\n"
            "activation_predicate:\n"
            "  token: 'forbidden_dsh_token'\n"
            "status: active\n"
            "---\n",
            encoding="utf-8",
        )
        try:
            payload = {
                "session_id": "test-session-inc",
                "tool_name": "bash",
                "tool_input": {"command": "sh forbidden_dsh_token.sh"},
            }
            rc, out, _ = run_adapter("pre-tool", payload, vault=vault)
            self.assertEqual(rc, 0)
            self.assertEqual(out.get("decision"), "deny")
            self.assertIn("Blocked by incident gate [INC-6666]", out.get("reason", ""))
        finally:
            inc_file.unlink(missing_ok=True)

    def test_pre_tool_check_block_propagates_as_deny_in_isolated_vault(self):
        live_inc = VAULT_ROOT / ".agents" / "incidents"
        live_before = _snapshot_tree(live_inc) if live_inc.exists() else {}
        vault = _make_isolated_vault(self, "deepseek-adapter.py")
        _install_check_and_record(vault, "INC-6667", "dsh-adapter-sentinel", SENTINEL_CHECK)
        payload = {
            "session_id": "test-session-check",
            "tool_name": "write",
            "tool_input": {"file_path": "docs/design/adapter-check-sentinel.md", "content": "x"},
        }
        rc, out, _ = run_adapter("pre-tool", payload, env_extra={"CARIK_PEER_RUN": ""}, vault=vault)
        self.assertEqual(rc, 0)
        self.assertEqual(out.get("decision"), "deny")
        self.assertIn("Blocked by incident gate [INC-6667] (pre_tool_check)", out.get("reason", ""))
        live_after = _snapshot_tree(live_inc) if live_inc.exists() else {}
        self.assertEqual(live_before, live_after, "tests must not touch the live vault incident store")
        self.assertFalse((VAULT_ROOT / ".agents" / "hooks" / "checks" / "dsh-adapter-sentinel.py").exists())

    def test_edit_replace_all_post_image_matches_real_resulting_text(self):
        vault = _make_isolated_vault(self, "deepseek-adapter.py")
        dump = vault / "dump.json"
        _install_check_and_record(vault, "INC-6668", "dsh-dump", _dump_check_body(dump))
        target = vault / "docs" / "design" / "x.md"
        target.parent.mkdir(parents=True)
        original = "a b a\n"
        target.write_text(original, encoding="utf-8")

        def posted(args: dict):
            if dump.exists():
                dump.unlink()
            rc, _, err = run_adapter(
                "pre-tool",
                {"session_id": "s", "tool_name": "edit", "tool_input": {"file_path": "docs/design/x.md", **args}},
                env_extra={"CARIK_PEER_RUN": ""},
                vault=vault,
            )
            self.assertEqual(rc, 0, err)
            return json.loads(dump.read_text(encoding="utf-8"))

        self.assertEqual(posted({"old_string": "a", "new_string": "Z", "replace_all": True}), original.replace("a", "Z"))
        # The adapter forwards new_string as `content` too; it must never become the post-image.
        self.assertIsNone(posted({"old_string": "a", "new_string": "Z"}))
        self.assertEqual(posted({"old_string": "b", "new_string": "Q"}), "a Q a\n")

    def test_post_tool_dispatches_artifact_preview_gate(self):
        payload = {
            "session_id": "test-session-preview",
            "tool_name": "write",
            "tool_input": {"file_path": "README.md", "content": "# Test preview"},
        }
        rc, out, _ = run_adapter("post-tool", payload)
        self.assertEqual(rc, 0)
        self.assertIn("Artifact preview generated:", out.get("reminder", ""))

    def test_stop_token_incident_does_not_block_turn_end(self):
        vault = _make_isolated_vault(self, "deepseek-adapter.py")
        inc_dir = vault / ".agents" / "incidents"
        inc_dir.mkdir(parents=True, exist_ok=True)
        inc_file = inc_dir / "INC-6667-dsh-stop-test.md"
        inc_file.write_text(
            "---\n"
            "id: INC-6667\n"
            "trigger_class: stop_token\n"
            "activation_predicate:\n"
            "  token: 'forbidden_dsh_stop_token'\n"
            "status: active\n"
            "---\n",
            encoding="utf-8",
        )
        try:
            payload = {
                "session_id": f"test-dsh-inc-stop-{os.getpid()}",
                "last_assistant_message": "forbidden_dsh_stop_token message",
            }
            rc, out, _ = run_adapter("stop", payload, vault=vault)
            self.assertEqual(rc, 0)
            self.assertNotEqual(out.get("decision"), "continue")
        finally:
            inc_file.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
