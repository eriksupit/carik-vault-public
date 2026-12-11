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
        self.assertEqual(call("show", decision_key=self.key), [first, second, third])
