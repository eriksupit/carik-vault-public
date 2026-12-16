import hashlib
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/closure-gate.py"


class ClosureGateTest(unittest.TestCase):
    def setUp(self):
        self.assertTrue(SCRIPT.is_file(), "closure gate is not implemented")
        spec = importlib.util.spec_from_file_location("closure_gate", SCRIPT)
        self.api = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.api)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.repo = self.root / "repo"
        self.run = self.repo / ".agents/sessions/runs/run-1"
        for name in ("amy", "monitor"):
            (self.run / name).mkdir(parents=True)
        self.caches = self.root / "Caches"
        self.cache = self.caches / "carik-runs/run-1/amy"
        self.cache.mkdir(parents=True)
        (self.cache / "engine-state").write_text("remove me")
        self.sibling = self.cache.parent.with_name("other-run")
        self.sibling.mkdir()
        (self.sibling / "keep").touch()
        (self.repo / "proof.txt").touch()
        self.gate = self.new_gate()
        self.done = {"state": "DONE", "dod_paths": ["proof.txt"]}

    def new_gate(self, **config):
        return self.api.ClosureGate(self.repo, "run-1", max_rounds=2, cache_home=self.caches, **config)

    def countersign(self, verdict="PASS", *, brain="ben", author="amy", digest=None):
        hashes = {path: hashlib.sha256((self.repo / path).read_bytes()).hexdigest()
                  for path in self.done["dod_paths"]}
        payload = {"run_id": "run-1", "author": author, "submission": self.done, "dod_hashes": hashes}
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        path = self.run / brain / "countersign.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps({"verdict": verdict, "submission_sha256": digest or
                                   hashlib.sha256(raw).hexdigest()}))
        return path

    def close_done(self, **authority):
        inputs = {"write_set": [], "effects": [], "process_exited": True, **authority}
        return self.gate.close("amy", self.done, **inputs)

    def events(self):
        return [json.loads(line) for line in
                (self.run / "monitor/closure-ledger.jsonl").read_text().splitlines()]

    def terminal(self):
        return (self.run / "monitor/terminal.flag").read_text().strip()

    def test_run_state_directories_do_not_prevent_terminal_flag(self):
        for name in ("state", "state-legacy", ".hidden"):
            (self.run / name).mkdir()
        row = self.close_done()
        self.assertTrue((self.run / "monitor/terminal.flag").is_file())
        self.assertEqual(self.terminal(), "DONE")
        self.assertEqual(row["registered_brains"], ["amy"])

    def test_idle_pings_are_bounded_across_restarts_and_suppressed_when_inactive_or_held(self):
        self.assertIsNone(self.gate.idle_ping("amy", "file missing", active=False))
        self.assertIsNone(self.gate.idle_ping("amy", "file missing", held=True))
        ping = "PING_IDLE run=run-1 brain=amy unmet_done_when=file missing"
        self.assertEqual(self.gate.idle_ping("amy", "file missing"), ping)
        self.gate = self.new_gate()
        self.assertEqual(self.gate.idle_ping("amy", "file missing"), ping)
        self.assertIsNone(self.gate.idle_ping("amy", "file missing"))
        self.assertEqual([row["event"] for row in self.events()], ["ping", "ping"])

    def test_done_requires_relative_existing_evidence_inside_repo(self):
        outside = self.root / "outside.txt"
        outside.touch()
        (self.repo / "escape.txt").symlink_to(outside)
        (self.repo / "inside.txt").symlink_to("proof.txt")
        for paths in ([], ["missing"], [str(outside)], ["../outside.txt"], ["escape.txt"], ["inside.txt"], ["."]):
            with self.subTest(paths=paths), self.assertRaises(self.api.ClosureError):
                self.done["dod_paths"] = paths
                self.close_done()
        self.assertFalse((self.run / "monitor/terminal.flag").exists())
        self.done["dod_paths"] = ["proof.txt"]
        self.assertEqual(self.close_done()["risk_class"], "R0")
        self.assertEqual(self.terminal(), "DONE")

    def test_r1_done_does_not_require_countersign(self):
        self.assertEqual(self.close_done(write_set=["work/scratch/result.txt"])["risk_class"], "R1")

    def test_r2_ignores_declared_risk_and_requires_passing_non_author_countersign(self):
        self.done["risk_class"] = "R0"
        authority = {"write_set": ["work/result.txt"], "evaluator_brain": "ben"}
        with self.assertRaises(self.api.ClosureError):
            self.close_done(**authority)
        self.countersign(brain="amy")
        with self.assertRaises(self.api.ClosureError):
            self.close_done(**{**authority, "evaluator_brain": "amy"})
        self.countersign("FAIL")
        with self.assertRaises(self.api.ClosureError):
            self.close_done(**authority)
        self.countersign(digest="0" * 64)
        with self.assertRaises(self.api.ClosureError):
            self.close_done(**authority)
        self.countersign()
        self.assertEqual(self.close_done(**authority)["risk_class"], "R2")

    def test_r3_routes_undetermined_without_closing_then_accepts_pass(self):
        authority = {"effects": ["network"], "evaluator_brain": "ben", "judge_brain": "judge"}
        self.countersign("UNDETERMINED")
        event = self.close_done(**authority)
        self.assertEqual((event["event"], event["judge"], event["risk_class"]), ("judge", "judge", "R3"))
        self.assertEqual(event, self.events()[-1])
        self.assertTrue(self.cache.exists())
        self.assertFalse((self.run / "monitor/terminal.flag").exists())
        self.countersign()
        self.assertEqual(self.close_done(**authority)["risk_class"], "R3")

    def test_countersign_is_confined_to_evaluator_directory_and_safe_text(self):
        authority = {"effects": ["durable"], "evaluator_brain": "ben"}
        path = self.countersign()
        copy = self.run / "amy/copied.json"
        path.rename(copy)
        path.symlink_to(copy)
        with self.assertRaises(self.api.ClosureError):
            self.close_done(**authority)
        path.unlink()
        path.write_text(copy.read_text()[:-1] + ', "note": "\\u202e"}')
        with self.assertRaises(self.api.ClosureError):
            self.close_done(**authority)
        path.unlink()
        path.parent.rmdir()
        path.parent.symlink_to(self.run / "amy", target_is_directory=True)
        with self.assertRaises(self.api.ClosureError):
            self.close_done(**authority, countersign_path="copied.json")

    def test_blocked_requires_both_facts_wipes_cache_and_stops_pings(self):
        for fields in ({"blocker": "missing access"}, {"owner_only_fact": "approval"},
                       {"blocker": " ", "owner_only_fact": "approval"}):
            with self.assertRaises(self.api.ClosureError):
                self.gate.close("amy", {"state": "BLOCKED", **fields})
        event = self.gate.close("amy", {"state": "BLOCKED", "blocker": "missing access",
                                        "owner_only_fact": "approval"}, process_exited=True)
        self.assertEqual(event, self.events()[-1])
        self.assertEqual(self.terminal(), "BLOCKED")
        self.assertFalse(self.cache.exists())
        self.assertTrue((self.sibling / "keep").is_file())
        self.assertIsNone(self.new_gate().idle_ping("amy", "file missing"))

    def test_abandoned_requires_monitor_observation_not_submission_claim(self):
        claim = {"state": "ABANDONED", "timed_out": True}
        with self.assertRaises(self.api.ClosureError):
            self.gate.close("amy", claim)
        self.assertEqual(self.gate.close("amy", claim, pane_alive=False, process_exited=True)["reason"], "dead_pane")
        self.assertEqual(self.terminal(), "ABANDONED")

    def test_timeout_can_abandon_a_live_pane(self):
        event = self.gate.close("amy", {"state": "ABANDONED"}, timed_out=True, process_exited=True)
        self.assertEqual(event["reason"], "timeout")
        self.assertEqual(self.terminal(), "ABANDONED")

    def test_teardown_refusal_leaves_run_open(self):
        claim = {"state": "ABANDONED"}
        (self.cache / "unsafe").symlink_to(self.sibling)
        with self.assertRaises(self.api.ClosureError):
            self.gate.close("amy", claim, timed_out=True, process_exited=True)
        self.assertEqual(self.events()[-1]["event"], "refused")
        self.assertFalse((self.run / "monitor/terminal.flag").exists())
        self.assertTrue((self.sibling / "keep").is_file())
        (self.cache / "unsafe").unlink()
        self.assertEqual(self.gate.close("amy", claim, timed_out=True, process_exited=True)["event"], "terminal")

    def test_restart_restores_missing_terminal_flag_from_ledger(self):
        self.close_done()
        (self.run / "monitor/terminal.flag").unlink()
        self.assertIsNone(self.new_gate().idle_ping("amy", "file missing"))
        self.assertEqual(self.terminal(), "DONE")

    def test_closure_waits_for_exit_and_never_wipes_a_live_sibling(self):
        self.gate = self.new_gate(registered_brains=["amy", "ben"])
        (self.run / "ben").mkdir()
        live = self.cache.with_name("ben")
        live.mkdir()
        (live / "keep").touch()
        with self.assertRaisesRegex(self.api.ClosureError, "process exit"):
            self.close_done(process_exited=False)
        self.assertTrue(self.cache.exists())
        self.close_done()
        self.assertFalse(self.cache.exists())
        self.assertTrue((live / "keep").exists())
        self.assertFalse((self.run / "monitor/terminal.flag").exists())
        self.gate = self.new_gate()
        with self.assertRaisesRegex(self.api.ClosureError, "already terminal"):
            self.close_done()
        self.assertIsNone(self.gate.idle_ping("amy", "closed"))
        self.assertIn("brain=ben", self.gate.idle_ping("ben", "outstanding"))
        self.gate.close("ben", {"state": "ABANDONED"}, pane_alive=False, process_exited=True)
        self.assertFalse(live.exists())
        self.assertEqual(self.terminal(), "ABANDONED")
        self.assertEqual([row["author"] for row in self.events() if row["event"] == "terminal"], ["amy", "ben"])

    def test_omitted_roster_tracks_reader_and_writer_until_both_close(self):
        (self.run / "ben").mkdir()
        (self.run / ".hidden").mkdir()
        (self.run / "note").touch()
        (self.run / "symlink").symlink_to(self.run / "ben", target_is_directory=True)
        self.assertEqual(self.close_done()["risk_class"], "R0")
        self.assertFalse((self.run / "monitor/terminal.flag").exists())

        gate = self.new_gate(registered_brains=[])
        authority = dict(write_set=["work/result.txt"], effects=[], evaluator_brain="amy", process_exited=True)
        with self.assertRaisesRegex(self.api.ClosureError, "safe evaluator countersign"):
            gate.close("ben", self.done, **authority)
        self.assertFalse((self.run / "monitor/terminal.flag").exists())

        self.countersign(brain="amy", author="ben")
        row = gate.close("ben", self.done, **authority)
        self.assertEqual(row["registered_brains"], ["amy", "ben"])
        self.assertEqual(row["risk_class"], "R2")
        self.assertEqual(self.terminal(), "DONE")

    def test_explicit_directory_and_ledger_rosters_are_unioned(self):
        (self.run / "ben").mkdir()
        (self.run / "cam").mkdir()
        gate = self.new_gate(registered_brains=["amy"])
        self.assertIn("brain=cam", gate.idle_ping("cam", "pending"))
        (self.run / "cam").rmdir()
        first = gate.close("amy", self.done, write_set=[], effects=[], process_exited=True)
        self.assertEqual(first["registered_brains"], ["amy", "ben", "cam"])
        gate = self.new_gate(registered_brains=["ben"])
        gate.close("ben", self.done, write_set=[], effects=[], process_exited=True)
        self.assertFalse((self.run / "monitor/terminal.flag").exists())
        (self.run / "cam").mkdir()
        gate.close("cam", self.done, write_set=[], effects=[], process_exited=True)
        self.assertEqual(self.terminal(), "DONE")

    def test_empty_roster_without_visible_brain_directories_fails_closed(self):
        (self.run / "amy").rmdir()
        (self.run / ".hidden").mkdir()
        (self.run / "note").touch()
        (self.run / "symlink").symlink_to(self.run / ".hidden", target_is_directory=True)
        for config in ({}, {"registered_brains": []}):
            with self.subTest(config=config), self.assertRaisesRegex(self.api.ClosureError, "no registered brains"):
                self.new_gate(**config).idle_ping("amy", "pending")
        self.assertFalse((self.run / "monitor/terminal.flag").exists())

    def test_existing_terminal_flag_is_retracted_if_another_brain_is_open(self):
        self.close_done()
        self.assertEqual(self.terminal(), "DONE")
        (self.run / "ben").mkdir()
        gate = self.new_gate()
        self.assertIn("brain=ben", gate.idle_ping("ben", "pending"))
        self.assertFalse((self.run / "monitor/terminal.flag").exists())

    def test_lease_history_cannot_be_downgraded_by_empty_caller_write_set(self):
        history = self.run / "monitor/leases-ledger.jsonl"
        history.write_text("\n".join(
            json.dumps({"run_id": "run-1", "brain": "amy", **row}) for row in (
                {"event": "initial_lease_granted", "path": "work/result.txt"},
                {"event": "leases_released_after_exit", "released": ["work/result.txt"]},
            )) + "\n")
        with self.assertRaises(self.api.ClosureError):
            self.close_done(write_set=[])
        self.countersign()
        row = self.close_done(write_set=[], evaluator_brain="ben")
        self.assertEqual(row["risk_class"], "R2")

    def test_explicit_lease_history_and_caller_writes_are_unioned(self):
        history = self.root / "trusted-leases.jsonl"
        history.write_text(json.dumps({"run_id": "run-1", "brain": "amy",
                                       "event": "expansion_granted", "path": "work/result.txt"}) + "\n")
        self.gate = self.new_gate(lease_ledger=history)
        self.countersign()
        row = self.close_done(write_set=["work/scratch/result.txt"], evaluator_brain="ben")
        self.assertEqual(row["risk_class"], "R2")

    def test_countersigned_evidence_content_tamper_and_removal_refused(self):
        proof = self.repo / "proof.txt"
        original = b"same size A"
        proof.write_bytes(original)
        self.countersign()
        authority = {"effects": ["durable"], "evaluator_brain": "ben"}
        proof.write_bytes(b"same size B")
        with self.assertRaisesRegex(self.api.ClosureError, "does not match submission"):
            self.close_done(**authority)
        proof.unlink()
        with self.assertRaises(self.api.ClosureError):
            self.close_done(**authority)
        proof.write_bytes(original)
        self.assertEqual(self.close_done(**authority)["dod_hashes"], {"proof.txt": hashlib.sha256(original).hexdigest()})

    def test_hardlinked_evidence_and_countersign_are_refused(self):
        proof_alias = self.root / "proof-alias"
        os.link(self.repo / "proof.txt", proof_alias)
        with self.assertRaisesRegex(self.api.ClosureError, "single-link"):
            self.close_done()
        proof_alias.unlink()
        os.link(self.countersign(), self.root / "countersign-alias")
        with self.assertRaisesRegex(self.api.ClosureError, "safe evaluator countersign"):
            self.close_done(effects=["durable"], evaluator_brain="ben")

    def test_r3_requires_independent_judge_even_with_pass(self):
        self.countersign()
        for judge in (None, "amy", "ben", "monitor"):
            with self.subTest(judge=judge), self.assertRaises(self.api.ClosureError):
                self.close_done(effects=["network"], evaluator_brain="ben", judge_brain=judge)
        self.assertEqual(self.close_done(effects=["network"], evaluator_brain="ben", judge_brain="judge")["risk_class"], "R3")

    def test_lease_manager_supplies_roster_and_live_lease_paths(self):
        script = SCRIPT.with_name("lease-manager.py")
        spec = importlib.util.spec_from_file_location("lease_manager", script)
        api = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(api)
        manager = api.LeaseManager(self.repo, "run-1", {"write_envelope": ["work/**"]})
        manager.register_brain("amy")
        manager.register_brain("ben")
        manager.leases["work/leased.txt"] = {"brain": "amy"}
        self.gate = self.new_gate(lease_manager=manager)
        with self.assertRaises(self.api.ClosureError):
            self.close_done(write_set=[])
        self.countersign()
        self.assertEqual(self.close_done(write_set=[], evaluator_brain="ben")["risk_class"], "R2")
        self.assertFalse((self.run / "monitor/terminal.flag").exists())

    def test_wipe_refuses_traversal_and_symlinks_without_touching_sibling(self):
        for bad in ("../other-run", "..", str(self.sibling)):
            with self.assertRaises(self.api.ClosureError):
                self.api.wipe_run_host_cache(self.caches, bad, "amy")
        with self.assertRaises(self.api.ClosureError):
            self.api.wipe_run_host_cache(self.caches, "run-1", "../other-run")
        (self.cache / "linked-dir").symlink_to(self.sibling, target_is_directory=True)
        with self.assertRaises(self.api.ClosureError):
            self.api.wipe_run_host_cache(self.caches, "run-1", "amy")
        (self.cache / "linked-dir").unlink()
        alias = self.caches / "carik-runs/alias"
        alias.symlink_to(self.sibling, target_is_directory=True)
        with self.assertRaises(self.api.ClosureError):
            self.api.wipe_run_host_cache(self.caches, "alias", "amy")
        linked_caches = self.root / "linked-caches"
        linked_caches.symlink_to(self.caches, target_is_directory=True)
        with self.assertRaises(self.api.ClosureError):
            self.api.wipe_run_host_cache(linked_caches, "run-1", "amy")
        self.api.wipe_run_host_cache(self.caches, "run-1", "amy")
        self.api.wipe_run_host_cache(self.caches, "run-1", "amy")
        self.assertFalse(self.cache.exists())
        self.assertTrue((self.sibling / "keep").is_file())
