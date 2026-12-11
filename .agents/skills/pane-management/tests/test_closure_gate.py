import hashlib
import importlib.util
import json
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
        temp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.repo = self.root / "repo"
        self.run = self.repo / ".agents/sessions/runs/run-1"
        for name in ("amy", "ben", "judge", "monitor"):
            (self.run / name).mkdir(parents=True)
        self.caches = self.root / "Caches"
        self.cache = self.caches / "carik-runs/run-1"
        self.cache.mkdir(parents=True)
        (self.cache / "engine-state").write_text("remove me")
        self.sibling = self.cache.with_name("other-run")
        self.sibling.mkdir()
        (self.sibling / "keep").touch()
        (self.repo / "proof.txt").touch()
        self.gate = self.new_gate()
        self.done = {"state": "DONE", "dod_paths": ["proof.txt"]}

    def new_gate(self):
        return self.api.ClosureGate(self.repo, "run-1", max_rounds=2, cache_home=self.caches)

    def countersign(self, verdict="PASS", *, brain="ben", digest=None):
        payload = {"run_id": "run-1", "author": "amy", "submission": self.done}
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        path = self.run / brain / "countersign.json"
        path.write_text(json.dumps({"verdict": verdict, "submission_sha256": digest or
                                   hashlib.sha256(raw).hexdigest()}))
        return path

    def close_done(self, **authority):
        inputs = {"write_set": [], "effects": [], **authority}
        return self.gate.close("amy", self.done, **inputs)

    def events(self):
        return [json.loads(line) for line in
                (self.run / "monitor/closure-ledger.jsonl").read_text().splitlines()]

    def terminal(self):
        return (self.run / "monitor/terminal.flag").read_text().strip()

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
        for paths in ([], ["missing"], [str(outside)], ["../outside.txt"], ["escape.txt"], ["."]):
            with self.subTest(paths=paths), self.assertRaises(self.api.ClosureError):
                self.done["dod_paths"] = paths
                self.close_done()
        self.assertFalse((self.run / "monitor/terminal.flag").exists())
        self.done["dod_paths"] = ["inside.txt"]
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
        authority = {"effects": ["network"], "evaluator_brain": "ben", "judge": "judge"}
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
                                        "owner_only_fact": "approval"})
        self.assertEqual(event, self.events()[-1])
        self.assertEqual(self.terminal(), "BLOCKED")
        self.assertFalse(self.cache.exists())
        self.assertTrue((self.sibling / "keep").is_file())
        self.assertIsNone(self.new_gate().idle_ping("amy", "file missing"))

    def test_abandoned_requires_monitor_observation_not_submission_claim(self):
        claim = {"state": "ABANDONED", "timed_out": True}
        with self.assertRaises(self.api.ClosureError):
            self.gate.close("amy", claim)
        self.assertEqual(self.gate.close("amy", claim, pane_alive=False)["reason"], "dead_pane")
        self.assertEqual(self.terminal(), "ABANDONED")

    def test_timeout_can_abandon_a_live_pane(self):
        event = self.gate.close("amy", {"state": "ABANDONED"}, timed_out=True)
        self.assertEqual(event["reason"], "timeout")
        self.assertEqual(self.terminal(), "ABANDONED")

    def test_teardown_refusal_leaves_run_open(self):
        claim = {"state": "ABANDONED"}
        (self.cache / "unsafe").symlink_to(self.sibling)
        with self.assertRaises(self.api.ClosureError):
            self.gate.close("amy", claim, timed_out=True)
        self.assertEqual(self.events()[-1]["event"], "refused")
        self.assertFalse((self.run / "monitor/terminal.flag").exists())
        self.assertTrue((self.sibling / "keep").is_file())
        (self.cache / "unsafe").unlink()
        self.assertEqual(self.gate.close("amy", claim, timed_out=True)["event"], "terminal")

    def test_restart_restores_missing_terminal_flag_from_ledger(self):
        self.close_done()
        (self.run / "monitor/terminal.flag").unlink()
        self.assertIsNone(self.new_gate().idle_ping("amy", "file missing"))
        self.assertEqual(self.terminal(), "DONE")

    def test_wipe_refuses_traversal_and_symlinks_without_touching_sibling(self):
        for bad in ("../other-run", "..", str(self.sibling)):
            with self.assertRaises(self.api.ClosureError):
                self.api.wipe_run_host_cache(self.caches, bad)
        (self.cache / "linked-dir").symlink_to(self.sibling, target_is_directory=True)
        with self.assertRaises(self.api.ClosureError):
            self.api.wipe_run_host_cache(self.caches, "run-1")
        (self.cache / "linked-dir").unlink()
        alias = self.caches / "carik-runs/alias"
        alias.symlink_to(self.sibling, target_is_directory=True)
        with self.assertRaises(self.api.ClosureError):
            self.api.wipe_run_host_cache(self.caches, "alias")
        linked_caches = self.root / "linked-caches"
        linked_caches.symlink_to(self.caches, target_is_directory=True)
        with self.assertRaises(self.api.ClosureError):
            self.api.wipe_run_host_cache(linked_caches, "run-1")
        self.api.wipe_run_host_cache(self.caches, "run-1")
        self.api.wipe_run_host_cache(self.caches, "run-1")
        self.assertFalse(self.cache.exists())
        self.assertTrue((self.sibling / "keep").is_file())
