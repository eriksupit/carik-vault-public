import hashlib
import importlib.util
import json
import os
from pathlib import Path
import select
import subprocess
import sys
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
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name)
        self.run = self.repo / ".agents/sessions/runs/run-1"
        for brain in ("amy", "ben", "cam"):
            (self.run / brain / "posts").mkdir(parents=True)
        (self.run / "monitor").mkdir()
        self.out = []
        self.rejects = []
        self.broker = self.api.DoorbellBroker(self.repo, "run-1", post_budget=10)

    def post(self, brain, name, **fields):
        path = self.run / brain / "posts" / f"{name}.json"
        path.write_text(json.dumps(fields), encoding="utf-8")
        return path

    def scan(self):
        def emit(line):
            (self.rejects if line.startswith("REJECT ") else self.out).append(line)
        self.broker.scan_and_dispatch(emit)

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

    def test_hard_linked_and_unreadable_names_stay_rejected_after_restart(self):
        original = self.repo / "standalone.json"
        original.write_text('{"position_change":true}', encoding="utf-8")
        linked = self.run / "amy/posts/linked.json"
        os.link(original, linked)
        malformed = self.run / "amy/posts/malformed.json"
        malformed.write_text("{", encoding="utf-8")
        self.post("amy", "valid")
        self.scan()
        original.unlink()
        self.post("amy", "malformed", position_change=True)
        self.scan()
        self.broker = self.api.DoorbellBroker(self.repo, "run-1", post_budget=10)
        self.scan()
        self.assertEqual(self.rung_names(), ["valid"])

    def rung_names(self):
        return [item.split(".json ")[0].rsplit("/", 1)[1] for item in self.out]

    def test_refuses_controls_bidi_surrogates_unsafe_names_and_oversize_posts(self):
        for index, char in enumerate(("\x00", "\x1b", "\r", "\x85", "\u2028", "\u202e", "\ud800")):
            self.post("amy", f"bad{index}", body={"nested": [char]}, position_change=True)
        self.post("amy", "bad name", position_change=True)
        self.post("amy", "oversize", body="x" * (256 * 1024), position_change=True)
        raw = b'{"position_change":true,"body":""}'
        valid = self.run / "amy/posts/limit.json"
        valid.write_bytes(raw[:-2] + b"x" * (256 * 1024 - len(raw)) + raw[-2:])
        self.scan()
        self.assertEqual(len(self.out), 1)
        self.assertIn("/limit.json ", self.out[0])
        # Every refused post is announced to the monitor; the unsafe name is skipped unread.
        self.assertEqual(len(self.rejects), 8)
        self.assertTrue(all("author=amy" in r and "reason=unreadable" in r for r in self.rejects))

    def test_multiline_body_with_tabs_rings(self):
        self.post("amy", "report", status="DONE", body="Map:\n\tindex.astro:84\n- item")
        self.scan()
        self.assertEqual(self.rejects, [])
        self.assertEqual(len(self.out), 1)
        self.assertIn("/report.json ", self.out[0])

    def test_one_wakeup_per_direction_regardless_of_topic_across_restart(self):
        self.post("amy", "01", target="ben", topic="a", position_change=True)
        self.post("amy", "02", peer="ben", topic="b", position_change=True)
        self.post("ben", "03", target="amy", position_change=True)
        self.scan()
        self.broker = self.api.DoorbellBroker(self.repo, "run-1", post_budget=10)
        self.post("ben", "04", peer="amy", topic="c", position_change=True)
        self.post("cam", "05", target="amy", topic="a", position_change=True)
        self.scan()
        self.assertEqual(self.rung_names(), ["01", "03", "05"])
        self.assertTrue(all(item.endswith("exchange=1") for item in self.out))
        self.assertEqual([entry["reason"] for entry in self.ledger() if entry["event"] == "stop"],
                         ["exchange_cap", "exchange_cap"])

    def test_status_and_blind_posts_ring_without_progress(self):
        self.post("amy", "00", topic="blind")
        for index, target in enumerate(("", " ", "monitor", None), 1):
            self.post("amy", f"0{index}", target=target, peer="ben", topic="blind")
        for index, status in enumerate(("BLOCKED", "DONE", "NEEDS_CONTEXT", "READY"), 5):
            self.post("amy", f"0{index}", target="ben", status=status)
        self.broker = self.api.DoorbellBroker(self.repo, "run-1", post_budget=8)
        self.scan()
        self.assertEqual(self.rung_names(), [f"0{index}" for index in range(8)])
        self.assertTrue(all(item.endswith("exchange=0") for item in self.out))
        self.assertEqual(self.ledger()[-1]["reason"], "budget")

    def test_unknown_and_self_targets_do_not_stall_valid_peer_exchange(self):
        self.post("amy", "01", target="ghost")
        self.post("amy", "02", target="amy")
        self.post("amy", "03", target="ben", position_change=True)
        self.scan()
        self.assertEqual(self.rung_names(), ["03"])

    def test_malformed_status_does_not_crash_before_later_status_post(self):
        self.post("amy", "01", target="ben", status=["DONE"])
        self.post("amy", "02", target="ben", status="DONE")
        self.scan()
        self.assertEqual(self.rung_names(), ["02"])

    def test_legacy_ledger_cannot_reopen_exchange_or_stop_status_posts(self):
        ledger = self.run / "monitor/doorbell-ledger.jsonl"
        ledger.write_text("\n".join(json.dumps(row) for row in (
            {"event": "wakeup", "author": "amy", "path": "old.json", "exchange": 1, "pair": "a" * 64},
            {"event": "stop", "reason": "stagnation", "path": "old-stagnant.json"},
        )) + "\n")
        self.broker = self.api.DoorbellBroker(self.repo, "run-1", post_budget=10)
        self.post("amy", "01", target="ben", position_change=True)
        self.post("amy", "02", target="ben", status="DONE")
        self.scan()
        self.assertEqual(self.rung_names(), ["02"])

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

    def test_stagnation_stops_both_directions_of_only_that_pair_across_restart(self):
        (self.repo / "evidence.txt").touch()
        self.post("amy", "01", target="ben", new_evidence="missing", position_change="true")
        self.post("amy", "02", target="ben", position_change=True)
        self.post("amy", "03", target="cam", new_evidence="evidence.txt")
        self.scan()
        self.broker = self.api.DoorbellBroker(self.repo, "run-1", post_budget=10)
        self.post("ben", "04", target="amy", position_change=True)
        self.post("ben", "05", target="amy", status="DONE")
        self.post("cam", "06", target="amy", position_change=True)
        self.scan()
        self.assertEqual(self.rung_names(), ["03", "05", "06"])
        self.assertEqual([entry["reason"] for entry in self.ledger() if entry["event"] == "stop"],
                         ["stagnation"])

    def test_evidence_must_resolve_inside_the_repo(self):
        (self.repo / "escape").symlink_to(Path(__file__).resolve())
        self.post("amy", "one", target="ben", new_evidence="escape")
        self.scan()
        self.assertEqual(self.out, [])
        self.assertEqual(self.ledger()[-1]["reason"], "stagnation")

    def cli_command(self, budget, *options):
        return [sys.executable, "-B", str(SCRIPTS / "doorbell-broker.py"), "run-1",
                "--repo-root", str(self.repo), "--post-budget", str(budget), *options]

    def test_cli_poll_finds_later_post_and_reports_persisted_stop(self):
        watcher = self.repo / "fswatch"
        watcher.write_text("#!/bin/sh\nexit 3\n", encoding="utf-8")
        watcher.chmod(0o700)
        env = {**os.environ, "PATH": str(self.repo)}
        self.post("amy", "one", status="READY")
        stop = "STOP run=run-1 reason=budget\n"
        with subprocess.Popen(self.cli_command(2, "--poll"), env=env, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True) as process:
            try:
                readable, _, _ = select.select([process.stdout], [], [], 5)
                self.assertTrue(readable, "broker did not ring for initial post")
                self.assertIn("/one.json ", process.stdout.readline())
                pending = self.run / "ben/posts/two.tmp"
                pending.write_text('{"status":"DONE"}', encoding="utf-8")
                pending.rename(pending.with_suffix(".json"))
                stdout, stderr = process.communicate(timeout=5)
                self.assertEqual(process.returncode, 2, stderr)
                wakeup, final = stdout.splitlines(keepends=True)
                self.assertIn("/two.json ", wakeup)
                self.assertEqual(final, stop)
            finally:
                if process.poll() is None:
                    process.kill()

        result = subprocess.run(self.cli_command(2), env=env, capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(result.stdout, stop)

    def test_cli_falls_back_to_polling_without_fswatch(self):
        self.post("amy", "one", status="BLOCKED")
        result = subprocess.run(self.cli_command(1), env={**os.environ, "PATH": str(self.repo)},
                                capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 2, result.stderr)
        wakeup, stop = result.stdout.splitlines()
        self.assertIn("/one.json ", wakeup)
        self.assertEqual(stop, "STOP run=run-1 reason=budget")

    def test_fswatch_command_watches_only_real_brain_posts(self):
        (self.run / "spoof").mkdir()
        (self.run / "spoof/posts").symlink_to(self.run / "amy/posts", target_is_directory=True)
        command = self.api.build_fswatch_command(self.run)
        self.assertEqual(command, ["fswatch", "-o", "--",
                                  *(str(self.run / b / "posts") for b in ("amy", "ben", "cam"))])

    def test_exchange_cap_and_stagnation_emit_reject_lines(self):
        self.post("amy", "01", target="ben", position_change=True)
        self.post("amy", "02", target="ben", position_change=True)
        self.post("cam", "03", target="amy", body="no change and no evidence")
        self.scan()
        self.assertEqual(self.rung_names(), ["01"])
        self.assertTrue(
            any("author=amy" in r and "/02.json" in r and "reason=exchange_cap" in r for r in self.rejects),
            f"expected exchange_cap REJECT line, got: {self.rejects}",
        )
        self.assertTrue(
            any("author=cam" in r and "/03.json" in r and "reason=stagnation" in r for r in self.rejects),
            f"expected stagnation REJECT line, got: {self.rejects}",
        )
