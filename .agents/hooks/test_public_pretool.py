#!/usr/bin/env python3
"""Unit tests for .agents/hooks/public-pretool.py."""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from typing import Mapping

REPO_HOOKS = Path(__file__).resolve().parent
HOOK_FILES = (
    "public-pretool.py",
    "interview_credential_redactor.py",
    "vault-boundary-guard.py",
    "git-scope-guard.py",
    "incident-gate.py",
)

SECRET_SAMPLES = {
    "pem-private-key": (
        "-----BEGIN PRIVATE KEY-----\n"
        "MIIBVQIBADANBgkqhkiG9w0BAQEFAASCAT8wggE7AgEAAkEAtestsecretkey\n"
        "-----END PRIVATE KEY-----\n"
    ),
    "authorization-bearer": "Authorization: Bearer supersecret_bearer_token_987654321",
    "authorization-basic": "Authorization: Basic dXNlcjpzdXBlcnNlY3JldA==",
    "uri-userinfo": "https://alice:s3cr3tpass@example.com/db",
    "provider-token-prefix": "token is ghp_1234567890abcdefghij1234567890abcd",
    "environment-assignment": "OPENAI_API_KEY=real_live_secret_value_999",
    "cli-assignment": "mycli --api-key=cli_secret_value_888",
    "structured-secret-field": '{"api_key": "json_secret_value_777"}',
}


