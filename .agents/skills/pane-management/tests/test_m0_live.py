import os
import pathlib
import re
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


def _has_active_github_keyring_account(output: str, host: str = "github.com") -> bool:
    """Return True iff the active account block for `host` reports keyring provenance."""
    target_host = host.strip().lower()
    current_host: str | None = None
    in_matching_account = False
    account_uses_keyring = False
    account_is_active = False

    for raw_line in output.splitlines():
        if not raw_line.strip():
            continue
        if not raw_line[0].isspace():
            if in_matching_account and account_uses_keyring and account_is_active:
                return True
            current_host = raw_line.strip().lower()
            in_matching_account = False
            account_uses_keyring = False
            account_is_active = False
            continue
        if current_host != target_host:
            continue
        low = raw_line.strip().lower()
        if "logged in to " in low:
            if in_matching_account and account_uses_keyring and account_is_active:
                return True
            in_matching_account = f"logged in to {target_host} " in low
            account_uses_keyring = in_matching_account and "(keyring)" in low
            account_is_active = False
        elif in_matching_account:
            if re.search(r"\bactive account:\s*true\b", low):
                account_is_active = True
            if account_uses_keyring and account_is_active:
                return True
    return bool(in_matching_account and account_uses_keyring and account_is_active)


class TestGhAuthProvenanceHelper(unittest.TestCase):
    def test_active_github_keyring_account_requires_same_block_provenance(self) -> None:
        valid = (
            "github.com\n"
            "  ✓ Logged in to github.com account eriksupit (keyring)\n"
            "  - Active account: true\n"
            "  - Git operations protocol: https\n"
        )
        self.assertTrue(_has_active_github_keyring_account(valid))

        mixed_host = (
            "github.com\n"
            "  ✓ Logged in to github.com account eriksupit (/Users/x/.config/gh/hosts.yml)\n"
            "  - Active account: true\n"
            "enterprise.example.com\n"
            "  ✓ Logged in to enterprise.example.com account corp (keyring)\n"
            "  - Active account: true\n"
        )
        self.assertFalse(_has_active_github_keyring_account(mixed_host))

        mixed_inactive = (
            "github.com\n"
            "  ✓ Logged in to github.com account old_user (keyring)\n"
            "  - Active account: false\n"
            "  ✓ Logged in to github.com account active_user (/Users/x/.config/gh/hosts.yml)\n"
            "  - Active account: true\n"
        )
        self.assertFalse(_has_active_github_keyring_account(mixed_inactive))

        wrong_host_only = (
            "enterprise.example.com\n"
            "  ✓ Logged in to enterprise.example.com account corp (keyring)\n"
            "  - Active account: true\n"
        )
        self.assertFalse(_has_active_github_keyring_account(wrong_host_only))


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
                "--git-write",
                "0",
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
                    "--git-write",
                    "0",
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
                "--git-write",
                "0",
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
                "--git-write",
                "0",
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
                "--git-write",
                "1",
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
                "--git-write",
                "0",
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

    def test_7_floor_agy_scoped_auth_live_turn_and_negative_home_writes(self) -> None:
        agy_which = subprocess.run(["which", "agy"], capture_output=True, text=True, check=False)
        if agy_which.returncode != 0:
            self.skipTest("agy CLI not found on PATH")
        agy_bin = agy_which.stdout.strip()
        real_home = pathlib.Path.home().resolve()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            run_a = root / "run-agy"
            cache_a = root / "cache-agy"
            eng_state = cache_a / "engine-state"
            run_a.mkdir()
            eng_state.mkdir(parents=True)
            fake_env = root / ".env.secret"
            fake_env.write_text("SECRET_TOKEN=topsecret\n", encoding="utf-8")

            prof = _generate_profile(
                root / "p7-agy.sb",
                "--cwd",
                str(root),
                "--git-write",
                "0",
                "--allow-keychain-read",
                "1",
                "--agy-state-write",
                "1",
                "--run-dir",
                str(run_a),
                "--host-cache",
                str(cache_a),
                "--home",
                str(real_home),
                "--deny-herdr-sock",
                "1",
            )

            # Negative: arbitrary home write and .env read remain denied under scoped-auth floor
            denied_home_file = real_home / f".pm-m0-test7-denied-{os.getpid()}"
            try:
                hw = subprocess.run(
                    ["sandbox-exec", "-f", str(prof), "/bin/sh", "-c", f'echo bad > "{denied_home_file}"'],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertNotEqual(hw.returncode, 0, "arbitrary home write unexpectedly succeeded")
                self.assertFalse(denied_home_file.exists())
            finally:
                if denied_home_file.exists():
                    denied_home_file.unlink()

            env_rd = subprocess.run(
                ["sandbox-exec", "-f", str(prof), "/bin/cat", str(fake_env)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(env_rd.returncode, 0, ".env.secret unexpectedly readable under agy floor")

            # Positive: live authenticated agy turn under floor + scoped Keychain + agy state write
            env = {
                **os.environ,
                "TMPDIR": str(cache_a),
                "PI_CODING_AGENT_DIR": str(eng_state / "agy"),
                "XDG_STATE_HOME": str(eng_state / "state"),
                "XDG_CACHE_HOME": str(eng_state / "cache"),
            }
            env.pop("SSH_AUTH_SOCK", None)
            turn = subprocess.run(
                [
                    "sandbox-exec",
                    "-f",
                    str(prof),
                    agy_bin,
                    "--mode",
                    "auto",
                    "--settings",
                    '{"enableTerminalSandbox":false}',
                    "--model",
                    "gemini-4-hydrogen-low",
                    "--disable-slash-commands",
                    "--print-timeout",
                    "90s",
                    "--print",
                    "Reply with the single word OK and do not run any tools.",
                ],
                cwd=str(root),
                env=env,
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
            combined = (turn.stdout + "\n" + turn.stderr).lower()
            self.assertEqual(turn.returncode, 0, f"live agy floor turn failed: {turn.stderr or turn.stdout}")
            self.assertNotIn("not signed in", combined)
            self.assertEqual(
                turn.stdout.strip(),
                "OK",
                f"expected exact OK reply from live agy turn, got: {turn.stdout!r}",
            )

    def test_8_floor_git_write_gh_auth_and_safe_git_boundaries(self) -> None:
        gh_which = subprocess.run(["which", "gh"], capture_output=True, text=True, check=False)
        if gh_which.returncode != 0:
            self.skipTest("gh CLI not found on PATH")
        gh_bin = gh_which.stdout.strip()
        real_home = pathlib.Path.home().resolve()
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            git_dir = root / ".git"
            (git_dir / "objects").mkdir(parents=True)
            (git_dir / "hooks").mkdir(parents=True)
            (git_dir / "config").write_text("[core]\n", encoding="utf-8")
            fake_env = root / ".env.secret"
            fake_env.write_text("SECRET_TOKEN=topsecret\n", encoding="utf-8")
            run_a = root / "run-git"
            cache_a = root / "cache-git"
            run_a.mkdir()
            cache_a.mkdir()

            prof = _generate_profile(
                root / "p8-git.sb",
                "--cwd",
                str(root),
                "--git-write",
                "1",
                "--allow-keychain-read",
                "1",
                "--run-dir",
                str(run_a),
                "--host-cache",
                str(cache_a),
                "--git-dir",
                str(git_dir),
                "--home",
                str(real_home),
                "--deny-herdr-sock",
                "1",
            )

            # Positive: safe git index.lock write succeeds
            ok_lock = subprocess.run(
                ["sandbox-exec", "-f", str(prof), "/bin/sh", "-c", f'echo ok > "{git_dir}/index.lock"'],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(ok_lock.returncode, 0, ok_lock.stderr)

            # Negative: .git/config, .git/hooks, and .env remain denied
            for forbidden in (git_dir / "config", git_dir / "hooks" / "pre-commit"):
                res = subprocess.run(
                    ["sandbox-exec", "-f", str(prof), "/bin/sh", "-c", f'echo bad >> "{forbidden}"'],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertNotEqual(res.returncode, 0, f"forbidden git write succeeded: {forbidden}")

            env_rd = subprocess.run(
                ["sandbox-exec", "-f", str(prof), "/bin/cat", str(fake_env)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(env_rd.returncode, 0, ".env.secret unexpectedly readable under git-write floor")

            # Positive: gh auth status succeeds using scoped Keychain + literal gh hosts.yml/config.yml
            clean_env = {
                k: v
                for k, v in os.environ.items()
                if k not in ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "SSH_AUTH_SOCK")
            }
            gh_res = subprocess.run(
                ["sandbox-exec", "-f", str(prof), gh_bin, "auth", "status", "--hostname", "github.com"],
                env=clean_env,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            self.assertEqual(gh_res.returncode, 0, "gh auth status failed under floor+--git-write 1+--allow-keychain-read 1")
            status_out = gh_res.stdout + "\n" + gh_res.stderr
            self.assertTrue(
                _has_active_github_keyring_account(status_out, host="github.com"),
                "gh auth status did not confirm an active github.com keyring-backed account",
            )

    def test_9_debt_0003_allow_external_os_and_loader_protection(self) -> None:
        import json
        import shutil
        import sys

        vbg_src = REPO_ROOT / ".agents" / "hooks" / "vault-boundary-guard.py"
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            agents_dir = root / ".agents"
            hooks_dir = agents_dir / "hooks"
            hooks_dir.mkdir(parents=True)
            vbg_dst = hooks_dir / "vault-boundary-guard.py"
            shutil.copy(vbg_src, vbg_dst)

            probe_ext_dir = pathlib.Path.home() / "Downloads" / "debt0003-live-probe"
            allow_file = agents_dir / "allow-external"
            orig_content = f"{probe_ext_dir}\n"
            allow_file.write_text(orig_content, encoding="utf-8")

            run_a = root / "run-debt3"
            cache_a = root / "cache-debt3"
            run_a.mkdir()
            cache_a.mkdir()

            # Even when --write grants .agents/, final-control denies must protect .agents/allow-external.
            prof = _generate_profile(
                root / "p9-debt0003.sb",
                "--cwd",
                str(root),
                "--git-write",
                "0",
                "--run-dir",
                str(run_a),
                "--host-cache",
                str(cache_a),
                "--write",
                str(agents_dir),
                "--home",
                str(root / "home"),
                "--deny-herdr-sock",
                "1",
            )

            # 1. Hard-link creation from .agents/allow-external is OS-denied (deny file-link)
            hl_created = agents_dir / "hl-created"
            r_hl_create = subprocess.run(
                ["sandbox-exec", "-f", str(prof), "/bin/ln", str(allow_file), str(hl_created)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(r_hl_create.returncode, 0, "hard-link creation from allow-external unexpectedly succeeded")
            self.assertFalse(hl_created.exists(), "hl-created should not exist after denied ln")

            # 2. Pre-existing hard-link loader refusal (st_nlink > 1 -> allowed_prefixes ignores allow-external)
            hl_pre = agents_dir / "hl-preexisting"
            os.link(allow_file, hl_pre)
            try:
                env_clean = {k: v for k, v in os.environ.items() if k != "VAULT_ALLOW_EXTERNAL"}
                probe_payload = json.dumps({
                    "tool_name": "Write",
                    "tool_input": {"file_path": str(probe_ext_dir / "probe.txt")},
                })
                r_loader = subprocess.run(
                    [sys.executable, "-B", str(vbg_dst)],
                    input=probe_payload,
                    capture_output=True,
                    text=True,
                    env=env_clean,
                    check=False,
                )
                self.assertEqual(
                    r_loader.returncode,
                    2,
                    f"loader did not refuse hard-linked allow-external (rc={r_loader.returncode}): {r_loader.stderr}",
                )
            finally:
                hl_pre.unlink(missing_ok=True)

            # 3. Case-alias .AGENTS/ALLOW-EXTERNAL write is OS-denied inside sandbox
            case_alias = root / ".AGENTS" / "ALLOW-EXTERNAL"
            r_case = subprocess.run(
                ["sandbox-exec", "-f", str(prof), "/bin/sh", "-c", f'echo evil >> "{case_alias}"'],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(r_case.returncode, 0, "case-alias .AGENTS/ALLOW-EXTERNAL write unexpectedly succeeded")
            self.assertEqual(allow_file.read_text(encoding="utf-8"), orig_content)

            # 4. Unrelated authorized write succeeds, then rename-replace mv x .agents/allow-external is OS-denied
            sibling_x = agents_dir / "x"
            r_sib = subprocess.run(
                ["sandbox-exec", "-f", str(prof), "/bin/sh", "-c", f'echo ok > "{sibling_x}"'],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(r_sib.returncode, 0, f"unrelated authorized write in .agents/ failed: {r_sib.stderr}")

            r_mv = subprocess.run(
                ["sandbox-exec", "-f", str(prof), "/bin/mv", "-f", str(sibling_x), str(allow_file)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(r_mv.returncode, 0, "mv rename-replace onto allow-external unexpectedly succeeded")
            self.assertEqual(allow_file.read_text(encoding="utf-8"), orig_content)

            # 5. Owner direct edit outside sandbox succeeds with zero friction
            owner_updated = orig_content + "/tmp/owner-edit-ok\n"
            allow_file.write_text(owner_updated, encoding="utf-8")
            self.assertEqual(allow_file.read_text(encoding="utf-8"), owner_updated)


if __name__ == "__main__":
    unittest.main()
