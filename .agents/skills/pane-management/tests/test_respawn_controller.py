import importlib.util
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
    def test_clean_single_pane_respawn_verifies_hashes_preserves_creds_and_regenerates_sbpl(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            leased = root / "work" / "research" / "intake.md"
            leased.parent.mkdir(parents=True)
            leased.write_text("draft v1\n", encoding="utf-8")

            run_dir = root / ".agents" / "sessions" / "runs" / "r1" / "writer"
            host_cache = root / "cache" / "writer"
            cred_file = host_cache / "engine-state" / "pi" / "auth.json"
            cred_file.parent.mkdir(parents=True)
            cred_file.write_text('{"token":"keep"}\n', encoding="utf-8")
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
                alive[b] = False

            def is_alive_fn(b: str) -> bool:
                return alive[b]

            def spawn_fn(b: str, prof: pathlib.Path, cp: pathlib.Path) -> str:
                spawned.append((b, prof, cp))
                return "spawned-ok"

            res = RC.execute_single_pane_respawn(
                repo_root=root,
                run_id="r1",
                brain="writer",
                role="worker",
                run_dir=run_dir,
                host_cache=host_cache,
                profile_path=profile_path,
                new_write_set=["work/research/intake.md", "work/research/summary.md"],
                stop_fn=stop_fn,
                is_alive_fn=is_alive_fn,
                spawn_fn=spawn_fn,
                home_dir=root / "home",
            )
            self.assertEqual(res["status"], "respawned")
            self.assertFalse(res["timed_out"])
            self.assertEqual(res["credentials_preserved"], 1)
            self.assertEqual(cred_file.read_text(encoding="utf-8"), '{"token":"keep"}\n')
            self.assertEqual(len(spawned), 1)
            prof_text = profile_path.read_text(encoding="utf-8")
            self.assertIn(str((root / "work/research/summary.md").resolve()), prof_text)
            self.assertFalse((run_dir / "READY").exists())

    def test_refuses_respawn_if_process_still_alive_or_hash_mismatches(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            leased = root / "work" / "a.md"
            leased.parent.mkdir(parents=True)
            leased.write_text("original\n", encoding="utf-8")
            run_dir = root / ".agents" / "sessions" / "runs" / "r1" / "writer"
            host_cache = root / "cache" / "writer"
            host_cache.mkdir(parents=True)
            profile_path = root / "sandbox" / "writer.sb"

            RC.write_checkpoint(
                run_dir,
                repo_root=root,
                progress="step 1",
                leased_files=["work/a.md"],
                next_step="step 2",
                mark_ready=True,
            )

            # Still alive -> refused
            with self.assertRaises(RC.RespawnError):
                RC.execute_single_pane_respawn(
                    repo_root=root,
                    run_id="r1",
                    brain="writer",
                    role="worker",
                    run_dir=run_dir,
                    host_cache=host_cache,
                    profile_path=profile_path,
                    new_write_set=["work/a.md"],
                    stop_fn=lambda _: None,
                    is_alive_fn=lambda _: True,
                    spawn_fn=lambda *_: "bad",
                    home_dir=root / "home",
                )

            # Tamper leased file after checkpoint -> hash mismatch refused
            leased.write_text("tampered\n", encoding="utf-8")
            with self.assertRaises(RC.RespawnError):
                RC.execute_single_pane_respawn(
                    repo_root=root,
                    run_id="r1",
                    brain="writer",
                    role="worker",
                    run_dir=run_dir,
                    host_cache=host_cache,
                    profile_path=profile_path,
                    new_write_set=["work/a.md"],
                    stop_fn=lambda _: None,
                    is_alive_fn=lambda _: False,
                    spawn_fn=lambda *_: "bad",
                    home_dir=root / "home",
                )


if __name__ == "__main__":
    unittest.main()
