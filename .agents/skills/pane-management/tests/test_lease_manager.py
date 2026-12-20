import hashlib
import importlib.util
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


LM = _load("lease_manager", "lease-manager.py")
RM = _load("reference_monitor", "reference-monitor.py")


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
        "budget": {"posts": 12, "max_rounds": 4, "max_wall_seconds": 300},
        "enforcement_achieved": "tier1-sandbox",
        "git_delivery": "local_only",
    }


def _hash(contract: dict) -> str:
    return hashlib.sha256(RM.canonical_payload_bytes(contract)).hexdigest()


class TestLeaseManager(unittest.TestCase):
    def test_contract_hash_verified_and_unknown_brain_or_default_taint_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            c = _contract()
            with self.assertRaises(LM.LeaseError):
                LM.LeaseManager(pathlib.Path(tmp), "r1", c, approved_contract_hash="badhash")

            mgr = LM.LeaseManager(pathlib.Path(tmp), "r1", c, approved_contract_hash=_hash(c))
            # Unregistered ghost brain refused (fail-closed)
            self.assertEqual(mgr.request_expansion("ghost", "work/research/g.md")["status"], "refused")

            # Brain registered with default web_enabled=True -> taint_in=True -> barred from auto-expansion
            mgr.register_brain("tainted-writer", initial_write_set=["work/research/init.md"])
            self.assertEqual(
                mgr.request_expansion("tainted-writer", "work/research/next.md")["status"],
                "requires_owner_approval",
            )

    def test_process_exit_required_before_lease_release(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            c = _contract()
            mgr = LM.LeaseManager(pathlib.Path(tmp), "r1", c, approved_contract_hash=_hash(c))
            mgr.register_brain("writer", initial_write_set=["work/research/intake.md"], web_enabled=False)
            mgr.register_brain("peer", initial_write_set=["work/research/other.md"], web_enabled=False)

            mgr.mark_state_change("writer", "DONE")
            res_busy = mgr.request_expansion("peer", "work/research/intake.md")
            self.assertEqual(res_busy["status"], "queued")

            released = mgr.confirm_process_exit("writer")
            self.assertEqual(released, ["work/research/intake.md"])
            res_ok = mgr.request_expansion("peer", "work/research/intake.md")
            self.assertEqual(res_ok["status"], "granted")

    def test_wait_for_cycle_deadlock_refused_with_blocked_and_owner_only_fact(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            c = _contract()
            mgr = LM.LeaseManager(pathlib.Path(tmp), "r1", c, approved_contract_hash=_hash(c))
            mgr.register_brain("brain-a", initial_write_set=["work/research/a.md"], web_enabled=False)
            mgr.register_brain("brain-b", initial_write_set=["work/research/b.md"], web_enabled=False)

            r1 = mgr.request_expansion("brain-a", "work/research/b.md")
            self.assertEqual(r1["status"], "queued")

            r2 = mgr.request_expansion("brain-b", "work/research/a.md")
            self.assertEqual(r2["status"], "BLOCKED")
            self.assertIn("brain-a", r2["owner_only_fact"])

    def test_persistent_max_expansions_and_monotonic_taint_across_reload(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            c1 = _contract(max_expansions=1)
            mgr = LM.LeaseManager(root, "r1", c1, approved_contract_hash=_hash(c1))
            mgr.register_brain("writer", initial_write_set=["work/research/0.md"], web_enabled=False)
            self.assertEqual(mgr.request_expansion("writer", "work/research/f1.md")["status"], "granted")

            mgr2 = LM.LeaseManager(root, "r1", c1, approved_contract_hash=_hash(c1))
            r_cap = mgr2.request_expansion("writer", "work/research/f2.md")
            self.assertEqual(r_cap["status"], "refused")
            self.assertIn("max_expansions", r_cap["reason"])

            mgr2.register_brain("oracle", initial_write_set=["work/research/o0.md"], web_enabled=True)
            c3 = _contract(max_expansions=3)
            mgr3 = LM.LeaseManager(root, "r1", c3, approved_contract_hash=_hash(c3))
            self.assertTrue(mgr3.set_taint("oracle", web_enabled=False, has_raw_kb_input=False))
            r_taint = mgr3.request_expansion("oracle", "work/research/f3.md")
            self.assertEqual(r_taint["status"], "requires_owner_approval")

    def test_cross_run_dir_unconditionally_refused_and_unified_monitor_protected_grant(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            c = _contract()
            mon = RM.ReferenceMonitor(root, "r1")
            _, digest = mon.submit_goal_contract(c)
            mon.submit_owner_command(f"approve {digest}")

            mgr = LM.LeaseManager(root, "r1", c, approved_contract_hash=digest, monitor=mon)
            mgr.register_brain("writer", initial_write_set=["work/research/0.md"], web_enabled=False)

            r = mgr.request_expansion("writer", ".agents/sessions/runs/r1/oracle/posts/1.md")
            self.assertEqual(r["status"], "refused")
            with self.assertRaises(LM.LeaseError):
                mgr.request_protected_grant("writer", ".agents/sessions/runs/r1/oracle/posts/1.md", "forged")

            r_prot = mgr.request_expansion("writer", "SCOPE.md")
            self.assertEqual(r_prot["status"], "requires_protected_grant")
            block, pg_digest = mgr.request_protected_grant("writer", "SCOPE.md", "Wave 0 amendment")
            self.assertIn(pg_digest, block)
            # Unified approval registry: monitor itself accepts 'approve <pg_digest>'
            mon_res = mon.submit_owner_command(f"approve {pg_digest}")
            self.assertEqual(mon_res["kind"], "protected_grant")
            approved = mgr.approve_protected_grant(pg_digest)
            self.assertEqual(approved["kind"], "protected_grant")
            self.assertIn("SCOPE.md", mgr.active_leases_for("writer"))
            mgr.confirm_process_exit("writer")
            self.assertEqual(mgr.active_leases_for("writer"), [])


if __name__ == "__main__":
    unittest.main()
