#!/usr/bin/env python3
"""Unit and launcher integration tests for .agents/hooks/brain-lease-guard.py."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unicodedata
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
GUARD = HERE / "brain-lease-guard.py"
SETTINGS = ROOT / ".claude" / "settings.json"
MATCHER = "Agent|Task|Write|Edit|NotebookEdit|Bash"


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _load_launcher_command() -> str:
    data = json.loads(SETTINGS.read_text(encoding="utf-8"))
    for group in data.get("hooks", {}).get("PreToolUse", []):
        if group.get("matcher") == MATCHER:
            for hook in group.get("hooks", []):
                cmd = hook.get("command", "")
                if "brain-lease-guard.py" in cmd:
                    return cmd
    raise AssertionError(
        f"Missing PreToolUse matcher {MATCHER!r} invoking brain-lease-guard.py in {SETTINGS}"
    )


def _init_git_repo(repo: Path) -> None:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.com",
    }
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True, env=env)
    (repo / "README.md").write_text("init\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=repo, check=True, env=env)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=repo, check=True, env=env)


def _add_worktree(repo: Path, wt_path: Path, branch: str) -> Path:
    subprocess.run(
        ["git", "worktree", "add", "-q", "-b", branch, str(wt_path)],
        cwd=repo,
        check=True,
    )
    return wt_path.resolve()


class _LeaseFixtureMixin:
    def _make_repo(self) -> Path:
        td = tempfile.TemporaryDirectory()
        assert isinstance(self, unittest.TestCase)
        self.addCleanup(td.cleanup)
        repo = Path(td.name).resolve() / "repo"
        repo.mkdir()
        _init_git_repo(repo)
        return repo

    def _write_selector(
        self,
        repo: Path,
        session_id: str,
        run_id: str = "run-1",
        phase: str = "ACTIVE",
        extra: dict | None = None,
    ) -> Path:
        sel_dir = repo / ".agents" / "sessions" / "runs" / ".claude-sessions"
        sel_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema_version": 1,
            "session_id": session_id,
            "run_id": run_id,
            "phase": phase,
        }
        if extra:
            payload.update(extra)
        sel = sel_dir / f"{session_id}.json"
        sel.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        return sel

    def _write_roster(
        self,
        repo: Path,
        *,
        run_id: str = "run-1",
        session_id: str = "sess-1",
        phase: str = "ACTIVE",
        brains: dict | None = None,
        extra: dict | None = None,
    ) -> tuple[Path, str]:
        run_dir = repo / ".agents" / "sessions" / "runs" / run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema_version": 1,
            "run_id": run_id,
            "session_id": session_id,
            "phase": phase,
            "brains": brains
            if brains is not None
            else {
                "reader": {
                    "expected_agent_type": "carik-brain-read",
                    "isolation": "none",
                    "write": [],
                },
                "writer": {
                    "expected_agent_type": "carik-brain-write",
                    "isolation": "none",
                    "write": ["docs/out.md", "work/sub/"],
                },
            },
        }
        if extra:
            payload.update(extra)
        raw = (json.dumps(payload, indent=2) + "\n").encode("utf-8")
        roster = run_dir / "claude-roster.json"
        roster.write_bytes(raw)
        return roster, _sha256_bytes(raw)

    def _write_agent_map(
        self,
        repo: Path,
        roster_sha256: str,
        *,
        run_id: str = "run-1",
        session_id: str = "sess-1",
        current_attempts: dict | None = None,
        used_agent_ids: list[str] | None = None,
        bindings: dict | None = None,
    ) -> Path:
        run_dir = repo / ".agents" / "sessions" / "runs" / run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        bindings = bindings if bindings is not None else {}
        payload = {
            "schema_version": 1,
            "run_id": run_id,
            "session_id": session_id,
            "roster_sha256": roster_sha256,
            "current_attempts": current_attempts if current_attempts is not None else {},
            "used_agent_ids": used_agent_ids
            if used_agent_ids is not None
            else sorted(bindings.keys()),
            "bindings": bindings,
        }
        amap = run_dir / "agent-map.json"
        amap.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        return amap

    def _run_guard(
        self,
        repo: Path,
        payload: dict | str,
        *,
        env_extra: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        raw = payload if isinstance(payload, str) else json.dumps(payload)
        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": os.environ.get("HOME", "/tmp"),
            "PYTHONDONTWRITEBYTECODE": "1",
            "CLAUDE_PROJECT_DIR": str(repo),
        }
        if env_extra:
            env.update(env_extra)
        return subprocess.run(
            [sys.executable, "-B", str(GUARD)],
            input=raw,
            text=True,
            capture_output=True,
            cwd=repo,
            env=env,
            check=False,
        )


class LauncherIntegrationTest(_LeaseFixtureMixin, unittest.TestCase):
    """Execute the real .claude/settings.json launcher command via /bin/sh -c."""

    def _run_launcher(
        self,
        *,
        project_dir: Path,
        stdin_text: str,
        path_env: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        cmd = _load_launcher_command()
        env = {
            "CLAUDE_PROJECT_DIR": str(project_dir),
            "HOME": os.environ.get("HOME", "/tmp"),
            "PATH": path_env if path_env is not None else os.environ.get("PATH", "/usr/bin:/bin"),
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        return subprocess.run(
            ["/bin/sh", "-c", cmd],
            input=stdin_text,
            text=True,
            capture_output=True,
            env=env,
            check=False,
        )

    def _assert_safe_stderr(self, stderr: str, forbidden_markers: tuple[str, ...] = ()) -> None:
        self.assertTrue(stderr.strip(), "expected controlled single-line diagnostic on stderr")
        self.assertEqual(len(stderr.strip().splitlines()), 1, f"expected single-line stderr: {stderr!r}")
        self.assertNotIn("Traceback", stderr)
        self.assertNotIn("tool_input", stderr)
        self.assertNotIn("/var/", stderr)
        self.assertNotIn("/tmp/", stderr)
        for marker in forbidden_markers:
            self.assertNotIn(marker, stderr)

    def test_launcher_missing_python3_fails_closed(self):
        repo = self._make_repo()
        res = self._run_launcher(
            project_dir=repo,
            stdin_text='{"hook_event_name":"PreToolUse","session_id":"s1","tool_name":"Write","tool_input":{"file_path":"/tmp/SECRET_MARKER"}}',
            path_env="/nonexistent-bin-dir",
        )
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
        self._assert_safe_stderr(res.stderr, ("SECRET_MARKER", str(repo)))

    def test_launcher_missing_hook_fails_closed(self):
        repo = self._make_repo()
        res = self._run_launcher(
            project_dir=repo / "does-not-exist",
            stdin_text='{"hook_event_name":"PreToolUse","session_id":"s1","tool_name":"Write","tool_input":{"file_path":"/tmp/SECRET_MARKER"}}',
        )
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
        self._assert_safe_stderr(res.stderr, ("SECRET_MARKER", str(repo)))

    def test_launcher_symlinked_hook_fails_closed(self):
        repo = self._make_repo()
        hooks_dir = repo / ".agents" / "hooks"
        hooks_dir.mkdir(parents=True, exist_ok=True)
        real_target = repo / "real_guard.py"
        real_target.write_text("import sys; sys.exit(0)\n", encoding="utf-8")
        (hooks_dir / "brain-lease-guard.py").symlink_to(real_target)
        res = self._run_launcher(
            project_dir=repo,
            stdin_text='{"hook_event_name":"PreToolUse","session_id":"s1","tool_name":"Write","tool_input":{"file_path":"/tmp/SECRET_MARKER"}}',
        )
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
        self._assert_safe_stderr(res.stderr, ("SECRET_MARKER", str(repo)))

    def test_launcher_interpreter_rc2_and_rc1_suppress_raw_stderr(self):
        repo = self._make_repo()
        hooks_dir = repo / ".agents" / "hooks"
        hooks_dir.mkdir(parents=True, exist_ok=True)
        (hooks_dir / "brain-lease-guard.py").write_text("pass\n", encoding="utf-8")

        for rc in (1, 2):
            with self.subTest(rc=rc):
                bin_dir = repo / f"fakebin-{rc}"
                bin_dir.mkdir()
                fake_py = bin_dir / "python3"
                fake_py.write_text(
                    "#!/bin/sh\n"
                    "printf 'Traceback (most recent call last):\\n  File \"/tmp/SYNTHETIC_PATH/x.py\" tool_input=SECRET_MARKER\\n' >&2\n"
                    f"exit {rc}\n",
                    encoding="utf-8",
                )
                fake_py.chmod(fake_py.stat().st_mode | stat.S_IXUSR)
                res = self._run_launcher(
                    project_dir=repo,
                    stdin_text='{"hook_event_name":"PreToolUse","session_id":"s1","tool_name":"Write","tool_input":{"file_path":"/tmp/SECRET_MARKER"}}',
                    path_env=f"{bin_dir}:/usr/bin:/bin",
                )
                self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
                self._assert_safe_stderr(res.stderr, ("SYNTHETIC_PATH", "SECRET_MARKER", str(repo)))

    def test_launcher_real_guard_denial_and_pass(self):
        repo = self._make_repo()
        hooks_dir = repo / ".agents" / "hooks"
        hooks_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(GUARD, hooks_dir / "brain-lease-guard.py")

        # Denial (invalid JSON containing marker)
        deny = self._run_launcher(
            project_dir=repo,
            stdin_text='{"tool_input":"SECRET_MARKER", bad',
        )
        self.assertEqual(deny.returncode, 2, deny.stdout + deny.stderr)
        self._assert_safe_stderr(deny.stderr, ("SECRET_MARKER", str(repo)))

        # Ordinary coordinator pass -> silent exit 0
        ok = self._run_launcher(
            project_dir=repo,
            stdin_text=json.dumps({
                "hook_event_name": "PreToolUse",
                "session_id": "sess-ok",
                "tool_name": "Write",
                "tool_input": {"file_path": str(repo / "README.md")},
            }),
        )
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
        self.assertEqual(ok.stdout, "")
        self.assertEqual(ok.stderr, "")

    def test_launcher_stale_selector_forwards_cleanup_path(self):
        repo = self._make_repo()
        hooks_dir = repo / ".agents" / "hooks"
        hooks_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(GUARD, hooks_dir / "brain-lease-guard.py")
        sel = self._write_selector(repo, "sess-stale-1", run_id="deleted-run")
        cleanup = f"rm -- {sel.relative_to(repo)}"

        # Coordinator Bash survives stale selector (rc=0)
        bash_ok = self._run_launcher(
            project_dir=repo,
            stdin_text=json.dumps({
                "hook_event_name": "PreToolUse",
                "session_id": "sess-stale-1",
                "tool_name": "Bash",
                "tool_input": {"command": "git status"},
            }),
        )
        self.assertEqual(bash_ok.returncode, 0, bash_ok.stdout + bash_ok.stderr)

        # Coordinator Agent denied (rc=2) with exact single-line cleanup path
        agent_deny = self._run_launcher(
            project_dir=repo,
            stdin_text=json.dumps({
                "hook_event_name": "PreToolUse",
                "session_id": "sess-stale-1",
                "tool_name": "Agent",
                "tool_input": {"subagent_type": "general-purpose", "prompt": "hi"},
            }),
        )
        self.assertEqual(agent_deny.returncode, 2, agent_deny.stdout + agent_deny.stderr)
        self._assert_safe_stderr(agent_deny.stderr, (str(repo),))
        self.assertIn(cleanup, agent_deny.stderr)


class EnvelopeAndIdentityTest(_LeaseFixtureMixin, unittest.TestCase):
    def test_malformed_and_duplicate_key_stdin_denied_before_classification(self):
        repo = self._make_repo()
        bad_inputs = [
            "",
            "not json",
            "[]",
            '"hello"',
            "42",
            "null",
            '{"hook_event_name":"PreToolUse","session_id":"s1","tool_name":"Write","tool_name":"Read","tool_input":{}}',
            '{"hook_event_name":"PreToolUse","session_id":"s1","tool_name":"Write","tool_input":{"file_path":"/a","file_path":"/b"}}',
            json.dumps({"hook_event_name": "PostToolUse", "session_id": "s1", "tool_name": "Write", "tool_input": {}}),
            json.dumps({"session_id": "s1", "tool_name": "Write", "tool_input": {}}),
            json.dumps({"hook_event_name": "PreToolUse", "session_id": "s1", "tool_name": "", "tool_input": {}}),
            json.dumps({"hook_event_name": "PreToolUse", "session_id": "s1", "tool_name": "Write", "tool_input": []}),
            json.dumps({"hook_event_name": "PreToolUse", "session_id": "../escape", "tool_name": "Write", "tool_input": {}}),
            json.dumps({"hook_event_name": "PreToolUse", "session_id": "", "tool_name": "Write", "tool_input": {}}),
        ]
        for raw in bad_inputs:
            with self.subTest(raw=raw[:80]):
                res = self._run_guard(repo, raw)
                self.assertEqual(res.returncode, 2, f"expected deny for {raw!r}, got {res.returncode}")

    def test_half_identity_and_malformed_identity_denied(self):
        repo = self._make_repo()
        base = {
            "hook_event_name": "PreToolUse",
            "session_id": "s1",
            "tool_name": "Write",
            "tool_input": {"file_path": str(repo / "README.md")},
        }
        cases = [
            {**base, "agent_id": "a1"},
            {**base, "agent_type": "carik-brain-write"},
            {**base, "agent_id": None, "agent_type": "carik-brain-write"},
            {**base, "agent_id": "a1", "agent_type": None},
            {**base, "agent_id": "", "agent_type": "carik-brain-write"},
            {**base, "agent_id": "a1", "agent_type": ""},
            {**base, "agent_id": 123, "agent_type": "carik-brain-write"},
            {**base, "agent_id": "a" * 129, "agent_type": "carik-brain-write"},
            {**base, "agent_id": "bad\nid", "agent_type": "carik-brain-write"},
        ]
        for payload in cases:
            with self.subTest(payload=payload):
                res = self._run_guard(repo, payload)
                self.assertEqual(res.returncode, 2)

    def test_selector_absent_closed_corrupt_and_unrelated_run_isolation(self):
        repo = self._make_repo()
        # Corrupt unrelated run directory must NOT affect ordinary session with no selector
        corrupt = repo / ".agents" / "sessions" / "runs" / "corrupt-run"
        corrupt.mkdir(parents=True)
        (corrupt / "claude-roster.json").write_text("{broken json", encoding="utf-8")

        for tool in ("Write", "Edit", "Bash", "Agent", "Task"):
            res = self._run_guard(
                repo,
                {
                    "hook_event_name": "PreToolUse",
                    "session_id": "sess-ordinary",
                    "tool_name": tool,
                    "tool_input": {"file_path": str(repo / "README.md")},
                },
            )
            self.assertEqual(res.returncode, 0, f"ordinary coordinator {tool} should pass")

        # Non-Carik custom subagent outside managed run -> exit 0
        custom = self._run_guard(
            repo,
            {
                "hook_event_name": "PreToolUse",
                "session_id": "sess-ordinary",
                "agent_id": "custom-1",
                "agent_type": "user-custom-helper",
                "tool_name": "Write",
                "tool_input": {"file_path": str(repo / "README.md")},
            },
        )
        self.assertEqual(custom.returncode, 0)

        # Canonical Carik agent outside managed run -> exit 2
        for agent_type in ("carik-brain-read", "carik-brain-write"):
            for tool in ("Write", "Edit", "NotebookEdit", "Bash", "Agent", "Task"):
                res = self._run_guard(
                    repo,
                    {
                        "hook_event_name": "PreToolUse",
                        "session_id": "sess-ordinary",
                        "agent_id": "a-out",
                        "agent_type": agent_type,
                        "tool_name": tool,
                        "tool_input": {"file_path": str(repo / "README.md")},
                    },
                )
                self.assertEqual(res.returncode, 2)

        # CLOSED selector -> coordinator allowed, canonical Carik agent denied, custom allowed
        self._write_selector(repo, "sess-closed", phase="CLOSED")
        self.assertEqual(
            self._run_guard(
                repo,
                {
                    "hook_event_name": "PreToolUse",
                    "session_id": "sess-closed",
                    "tool_name": "Agent",
                    "tool_input": {"subagent_type": "general-purpose", "prompt": "hi"},
                },
            ).returncode,
            0,
        )
        self.assertEqual(
            self._run_guard(
                repo,
                {
                    "hook_event_name": "PreToolUse",
                    "session_id": "sess-closed",
                    "agent_id": "a-closed",
                    "agent_type": "carik-brain-write",
                    "tool_name": "Write",
                    "tool_input": {"file_path": str(repo / "README.md")},
                },
            ).returncode,
            2,
        )

        # Symlinked selector -> fail closed even for coordinator
        sel_dir = repo / ".agents" / "sessions" / "runs" / ".claude-sessions"
        real_sel = repo / "real-sel.json"
        real_sel.write_text('{"schema_version":1,"session_id":"sess-sym","run_id":"r1","phase":"CLOSED"}\n', encoding="utf-8")
        (sel_dir / "sess-sym.json").symlink_to(real_sel)
        self.assertEqual(
            self._run_guard(
                repo,
                {
                    "hook_event_name": "PreToolUse",
                    "session_id": "sess-sym",
                    "tool_name": "Write",
                    "tool_input": {"file_path": str(repo / "README.md")},
                },
            ).returncode,
            2,
        )

        # Malformed selector -> managed actor still fails closed
        (sel_dir / "sess-bad.json").write_text("{not-json", encoding="utf-8")
        self.assertEqual(
            self._run_guard(
                repo,
                {
                    "hook_event_name": "PreToolUse",
                    "session_id": "sess-bad",
                    "agent_id": "a-bad",
                    "agent_type": "carik-brain-write",
                    "tool_name": "Write",
                    "tool_input": {"file_path": str(repo / "README.md")},
                },
            ).returncode,
            2,
        )


class CoordinatorSurvivalTest(_LeaseFixtureMixin, unittest.TestCase):
    def setUp(self):
        self.repo = self._make_repo()
        self.selector = self._write_selector(self.repo, "sess-1")
        self.roster, digest = self._write_roster(self.repo)
        self.amap = self._write_agent_map(self.repo, digest)
        self.cleanup = f"rm -- {self.selector.relative_to(self.repo)}"

    def check_tool(self, tool, command="git status", **identity):
        return self._run_guard(self.repo, {
            "hook_event_name": "PreToolUse", "session_id": "sess-1",
            "tool_name": tool, "tool_input": {"command": command}, **identity,
        })

    def check_broken(self):
        before = self.selector.read_bytes()
        for tool in ("Bash", "Write", "Edit", "NotebookEdit", "Task", "Agent"):
            with self.subTest(tool=tool):
                result = self.check_tool(tool)
                self.assertEqual(result.returncode, 2 if tool in ("Task", "Agent") else 0)
                self.assertIn(self.cleanup, result.stderr)
        for actor in ("carik-brain-read", "carik-brain-write"):
            with self.subTest(actor=actor):
                result = self.check_tool("Write", agent_id="a1", agent_type=actor)
                self.assertEqual(result.returncode, 2)
                self.assertNotIn(self.cleanup, result.stderr)
        self.assertEqual(before, self.selector.read_bytes())

    def test_missing_roster(self):
        self.roster.unlink()
        self.check_broken()

    def test_missing_agent_map(self):
        self.amap.unlink()
        self.check_broken()

    def test_malformed_roster(self):
        self.roster.write_text("{")
        self.check_broken()

    def test_malformed_agent_map(self):
        self.amap.write_text("{}")
        self.check_broken()

    def test_digest_mismatch(self):
        self._write_agent_map(self.repo, "0" * 64)
        self.check_broken()

    def test_malformed_selector(self):
        self.selector.write_text("{")
        self.check_broken()

    def test_wrong_order_teardown(self):
        shutil.rmtree(self.roster.parent)
        for command in ("git status", "git commit", "git push --dry-run"):
            with self.subTest(command=command):
                self.assertEqual(self.check_tool("Bash", command).returncode, 0)
        self.check_broken()

    def test_unsafe_authority_files_never_pass(self):
        for path in (self.selector, self.roster, self.amap):
            backup = path.rename(path.with_suffix(".bak"))
            for create in (lambda: path.symlink_to(backup), lambda: os.link(backup, path),
                           lambda: os.mkfifo(path)):
                create()
                for identity in ({}, {"agent_id": "a1", "agent_type": "carik-brain-write"}):
                    self.assertEqual(self.check_tool("Bash", **identity).returncode, 2)
                path.unlink()
            backup.rename(path)
        shutil.rmtree(self.selector.parent)
        self.selector.parent.touch()
        self.assertEqual(self.check_tool("Bash").returncode, 2)


class StateAndLifecycleTest(_LeaseFixtureMixin, unittest.TestCase):
    def test_roster_hash_mismatch_revision_field_and_id_mismatch_denied(self):
        repo = self._make_repo()
        self._write_selector(repo, "sess-1", run_id="run-1")
        roster_path, digest = self._write_roster(repo, run_id="run-1", session_id="sess-1")
        self._write_agent_map(
            repo,
            digest,
            run_id="run-1",
            session_id="sess-1",
            current_attempts={"writer": 1},
            bindings={
                "aid-w1": {
                    "brain_id": "writer",
                    "attempt": 1,
                    "agent_type": "carik-brain-write",
                    "isolation": "none",
                    "workspace_root": str(repo),
                    "status": "ACTIVE",
                }
            },
        )
        req = {
            "hook_event_name": "PreToolUse",
            "session_id": "sess-1",
            "agent_id": "aid-w1",
            "agent_type": "carik-brain-write",
            "tool_name": "Write",
            "tool_input": {"file_path": str(repo / "docs" / "out.md")},
        }
        # Baseline valid -> 0
        self.assertEqual(self._run_guard(repo, req).returncode, 0)

        # Mutate roster bytes without updating map -> 2
        roster_path.write_bytes(roster_path.read_bytes() + b" ")
        self.assertEqual(self._run_guard(repo, req).returncode, 2)

        # Roster with forbidden self-hash or revision field -> 2
        for bad_field in ({"roster_sha256": "abc"}, {"revision": 1}):
            _, bad_digest = self._write_roster(repo, extra=bad_field)
            self._write_agent_map(
                repo,
                bad_digest,
                current_attempts={"writer": 1},
                bindings={
                    "aid-w1": {
                        "brain_id": "writer",
                        "attempt": 1,
                        "agent_type": "carik-brain-write",
                        "isolation": "none",
                        "workspace_root": str(repo),
                        "status": "ACTIVE",
                    }
                },
            )
            self.assertEqual(self._run_guard(repo, req).returncode, 2)

        # Mismatched session_id in agent-map -> 2
        _, good_digest = self._write_roster(repo)
        self._write_agent_map(
            repo,
            good_digest,
            session_id="sess-other",
            current_attempts={"writer": 1},
            bindings={
                "aid-w1": {
                    "brain_id": "writer",
                    "attempt": 1,
                    "agent_type": "carik-brain-write",
                    "isolation": "none",
                    "workspace_root": str(repo),
                    "status": "ACTIVE",
                }
            },
        )
        self.assertEqual(self._run_guard(repo, req).returncode, 2)

    def test_lifecycle_ready_active_continue_replace_revoke_and_duplicate_live(self):
        repo = self._make_repo()
        self._write_selector(repo, "sess-1")
        _, digest = self._write_roster(repo)
        write_req = lambda aid: {
            "hook_event_name": "PreToolUse",
            "session_id": "sess-1",
            "agent_id": aid,
            "agent_type": "carik-brain-write",
            "tool_name": "Write",
            "tool_input": {"file_path": str(repo / "docs" / "out.md")},
        }

        # READY -> denied
        self._write_agent_map(
            repo,
            digest,
            current_attempts={"writer": 1},
            bindings={
                "aid-1": {
                    "brain_id": "writer",
                    "attempt": 1,
                    "agent_type": "carik-brain-write",
                    "isolation": "none",
                    "workspace_root": str(repo),
                    "status": "READY",
                }
            },
        )
        self.assertEqual(self._run_guard(repo, write_req("aid-1")).returncode, 2)

        # ACTIVE -> allowed (and SendMessage continuation with same aid-1 allowed)
        self._write_agent_map(
            repo,
            digest,
            current_attempts={"writer": 1},
            bindings={
                "aid-1": {
                    "brain_id": "writer",
                    "attempt": 1,
                    "agent_type": "carik-brain-write",
                    "isolation": "none",
                    "workspace_root": str(repo),
                    "status": "ACTIVE",
                }
            },
        )
        self.assertEqual(self._run_guard(repo, write_req("aid-1")).returncode, 0)
        self.assertEqual(self._run_guard(repo, write_req("aid-1")).returncode, 0)

        # Replacement: attempt 2 with aid-2 ACTIVE, aid-1 REVOKED
        self._write_agent_map(
            repo,
            digest,
            current_attempts={"writer": 2},
            used_agent_ids=["aid-1", "aid-2"],
            bindings={
                "aid-1": {
                    "brain_id": "writer",
                    "attempt": 1,
                    "agent_type": "carik-brain-write",
                    "isolation": "none",
                    "workspace_root": str(repo),
                    "status": "REVOKED",
                },
                "aid-2": {
                    "brain_id": "writer",
                    "attempt": 2,
                    "agent_type": "carik-brain-write",
                    "isolation": "none",
                    "workspace_root": str(repo),
                    "status": "ACTIVE",
                },
            },
        )
        self.assertEqual(self._run_guard(repo, write_req("aid-1")).returncode, 2)
        self.assertEqual(self._run_guard(repo, write_req("aid-2")).returncode, 0)

        # Duplicate live ACTIVE bindings for same brain -> denied
        self._write_agent_map(
            repo,
            digest,
            current_attempts={"writer": 2},
            used_agent_ids=["aid-1", "aid-2"],
            bindings={
                "aid-1": {
                    "brain_id": "writer",
                    "attempt": 2,
                    "agent_type": "carik-brain-write",
                    "isolation": "none",
                    "workspace_root": str(repo),
                    "status": "ACTIVE",
                },
                "aid-2": {
                    "brain_id": "writer",
                    "attempt": 2,
                    "agent_type": "carik-brain-write",
                    "isolation": "none",
                    "workspace_root": str(repo),
                    "status": "ACTIVE",
                },
            },
        )
        self.assertEqual(self._run_guard(repo, write_req("aid-2")).returncode, 2)

        # Duplicate entry in used_agent_ids -> denied (ID reuse)
        self._write_agent_map(
            repo,
            digest,
            current_attempts={"writer": 2},
            used_agent_ids=["aid-2", "aid-2"],
            bindings={
                "aid-2": {
                    "brain_id": "writer",
                    "attempt": 2,
                    "agent_type": "carik-brain-write",
                    "isolation": "none",
                    "workspace_root": str(repo),
                    "status": "ACTIVE",
                },
            },
        )
        self.assertEqual(self._run_guard(repo, write_req("aid-2")).returncode, 2)

    def test_worktree_workspace_assignment_and_concurrent_writer_invariants(self):
        repo = self._make_repo()
        wt1 = _add_worktree(repo, repo.parent / "wt-1", "wt-branch-1")
        wt2 = _add_worktree(repo, repo.parent / "wt-2", "wt-branch-2")
        self._write_selector(repo, "sess-wt")
        _, digest = self._write_roster(
            repo,
            session_id="sess-wt",
            brains={
                "w1": {"expected_agent_type": "carik-brain-write", "isolation": "worktree", "write": ["a/"]},
                "w2": {"expected_agent_type": "carik-brain-write", "isolation": "worktree", "write": ["b/"]},
                "wnone": {"expected_agent_type": "carik-brain-write", "isolation": "none", "write": ["c/"]},
            },
        )

        # Single ACTIVE worktree writer on its own worktree -> allowed; writing to main or sibling -> denied
        self._write_agent_map(
            repo,
            digest,
            session_id="sess-wt",
            current_attempts={"w1": 1, "w2": 1},
            bindings={
                "aid-w1": {
                    "brain_id": "w1",
                    "attempt": 1,
                    "agent_type": "carik-brain-write",
                    "isolation": "worktree",
                    "workspace_root": str(wt1),
                    "status": "ACTIVE",
                },
                "aid-w2": {
                    "brain_id": "w2",
                    "attempt": 1,
                    "agent_type": "carik-brain-write",
                    "isolation": "worktree",
                    "workspace_root": str(wt2),
                    "status": "READY",
                },
            },
        )
        self.assertEqual(
            self._run_guard(
                repo,
                {
                    "hook_event_name": "PreToolUse",
                    "session_id": "sess-wt",
                    "agent_id": "aid-w1",
                    "agent_type": "carik-brain-write",
                    "tool_name": "Write",
                    "tool_input": {"file_path": str(wt1 / "a" / "f.md")},
                },
            ).returncode,
            0,
        )
        # Writing to main repo -> denied
        self.assertEqual(
            self._run_guard(
                repo,
                {
                    "hook_event_name": "PreToolUse",
                    "session_id": "sess-wt",
                    "agent_id": "aid-w1",
                    "agent_type": "carik-brain-write",
                    "tool_name": "Write",
                    "tool_input": {"file_path": str(repo / "a" / "f.md")},
                },
            ).returncode,
            2,
        )
        # Writing to sibling worktree -> denied
        self.assertEqual(
            self._run_guard(
                repo,
                {
                    "hook_event_name": "PreToolUse",
                    "session_id": "sess-wt",
                    "agent_id": "aid-w1",
                    "agent_type": "carik-brain-write",
                    "tool_name": "Write",
                    "tool_input": {"file_path": str(wt2 / "a" / "f.md")},
                },
            ).returncode,
            2,
        )

        # Worktree writer assigned main project root -> denied even if only 1 ACTIVE
        self._write_agent_map(
            repo,
            digest,
            session_id="sess-wt",
            current_attempts={"w1": 1},
            bindings={
                "aid-w1": {
                    "brain_id": "w1",
                    "attempt": 1,
                    "agent_type": "carik-brain-write",
                    "isolation": "worktree",
                    "workspace_root": str(repo),
                    "status": "ACTIVE",
                },
            },
        )
        self.assertEqual(
            self._run_guard(
                repo,
                {
                    "hook_event_name": "PreToolUse",
                    "session_id": "sess-wt",
                    "agent_id": "aid-w1",
                    "agent_type": "carik-brain-write",
                    "tool_name": "Write",
                    "tool_input": {"file_path": str(repo / "a" / "f.md")},
                },
            ).returncode,
            2,
        )

        # Two ACTIVE worktree writers on distinct registered worktrees -> allowed
        self._write_agent_map(
            repo,
            digest,
            session_id="sess-wt",
            current_attempts={"w1": 1, "w2": 1},
            bindings={
                "aid-w1": {
                    "brain_id": "w1",
                    "attempt": 1,
                    "agent_type": "carik-brain-write",
                    "isolation": "worktree",
                    "workspace_root": str(wt1),
                    "status": "ACTIVE",
                },
                "aid-w2": {
                    "brain_id": "w2",
                    "attempt": 1,
                    "agent_type": "carik-brain-write",
                    "isolation": "worktree",
                    "workspace_root": str(wt2),
                    "status": "ACTIVE",
                },
            },
        )
        self.assertEqual(
            self._run_guard(
                repo,
                {
                    "hook_event_name": "PreToolUse",
                    "session_id": "sess-wt",
                    "agent_id": "aid-w2",
                    "agent_type": "carik-brain-write",
                    "tool_name": "Write",
                    "tool_input": {"file_path": str(wt2 / "b" / "g.md")},
                },
            ).returncode,
            0,
        )

        # Two ACTIVE worktree writers sharing the same worktree -> denied
        self._write_agent_map(
            repo,
            digest,
            session_id="sess-wt",
            current_attempts={"w1": 1, "w2": 1},
            bindings={
                "aid-w1": {
                    "brain_id": "w1",
                    "attempt": 1,
                    "agent_type": "carik-brain-write",
                    "isolation": "worktree",
                    "workspace_root": str(wt1),
                    "status": "ACTIVE",
                },
                "aid-w2": {
                    "brain_id": "w2",
                    "attempt": 1,
                    "agent_type": "carik-brain-write",
                    "isolation": "worktree",
                    "workspace_root": str(wt1),
                    "status": "ACTIVE",
                },
            },
        )
        self.assertEqual(
            self._run_guard(
                repo,
                {
                    "hook_event_name": "PreToolUse",
                    "session_id": "sess-wt",
                    "agent_id": "aid-w1",
                    "agent_type": "carik-brain-write",
                    "tool_name": "Write",
                    "tool_input": {"file_path": str(wt1 / "a" / "f.md")},
                },
            ).returncode,
            2,
        )

        # Mixed ACTIVE none + worktree writers -> denied
        self._write_agent_map(
            repo,
            digest,
            session_id="sess-wt",
            current_attempts={"w1": 1, "wnone": 1},
            bindings={
                "aid-w1": {
                    "brain_id": "w1",
                    "attempt": 1,
                    "agent_type": "carik-brain-write",
                    "isolation": "worktree",
                    "workspace_root": str(wt1),
                    "status": "ACTIVE",
                },
                "aid-wn": {
                    "brain_id": "wnone",
                    "attempt": 1,
                    "agent_type": "carik-brain-write",
                    "isolation": "none",
                    "workspace_root": str(repo),
                    "status": "ACTIVE",
                },
            },
        )
        self.assertEqual(
            self._run_guard(
                repo,
                {
                    "hook_event_name": "PreToolUse",
                    "session_id": "sess-wt",
                    "agent_id": "aid-wn",
                    "agent_type": "carik-brain-write",
                    "tool_name": "Write",
                    "tool_input": {"file_path": str(repo / "c" / "h.md")},
                },
            ).returncode,
            2,
        )

        # None writer assigned a worktree root -> denied
        self._write_agent_map(
            repo,
            digest,
            session_id="sess-wt",
            current_attempts={"wnone": 1},
            bindings={
                "aid-wn": {
                    "brain_id": "wnone",
                    "attempt": 1,
                    "agent_type": "carik-brain-write",
                    "isolation": "none",
                    "workspace_root": str(wt1),
                    "status": "ACTIVE",
                },
            },
        )
        self.assertEqual(
            self._run_guard(
                repo,
                {
                    "hook_event_name": "PreToolUse",
                    "session_id": "sess-wt",
                    "agent_id": "aid-wn",
                    "agent_type": "carik-brain-write",
                    "tool_name": "Write",
                    "tool_input": {"file_path": str(wt1 / "c" / "h.md")},
                },
            ).returncode,
            2,
        )


class ToolMatrixAndPathContainmentTest(_LeaseFixtureMixin, unittest.TestCase):
    def test_managed_actor_hard_denies_and_coordinator_spawn_matching(self):
        repo = self._make_repo()
        self._write_selector(repo, "sess-1")
        _, digest = self._write_roster(
            repo,
            brains={
                "reader": {"expected_agent_type": "carik-brain-read", "isolation": "none", "write": []},
                "writer": {"expected_agent_type": "carik-brain-write", "isolation": "worktree", "write": ["docs/plan"]},
            },
        )
        self._write_agent_map(
            repo,
            digest,
            current_attempts={"reader": 1, "writer": 1},
            bindings={
                "aid-r": {
                    "brain_id": "reader",
                    "attempt": 1,
                    "agent_type": "carik-brain-read",
                    "isolation": "none",
                    "workspace_root": str(repo),
                    "status": "ACTIVE",
                },
            },
        )

        # Managed actors hard-denied on Bash/NotebookEdit/Agent/Task
        for tool in ("Bash", "NotebookEdit", "Agent", "Task"):
            self.assertEqual(
                self._run_guard(
                    repo,
                    {
                        "hook_event_name": "PreToolUse",
                        "session_id": "sess-1",
                        "agent_id": "aid-r",
                        "agent_type": "carik-brain-read",
                        "tool_name": tool,
                        "tool_input": {"command": "ls"},
                    },
                ).returncode,
                2,
            )

        # carik-brain-read hard-denied on Write/Edit
        for tool in ("Write", "Edit"):
            self.assertEqual(
                self._run_guard(
                    repo,
                    {
                        "hook_event_name": "PreToolUse",
                        "session_id": "sess-1",
                        "agent_id": "aid-r",
                        "agent_type": "carik-brain-read",
                        "tool_name": tool,
                        "tool_input": {"file_path": str(repo / "docs" / "plan" / "a.md")},
                    },
                ).returncode,
                2,
            )

        # Unknown agent_type inside active managed session -> denied
        self.assertEqual(
            self._run_guard(
                repo,
                {
                    "hook_event_name": "PreToolUse",
                    "session_id": "sess-1",
                    "agent_id": "aid-x",
                    "agent_type": "user-custom-helper",
                    "tool_name": "Write",
                    "tool_input": {"file_path": str(repo / "docs" / "plan" / "a.md")},
                },
            ).returncode,
            2,
        )

        # Coordinator Agent/Task matching
        for tool in ("Agent", "Task"):
            # Valid reader spawn
            self.assertEqual(
                self._run_guard(
                    repo,
                    {
                        "hook_event_name": "PreToolUse",
                        "session_id": "sess-1",
                        "tool_name": tool,
                        "tool_input": {
                            "subagent_type": "carik-brain-read",
                            "prompt": "[brain:reader] Read files",
                        },
                    },
                ).returncode,
                0,
            )
            # Valid writer spawn with worktree
            self.assertEqual(
                self._run_guard(
                    repo,
                    {
                        "hook_event_name": "PreToolUse",
                        "session_id": "sess-1",
                        "tool_name": tool,
                        "tool_input": {
                            "subagent_type": "carik-brain-write",
                            "isolation": "worktree",
                            "prompt": "[brain:writer] Write plan",
                        },
                    },
                ).returncode,
                0,
            )
            # Reject fork
            self.assertEqual(
                self._run_guard(
                    repo,
                    {
                        "hook_event_name": "PreToolUse",
                        "session_id": "sess-1",
                        "tool_name": tool,
                        "tool_input": {
                            "subagent_type": "fork",
                            "prompt": "[brain:reader] Forked",
                        },
                    },
                ).returncode,
                2,
            )
            # Reject missing worktree isolation on worktree brain
            self.assertEqual(
                self._run_guard(
                    repo,
                    {
                        "hook_event_name": "PreToolUse",
                        "session_id": "sess-1",
                        "tool_name": tool,
                        "tool_input": {
                            "subagent_type": "carik-brain-write",
                            "prompt": "[brain:writer] Missing isolation",
                        },
                    },
                ).returncode,
                2,
            )
            # Reject wrong subagent_type for brain
            self.assertEqual(
                self._run_guard(
                    repo,
                    {
                        "hook_event_name": "PreToolUse",
                        "session_id": "sess-1",
                        "tool_name": tool,
                        "tool_input": {
                            "subagent_type": "carik-brain-write",
                            "prompt": "[brain:reader] Mismatched type",
                        },
                    },
                ).returncode,
                2,
            )

    def test_path_containment_reserved_paths_symlinks_hardlinks_and_grants(self):
        repo = self._make_repo()
        self._write_selector(repo, "sess-p")
        _, digest = self._write_roster(
            repo,
            session_id="sess-p",
            brains={
                "writer": {
                    "expected_agent_type": "carik-brain-write",
                    "isolation": "none",
                    "write": ["docs/plan/", "work/file.md"],
                }
            },
        )
        self._write_agent_map(
            repo,
            digest,
            session_id="sess-p",
            current_attempts={"writer": 1},
            bindings={
                "aid-w": {
                    "brain_id": "writer",
                    "attempt": 1,
                    "agent_type": "carik-brain-write",
                    "isolation": "none",
                    "workspace_root": str(repo),
                    "status": "ACTIVE",
                }
            },
        )

        def check_write(file_path: str) -> int:
            return self._run_guard(
                repo,
                {
                    "hook_event_name": "PreToolUse",
                    "session_id": "sess-p",
                    "agent_id": "aid-w",
                    "agent_type": "carik-brain-write",
                    "tool_name": "Write",
                    "tool_input": {"file_path": file_path},
                },
            ).returncode

        # New file with missing parent dirs inside explicit directory grant -> allowed
        self.assertEqual(check_write(str(repo / "docs" / "plan" / "nested" / "new.md")), 0)
        # Directory grant itself (not a descendant) -> denied
        self.assertEqual(check_write(str(repo / "docs" / "plan")), 2)
        # Missing exact file grant -> allowed
        self.assertEqual(check_write(str(repo / "work" / "file.md")), 0)
        # Descendant below exact-file grant (even when file is missing) -> denied
        self.assertEqual(check_write(str(repo / "work" / "file.md" / "child.md")), 2)
        # Relative path -> denied
        self.assertEqual(check_write("docs/plan/new.md"), 2)
        # Sibling prefix -> denied
        self.assertEqual(check_write(str(repo / "docs" / "plans" / "evil.md")), 2)
        self.assertEqual(check_write(str(repo / "work" / "file.md.bak")), 2)

        # Linked workspace alias submitted as tool file_path -> denied lexically
        ws_alias = repo.parent / "repo-symlink-alias"
        ws_alias.symlink_to(repo, target_is_directory=True)
        self.assertEqual(check_write(str(ws_alias / "docs" / "plan" / "a.md")), 2)

        # Non-canonical symlinked workspace_root in agent-map -> denied
        self._write_agent_map(
            repo,
            digest,
            session_id="sess-p",
            current_attempts={"writer": 1},
            bindings={
                "aid-w": {
                    "brain_id": "writer",
                    "attempt": 1,
                    "agent_type": "carik-brain-write",
                    "isolation": "none",
                    "workspace_root": str(ws_alias),
                    "status": "ACTIVE",
                }
            },
        )
        self.assertEqual(check_write(str(repo / "docs" / "plan" / "a.md")), 2)
        self.assertEqual(check_write(str(ws_alias / "docs" / "plan" / "a.md")), 2)

        # Restore canonical workspace_root for below-root symlink/hardlink checks
        self._write_agent_map(
            repo,
            digest,
            session_id="sess-p",
            current_attempts={"writer": 1},
            bindings={
                "aid-w": {
                    "brain_id": "writer",
                    "attempt": 1,
                    "agent_type": "carik-brain-write",
                    "isolation": "none",
                    "workspace_root": str(repo),
                    "status": "ACTIVE",
                }
            },
        )

        # Symlink inside grant -> denied
        (repo / "docs" / "plan").mkdir(parents=True)
        outside = repo.parent / "outside.txt"
        outside.write_text("x", encoding="utf-8")
        sym_file = repo / "docs" / "plan" / "link.md"
        sym_file.symlink_to(outside)
        self.assertEqual(check_write(str(sym_file)), 2)

        # Dangling symlink -> denied
        dangling = repo / "docs" / "plan" / "dangling.md"
        dangling.symlink_to(repo / "docs" / "plan" / "nonexistent.md")
        self.assertEqual(check_write(str(dangling)), 2)

        # Hardlink (st_nlink > 1) -> denied
        orig = repo / "orig.txt"
        orig.write_text("data", encoding="utf-8")
        hl = repo / "docs" / "plan" / "hard.md"
        os.link(orig, hl)
        self.assertEqual(check_write(str(hl)), 2)

        # Reserved control paths denied even under broad grant
        _, broad_digest = self._write_roster(
            repo,
            session_id="sess-p",
            brains={
                "writer": {
                    "expected_agent_type": "carik-brain-write",
                    "isolation": "none",
                    "write": [".claude/", ".git/", ".git", ".agents/"],
                }
            },
        )
        self._write_agent_map(
            repo,
            broad_digest,
            session_id="sess-p",
            current_attempts={"writer": 1},
            bindings={
                "aid-w": {
                    "brain_id": "writer",
                    "attempt": 1,
                    "agent_type": "carik-brain-write",
                    "isolation": "none",
                    "workspace_root": str(repo),
                    "status": "ACTIVE",
                }
            },
        )
        reserved_targets = [
            str(repo / ".claude" / "settings.json"),
            str(repo / ".CLAUDE" / "settings.local.json"),
            str(repo / ".claude" / "agents" / "carik-brain-write.md"),
            str(repo / ".git" / "HEAD"),
            str(repo / ".GIT" / "config"),
            str(repo / ".git"),
            str(repo / ".agents" / "sessions" / "runs" / "run-1" / "agent-map.json"),
            str(repo / ".agents" / "hooks" / "brain-lease-guard.py"),
            str(repo / unicodedata.normalize("NFD", ".agents") / "HOOKS" / "x.py"),
        ]
        for target in reserved_targets:
            with self.subTest(target=target):
                self.assertEqual(check_write(target), 2)

        # Roster validation rejects empty writer write[], overlapping grants, and non-canonical grants
        bad_rosters = [
            {"w": {"expected_agent_type": "carik-brain-write", "isolation": "none", "write": []}},
            {"r": {"expected_agent_type": "carik-brain-read", "isolation": "none", "write": ["docs"]}},
            {
                "w1": {"expected_agent_type": "carik-brain-write", "isolation": "none", "write": ["docs"]},
                "w2": {"expected_agent_type": "carik-brain-write", "isolation": "none", "write": ["docs/a.md"]},
            },
            {"w": {"expected_agent_type": "carik-brain-write", "isolation": "none", "write": ["docs/../x"]}},
            {"w": {"expected_agent_type": "carik-brain-write", "isolation": "none", "write": ["/abs/path"]}},
            {"w": {"expected_agent_type": "carik-brain-write", "isolation": "none", "write": [" docs/a.md"]}},
        ]
        for brains in bad_rosters:
            with self.subTest(brains=brains):
                _, bd = self._write_roster(repo, session_id="sess-p", brains=brains)
                self._write_agent_map(
                    repo,
                    bd,
                    session_id="sess-p",
                    current_attempts={next(iter(brains)): 1},
                    bindings={
                        "aid-w": {
                            "brain_id": next(iter(brains)),
                            "attempt": 1,
                            "agent_type": "carik-brain-write",
                            "isolation": "none",
                            "workspace_root": str(repo),
                            "status": "ACTIVE",
                        }
                    },
                )
                self.assertEqual(check_write(str(repo / "docs" / "a.md")), 2)

    def test_delegated_subagent_cannot_write_contracts_via_noncanonical_or_cd_paths_m3(self):
        repo = self._make_repo()
        (repo / ".agents" / "sessions" / "contracts").mkdir(parents=True, exist_ok=True)
        (repo / "work").mkdir(parents=True, exist_ok=True)
        sym_contracts = repo / "work" / "contracts-link"
        sym_contracts.symlink_to(repo / ".agents" / "sessions" / "contracts", target_is_directory=True)

        # Ordinary session (no selector) and CLOSED session: non-Carik delegated subagent
        # must still be blocked from touching .agents/sessions/contracts/ via any path spelling or cd.
        for session_id, write_closed in (("sess-ordinary-m3", False), ("sess-closed-m3", True)):
            if write_closed:
                self._write_selector(repo, session_id, phase="CLOSED")

            # Coordinator writing contract stays allowed
            coord = self._run_guard(
                repo,
                {
                    "hook_event_name": "PreToolUse",
                    "session_id": session_id,
                    "tool_name": "Write",
                    "tool_input": {"file_path": str(repo / ".agents" / "sessions" / "contracts" / f"{session_id}.md")},
                },
            )
            self.assertEqual(coord.returncode, 0, f"coordinator write blocked ({session_id})")

            # Delegated subagent writing ordinary file stays allowed
            ok_sub = self._run_guard(
                repo,
                {
                    "hook_event_name": "PreToolUse",
                    "session_id": session_id,
                    "agent_id": "sub-1",
                    "agent_type": "general-purpose",
                    "tool_name": "Write",
                    "tool_input": {"file_path": str(repo / "README.md")},
                },
            )
            self.assertEqual(ok_sub.returncode, 0, f"ordinary delegated write blocked ({session_id})")

            for bad_path in (
                f"{repo}/.agents/sessions/contracts/{session_id}.md",
                f"{repo}/.agents/sessions//contracts/{session_id}.md",
                f"{repo}/.agents/sessions/./contracts/{session_id}.md",
                f"{repo}/.agents/sessions/runs/../contracts/{session_id}.md",
                ".agents/sessions//contracts/s1.md",
                ".agents/sessions/./contracts/s1.md",
                str(sym_contracts / f"{session_id}.md"),
            ):
                with self.subTest(session=session_id, bad_path=bad_path):
                    res = self._run_guard(
                        repo,
                        {
                            "hook_event_name": "PreToolUse",
                            "session_id": session_id,
                            "agent_id": "sub-1",
                            "agent_type": "general-purpose",
                            "tool_name": "Write",
                            "tool_input": {"file_path": bad_path},
                        },
                    )
                    self.assertEqual(res.returncode, 2, f"expected deny for {bad_path}")

            for bad_cmd in (
                f"echo x > .agents/sessions//contracts/{session_id}.md",
                f"echo x > .agents/sessions/./contracts/{session_id}.md",
                f"cd .agents/sessions && cat > contracts/{session_id}.md",
                f"cd .agents && cd sessions/contracts && tee {session_id}.md",
                f"echo x > work/contracts-link/{session_id}.md",
            ):
                with self.subTest(session=session_id, bad_cmd=bad_cmd):
                    res = self._run_guard(
                        repo,
                        {
                            "hook_event_name": "PreToolUse",
                            "session_id": session_id,
                            "agent_id": "sub-1",
                            "agent_type": "general-purpose",
                            "tool_name": "Bash",
                            "tool_input": {"command": bad_cmd},
                        },
                    )
                    self.assertEqual(res.returncode, 2, f"expected deny for {bad_cmd}")


if __name__ == "__main__":
    unittest.main()
