import importlib.util
import os
import pathlib
import tempfile
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[4]
SCRIPTS_DIR = REPO_ROOT / ".agents" / "skills" / "pane-management" / "scripts"
RESPAWN_PATH = SCRIPTS_DIR / "respawn-controller.py"


def _load_respawn():
    spec = importlib.util.spec_from_file_location("respawn_controller", RESPAWN_PATH)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


RC = _load_respawn()


class TestRespawnController(unittest.TestCase):
    def test_clean_single_pane_respawn_allows_wal_close_during_stop_and_regenerates_sbpl(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            leased = root / "work" / "research" / "intake.md"
            leased.parent.mkdir(parents=True)
            leased.write_text("draft v1\n", encoding="utf-8")

            run_dir = root / ".agents" / "sessions" / "runs" / "r1" / "writer"
            host_cache = root / "cache" / "writer"
            cred_file = host_cache / "engine-state" / "pi" / "agent.db"
            cred_file.parent.mkdir(parents=True)
            cred_file.write_text("before-close\n", encoding="utf-8")
            profile_path = root / "sandbox" / "writer.sb"

            RC.write_checkpoint(
                run_dir,
                repo_root=root,
                progress="wrote intake",
                leased_files=["work/research/intake.md"],
                next_step="edit work/research/summary.md",
                mark_ready=True,
            )

            alive = {"writer": True}
            spawned = []

            def stop_fn(b: str) -> None:
                # Simulate live engine WAL checkpoint during shutdown (must NOT false-fail)
                cred_file.write_text("after-wal-close\n", encoding="utf-8")
                alive[b] = False

            res = RC.execute_single_pane_respawn(
                repo_root=root,
                run_id="r1",
                brain="writer",
                git_write=False,
                run_dir=run_dir,
                host_cache=host_cache,
                profile_path=profile_path,
                new_write_set=["work/research/intake.md", "work/research/summary.md"],
                expected_leased_files=["work/research/intake.md"],
                stop_fn=stop_fn,
                is_alive_fn=lambda b: alive[b],
                spawn_fn=lambda b, p, cp: spawned.append((b, p, cp)) or "spawned-ok",
                home_dir=root / "home",
            )
            self.assertEqual(res["status"], "respawned")
            self.assertEqual(res["credentials_preserved"], 1)
            self.assertEqual(cred_file.read_text(encoding="utf-8"), "after-wal-close\n")
            self.assertEqual(len(spawned), 1)
            prof_text = profile_path.read_text(encoding="utf-8")
            self.assertIn(str((root / "work/research/summary.md").resolve()), prof_text)

    def test_refuses_intermediate_parent_symlink_swap_and_unsafe_checkpoint_keys(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            (root / "work" / "research").mkdir(parents=True)
            # Parent-dir symlink swap: work/research/sub -> ../.. (points to repo root -> AGENTS.md)
            os.symlink("../..", root / "work" / "research" / "sub")

            with self.assertRaises(RC.RespawnError):
                RC.regenerate_sbpl_profile(
                    profile_path=root / "sandbox/writer.sb",
                    cwd=root,
                    git_write=False,
                    run_dir=root / ".agents/sessions/runs/r1/writer",
                    host_cache=root / "cache/writer",
                    write_set=["work/research/sub/AGENTS.md"],
                    home_dir=root / "home",
                )

            # Untrusted checkpoint key '/etc/hosts' must be refused before hashing
            cp = root / "bad-checkpoint.md"
            cp.write_text('```json\n{"leased_file_hashes": {"/etc/hosts": "abc"}}\n```\n', encoding="utf-8")
            with self.assertRaises(RC.RespawnError):
                RC.verify_leased_file_hashes(cp, root)

            # Malformed checkpoint JSON raises RespawnError (not raw JSONDecodeError)
            cp2 = root / "corrupt.md"
            cp2.write_text("```json\n{not-json\n```\n", encoding="utf-8")
            with self.assertRaises(RC.RespawnError):
                RC.parse_checkpoint(cp2)

    def test_floor_respawn_forwards_engine_agy_and_git_write_scoped_auth_and_git_dirs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            git_dir = root / ".git"
            (git_dir / "objects").mkdir(parents=True)
            leased = root / "work" / "a.md"
            leased.parent.mkdir(parents=True)
            leased.write_text("v1\n", encoding="utf-8")
            home = root / "home"
            home.mkdir()

            # 1. floor + agy emits Keychain read + mach-lookup + agy state write
            run_agy = root / ".agents" / "sessions" / "runs" / "r2" / "agy-brain"
            cache_agy = root / "cache" / "agy-brain"
            (cache_agy / "engine-state").mkdir(parents=True)
            prof_agy = root / "sandbox" / "agy-brain.sb"
            RC.write_checkpoint(run_agy, repo_root=root, progress="p1", leased_files=["work/a.md"], next_step="p2")
            res_agy = RC.execute_single_pane_respawn(
                repo_root=root,
                run_id="r2",
                brain="agy-brain",
                run_dir=run_agy,
                host_cache=cache_agy,
                profile_path=prof_agy,
                new_write_set=["work/a.md"],
                expected_leased_files=["work/a.md"],
                stop_fn=lambda _: None,
                is_alive_fn=lambda _: False,
                spawn_fn=lambda b, p, cp: "ok",
                home_dir=home,
                engine="agy",
                sbpl_floor="1",
            )
            self.assertEqual(res_agy["status"], "respawned")
            agy_text = prof_agy.read_text(encoding="utf-8")
            self.assertIn(f'(allow file-read* (subpath "{home}/Library/Keychains"))', agy_text)
            self.assertIn('(allow mach-lookup (global-name "com.apple.SecurityServer")', agy_text)
            self.assertIn(f'(allow file-write* (subpath "{home}/.gemini/antigravity-cli"))', agy_text)

            # 2. floor + git_write forwards git_dirs (or discovers .git) and emits Keychain + gh literal reads
            run_git = root / ".agents" / "sessions" / "runs" / "r2" / "git-brain"
            cache_git = root / "cache" / "git-brain"
            (cache_git / "engine-state").mkdir(parents=True)
            prof_git = root / "sandbox" / "git-brain.sb"
            RC.write_checkpoint(run_git, repo_root=root, progress="p1", leased_files=[], next_step="p2")
            res_git = RC.execute_single_pane_respawn(
                repo_root=root,
                run_id="r2",
                brain="git-brain",
                run_dir=run_git,
                host_cache=cache_git,
                profile_path=prof_git,
                new_write_set=[],
                git_write=True,
                git_dirs=[git_dir],
                stop_fn=lambda _: None,
                is_alive_fn=lambda _: False,
                spawn_fn=lambda b, p, cp: "ok",
                home_dir=home,
                engine="omp",
                sbpl_floor="1",
            )
            self.assertEqual(res_git["status"], "respawned")
            git_text = prof_git.read_text(encoding="utf-8")
            self.assertIn(f'(allow file-read* (subpath "{home}/Library/Keychains"))', git_text)
            self.assertIn(f'(allow file-read* (literal "{home}/.config/gh/hosts.yml"))', git_text)
            self.assertIn(f'(allow file-write* (subpath "{git_dir}/objects"))', git_text)
            self.assertNotIn(".gemini/antigravity-cli", git_text)

    def test_strict_boolean_normalization_rejects_invalid_and_false_strings_do_not_enable_keychain(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            home = root / "home"
            home.mkdir()
            prof = root / "sandbox" / "b.sb"
            for false_val in ("0", "false", "False", False, 0):
                RC.regenerate_sbpl_profile(
                    profile_path=prof,
                    cwd=root,
                    run_dir=root / "run",
                    host_cache=root / "cache",
                    write_set=[],
                    git_write=false_val,  # type: ignore[arg-type]
                    home_dir=home,
                    engine="omp",
                )
                text = prof.read_text(encoding="utf-8")
                self.assertNotIn(f'(allow file-read* (subpath "{home}/Library/Keychains"))', text)
                self.assertNotIn(".config/gh/hosts.yml", text)

            for bad_val in ("maybe", "2", "truthy", ["yes"]):
                with self.assertRaises(RC.RespawnError):
                    RC.regenerate_sbpl_profile(
                        profile_path=prof,
                        cwd=root,
                        run_dir=root / "run",
                        host_cache=root / "cache",
                        write_set=[],
                        git_write=bad_val,  # type: ignore[arg-type]
                        home_dir=home,
                        engine="omp",
                    )


if __name__ == "__main__":
    unittest.main()
