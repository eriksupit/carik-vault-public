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


if __name__ == "__main__":
    unittest.main()
