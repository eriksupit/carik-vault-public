import os
import pathlib
import subprocess
import tempfile
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[4]
SCRIPTS_DIR = REPO_ROOT / ".agents" / "skills" / "pane-management" / "scripts"
SBPL_SCRIPT = SCRIPTS_DIR / "sbpl-profile.sh"
SPAWN_SCRIPT = SCRIPTS_DIR / "spawn-team.sh"


def run_sbpl(*args: str, env: dict[str, str] | None = None) -> str:
    res = subprocess.run(
        ["/bin/bash", str(SBPL_SCRIPT), *args],
        capture_output=True,
        text=True,
        check=True,
        env=env,
    )
    return res.stdout


class TestSbplProfile(unittest.TestCase):
    def test_test_fixture_emits_valid_order_and_core_primitives(self) -> None:
        out = run_sbpl("--test-fixture")
        lines = out.splitlines()

        root_deny = lines.index('(deny file-write* (subpath "/"))')
        dev_null = lines.index('(allow file-write* (literal "/dev/null"))')
        self.assertLess(root_deny, dev_null)

        self.assertIn("(deny signal)", lines)
        self.assertIn("(allow signal (target same-sandbox))", lines)
        self.assertNotIn("/dev/tty.*", out)
        self.assertIn('(allow file-write* (literal "/dev/tty"))', lines)
        self.assertIn('(allow file-write* (literal "/dev/ptmx"))', lines)
        self.assertIn('(allow file-write* (literal "/dev/dtracehelper"))', lines)
        self.assertIn("com.apple.SecurityServer", out)
        self.assertIn("Library/Keychains", out)
        self.assertIn(".docker/config.json", out)
        self.assertIn('(deny file-read* (regex #"/\\.env([^/]*)$"))', lines)
        self.assertIn("herdr.sock.agent", out)
        self.assertIn("com\\.apple\\.launchd", out)

    def test_integrator_uses_strict_git_allowlist_and_final_denies(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            git_dir = root / ".git"
            git_dir.mkdir()
            out = run_sbpl(
                "--cwd",
                str(root),
                "--git-write",
                "1",
                "--run-dir",
                str(root / "run"),
                "--host-cache",
                str(root / "cache"),
                "--git-dir",
                str(git_dir),
                "--monitor-tty",
                "/dev/ttys009",
                "--home",
                str(root / "home"),
            )
            lines = out.splitlines()
            # Must NOT allow whole .git subpath (prevents .git/commondir escape)
            self.assertNotIn(f'(allow file-write* (subpath "{git_dir}"))', lines)
            allow_obj = lines.index(f'(allow file-write* (subpath "{git_dir}/objects"))')
            deny_cfg = lines.index(f'(deny file-write* (literal "{git_dir}/config"))')
            deny_cd = lines.index(f'(deny file-write* (literal "{git_dir}/commondir"))')
            deny_hooks = lines.index(f'(deny file-write* (subpath "{git_dir}/hooks"))')
            deny_info = lines.index(f'(deny file-write* (subpath "{git_dir}/info"))')
            deny_mod = lines.index(f'(deny file-write* (subpath "{git_dir}/modules"))')
            deny_mtty_r = lines.index('(deny file-read* (literal "/dev/ttys009"))')
            deny_mtty_w = lines.index('(deny file-write* (literal "/dev/ttys009"))')

            for idx in (deny_cfg, deny_cd, deny_hooks, deny_info, deny_mod, deny_mtty_r, deny_mtty_w):
                self.assertGreater(idx, allow_obj)

    def test_leaf_symlink_agent_socket_denies_both_link_and_target(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            home = root / "home"
            herdr = home / ".config" / "herdr"
            herdr.mkdir(parents=True)
            target = root / "real-agent.sock"
            target.write_text("", encoding="utf-8")
            link = herdr / "herdr.sock.agent"
            os.symlink(target, link)
            out = run_sbpl(
                "--cwd",
                str(root),
                "--run-dir",
                str(root / "run"),
                "--host-cache",
                str(root / "cache"),
                "--home",
                str(home),
            )
            self.assertIn(f'(deny network-outbound (remote unix-socket (literal "{link}")))', out)
            self.assertIn(f'(deny network-outbound (remote unix-socket (literal "{target}")))', out)

    def test_herdr_sock_flag_toggles_socket_and_inbox_access(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            inbox = root / "inbox"
            home = root / "home"
            out_0 = run_sbpl(
                "--cwd",
                str(root),
                "--run-dir",
                str(root / "run"),
                "--host-cache",
                str(root / "cache"),
                "--inbox-dir",
                str(inbox),
                "--home",
                str(home),
                "--deny-herdr-sock",
                "0",
            )
            self.assertIn(f'(allow file-write* (subpath "{inbox}"))', out_0)
            self.assertNotIn(
                f'(deny network-outbound (remote unix-socket (subpath "{home}/.config/herdr")))',
                out_0,
            )

            out_1 = run_sbpl(
                "--cwd",
                str(root),
                "--run-dir",
                str(root / "run"),
                "--host-cache",
                str(root / "cache"),
                "--inbox-dir",
                str(inbox),
                "--home",
                str(home),
                "--deny-herdr-sock",
                "1",
            )
            self.assertIn(
                f'(deny network-outbound (remote unix-socket (subpath "{home}/.config/herdr")))',
                out_1,
            )
            self.assertIn(f'(deny file-write* (subpath "{inbox}"))', out_1)
            self.assertNotIn(f'(allow file-write* (subpath "{inbox}"))', out_1)

    def test_file_write_target_uses_literal_not_subpath(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            f = root / "note.md"
            f.write_text("hi", encoding="utf-8")
            out = run_sbpl(
                "--cwd",
                str(root),
                "--run-dir",
                str(root / "run"),
                "--host-cache",
                str(root / "cache"),
                "--write",
                str(f),
                "--home",
                str(root / "home"),
            )
            self.assertIn(f'(allow file-write* (literal "{f}"))', out)
            self.assertNotIn(f'(allow file-write* (subpath "{f}"))', out)

    def test_spawn_team_uses_bin_bash_env_redirects_and_flags(self) -> None:
        text = SPAWN_SCRIPT.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("#!/bin/bash\n"))
        self.assertIn("sbpl-profile.sh", text)
        self.assertIn("env -u SSH_AUTH_SOCK", text)
        self.assertNotIn("OMP_AGENT_DIR", text)
        self.assertIn('if [ "$PM_SBPL_FLOOR" = "1" ]; then', text)
        self.assertIn("PI_CODING_AGENT_DIR=", text)
        self.assertIn("XDG_STATE_HOME=", text)
        self.assertIn("PM_DENY_HERDR_SOCK", text)
        self.assertIn("PM_SBPL_FLOOR", text)
        self.assertIn("--allow-keychain-read", text)
        self.assertIn("--agy-state-write", text)
        self.assertIn('--project-hardened --cwd "$cwd"', text)
        self.assertNotIn("\nresolve() {", text)

    def test_debt_0003_allow_external_write_and_link_denies_all_modes_and_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            real_root = pathlib.Path(tmp).resolve() / "vault-real"
            real_root.mkdir()
            alias_root = pathlib.Path(tmp).resolve() / "vault-link"
            os.symlink(real_root, alias_root)
            home = pathlib.Path(tmp).resolve() / "home"
            home.mkdir()

            canon_ae = f"{alias_root}/.agents/allow-external"
            real_ae = f"{real_root}/.agents/allow-external"

            # 1. Full floor mode (even when --write grants .agents/, final denies appear AFTER allow)
            agents_dir = real_root / ".agents"
            agents_dir.mkdir()
            full_out = run_sbpl(
                "--cwd",
                str(alias_root),
                "--run-dir",
                str(real_root / "run"),
                "--host-cache",
                str(real_root / "cache"),
                "--write",
                str(agents_dir),
                "--home",
                str(home),
            )
            full_lines = full_out.splitlines()
            allow_agents_idx = full_lines.index(f'(allow file-write* (subpath "{agents_dir}"))')
            for expected in (
                f'(deny file-write* (literal "{canon_ae}"))',
                f'(deny file-link (literal "{canon_ae}"))',
                f'(deny file-write* (literal "{real_ae}"))',
                f'(deny file-link (literal "{real_ae}"))',
            ):
                self.assertIn(expected, full_lines)
                self.assertGreater(full_lines.index(expected), allow_agents_idx)

            # 2. --project-hardened mode
            ph_out = run_sbpl(
                "--project-hardened",
                "--cwd",
                str(alias_root),
                "--git-write",
                "0",
                "--home",
                str(home),
            )
            for expected in (
                f'(deny file-write* (literal "{canon_ae}"))',
                f'(deny file-link (literal "{canon_ae}"))',
                f'(deny file-write* (literal "{real_ae}"))',
                f'(deny file-link (literal "{real_ae}"))',
            ):
                self.assertIn(expected, ph_out.splitlines())

            # 3. --legacy-denies mode
            leg_out = run_sbpl(
                "--legacy-denies",
                "--cwd",
                str(alias_root),
                "--home",
                str(home),
            )
            for expected in (
                f'(deny file-write* (literal "{canon_ae}"))',
                f'(deny file-link (literal "{canon_ae}"))',
                f'(deny file-write* (literal "{real_ae}"))',
                f'(deny file-link (literal "{real_ae}"))',
            ):
                self.assertIn(expected, leg_out.splitlines())

            # 4. Fail-closed when trusted root (--cwd) is empty in --project-hardened and --legacy-denies
            for mode_flag in ("--project-hardened", "--legacy-denies"):
                res = subprocess.run(
                    ["/bin/bash", str(SBPL_SCRIPT), mode_flag, "--home", str(home)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertNotEqual(res.returncode, 0, f"{mode_flag} without --cwd did not fail closed")
                self.assertIn("--cwd", res.stderr)

    def test_scoped_auth_flags_default_zero_keychain_and_emit_after_denies(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            home = root / "home"
            home.mkdir()
            base = run_sbpl(
                "--cwd",
                str(root),
                "--run-dir",
                str(root / "run"),
                "--host-cache",
                str(root / "cache"),
                "--home",
                str(home),
            )
            self.assertNotIn(f'(allow file-read* (subpath "{home}/Library/Keychains"))', base)
            self.assertNotIn('(allow mach-lookup (global-name "com.apple.SecurityServer")', base)
            self.assertNotIn(f'(allow file-write* (subpath "{home}/.gemini/antigravity-cli"))', base)
            self.assertNotIn(f'(allow file-read* (literal "{home}/.config/gh/hosts.yml"))', base)

            agy_floor = run_sbpl(
                "--cwd",
                str(root),
                "--git-write",
                "0",
                "--allow-keychain-read",
                "1",
                "--agy-state-write",
                "1",
                "--run-dir",
                str(root / "run"),
                "--host-cache",
                str(root / "cache"),
                "--home",
                str(home),
            )
            lines = agy_floor.splitlines()
            deny_root = lines.index('(deny file-write* (subpath "/"))')
            deny_kc = lines.index(f'(deny file-read* (subpath "{home}/Library/Keychains"))')
            deny_mach = lines.index(
                '(deny mach-lookup (global-name "com.apple.SecurityServer") (global-name "com.apple.securityd.xpc") (global-name "com.apple.security.agent") (global-name "com.apple.secd"))'
            )
            allow_kc = lines.index(f'(allow file-read* (subpath "{home}/Library/Keychains"))')
            allow_mach = lines.index(
                '(allow mach-lookup (global-name "com.apple.SecurityServer") (global-name "com.apple.securityd.xpc") (global-name "com.apple.security.agent") (global-name "com.apple.secd"))'
            )
            allow_agy = lines.index(f'(allow file-write* (subpath "{home}/.gemini/antigravity-cli"))')
            self.assertGreater(allow_kc, deny_kc)
            self.assertGreater(allow_mach, deny_mach)
            self.assertGreater(allow_agy, deny_root)
            self.assertNotIn(f'(allow file-read* (literal "{home}/.config/gh/hosts.yml"))', agy_floor)

            git_floor = run_sbpl(
                "--cwd",
                str(root),
                "--git-write",
                "1",
                "--allow-keychain-read",
                "1",
                "--run-dir",
                str(root / "run"),
                "--host-cache",
                str(root / "cache"),
                "--home",
                str(home),
            )
            glines = git_floor.splitlines()
            deny_gh = glines.index(f'(deny file-read* (subpath "{home}/.config/gh"))')
            allow_hosts = glines.index(f'(allow file-read* (literal "{home}/.config/gh/hosts.yml"))')
            allow_cfg = glines.index(f'(allow file-read* (literal "{home}/.config/gh/config.yml"))')
            self.assertGreater(allow_hosts, deny_gh)
            self.assertGreater(allow_cfg, deny_gh)
            self.assertNotIn(f'(allow file-write* (subpath "{home}/.gemini/antigravity-cli"))', git_floor)

    def test_scoped_home_exceptions_reject_parent_and_leaf_symlinks_fail_closed(self) -> None:
        cases = (
            ("keychain-parent", ["--allow-keychain-read", "1"], "Library", True),
            ("keychain-leaf", ["--allow-keychain-read", "1"], "Library/Keychains", False),
            ("agy-parent", ["--agy-state-write", "1"], ".gemini", True),
            ("agy-leaf", ["--agy-state-write", "1"], ".gemini/antigravity-cli", False),
            ("gh-parent", ["--git-write", "1"], ".config/gh", True),
            ("gh-hosts-leaf", ["--git-write", "1"], ".config/gh/hosts.yml", False),
            ("gh-config-leaf", ["--git-write", "1"], ".config/gh/config.yml", False),
        )
        for label, extra_flags, link_rel, _is_parent in cases:
            with self.subTest(label=label), tempfile.TemporaryDirectory() as tmp:
                root = pathlib.Path(tmp).resolve()
                home = root / "home"
                home.mkdir()
                escape_target = root / "escape-target"
                escape_target.mkdir()
                link_path = home / link_rel
                link_path.parent.mkdir(parents=True, exist_ok=True)
                os.symlink(escape_target, link_path)
                res = subprocess.run(
                    [
                        "/bin/bash",
                        str(SBPL_SCRIPT),
                        "--cwd",
                        str(root),
                        "--run-dir",
                        str(root / "run"),
                        "--host-cache",
                        str(root / "cache"),
                        "--home",
                        str(home),
                        *extra_flags,
                    ],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertNotEqual(res.returncode, 0, f"{label}: symlink was NOT rejected!\n{res.stdout}")
                self.assertIn("symlink", res.stderr.lower())


if __name__ == "__main__":
    unittest.main()
