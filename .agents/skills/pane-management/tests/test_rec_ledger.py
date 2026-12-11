import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/rec-ledger.py"


class RecLedgerTest(unittest.TestCase):
    def setUp(self):
        self.assertTrue(SCRIPT.is_file(), "REC ledger is not implemented")
        spec = importlib.util.spec_from_file_location("rec_ledger", SCRIPT)
        self.api = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.api)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name).resolve()
        self.run = self.repo / ".agents/sessions/runs/run-1"
        for brain in ("alice", "bob", "carol", "dana", "monitor"):
            (self.run / brain).mkdir(parents=True)
        self.ledger_path = self.run / "monitor/rec-ledger.jsonl"
        self.ledger = self.api.RecLedger(self.repo, "run-1")
        self.key = "REC-1"
        self.evidence = self.run / "bob/evidence.txt"
        self.evidence.write_bytes(b"new evidence A")
        self.proposal = {"updater_brain": "bob", "new_position": "Adopt the verified result",
                         "new_evidence": [self.evidence.relative_to(self.repo).as_posix()]}

    def create(self):
        return self.ledger.record_position(self.key, "alice", "Reject the old result", "Prior vote rationale")

    def assign(self, candidates=("dana", "monitor", "carol", "bob", "alice"), **changes):
        return self.ledger.assign_blind_signer(self.key, candidates, [], **{**self.proposal, **changes})

    def write_signature(self, assignment, verdict="PASS", *, brain=None, digest=None):
        path = self.run / (brain or assignment["signer_brain"]) / "rec-countersign.json"
        path.write_text(json.dumps({"verdict": verdict,
                                    "proposal_sha256": digest or assignment["packet"]["proposal_sha256"]}))
        return path

    def write_fidelity_signature(self, assignment, verdict="PASS", *, brain=None, digest=None):
        path = self.run / (brain or assignment["signer_brain"]) / "fidelity-countersign.json"
        path.write_text(json.dumps({"verdict": verdict,
                                    "fidelity_sha256": digest or assignment["packet"]["fidelity_sha256"]}))
        return path

    def update(self, **changes):
        proposal = {**self.proposal, **changes}
        proposal.setdefault("signer_brain", "carol")
        return self.ledger.update_position(self.key, rationale="Updated findings", **proposal)

    def test_initial_position_is_seq_one_and_cannot_be_recreated(self):
        row = self.create()
        self.assertEqual((row["decision_key"], row["seq"], row["author"]), ("REC-1", 1, "alice"))
        self.assertEqual(json.loads(self.ledger_path.read_text()), row)
        with self.assertRaises(self.api.RecLedgerError):
            self.create()
        self.assertEqual(self.ledger.show(self.key), [row])

    def test_rejects_malformed_keys_ids_and_unsafe_text(self):
        for key in ("REC-0", "REC-01", "REC-1\n", "rec-1", "REC-١"):
            with self.subTest(key=key), self.assertRaises(self.api.RecLedgerError):
                self.ledger.record_position(key, "alice", "position", "reason")
        for value in ("\x00", "\x85", "\u202e", "\u200b", "\ud800"):
            with self.subTest(value=repr(value)), self.assertRaises(self.api.RecLedgerError):
                self.ledger.record_position(self.key, "alice", "position" + value, "reason")
        for run in ("..", "../run-1", "run\n1"):
            with self.assertRaises(self.api.RecLedgerError):
                self.api.RecLedger(self.repo, run)
        for brain in ("../alice", "monitor", "ghost"):
            with self.assertRaises(self.api.RecLedgerError):
                self.ledger.record_position(self.key, brain, "position", "reason")
        self.assertEqual(self.ledger.show(), [])

    def test_rejects_unbacked_update_and_same_brain_evidence(self):
        initial = self.create()
        with self.assertRaises(self.api.RecLedgerError):
            self.update(new_evidence=[])
        with self.assertRaises(self.api.RecLedgerError):
            self.update()
        old = self.run / "alice/proof.txt"
        old.write_text("not independent")
        with self.assertRaisesRegex(self.api.RecLedgerError, "different brain"):
            self.assign(new_evidence=[old.relative_to(self.repo).as_posix()])
        self.assertEqual(self.ledger.show(self.key), [initial])

    def test_rejects_tampered_evidence_after_signing(self):
        self.create()
        self.write_signature(self.assign())
        self.evidence.write_bytes(b"new evidence B")
        with self.assertRaisesRegex(self.api.RecLedgerError, "proposal"):
            self.update()
        self.assertEqual(len(self.ledger.show(self.key)), 1)

    def test_rejects_symlink_hardlink_and_cross_run_evidence(self):
        self.create()
        link = self.evidence.with_name("link.txt")
        for make_link in (lambda: link.symlink_to(self.evidence), lambda: os.link(self.evidence, link)):
            make_link()
            with self.assertRaises(self.api.RecLedgerError):
                self.assign(new_evidence=[link.relative_to(self.repo).as_posix()])
            link.unlink()
        sub = self.evidence.with_name("alias-dir")
        sub.symlink_to(self.run / "bob", target_is_directory=True)
        for path in (sub / self.evidence.name, self.run.parent / "other/bob/proof.txt"):
            with self.assertRaises(self.api.RecLedgerError):
                self.assign(new_evidence=[path.relative_to(self.repo).as_posix()])

    def test_signer_cannot_be_either_author_monitor_or_an_unassigned_peer(self):
        self.create()
        with self.assertRaises(self.api.RecLedgerError):
            self.assign(candidates=["alice", "bob", "monitor"])
        assignment = self.assign()
        for signer in ("alice", "bob", "dana", "monitor"):
            self.write_signature(assignment, brain=signer)
            with self.subTest(signer=signer), self.assertRaises(self.api.RecLedgerError):
                self.update(signer_brain=signer)
        self.assertEqual(len(self.ledger.show(self.key)), 1)

    def test_signer_cannot_supply_any_evidence(self):
        self.create()
        other = self.run / "carol/proof/detail.txt"
        other.parent.mkdir()
        other.write_text("independent evidence")
        paths = self.proposal["new_evidence"] + [other.relative_to(self.repo).as_posix()]
        with self.assertRaises(self.api.RecLedgerError):
            self.assign(candidates=["alice", "bob", "carol", "monitor"], new_evidence=paths)
        self.assertEqual(self.assign(new_evidence=paths)["signer_brain"], "dana")

    def test_existing_signer_cannot_become_an_evidence_author(self):
        self.create()
        assignment = self.assign()
        self.write_signature(assignment)
        other = self.run / "carol/late-proof.txt"
        other.write_text("late evidence")
        paths = self.proposal["new_evidence"] + [other.relative_to(self.repo).as_posix()]
        with self.assertRaises(self.api.RecLedgerError):
            self.assign(new_evidence=paths)
        with self.assertRaisesRegex(self.api.RecLedgerError, "independent"):
            self.update(new_evidence=paths)
        self.assertEqual(self.update()["seq"], 2)

    def test_pass_from_assigned_peer_authorizes_update_across_restarts(self):
        initial = self.create()
        original = self.ledger_path.read_bytes()
        assignment = self.assign()
        self.write_signature(assignment)
        self.ledger = self.api.RecLedger(self.repo, "run-1")
        self.assertEqual(self.ledger.verify_blind_signer(self.key, "carol"), "PASS")
        row = self.update()
        self.assertEqual((row["seq"], row["author"], row["position"]), (2, "bob", self.proposal["new_position"]))
        self.assertEqual(row["evidence_hashes"], {self.proposal["new_evidence"][0]:
                                                  hashlib.sha256(self.evidence.read_bytes()).hexdigest()})
        self.assertEqual(self.ledger.show(self.key), [initial, row])
        self.assertTrue(self.ledger_path.read_bytes().startswith(original))

    def test_rejects_reuse_of_accepted_evidence_even_under_another_name(self):
        self.create()
        self.write_signature(self.assign())
        self.update()
        duplicate = self.run / "dana/copied.txt"
        duplicate.write_bytes(self.evidence.read_bytes())
        with self.assertRaisesRegex(self.api.RecLedgerError, "new evidence"):
            self.assign(updater_brain="alice", new_evidence=[duplicate.relative_to(self.repo).as_posix()])

    def test_only_matching_pass_accepts_and_linked_or_unsafe_signatures_are_refused(self):
        self.create()
        assignment = self.assign()
        for verdict in ("FAIL", "UNDETERMINED"):
            self.write_signature(assignment, verdict)
            self.assertEqual(self.ledger.verify_blind_signer(self.key, "carol"), verdict)
            with self.assertRaises(self.api.RecLedgerError):
                self.update()
        path = self.write_signature(assignment, digest="0" * 64)
        with self.assertRaises(self.api.RecLedgerError):
            self.ledger.verify_blind_signer(self.key, "carol")
        self.write_signature(assignment)
        data = path.read_bytes()
        for unsafe in (b'\xff', b'\\ud800', b'\\u0085', b'\\u202e'):
            path.write_bytes(data[:-1] + b',"note":"' + unsafe + b'"}')
            with self.assertRaises(self.api.RecLedgerError):
                self.update()
        path.write_bytes(data)
        backup = self.run / "dana/signature.json"
        os.link(path, backup)
        with self.assertRaises(self.api.RecLedgerError):
            self.update()
        path.unlink()
        path.symlink_to(backup)
        with self.assertRaises(self.api.RecLedgerError):
            self.update()

    def test_solo_owner_decision_needs_no_signer_or_evidence(self):
        for brain in ("bob", "carol", "dana"):
            if brain == "bob":
                self.evidence.unlink()
            (self.run / brain).rmdir()
        self.create()
        for decision, reason in (("", "reason"), ("decision", " ")):
            with self.assertRaises(self.api.RecLedgerError):
                self.ledger.owner_decide(self.key, decision, reason)
        row = self.ledger.owner_decide(self.key, "Change direction", "Owner accepts the tradeoff")
        self.assertEqual((row["seq"], row["source"], row["position"]), (2, "owner", "Change direction"))

    def test_blind_packet_is_deterministic_and_contains_only_proposal_and_fingerprints(self):
        self.create()
        result = self.assign()
        self.assertEqual(result, self.assign(candidates=["carol", "dana"]))
        self.assertEqual(result["signer_brain"], "carol")
        packet = result["packet"]
        hashes = {self.proposal["new_evidence"][0]: hashlib.sha256(self.evidence.read_bytes()).hexdigest()}
        canonical = {"run_id": "run-1", "decision_key": self.key,
                     "new_position": self.proposal["new_position"], "evidence_hashes": hashes}
        digest = hashlib.sha256(json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        self.assertEqual(packet, {"decision_key": self.key, "new_position": self.proposal["new_position"],
                                  "evidence_hashes": list(hashes.values()), "proposal_sha256": digest})

    def test_single_signer_per_decision_point_and_owner_decision_expires_assignment(self):
        self.create()
        assignment = self.assign()
        self.write_signature(assignment)
        with self.assertRaisesRegex(self.api.RecLedgerError, "already has an assigned signer"):
            self.assign(candidates=["dana"])
        self.ledger.owner_decide(self.key, "Change direction", "Owner accepts the tradeoff")
        with self.assertRaisesRegex(self.api.RecLedgerError, "current monitor-assigned proposal"):
            self.update()

    def test_fidelity_assignment_is_independent_and_packet_is_blind(self):
        self.create()
        assign = self.ledger.assign_fidelity_signer
        summary, synthesis = "Adopt the result", "The comparison supports the result"
        with self.assertRaises(self.api.RecLedgerError):
            assign(self.key, summary, synthesis, ["alice", "monitor"], ["alice"])
        result = assign(self.key, summary, synthesis, ["dana", "monitor", "carol", "alice"], ["alice"])
        self.assertEqual(result["signer_brain"], "carol")
        packet = result["packet"]
        self.assertRegex(packet["fidelity_sha256"], r"^[a-f0-9]{64}$")
        self.assertEqual(packet, {"summary": summary, "synthesis": synthesis,
                                  "fidelity_sha256": packet["fidelity_sha256"]})
        self.assertEqual(result, assign(self.key, summary, synthesis, ["carol", "dana"], []))
        with self.assertRaises(self.api.RecLedgerError):
            assign(self.key, summary, synthesis, ["dana"], [])
        with self.assertRaises(self.api.RecLedgerError):
            assign(self.key, summary, synthesis, ["carol", "dana"], ["carol"])

    def test_owner_gate_rechecks_the_assigned_countersign_and_exact_text(self):
        summary = "Use the verified result"
        synthesis = "The evidence supports the verified result\nThe prior vote is superseded."
        self.create()
        assignment = self.ledger.assign_fidelity_signer(self.key, summary, synthesis, ["carol", "dana"], [])
        self.ledger = self.api.RecLedger(self.repo, "run-1")
        verify = self.ledger.verify_fidelity_countersign
        owner = self.ledger.owner_decide
        pair = {"summary": summary, "synthesis": synthesis}
        self.write_fidelity_signature(assignment, brain="dana")
        with self.assertRaises(self.api.RecLedgerError):
            verify(self.key, "dana")
        with self.assertRaises(self.api.RecLedgerError):
            owner(self.key, "Approved", "Owner reason", **pair)
        for verdict in ("FAIL", "UNDETERMINED"):
            self.write_fidelity_signature(assignment, verdict)
            self.assertEqual(verify(self.key, "carol"), verdict)
            with self.assertRaises(self.api.RecLedgerError):
                owner(self.key, "Approved", "Owner reason", **pair)
        self.write_fidelity_signature(assignment, "APPROVED")
        with self.assertRaises(self.api.RecLedgerError):
            verify(self.key, "carol")
        signature = self.write_fidelity_signature(assignment)
        self.assertEqual(verify(self.key, "carol"), "PASS")
        for wrong_pair in ({}, {**pair, "summary": summary + "."}, {**pair, "synthesis": synthesis + "."}):
            with self.assertRaises(self.api.RecLedgerError):
                owner(self.key, "Approved", "Owner reason", **wrong_pair)
        self.write_fidelity_signature(assignment, digest="0" * 64)
        with self.assertRaises(self.api.RecLedgerError):
            verify(self.key, "carol")
        with self.assertRaises(self.api.RecLedgerError):
            owner(self.key, "Approved", "Owner reason", **pair)
        self.assertEqual(len(self.ledger.show(self.key)), 1)
        self.write_fidelity_signature(assignment)
        signature_bytes = signature.read_bytes()
        row = owner(self.key, "Approved", "Owner reason", **pair)
        self.assertEqual((row["seq"], row["source"], row["position"]), (2, "owner", "Approved"))
        with self.assertRaises(self.api.RecLedgerError):
            verify(self.key, "carol")
        next_assignment = self.ledger.assign_fidelity_signer(self.key, summary, synthesis, ["carol"], [])
        self.assertNotEqual(next_assignment["packet"]["fidelity_sha256"], assignment["packet"]["fidelity_sha256"])
        signature.write_bytes(signature_bytes)
        with self.assertRaises(self.api.RecLedgerError):
            owner(self.key, "Approved", "Owner reason", **pair)

    def test_intervening_evidence_update_requires_a_fresh_fidelity_review(self):
        self.create()
        pair = {"summary": "Short form", "synthesis": "Original synthesis"}
        assign = self.ledger.assign_fidelity_signer
        fidelity = assign(self.key, candidates=["carol"], excluded_brains=[], **pair)
        self.write_fidelity_signature(fidelity)
        self.write_signature(self.assign())
        self.update()
        with self.assertRaises(self.api.RecLedgerError):
            self.ledger.verify_fidelity_countersign(self.key, "carol")
        for fields in ({}, pair):
            with self.assertRaises(self.api.RecLedgerError):
                self.ledger.owner_decide(self.key, "Approved", "Owner reason", **fields)
        refreshed = assign(self.key, candidates=["dana"], excluded_brains=[], **pair)
        self.write_fidelity_signature(refreshed)
        self.assertEqual(self.ledger.owner_decide(self.key, "Approved", "Owner reason", **pair)["seq"], 3)

    def test_fidelity_pass_cannot_move_between_decision_keys(self):
        pair = {"summary": "Short form", "synthesis": "Verbatim text"}
        first = self.ledger.assign_fidelity_signer(self.key, candidates=["carol"], excluded_brains=[], **pair)
        self.ledger.assign_fidelity_signer("REC-2", candidates=["carol"], excluded_brains=[], **pair)
        self.write_fidelity_signature(first)
        with self.assertRaises(self.api.RecLedgerError):
            self.ledger.owner_decide("REC-2", "Accepted", "Owner reason", **pair)
        self.assertEqual(self.ledger.owner_decide(self.key, "Accepted", "Owner reason", **pair)["seq"], 1)

    def test_resubmitting_old_summary_cannot_reuse_an_old_pass(self):
        assign = self.ledger.assign_fidelity_signer
        first = assign(self.key, "Summary A", "Synthesis", ["carol"], [])
        self.write_fidelity_signature(first)
        assign(self.key, "Summary B", "Synthesis", ["carol"], [])
        assign(self.key, "Summary A", "Synthesis", ["carol"], [])
        with self.assertRaises(self.api.RecLedgerError):
            self.ledger.verify_fidelity_countersign(self.key, "carol")

    def test_cli_create_assign_update_owner_and_show(self):
        def call(command, **data):
            result = subprocess.run([sys.executable, "-B", str(SCRIPT), "run-1", command,
                                     "--repo-root", str(self.repo)], input=json.dumps(data),
                                    capture_output=True, text=True, timeout=5)
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)

        first = call("create", decision_key=self.key, author="alice", position="original", rationale="why")
        assignment = call("assign-signer", decision_key=self.key, candidates=["carol", "dana"],
                          excluded=["carol"], **self.proposal)
        self.assertEqual(assignment["signer_brain"], "dana")
        self.write_signature(assignment)
        second = call("update", decision_key=self.key, signer_brain="dana", rationale="verified", **self.proposal)
        third = call("owner-decide", decision_key=self.key, decision="owner position", reason="final say")
        pair = {"summary": "The summary", "synthesis": "Verbatim synthesis\nSecond line"}
        fidelity = call("assign-fidelity-signer", decision_key=self.key,
                        candidates=["carol", "monitor"], excluded_brains=[], **pair)
        self.write_fidelity_signature(fidelity)
        self.assertEqual(call("verify-fidelity", decision_key=self.key, signer_brain="carol"), "PASS")
        fourth = call("owner-decide", decision_key=self.key, decision="next position", reason="owner yes", **pair)
        self.assertEqual(call("show", decision_key=self.key), [first, second, third, fourth])
