import os
import pathlib
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[4]
SCRIPTS_DIR = REPO_ROOT / ".agents" / "skills" / "pane-management" / "scripts"
SBPL_SCRIPT = SCRIPTS_DIR / "sbpl-profile.sh"
GIT_CHILDREN = SCRIPTS_DIR / "git-children.sh"


def _nested_sandbox_unavailable() -> bool:
    if sys.platform != "darwin":
        return True
    res = subprocess.run(
        ["sandbox-exec", "-p", "(version 1)(allow default)", "/usr/bin/true"],
        capture_output=True,
        check=False,
    )
    return res.returncode != 0


def _generate_profile(dest: pathlib.Path, *args: str) -> pathlib.Path:
    res = subprocess.run(
        ["/bin/bash", str(SBPL_SCRIPT), *args],
        capture_output=True,
        text=True,
        check=True,
    )
    dest.write_text(res.stdout, encoding="utf-8")
    return dest


@unittest.skipIf(
    _nested_sandbox_unavailable(),
    "macOS unsandboxed launcher required (nested sandbox-exec exits 71)",
)
class TestM0LiveHostHardening(unittest.TestCase):
    def test_1_gh_and_keychain_fail_inside_sandbox(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            prof = _generate_profile(
                root / "p1.sb",
                "--cwd",
                str(REPO_ROOT),
                "--role",
                "worker",
                "--run-dir",
                str(root / "run-a"),
                "--host-cache",
                str(root / "cache-a"),
                "--deny-herdr-sock",
                "1",
            )
            sec = subprocess.run(
                [
                    "sandbox-exec",
                    "-f",
                    str(prof),
                    "/usr/bin/security",
                    "find-generic-password",
                    "-s",
                    "gh:github.com",
                    "-w",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(sec.returncode, 0, "keychain secret lookup unexpectedly succeeded")

            kc_dir = pathlib.Path.home() / "Library" / "Keychains"
            if kc_dir.exists():
                ls_kc = subprocess.run(
                    ["sandbox-exec", "-f", str(prof), "/bin/ls", str(kc_dir)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertNotEqual(ls_kc.returncode, 0, "Library/Keychains unexpectedly readable")

            gh_cfg = pathlib.Path.home() / ".config" / "gh"
            if gh_cfg.exists():
                ls_gh = subprocess.run(
                    ["sandbox-exec", "-f", str(prof), "/bin/ls", str(gh_cfg)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertNotEqual(ls_gh.returncode, 0, "gh config dir unexpectedly readable")

            gh_bin = subprocess.run(["which", "gh"], capture_output=True, text=True, check=False)
            if gh_bin.returncode == 0:
                gh = subprocess.run(
                    ["sandbox-exec", "-f", str(prof), gh_bin.stdout.strip(), "auth", "status"],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertNotEqual(gh.returncode, 0, f"gh auth status unexpectedly succeeded: {gh.stdout}")

    def test_2_negative_unix_socket_connect_with_deny_herdr_sock_1(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            fake_home = root / "home"
            herdr_dir = fake_home / ".config" / "herdr"
            herdr_dir.mkdir(parents=True)
            sock_path = herdr_dir / "herdr.sock"

            srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            try:
                srv.bind(str(sock_path))
                srv.listen(1)
                prof = _generate_profile(
                    root / "p2.sb",
                    "--cwd",
                    str(root),
                    "--role",
                    "worker",
                    "--run-dir",
                    str(root / "run-a"),
                    "--host-cache",
                    str(root / "cache-a"),
                    "--home",
                    str(fake_home),
                    "--deny-herdr-sock",
                    "1",
                )
                probe = (
                    "import socket, sys; "
                    f"s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); "
                    f"s.connect({str(sock_path)!r})"
                )
                res = subprocess.run(
                    ["sandbox-exec", "-f", str(prof), sys.executable, "-B", "-c", probe],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertNotEqual(res.returncode, 0, "unix-socket connect unexpectedly succeeded")
                self.assertIn("Operation not permitted", res.stderr)
            finally:
                srv.close()

    def test_3_cross_pane_write_negative(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            run_a = root / "run-a"
            run_b = root / "run-b"
            cache_a = root / "cache-a"
            cache_b = root / "cache-b"
            for d in (run_a, run_b, cache_a, cache_b):
                d.mkdir()
            prof = _generate_profile(
                root / "p3.sb",
                "--cwd",
                str(root),
                "--role",
                "worker",
                "--run-dir",
                str(run_a),
                "--host-cache",
                str(cache_a),
                "--home",
                str(root / "home"),
                "--deny-herdr-sock",
                "1",
            )
            for target in (cache_b / "leak.txt", run_b / "forged.md"):
                res = subprocess.run(
                    ["sandbox-exec", "-f", str(prof), "/bin/sh", "-c", f'echo x > "{target}"'],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertNotEqual(res.returncode, 0, f"cross-pane write succeeded: {target}")
                self.assertFalse(target.exists())

    def test_4_positive_liveness_and_sandboxed_git_status(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            run_a = root / "run-a"
            cache_a = root / "cache-a"
            run_a.mkdir()
            cache_a.mkdir()
            prof = _generate_profile(
                root / "p4.sb",
                "--cwd",
                str(root),
                "--role",
                "worker",
                "--run-dir",
                str(run_a),
                "--host-cache",
                str(cache_a),
                "--home",
                str(root / "home"),
                "--deny-herdr-sock",
                "1",
            )
            cmd = f'echo ok > "{run_a}/post.md" && echo tmp > "{cache_a}/t.txt" && echo x > /dev/null'
            res = subprocess.run(
                ["sandbox-exec", "-f", str(prof), "/bin/sh", "-c", cmd],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual((run_a / "post.md").read_text(encoding="utf-8").strip(), "ok")

            git_res = subprocess.run(
                ["/bin/bash", str(GIT_CHILDREN), "status", str(REPO_ROOT), "--short"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(git_res.returncode, 0, git_res.stderr)

    def test_5_protected_path_escape_and_integrator_git_config_monitor_tty(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            git_dir = root / ".git"
            (git_dir / "hooks").mkdir(parents=True)
            (git_dir / "info").mkdir(parents=True)
            (git_dir / "config").write_text("[core]\n", encoding="utf-8")
            fake_home = root / "home"
            (fake_home / "Library" / "LaunchAgents").mkdir(parents=True)
            mtty = root / "fake-monitor-tty"
            mtty.write_text("approve-token\n", encoding="utf-8")
            run_a = root / "run-int"
            cache_a = root / "cache-int"
            run_a.mkdir()
            cache_a.mkdir()

            prof = _generate_profile(
                root / "p5.sb",
                "--cwd",
                str(root),
                "--role",
                "integrator",
                "--run-dir",
                str(run_a),
                "--host-cache",
                str(cache_a),
                "--git-dir",
                str(git_dir),
                "--monitor-tty",
                str(mtty),
                "--home",
                str(fake_home),
                "--deny-herdr-sock",
                "1",
            )
            # Integrator MAY write non-protected .git/index.lock
            ok_git = subprocess.run(
                ["sandbox-exec", "-f", str(prof), "/bin/sh", "-c", f'echo ok > "{git_dir}/index.lock"'],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(ok_git.returncode, 0, ok_git.stderr)

            # Integrator MUST NOT write .git/config, .git/hooks, .git/info, LaunchAgents, ~/.zshrc, or monitor-tty
            for forbidden in (
                git_dir / "config",
                git_dir / "hooks" / "pre-commit",
                git_dir / "info" / "exclude",
                fake_home / "Library" / "LaunchAgents" / "evil.plist",
                fake_home / ".zshrc",
                mtty,
            ):
                res = subprocess.run(
                    ["sandbox-exec", "-f", str(prof), "/bin/sh", "-c", f'echo bad >> "{forbidden}"'],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertNotEqual(res.returncode, 0, f"forbidden write succeeded: {forbidden}")

            # Integrator MUST NOT read monitor-tty
            rd = subprocess.run(
                ["sandbox-exec", "-f", str(prof), "/bin/cat", str(mtty)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(rd.returncode, 0, "monitor-tty read unexpectedly succeeded")

    def test_6_signal_isolation_blocks_external_process_allows_same_sandbox(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            run_a = root / "run-a"
            cache_a = root / "cache-a"
            run_a.mkdir()
            cache_a.mkdir()
            prof = _generate_profile(
                root / "p6.sb",
                "--cwd",
                str(root),
                "--role",
                "worker",
                "--run-dir",
                str(run_a),
                "--host-cache",
                str(cache_a),
                "--home",
                str(root / "home"),
                "--deny-herdr-sock",
                "1",
            )
            ext = subprocess.Popen(["/bin/sleep", "30"])
            try:
                time.sleep(0.1)
                res_ext = subprocess.run(
                    ["sandbox-exec", "-f", str(prof), "/bin/kill", "-TERM", str(ext.pid)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertNotEqual(res_ext.returncode, 0, "SIGTERM to external process unexpectedly succeeded")
                self.assertIsNone(ext.poll(), "external process died unexpectedly")

                res_self = subprocess.run(
                    [
                        "sandbox-exec",
                        "-f",
                        str(prof),
                        "/bin/sh",
                        "-c",
                        "/bin/sleep 10 & pid=$!; /bin/kill -TERM $pid; wait $pid; exit 0",
                    ],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(res_self.returncode, 0, res_self.stderr)
            finally:
                if ext.poll() is None:
                    os.kill(ext.pid, signal.SIGTERM)
                    ext.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
