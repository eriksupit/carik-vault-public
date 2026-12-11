import importlib.util
import json
import os
import pathlib
import tempfile
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[4]
SCRIPTS_DIR = REPO_ROOT / ".agents" / "skills" / "pane-management" / "scripts"
MONITOR_PATH = SCRIPTS_DIR / "reference-monitor.py"
RUN_START_PATH = SCRIPTS_DIR / "run-start.sh"


def _load_monitor():
    spec = importlib.util.spec_from_file_location("reference_monitor", MONITOR_PATH)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


RM = _load_monitor()


def _valid_contract() -> dict:
    return {
        "objective": "Verify monitor core",
        "completion_condition": "All monitor core tests pass",
        "evaluator": {"kind": "script", "check": "unittest"},
        "out_of_scope": "No Wave 3",
        "ultimate_goal": "Enforce owner approvals",
        "write_envelope": ["work/research/**"],
        "max_expansions": 2,
        "max_risk_class": "R2",
        "budget": {"max_rounds": 3, "max_wall_seconds": 300},
        "enforcement_achieved": "tier1-sandbox",
    }


class TestMonitorCore(unittest.TestCase):
    def test_mediated_actions_blocked_until_goal_contract_approved(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mon = RM.ReferenceMonitor(pathlib.Path(tmp), "run-1")
            with self.assertRaises(RM.MonitorError):
                mon.require_goal_contract("spawn")
            with self.assertRaises(RM.MonitorError):
                mon.require_goal_contract("write_grant")

            # Circular exemptions allowed before approval
            self.assertEqual(mon.require_goal_contract("goal_contract_render"), "exempt")
            self.assertEqual(mon.require_goal_contract("owner_override"), "exempt")

            block, digest = mon.submit_goal_contract(_valid_contract())
            self.assertIn(f"sha256={digest}", block)
            self.assertIn(f"approve {digest}", block)

            # Wrong hash refused
            with self.assertRaises(RM.MonitorError):
                mon.submit_owner_command("approve deadbeef")

            res = mon.submit_owner_command(f"approve {digest}")
            self.assertEqual(res["status"], "approved")
            self.assertEqual(mon.require_goal_contract("spawn"), digest)

            # Persistence across monitor restart
            mon2 = RM.ReferenceMonitor(pathlib.Path(tmp), "run-1")
            self.assertEqual(mon2.approved_contract_hash, digest)

    def test_break_glass_override_requires_reason_and_logs_to_ledger(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mon = RM.ReferenceMonitor(pathlib.Path(tmp), "run-2")
            with self.assertRaises(RM.MonitorError):
                mon.submit_owner_command("override   ")
            res = mon.submit_owner_command("override emergency hotfix authorized by owner")
            self.assertEqual(res["status"], "overridden")
            ledger = mon.ledger_path.read_text(encoding="utf-8")
            self.assertIn("owner_override", ledger)
            self.assertIn("emergency hotfix", ledger)

    def test_fail_closed_refusal_of_control_bytes_bidi_and_invalid_utf8(self) -> None:
        for bad in (
            b"\xff\xfe",
            "hello\x1b[31mred",
            "spoof\rreal",
            "back\x08space",
            "c1\u0085newline",
            "bidi\u202ereversed",
            "isolate\u2066hidden",
        ):
            with self.assertRaises(RM.MonitorError, msg=f"should refuse {bad!r}"):
                RM.validate_safe_display_text(bad)

        # Valid UTF-8 with em-dash, newline, and tab passes
        self.assertEqual(RM.validate_safe_display_text("ok — fine\n\tindented"), "ok — fine\n\tindented")

    def test_untrusted_request_ingress_derives_brain_from_dir_and_refuses_symlinks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            mon = RM.ReferenceMonitor(root, "run-3")
            req_dir = root / ".agents" / "sessions" / "runs" / "run-3" / "writer" / "requests"
            req_dir.mkdir(parents=True)

            # Forged "brain": "oracle" inside JSON must be overridden by directory name "writer"
            req_file = req_dir / "01.json"
            req_file.write_text(json.dumps({"brain": "oracle", "op": "expand", "path": "work/research/a.md"}), encoding="utf-8")
            reqs = mon.ingest_brain_requests("writer")
            self.assertEqual(len(reqs), 1)
            self.assertEqual(reqs[0]["_requester_brain"], "writer")

            # Symlinked request refused via O_NOFOLLOW
            real_target = root / "outside.json"
            real_target.write_text(json.dumps({"op": "expand"}), encoding="utf-8")
            os.symlink(real_target, req_dir / "02.json")
            with self.assertRaises(RM.MonitorError):
                mon.ingest_brain_requests("writer")

    def test_run_start_launcher_exists_and_refuses_nested_sandbox(self) -> None:
        text = RUN_START_PATH.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("#!/bin/bash\n"))
        self.assertIn("sandbox-exec -p '(version 1)(allow default)' /usr/bin/true", text)
        self.assertIn("reference-monitor.py", text)


if __name__ == "__main__":
    unittest.main()
