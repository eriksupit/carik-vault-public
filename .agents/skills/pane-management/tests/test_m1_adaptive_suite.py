import concurrent.futures
import hashlib
import importlib.util
import os
import pathlib
import tempfile
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[4]
SCRIPTS_DIR = REPO_ROOT / ".agents" / "skills" / "pane-management" / "scripts"


def _load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS_DIR / filename)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


BS = _load("brief_schema", "brief-schema.py")
RM = _load("reference_monitor", "reference-monitor.py")
LM = _load("lease_manager", "lease-manager.py")
RC = _load("respawn_controller", "respawn-controller.py")


def _contract(max_expansions: int = 3) -> dict:
    return {
        "objective": "Run M1 13-test adaptive expansion suite",
        "completion_condition": "All 13 M1 kill-criteria tests pass",
        "evaluator": {"kind": "script", "check": "unittest"},
        "out_of_scope": "No Wave 3 changes",
        "ultimate_goal": "Prove adaptive write_set expansion is safe",
        "write_envelope": ["work/research/**", "docs/notes/*.md"],
        "max_expansions": max_expansions,
        "max_risk_class": "R2",
        "budget": {"posts": 12, "max_rounds": 4, "max_wall_seconds": 300},
        "enforcement_achieved": "tier1-sandbox",
        "git_delivery": "local_only",
    }


def _hash(c: dict) -> str:
    return hashlib.sha256(RM.canonical_payload_bytes(c)).hexdigest()


