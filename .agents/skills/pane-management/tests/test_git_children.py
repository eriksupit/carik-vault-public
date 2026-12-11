import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[4]
SCRIPTS_DIR = REPO_ROOT / ".agents" / "skills" / "pane-management" / "scripts"
GIT_CHILDREN = SCRIPTS_DIR / "git-children.sh"
AUDIT_WRITES = SCRIPTS_DIR / "audit-writes.sh"
SPAWN_TEAM = SCRIPTS_DIR / "spawn-team.sh"


def run_git_children(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["/bin/bash", str(GIT_CHILDREN), *args],
        capture_output=True,
        text=True,
        check=check,
    )


def _can_run_sandbox_exec() -> bool:
    if sys.platform != "darwin":
        return False
    res = subprocess.run(
        ["sandbox-exec", "-p", "(version 1)(allow default)", "/usr/bin/true"],
        capture_output=True,
        check=False,
    )
    return res.returncode == 0


class TestGitChildren(unittest.TestCase):
    def test_status_diff_hash_profiles_are_root_write_and_network_denied(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            (root / ".git").mkdir()
            for sub, extra in (
                ("status", ()),
                ("diff-names", ("0123456", "HEAD")),
                ("hash-object", ("file.txt",)),
            ):
                out = run_git_children("--emit-profile", sub, str(root), *extra).stdout
                self.assertIn('(deny file-write* (subpath "/"))', out)
                self.assertIn("(deny network*)", out)
                self.assertNotIn("config", out)

    def test_remote_add_profile_allows_only_literal_config_and_lock(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            git_dir = root / ".git"
            git_dir.mkdir()
            out = run_git_children(
                "--emit-profile",
                "remote-add",
                str(root),
                "origin",
                "https://example.com/repo.git",
            ).stdout
            self.assertIn('(deny file-write* (subpath "/"))', out)
            self.assertIn("(deny network*)", out)
            self.assertIn(f'(allow file-write* (literal "{git_dir}/config"))', out)
            self.assertIn(f'(allow file-write* (literal "{git_dir}/config.lock"))', out)
            self.assertNotIn("refs/remotes", out)

    def test_push_profile_allows_tracking_refs_and_denies_config_hooks_info(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            git_dir = root / ".git"
            git_dir.mkdir()
            out = run_git_children(
                "--emit-profile", "push", str(root), "origin", "main"
            ).stdout
            self.assertIn('(deny file-write* (subpath "/"))', out)
            self.assertNotIn("(deny network*)", out)
            self.assertIn(f'(allow file-write* (subpath "{git_dir}/refs/remotes"))', out)
            self.assertIn(f'(allow file-write* (subpath "{git_dir}/logs"))', out)
            self.assertIn(f'(allow file-write* (literal "{git_dir}/packed-refs"))', out)
            self.assertIn(f'(deny file-write* (literal "{git_dir}/config"))', out)
            self.assertIn(f'(deny file-write* (subpath "{git_dir}/hooks"))', out)
            self.assertIn(f'(deny file-write* (subpath "{git_dir}/info"))', out)

    def test_rejects_option_smuggling_and_bad_refs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            (root / ".git").mkdir()
            for args in (
                ("--emit-profile", "remote-add", str(root), "--evil", "https://example.com/r.git"),
                ("--emit-profile", "remote-add", str(root), "origin", "--upload-pack=evil"),
                ("--emit-profile", "push", str(root), "origin", "-u"),
                ("--emit-profile", "diff-names", str(root), "--evil", "HEAD"),
                ("--emit-profile", "diff-names", str(root), "0123456", "../etc/passwd"),
            ):
                res = run_git_children(*args, check=False)
                self.assertNotEqual(res.returncode, 0, f"should have rejected {args}")

    def test_uses_absolute_git_no_include_path_no_exec_leak_and_refs_before_dashdash(self) -> None:
        text = GIT_CHILDREN.read_text(encoding="utf-8")
        self.assertIn('GIT_BIN="/usr/bin/git"', text)
        self.assertNotIn("include.path=", text)
        self.assertNotIn("exec sandbox-exec", text)
        self.assertIn('diff --name-only "$1" "$2" --', text)
        self.assertIn("hash-object --no-filters --", text)
        self.assertIn("HEAD:$2", text)
        self.assertNotIn("push -u", text)

    def test_existing_callers_route_status_diff_hash_through_git_children_fail_closed(self) -> None:
        audit_text = AUDIT_WRITES.read_text(encoding="utf-8")
        spawn_text = SPAWN_TEAM.read_text(encoding="utf-8")
        self.assertIn('"$GIT_CHILDREN_SH" status', audit_text)
        self.assertIn('"$GIT_CHILDREN_SH" diff-names', audit_text)
        self.assertIn('"$GIT_CHILDREN_SH" hash-object', audit_text)
        self.assertIn("git-children status failed", audit_text)
        self.assertIn('"$GIT_CHILDREN_SH" status', spawn_text)
        self.assertIn('"$GIT_CHILDREN_SH" hash-object', spawn_text)
        self.assertIn("git-children status failed", spawn_text)

    @unittest.skipUnless(_can_run_sandbox_exec(), "requires unsandboxed macOS launcher")
    def test_diff_names_returns_changed_file_between_two_real_commits(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = pathlib.Path(tmp).resolve()
            env = {
                "PATH": "/usr/bin:/bin",
                "GIT_AUTHOR_NAME": "t",
                "GIT_AUTHOR_EMAIL": "t@t",
                "GIT_COMMITTER_NAME": "t",
                "GIT_COMMITTER_EMAIL": "t@t",
            }
            subprocess.run(["/usr/bin/git", "init", str(repo)], check=True, capture_output=True, env=env)
            (repo / "a.txt").write_text("1\n", encoding="utf-8")
            subprocess.run(["/usr/bin/git", "-C", str(repo), "add", "a.txt"], check=True, env=env)
            subprocess.run(["/usr/bin/git", "-C", str(repo), "commit", "-m", "c1"], check=True, capture_output=True, env=env)
            base = subprocess.run(
                ["/usr/bin/git", "-C", str(repo), "rev-parse", "HEAD"],
                check=True,
                capture_output=True,
                text=True,
                env=env,
            ).stdout.strip()
            (repo / "b.txt").write_text("2\n", encoding="utf-8")
            subprocess.run(["/usr/bin/git", "-C", str(repo), "add", "b.txt"], check=True, env=env)
            subprocess.run(["/usr/bin/git", "-C", str(repo), "commit", "-m", "c2"], check=True, capture_output=True, env=env)

            res = run_git_children("diff-names", str(repo), base, "HEAD")
            self.assertEqual(res.stdout.strip(), "b.txt")

    def test_audit_writes_exits_1_when_git_children_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = pathlib.Path(tmp).resolve()
            scripts = repo / "scripts"
            scripts.mkdir()
            audit_copy = scripts / "audit-writes.sh"
            audit_copy.write_text(AUDIT_WRITES.read_text(encoding="utf-8"), encoding="utf-8")
            # Stub git-children.sh to fail (simulating sandbox-exec exit 71)
            fake_child = scripts / "git-children.sh"
            fake_child.write_text("#!/bin/bash\nexit 71\n", encoding="utf-8")
            subprocess.run(["/usr/bin/git", "init", str(repo)], check=True, capture_output=True)
            st = repo / "state"
            st.mkdir()
            (st / "run.env").write_text(f"CWD={repo}\nBASE_HEAD=\n", encoding="utf-8")
            (st / "baseline.tsv").write_text("", encoding="utf-8")
            roster = st / "roster.json"
            roster.write_text(
                json.dumps({"state_dir": "state", "supervisor": {"write": ["state"]}, "agents": []}),
                encoding="utf-8",
            )
            res = subprocess.run(
                ["/bin/bash", str(audit_copy), str(roster)],
                cwd=str(repo),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 1, f"expected fail-closed exit 1, got {res.returncode}: {res.stdout}{res.stderr}")
            self.assertIn("git-children status failed", res.stderr)


if __name__ == "__main__":
    unittest.main()
