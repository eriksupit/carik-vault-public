#!/usr/bin/env python3
"""Regression tests for .agents/skills/pane-management/scripts/wait-for-post.py."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import pathlib
import select
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest

SCRIPTS_DIR = pathlib.Path(__file__).resolve().parent.parent / "scripts"
WAITER_PY = SCRIPTS_DIR / "wait-for-post.py"


def _load_waiter():
    spec = importlib.util.spec_from_file_location("wait_for_post", WAITER_PY)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


WFP = _load_waiter()


def _atomic_post(posts_dir: pathlib.Path, name: str, payload: dict | str) -> pathlib.Path:
    tmp = posts_dir / f".{name}.tmp"
    final = posts_dir / name
    if isinstance(payload, str):
        tmp.write_text(payload, encoding="utf-8")
    else:
        tmp.write_text(json.dumps(payload), encoding="utf-8")
    os.replace(tmp, final)
    return final


class TestWaitForPost(unittest.TestCase):
    def _make_run(self, tmp: str, run_id: str = "demo", brains: tuple[str, ...] = ("demo-a", "demo-b")):
        root = pathlib.Path(tmp).resolve()
        dirs: dict[str, pathlib.Path] = {}
        for b in brains:
            p = root / ".agents" / "sessions" / "runs" / run_id / b / "posts"
            p.mkdir(parents=True)
            dirs[b] = p
        return root, run_id, dirs

    def _run_cli(self, root: pathlib.Path, *args: str, timeout: float = 10.0) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-B", str(WAITER_PY), "--repo-root", str(root), *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )

    def test_atomic_rename_wakes_within_one_second_on_kqueue_and_ignores_tmp(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root, run_id, dirs = self._make_run(tmp)
            posts_a = dirs["demo-a"]
            posts_b = dirs["demo-b"]
            _atomic_post(posts_a, "001-old.json", {"status": "READY", "body": "old"})

            proc = subprocess.Popen(
                [
                    sys.executable,
                    "-B",
                    str(WAITER_PY),
                    "--repo-root",
                    str(root),
                    "--run",
                    run_id,
                    "--brain",
                    "demo-a",
                    "--after-file",
                    "001-old.json",
                    "--timeout",
                    "5",
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            try:
                time.sleep(0.15)
                # Write .tmp first and sibling post: waiter must NOT wake yet
                tmp_file = posts_a / ".002-done.json.tmp"
                tmp_file.write_text(json.dumps({"status": "DONE", "body": "new reply"}), encoding="utf-8")
                _atomic_post(posts_b, "001-sibling.json", {"status": "DONE", "body": "sibling"})
                time.sleep(0.15)
                self.assertIsNone(proc.poll(), "waiter must not wake on .tmp or sibling post")

                t0 = time.monotonic()
                final_path = posts_a / "002-done.json"
                os.replace(tmp_file, final_path)
                out, err = proc.communicate(timeout=3.0)
                elapsed = time.monotonic() - t0
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()

            self.assertEqual(proc.returncode, 0, f"stderr={err}")
            if hasattr(select, "kqueue"):
                self.assertLess(elapsed, 1.0, f"kqueue wakeup took {elapsed:.3f}s")
            lines = out.strip().splitlines()
            self.assertEqual(len(lines), 1)
            ev = json.loads(lines[0])
            expected_sha = hashlib.sha256(final_path.read_bytes()).hexdigest()
            self.assertEqual(
                ev,
                {
                    "event": "post",
                    "run": run_id,
                    "brain": "demo-a",
                    "path": f".agents/sessions/runs/{run_id}/demo-a/posts/002-done.json",
                    "sha256": expected_sha,
                },
            )
            self.assertNotIn("new reply", out + err)

    def test_initial_reconciliation_empty_baseline_and_missing_excluded_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root, run_id, dirs = self._make_run(tmp)
            posts_a = dirs["demo-a"]
            # Status-less body post is valid
            _atomic_post(posts_a, "reply.json", {"body": "already present", "extra_field": 123})

            res = self._run_cli(
                root,
                "--run",
                run_id,
                "--brain",
                "demo-a",
                "--after-file",
                "",
                "--timeout",
                "2",
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            ev = json.loads(res.stdout.strip())
            self.assertTrue(ev["path"].endswith("/reply.json"))

            # Excluded missing file does not fail
            res2 = self._run_cli(
                root,
                "--run",
                run_id,
                "--brain",
                "demo-a",
                "--after-file",
                "ghost.json",
                "--after-file",
                "ghost.json",
                "--timeout",
                "2",
            )
            self.assertEqual(res2.returncode, 0, res2.stderr)
            self.assertTrue(json.loads(res2.stdout.strip())["path"].endswith("/reply.json"))

    def test_after_seq_numeric_ordering_and_unnumbered_ignored(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root, run_id, dirs = self._make_run(tmp)
            posts_a = dirs["demo-a"]
            _atomic_post(posts_a, "unnumbered.json", {"body": "ignored"})
            _atomic_post(posts_a, "2-old.json", {"body": "old"})
            _atomic_post(posts_a, "10-ten.json", {"body": "ten"})
            _atomic_post(posts_a, "3-three.json", {"body": "three"})

            res = self._run_cli(
                root,
                "--run",
                run_id,
                "--brain",
                "demo-a",
                "--after-seq",
                "2",
                "--timeout",
                "2",
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            ev = json.loads(res.stdout.strip())
            # Numeric 3 < 10 even though lexicographically "10" < "3"
            self.assertTrue(ev["path"].endswith("/3-three.json"), ev)

    def test_invalid_candidates_rejected_once_and_waiter_continues(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root, run_id, dirs = self._make_run(tmp)
            posts_a = dirs["demo-a"]

            # 1. Duplicate JSON keys
            _atomic_post(posts_a, "01-dup.json", '{"body":"a","body":"b"}')
            # 2. Nonstandard JSON constant NaN
            _atomic_post(posts_a, "02-nan.json", '{"body":"ok","x":NaN}')
            # 3. Blank body
            _atomic_post(posts_a, "03-blank.json", {"body": "   "})
            # 4. Bad status
            _atomic_post(posts_a, "04-status.json", {"status": "BOGUS", "body": "ok"})
            # 5. Bad target type
            _atomic_post(posts_a, "05-target.json", {"target": 42, "body": "ok"})
            # 6. Unsafe bidi display text
            _atomic_post(posts_a, "06-bidi.json", {"body": "hello\u202eworld"})
            # 7. Hardlink (nlink == 2)
            ext = root / "hardlink-src.json"
            ext.write_text(json.dumps({"body": "linked"}), encoding="utf-8")
            os.link(ext, posts_a / "07-hardlink.json")
            # 8. Symlink
            os.symlink(ext, posts_a / "08-symlink.json")
            # 9. FIFO
            os.mkfifo(posts_a / "09-fifo.json")
            # 10. Oversized (> 256 KiB)
            (posts_a / "10-huge.json").write_bytes(b'{"body":"' + b"a" * (260 * 1024) + b'"}')
            # 11. Invalid UTF-8
            (posts_a / "11-utf8.json").write_bytes(b"\xff\xfe")
            # 12. Valid post arrives after all rejected ones
            _atomic_post(posts_a, "12-valid.json", {"status": "DONE", "target": None, "body": "good"})

            res = self._run_cli(
                root,
                "--run",
                run_id,
                "--brain",
                "demo-a",
                "--after-file",
                "",
                "--timeout",
                "2",
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            ev = json.loads(res.stdout.strip())
            self.assertTrue(ev["path"].endswith("/12-valid.json"), ev)

    def test_cli_config_errors_exit_2_without_stdout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root, run_id, _ = self._make_run(tmp)
            bad_cases = [
                # Missing baseline
                ["--run", run_id, "--brain", "demo-a"],
                # Mixed baselines
                ["--run", run_id, "--brain", "demo-a", "--after-file", "", "--after-seq", "0"],
                # Empty baseline mixed with filename
                ["--run", run_id, "--brain", "demo-a", "--after-file", "", "--after-file", "01.json"],
                # Repeated singleton flags
                ["--run", run_id, "--run", run_id, "--brain", "demo-a", "--after-file", ""],
                ["--run", run_id, "--brain", "demo-a", "--brain", "demo-b", "--after-file", ""],
                ["--run", run_id, "--brain", "demo-a", "--after-seq", "0", "--after-seq", "1"],
                ["--run", run_id, "--brain", "demo-a", "--after-file", "", "--timeout", "1", "--timeout", "2"],
                # Forbidden monitor brain / unsafe token
                ["--run", run_id, "--brain", "monitor", "--after-file", ""],
                ["--run", "../escape", "--brain", "demo-a", "--after-file", ""],
                # Invalid --after-seq / --timeout
                ["--run", run_id, "--brain", "demo-a", "--after-seq", "-1"],
                ["--run", run_id, "--brain", "demo-a", "--after-file", "", "--timeout", "0"],
                ["--run", run_id, "--brain", "demo-a", "--after-file", "", "--timeout", "nan"],
                # Pane flags without --detect-idle or mutually exclusive
                ["--run", run_id, "--brain", "demo-a", "--after-file", "", "--pane-id", "p1"],
                ["--run", run_id, "--brain", "demo-a", "--after-file", "", "--detect-idle", "--pane-id", "p1", "--pane-map", "m.md"],
            ]
            for argv in bad_cases:
                with self.subTest(argv=argv):
                    res = self._run_cli(root, *argv)
                    self.assertEqual(res.returncode, 2, f"argv={argv} stderr={res.stderr}")
                    self.assertEqual(res.stdout, "", f"stdout must be empty on exit 2: {argv}")

    def test_symlink_traversal_and_directory_deletion_exit_1(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            real_posts = root / "real_posts"
            real_posts.mkdir()
            bdir = root / ".agents" / "sessions" / "runs" / "symrun" / "symrun-a"
            bdir.mkdir(parents=True)
            os.symlink(real_posts, bdir / "posts")

            res = self._run_cli(
                root,
                "--run",
                "symrun",
                "--brain",
                "symrun-a",
                "--after-file",
                "",
                "--timeout",
                "1",
            )
            self.assertEqual(res.returncode, 1, res.stderr)
            self.assertEqual(res.stdout, "")

        # Replacing/removing posts directory mid-wait exits 1
        with tempfile.TemporaryDirectory() as tmp:
            root, run_id, dirs = self._make_run(tmp)
            posts_a = dirs["demo-a"]

            def remove_soon():
                time.sleep(0.15)
                posts_a.rmdir()

            t = threading.Thread(target=remove_soon)
            t.start()
            res = self._run_cli(
                root,
                "--run",
                run_id,
                "--brain",
                "demo-a",
                "--after-file",
                "",
                "--timeout",
                "3",
            )
            t.join()
            self.assertEqual(res.returncode, 1, res.stderr)
            self.assertEqual(res.stdout, "")

    def test_timeout_and_polling_fallback_exit_4(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root, run_id, _ = self._make_run(tmp)
            rc, payload = WFP.wait_for_post(
                repo_root=root,
                run_id=run_id,
                brain="demo-a",
                after_files=frozenset(),
                timeout=0.15,
                use_kqueue=False,
                reconcile_interval=0.05,
            )
            self.assertEqual(rc, 4)
            self.assertEqual(payload, {"event": "timeout", "run": run_id, "brain": "demo-a"})

    def test_idle_detection_state_machine_and_race_post_wins(self) -> None:
        # 1. Initial idle without prior working never triggers idle -> timeout (4)
        with tempfile.TemporaryDirectory() as tmp:
            root, run_id, _ = self._make_run(tmp)
            rc, payload = WFP.wait_for_post(
                repo_root=root,
                run_id=run_id,
                brain="demo-a",
                after_files=frozenset(),
                timeout=0.35,
                detect_idle=True,
                pane_id="p1",
                probe_fn=lambda _p, _e: "idle",
                idle_probe_interval=0.05,
                idle_confirm_seconds=0.1,
                reconcile_interval=0.05,
            )
            self.assertEqual(rc, 4)
            self.assertEqual(payload["event"], "timeout")

        # 2. Observed working -> continuous idle >= confirm window & >= 2 samples -> exit 3
        with tempfile.TemporaryDirectory() as tmp:
            root, run_id, _ = self._make_run(tmp)
            states = iter(["working", "idle", "unknown", "idle", "idle", "idle", "idle"])
            last = ["idle"]

            def probe(_p, _e):
                try:
                    last[0] = next(states)
                except StopIteration:
                    pass
                return last[0]

            rc, payload = WFP.wait_for_post(
                repo_root=root,
                run_id=run_id,
                brain="demo-a",
                after_files=frozenset(),
                timeout=3.0,
                detect_idle=True,
                pane_id="p9",
                probe_fn=probe,
                idle_probe_interval=0.05,
                idle_confirm_seconds=0.12,
                reconcile_interval=0.05,
            )
            self.assertEqual(rc, 3)
            self.assertEqual(
                payload,
                {"event": "idle_without_post", "run": run_id, "brain": "demo-a", "pane_id": "p9"},
            )

        # 3. Raced post arrives right as idle triggers -> post wins (exit 0)
        with tempfile.TemporaryDirectory() as tmp:
            root, run_id, dirs = self._make_run(tmp)
            posts_a = dirs["demo-a"]
            seq = iter(["working", "idle", "idle", "idle"])
            calls = [0]

            def racing_probe(_p, _e):
                calls[0] += 1
                try:
                    st = next(seq)
                except StopIteration:
                    st = "idle"
                if calls[0] == 3:
                    _atomic_post(posts_a, "001-race.json", {"status": "DONE", "body": "beat idle"})
                return st

            rc, payload = WFP.wait_for_post(
                repo_root=root,
                run_id=run_id,
                brain="demo-a",
                after_files=frozenset(),
                timeout=3.0,
                detect_idle=True,
                pane_id="p9",
                probe_fn=racing_probe,
                idle_probe_interval=0.05,
                idle_confirm_seconds=0.08,
                reconcile_interval=0.05,
            )
            self.assertEqual(rc, 0)
            self.assertEqual(payload["event"], "post")
            self.assertTrue(payload["path"].endswith("/001-race.json"))

    def test_idle_manifest_none_spinner_and_empty_screen_is_unknown(self) -> None:
        ctrl = WFP._IdleProbeController(pane_id="p5", engine="omp")
        # 1. Braille spinner -> working
        def fake_herdr_spinner(cmd, timeout=10.0):
            if cmd[:3] == ["herdr", "pane", "get"]:
                return 0, json.dumps({"result": {"pane": {"agent": "omp", "agent_status": "idle"}}})
            if cmd[:3] == ["herdr", "pane", "read"]:
                return 0, "working...\n⠋ Running tests\n"
            return 1, ""

        ctrl._run_herdr = fake_herdr_spinner
        self.assertEqual(ctrl._default_probe(), "working")

        # 2. Empty screen -> unknown (NOT idle)
        def fake_herdr_empty(cmd, timeout=10.0):
            if cmd[:3] == ["herdr", "pane", "get"]:
                return 0, json.dumps({"result": {"pane": {"agent": "omp", "agent_status": "idle"}}})
            if cmd[:3] == ["herdr", "pane", "read"]:
                return 0, "   \n"
            return 1, ""

        ctrl._run_herdr = fake_herdr_empty
        self.assertEqual(ctrl._default_probe(), "unknown")

        # 3. Non-empty screen without spinner -> idle
        def fake_herdr_idle(cmd, timeout=10.0):
            if cmd[:3] == ["herdr", "pane", "get"]:
                return 0, json.dumps({"result": {"pane": {"agent": "omp", "agent_status": "idle"}}})
            if cmd[:3] == ["herdr", "pane", "read"]:
                return 0, "omp> \n"
            return 1, ""

        ctrl._run_herdr = fake_herdr_idle
        self.assertEqual(ctrl._default_probe(), "idle")

    def test_sigint_exits_130(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root, run_id, _ = self._make_run(tmp)
            proc = subprocess.Popen(
                [
                    sys.executable,
                    "-B",
                    str(WAITER_PY),
                    "--repo-root",
                    str(root),
                    "--run",
                    run_id,
                    "--brain",
                    "demo-a",
                    "--after-file",
                    "",
                    "--timeout",
                    "10",
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            try:
                time.sleep(0.5)
                proc.send_signal(signal.SIGINT)
                out, _ = proc.communicate(timeout=3.0)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
            self.assertEqual(proc.returncode, 130)
            self.assertEqual(out, "")

    def test_l1_malformed_herdr_json_list_and_null_result_return_error_tuple(self) -> None:
        for raw_out in ("[]", '{"result": null}', '"just-a-string"'):
            with self.subTest(raw_out=raw_out):
                fake = lambda *_a, _out=raw_out, **_kw: subprocess.CompletedProcess(["herdr"], 0, stdout=_out, stderr="")
                pid, reason = WFP.HH.find_pane_by_label_strict("demo-a", runner=fake)
                self.assertIsNone(pid)
                self.assertEqual(reason, "herdr_malformed_json")
                self.assertIsNone(WFP.HH.find_pane_by_label("demo-a", runner=fake))

    def test_l2_slow_label_resolution_does_not_block_initial_post_or_timeout(self) -> None:
        # 1. Already-present post returns immediately even if live label resolution would sleep 2s
        with tempfile.TemporaryDirectory() as tmp:
            root, run_id, dirs = self._make_run(tmp)
            _atomic_post(dirs["demo-a"], "001-ready.json", {"status": "READY", "body": "here"})

            called = []

            def slow_label(*_a, **_kw):
                called.append(True)
                time.sleep(2.0)
                return subprocess.CompletedProcess(["herdr"], 1, stdout="", stderr="")

            t0 = time.monotonic()
            rc, payload = WFP.wait_for_post(
                repo_root=root,
                run_id=run_id,
                brain="demo-a",
                after_files=frozenset(),
                timeout=2.0,
                detect_idle=True,
                label_runner=slow_label,
            )
            elapsed = time.monotonic() - t0
            self.assertEqual(rc, 0)
            self.assertEqual(payload["event"], "post")
            self.assertLess(elapsed, 0.5, f"initial post blocked by label resolution ({elapsed:.2f}s)")
            self.assertEqual(called, [], "initial post must exit before starting live label lookup")

        # 2. Timeout is honored even when live label resolution is slow (runs in background thread)
        with tempfile.TemporaryDirectory() as tmp:
            root, run_id, _ = self._make_run(tmp)

            def slow_label_timeout(*_a, **_kw):
                time.sleep(1.5)
                return subprocess.CompletedProcess(["herdr"], 1, stdout="", stderr="")

            t0 = time.monotonic()
            rc, payload = WFP.wait_for_post(
                repo_root=root,
                run_id=run_id,
                brain="demo-a",
                after_files=frozenset(),
                timeout=0.25,
                detect_idle=True,
                label_runner=slow_label_timeout,
                reconcile_interval=0.05,
            )
            elapsed = time.monotonic() - t0
            self.assertEqual(rc, 4)
            self.assertEqual(payload["event"], "timeout")
            self.assertLess(elapsed, 2.5, f"slow label resolution stalled timeout ({elapsed:.2f}s)")


if __name__ == "__main__":
    unittest.main()