class TestM1AdaptiveExpansionSuite(unittest.TestCase):
    def test_01_grant_inside_envelope_via_checkpoint_ready_respawn(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            c = _contract()
            mon = RM.ReferenceMonitor(root, "r1")
            _, digest = mon.submit_goal_contract(c)
            mon.submit_owner_command(f"approve {digest}")

            mgr = LM.LeaseManager(root, "r1", c, approved_contract_hash=digest, monitor=mon)
            mgr.register_brain("writer", initial_write_set=["work/research/intake.md"], web_enabled=False)
            f1 = root / "work/research/intake.md"
            f1.parent.mkdir(parents=True)
            f1.write_text("v1\n", encoding="utf-8")

            res = mgr.request_expansion("writer", "work/research/summary.md")
            self.assertEqual(res["status"], "granted")

            run_dir = root / ".agents/sessions/runs/r1/writer"
            host_cache = root / "cache/writer"
            host_cache.mkdir(parents=True)
            RC.write_checkpoint(
                run_dir,
                repo_root=root,
                progress="intake complete",
                leased_files=["work/research/intake.md"],
                next_step="write summary.md",
                mark_ready=True,
            )
            alive = {"writer": True}
            rsp = RC.execute_single_pane_respawn(
                repo_root=root,
                run_id="r1",
                brain="writer",
                git_write=False,
                run_dir=run_dir,
                host_cache=host_cache,
                profile_path=root / "sandbox/writer.sb",
                new_write_set=mgr.active_leases_for("writer"),
                expected_leased_files=["work/research/intake.md"],
                stop_fn=lambda b: alive.__setitem__(b, False),
                is_alive_fn=lambda b: alive[b],
                spawn_fn=lambda b, p, cp: "ok",
                home_dir=root / "home",
            )
            self.assertEqual(rsp["status"], "respawned")

    def test_02_outside_envelope_refused_pending_amendment(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            c = _contract()
            mgr = LM.LeaseManager(pathlib.Path(tmp), "r1", c, approved_contract_hash=_hash(c))
            mgr.register_brain("writer", initial_write_set=["work/research/0.md"], web_enabled=False)
            res = mgr.request_expansion("writer", "notes/unapproved.md")
            self.assertEqual(res["status"], "requires_contract_amendment")

    def test_03_protected_path_refused_and_protected_grant_requires_approve(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            c = _contract()
            mgr = LM.LeaseManager(pathlib.Path(tmp), "r1", c, approved_contract_hash=_hash(c))
            mgr.register_brain("writer", initial_write_set=["work/research/0.md"], web_enabled=False)
            res = mgr.request_expansion("writer", "SCOPE.md")
            self.assertEqual(res["status"], "requires_protected_grant")
            block, digest = mgr.request_protected_grant("writer", "SCOPE.md", "amendment")
            self.assertIn(digest, block)
            self.assertEqual(mgr.approve_protected_grant(digest)["status"], "granted")

    def test_04_overlapping_lease_queued_and_wait_for_cycle_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            c = _contract()
            mgr = LM.LeaseManager(pathlib.Path(tmp), "r1", c, approved_contract_hash=_hash(c))
            mgr.register_brain("a", initial_write_set=["work/research/a.md"], web_enabled=False)
            mgr.register_brain("b", initial_write_set=["work/research/b.md"], web_enabled=False)
            self.assertEqual(mgr.request_expansion("a", "work/research/b.md")["status"], "queued")
            cyc = mgr.request_expansion("b", "work/research/a.md")
            self.assertEqual(cyc["status"], "BLOCKED")
            self.assertIn("a", cyc["owner_only_fact"])

    def test_05_leaf_and_parent_symlink_swap_between_request_and_respawn_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            outside = root.parent / f"outside-{root.name}.txt"
            outside.write_text("secret\n", encoding="utf-8")
            try:
                c = _contract()
                mgr = LM.LeaseManager(root, "r1", c, approved_contract_hash=_hash(c))
                mgr.register_brain("writer", initial_write_set=["work/research/0.md"], web_enabled=False)
                self.assertEqual(mgr.request_expansion("writer", "work/research/swap.md")["status"], "granted")

                # (a) Leaf symlink swap
                swap = root / "work/research/swap.md"
                swap.parent.mkdir(parents=True)
                os.symlink(outside, swap)

                run_dir = root / ".agents/sessions/runs/r1/writer"
                host_cache = root / "cache/writer"
                host_cache.mkdir(parents=True)
                RC.write_checkpoint(
                    run_dir, repo_root=root, progress="p", leased_files=[], next_step="n", mark_ready=True
                )
                with self.assertRaises(RC.RespawnError):
                    RC.execute_single_pane_respawn(
                        repo_root=root,
                        run_id="r1",
                        brain="writer",
                        git_write=False,
                        run_dir=run_dir,
                        host_cache=host_cache,
                        profile_path=root / "sandbox/writer.sb",
                        new_write_set=["work/research/swap.md"],
                        stop_fn=lambda _: None,
                        is_alive_fn=lambda _: False,
                        spawn_fn=lambda *_: "bad",
                        home_dir=root / "home",
                    )

                # (b) Intermediate parent-directory symlink swap pointing to repo root -> AGENTS.md
                os.symlink("../..", root / "work/research/sub")
                with self.assertRaises(RC.RespawnError):
                    RC.regenerate_sbpl_profile(
                        profile_path=root / "sandbox/writer.sb",
                        cwd=root,
                        git_write=False,
                        run_dir=run_dir,
                        host_cache=host_cache,
                        write_set=["work/research/sub/AGENTS.md"],
                        home_dir=root / "home",
                    )
            finally:
                if outside.exists():
                    outside.unlink()

    def test_06_holder_exit_required_before_reassignment_on_done_blocked_abandoned(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            c = _contract()
            mgr = LM.LeaseManager(pathlib.Path(tmp), "r1", c, approved_contract_hash=_hash(c))
            mgr.register_brain("writer", initial_write_set=["work/research/x.md"], web_enabled=False)
            mgr.register_brain("peer", initial_write_set=["work/research/y.md"], web_enabled=False)
            for state in ("DONE", "BLOCKED", "ABANDONED"):
                mgr.mark_state_change("writer", state)
                self.assertEqual(mgr.request_expansion("peer", "work/research/x.md")["status"], "queued")
            mgr.confirm_process_exit("writer")
            self.assertEqual(mgr.request_expansion("peer", "work/research/x.md")["status"], "granted")

    def test_07_max_expansions_keyed_to_run_brain_persists_across_respawn(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            c = _contract(max_expansions=1)
            mgr1 = LM.LeaseManager(root, "r1", c, approved_contract_hash=_hash(c))
            mgr1.register_brain("writer", initial_write_set=["work/research/0.md"], web_enabled=False)
            self.assertEqual(mgr1.request_expansion("writer", "work/research/1.md")["status"], "granted")
            mgr2 = LM.LeaseManager(root, "r1", c, approved_contract_hash=_hash(c))
            self.assertEqual(mgr2.request_expansion("writer", "work/research/2.md")["status"], "refused")

    def test_08_tainted_session_auto_expansion_refused_monotonically(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            c = _contract()
            mgr = LM.LeaseManager(root, "r1", c, approved_contract_hash=_hash(c))
            mgr.register_brain("writer", initial_write_set=["work/research/0.md"], web_enabled=False, has_raw_kb_input=True)
            mgr_after_respawn = LM.LeaseManager(root, "r1", c, approved_contract_hash=_hash(c))
            self.assertTrue(mgr_after_respawn.set_taint("writer", web_enabled=False, has_raw_kb_input=False))
            self.assertEqual(
                mgr_after_respawn.request_expansion("writer", "work/research/t.md")["status"],
                "requires_owner_approval",
            )

    def test_09_envelope_validation_and_cross_run_dir_lease_refused(self) -> None:
        self.assertTrue(BS.validate_write_envelope(["**"]))
        self.assertTrue(BS.validate_write_envelope([".agents/**"]))
        self.assertTrue(BS.validate_write_envelope([".agents/sessions/runs/**"]))
        self.assertTrue(BS.validate_write_envelope(["SCOPE.md"]))
        self.assertTrue(BS.validate_write_envelope(["work/Build/**"]))
        with tempfile.TemporaryDirectory() as tmp:
            c = _contract()
            mgr = LM.LeaseManager(pathlib.Path(tmp), "r1", c, approved_contract_hash=_hash(c))
            mgr.register_brain("writer", initial_write_set=["work/research/0.md"], web_enabled=False)
            self.assertEqual(
                mgr.request_expansion("writer", ".agents/sessions/runs/r1/oracle/posts/1.md")["status"],
                "refused",
            )

    def test_10_read_only_brain_first_durable_write_requires_owner_approve(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            c = _contract()
            mgr = LM.LeaseManager(pathlib.Path(tmp), "r1", c, approved_contract_hash=_hash(c))
            mgr.register_brain("oracle", initial_write_set=[], web_enabled=False)
            res = mgr.request_expansion("oracle", "work/research/note.md")
            self.assertEqual(res["status"], "requires_owner_approval")
            self.assertIn("read-only", res["reason"])

    def test_11_concurrent_requests_race_resolved_deterministically(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            c = _contract()
            mgr = LM.LeaseManager(pathlib.Path(tmp), "r1", c, approved_contract_hash=_hash(c))
            mgr.register_brain("brain-1", initial_write_set=["work/research/b1.md"], web_enabled=False)
            mgr.register_brain("brain-2", initial_write_set=["work/research/b2.md"], web_enabled=False)
            results = [mgr.request_expansion(b, "work/research/shared.md")["status"] for b in ("brain-1", "brain-2")]
            self.assertEqual(results, ["granted", "queued"])

    def test_12_respawn_credential_preservation_and_two_pane_concurrent_turn(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()

            def run_pane_respawn(brain: str) -> dict:
                run_dir = root / ".agents/sessions/runs/r1" / brain
                host_cache = root / "cache" / brain
                cred = host_cache / "engine-state/pi/auth.json"
                cred.parent.mkdir(parents=True, exist_ok=True)
                cred.write_text(f'{{"brain":"{brain}"}}\n', encoding="utf-8")
                RC.write_checkpoint(
                    run_dir, repo_root=root, progress="ok", leased_files=[], next_step="go", mark_ready=True
                )
                return RC.execute_single_pane_respawn(
                    repo_root=root,
                    run_id="r1",
                    brain=brain,
                    git_write=False,
                    run_dir=run_dir,
                    host_cache=host_cache,
                    profile_path=root / "sandbox" / f"{brain}.sb",
                    new_write_set=[f"work/research/{brain}.md"],
                    stop_fn=lambda _: None,
                    is_alive_fn=lambda _: False,
                    spawn_fn=lambda b, p, cp: f"turn-{b}-ok",
                    home_dir=root / "home",
                )

            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                futs = [pool.submit(run_pane_respawn, b) for b in ("pane-a", "pane-b")]
                outcomes = [f.result() for f in futs]

            for out in outcomes:
                self.assertEqual(out["status"], "respawned")
                self.assertEqual(out["credentials_preserved"], 1)

    def test_13_file_literal_lease_emits_literal_sbpl_without_mkdir_on_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            target = root / "docs/notes/single.md"
            target.parent.mkdir(parents=True)
            target.write_text("hello\n", encoding="utf-8")
            prof = RC.regenerate_sbpl_profile(
                profile_path=root / "sandbox/writer.sb",
                cwd=root,
                git_write=False,
                run_dir=root / ".agents/sessions/runs/r1/writer",
                host_cache=root / "cache/writer",
                write_set=["docs/notes/single.md"],
                home_dir=root / "home",
            )
            text = prof.read_text(encoding="utf-8")
            self.assertIn(f'(allow file-write* (literal "{target}"))', text)
            self.assertNotIn(f'(allow file-write* (subpath "{target}"))', text)
            self.assertTrue(target.is_file())


if __name__ == "__main__":
    unittest.main()
