import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


class DoorbellBrokerTest(unittest.TestCase):
    def setUp(self):
        script = SCRIPTS / "doorbell-broker.py"
        self.assertTrue(script.is_file(), "doorbell broker is not implemented")
        spec = importlib.util.spec_from_file_location("doorbell_broker", script)
        self.api = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.api)
        temp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name)
        self.run = self.repo / ".agents/sessions/runs/run-1"
        for brain in ("amy", "ben", "cam"):
            (self.run / brain / "posts").mkdir(parents=True)
        (self.run / "monitor").mkdir()
        self.out = []
        self.broker = self.api.DoorbellBroker(self.repo, "run-1", post_budget=10)

    def post(self, brain, name, **fields):
        path = self.run / brain / "posts" / f"{name}.json"
        path.write_text(json.dumps(fields), encoding="utf-8")
        return path

    def scan(self):
        self.broker.scan_and_dispatch(self.out.append)

    def ledger(self):
        return [json.loads(line) for line in
                (self.run / "monitor/doorbell-ledger.jsonl").read_text().splitlines()]

    def test_wakeup_and_ledger_contain_no_body_and_author_comes_from_directory(self):
        body = "DO_NOT_FORWARD_47 $(touch injected)"
        path = self.post("amy", "one", author="ben", body=body, position_change=True)
        self.scan()
        self.scan()
        rel = path.relative_to(self.repo).as_posix()
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        self.assertEqual(self.out, [f"NEW_POST run=run-1 author=amy path={rel} sha256={digest} exchange=0"])
        self.assertNotIn(body, json.dumps(self.ledger()))
        self.assertEqual([entry["event"] for entry in self.ledger()], ["wakeup"])

    def test_refuses_symlinked_brain_posts_directory_and_post(self):
        path = self.post("amy", "real", position_change=True)
        (self.run / "amy/posts/link.json").symlink_to(path)
        (self.run / "ben/posts").rmdir()
        (self.run / "ben/posts").symlink_to(path.parent, target_is_directory=True)
        (self.run / "spoof").symlink_to(self.run / "amy", target_is_directory=True)
        self.scan()
        self.assertEqual(len(self.out), 1)
        self.assertIn("author=amy", self.out[0])
        self.assertIn("/real.json ", self.out[0])

    def test_refuses_controls_bidi_surrogates_unsafe_names_and_oversize_posts(self):
        for index, char in enumerate(("\x00", "\n", "\x85", "\u202e", "\ud800")):
            self.post("amy", f"bad{index}", body={"nested": [char]}, position_change=True)
        self.post("amy", "bad name", position_change=True)
        self.post("amy", "oversize", body="x" * (256 * 1024), position_change=True)
        raw = b'{"position_change":true,"body":""}'
        valid = self.run / "amy/posts/limit.json"
        valid.write_bytes(raw[:-2] + b"x" * (256 * 1024 - len(raw)) + raw[-2:])
        self.scan()
        self.assertEqual(len(self.out), 1)
        self.assertIn("/limit.json ", self.out[0])

    def test_one_challenge_and_reverse_reply_per_pair_and_topic(self):
        self.post("amy", "01", peer="ben", topic="a", position_change=True)
        self.post("amy", "02", peer="ben", topic="a", position_change=True)
        self.post("ben", "03", peer="amy", topic="a", position_change=True)
        self.scan()
        self.broker = self.api.DoorbellBroker(self.repo, "run-1", post_budget=10)
        self.post("ben", "04", peer="amy", topic="a", position_change=True)
        self.post("ben", "05", peer="amy", topic="b", position_change=True)
        self.post("cam", "06", peer="amy", topic="a", position_change=True)
        self.scan()
        self.assertEqual([item.split(".json ")[0].rsplit("/", 1)[1] for item in self.out],
                         ["01", "03", "05", "06"])
        self.assertTrue(all(item.endswith("exchange=1") for item in self.out))
        self.assertEqual([entry["reason"] for entry in self.ledger() if entry["event"] == "stop"],
                         ["exchange_cap", "exchange_cap"])

    def test_budget_is_global_and_remains_closed_on_restart(self):
        self.broker = self.api.DoorbellBroker(self.repo, "run-1", post_budget=2)
        for brain in ("amy", "ben", "cam"):
            self.post(brain, "one", position_change=True)
        self.scan()
        self.broker = self.api.DoorbellBroker(self.repo, "run-1", post_budget=2)
        self.scan()
        self.assertEqual(len(self.out), 2)
        self.assertEqual(self.ledger()[-1]["reason"], "budget")
        self.assertEqual([entry["event"] for entry in self.ledger()], ["wakeup", "wakeup", "stop"])

    def test_stagnation_stops_ringing_even_if_a_later_post_has_progress(self):
        (self.repo / "evidence.txt").touch()
        self.post("amy", "01", new_evidence="evidence.txt")
        self.post("amy", "02", new_evidence="missing", position_change="true")
        self.post("amy", "03", position_change=True)
        self.scan()
        self.scan()
        self.assertEqual(len(self.out), 1)
        self.assertIn("/01.json ", self.out[0])
        self.assertEqual(self.ledger()[-1]["reason"], "stagnation")

    def test_evidence_must_resolve_inside_the_repo(self):
        (self.repo / "escape").symlink_to(Path(__file__).resolve())
        self.post("amy", "one", new_evidence="escape")
        self.scan()
        self.assertEqual(self.out, [])
        self.assertEqual(self.ledger()[-1]["reason"], "stagnation")

    def test_fswatch_command_watches_only_real_brain_posts(self):
        (self.run / "spoof").mkdir()
        (self.run / "spoof/posts").symlink_to(self.run / "amy/posts", target_is_directory=True)
        command = self.api.build_fswatch_command(self.run)
        self.assertEqual(command, ["fswatch", "-o", "--",
                                  *(str(self.run / b / "posts") for b in ("amy", "ben", "cam"))])
