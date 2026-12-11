import pathlib
import subprocess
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


class TestGitChildren(unittest.TestCase):
    def test_status_profile_is_root_write_denied_and_network_denied(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            (root / ".git").mkdir()
            out = run_git_children("--emit-profile", "status", str(root)).stdout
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

    def test_rejects_option_smuggling_arguments(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            (root / ".git").mkdir()
            r1 = run_git_children(
                "--emit-profile", "remote-add", str(root), "--evil", "https://example.com/r.git", check=False
            )
            self.assertNotEqual(r1.returncode, 0)
            r2 = run_git_children(
                "--emit-profile", "remote-add", str(root), "origin", "--upload-pack=evil", check=False
            )
            self.assertNotEqual(r2.returncode, 0)
            r3 = run_git_children(
                "--emit-profile", "push", str(root), "origin", "-u", check=False
            )
            self.assertNotEqual(r3.returncode, 0)

    def test_uses_absolute_git_and_no_invalid_include_path_flag(self) -> None:
        text = GIT_CHILDREN.read_text(encoding="utf-8")
        self.assertIn('GIT_BIN="/usr/bin/git"', text)
        self.assertNotIn("include.path=", text)
        self.assertIn("HEAD:$2", text)
        self.assertNotIn("push -u", text)

    def test_existing_callers_route_git_status_through_git_children(self) -> None:
        audit_text = AUDIT_WRITES.read_text(encoding="utf-8")
        spawn_text = SPAWN_TEAM.read_text(encoding="utf-8")
        self.assertIn("git-children.sh", audit_text)
        self.assertIn('"$GIT_CHILDREN_SH" status', audit_text)
        self.assertIn('"$GIT_CHILDREN_SH" diff-names', audit_text)
        self.assertIn("git-children.sh", spawn_text)
        self.assertIn('"$GIT_CHILDREN_SH" status', spawn_text)


if __name__ == "__main__":
    unittest.main()