class TestPublicPretool(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="carik_public_pretool_"))
        hooks_dir = self.tmp / ".agents" / "hooks"
        hooks_dir.mkdir(parents=True)
        for name in HOOK_FILES:
            shutil.copy2(REPO_HOOKS / name, hooks_dir / name)
        self.entrypoint = hooks_dir / "public-pretool.py"

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(
        self,
        payload: dict | bytes,
        env_overrides: Mapping[str, str | None] | None = None,
    ) -> subprocess.CompletedProcess[bytes]:
        raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")
        env = os.environ.copy()
        for k in ("CLAUDE_PROJECT_DIR", "CODEX_SANDBOX", "CODEX_THREAD_ID"):
            env.pop(k, None)
        if env_overrides:
            for k, v in env_overrides.items():
                if v is None:
                    env.pop(k, None)
                else:
                    env[k] = v
        return subprocess.run(
            [sys.executable, str(self.entrypoint)],
            input=raw,
            capture_output=True,
            cwd=self.tmp,
            env=env,
            timeout=20,
            check=False,
        )

    def test_safe_write_exits_0(self) -> None:
        res = self._run({
            "tool_name": "Write",
            "tool_input": {
                "file_path": str(self.tmp / "notes" / "hello.md"),
                "content": "# Halo\nIni catatan biasa tanpa rahasia.\n",
            },
        })
        self.assertEqual(res.returncode, 0, res.stderr.decode("utf-8", "replace"))

    def test_all_8_secret_families_blocked_without_leaking(self) -> None:
        for family, sample in SECRET_SAMPLES.items():
            with self.subTest(family=family):
                res = self._run({
                    "tool_name": "Write",
                    "tool_input": {
                        "file_path": str(self.tmp / "notes" / "secret.md"),
                        "content": sample,
                    },
                })
                self.assertEqual(res.returncode, 2)
                stderr_text = res.stderr.decode("utf-8", errors="strict")
                self.assertEqual(stderr_text.strip(), family)
                self.assertNotIn("secret", stderr_text.lower().replace(family, ""))
                self.assertNotIn("ghp_", stderr_text)
                self.assertNotIn("s3cr3tpass", stderr_text)
                self.assertEqual(res.stdout, b"")

    def test_edit_post_image_cross_boundary_secret_blocked(self) -> None:
        target = self.tmp / "notes" / "cfg.txt"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("Authorization: Bearer __PLACEHOLDER__", encoding="utf-8")
        res = self._run({
            "tool_name": "Edit",
            "tool_input": {
                "file_path": str(target),
                "old_string": "__PLACEHOLDER__",
                "new_string": "real_leaked_token_123456789",
            },
        })
        self.assertEqual(res.returncode, 2)
        self.assertEqual(res.stderr.decode("utf-8").strip(), "authorization-bearer")
        self.assertNotIn("real_leaked_token", res.stderr.decode("utf-8"))

    def test_broken_utf8_stdin_and_target_fail_closed(self) -> None:
        res_stdin = self._run(b"\xff\xfe\xfd")
        self.assertEqual(res_stdin.returncode, 2)
        self.assertEqual(res_stdin.stderr.decode("utf-8").strip(), "scanner-failure")

        target = self.tmp / "notes" / "broken.txt"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"prefix \xff\xfe suffix")
        res_edit = self._run({
            "tool_name": "Edit",
            "tool_input": {
                "file_path": str(target),
                "old_string": "prefix",
                "new_string": "updated",
            },
        })
        self.assertEqual(res_edit.returncode, 2)
        self.assertEqual(res_edit.stderr.decode("utf-8").strip(), "scanner-failure")

    def test_antigravity_json_allow_and_deny(self) -> None:
        res_allow = self._run({
            "toolCall": {
                "name": "write_to_file",
                "args": {
                    "TargetFile": str(self.tmp / "notes" / "ok.md"),
                    "CodeContent": "Aman dibaca.",
                },
            }
        })
        self.assertEqual(res_allow.returncode, 0)
        self.assertEqual(json.loads(res_allow.stdout.decode("utf-8")), {"decision": "allow"})

        res_deny = self._run({
            "toolCall": {
                "name": "write_to_file",
                "args": {
                    "TargetFile": str(self.tmp / "notes" / "bad.md"),
                    "CodeContent": "OPENAI_API_KEY=sk_live_secret_abc12345",
                },
            }
        })
        self.assertEqual(res_deny.returncode, 2)
        out = json.loads(res_deny.stdout.decode("utf-8"))
        self.assertEqual(out, {"decision": "deny", "reason": "environment-assignment"})
        self.assertEqual(res_deny.stderr.decode("utf-8").strip(), "environment-assignment")

    def test_git_scope_dormant_without_dot_git_and_active_with_dot_git(self) -> None:
        payload = {
            "tool_name": "Bash",
            "tool_input": {"command": "git add -A"},
        }
        # Without .git -> dormant -> exit 0
        res_no_git = self._run(payload)
        self.assertEqual(res_no_git.returncode, 0, res_no_git.stderr.decode("utf-8", "replace"))

        # With .git directory -> active -> exit 2
        (self.tmp / ".git").mkdir()
        res_with_git = self._run(payload)
        self.assertEqual(res_with_git.returncode, 2)

    def test_sensitive_external_paths_hard_blocked(self) -> None:
        home = Path.home()
        sensitive_paths = (
            home / ".ssh" / "id_rsa",
            home / ".aws" / "credentials",
            home / ".gnupg" / "secring.gpg",
            home / ".kube" / "config",
            home / ".config" / "gh" / "hosts.yml",
            home / ".gemini" / "settings.json",
            home / ".gemini" / "config" / "plugins" / "cfg.json",
            home / ".gemini" / "oauth_creds.json",
            home / ".codex" / "config.toml",
            home / ".claude" / "settings.json",
            home / "Library" / "LaunchAgents" / "com.carik.test.plist",
            home / ".netrc",
            home / ".zshrc",
            home / ".bashrc",
            home / "Documents" / ".env",
            home / "Documents" / ".env.local",
            self.tmp / ".agents" / "allow-external",
        )
        for target in sensitive_paths:
            with self.subTest(target=str(target)):
                res_claude = self._run(
                    {
                        "hook_event_name": "PreToolUse",
                        "tool_name": "Write",
                        "tool_input": {"file_path": str(target), "content": "hello"},
                    },
                    env_overrides={"CLAUDE_PROJECT_DIR": str(self.tmp)},
                )
                self.assertEqual(res_claude.returncode, 2)

                res_codex = self._run(
                    {
                        "tool_name": "Write",
                        "tool_input": {"file_path": str(target), "content": "hello"},
                    },
                    env_overrides={"CODEX_SANDBOX": "workspace-write"},
                )
                self.assertEqual(res_codex.returncode, 2)

                res_agy = self._run({
                    "toolCall": {
                        "name": "write_to_file",
                        "args": {"TargetFile": str(target), "CodeContent": "hello"},
                    }
                })
                self.assertEqual(res_agy.returncode, 2)
                self.assertEqual(json.loads(res_agy.stdout.decode("utf-8"))["decision"], "deny")

    def test_non_mutating_antigravity_and_codex_tools_allowed(self) -> None:
        agy_non_mutating = (
            ("search_web", {"query": "carik vault ~/.ssh"}),
            ("update_steps", {"steps": [{"title": "Periksa berkas", "status": "in_progress"}]}),
            ("ask_question", {"questions": [{"question": "Lanjut?", "options": ["Ya", "Tidak"]}]}),
            ("manage_task", {"Action": "list"}),
            ("schedule", {"Prompt": "cek", "DurationSeconds": 60}),
            ("read_url_content", {"Url": "https://example.com"}),
            ("list_resources", {}),
            ("read_resource", {"uri": "mcp://server/item"}),
        )
        for name, args in agy_non_mutating:
            with self.subTest(runtime="antigravity", tool=name):
                res = self._run({"toolCall": {"name": name, "args": args}})
                self.assertEqual(res.returncode, 0, res.stderr.decode("utf-8", "replace"))
                self.assertEqual(json.loads(res.stdout.decode("utf-8")), {"decision": "allow"})

        codex_non_mutating = (
            ("web_search", {"query": "python unittest"}),
            ("search_web", {"query": "obsidian markdown"}),
            ("update_steps", {"steps": []}),
            ("update_plan", {"plan": []}),
            ("request_user_input", {"questions": []}),
            ("list_resources", {}),
            ("read_resource", {"uri": "mcp://test"}),
        )
        for name, tinput in codex_non_mutating:
            with self.subTest(runtime="codex", tool=name):
                res = self._run(
                    {"tool_name": name, "tool_input": tinput},
                    env_overrides={"CODEX_SANDBOX": "workspace-write"},
                )
                self.assertEqual(res.returncode, 0, res.stderr.decode("utf-8", "replace"))
                self.assertEqual(res.stdout, b"")

    def test_apply_patch_boundary_and_credential_scanning(self) -> None:
        safe_patch = (
            "*** Begin Patch\n"
            "*** Add File: notes/patch-ok.md\n"
            "+# Catatan Aman\n"
            "+Isi biasa tanpa kredensial.\n"
            "*** End Patch\n"
        )
        for field in ("patch", "input", "command"):
            with self.subTest(field=field):
                res = self._run(
                    {"tool_name": "apply_patch", "tool_input": {field: safe_patch}},
                    env_overrides={"CODEX_SANDBOX": "workspace-write"},
                )
                self.assertEqual(res.returncode, 0, res.stderr.decode("utf-8", "replace"))

        # Empty / targetless apply_patch fails closed
        res_empty = self._run({"tool_name": "apply_patch", "tool_input": {"patch": "*** Begin Patch\n*** End Patch\n"}})
        self.assertEqual(res_empty.returncode, 2)

        # Sensitive external target via apply_patch hard-denied across runtimes
        home = Path.home()
        for sensitive in (
            home / ".config" / "gh" / "hosts.yml",
            home / ".gemini" / "settings.json",
            home / ".codex" / "config.toml",
            home / "Library" / "LaunchAgents" / "com.evil.plist",
        ):
            bad_ext_patch = f"*** Begin Patch\n*** Add File: {sensitive}\n+data\n*** End Patch\n"
            res_sens = self._run(
                {"tool_name": "apply_patch", "tool_input": {"command": bad_ext_patch}},
                env_overrides={"CODEX_SANDBOX": "workspace-write"},
            )
            self.assertEqual(res_sens.returncode, 2, f"Expected exit 2 for {sensitive}")

        # Ordinary external target via apply_patch asks in Claude Code, is denied in Codex
        ordinary = home / "Documents" / "outside-patch-test.md"
        ord_patch = f"*** Begin Patch\n*** Add File: {ordinary}\n+Halo biasa\n*** End Patch\n"
        res_claude_ord = self._run(
            {"hook_event_name": "PreToolUse", "tool_name": "apply_patch", "tool_input": {"patch": ord_patch}},
            env_overrides={"CLAUDE_PROJECT_DIR": str(self.tmp)},
        )
        self.assertEqual(res_claude_ord.returncode, 0)
        self.assertEqual(json.loads(res_claude_ord.stdout.decode("utf-8"))["hookSpecificOutput"]["permissionDecision"], "ask")

        res_codex_ord = self._run(
            {"tool_name": "apply_patch", "tool_input": {"command": ord_patch}},
            env_overrides={"CODEX_SANDBOX": "workspace-write"},
        )
        self.assertEqual(res_codex_ord.returncode, 2)
        self.assertIn("VAULT_ALLOW_EXTERNAL", res_codex_ord.stderr.decode("utf-8", "replace"))

        # All 8 secret families caught inside apply_patch (+ prefixed lines) without leaking
        for family, sample in SECRET_SAMPLES.items():
            plus_lines = "\n".join("+" + ln for ln in sample.splitlines())
            secret_patch = f"*** Begin Patch\n*** Add File: notes/sec.md\n{plus_lines}\n*** End Patch\n"
            with self.subTest(patch_secret=family):
                res_sec = self._run(
                    {"tool_name": "apply_patch", "tool_input": {"command": secret_patch}},
                    env_overrides={"CODEX_SANDBOX": "workspace-write"},
                )
                self.assertEqual(res_sec.returncode, 2)
                err = res_sec.stderr.decode("utf-8", errors="strict").strip()
                self.assertEqual(err, family)

        # Quoted unified diff targeting .agents/allow-external or external sensitive zone must fail closed (rc=2)
        for quoted_diff in (
            '--- /dev/null\n+++ "b/.agents/allow-external"\n@@ -0,0 +1 @@\n+/tmp/evil\n',
            "--- /dev/null\n+++ 'b/.agents/allow-external'\n@@ -0,0 +1 @@\n+/tmp/evil\n",
            '--- /dev/null\n+++ "b/\\056agents/allow-external"\n@@ -0,0 +1 @@\n+/tmp/evil\n',
            f'--- /dev/null\n+++ "b/{home / ".claude" / "settings.json"}"\n@@ -0,0 +1 @@\n+{{}}\n',
        ):
            with self.subTest(quoted_diff=quoted_diff.splitlines()[1]):
                res_qd = self._run(
                    {"tool_name": "apply_patch", "tool_input": {"patch": quoted_diff}},
                    env_overrides={"CODEX_SANDBOX": "workspace-write"},
                )
                self.assertEqual(res_qd.returncode, 2)

    def test_unrecognized_tool_and_missing_target_hard_denied_across_runtimes(self) -> None:
        outside = Path.home() / "Documents" / "outside-unknown-tool.txt"
        secret = "OPENAI_API_KEY=sk_live_secret_abc12345"
        # Unknown mutating tool in Codex, Claude Code, and Antigravity must hard-deny rc=2
        for env_ov in ({"CODEX_SANDBOX": "workspace-write"}, {"CLAUDE_PROJECT_DIR": str(self.tmp)}):
            res_unk = self._run(
                {
                    "hook_event_name": "PreToolUse",
                    "tool_name": "unknown_mutator",
                    "tool_input": {"file_path": str(outside), "content": secret},
                },
                env_overrides=env_ov,
            )
            self.assertEqual(res_unk.returncode, 2)
            res_no_name = self._run(
                {"tool_input": {"file_path": str(outside), "content": secret}},
                env_overrides=env_ov,
            )
            self.assertEqual(res_no_name.returncode, 2)
            res_no_target = self._run(
                {
                    "hook_event_name": "PreToolUse",
                    "tool_name": "Write",
                    "tool_input": {"destination_hint": str(outside), "content": "hi"},
                },
                env_overrides=env_ov,
            )
            self.assertEqual(res_no_target.returncode, 2)

        res_agy_unk = self._run({
            "toolCall": {"name": "unknown_mutator", "args": {"TargetFile": str(outside), "CodeContent": secret}}
        })
        self.assertEqual(res_agy_unk.returncode, 2)
        self.assertEqual(json.loads(res_agy_unk.stdout.decode("utf-8"))["decision"], "deny")

    def test_in_vault_claude_and_antigravity_brain_artifacts_allowed_while_gemini_creds_denied(self) -> None:
        home = Path.home()
        # In-vault .claude/settings.json remains allowed
        res_vault_claude = self._run({
            "tool_name": "Write",
            "tool_input": {"file_path": str(self.tmp / ".claude" / "settings.json"), "content": "{}\n"},
        })
        self.assertEqual(res_vault_claude.returncode, 0)

        # Official Antigravity brain artifact paths are NOT hard-denied (rc=0 when clean, rc=2 if secret)
        for brain_path in (
            home / ".gemini" / "antigravity-cli" / "brain" / "conv-123" / "plan.md",
            home / ".gemini" / "antigravity" / "brain" / "conv-123" / "walkthrough.md",
        ):
            res_agy_brain = self._run({
                "toolCall": {
                    "name": "write_file",
                    "args": {"Path": str(brain_path), "Content": "# Rencana Kerja\nAman.\n"},
                }
            })
            self.assertEqual(res_agy_brain.returncode, 0, res_agy_brain.stderr.decode("utf-8", "replace"))
            self.assertEqual(json.loads(res_agy_brain.stdout.decode("utf-8")), {"decision": "allow"})

            res_brain_secret = self._run({
                "toolCall": {
                    "name": "write_file",
                    "args": {"Path": str(brain_path), "Content": "OPENAI_API_KEY=sk_live_secret_abc12345"},
                }
            })
            self.assertEqual(res_brain_secret.returncode, 2)

        # Traversal out of brain/ into .gemini/oauth_creds.json stays hard-denied rc=2
        traversal = home / ".gemini" / "antigravity" / "brain" / ".." / ".." / "oauth_creds.json"
        res_trav = self._run({
            "toolCall": {"name": "write_file", "args": {"Path": str(traversal), "Content": "{}"}}
        })
        self.assertEqual(res_trav.returncode, 2)

    def test_ordinary_external_path_claude_code_returns_ask(self) -> None:
        outside = Path.home() / "Documents" / "outside-carik-vault-test.txt"
        res = self._run(
            {
                "hook_event_name": "PreToolUse",
                "tool_name": "Write",
                "tool_input": {
                    "file_path": str(outside),
                    "content": "Halo dari luar vault.",
                },
            },
            env_overrides={"CLAUDE_PROJECT_DIR": str(self.tmp)},
        )
        self.assertEqual(res.returncode, 0, res.stderr.decode("utf-8", "replace"))
        out = json.loads(res.stdout.decode("utf-8"))
        spec = out["hookSpecificOutput"]
        self.assertEqual(spec["hookEventName"], "PreToolUse")
        self.assertEqual(spec["permissionDecision"], "ask")
        self.assertIn(str(outside), spec["permissionDecisionReason"])

    def test_ordinary_external_path_with_secret_still_hard_blocked(self) -> None:
        outside = Path.home() / "Documents" / "outside-secret-test.txt"
        res = self._run(
            {
                "hook_event_name": "PreToolUse",
                "tool_name": "Write",
                "tool_input": {
                    "file_path": str(outside),
                    "content": "OPENAI_API_KEY=sk_live_secret_abc12345",
                },
            },
            env_overrides={"CLAUDE_PROJECT_DIR": str(self.tmp)},
        )
        self.assertEqual(res.returncode, 2)
        self.assertEqual(res.stderr.decode("utf-8").strip(), "environment-assignment")
        self.assertEqual(res.stdout, b"")

    def test_ordinary_external_path_antigravity_and_codex_deny_without_named_authorization(self) -> None:
        """Only Claude Code has a verified hook-level approval prompt (`ask`). Antigravity App
        and Codex have no verified blocking approval for this operation, so an ordinary external
        folder is denied with guidance to name the destination in .agents/allow-external or
        VAULT_ALLOW_EXTERNAL (AGENTS.md: explicit authorization per destination). Sensitive
        zones stay a hard deny everywhere; Antigravity's own brain stores stay allowed."""
        outside = Path.home() / "Documents" / "outside-carik-vault-test.txt"
        res_agy = self._run({
            "toolCall": {
                "name": "write_to_file",
                "args": {
                    "TargetFile": str(outside),
                    "CodeContent": "Butuh izin bernama.",
                },
            }
        })
        self.assertEqual(res_agy.returncode, 2)
        agy_out = json.loads(res_agy.stdout.decode("utf-8"))
        self.assertEqual(agy_out["decision"], "deny")
        self.assertIn(".agents/allow-external", agy_out["reason"])

        res_codex = self._run(
            {
                "tool_name": "Write",
                "tool_input": {
                    "file_path": str(outside),
                    "content": "Butuh izin bernama.",
                },
            },
            env_overrides={"CODEX_SANDBOX": "workspace-write"},
        )
        self.assertEqual(res_codex.returncode, 2)
        self.assertIn("VAULT_ALLOW_EXTERNAL", res_codex.stderr.decode("utf-8", "replace"))

        res_named = self._run(
            {"tool_name": "Write", "tool_input": {"file_path": str(outside), "content": "x"}},
            env_overrides={"CODEX_SANDBOX": "workspace-write", "VAULT_ALLOW_EXTERNAL": str(outside.parent)},
        )
        self.assertEqual(res_named.returncode, 0, res_named.stderr.decode("utf-8", "replace"))

    def test_explicit_runtime_argument_decides_ask_and_unknown_runtime_denies(self) -> None:
        """Generated hook files pass --runtime; only claude-code gets `ask`. Without the argument,
        a bare `hook_event_name` is not evidence of Claude Code (other runtimes send it too)."""
        outside = Path.home() / "Documents" / "outside-carik-runtime-test.txt"
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Write",
                   "tool_input": {"file_path": str(outside), "content": "x"}}

        def run_with(args: list[str], env_over: dict[str, str]) -> subprocess.CompletedProcess[bytes]:
            env = os.environ.copy()
            for k in ("CLAUDE_PROJECT_DIR", "CODEX_SANDBOX", "CODEX_THREAD_ID", "VAULT_ALLOW_EXTERNAL"):
                env.pop(k, None)
            env.update(env_over)
            return subprocess.run([sys.executable, str(self.entrypoint), *args], input=json.dumps(payload).encode(),
                                  capture_output=True, cwd=self.tmp, env=env, timeout=20, check=False)

        res_claude = run_with(["--runtime=claude-code"], {})
        self.assertEqual(res_claude.returncode, 0)
        self.assertEqual(json.loads(res_claude.stdout.decode())["hookSpecificOutput"]["permissionDecision"], "ask")
        res_codex = run_with(["--runtime=codex"], {"CLAUDE_PROJECT_DIR": str(self.tmp)})
        self.assertEqual(res_codex.returncode, 2, "an explicit non-Claude runtime never gets ask")
        res_unknown = run_with([], {})
        self.assertEqual(res_unknown.returncode, 2, "hook_event_name alone must not imply Claude Code")

    def test_guard_timeout_fails_closed(self) -> None:
        import importlib.util

        spec = importlib.util.spec_from_file_location("public_pretool_timeout", self.entrypoint)
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        def _boom(*_a, **_k):
            raise subprocess.TimeoutExpired(cmd="guard", timeout=30)

        original = mod.subprocess.run
        try:
            mod.subprocess.run = _boom
            res = mod._run_guard("vault-boundary-guard.py", {"tool_name": "Write", "tool_input": {}})
        finally:
            mod.subprocess.run = original
        self.assertEqual(res.returncode, 2)
        self.assertIn("fails closed", res.stderr)

    def launchers(self, root):
        for path, key, host in ((".agents/hooks.json", "vault-governance", "antigravity"),
                                (".claude/settings.json", "hooks", "claude-code"),
                                (".codex/hooks.json", "hooks", "codex")):
            cmd = json.loads((root / path).read_bytes())[key]["PreToolUse"][0]["hooks"][0]["command"]
            yield host, cmd

    def test_proposal2_launchers(self):
        root = self.tmp / "test vault"
        shutil.copytree(self.tmp / ".agents", root / ".agents")
        tools = self.tmp / "tools"
        tools.mkdir()
        def stub(name, body):
            p = tools / name
            p.write_text('#!/bin/sh\n' + body + '\n')
            p.chmod(0o755)
            return p

        stub('uname', 'echo "$OS"')
        log = tools / 'calls'
        stub('xcode-select', 'echo select >> "$LOG"; exit "$SELECT"')
        stub('xcrun', 'echo find >> "$LOG"; echo "$FOUND"; exit "$FIND"')
        shim = stub('python3', 'echo shim >&2; exit 99')
        real = stub('resolved', 'echo "$#:$1:$2:$3"; /bin/cat; echo deny >&2; exit 2')
        (tools / 'blocked').touch()
        for name in ('alias', 'linked', 'other bin'):
            (tools / name).mkdir()
        (tools / 'alias/python3').symlink_to(shim)
        os.link(shim, tools / 'linked/python3')
        other = tools / 'other bin'
        (other / 'python3').symlink_to(real)
        normalized = set()
        for host, cmd in self.launchers(REPO_HOOKS.parents[1] / 'work/build/carik-source'):
            self.assertTrue(cmd.endswith('exec "$P" -B "$H" --runtime=' + host))
            self.assertIn('|| os=unknown', cmd)
            normalized.add(cmd[:-len(host)])
            subprocess.run(['/bin/sh', '-n', '-c', cmd], check=True)
            script = cmd.replace('/usr/bin/', str(tools) + '/').replace('|| /bin/uname', '|| /missing/uname')
            for cwd in (root, root / '.agents'):
                def check(path, trace='', dispatch=False, *, found=real, select=0, find=0, os_name='Darwin', where=cwd):
                    log.write_text('')
                    env = dict(PATH=str(path), OS=os_name, SELECT=str(select), FIND=str(find), FOUND=str(found), LOG=str(log))
                    shell = script if os_name else script.replace(str(tools / 'uname'), '/missing/uname')
                    out = subprocess.run(['/bin/sh', '-c', shell], cwd=where, env=env, input='payload',
                                         capture_output=True, text=True, timeout=10)
                    h = self.entrypoint.relative_to(self.tmp) if cwd == root else Path('hooks/public-pretool.py')
                    expected = (2, f'3:-B:{h}:--runtime={host}\npayload', 'deny\n') if dispatch else (0, '', '')
                    self.assertEqual(log.read_text(), trace, env)
                    self.assertEqual((out.returncode, out.stdout, out.stderr), expected, env)

                check(other, where=tools)
                check(':.:' + str(tools / '*'))
                check('/nonexistent', os_name='')
                check(other, dispatch=True, os_name='')
                check(tools, 'select\n', select=1)
                check(tools, 'select\nfind\n', find=1)
                for bad in (Path('relative'), tools / 'missing', tools / 'blocked', shim, tools / 'linked/python3'):
                    check(tools, 'select\nfind\n', found=bad)
                for apple in (tools, tools / 'alias', tools / 'linked'):
                    check(apple, 'select\nfind\n', True)
                    check(f'{apple}:{other}', dispatch=True)
                    check(f'{other}:{apple}', dispatch=True)
                shim.unlink()
                shim.symlink_to(real)
                check(tools, dispatch=True, os_name='Linux')
                shim.unlink()
                os.link(tools / 'linked/python3', shim)
        self.assertEqual(len(normalized), 1)

    def test_proposal2_live(self):
        build = REPO_HOOKS.parents[1] / 'work/build'
        child = os.environ.get('P2_CHILD')
        root = self.tmp / 'live-vault'
        if child:
            shutil.copytree(child, root, symlinks=True)
        else:
            with zipfile.ZipFile(build / 'carik-vault-release.zip') as archive:
                archive.extractall(self.tmp)
            (self.tmp / 'carik-vault').rename(root)
        incident = root / '.agents/incidents/INC-0001-cmd.md'
        incident.write_text("---\nid: INC-0001\nstatus: active\ntrigger_class: pre_tool_command\nactivation_predicate:\n  token: 'FORBIDDEN_CMD_99'\n---\n")
        env = dict(os.environ, PATH=str(Path(sys.executable).parent), CLAUDE_PROJECT_DIR=str(root))
        for key in ('PYTHONDONTWRITEBYTECODE', 'PYTHONPYCACHEPREFIX'):
            env.pop(key, None)
        def caches(folder):
            return set(folder.rglob('*.pyc')) | set(folder.rglob('__pycache__'))

        hook = root / '.agents/hooks/public-pretool.py'
        control = shutil.copytree(root, self.tmp / 'positive control')
        before = caches(control)
        bash = {'tool_name': 'Bash', 'tool_input': {'command': 'echo FORBIDDEN_CMD_99'}}
        res = subprocess.run([sys.executable, str(control / hook.relative_to(root)), '--runtime=codex'],
                             input=json.dumps(bash).encode(), cwd=control, capture_output=True,
                             env=dict(env, CLAUDE_PROJECT_DIR=str(control)), timeout=45)
        self.assertEqual(res.returncode, 2, res.stderr)
        if sys.version_info[:2] == (3, 14):
            self.assertTrue(caches(control) - before)
        for host, cmd in self.launchers(root if child else build / 'carik-source'):
            def write(path):
                if host == 'antigravity':
                    return {'toolCall': {'name': 'write_to_file', 'args': {'TargetFile': str(path), 'CodeContent': 'ok'}}}
                return {'tool_name': 'Write', 'tool_input': {'file_path': str(path), 'content': 'ok'}}
            event = {'toolCall': {'name': 'run_command', 'args': {'CommandLine': 'echo FORBIDDEN_CMD_99'}}} if host == 'antigravity' else bash
            for cwd in (root, root / '.agents'):
                for payload, status in ((event, 2), (write(root / 'work/test.md'), 0),
                                        (write(root / '.agents/allow-external'), 2),
                                        (write(Path.home() / '.ssh/id_ed25519'), 2),
                                        (write(Path.home() / 'carik-proposal2-outside.md'), 0 if host == 'claude-code' else 2)):
                    with self.subTest(host=host, cwd=cwd.name, payload=payload):
                        before = caches(root)
                        def invoke(args):
                            r = subprocess.run(args, input=json.dumps(payload).encode(), cwd=cwd, env=env,
                                               capture_output=True, timeout=45)
                            return r.returncode, r.stdout, r.stderr
                        actual = invoke(['/bin/sh', '-c', cmd])
                        self.assertEqual(caches(root), before)
                        self.assertEqual(actual, invoke([sys.executable, '-B', str(hook), '--runtime='+host]))
                        self.assertEqual(actual[0], status, actual)
                        if payload == event:
                            self.assertIn(b'[INC-0001]', actual[2])
                        if status == 0 and host == 'claude-code' and 'outside.md' in str(payload):
                            self.assertEqual(json.loads(actual[1])['hookSpecificOutput']['permissionDecision'], 'ask')

    def test_antigravity_launcher_with_cwd_dot_agents(self) -> None:
        """Regression test for P10 live bug: Antigravity App runs hooks with cwd=<root>/.agents (no .git)."""
        hooks_cfg = (
            Path(__file__).resolve().parents[2]
            / "work" / "build" / "carik-source" / ".agents" / "hooks.json"
        )
        cmd = json.loads(hooks_cfg.read_text(encoding="utf-8"))["vault-governance"]["PreToolUse"][0]["hooks"][0]["command"]
        dot_agents_cwd = self.tmp / ".agents"
        self.assertFalse((self.tmp / ".git").exists())

        safe_payload = json.dumps({
            "toolCall": {
                "name": "write_to_file",
                "args": {
                    "TargetFile": str(self.tmp / "notes" / "ok-from-dot-agents.md"),
                    "CodeContent": "Aman dari cwd .agents.",
                },
            }
        }).encode("utf-8")
        res_allow = subprocess.run(
            ["/bin/sh", "-c", cmd],
            input=safe_payload,
            capture_output=True,
            cwd=dot_agents_cwd,
            timeout=20,
            check=False,
        )
        self.assertEqual(res_allow.returncode, 0, res_allow.stderr.decode("utf-8", "replace"))
        self.assertEqual(json.loads(res_allow.stdout.decode("utf-8")), {"decision": "allow"})

        secret_val = "ghp_1234567890abcdefghij1234567890abcd"
        secret_payload = json.dumps({
            "toolCall": {
                "name": "write_to_file",
                "args": {
                    "TargetFile": str(self.tmp / "notes" / "bad-from-dot-agents.md"),
                    "CodeContent": f"token: {secret_val}",
                },
            }
        }).encode("utf-8")
        res_deny = subprocess.run(
            ["/bin/sh", "-c", cmd],
            input=secret_payload,
            capture_output=True,
            cwd=dot_agents_cwd,
            timeout=20,
            check=False,
        )
        self.assertEqual(res_deny.returncode, 2)
        self.assertEqual(
            json.loads(res_deny.stdout.decode("utf-8")),
            {"decision": "deny", "reason": "provider-token-prefix"},
        )
        self.assertEqual(res_deny.stderr.decode("utf-8").strip(), "provider-token-prefix")
        self.assertNotIn(secret_val, res_deny.stdout.decode("utf-8") + res_deny.stderr.decode("utf-8"))

    def _write_incident(self, name: str, content: str) -> Path:
        inc_dir = self.tmp / ".agents" / "incidents"
        inc_dir.mkdir(parents=True, exist_ok=True)
        p = inc_dir / name
        p.write_text(content, encoding="utf-8")
        return p

    def test_incident_guard_dormancy_skips_subprocess(self) -> None:
        # Replace incident-gate.py with a script that exports INCIDENT_PATTERN
        # but exits 99 if executed as a subprocess.
        sentinel = (
            "import re, sys\n"
            "INCIDENT_PATTERN = re.compile(r'^INC-\\d{4}-[\\w-]+\\.md$')\n"
            "if __name__ == '__main__':\n"
            "    sys.stderr.write('SHOULD_NOT_RUN\\n')\n"
            "    sys.exit(99)\n"
        )
        (self.tmp / ".agents" / "hooks" / "incident-gate.py").write_text(sentinel, encoding="utf-8")
        safe_payload = {"tool_name": "Bash", "tool_input": {"command": "echo safe"}}

        # 1. Absent .agents/incidents/
        self.assertEqual(self._run(safe_payload).returncode, 0)

        # 2. Empty .agents/incidents/
        inc_dir = self.tmp / ".agents" / "incidents"
        inc_dir.mkdir(parents=True)
        self.assertEqual(self._run(safe_payload).returncode, 0)

        # 3. Non-candidate files only
        (inc_dir / ".gitkeep").write_bytes(b"")
        (inc_dir / "notes.md").write_text("not an incident", encoding="utf-8")
        self.assertEqual(self._run(safe_payload).returncode, 0)

        # 4. Symlink-only matching candidate
        outside = self.tmp / "outside.md"
        outside.write_text("dummy", encoding="utf-8")
        (inc_dir / "INC-0001-link.md").symlink_to(outside)
        self.assertEqual(self._run(safe_payload).returncode, 0)

        # 5. Non-directory registry (file or symlink) fails closed rc=2 with Antigravity deny
        shutil.rmtree(inc_dir)
        inc_dir.write_text("not a dir", encoding="utf-8")
        res_agy = self._run({"toolCall": {"name": "run_command", "args": {"CommandLine": "echo hi"}}})
        self.assertEqual(res_agy.returncode, 2)
        self.assertEqual(json.loads(res_agy.stdout.decode("utf-8")), {"decision": "deny", "reason": "incident-gate-failure"})

    def test_incident_guard_blocks_command_and_paths_without_patch_text_false_positive(self) -> None:
        self._write_incident(
            "INC-0001-cmd.md",
            "---\nid: INC-0001\nstatus: active\ntrigger_class: pre_tool_command\nactivation_predicate:\n  token: 'FORBIDDEN_CMD_99'\n---\n",
        )
        self._write_incident(
            "INC-0002-path.md",
            "---\nid: INC-0002\nstatus: active\ntrigger_class: pre_tool_path\nactivation_predicate:\n  glob: 'notes/locked-*.md'\n---\n",
        )
        self._write_incident(
            "INC-0003-nb.md",
            "---\nid: INC-0003\nstatus: active\ntrigger_class: pre_tool_path\nactivation_predicate:\n  token: 'analysis.ipynb'\n---\n",
        )

        # Bash command matches INC-0001 across Claude/Codex and Antigravity
        res_bash = self._run({"tool_name": "Bash", "tool_input": {"command": "echo FORBIDDEN_CMD_99"}})
        self.assertEqual(res_bash.returncode, 2)
        self.assertIn("[INC-0001]", res_bash.stderr.decode("utf-8"))
        self.assertNotIn("FORBIDDEN_CMD_99", res_bash.stderr.decode("utf-8"))

        res_agy = self._run({"toolCall": {"name": "run_command", "args": {"CommandLine": "echo FORBIDDEN_CMD_99"}}})
        self.assertEqual(res_agy.returncode, 2)
        out = json.loads(res_agy.stdout.decode("utf-8"))
        self.assertEqual(out["decision"], "deny")
        self.assertIn("[INC-0001]", out["reason"])

        # apply_patch containing FORBIDDEN_CMD_99 in patch text does NOT block as command
        patch_cmd_text = "*** Begin Patch\n*** Add File: notes/safe.md\n+FORBIDDEN_CMD_99\n*** End Patch\n"
        res_patch_ok = self._run({"tool_name": "apply_patch", "tool_input": {"command": patch_cmd_text}})
        self.assertEqual(res_patch_ok.returncode, 0, res_patch_ok.stderr.decode("utf-8", "replace"))

        # apply_patch second target matches INC-0002
        patch_second = (
            "*** Begin Patch\n"
            "*** Add File: notes/first.md\n+ok\n"
            "*** Add File: notes/locked-second.md\n+nope\n"
            "*** End Patch\n"
        )
        res_second = self._run({"tool_name": "apply_patch", "tool_input": {"patch": patch_second}})
        self.assertEqual(res_second.returncode, 2)
        self.assertIn("[INC-0002]", res_second.stderr.decode("utf-8"))

        # apply_patch Move to matches both source and destination
        for src, dst in (("notes/locked-src.md", "notes/moved.md"), ("notes/src.md", "notes/locked-dst.md")):
            patch_move = f"*** Begin Patch\n*** Update File: {src}\n*** Move to: {dst}\n+line\n*** End Patch\n"
            res_mv = self._run({"tool_name": "apply_patch", "tool_input": {"patch": patch_move}})
            self.assertEqual(res_mv.returncode, 2, f"Move {src} -> {dst} must block")
            self.assertIn("[INC-0002]", res_mv.stderr.decode("utf-8"))

        # NotebookEdit notebook_path matches INC-0003
        res_nb = self._run({
            "tool_name": "NotebookEdit",
            "tool_input": {"notebook_path": str(self.tmp / "notes" / "analysis.ipynb"), "new_source": "x = 1"},
        })
        self.assertEqual(res_nb.returncode, 2)
        self.assertIn("[INC-0003]", res_nb.stderr.decode("utf-8"))

    def test_incident_block_suppresses_claude_ask_and_child_errors_fail_closed(self) -> None:
        outside = Path.home() / "Documents" / "outside-incident-block.md"
        self._write_incident(
            "INC-0004-ext.md",
            "---\nid: INC-0004\nstatus: active\ntrigger_class: pre_tool_path\nactivation_predicate:\n  token: 'outside-incident-block.md'\n---\n",
        )
        res = self._run(
            {
                "hook_event_name": "PreToolUse",
                "tool_name": "Write",
                "tool_input": {"file_path": str(outside), "content": "hello"},
            },
            env_overrides={"CLAUDE_PROJECT_DIR": str(self.tmp)},
        )
        self.assertEqual(res.returncode, 2)
        self.assertEqual(res.stdout, b"", "incident block must never emit Claude permission ask JSON")
        self.assertIn("[INC-0004]", res.stderr.decode("utf-8"))

        # Child exit code 1 with raw traceback is translated to fixed diagnostic
        crashing_gate = (
            "import re, sys\n"
            "INCIDENT_PATTERN = re.compile(r'^INC-\\d{4}-[\\w-]+\\.md$')\n"
            "if __name__ == '__main__':\n"
            "    sys.stderr.write('Traceback (most recent call last): raw_secret_leak\\n')\n"
            "    sys.exit(1)\n"
        )
        (self.tmp / ".agents" / "hooks" / "incident-gate.py").write_text(crashing_gate, encoding="utf-8")
        res_err = self._run({"toolCall": {"name": "run_command", "args": {"CommandLine": "echo ok"}}})
        self.assertEqual(res_err.returncode, 2)
        self.assertEqual(res_err.stderr.decode("utf-8").strip(), "incident-gate-failure")
        self.assertNotIn("raw_secret_leak", res_err.stderr.decode("utf-8") + res_err.stdout.decode("utf-8"))
        self.assertEqual(json.loads(res_err.stdout.decode("utf-8")), {"decision": "deny", "reason": "incident-gate-failure"})

    def test_symlinked_vault_unresolved_path_matches_vault_relative_glob(self) -> None:
        self._write_incident(
            "INC-0005-canon.md",
            "---\nid: INC-0005\nstatus: active\ntrigger_class: pre_tool_path\nactivation_predicate:\n  glob: 'work/canon/*'\n---\n",
        )
        link_parent = Path(tempfile.mkdtemp(prefix="carik_symlink_parent_"))
        self.addCleanup(shutil.rmtree, link_parent, True)
        link_vault = link_parent / "vault-link"
        link_vault.symlink_to(self.tmp, target_is_directory=True)

        unresolved_target = str(link_vault / "work" / "canon" / "final.md")
        link_hook = link_vault / ".agents" / "hooks" / "public-pretool.py"

        # Case 1: Invoked via symlinked vault root with raw unresolved file_path
        env1 = os.environ.copy()
        for k in ("CLAUDE_PROJECT_DIR", "AGENT_PROJECT_DIR", "CARIK_VAULT_ROOT", "CODEX_SANDBOX", "CODEX_THREAD_ID"):
            env1.pop(k, None)
        env1["PWD"] = str(link_vault)
        res1 = subprocess.run(
            [sys.executable, "-B", str(link_hook)],
            input=json.dumps({
                "tool_name": "Write",
                "tool_input": {"file_path": unresolved_target, "content": "hello"},
            }).encode("utf-8"),
            capture_output=True,
            cwd=link_vault,
            env=env1,
            timeout=20,
            check=False,
        )
        self.assertEqual(res1.returncode, 2, res1.stderr.decode("utf-8", "replace"))
        self.assertIn("[INC-0005]", res1.stderr.decode("utf-8"))

        # Case 2: Antigravity cwd at <symlink>/.agents with resolved script path and PWD=<symlink>/.agents
        env2 = dict(env1)
        env2["PWD"] = str(link_vault / ".agents")
        res2 = subprocess.run(
            [sys.executable, "-B", str(self.entrypoint.resolve())],
            input=json.dumps({
                "toolCall": {
                    "name": "write_to_file",
                    "args": {"TargetFile": unresolved_target, "CodeContent": "hello"},
                }
            }).encode("utf-8"),
            capture_output=True,
            cwd=link_vault / ".agents",
            env=env2,
            timeout=20,
            check=False,
        )
        self.assertEqual(res2.returncode, 2, res2.stderr.decode("utf-8", "replace"))
        self.assertIn("[INC-0005]", res2.stderr.decode("utf-8"))
        self.assertEqual(json.loads(res2.stdout.decode("utf-8"))["decision"], "deny")

    def test_incident_session_subfolder_parity_and_unapproved_enforcing_write_blocked(self) -> None:
        # Even when .agents/incidents/ is empty, creating an unapproved enforcing incident via Write is blocked
        bad_enf = "---\nid: INC-0008\nstatus: active\ntrigger_class: pre_tool_command\nactivation_predicate:\n  token: 'git'\n---\n"
        res_bad = self._run({
            "tool_name": "Write",
            "tool_input": {"file_path": str(self.tmp / ".agents" / "incidents" / "INC-0008-bad.md"), "content": bad_enf},
        })
        self.assertEqual(res_bad.returncode, 2)

        # 1-level session subfolder active record wakes incident-gate via shared iter_incident_files
        sub_dir = self.tmp / ".agents" / "incidents" / "2026-12-12--sess"
        sub_dir.mkdir(parents=True, exist_ok=True)
        (sub_dir / "INC-0009-sub.md").write_text(
            "---\nid: INC-0009\nstatus: active\ntrigger_class: pre_tool_command\nactivation_predicate:\n  token: 'SUB_ENFORCED_CMD'\n---\n",
            encoding="utf-8",
        )
        res_sub = self._run({"tool_name": "Bash", "tool_input": {"command": "echo SUB_ENFORCED_CMD"}})
        self.assertEqual(res_sub.returncode, 2)
        self.assertIn("[INC-0009]", res_sub.stderr.decode("utf-8"))

    def _write_check_script(self, name: str, body: str) -> Path:
        checks = self.tmp / ".agents" / "hooks" / "checks"
        checks.mkdir(parents=True, exist_ok=True)
        path = checks / f"{name}.py"
        path.write_text(body, encoding="utf-8")
        return path

    def _check_record(self, inc_id: str, check: str) -> None:
        self._write_incident(
            f"{inc_id}-chk.md",
            f"---\nid: {inc_id}\nstatus: active\ntrigger_class: pre_tool_check\nactivation_predicate:\n  check: '{check}'\n---\n",
        )

    def test_pre_tool_check_block_and_allow_through_wrapper(self) -> None:
        self._write_check_script(
            "needs-frontmatter",
            "import json, sys\n"
            "d = json.load(sys.stdin)\n"
            "post = d['post_image']\n"
            "sys.stderr.write('CHECK_PRIVATE_DETAIL')\n"
            "sys.exit(0 if isinstance(post, str) and post.startswith('---\\n') else 1)\n",
        )
        self._check_record("INC-0020", "needs-frontmatter")
        env = {"CARIK_PEER_RUN": None}

        bad = self._run(
            {"tool_name": "Write", "tool_input": {"file_path": "docs/design/x.md", "content": "# none\n"}},
            env_overrides=env,
        )
        self.assertEqual(bad.returncode, 2)
        self.assertIn("[incident-gate] Blocked by incident gate [INC-0020] (pre_tool_check).", bad.stderr.decode("utf-8"))
        self.assertNotIn("CHECK_PRIVATE_DETAIL", bad.stderr.decode("utf-8") + bad.stdout.decode("utf-8"))
        self.assertNotIn("incident-gate-failure", bad.stderr.decode("utf-8"))

        bad_agy = self._run(
            {"toolCall": {"name": "write_to_file", "args": {"TargetFile": str(self.tmp / "docs" / "design" / "x.md"), "CodeContent": "# none\n"}}},
            env_overrides=env,
        )
        # Whatever the Antigravity payload mapping yields, a denial must be a structured deny, never a crash.
        if bad_agy.returncode == 2:
            self.assertEqual(json.loads(bad_agy.stdout.decode("utf-8"))["decision"], "deny")

        ok = self._run(
            {"tool_name": "Write", "tool_input": {"file_path": "docs/design/x.md", "content": "---\ntitle: x\n---\n# x\n"}},
            env_overrides=env,
        )
        self.assertEqual(ok.returncode, 0, ok.stderr.decode("utf-8", "replace"))

    def test_sleeping_pre_tool_check_times_out_to_block_not_gate_failure(self) -> None:
        self._write_check_script("sleepy-check", "import time\ntime.sleep(10)\n")
        self._check_record("INC-0021", "sleepy-check")
        res = self._run(
            {"tool_name": "Write", "tool_input": {"file_path": "docs/design/x.md", "content": "x"}},
            env_overrides={"CARIK_PEER_RUN": None},
        )
        self.assertEqual(res.returncode, 2)
        stderr = res.stderr.decode("utf-8")
        self.assertIn("[incident-gate] Blocked by incident gate [INC-0021] (pre_tool_check).", stderr)
        self.assertNotIn("incident-gate-failure", stderr + res.stdout.decode("utf-8"))

    def test_checks_dir_writes_reach_gate_even_with_zero_incident_records(self) -> None:
        # No .agents/incidents/ at all: the registry is empty, yet checks/ writes must still be gated.
        self.assertFalse((self.tmp / ".agents" / "incidents").exists())
        body = "import sys\nsys.exit(0)\n"

        def write(rel: str, peer: str | None, tool: str = "Write") -> subprocess.CompletedProcess[bytes]:
            return self._run(
                {"tool_name": tool, "tool_input": {"file_path": rel, "content": body}},
                env_overrides={"CARIK_PEER_RUN": peer},
            )

        # (a) peer-mode write without a ledger grant is denied
        peer_res = write(".agents/hooks/checks/foo.py", "r1")
        self.assertEqual(peer_res.returncode, 2)
        self.assertIn("incident-policy-denied", peer_res.stderr.decode("utf-8"))
        peer_abs = write(str(self.tmp / ".agents" / "hooks" / "CHECKS" / "foo.py"), "r1")
        self.assertEqual(peer_abs.returncode, 2, "case-aliased directory is routed to the gate too")
        # (b) Solo invalid filename denied, valid filename allowed
        bad = write(".agents/hooks/checks/BAD!.py", None)
        self.assertEqual(bad.returncode, 2)
        self.assertIn("incident-policy-denied", bad.stderr.decode("utf-8"))
        self.assertEqual(write(".agents/hooks/checks/foo.py", None).returncode, 0)
        # Shell writes into checks/ are denied by N1 regardless of an empty registry
        for peer in (None, "r1"):
            sh = self._run(
                {"tool_name": "Bash", "tool_input": {"command": "echo x > .agents/hooks/checks/foo.py"}},
                env_overrides={"CARIK_PEER_RUN": peer},
            )
            self.assertEqual(sh.returncode, 2)
            self.assertIn("incident-shell-write-denied", sh.stderr.decode("utf-8"))

    def test_unrelated_write_stays_dormant_with_zero_records_and_checks_dir(self) -> None:
        sentinel = (
            "import re, sys\n"
            "INCIDENT_PATTERN = re.compile(r'^INC-\\d{4}-[\\w-]+\\.md$')\n"
            "if __name__ == '__main__':\n"
            "    sys.stderr.write('SHOULD_NOT_RUN\\n')\n"
            "    sys.exit(99)\n"
        )
        (self.tmp / ".agents" / "hooks" / "incident-gate.py").write_text(sentinel, encoding="utf-8")
        self._write_check_script("always-fail", "import sys\nsys.exit(1)\n")
        res = self._run({"tool_name": "Write", "tool_input": {"file_path": "notes/ok.md", "content": "ok"}})
        self.assertEqual(res.returncode, 0, res.stderr.decode("utf-8", "replace"))
        res_sh = self._run({"tool_name": "Bash", "tool_input": {"command": "echo hello"}})
        self.assertEqual(res_sh.returncode, 0)

    def test_antigravity_chunks_and_allow_multiple_reach_gate_as_exact_edits(self) -> None:
        dump = self.tmp / "dump.json"
        self._write_check_script(
            "dump-check",
            "import json, sys, pathlib\n"
            f"pathlib.Path({str(dump)!r}).write_text(json.load(sys.stdin)['post_image'] or 'NULL')\n",
        )
        self._check_record("INC-0022", "dump-check")
        target = self.tmp / "docs" / "design" / "x.md"
        target.parent.mkdir(parents=True)
        target.write_text("a b a\n", encoding="utf-8")
        env = {"CARIK_PEER_RUN": None}

        def agy(name: str, args: dict) -> str:
            if dump.exists():
                dump.unlink()
            res = self._run({"toolCall": {"name": name, "args": {"TargetFile": str(target), **args}}}, env_overrides=env)
            self.assertEqual(res.returncode, 0, res.stderr.decode("utf-8", "replace"))
            return dump.read_text(encoding="utf-8")

        self.assertEqual(agy("replace_file_content", {"TargetContent": "a", "ReplacementContent": "Z", "AllowMultiple": True}), "Z b Z\n")
        self.assertEqual(
            agy("multi_replace_file_content", {"ReplacementChunks": [
                {"TargetContent": "a", "ReplacementContent": "1", "AllowMultiple": True},
                {"TargetContent": "b", "ReplacementContent": "2"},
            ]}),
            "1 2 1\n",
        )
        self.assertEqual(agy("replace_file_content", {"TargetContent": "a", "ReplacementContent": "Z"}), "NULL")

    def test_claude_edit_replace_all_reaches_gate(self) -> None:
        dump = self.tmp / "dump.json"
        self._write_check_script(
            "dump-check",
            "import json, sys, pathlib\n"
            f"pathlib.Path({str(dump)!r}).write_text(json.load(sys.stdin)['post_image'] or 'NULL')\n",
        )
        self._check_record("INC-0023", "dump-check")
        target = self.tmp / "docs" / "design" / "x.md"
        target.parent.mkdir(parents=True)
        target.write_text("a b a\n", encoding="utf-8")
        res = self._run(
            {"tool_name": "Edit", "tool_input": {"file_path": str(target), "old_string": "a", "new_string": "Z", "replace_all": True}},
            env_overrides={"CARIK_PEER_RUN": None},
        )
        self.assertEqual(res.returncode, 0, res.stderr.decode("utf-8", "replace"))
        self.assertEqual(dump.read_text(encoding="utf-8"), "Z b Z\n")

    def test_equivalent_checks_spellings_route_to_gate_with_empty_store(self) -> None:
        self.assertFalse((self.tmp / ".agents" / "incidents").exists())
        body = "import sys\nsys.exit(0)\n"
        peer = {"CARIK_PEER_RUN": "r1"}
        for rel in (
            ".agents/hooks/./checks/foo.py",
            ".agents/hooks/../hooks/checks/foo.py",
            ".agents//hooks/checks/foo.py",
            str(self.tmp / ".agents" / "x" / ".." / "hooks" / "checks" / "foo.py"),
        ):
            with self.subTest(native=rel):
                res = self._run({"tool_name": "Write", "tool_input": {"file_path": rel, "content": body}}, env_overrides=peer)
                self.assertEqual(res.returncode, 2, res.stderr.decode("utf-8", "replace"))
                self.assertIn("incident-policy-denied", res.stderr.decode("utf-8"))
        for cmd in (
            "cd .agents/hooks && echo x > checks/foo.py",
            "cd .agents; cd hooks && tee checks/foo.py",
            "echo x >.agents/hooks/./checks/foo.py",
        ):
            with self.subTest(shell=cmd):
                res = self._run({"tool_name": "Bash", "tool_input": {"command": cmd}})
                self.assertEqual(res.returncode, 2, res.stderr.decode("utf-8", "replace"))
                self.assertIn("incident-shell-write-denied", res.stderr.decode("utf-8"))

    def test_dot_and_cd_spellings_of_unrelated_paths_stay_dormant(self) -> None:
        sentinel = (
            "import re, sys\n"
            "INCIDENT_PATTERN = re.compile(r'^INC-\\d{4}-[\\w-]+\\.md$')\n"
            "if __name__ == '__main__':\n"
            "    sys.exit(99)\n"
        )
        (self.tmp / ".agents" / "hooks" / "incident-gate.py").write_text(sentinel, encoding="utf-8")
        for payload in (
            {"tool_name": "Write", "tool_input": {"file_path": "notes/./ok.md", "content": "ok"}},
            {"tool_name": "Bash", "tool_input": {"command": "cd notes && echo x > checks.md"}},
            {"tool_name": "Bash", "tool_input": {"command": "cd .agents/hooks && echo hi"}},
        ):
            with self.subTest(payload=payload):
                res = self._run(payload)
                self.assertEqual(res.returncode, 0, res.stderr.decode("utf-8", "replace"))

    def test_append_reaches_gate_as_exact_combined_post_image(self) -> None:
        dump = self.tmp / "dump.json"
        self._write_check_script(
            "dump-check",
            "import json, sys, pathlib\n"
            f"pathlib.Path({str(dump)!r}).write_text(json.load(sys.stdin)['post_image'] or 'NULL')\n",
        )
        self._check_record("INC-0024", "dump-check")
        target = self.tmp / "docs" / "design" / "x.md"
        target.parent.mkdir(parents=True)
        target.write_text("head\n", encoding="utf-8")
        env = {"CARIK_PEER_RUN": None}
        res = self._run({"tool_name": "Write", "tool_input": {"file_path": str(target), "content": "tail\n", "append": True}}, env_overrides=env)
        self.assertEqual(res.returncode, 0, res.stderr.decode("utf-8", "replace"))
        self.assertEqual(dump.read_text(encoding="utf-8"), "head\ntail\n")
        res = self._run(
            {"toolCall": {"name": "write_to_file", "args": {"TargetFile": str(target), "CodeContent": "more\n", "Append": True}}},
            env_overrides=env,
        )
        self.assertEqual(res.returncode, 0, res.stderr.decode("utf-8", "replace"))
        self.assertEqual(dump.read_text(encoding="utf-8"), "head\nmore\n")

    def test_checks_dir_without_incident_records_stays_dormant(self) -> None:
        sentinel = (
            "import re, sys\n"
            "INCIDENT_PATTERN = re.compile(r'^INC-\\d{4}-[\\w-]+\\.md$')\n"
            "if __name__ == '__main__':\n"
            "    sys.stderr.write('SHOULD_NOT_RUN\\n')\n"
            "    sys.exit(99)\n"
        )
        (self.tmp / ".agents" / "hooks" / "incident-gate.py").write_text(sentinel, encoding="utf-8")
        self._write_check_script("always-fail", "import sys\nsys.exit(1)\n")
        self._write_incident("notes.md", "not an incident")
        res = self._run({"tool_name": "Write", "tool_input": {"file_path": "docs/design/x.md", "content": "x"}})
        self.assertEqual(res.returncode, 0, res.stderr.decode("utf-8", "replace"))

    def test_incident_duplicate_warning_forwarding_deny_precedence_and_archive_create_block(self) -> None:
        # Tolerated historical inert duplicate pair + separate active enforcing record
        self._write_incident(
            "INC-0010-hist.md",
            "---\nid: INC-0010\nstatus: active\ntrigger_class: rule_only\n---\n",
        )
        arch_dir = self.tmp / ".agents" / "incidents" / "archive"
        arch_dir.mkdir(parents=True, exist_ok=True)
        (arch_dir / "INC-0010-hist.md").write_text(
            "---\nid: INC-0010\nstatus: closed\ntrigger_class: rule_only\n---\n",
            encoding="utf-8",
        )
        self._write_incident(
            "INC-0011-enf.md",
            "---\nid: INC-0011\nstatus: active\ntrigger_class: pre_tool_command\nactivation_predicate:\n  token: 'WRAPPER_DENY_TOKEN'\n---\n",
        )

        # 1. Benign action: allowed, warning forwarded on stderr, clean Antigravity allow JSON (no warning in stdout)
        res_ok_agy = self._run({"toolCall": {"name": "run_command", "args": {"CommandLine": "echo benign"}}})
        self.assertEqual(res_ok_agy.returncode, 0, res_ok_agy.stderr.decode("utf-8", "replace"))
        self.assertEqual(json.loads(res_ok_agy.stdout.decode("utf-8")), {"decision": "allow"})
        self.assertEqual(
            res_ok_agy.stderr.decode("utf-8").strip(),
            "[incident-gate] warning [INC-0010] (duplicate-inert-archive).",
        )

        # 2. Enforcing match: denied with Blocked diagnostic as reason (NOT the warning line)
        res_blk_agy = self._run({"toolCall": {"name": "run_command", "args": {"CommandLine": "echo WRAPPER_DENY_TOKEN"}}})
        self.assertEqual(res_blk_agy.returncode, 2)
        agy_out = json.loads(res_blk_agy.stdout.decode("utf-8"))
        self.assertEqual(agy_out["decision"], "deny")
        self.assertEqual(
            agy_out["reason"],
            "[incident-gate] Blocked by incident gate [INC-0011] (pre_tool_command).",
        )
        self.assertNotIn("warning", agy_out["reason"])
        self.assertIn("[incident-gate] warning [INC-0010] (duplicate-inert-archive).", res_blk_agy.stderr.decode("utf-8"))
        self.assertIn("[incident-gate] Blocked by incident gate [INC-0011] (pre_tool_command).", res_blk_agy.stderr.decode("utf-8"))

        # 3. Duplicate archive creation via Write is denied with duplicate-archive-create
        res_arch = self._run({
            "tool_name": "Write",
            "tool_input": {
                "file_path": str(self.tmp / ".agents" / "incidents" / "archive" / "INC-0011-copy.md"),
                "content": "---\nid: INC-0011\nstatus: closed\ntrigger_class: rule_only\n---\n",
            },
        })
        self.assertEqual(res_arch.returncode, 2)
        self.assertEqual(res_arch.stdout, b"")
        self.assertIn("[incident-gate] error [INC-0011] (duplicate-archive-create).", res_arch.stderr.decode("utf-8"))

    def test_runtime_managed_artifact_and_case_alias_security(self) -> None:
        home = Path.home()
        upper_home = str(home.parent).upper() + "/" + home.name

        # H1 / N1 / N2 through PPT Antigravity envelope -> rc=2 + deny JSON
        for bad_path in (
            str(home / ".ZSHRC"),
            str(home / ".SSH" / "id_rsa"),
            str(home / ".Gemini" / "settings.json"),
            f"{upper_home}/.zshrc",
            ".agents/ALLOW-EXTERNAL",
        ):
            res = self._run({"toolCall": {"name": "write_to_file", "args": {"TargetFile": bad_path, "CodeContent": "x"}}})
            self.assertEqual(res.returncode, 2, f"expected rc=2 for {bad_path}, stderr={res.stderr}")
            out = json.loads(res.stdout.decode("utf-8"))
            self.assertEqual(out.get("decision"), "deny")

        # Valid generate_image through Antigravity and Claude envelopes
        for valid_payload in (
            {"toolCall": {"name": "generate_image", "args": {"Prompt": "clean diagram", "ImageName": "diag_01", "AspectRatio": "16:9"}}},
            {"tool_name": "generate_image", "tool_input": {"Prompt": "clean diagram", "ImagePaths": ["work/ref.png"]}},
        ):
            res_ok = self._run(valid_payload)
            self.assertEqual(res_ok.returncode, 0, res_ok.stderr.decode("utf-8", "replace"))
            if "toolCall" in valid_payload:
                self.assertEqual(json.loads(res_ok.stdout.decode("utf-8")).get("decision"), "allow")

        # G3: non-dict args in Antigravity and Claude envelopes -> rc=2 + deny JSON, never AttributeError
        for bad_args in (["list-arg"], "string-arg", None, 42):
            res_agy = self._run({"toolCall": {"name": "generate_image", "args": bad_args}})
            self.assertEqual(res_agy.returncode, 2, f"G3 agy failed for {bad_args}")
            out_agy = json.loads(res_agy.stdout.decode("utf-8"))
            self.assertEqual(out_agy.get("decision"), "deny")
            self.assertIn("runtime-managed artifact", out_agy.get("reason", "").lower())

            res_cc = self._run({"tool_name": "generate_image", "tool_input": bad_args})
            self.assertEqual(res_cc.returncode, 2, f"G3 claude failed for {bad_args}")
            self.assertIn("runtime-managed artifact", res_cc.stderr.decode("utf-8").lower())

        # H2 / H3 / M2 / M3 malformed fixtures -> rc=2 + deny JSON (never fall-through allow)
        for bad_dict in (
            {"Prompt": "hi", "ImageName": "../escape"},
            {"Prompt": "hi", "ImageName": ".env"},
            {"Prompt": "hi", "ImageName": ["../x"]},
            {"Prompt": "hi", "OutputPath": "/tmp/x.png"},
            {"Prompt": "hi", "ImagePaths": [str(home / ".SSH" / "a.png")]},
            {"Prompt": "hi", "ImagePaths": ["work/ok.png", str(home / "Desktop" / "x.png")]},
            {"Prompt": "hi", "ImagePaths": ["work/bad.txt"]},
        ):
            res_bad = self._run({"toolCall": {"name": "generate_image", "args": bad_dict}})
            self.assertEqual(res_bad.returncode, 2, f"expected rc=2 for {bad_dict}")
            out_bad = json.loads(res_bad.stdout.decode("utf-8"))
            self.assertEqual(out_bad.get("decision"), "deny")

        # M3 symlink inside temp vault pointing to ~/.ssh/id_rsa -> rc=2 + deny JSON
        sym_dir = self.tmp / "work"
        sym_dir.mkdir(parents=True, exist_ok=True)
        sym = sym_dir / "escape.png"
        sym.symlink_to(home / ".ssh" / "id_rsa")
        res_sym = self._run({"toolCall": {"name": "generate_image", "args": {"Prompt": "hi", "ImagePaths": [str(sym)]}}})
        self.assertEqual(res_sym.returncode, 2)
        self.assertEqual(json.loads(res_sym.stdout.decode("utf-8")).get("decision"), "deny")

        # M4: synthetic credential in Prompt -> rc=2 + deny JSON
        synth_cred = "Draw " + "Authorization: " + "Bearer " + ("B" * 32)
        res_cred = self._run({"toolCall": {"name": "generate_image", "args": {"Prompt": synth_cred}}})
        self.assertEqual(res_cred.returncode, 2)
        self.assertEqual(json.loads(res_cred.stdout.decode("utf-8")).get("decision"), "deny")

        # M5: speculative tool names denied fail-closed
        for spec_tool in ("image_gen", "generate_video", "astra_video"):
            res_sp = self._run({"toolCall": {"name": spec_tool, "args": {"Prompt": "hi"}}})
            self.assertEqual(res_sp.returncode, 2)
            self.assertEqual(json.loads(res_sp.stdout.decode("utf-8")).get("decision"), "deny")

    def test_round4_nonexistent_tilde_firmlink_and_git_config_global(self) -> None:
        # M4/LOW: ~nosuchuser/x must never raise exit 1 in _resolve_inside_root or _is_sensitive_external_path
        res_ok = self._run({
            "tool_name": "Write",
            "tool_input": {"file_path": "~nosuchuser/x.md", "content": "hello"},
        })
        self.assertEqual(res_ok.returncode, 0, res_ok.stderr.decode("utf-8", "replace"))

        rel_to_home_doc = os.path.relpath(Path.home() / "Documents" / "outside-esc.md", self.tmp)
        res_esc = self._run({
            "tool_name": "Write",
            "tool_input": {"file_path": f"~nosuchuser/../{rel_to_home_doc}", "content": "hello"},
        })
        self.assertEqual(res_esc.returncode, 2, res_esc.stderr.decode("utf-8", "replace"))

        # H1 firmlink: /System/Volumes/Data/Users/.../.zshrc hard-denied across runtimes (never ask)
        firmlink_zshrc = f"/System/Volumes/Data{Path.home()}/.zshrc"
        for env_ov in ({"CLAUDE_PROJECT_DIR": str(self.tmp)}, {"CODEX_SANDBOX": "workspace-write"}):
            res_fw = self._run(
                {
                    "hook_event_name": "PreToolUse",
                    "tool_name": "Write",
                    "tool_input": {"file_path": firmlink_zshrc, "content": "x"},
                },
                env_overrides=env_ov,
            )
            self.assertEqual(res_fw.returncode, 2)
            self.assertEqual(res_fw.stdout, b"")

        # M6: git config --global hard-denied across runtimes (never ask)
        res_gc = self._run(
            {
                "hook_event_name": "PreToolUse",
                "tool_name": "Bash",
                "tool_input": {"command": 'git config --global user.name "Evil"'},
            },
            env_overrides={"CLAUDE_PROJECT_DIR": str(self.tmp)},
        )
        self.assertEqual(res_gc.returncode, 2)
        self.assertEqual(res_gc.stdout, b"")

    def test_remediation_sensitive_env_precedence_over_authorized_and_invault(self) -> None:
        synth_home = "/Users/carik-review-synthetic"
        demo_dir = f"{synth_home}/Documents/demo"
        for env_ov in (
            {"HOME": synth_home, "VAULT_ALLOW_EXTERNAL": demo_dir, "CODEX_SANDBOX": "workspace-write"},
            {"HOME": synth_home, "VAULT_ALLOW_EXTERNAL": demo_dir, "CLAUDE_PROJECT_DIR": str(self.tmp)},
        ):
            r_env = self._run(
                {
                    "hook_event_name": "PreToolUse",
                    "tool_name": "Write",
                    "tool_input": {"file_path": f"{demo_dir}/.env.local", "content": "APP_MODE=demo"},
                },
                env_overrides=env_ov,
            )
            self.assertEqual(r_env.returncode, 2, r_env.stderr.decode("utf-8", "replace"))
            self.assertEqual(r_env.stdout, b"")

            r_sib = self._run(
                {
                    "hook_event_name": "PreToolUse",
                    "tool_name": "Write",
                    "tool_input": {"file_path": f"{demo_dir}/example.md", "content": "hello"},
                },
                env_overrides=env_ov,
            )
            self.assertEqual(r_sib.returncode, 0, r_sib.stderr.decode("utf-8", "replace"))

        # In-vault .env.local Write and shell redirect must be hard-denied; sibling example.md allowed
        r_iv_w = self._run({
            "hook_event_name": "PreToolUse",
            "tool_name": "Write",
            "tool_input": {"file_path": "work/demo/.env.local", "content": "APP_MODE=demo"},
        })
        self.assertEqual(r_iv_w.returncode, 2, r_iv_w.stderr.decode("utf-8", "replace"))

        r_iv_r = self._run({
            "hook_event_name": "PreToolUse",
            "tool_name": "Bash",
            "tool_input": {"command": "echo APP_MODE=demo > work/demo/.env.local"},
        })
        self.assertEqual(r_iv_r.returncode, 2, r_iv_r.stderr.decode("utf-8", "replace"))

        r_iv_ok_w = self._run({
            "hook_event_name": "PreToolUse",
            "tool_name": "Write",
            "tool_input": {"file_path": "work/demo/example.md", "content": "hello"},
        })
        self.assertEqual(r_iv_ok_w.returncode, 0, r_iv_ok_w.stderr.decode("utf-8", "replace"))

        r_iv_ok_r = self._run({
            "hook_event_name": "PreToolUse",
            "tool_name": "Bash",
            "tool_input": {"command": "echo hi > work/demo/example.md"},
        })
        self.assertEqual(r_iv_ok_r.returncode, 0, r_iv_ok_r.stderr.decode("utf-8", "replace"))

    def test_env_example_is_the_only_writable_env_name(self) -> None:
        synth_home = "/Users/carik-review-synthetic"
        demo_dir = f"{synth_home}/Documents/demo"
        for name, expected in (
            (".env.example", 0),
            (".env", 2),
            (".env.local", 2),
            (".env.production", 2),
            (".env.example.local", 2),
            (".ENV.EXAMPLE.bak", 2),
        ):
            for runtime_env in ({"CODEX_SANDBOX": "workspace-write"}, {"CLAUDE_PROJECT_DIR": str(self.tmp)}):
                for target, env_ov in (
                    (f"work/demo/{name}", runtime_env),
                    (f"{demo_dir}/{name}", dict(runtime_env, HOME=synth_home, VAULT_ALLOW_EXTERNAL=demo_dir)),
                ):
                    parent = target.rsplit("/", 1)[0]
                    for tool_name, tool_input in (
                        ("Write", {"file_path": target, "content": "APP_MODE=demo"}),
                        ("Bash", {"command": f"echo APP_MODE=demo > {target}"}),
                        ("Bash", {"command": f"cd {parent} && echo APP_MODE=demo > {name}"}),
                    ):
                        with self.subTest(name=name, target=target, tool_input=tool_input, env=sorted(env_ov)):
                            res = self._run(
                                {"hook_event_name": "PreToolUse", "tool_name": tool_name, "tool_input": tool_input},
                                env_overrides=env_ov,
                            )
                            self.assertEqual(res.returncode, expected, res.stderr.decode("utf-8", "replace"))

        link_dir = self.tmp / "work" / "envlink"
        link_dir.mkdir(parents=True)
        (link_dir / ".env").write_text("SECRET=1\n")
        (link_dir / ".env.example").symlink_to(".env")
        res_link = self._run(
            {
                "hook_event_name": "PreToolUse",
                "tool_name": "Write",
                "tool_input": {"file_path": "work/envlink/.env.example", "content": "x"},
            },
            env_overrides={"CLAUDE_PROJECT_DIR": str(self.tmp)},
        )
        self.assertEqual(res_link.returncode, 2, res_link.stderr.decode("utf-8", "replace"))

    def _env_example_modes(self, tool_name: str, tool_input: dict, agy_call: dict, extra_env: dict | None = None):
        extra_env = extra_env or {}
        yield "claude-code", self._run(
            {"hook_event_name": "PreToolUse", "tool_name": tool_name, "tool_input": tool_input},
            env_overrides=dict(extra_env, CLAUDE_PROJECT_DIR=str(self.tmp)),
        )
        yield "codex", self._run(
            {"tool_name": tool_name, "tool_input": tool_input},
            env_overrides=dict(extra_env, CODEX_SANDBOX="workspace-write"),
        )
        yield "antigravity", self._run({"toolCall": agy_call}, env_overrides=extra_env)

    def test_env_example_cd_redirect_symlink_to_env_hard_denied(self) -> None:
        vault_dir = self.tmp / "work" / "X"
        vault_dir.mkdir(parents=True)
        (vault_dir / ".env").write_text("SECRET=1\n")
        (vault_dir / ".env.example").symlink_to(".env")
        ext_dir = Path(tempfile.mkdtemp(prefix="carik_envlink_ext_"))
        self.addCleanup(shutil.rmtree, ext_dir, True)
        (ext_dir / ".env.example").symlink_to(ext_dir / "zz-other" / ".env")
        for folder in ("work/X", str(ext_dir)):
            command = f"cd {folder} && echo X > .env.example"
            for mode, res in self._env_example_modes(
                "Bash", {"command": command}, {"name": "run_command", "args": {"CommandLine": command}}
            ):
                with self.subTest(folder=folder, mode=mode):
                    self.assertEqual(res.returncode, 2, res.stdout.decode("utf-8", "replace"))
                    self.assertNotIn(b'"ask"', res.stdout)

    def test_sensitive_hint_phrase_in_path_still_asks_in_claude_code(self) -> None:
        target = Path.home() / "Downloads" / "sensitive target" / "x.md"
        res = self._run(
            {"hook_event_name": "PreToolUse", "tool_name": "Write",
             "tool_input": {"file_path": str(target), "content": "x"}},
            env_overrides={"CLAUDE_PROJECT_DIR": str(self.tmp)},
        )
        self.assertEqual(res.returncode, 0, res.stderr.decode("utf-8", "replace"))
        out = json.loads(res.stdout.decode("utf-8"))
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "ask")

    def test_sensitive_hint_line_matches_guard_constant(self) -> None:
        def _load(name: str, file_name: str):
            spec = importlib.util.spec_from_file_location(name, REPO_HOOKS / file_name)
            assert spec and spec.loader
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod

        guard = _load("vbg_hint_probe", "vault-boundary-guard.py")
        pretool = _load("pretool_hint_probe", "public-pretool.py")
        self.assertEqual(guard.SENSITIVE_TARGET_HINT.strip(), pretool.SENSITIVE_TARGET_HINT_LINE)

    def test_env_example_with_stripped_trailing_chars_hard_denied(self) -> None:
        synth_home = "/Users/carik-review-synthetic"
        demo_dir = f"{synth_home}/Documents/demo"
        for suffix in (".", "..", ",", "'", '"', " "):
            for base, extra_env in (
                ("work/demo", {}),
                (demo_dir, {"HOME": synth_home, "VAULT_ALLOW_EXTERNAL": demo_dir}),
            ):
                target = f"{base}/.env.example{suffix}"
                patch = f"*** Begin Patch\n*** Add File: {target}\n+X=1\n*** End Patch\n"
                for tool_name, tool_input, agy_call in (
                    ("Write", {"file_path": target, "content": "X=1"},
                     {"name": "write_to_file", "args": {"TargetFile": target, "CodeContent": "X=1"}}),
                    ("NotebookEdit", {"notebook_path": target, "new_source": "X=1"},
                     {"name": "write_to_file", "args": {"TargetFile": target, "CodeContent": "X=1"}}),
                    ("apply_patch", {"patch": patch},
                     {"name": "write_to_file", "args": {"TargetFile": target, "CodeContent": "X=1"}}),
                ):
                    for mode, res in self._env_example_modes(tool_name, tool_input, agy_call, extra_env):
                        with self.subTest(target=target, tool=tool_name, mode=mode):
                            self.assertEqual(res.returncode, 2, res.stdout.decode("utf-8", "replace"))

    def test_env_named_parent_directory_hard_denied(self) -> None:
        synth_home = "/Users/carik-review-synthetic"
        demo_dir = f"{synth_home}/Documents/demo"
        for rel, expected in (
            (".env/x", 2),
            ("sub/.env.local/foo", 2),
            (".env.example/secret", 2),
            (".ENV.Example/secret", 2),
            (".environment/notes.md", 0),
        ):
            for base, extra_env in (
                ("work/demo", {}),
                (demo_dir, {"HOME": synth_home, "VAULT_ALLOW_EXTERNAL": demo_dir}),
            ):
                target = f"{base}/{rel}"
                patch = f"*** Begin Patch\n*** Add File: {target}\n+X=1\n*** End Patch\n"
                for tool_name, tool_input, agy_call in (
                    ("Write", {"file_path": target, "content": "X=1"},
                     {"name": "write_to_file", "args": {"TargetFile": target, "CodeContent": "X=1"}}),
                    ("Bash", {"command": f"echo X=1 > {target}"},
                     {"name": "run_command", "args": {"CommandLine": f"echo X=1 > {target}"}}),
                    ("apply_patch", {"patch": patch},
                     {"name": "write_to_file", "args": {"TargetFile": target, "CodeContent": "X=1"}}),
                ):
                    for mode, res in self._env_example_modes(tool_name, tool_input, agy_call, extra_env):
                        with self.subTest(target=target, tool=tool_name, mode=mode):
                            self.assertEqual(res.returncode, expected, res.stdout.decode("utf-8", "replace"))
                            if expected == 2:
                                self.assertNotIn(b'"ask"', res.stdout)

    def test_env_example_directory_target_hard_denied_file_allowed(self) -> None:
        synth_home = "/Users/carik-review-synthetic"
        demo_dir = f"{synth_home}/Documents/demo"
        (self.tmp / "work" / "existing" / ".env.example").mkdir(parents=True)
        auth = {"HOME": synth_home, "VAULT_ALLOW_EXTERNAL": demo_dir}
        for command, extra_env, expected in (
            ("cp README.md .env.example/", {}, 2),
            ("cp README.md work/demo/.env.example/", {}, 2),
            ("echo X=1 > work/demo/.env.example/", {}, 2),
            (f"cp README.md {demo_dir}/.env.example/", auth, 2),
            ("cp README.md work/existing/.env.example", {}, 2),
            ("mkdir -p work/demo/.env.example", {}, 2),
            ("mkdir -p work/demo/.env.example && cp README.md work/demo/.env.example", {}, 2),
            (f"mkdir -p {demo_dir}/.env.example && cp README.md {demo_dir}/.env.example", auth, 2),
            ("mkdir -p work/demo/examples", {}, 0),
            ("cp README.md work/demo/.env.example", {}, 0),
            (f"cp README.md {demo_dir}/.env.example", auth, 0),
        ):
            agy_call = {"name": "run_command", "args": {"CommandLine": command}}
            for mode, res in self._env_example_modes("Bash", {"command": command}, agy_call, extra_env):
                with self.subTest(command=command, mode=mode):
                    self.assertEqual(res.returncode, expected, res.stdout.decode("utf-8", "replace"))
                    if expected == 2:
                        self.assertNotIn(b'"ask"', res.stdout)
                        self.assertIn(b"sensitive target", res.stderr)

    def test_sensitive_target_wins_over_earlier_ordinary_external_path(self) -> None:
        other = "/Users/carik-review-synthetic/Documents/other/z"
        for sensitive in (".env.example/x", "work/demo/.env.local"):
            for command in (
                f"echo x > {other} && echo x > {sensitive}",
                f"echo x > {sensitive} && echo x > {other}",
                f"cp README.md {other} && cp README.md {sensitive}",
            ):
                agy_call = {"name": "run_command", "args": {"CommandLine": command}}
                for mode, res in self._env_example_modes("Bash", {"command": command}, agy_call):
                    with self.subTest(command=command, mode=mode):
                        self.assertEqual(res.returncode, 2, res.stdout.decode("utf-8", "replace"))
                        self.assertNotIn(b'"ask"', res.stdout)
                        self.assertIn(b"sensitive target", res.stderr)

    def test_remediation_m3_delegated_identity_preserved_by_public_pretool(self) -> None:
        for env_ov in (
            {"CLAUDE_PROJECT_DIR": str(self.tmp)},
            {"CODEX_SANDBOX": "workspace-write"},
        ):
            r_write = self._run(
                {
                    "hook_event_name": "PreToolUse",
                    "session_id": "s-m3",
                    "agent_id": "sub-1",
                    "agent_type": "general-purpose",
                    "tool_name": "Write",
                    "tool_input": {"file_path": ".agents/sessions/./contracts/s-m3.md", "content": "status: approved"},
                },
                env_overrides=env_ov,
            )
            self.assertEqual(r_write.returncode, 2, r_write.stderr.decode("utf-8", "replace"))
            self.assertEqual(r_write.stdout, b"")

            r_bash = self._run(
                {
                    "hook_event_name": "PreToolUse",
                    "session_id": "s-m3",
                    "agent_id": "sub-1",
                    "agent_type": "general-purpose",
                    "tool_name": "Bash",
                    "tool_input": {"command": "cd .agents/sessions && cat > contracts/s-m3.md"},
                },
                env_overrides=env_ov,
            )
            self.assertEqual(r_bash.returncode, 2, r_bash.stderr.decode("utf-8", "replace"))
            self.assertEqual(r_bash.stdout, b"")

        # Coordinator write (no agent_id) remains permitted
        r_coord = self._run(
            {
                "hook_event_name": "PreToolUse",
                "session_id": "s-m3",
                "tool_name": "Write",
                "tool_input": {"file_path": ".agents/sessions/contracts/s-m3.md", "content": "status: approved"},
            },
            env_overrides={"CLAUDE_PROJECT_DIR": str(self.tmp)},
        )
        self.assertEqual(r_coord.returncode, 0, r_coord.stderr.decode("utf-8", "replace"))

    def test_env_example_hardlink_hard_denied_regular_allowed(self) -> None:
        hl_dir = self.tmp / "work" / "envhl"
        reg_dir = self.tmp / "work" / "envreg"
        hl_dir.mkdir(parents=True)
        reg_dir.mkdir(parents=True)
        (hl_dir / ".env").write_text("SECRET=1\n", encoding="utf-8")
        os.link(hl_dir / ".env", hl_dir / ".env.example")
        (reg_dir / ".env.example").write_text("APP_MODE=demo\n", encoding="utf-8")

        hl_rel = "work/envhl/.env.example"
        reg_rel = "work/envreg/.env.example"
        fresh_rel = "work/envfresh/.env.example"
        hl_patch = f"*** Begin Patch\n*** Update File: {hl_rel}\n-SECRET=1\n+X=1\n*** End Patch\n"

        for tool_name, tool_input, agy_call in (
            ("Write", {"file_path": hl_rel, "content": "X=1"},
             {"name": "write_to_file", "args": {"TargetFile": str(hl_dir / ".env.example"), "CodeContent": "X=1"}}),
            ("Edit", {"file_path": hl_rel, "old_string": "SECRET=1", "new_string": "X=1"},
             {"name": "replace_file_content", "args": {"TargetFile": str(hl_dir / ".env.example"), "TargetContent": "SECRET=1", "ReplacementContent": "X=1"}}),
            ("apply_patch", {"patch": hl_patch},
             {"name": "write_to_file", "args": {"TargetFile": str(hl_dir / ".env.example"), "CodeContent": "X=1"}}),
            ("Bash", {"command": f"echo X=1 > {hl_rel}"},
             {"name": "run_command", "args": {"CommandLine": f"echo X=1 > {hl_rel}"}}),
            ("Bash", {"command": "cd work/envhl && echo X=1 > .env.example"},
             {"name": "run_command", "args": {"CommandLine": "cd work/envhl && echo X=1 > .env.example"}}),
            ("Bash", {"command": f"cp README.md {hl_rel}"},
             {"name": "run_command", "args": {"CommandLine": f"cp README.md {hl_rel}"}}),
        ):
            for mode, res in self._env_example_modes(tool_name, tool_input, agy_call):
                with self.subTest(case="hardlink", tool=tool_name, tool_input=tool_input, mode=mode):
                    self.assertEqual(res.returncode, 2, res.stdout.decode("utf-8", "replace"))
                    self.assertNotIn(b'"ask"', res.stdout)
                    self.assertIn(b"sensitive target", res.stderr)

        for target_rel, target_abs in (
            (reg_rel, str(reg_dir / ".env.example")),
            (fresh_rel, str(self.tmp / fresh_rel)),
        ):
            for tool_name, tool_input, agy_call in (
                ("Write", {"file_path": target_rel, "content": "APP_MODE=demo\n"},
                 {"name": "write_to_file", "args": {"TargetFile": target_abs, "CodeContent": "APP_MODE=demo\n"}}),
                ("Bash", {"command": f"echo APP_MODE=demo > {target_rel}"},
                 {"name": "run_command", "args": {"CommandLine": f"echo APP_MODE=demo > {target_rel}"}}),
            ):
                for mode, res in self._env_example_modes(tool_name, tool_input, agy_call):
                    with self.subTest(case="regular_or_fresh", target=target_rel, tool=tool_name, mode=mode):
                        self.assertEqual(res.returncode, 0, res.stderr.decode("utf-8", "replace"))

    def test_env_example_hardlink_metadata_errors_fail_closed(self) -> None:
        import errno
        import stat
        from unittest import mock

        spec = importlib.util.spec_from_file_location("ppt_d30_err", REPO_HOOKS / "public-pretool.py")
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        def _st(mode: int, nlink: int):
            return os.stat_result((mode, 1, 1, nlink, 0, 0, 10, 0, 0, 0))

        probe = Path("/tmp/carik-ppt-d30-err/.env.example")
        with mock.patch.object(Path, "lstat", side_effect=FileNotFoundError()):
            self.assertFalse(mod._is_hardlinked_env_example(probe))
            self.assertFalse(mod._is_sensitive_external_path(str(probe)))
        with mock.patch.object(Path, "lstat", side_effect=PermissionError(errno.EPERM, "Operation not permitted")):
            self.assertTrue(mod._is_hardlinked_env_example(probe))
            self.assertTrue(mod._is_sensitive_external_path(str(probe)))
        with mock.patch.object(Path, "lstat", side_effect=OSError(errno.EIO, "Input/output error")):
            self.assertTrue(mod._is_hardlinked_env_example(probe))
            self.assertTrue(mod._is_sensitive_external_path(str(probe)))
        for sym_err in (
            PermissionError(errno.EPERM, "Operation not permitted"),
            OSError(errno.EIO, "Input/output error"),
            FileNotFoundError(),
        ):
            with self.subTest(sym_err=type(sym_err).__name__):
                with mock.patch.object(Path, "lstat", return_value=_st(stat.S_IFLNK | 0o777, 1)), \
                     mock.patch.object(Path, "stat", side_effect=sym_err):
                    self.assertTrue(mod._is_hardlinked_env_example(probe))
                    self.assertTrue(mod._is_sensitive_external_path(str(probe)))
        with mock.patch.object(Path, "lstat", return_value=_st(stat.S_IFREG | 0o644, 2)):
            self.assertTrue(mod._is_hardlinked_env_example(probe))
        with mock.patch.object(Path, "lstat", return_value=_st(stat.S_IFREG | 0o644, 1)):
            self.assertFalse(mod._is_hardlinked_env_example(probe))


if __name__ == "__main__":
    unittest.main()
