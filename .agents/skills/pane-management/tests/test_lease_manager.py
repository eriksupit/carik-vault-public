import importlib.util
import pathlib
import tempfile
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[4]
SCRIPTS_DIR = REPO_ROOT / ".agents" / "skills" / "pane-management" / "scripts"
LEASE_PATH = SCRIPTS_DIR / "lease-manager.py"


def _load_lease_manager():
    spec = importlib.util.spec_from_file_location("lease_manager", LEASE_PATH)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


LM = _load_lease_manager()


def _contract(max_expansions: int = 2) -> dict:
    return {
        "objective": "Test leases",
        "completion_condition": "All pass",
        "evaluator": {"kind": "script", "check": "unittest"},
        "out_of_scope": "None",
        "ultimate_goal": "Safe adaptive write_set",
        "write_envelope": ["work/research/**", "docs/notes/**"],
        "max_expansions": max_expansions,
        "max_risk_class": "R2",
        "budget": {"max_rounds": 4, "max_wall_seconds": 300},
        "enforcement_achieved": "tier1-sandbox",
    }


class TestLeaseManager(unittest.TestCase):
    def test_process_exit_required_before_lease_release(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mgr = LM.LeaseManager(pathlib.Path(tmp), "r1", _contract(), approved_contract_hash="abc123")
            mgr.grant_initial_lease("writer", "work/research/intake.md")

            # Marking DONE or TTL_EXPIRED must NOT release the lease while writer is alive
            mgr.mark_state_change("writer", "DONE")
            res_busy = mgr.request_expansion("oracle", "work/research/intake.md")
            self.assertEqual(res_busy["status"], "queued")

            # After confirmed process exit, lease is released and oracle can acquire it
            released = mgr.confirm_process_exit("writer")
            self.assertEqual(released, ["work/research/intake.md"])
            res_ok = mgr.request_expansion("oracle", "work/research/intake.md")
            self.assertEqual(res_ok["status"], "granted")

    def test_wait_for_cycle_deadlock_refused_with_blocked_and_owner_only_fact(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mgr = LM.LeaseManager(pathlib.Path(tmp), "r1", _contract(), approved_contract_hash="abc123")
            mgr.grant_initial_lease("brain-a", "work/research/a.md")
            mgr.grant_initial_lease("brain-b", "work/research/b.md")

            r1 = mgr.request_expansion("brain-a", "work/research/b.md")
            self.assertEqual(r1["status"], "queued")

            # brain-b requesting a.md closes cycle brain-a -> brain-b -> brain-a
            r2 = mgr.request_expansion("brain-b", "work/research/a.md")
            self.assertEqual(r2["status"], "BLOCKED")
            self.assertIn("brain-a", r2["owner_only_fact"])

    def test_persistent_max_expansions_and_monotonic_taint_across_reload(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            mgr = LM.LeaseManager(root, "r1", _contract(max_expansions=1), approved_contract_hash="abc123")
            self.assertEqual(mgr.request_expansion("writer", "work/research/f1.md")["status"], "granted")

            # Simulate respawn reload from disk: counter persists (1/1 -> refused)
            mgr2 = LM.LeaseManager(root, "r1", _contract(max_expansions=1), approved_contract_hash="abc123")
            r_cap = mgr2.request_expansion("writer", "work/research/f2.md")
            self.assertEqual(r_cap["status"], "refused")
            self.assertIn("max_expansions", r_cap["reason"])

            # Monotonic taint_in: once True, stays True even if respawn passes web_enabled=False
            mgr2.set_taint("oracle", web_enabled=True)
            mgr3 = LM.LeaseManager(root, "r1", _contract(max_expansions=3), approved_contract_hash="abc123")
            self.assertTrue(mgr3.set_taint("oracle", web_enabled=False, has_raw_kb_input=False))
            r_taint = mgr3.request_expansion("oracle", "work/research/f3.md")
            self.assertEqual(r_taint["status"], "requires_owner_approval")

    def test_cross_run_dir_unconditionally_refused_and_protected_grant_works(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mgr = LM.LeaseManager(pathlib.Path(tmp), "r1", _contract(), approved_contract_hash="abc123")
            # Cross-run-dir refused on normal expansion AND on protected_grant
            r = mgr.request_expansion("writer", ".agents/sessions/runs/r1/oracle/posts/1.md")
            self.assertEqual(r["status"], "refused")
            with self.assertRaises(LM.LeaseError):
                mgr.request_protected_grant("writer", ".agents/sessions/runs/r1/oracle/posts/1.md", "forged")

            # Legitimate protected_grant for SCOPE.md requires owner sha256 approval and releases at exit
            r_prot = mgr.request_expansion("writer", "SCOPE.md")
            self.assertEqual(r_prot["status"], "requires_protected_grant")
            block, digest = mgr.request_protected_grant("writer", "SCOPE.md", "Wave 0 amendment")
            self.assertIn(digest, block)
            approved = mgr.approve_protected_grant(digest)
            self.assertEqual(approved["kind"], "protected_grant")
            self.assertIn("SCOPE.md", mgr.active_leases_for("writer"))
            mgr.confirm_process_exit("writer")
            self.assertEqual(mgr.active_leases_for("writer"), [])


if __name__ == "__main__":
    unittest.main()
