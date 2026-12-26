#!/usr/bin/env python3
"""Focused regression tests for the Codex hook protocol adapter."""
from __future__ import annotations

import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

PATH = Path(__file__).with_name("codex-adapter.py")
HOOKS_SRC = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("codex_adapter", PATH)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(MODULE)

def _make_isolated_vault(case: unittest.TestCase, adapter_name: str) -> Path:
    """Temp vault holding only the adapter, its lib/, and incident-gate.py (never the live vault)."""
    tmp = Path(tempfile.mkdtemp(prefix="carik_adapter_iso_"))
    case.addCleanup(shutil.rmtree, tmp, True)
    hooks = tmp / ".agents" / "hooks"
    hooks.mkdir(parents=True)
    for name in (adapter_name, "incident-gate.py"):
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



class AdapterTests(unittest.TestCase):
    def test_extracts_every_patch_target_once(self) -> None:
        payload = {
            "tool_input": {
                "command": "*** Begin Patch\n*** Update File: work/a.md\n*** Move to: work/b.md\n*** Add File: docs/c.md\n*** Update File: work/a.md\n*** End Patch"
            }
        }
        self.assertEqual(MODULE.patch_paths(payload), ["work/a.md", "docs/c.md", "work/b.md"])

    def test_malformed_payload_fails_open(self) -> None:
        with patch.object(sys, "stdin", io.StringIO("not json")):
            self.assertEqual(MODULE.load_payload(), {})

    def test_file_payload_preserves_session_and_projects_only_target_text(self) -> None:
        payload = {
            "session_id": "session",
            "tool_input": {"command": "unused"},
        }
        translated = MODULE.file_payload(
            payload, "work/a.md", "Add", "*** Add File: work/a.md\n+source_id: own"
        )
        self.assertEqual(translated["session_id"], "session")
        self.assertEqual(translated["tool_input"]["file_path"], "work/a.md")
        self.assertEqual(translated["tool_input"]["content"], "source_id: own")

    def test_multifile_patch_does_not_share_citations(self) -> None:
        payload = {
            "tool_input": {
                "command": "*** Begin Patch\n*** Add File: work/a.md\n+source_id: registered\n*** Add File: work/b.md\n+uncited\n*** End Patch"
            }
        }
        contents = [
            MODULE.file_payload(payload, path, action, section, source_path)["tool_input"]["content"]
            for path, action, section, source_path in MODULE.patch_targets(payload)
        ]
        self.assertEqual(contents, ["source_id: registered", "uncited"])

    def test_projection_removes_deleted_citation(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "artifact.md"
            target.write_text("title\nsource_id: registered\n", encoding="utf-8")
            projected = MODULE.projected_text(
                str(target), "Update", "*** Update File: artifact.md\n@@\n-source_id: registered\n+replacement"
            )
        self.assertNotIn("source_id: registered", projected)
        self.assertIn("replacement", projected)

    def test_move_projects_source_content_at_destination(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.md"
            source.write_text("source_id: registered\n", encoding="utf-8")
            payload = {
                "tool_input": {
                    "command": f"*** Begin Patch\n*** Update File: {source}\n*** Move to: work/destination.md\n*** End Patch"
                }
            }
            path, action, section, source_path = MODULE.patch_targets(payload)[0]
            translated = MODULE.file_payload(payload, path, action, section, source_path)
        self.assertEqual(path, "work/destination.md")
        self.assertEqual(translated["tool_input"]["content"], "source_id: registered")

    def test_stop_yield_emits_valid_empty_json(self) -> None:
        completed = MODULE.subprocess.CompletedProcess([], 0, stdout="", stderr="")
        output = io.StringIO()
        with patch.object(sys, "stdout", output):
            self.assertEqual(MODULE.emit(completed, "Stop"), 0)
        self.assertEqual(json.loads(output.getvalue()), {})

    def test_stop_block_strips_claude_specific_context(self) -> None:
        body = {
            "decision": "block",
            "reason": "retry",
            "hookSpecificOutput": {"hookEventName": "Stop", "additionalContext": "claude"},
        }
        completed = MODULE.subprocess.CompletedProcess(
            [], 0, stdout=json.dumps(body), stderr=""
        )
        output = io.StringIO()
        with patch.object(sys, "stdout", output):
            self.assertEqual(MODULE.emit(completed, "Stop"), 0)
        self.assertEqual(json.loads(output.getvalue()), {"decision": "block", "reason": "retry"})

    def test_probe_requires_temp_directory(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            forbidden = Path(directory).parent / "not-authorized-probe"
            with patch.dict(MODULE.os.environ, {"VAULT_HOOK_PROBE_DIR": str(forbidden)}):
                MODULE.record_probe({"hook_event_name": "Stop"}, "direct", "menu")
            self.assertFalse(forbidden.exists())

    def test_direct_git_guard_blocks_broad_staging(self) -> None:
        payload = {
            "session_id": "fixture-session",
            "hook_event_name": "PreToolUse",
            "tool_name": "Bash",
            "tool_input": {"command": "git add -A"},
        }
        result = subprocess.run(
            [sys.executable, str(PATH), "direct", "git-scope-guard.py"],
            input=json.dumps(payload),
            text=True,
            capture_output=True,
            cwd=MODULE.ROOT,
            check=False,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("broad staging", result.stderr)

    def test_patch_outside_prose_roots_yields(self) -> None:
        payload = {
            "session_id": "fixture-session",
            "hook_event_name": "PreToolUse",
            "tool_name": "apply_patch",
            "tool_input": {
                "command": "*** Begin Patch\n*** Update File: /private/tmp/probe.txt\n@@\n-before\n+after\n*** End Patch"
            },
        }
        result = subprocess.run(
            [sys.executable, str(PATH), "patch-pre"],
            input=json.dumps(payload),
            text=True,
            capture_output=True,
            cwd=MODULE.ROOT / "docs",
            check=False,
        )
        self.assertEqual(result.returncode, 0)


    def test_present_hook_that_cannot_run_denies_and_absent_guard_denies(self) -> None:
        def _boom(*_a, **_k):
            raise subprocess.TimeoutExpired(cmd="hook", timeout=30)

        with patch.object(MODULE.subprocess, "run", _boom):
            res = MODULE.run_hook("goal-contract-gate.py", {"tool_name": "Write", "tool_input": {}})
        self.assertIsNotNone(res, "a shipped hook that cannot run must not look like an absent hook")
        self.assertEqual(res.returncode, 2)
        self.assertIn("fails closed", res.stderr)
        self.assertIsNone(MODULE.run_hook("no-such-hook.py", {}))
        with patch.object(MODULE, "run_hook", lambda *_a, **_k: None), patch("sys.stderr", new_callable=io.StringIO) as err:
            rc = MODULE.direct({"hook_event_name": "PreToolUse"}, "vault-boundary-guard.py")
        self.assertEqual(rc, 2)
        self.assertIn("failing closed", err.getvalue())

    def test_direct_incident_gate_blocks(self) -> None:
        vault = _make_isolated_vault(self, "codex-adapter.py")
        inc_dir = vault / ".agents" / "incidents"
        inc_dir.mkdir(parents=True, exist_ok=True)
        inc_file = inc_dir / "INC-7777-codex-test.md"
        inc_file.write_text(
            "---\n"
            "id: INC-7777\n"
            "trigger_class: bash_command\n"
            "activation_predicate:\n"
            "  token: 'forbidden_codex_token'\n"
            "status: active\n"
            "---\n",
            encoding="utf-8",
        )
        try:
            payload = {
                "session_id": "fixture-session",
                "hook_event_name": "PreToolUse",
                "tool_name": "Bash",
                "tool_input": {"command": "sh forbidden_codex_token.sh"},
            }
            result = self._codex(vault, "direct", payload, "incident-gate.py")
            self.assertEqual(result.returncode, 2)
            self.assertIn("Blocked by incident gate [INC-7777]", result.stderr)
        finally:
            inc_file.unlink(missing_ok=True)

    def _codex(self, vault: Path, mode: str, payload: dict, *extra: str) -> subprocess.CompletedProcess:
        env = {k: v for k, v in os.environ.items() if k != "CARIK_PEER_RUN"}
        env["CLAUDE_PROJECT_DIR"] = str(vault)
        env["AGENT_PROJECT_DIR"] = str(vault)
        return subprocess.run(
            [sys.executable, str(vault / ".agents" / "hooks" / "codex-adapter.py"), mode, *extra],
            input=json.dumps(payload),
            text=True,
            capture_output=True,
            cwd=vault,
            env=env,
            check=False,
        )

    def test_pre_tool_check_block_propagates_as_deny_in_isolated_vault(self) -> None:
        live_before = _snapshot_tree(MODULE.ROOT / ".agents" / "incidents") if (MODULE.ROOT / ".agents" / "incidents").exists() else {}
        vault = _make_isolated_vault(self, "codex-adapter.py")
        _install_check_and_record(vault, "INC-7778", "codex-adapter-sentinel", SENTINEL_CHECK)
        for rel, expected in (("docs/design/adapter-check-sentinel.md", 2), ("docs/design/adapter-check-other.md", 0)):
            payload = {
                "session_id": "fixture-session",
                "hook_event_name": "PreToolUse",
                "tool_name": "Write",
                "tool_input": {"file_path": rel, "content": "x"},
            }
            result = self._codex(vault, "direct", payload, "incident-gate.py")
            self.assertEqual(result.returncode, expected, result.stderr)
            if expected == 2:
                self.assertIn("Blocked by incident gate [INC-7778] (pre_tool_check)", result.stderr)
        # apply_patch through the adapter is gated too
        patch_text = "*** Begin Patch\n*** Add File: docs/design/adapter-check-sentinel.md\n+x\n*** End Patch\n"
        patched = self._codex(vault, "patch-pre", {"hook_event_name": "PreToolUse", "tool_name": "apply_patch", "tool_input": {"command": patch_text}})
        self.assertEqual(patched.returncode, 2, patched.stderr)
        live_after = _snapshot_tree(MODULE.ROOT / ".agents" / "incidents") if (MODULE.ROOT / ".agents" / "incidents").exists() else {}
        self.assertEqual(live_before, live_after, "tests must not touch the live vault incident store")
        self.assertFalse((MODULE.ROOT / ".agents" / "hooks" / "checks" / "codex-adapter-sentinel.py").exists())

    def test_edit_replace_all_and_apply_patch_post_images_match_real_resulting_text(self) -> None:
        vault = _make_isolated_vault(self, "codex-adapter.py")
        dump = vault / "dump.json"
        _install_check_and_record(vault, "INC-7779", "codex-dump", _dump_check_body(dump))
        target = vault / "docs" / "design" / "x.md"
        target.parent.mkdir(parents=True)
        original = "a b a\nline2\n"
        target.write_text(original, encoding="utf-8")

        def posted() -> object:
            value = json.loads(dump.read_text(encoding="utf-8"))
            dump.unlink()
            return value

        # Native Edit with replace_all reaches the gate unchanged.
        edit = {"hook_event_name": "PreToolUse", "tool_name": "Edit",
                "tool_input": {"file_path": "docs/design/x.md", "old_string": "a", "new_string": "Z", "replace_all": True}}
        self.assertEqual(self._codex(vault, "direct", edit, "incident-gate.py").returncode, 0)
        self.assertEqual(posted(), original.replace("a", "Z"))

        # apply_patch Update: exact resulting text, trailing newline preserved.
        patch_update = (
            "*** Begin Patch\n*** Update File: docs/design/x.md\n@@\n-a b a\n+Z b Z\n line2\n*** End Patch\n"
        )
        upd = {"hook_event_name": "PreToolUse", "tool_name": "apply_patch", "tool_input": {"command": patch_update}}
        self.assertEqual(self._codex(vault, "patch-pre", upd).returncode, 0)
        self.assertEqual(posted(), "Z b Z\nline2\n")

        # apply_patch Add: exact new file text.
        patch_add = "*** Begin Patch\n*** Add File: docs/design/new.md\n+hello\n+world\n*** End Patch\n"
        add = {"hook_event_name": "PreToolUse", "tool_name": "apply_patch", "tool_input": {"command": patch_add}}
        self.assertEqual(self._codex(vault, "patch-pre", add).returncode, 0)
        self.assertEqual(posted(), "hello\nworld\n")

        # A hunk whose old block is absent cannot be projected: post_image is null, never fabricated.
        patch_miss = "*** Begin Patch\n*** Update File: docs/design/x.md\n@@\n-not present\n+q\n*** End Patch\n"
        miss = {"hook_event_name": "PreToolUse", "tool_name": "apply_patch", "tool_input": {"command": patch_miss}}
        self.assertEqual(self._codex(vault, "patch-pre", miss).returncode, 0)
        self.assertIsNone(posted())

    def test_exact_post_image_refuses_ambiguous_or_anchored_hunks(self) -> None:
        exact = MODULE.exact_post_image
        original = "x\ndup\ny\ndup\nz\n"
        self.assertIsNone(exact("Update", "*** Update File: f\n@@\n-dup\n+new\n", original), "repeated block")
        self.assertIsNone(exact("Update", "*** Update File: f\n@@ def anchor\n-x\n+new\n", original), "@@ anchor")
        self.assertIsNone(exact("Update", "*** Update File: f\n@@\n-z\n+new\n*** End of File\n", original), "End of File")
        self.assertIsNone(exact("Update", "*** Update File: f\n@@\n+only added\n", original), "no old lines")
        self.assertIsNone(exact("Update", "*** Update File: f\n@@\n-absent\n+new\n", original))
        self.assertIsNone(exact("Update", "*** Update File: f\n@@\n-x\n+new\n", None), "unreadable source")
        self.assertEqual(exact("Update", "*** Update File: f\n@@\n x\n-dup\n+new\n", original), "x\nnew\ny\ndup\nz\n")
        self.assertIsNone(exact("Delete", "*** Delete File: f\n", original))

    def test_move_endpoints_never_share_post_image(self) -> None:
        vault = _make_isolated_vault(self, "codex-adapter.py")
        source = vault / "docs" / "design" / "src.md"
        source.parent.mkdir(parents=True)
        source.write_text("alpha\n", encoding="utf-8")
        payload = {"tool_input": {"command": (
            "*** Begin Patch\n*** Update File: docs/design/src.md\n*** Move to: docs/design/dst.md\n"
            "@@\n-alpha\n+beta\n*** End Patch\n")}}
        with patch.object(MODULE, "ROOT", vault):
            path, action, section, source_path = MODULE.patch_targets(payload)[0]
            dst = MODULE.file_payload(payload, path, action, section, source_path)["tool_input"]
            src = MODULE.file_payload(payload, source_path, action, section, source_path, move_source=True)["tool_input"]
        self.assertEqual((path, source_path), ("docs/design/dst.md", "docs/design/src.md"))
        self.assertEqual(dst["post_image"], "beta\n")
        self.assertEqual(src, {"file_path": "docs/design/src.md", "content": ""})

        # End to end: a check that blocks any post_image containing "beta" fires on the destination
        # only; the vacated source endpoint carries no post_image.
        dump = vault / "seen.jsonl"
        _install_check_and_record(vault, "INC-7780", "codex-move", (
            "import json, sys, pathlib\n"
            "d = json.load(sys.stdin)\n"
            f"with pathlib.Path({str(dump)!r}).open('a') as fh:\n"
            "    fh.write(json.dumps([d['paths'], d['post_image']]) + '\\n')\n"
        ))
        res = self._codex(vault, "patch-pre", {"hook_event_name": "PreToolUse", "tool_name": "apply_patch", "tool_input": payload["tool_input"]})
        self.assertEqual(res.returncode, 0, res.stderr)
        seen = [json.loads(line) for line in dump.read_text(encoding="utf-8").splitlines()]
        self.assertIn([["docs/design/src.md"], None], seen)
        self.assertIn([["docs/design/dst.md"], "beta\n"], seen)

    def test_oversize_source_is_not_read(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            big = Path(directory) / "big.md"
            big.write_bytes(b"a" * (1024 * 1024 + 1))
            small = Path(directory) / "small.md"
            small.write_text("ok\n", encoding="utf-8")
            reads: list = []
            real_read = MODULE.os.read

            def spy(fd, n):
                reads.append(n)
                return real_read(fd, n)

            with patch.object(MODULE.os, "read", side_effect=spy):
                self.assertIsNone(MODULE.read_source_text(str(big)))
                self.assertEqual(reads, [], "oversized file is rejected by fstat before any read")
                self.assertEqual(MODULE.read_source_text(str(small)), "ok\n")
            self.assertEqual(len(reads), 1, "source is read exactly once")
            payload = {"tool_input": {"command": f"*** Begin Patch\n*** Update File: {big}\n@@\n-a\n+b\n*** End Patch\n"}}
            path, action, section, source_path = MODULE.patch_targets(payload)[0]
            translated = MODULE.file_payload(payload, path, action, section, source_path)["tool_input"]
            self.assertNotIn("post_image", translated)

    def test_patch_pre_dispatches_discussion_intake_gate(self) -> None:
        payload = {
            "session_id": "fixture-session",
            "hook_event_name": "PreToolUse",
            "tool_name": "apply_patch",
            "tool_input": {
                "command": "*** Begin Patch\n*** Add File: work/drafts/sample.md\n+# Draft content\n*** End Patch"
            },
        }
        result = subprocess.run(
            [sys.executable, str(PATH), "patch-pre"],
            input=json.dumps(payload),
            text=True,
            capture_output=True,
            cwd=MODULE.ROOT,
            check=False,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("Blocked by discussion intake discipline", result.stderr)

    def test_patch_post_dispatches_artifact_preview_gate(self) -> None:
        payload = {
            "session_id": "fixture-session",
            "hook_event_name": "PostToolUse",
            "tool_name": "apply_patch",
            "tool_input": {
                "command": "*** Begin Patch\n*** Add File: README.md\n+# New preview test\n*** End Patch"
            },
        }
        result = subprocess.run(
            [sys.executable, str(PATH), "patch-post"],
            input=json.dumps(payload),
            text=True,
            capture_output=True,
            cwd=MODULE.ROOT,
            check=False,
        )
        self.assertEqual(result.returncode, 0)
        self.assertIn("Artifact preview generated:", result.stderr)

    def test_patch_pre_gates_write_and_edit_payloads(self) -> None:
        inputs = {
            "Write": {"file_path": "docs/design/ADAPTER-PROBE-NO-WRITE.md", "content": "candidate"},
            "Edit": {"path": "docs/design/README.md", "old_string": "a", "new_string": "b"},
        }
        for tool_name, tool_input in inputs.items():
            calls = []
            payload = {"tool_name": tool_name, "tool_input": tool_input}
            with patch.object(
                MODULE, "run_hook", lambda script, p, args=None: calls.append((script, p["tool_input"]["file_path"]))
            ):
                self.assertEqual(MODULE.patch_pre(payload), 0)
            path = tool_input.get("file_path") or tool_input["path"]
            self.assertIn(("goal-contract-gate.py", path), calls, tool_name)
            self.assertIn(("incident-gate.py", path), calls, tool_name)

    def test_patch_post_runs_reminders_for_write(self) -> None:
        calls = []
        payload = {"tool_name": "Write", "tool_input": {"file_path": "docs/design/x.md", "content": "c"}}
        with patch.object(MODULE, "run_hook", lambda script, p, args=None: calls.append(script)):
            self.assertEqual(MODULE.patch_post(payload), 0)
        self.assertEqual(["frontmatter-reminder.py", "artifact-preview-gate.py"], calls)

    def test_patch_pre_gates_delete_and_both_move_endpoints_p3_epoch(self) -> None:
        del_calls = []
        del_payload = {
            "tool_name": "apply_patch",
            "tool_input": {"command": "*** Begin Patch\n*** Delete File: scripts/old.py\n*** End Patch"},
        }
        with patch.object(
            MODULE, "run_hook", lambda script, p, args=None: del_calls.append((script, p["tool_input"]["file_path"]))
        ):
            self.assertEqual(MODULE.patch_pre(del_payload), 0)
        self.assertIn(("goal-contract-gate.py", "scripts/old.py"), del_calls)
        self.assertIn(("incident-gate.py", "scripts/old.py"), del_calls)

        mv_calls = []
        mv_payload = {
            "tool_name": "apply_patch",
            "tool_input": {
                "command": "*** Begin Patch\n*** Update File: scripts/a.py\n*** Move to: docs/b.md\n+x\n*** End Patch"
            },
        }
        with patch.object(
            MODULE, "run_hook", lambda script, p, args=None: mv_calls.append((script, p["tool_input"]["file_path"]))
        ):
            self.assertEqual(MODULE.patch_pre(mv_payload), 0)
        self.assertIn(("goal-contract-gate.py", "scripts/a.py"), mv_calls)
        self.assertIn(("goal-contract-gate.py", "docs/b.md"), mv_calls)
        self.assertIn(("incident-gate.py", "scripts/a.py"), mv_calls)
        self.assertIn(("incident-gate.py", "docs/b.md"), mv_calls)

    def _emit_capture(self, event: str, stdout: str, rc: int = 0, stderr: str = "") -> tuple[int, str, str]:
        completed = MODULE.subprocess.CompletedProcess([], rc, stdout=stdout, stderr=stderr)
        out, err = io.StringIO(), io.StringIO()
        with patch.object(sys, "stdout", out), patch.object(sys, "stderr", err):
            code = MODULE.emit(completed, event)
        return code, out.getvalue(), err.getvalue()

    def _assert_codex_wire(self, event: str, raw: str) -> dict:
        parsed = json.loads(raw)
        self.assertIsInstance(parsed, dict)
        universal = {"continue": bool, "stopReason": str, "suppressOutput": bool, "systemMessage": str}
        allowed = {**universal, "decision": str, "reason": str}
        if event == "UserPromptSubmit":
            allowed["hookSpecificOutput"] = dict
        self.assertLessEqual(set(parsed.keys()), set(allowed.keys()), f"unknown keys for {event}: {parsed}")
        for key, value in parsed.items():
            self.assertIsInstance(value, allowed[key], f"wrong type for {key}: {value!r}")
        if "decision" in parsed:
            self.assertEqual(parsed["decision"], "block")
            self.assertTrue(isinstance(parsed.get("reason"), str) and parsed["reason"].strip())
        if "hookSpecificOutput" in parsed:
            hso = parsed["hookSpecificOutput"]
            self.assertLessEqual(set(hso.keys()), {"hookEventName", "additionalContext"})
            self.assertEqual(hso.get("hookEventName"), "UserPromptSubmit")
            self.assertTrue(isinstance(hso.get("additionalContext"), str) and hso["additionalContext"].strip())
        return parsed

    def test_ups_drops_non_schema_interview_status_fields(self) -> None:
        for body in (
            {"status": "unavailable"},
            {"status": "pending", "session_id": "s", "turn": 1},
            {"decision": "allow", "reason": "ok", "status": "ok"},
        ):
            code, out, _ = self._emit_capture("UserPromptSubmit", json.dumps(body))
            self.assertEqual(code, 0)
            self.assertEqual(self._assert_codex_wire("UserPromptSubmit", out), {})

    def test_ups_preserves_governance_reminder_and_strips_extra_hso_keys(self) -> None:
        body = {
            "hookSpecificOutput": {
                "hookEventName": "UserPromptSubmit",
                "additionalContext": "Governance active",
                "extra": "drop-me",
            },
            "status": "ignored",
        }
        code, out, _ = self._emit_capture("UserPromptSubmit", json.dumps(body))
        self.assertEqual(code, 0)
        self.assertEqual(
            self._assert_codex_wire("UserPromptSubmit", out),
            {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": "Governance active"}},
        )
        blank = {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": "   "}}
        _, blank_out, _ = self._emit_capture("UserPromptSubmit", json.dumps(blank))
        self.assertEqual(self._assert_codex_wire("UserPromptSubmit", blank_out), {})

    def test_ups_block_rewrites_stop_event_name_and_fills_missing_reason(self) -> None:
        blocked = {
            "decision": "block",
            "reason": "faulted-session:.agents/sessions/s",
            "hookSpecificOutput": {"hookEventName": "Stop", "additionalContext": "Repair first."},
        }
        code, out, _ = self._emit_capture("UserPromptSubmit", json.dumps(blocked))
        self.assertEqual(code, 0)
        self.assertEqual(
            self._assert_codex_wire("UserPromptSubmit", out),
            {
                "decision": "block",
                "reason": "faulted-session:.agents/sessions/s",
                "hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": "Repair first."},
            },
        )
        for bad_reason in (
            {"decision": "block"},
            {"decision": "block", "reason": ""},
            {"decision": "block", "reason": "   "},
            {"decision": "block", "reason": 123},
        ):
            _, res_out, _ = self._emit_capture("UserPromptSubmit", json.dumps(bad_reason))
            parsed = self._assert_codex_wire("UserPromptSubmit", res_out)
            self.assertEqual(parsed["decision"], "block")
            self.assertTrue(parsed["reason"].strip())

    def test_ups_universal_keys_and_malformed_or_plain_stdout(self) -> None:
        universal = {
            "continue": False,
            "stopReason": "halt",
            "suppressOutput": True,
            "systemMessage": "note",
            "status": "drop",
        }
        _, out, _ = self._emit_capture("UserPromptSubmit", json.dumps(universal))
        self.assertEqual(
            self._assert_codex_wire("UserPromptSubmit", out),
            {"continue": False, "stopReason": "halt", "suppressOutput": True, "systemMessage": "note"},
        )
        bad_types = {"continue": "yes", "suppressOutput": 1, "systemMessage": 42, "stopReason": None}
        _, bad_out, _ = self._emit_capture("UserPromptSubmit", json.dumps(bad_types))
        self.assertEqual(self._assert_codex_wire("UserPromptSubmit", bad_out), {})
        for bad_json in ("{not valid", "[1, 2, 3]", "  [broken"):
            _, fallback_out, _ = self._emit_capture("UserPromptSubmit", bad_json, rc=0)
            self.assertEqual(self._assert_codex_wire("UserPromptSubmit", fallback_out), {})
        _, plain_out, _ = self._emit_capture("UserPromptSubmit", "plain text context\n", rc=0)
        self.assertEqual(plain_out, "plain text context\n")

    def test_stop_projects_strict_schema_and_handles_non_object_stdout(self) -> None:
        for body in (
            {"status": "unavailable"},
            {"status": "verified", "session_id": "s"},
            {"status": "faulted", "session_id": "s", "diagnostic": "d", "semantic": False},
            {
                "decision": "allow",
                "reason": "ok",
                "hookSpecificOutput": {"hookEventName": "Stop", "additionalContext": "x"},
            },
        ):
            code, out, _ = self._emit_capture("Stop", json.dumps(body))
            self.assertEqual(code, 0)
            self.assertEqual(self._assert_codex_wire("Stop", out), {})

        for bad_reason in (
            {"decision": "block"},
            {"decision": "block", "reason": ""},
            {"decision": "block", "reason": "  "},
            {"decision": "block", "reason": 5},
        ):
            _, res_out, _ = self._emit_capture("Stop", json.dumps(bad_reason))
            self.assertEqual(
                self._assert_codex_wire("Stop", res_out),
                {"decision": "block", "reason": "Hook requested continuation."},
            )

        universal = {
            "continue": True,
            "stopReason": "done",
            "suppressOutput": False,
            "systemMessage": "warn",
            "additionalContext": "drop",
            "hookSpecificOutput": {"hookEventName": "Stop", "additionalContext": "drop"},
        }
        _, uni_out, _ = self._emit_capture("Stop", json.dumps(universal))
        self.assertEqual(
            self._assert_codex_wire("Stop", uni_out),
            {"continue": True, "stopReason": "done", "suppressOutput": False, "systemMessage": "warn"},
        )

        for raw in ("plain text", "{broken", "[1, 2]", "   \n"):
            _, fallback_out, _ = self._emit_capture("Stop", raw, rc=0)
            self.assertEqual(self._assert_codex_wire("Stop", fallback_out), {})

        code, out, err = self._emit_capture("Stop", "", rc=2, stderr="blocked\n")
        self.assertEqual((code, out, err), (2, "", "blocked\n"))

    def test_e2e_codex_adapter_interview_and_governance_hooks_match_wire_schema(self) -> None:
        vault = _make_isolated_vault(self, "codex-adapter.py")
        hooks = vault / ".agents" / "hooks"
        for name in (
            "governance-reminder.py",
            "interview_session_hook.py",
            "interview_session_store.py",
            "interview_credential_redactor.py",
        ):
            shutil.copy2(HOOKS_SRC / name, hooks / name)

        ups_payload = {
            "session_id": "codex-e2e-sid",
            "hook_event_name": "UserPromptSubmit",
            "prompt": "summarize README.md",
        }
        stop_payload = {
            "session_id": "codex-e2e-sid",
            "hook_event_name": "Stop",
            "stop_hook_active": False,
            "last_assistant_message": "Done.",
        }

        gov = self._codex(vault, "direct", ups_payload, "governance-reminder.py")
        self.assertEqual(gov.returncode, 0, gov.stderr)
        gov_parsed = self._assert_codex_wire("UserPromptSubmit", gov.stdout)
        self.assertIn("Governance active", gov_parsed["hookSpecificOutput"]["additionalContext"])

        ups_idle = self._codex(vault, "direct", ups_payload, "interview_session_hook.py", "prompt", "codex")
        self.assertEqual(ups_idle.returncode, 0, ups_idle.stderr)
        self.assertEqual(self._assert_codex_wire("UserPromptSubmit", ups_idle.stdout), {})

        stop_idle = self._codex(vault, "direct", stop_payload, "interview_session_hook.py", "verify", "codex")
        self.assertEqual(stop_idle.returncode, 0, stop_idle.stderr)
        self.assertEqual(self._assert_codex_wire("Stop", stop_idle.stdout), {})

        act = subprocess.run(
            [sys.executable, str(hooks / "interview_session_hook.py"), "activate", "codex", "codex-e2e-sid"],
            input="{}",
            text=True,
            capture_output=True,
            cwd=vault,
            env={**os.environ, "CLAUDE_PROJECT_DIR": str(vault)},
            check=False,
        )
        self.assertEqual(act.returncode, 0, act.stderr)
        session_id = json.loads(act.stdout)["session_id"]

        ups_active = self._codex(vault, "direct", ups_payload, "interview_session_hook.py", "prompt", "codex")
        self.assertEqual(ups_active.returncode, 0, ups_active.stderr)
        self.assertEqual(self._assert_codex_wire("UserPromptSubmit", ups_active.stdout), {})

        stop_active = self._codex(vault, "direct", stop_payload, "interview_session_hook.py", "verify", "codex")
        self.assertEqual(stop_active.returncode, 0, stop_active.stderr)
        stop_parsed = self._assert_codex_wire("Stop", stop_active.stdout)
        self.assertEqual(stop_parsed["decision"], "block")
        self.assertIn("unsealed-turn-1", stop_parsed["reason"])

        fault = subprocess.run(
            [
                sys.executable,
                "-c",
                "import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); "
                "import interview_session_store as s; s.mark_session_faulted(Path(sys.argv[2]), sys.argv[3])",
                str(hooks),
                str(vault),
                session_id,
            ],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(fault.returncode, 0, fault.stderr)

        ups_fault = self._codex(vault, "direct", ups_payload, "interview_session_hook.py", "prompt", "codex")
        self.assertEqual(ups_fault.returncode, 0, ups_fault.stderr)
        ups_fault_parsed = self._assert_codex_wire("UserPromptSubmit", ups_fault.stdout)
        self.assertEqual(ups_fault_parsed["decision"], "block")
        self.assertEqual(ups_fault_parsed["hookSpecificOutput"]["hookEventName"], "UserPromptSubmit")

        stop_fault = self._codex(vault, "direct", stop_payload, "interview_session_hook.py", "verify", "codex")
        self.assertEqual(stop_fault.returncode, 0, stop_fault.stderr)
        self.assertEqual(self._assert_codex_wire("Stop", stop_fault.stdout), {})

    def test_lifecycle_hooks_fail_open_on_timeout_while_pretool_fails_closed(self) -> None:
        def timeout(*_args, **_kwargs):
            raise subprocess.TimeoutExpired(cmd="hook", timeout=30)

        with patch.object(MODULE.subprocess, "run", timeout):
            # UserPromptSubmit advisory hooks fail open (rc=0, empty stdout, no misleading stderr)
            for script, extra in (
                ("governance-reminder.py", None),
                ("interview_session_hook.py", ["prompt", "codex"]),
            ):
                with patch("sys.stdout", new_callable=io.StringIO) as out, patch("sys.stderr", new_callable=io.StringIO) as err:
                    rc = MODULE.direct({"hook_event_name": "UserPromptSubmit", "prompt": "hi"}, script, extra)
                self.assertEqual(rc, 0, script)
                self.assertEqual(out.getvalue(), "", script)
                self.assertEqual(err.getvalue(), "", script)

            # Stop advisory hooks fail open (rc=0, "{}" stdout, no block, no misleading stderr)
            for script, extra in (
                ("incident-gate.py", ["stop"]),
                ("interview_session_hook.py", ["verify", "codex"]),
            ):
                with patch("sys.stdout", new_callable=io.StringIO) as out, patch("sys.stderr", new_callable=io.StringIO) as err:
                    rc = MODULE.direct({"hook_event_name": "Stop", "session_id": "s1"}, script, extra)
                self.assertEqual(rc, 0, script)
                self.assertEqual(out.getvalue(), "{}", script)
                self.assertEqual(err.getvalue(), "", script)

            # PreToolUse safety gates STILL fail closed (rc=2)
            for script in ("vault-boundary-guard.py", "goal-contract-gate.py"):
                with patch("sys.stdout", new_callable=io.StringIO) as out, patch("sys.stderr", new_callable=io.StringIO) as err:
                    rc = MODULE.direct(
                        {"hook_event_name": "PreToolUse", "tool_name": "Write", "tool_input": {"file_path": "docs/a.md"}},
                        script,
                    )
                self.assertEqual(rc, 2, script)
                self.assertIn("fails closed", err.getvalue(), script)

            # patch_post advisory post hooks return 0 with no misleading "Blocked ... fails closed" stderr
            with patch("sys.stdout", new_callable=io.StringIO) as out, patch("sys.stderr", new_callable=io.StringIO) as err:
                rc = MODULE.patch_post({"tool_name": "Write", "tool_input": {"file_path": "docs/a.md"}})
            self.assertEqual(rc, 0)
            self.assertEqual(err.getvalue(), "")

    def test_apply_patch_delete_and_move_source_on_existing_contract_deny(self) -> None:
        vault = _make_isolated_vault(self, "codex-adapter.py")
        shutil.copy2(HOOKS_SRC / "goal-contract-gate.py", vault / ".agents" / "hooks" / "goal-contract-gate.py")
        cdir = vault / ".agents" / "sessions" / "contracts"
        cdir.mkdir(parents=True)
        sid = "codex-sess-1"
        (cdir / f"{sid}.md").write_text(
            "---\n"
            f"session_id: {sid}\n"
            "revision: 1\n"
            "status: approved\n"
            "write_scope:\n"
            "  - scripts/\n"
            "---\n\n"
            "## Goal Contract\n\n"
            "- **Objective:** Fix\n"
            "- **Completion condition:** passes\n"
            "- **Evaluator:** python3 -B -m unittest\n"
            "- **Out of scope:** none\n"
            "- **Ultimate goal:** reliable\n",
            encoding="utf-8",
        )
        del_patch = f"*** Begin Patch\n*** Delete File: .agents/sessions/contracts/{sid}.md\n*** End Patch\n"
        res_del = self._codex(
            vault,
            "patch-pre",
            {"session_id": sid, "hook_event_name": "PreToolUse", "tool_name": "apply_patch", "tool_input": {"command": del_patch}},
        )
        self.assertEqual(res_del.returncode, 2, f"Delete on existing contract must deny: {res_del.stderr}")

        move_patch = (
            f"*** Begin Patch\n*** Update File: .agents/sessions/contracts/{sid}.md\n"
            "*** Move to: work/moved-contract.md\n"
            "@@\n-revision: 1\n+revision: 1\n*** End Patch\n"
        )
        res_move = self._codex(
            vault,
            "patch-pre",
            {"session_id": sid, "hook_event_name": "PreToolUse", "tool_name": "apply_patch", "tool_input": {"command": move_patch}},
        )
        self.assertEqual(res_move.returncode, 2, f"Move source on existing contract must deny: {res_move.stderr}")


if __name__ == "__main__":
    unittest.main()
