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
    def test_1_gh_keychain_and_env_docker_reads_fail_inside_sandbox(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            fake_env = root / ".env.secret"
            fake_env.write_text("TOKEN=123\n", encoding="utf-8")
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

            env_rd = subprocess.run(
                ["sandbox-exec", "-f", str(prof), "/bin/cat", str(fake_env)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(env_rd.returncode, 0, ".env.secret unexpectedly readable")

            gh_bin = subprocess.run(["which", "gh"], capture_output=True, text=True, check=False)
            if gh_bin.returncode == 0:
                gh = subprocess.run(
                    ["sandbox-exec", "-f", str(prof), gh_bin.stdout.strip(), "auth", "status"],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertNotEqual(gh.returncode, 0, f"gh auth status unexpectedly succeeded: {gh.stdout}")

    def test_2_negative_unix_socket_connect_direct_and_symlinked(self) -> None:
        with tempfile.TemporaryDirectory(dir="/tmp", prefix="m0s-") as tmp:
            root = pathlib.Path(tmp).resolve()
            fake_home = root / "h"
            herdr_dir = fake_home / ".config" / "herdr"
            herdr_dir.mkdir(parents=True)
            sock_path = herdr_dir / "herdr.sock"
            target_sock = root / "external-agent.sock"
            link_sock = herdr_dir / "herdr.sock.agent"

            srv1 = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            srv2 = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            try:
                srv1.bind(str(sock_path))
                srv1.listen(1)
                srv2.bind(str(target_sock))
                srv2.listen(1)
                os.symlink(target_sock, link_sock)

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
                for candidate in (sock_path, link_sock, target_sock):
                    probe = (
                        "import socket; "
                        f"s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); "
                        f"s.connect({str(candidate)!r})"
                    )
                    res = subprocess.run(
                        ["sandbox-exec", "-f", str(prof), sys.executable, "-B", "-c", probe],
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertNotEqual(res.returncode, 0, f"unix-socket connect unexpectedly succeeded: {candidate}")
                    self.assertIn("Operation not permitted", res.stderr)
            finally:
                srv1.close()
                srv2.close()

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

    def test_4_positive_liveness_engine_cli_and_sandboxed_git_status(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            run_a = root / "run-a"
            cache_a = root / "cache-a"
            eng_state = cache_a / "engine-state"
            run_a.mkdir()
            eng_state.mkdir(parents=True)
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
            cmd = (
                f'echo ok > "{run_a}/post.md" && '
                f'echo st > "{eng_state}/state.json" && '
                f'echo x > /dev/null'
            )
            res = subprocess.run(
                ["sandbox-exec", "-f", str(prof), "/bin/sh", "-c", cmd],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual((run_a / "post.md").read_text(encoding="utf-8").strip(), "ok")
            self.assertEqual((eng_state / "state.json").read_text(encoding="utf-8").strip(), "st")

            # Verify an actual installed engine CLI runs under the root-write-denied profile
            # with redirected engine-state env vars.
            env = {
                **os.environ,
                "TMPDIR": str(cache_a),
                "PI_CODING_AGENT_DIR": str(eng_state / "agent"),
                "XDG_STATE_HOME": str(eng_state / "state"),
                "XDG_CACHE_HOME": str(eng_state / "cache"),
            }
            env.pop("SSH_AUTH_SOCK", None)
            ran_engine = False
            for eng in ("omp", "pi", "agy"):
                which = subprocess.run(["which", eng], capture_output=True, text=True, check=False)
                if which.returncode == 0:
                    e_res = subprocess.run(
                        ["sandbox-exec", "-f", str(prof), which.stdout.strip(), "--version"],
                        capture_output=True,
                        text=True,
                        env=env,
                        check=False,
                    )
                    self.assertEqual(e_res.returncode, 0, f"{eng} --version failed in sandbox: {e_res.stderr}")
                    ran_engine = True
                    break
            self.assertTrue(ran_engine, "no engine CLI (omp/pi/agy) found on PATH for liveness check")

            git_res = subprocess.run(
                ["/bin/bash", str(GIT_CHILDREN), "status", str(REPO_ROOT), "--short"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(git_res.returncode, 0, git_res.stderr)

    def test_5_protected_path_escape_integrator_commondir_and_monitor_tty(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            git_dir = root / ".git"
            (git_dir / "objects").mkdir(parents=True)
            (git_dir / "hooks").mkdir(parents=True)
            (git_dir / "info").mkdir(parents=True)
            (git_dir / "modules" / "sub").mkdir(parents=True)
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
            ok_git = subprocess.run(
                ["sandbox-exec", "-f", str(prof), "/bin/sh", "-c", f'echo ok > "{git_dir}/index.lock"'],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(ok_git.returncode, 0, ok_git.stderr)

            for forbidden in (
                git_dir / "config",
                git_dir / "commondir",
                git_dir / "hooks" / "pre-commit",
                git_dir / "info" / "exclude",
                git_dir / "modules" / "sub" / "config",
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
