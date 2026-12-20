#!/usr/bin/env python3
"""Unit tests for .agents/skills/pane-management/scripts/watchdog.py (Package P4)."""
from __future__ import annotations

import importlib.util
import json
import os
import pathlib
import tempfile
import unittest

SCRIPTS_DIR = pathlib.Path(__file__).resolve().parent.parent / "scripts"
WATCHDOG_PY = SCRIPTS_DIR / "watchdog.py"
RESPAWN_PY = SCRIPTS_DIR / "respawn-controller.py"


def _load(name: str, path: pathlib.Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


WD = _load("watchdog", WATCHDOG_PY)
RC = _load("respawn_controller", RESPAWN_PY)


class FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.t = start

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += seconds


class TestWatchdog(unittest.TestCase):
    def _setup_run(self, tmp: str):
        root = pathlib.Path(tmp).resolve()
        home = root / "home"
        (home / ".config/herdr").mkdir(parents=True)
        (home / ".local/state").mkdir(parents=True)
        run_id = "wd-run"
        bdir = root / ".agents" / "sessions" / "runs" / run_id / "brain-a"
        (bdir / "posts").mkdir(parents=True)
        host_cache = root / "cache" / "brain-a"
        (host_cache / "engine-state").mkdir(parents=True)
        profile = root / "sandbox" / "brain-a.sb"
        leased = root / "work" / "a.txt"
        leased.parent.mkdir(parents=True)
        leased.write_text("hello", encoding="utf-8")
        brain_cfg = {
            "id": "brain-a",
            "pane_id": "p2",
            "host_cache": str(host_cache),
            "profile_path": str(profile),
            "write_set": ["work/a.txt"],
            "expected_leased_files": ["work/a.txt"],
            "home_dir": str(home),
        }
        return root, run_id, bdir, brain_cfg

    def test_healthy_and_broker_stop_untouched(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root, run_id, _, brain_cfg = self._setup_run(tmp)
            clock = FakeClock()
            pings, spawns = [], []
            wd = WD.ReferenceMonitorWatchdog(
                repo_root=root,
                run_id=run_id,
                brains=[brain_cfg],
                clock_fn=clock,
                pane_get_fn=lambda _: {"agent_status": "idle", "alive": True},
                pane_screen_fn=lambda _: "",
                ping_fn=lambda b, p: pings.append((b, p)),
                stop_fn=lambda _: None,
                is_alive_fn=lambda _: False,
                spawn_fn=lambda b, p, c: spawns.append(b),
            )
            rep = wd.poll_once()
            self.assertEqual(rep["brains"][0]["action"], "healthy")
            self.assertEqual(pings, [])
            self.assertEqual(spawns, [])

            # Intentional broker stop (budget/exchange_cap/stagnation) pauses repair
            for reason in ("budget", "exchange_cap", "stagnation"):
                (wd.monitor_dir / "doorbell-ledger.jsonl").write_text(
                    json.dumps({"event": "stop", "reason": reason}) + "\n", encoding="utf-8"
                )
                rep_stop = wd.poll_once()
                self.assertEqual(rep_stop["stopped_by_broker"], reason)
                self.assertEqual(rep_stop["brains"], [])

    def test_stall_ping_then_bounded_respawn_max_1_and_fresh_ready(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root, run_id, bdir, brain_cfg = self._setup_run(tmp)
            RC.write_checkpoint(
                bdir,
                repo_root=root,
                progress="step 1",
                leased_files=["work/a.txt"],
                next_step="step 2",
                mark_ready=True,
            )
            # Pre-stop READY post (wall-clock mtime in the past, distinct from monotonic clock domain — RT-M7)
            wall_clock = FakeClock(start=1700000000.0)
            pre_ready = bdir / "posts" / "0001-pre-ready.json"
            pre_ready.write_text(json.dumps({"status": "READY", "body": "old"}), encoding="utf-8")
            os.utime(pre_ready, (wall_clock() - 3600.0, wall_clock() - 3600.0))

            clock = FakeClock(start=1000.0)
            pings, stops, spawns = [], [], []
            alive_flag = {"v": True}

            def do_stop(b):
                stops.append(b)
                alive_flag["v"] = False

            wd = WD.ReferenceMonitorWatchdog(
                repo_root=root,
                run_id=run_id,
                brains=[brain_cfg],
                max_respawns=1,
                stall_timeout_seconds=60.0,
                ping_grace_seconds=20.0,
                clock_fn=clock,
                wall_clock_fn=wall_clock,
                pane_get_fn=lambda _: {"agent_status": "working", "alive": True},
                pane_screen_fn=lambda _: "reading spawn-team.sh: INC-0007 agy oauth guard",
                ping_fn=lambda b, p: pings.append(b),
                stop_fn=do_stop,
                is_alive_fn=lambda _: alive_flag["v"],
                spawn_fn=lambda b, prof, cp: spawns.append((b, str(prof))),
            )

            # RT-M8: Healthy working pane discussing INC-0007/oauth is NOT false-escalated
            clock.advance(30.0)
            self.assertEqual(wd.poll_once()["brains"][0]["action"], "working")
            self.assertEqual(pings, [])

            # Past stall timeout: 1 bounded idle_ping
            clock.advance(35.0)
            r1 = wd.poll_once()["brains"][0]
            self.assertEqual(r1["event"], "idle_ping")
            self.assertEqual(pings, ["brain-a"])
            self.assertEqual(spawns, [])

            # Past ping grace: bounded respawn (max_respawns=1) with unchanged write_set
            clock.advance(25.0)
            wall_clock.advance(90.0)
            r2 = wd.poll_once()["brains"][0]
            self.assertEqual(r2["event"], "respawned")
            self.assertEqual(r2["respawn_count"], 1)
            self.assertEqual(len(spawns), 1)
            self.assertFalse(wd.ready_confirmed["brain-a"], "pre-stop READY (1h older wall time) must be ignored")

            # Publish fresh post-start READY post (wall-clock mtime > respawn_started_wall)
            post_ready = bdir / "posts" / "0002-fresh-ready.json"
            post_ready.write_text(json.dumps({"status": "READY", "body": "fresh"}), encoding="utf-8")
            os.utime(post_ready, (wall_clock() + 5.0, wall_clock() + 5.0))
            wd.scan_monitor_posts()
            wd.scan_monitor_posts()  # dedupe check (RT-M7)
            self.assertTrue(wd.ready_confirmed["brain-a"])
            ready_logs = [
                json.loads(ln) for ln in wd.ledger_path.read_text(encoding="utf-8").splitlines()
                if json.loads(ln).get("event") == "fresh_ready_confirmed"
            ]
            self.assertEqual(len(ready_logs), 1, "fresh_ready_confirmed must log once per path")

            # Sync mtime progress, then stall again after max_respawns=1 -> escalate, zero second respawn
            clock.advance(10.0)
            wd.poll_once()
            clock.advance(65.0)
            wd.poll_once()  # ping
            clock.advance(25.0)
            r3 = wd.poll_once()["brains"][0]
            self.assertEqual(r3["event"], "escalate_owner")
            self.assertEqual(r3["reason"], "max_respawns_exhausted")
            self.assertEqual(len(spawns), 1)

    def test_non_recoverable_quota_rate_limit_eperm_and_missing_checkpoint_escalate(self) -> None:
        for screen_text in ("HTTP 429 Too Many Requests", "Error: quota exceeded", "sandbox_apply: Operation not permitted"):
            with tempfile.TemporaryDirectory() as tmp:
                root, run_id, _, brain_cfg = self._setup_run(tmp)
                spawns = []
                wd = WD.ReferenceMonitorWatchdog(
                    repo_root=root,
                    run_id=run_id,
                    brains=[brain_cfg],
                    clock_fn=FakeClock(),
                    pane_get_fn=lambda _: {"agent_status": "blocked", "alive": True},
                    pane_screen_fn=lambda _: screen_text,
                    ping_fn=lambda b, p: None,
                    stop_fn=lambda _: None,
                    is_alive_fn=lambda _: False,
                    spawn_fn=lambda b, p, c: spawns.append(b),
                )
                r = wd.poll_once()["brains"][0]
                self.assertEqual(r["event"], "escalate_owner", screen_text)
                self.assertIn("non_recoverable_fault", r["reason"])
                self.assertEqual(spawns, [])

        # Missing checkpoint.md escalates cleanly without takeover or respawn
        with tempfile.TemporaryDirectory() as tmp:
            root, run_id, _, brain_cfg = self._setup_run(tmp)
            spawns = []
            wd = WD.ReferenceMonitorWatchdog(
                repo_root=root,
                run_id=run_id,
                brains=[brain_cfg],
                clock_fn=FakeClock(),
                pane_get_fn=lambda _: {"agent_status": "dead", "alive": False},
                pane_screen_fn=lambda _: "",
                ping_fn=lambda b, p: None,
                stop_fn=lambda _: None,
                is_alive_fn=lambda _: False,
                spawn_fn=lambda b, p, c: spawns.append(b),
            )
            r = wd.poll_once()["brains"][0]
            self.assertEqual(r["event"], "escalate_owner")
            self.assertEqual(r["reason"], "missing_checkpoint")
            self.assertEqual(spawns, [])

    def test_monitor_auto_wakeup_on_target_monitor_posts_and_zero_legacy_terms(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root, run_id, bdir, brain_cfg = self._setup_run(tmp)
            wakeups = []
            wd = WD.ReferenceMonitorWatchdog(
                repo_root=root,
                run_id=run_id,
                brains=[brain_cfg],
                clock_fn=FakeClock(),
                pane_get_fn=lambda _: {"agent_status": "idle", "alive": True},
                pane_screen_fn=lambda _: "",
                notify_monitor_fn=lambda ev: wakeups.append(ev),
            )
            (bdir / "posts" / "0001-peer.json").write_text(
                json.dumps({"target": "brain-b", "status": "DONE", "body": "peer"}), encoding="utf-8"
            )
            (bdir / "posts" / "0002-mon.json").write_text(
                json.dumps({"target": "monitor", "status": "BLOCKED", "body": "need grant"}), encoding="utf-8"
            )
            wd.poll_once()
            self.assertEqual(len(wakeups), 1)
            self.assertEqual(wakeups[0]["author"], "brain-a")
            self.assertEqual(wakeups[0]["status"], "BLOCKED")
            # Second poll does not re-emit already seen monitor post
            wd.poll_once()
            self.assertEqual(len(wakeups), 1)

        src = WATCHDOG_PY.read_text(encoding="utf-8").lower()
        self.assertNotIn("supervisor", src)
        self.assertNotIn("def takeover", src)

    def test_herdr_timeout_caught_cleanly_rt_m10(self) -> None:
        import subprocess
        with tempfile.TemporaryDirectory() as tmp:
            root, run_id, _, brain_cfg = self._setup_run(tmp)
            def raise_timeout(_):
                raise subprocess.TimeoutExpired(cmd=["herdr"], timeout=15)
            wd = WD.ReferenceMonitorWatchdog(
                repo_root=root,
                run_id=run_id,
                brains=[brain_cfg],
                clock_fn=FakeClock(),
                pane_get_fn=raise_timeout,
                pane_screen_fn=lambda _: "",
            )
            rep = wd.poll_once()
            self.assertEqual(rep["brains"][0]["action"], "observe")
            self.assertEqual(rep["brains"][0]["status"], "unknown")

    def test_herdr_transport_subcommands_respawn_args_and_respawn_error_caught_rt_m9r_m10r(self) -> None:
        from unittest.mock import patch
        import subprocess
        # RT-M9r: _default_pane_screen calls `herdr pane read <pane> --lines 45`,
        # stop_fn calls `herdr pane close <old>`, spawn_fn calls `herdr pane split --cwd ...`
        # and runs the respawn command in the NEW pane ID, updating cfg["pane_id"].
        calls = []
        def fake_run(cmd, **kwargs):
            calls.append(cmd)
            if cmd[:3] == ["herdr", "pane", "split"]:
                return subprocess.CompletedProcess(
                    cmd, 0, stdout=json.dumps({"result": {"pane": {"pane_id": "p9"}}}), stderr=""
                )
            return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")

        brain_entry = {
            "id": "brain-a",
            "pane_id": "p2",
            "parent_pane_id": "p1",
            "engine": "omp",
            "model": "openai-codex/gpt-5",
            "host_cache": "/tmp/cache/brain-a",
            "brief_path": "/tmp/briefs/brain-a.md",
            "sbpl_floor": "0",
        }
        with patch.object(WD.subprocess, "run", side_effect=fake_run):
            WD._default_pane_screen("p2")
            stop_fn, _, spawn_fn = WD._make_herdr_transport([brain_entry], repo_root=pathlib.Path("/tmp/repo"), run_id="run-x")
            stop_fn("brain-a")
            sp_res = spawn_fn("brain-a", pathlib.Path("/tmp/sb/brain a.sb"), pathlib.Path("/tmp/cp.md"))

        self.assertEqual(calls[0], ["herdr", "pane", "read", "p2", "--lines", "45"])
        self.assertEqual(calls[1], ["herdr", "pane", "close", "p2"])
        self.assertEqual(calls[2][:3], ["herdr", "pane", "split"])
        self.assertIn("--cwd", calls[2])
        self.assertEqual(calls[3][:4], ["herdr", "pane", "run", "p9"])
        self.assertEqual(sp_res["pane_id"], "p9")
        self.assertEqual(brain_entry["pane_id"], "p9")
        spawn_cmd = calls[3][4]
        self.assertIn("env -u SSH_AUTH_SOCK", spawn_cmd)
        self.assertIn("TMPDIR=/tmp/cache/brain-a/tmp", spawn_cmd)
        self.assertIn("CARIK_PEER_RUN=run-x", spawn_cmd)
        self.assertIn("--model openai-codex/gpt-5", spawn_cmd)
        self.assertIn("--append-system-prompt /tmp/briefs/brain-a.md", spawn_cmd)
        self.assertIn("'/tmp/sb/brain a.sb'", spawn_cmd)

        # RT-M9r: Pre-spawn validation runs BEFORE stop_fn so unsafe write_set never destroys the pane
        with tempfile.TemporaryDirectory() as tmp:
            root, run_id, bdir, brain_cfg = self._setup_run(tmp)
            RC.write_checkpoint(bdir, repo_root=root, progress="s1", leased_files=["work/a.txt"], next_step="s2")
            brain_cfg["write_set"] = ["../outside.txt"]
            stops = []
            wd = WD.ReferenceMonitorWatchdog(
                repo_root=root,
                run_id=run_id,
                brains=[brain_cfg],
                clock_fn=FakeClock(),
                pane_get_fn=lambda _: {"agent_status": "blocked", "alive": True},
                pane_screen_fn=lambda _: "",
                stop_fn=lambda b: stops.append(b),
                is_alive_fn=lambda _: False,
                spawn_fn=lambda b, p, c: {"pane_id": "p9", "returncode": 0},
            )
            r = wd.poll_once()["brains"][0]
            self.assertEqual(r["event"], "escalate_owner")
            self.assertIn("respawn_failed:", r["reason"])
            self.assertEqual(stops, [], "stop_fn must NOT be called when pre-spawn validation fails")

        # RT-M9r: Non-zero spawn_result fails closed without logging respawned, and new pane_id is tracked on success
        with tempfile.TemporaryDirectory() as tmp:
            root, run_id, bdir, brain_cfg = self._setup_run(tmp)
            RC.write_checkpoint(bdir, repo_root=root, progress="s1", leased_files=["work/a.txt"], next_step="s2")
            wd_fail = WD.ReferenceMonitorWatchdog(
                repo_root=root,
                run_id=run_id,
                brains=[brain_cfg],
                clock_fn=FakeClock(),
                pane_get_fn=lambda _: {"agent_status": "blocked", "alive": True},
                pane_screen_fn=lambda _: "",
                stop_fn=lambda _: None,
                is_alive_fn=lambda _: False,
                spawn_fn=lambda b, p, c: {"pane_id": "", "returncode": 2, "error": "pane_split_failed"},
            )
            rf = wd_fail.poll_once()["brains"][0]
            self.assertEqual(rf["event"], "escalate_owner")
            self.assertIn("spawn_failed rc=2", rf["reason"])
            ledger_events = [json.loads(ln)["event"] for ln in wd_fail.ledger_path.read_text(encoding="utf-8").splitlines()]
            self.assertNotIn("respawned", ledger_events)

        with tempfile.TemporaryDirectory() as tmp:
            root, run_id, bdir, brain_cfg = self._setup_run(tmp)
            RC.write_checkpoint(bdir, repo_root=root, progress="s1", leased_files=["work/a.txt"], next_step="s2")
            seen_panes = []
            wd_ok = WD.ReferenceMonitorWatchdog(
                repo_root=root,
                run_id=run_id,
                brains=[brain_cfg],
                clock_fn=FakeClock(),
                pane_get_fn=lambda pid: seen_panes.append(pid) or ({"agent_status": "blocked", "alive": True} if pid == "p2" else {"agent_status": "idle", "alive": True}),
                pane_screen_fn=lambda _: "",
                stop_fn=lambda _: None,
                is_alive_fn=lambda _: False,
                spawn_fn=lambda b, p, c: {"pane_id": "p9", "returncode": 0},
            )
            ro = wd_ok.poll_once()["brains"][0]
            self.assertEqual(ro["event"], "respawned")
            self.assertEqual(ro["pane_id"], "p9")
            self.assertEqual(brain_cfg["pane_id"], "p9")
            # Next poll queries the NEW pane_id "p9"
            wd_ok.poll_once()
            self.assertEqual(seen_panes, ["p2", "p9"])

        # RT-M10r: RespawnError (e.g. pane still alive after stop) is caught and escalates cleanly
        with tempfile.TemporaryDirectory() as tmp:
            root, run_id, bdir, brain_cfg = self._setup_run(tmp)
            RC.write_checkpoint(
                bdir,
                repo_root=root,
                progress="step 1",
                leased_files=["work/a.txt"],
                next_step="step 2",
                mark_ready=True,
            )
            wd = WD.ReferenceMonitorWatchdog(
                repo_root=root,
                run_id=run_id,
                brains=[brain_cfg],
                clock_fn=FakeClock(),
                pane_get_fn=lambda _: {"agent_status": "blocked", "alive": True},
                pane_screen_fn=lambda _: "",
                stop_fn=lambda _: None,
                is_alive_fn=lambda _: True,  # forces RespawnError("process still alive after stop")
                spawn_fn=lambda b, p, c: None,
            )
            r = wd.poll_once()["brains"][0]
            self.assertEqual(r["event"], "escalate_owner")
            self.assertIn("respawn_failed:", r["reason"])
            self.assertEqual(wd.respawn_counts["brain-a"], 1)

    def test_watchdog_respawns_floor_agy_and_git_write_with_git_dirs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root, run_id, bdir, brain_cfg = self._setup_run(tmp)
            git_dir = root / ".git"
            (git_dir / "objects").mkdir(parents=True)
            brain_cfg.update(
                {
                    "engine": "agy",
                    "sbpl_floor": "1",
                    "git_write": True,
                    "git_dirs": [str(git_dir)],
                }
            )
            RC.write_checkpoint(bdir, repo_root=root, progress="s1", leased_files=["work/a.txt"], next_step="s2")
            wd = WD.ReferenceMonitorWatchdog(
                repo_root=root,
                run_id=run_id,
                brains=[brain_cfg],
                clock_fn=FakeClock(),
                pane_get_fn=lambda _: {"agent_status": "blocked", "alive": True},
                pane_screen_fn=lambda _: "",
                stop_fn=lambda _: None,
                is_alive_fn=lambda _: False,
                spawn_fn=lambda b, p, c: {"pane_id": "p9", "returncode": 0},
            )
            rep = wd.poll_once()["brains"][0]
            self.assertEqual(rep["event"], "respawned", rep)
            prof_text = pathlib.Path(brain_cfg["profile_path"]).read_text(encoding="utf-8")
            home = pathlib.Path(brain_cfg["home_dir"])
            self.assertIn(f'(allow file-read* (subpath "{home}/Library/Keychains"))', prof_text)
            self.assertIn(f'(allow file-write* (subpath "{home}/.gemini/antigravity-cli"))', prof_text)
            self.assertIn(f'(allow file-read* (literal "{home}/.config/gh/hosts.yml"))', prof_text)
            self.assertIn(f'(allow file-write* (subpath "{git_dir}/objects"))', prof_text)

    def test_watchdog_normalizes_false_git_write_string_and_rejects_invalid_bool_before_stop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root, run_id, bdir, brain_cfg = self._setup_run(tmp)
            brain_cfg.update({"engine": "omp", "sbpl_floor": "1", "git_write": "false"})
            RC.write_checkpoint(bdir, repo_root=root, progress="s1", leased_files=["work/a.txt"], next_step="s2")
            wd = WD.ReferenceMonitorWatchdog(
                repo_root=root,
                run_id=run_id,
                brains=[brain_cfg],
                clock_fn=FakeClock(),
                pane_get_fn=lambda _: {"agent_status": "blocked", "alive": True},
                pane_screen_fn=lambda _: "",
                stop_fn=lambda _: None,
                is_alive_fn=lambda _: False,
                spawn_fn=lambda b, p, c: {"pane_id": "p9", "returncode": 0},
            )
            rep = wd.poll_once()["brains"][0]
            self.assertEqual(rep["event"], "respawned", rep)
            prof_text = pathlib.Path(brain_cfg["profile_path"]).read_text(encoding="utf-8")
            home = pathlib.Path(brain_cfg["home_dir"])
            self.assertNotIn(f'(allow file-read* (subpath "{home}/Library/Keychains"))', prof_text)
            self.assertNotIn(".config/gh/hosts.yml", prof_text)

        # Invalid git_write string must escalate BEFORE calling stop_fn
        with tempfile.TemporaryDirectory() as tmp:
            root, run_id, bdir, brain_cfg = self._setup_run(tmp)
            brain_cfg.update({"engine": "omp", "sbpl_floor": "1", "git_write": "maybe"})
            RC.write_checkpoint(bdir, repo_root=root, progress="s1", leased_files=["work/a.txt"], next_step="s2")
            stops = []
            wd_bad = WD.ReferenceMonitorWatchdog(
                repo_root=root,
                run_id=run_id,
                brains=[brain_cfg],
                clock_fn=FakeClock(),
                pane_get_fn=lambda _: {"agent_status": "blocked", "alive": True},
                pane_screen_fn=lambda _: "",
                stop_fn=lambda b: stops.append(b),
                is_alive_fn=lambda _: False,
                spawn_fn=lambda b, p, c: {"pane_id": "p9", "returncode": 0},
            )
            rep_bad = wd_bad.poll_once()["brains"][0]
            self.assertEqual(rep_bad["event"], "escalate_owner")
            self.assertIn("invalid boolean for git_write", rep_bad["reason"])
            self.assertEqual(stops, [], "stop_fn must NOT be called when git_write is invalid")

    def test_build_respawn_command_sbpl_floor_bool_and_string_parity(self) -> None:
        base_cfg = {
            "engine": "omp",
            "host_cache": "/tmp/cache/brain-a",
            "brief_path": "/tmp/briefs/brain-a.md",
            "model": "openai-codex/gpt-5",
        }
        prof = pathlib.Path("/tmp/sb/brain-a.sb")
        cmd_str_1 = WD._build_respawn_command({**base_cfg, "sbpl_floor": "1"}, prof)
        cmd_bool_true = WD._build_respawn_command({**base_cfg, "sbpl_floor": True}, prof)
        cmd_int_1 = WD._build_respawn_command({**base_cfg, "sbpl_floor": 1}, prof)
        self.assertEqual(cmd_bool_true, cmd_str_1)
        self.assertEqual(cmd_int_1, cmd_str_1)
        self.assertIn("PI_CODING_AGENT_DIR=/tmp/cache/brain-a/engine-state/omp", cmd_bool_true)
        self.assertIn("XDG_STATE_HOME=/tmp/cache/brain-a/engine-state/state", cmd_bool_true)
        self.assertIn("XDG_CACHE_HOME=/tmp/cache/brain-a/engine-state/cache", cmd_bool_true)

        cmd_str_0 = WD._build_respawn_command({**base_cfg, "sbpl_floor": "0"}, prof)
        cmd_bool_false = WD._build_respawn_command({**base_cfg, "sbpl_floor": False}, prof)
        self.assertEqual(cmd_bool_false, cmd_str_0)
        self.assertNotIn("PI_CODING_AGENT_DIR=", cmd_bool_false)

        with self.assertRaises(WD.RC.RespawnError):
            WD._build_respawn_command({**base_cfg, "sbpl_floor": "invalid"}, prof)


class TestWatchdogPaneMapDiscovery(unittest.TestCase):
    def _make_fixture(self, tmp: str, *, run_id: str = "cvp-test"):
        root = pathlib.Path(tmp).resolve()
        state_dir = root / ".agents" / "sessions" / "runs" / run_id / "state"
        state_dir.mkdir(parents=True)
        for bid in (f"{run_id}-worker", f"{run_id}-scout"):
            (root / ".agents" / "sessions" / "runs" / run_id / bid / "posts").mkdir(parents=True)
        pane_map = state_dir / "pane-map.md"
        pane_map.write_text(
            f"# {run_id} pane map\n\n"
            f"Generated by spawn-team.sh on 2026-12-13 22:00:00. Anchor pane: `p0`. cwd: `{root}`. Roster: `roster.json`.\n\n"
            "| Brain | Pane | Engine | Model | Scoped Skills | Write boundary | Launch check | Handshake |\n"
            "|---|---|---|---|---|---|---|---|\n"
            f"| {run_id}-worker | p1 | agy | gemini | brave | scripts/ | verified | pending |\n"
            f"| {run_id}-scout | p2 | omp | gpt-5 | brave | read-only | not_ready:git_write_denied | pending |\n",
            encoding="utf-8",
        )
        roster = state_dir / "roster.json"
        roster.write_text(
            json.dumps(
                {
                    "prefix": run_id,
                    "state_dir": f".agents/sessions/runs/{run_id}/state",
                    "brains": [
                        {"id": "worker", "engine": "agy"},
                        {"id": "scout", "engine": "omp"},
                    ],
                }
            ),
            encoding="utf-8",
        )
        return root, run_id, pane_map, roster

    def test_discovery_mode_skips_not_verified_and_zero_repair_actions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root, run_id, pane_map, roster = self._make_fixture(tmp)
            verified, skipped = WD.load_discovery_brains(
                repo_root=root,
                run_id=run_id,
                pane_map_path=pane_map,
                roster_path=roster,
            )
            self.assertEqual(len(verified), 1)
            self.assertEqual(verified[0]["id"], f"{run_id}-worker")
            self.assertEqual(verified[0]["pane_id"], "p1")
            self.assertEqual(verified[0]["engine"], "agy")
            self.assertEqual(skipped, [{"id": f"{run_id}-scout", "launch_check": "not_ready:git_write_denied"}])

            # Discovery mode: MONITOR_WAKEUP works, stall & dead escalate to owner with ZERO ping/stop/spawn
            clock = FakeClock(start=1000.0)
            pings, stops, spawns, wakeups = [], [], [], []
            wd = WD.ReferenceMonitorWatchdog(
                repo_root=root,
                run_id=run_id,
                brains=verified,
                clock_fn=clock,
                stall_timeout_seconds=30.0,
                pane_get_fn=lambda _: {"agent_status": "working", "alive": True},
                pane_screen_fn=lambda _: "",
                ping_fn=lambda b, p: pings.append((b, p)),
                stop_fn=lambda b: stops.append(b),
                is_alive_fn=lambda _: False,
                spawn_fn=lambda b, p, c: spawns.append(b),
                notify_monitor_fn=lambda ev: wakeups.append(ev),
                discovery_only=True,
            )
            post_path = root / ".agents" / "sessions" / "runs" / run_id / f"{run_id}-worker" / "posts" / "001-hi.json"
            post_path.write_text(json.dumps({"target": "monitor", "status": "DONE", "body": "done"}), encoding="utf-8")

            # First poll detects MONITOR_WAKEUP and records the new file mtime as progress
            rep0 = wd.poll_once()
            self.assertEqual(len(wakeups), 1)
            self.assertEqual(rep0["brains"][0]["action"], "working")

            # Advance clock past stall_timeout without new file activity -> escalate without ping/stop/spawn
            clock.advance(40.0)
            rep = wd.poll_once()
            self.assertEqual(rep["brains"][0]["event"], "escalate_owner")
            self.assertEqual(rep["brains"][0]["reason"], "discovery_mode_stall_repair_required")
            self.assertEqual(pings, [])
            self.assertEqual(stops, [])
            self.assertEqual(spawns, [])

    def test_cli_discovery_mode_and_strict_validation_errors(self) -> None:
        import subprocess
        import sys

        with tempfile.TemporaryDirectory() as tmp:
            root, run_id, pane_map, roster = self._make_fixture(tmp)

            # Valid discovery --once invocation (exits 0 with JSON report and startup mode on stderr)
            res = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(WATCHDOG_PY),
                    run_id,
                    "--repo-root",
                    str(root),
                    "--pane-map",
                    str(pane_map),
                    "--roster",
                    str(roster),
                    "--once",
                ],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("mode=discovery", res.stderr)
            self.assertIn(f"skipped non-verified brain {run_id}-scout", res.stderr)
            report = json.loads(res.stdout.strip())
            self.assertEqual(len(report["brains"]), 1)

            # --roster combined with --brains-json rejected with exit 2
            brains_json = root / "brains.json"
            brains_json.write_text("[]", encoding="utf-8")
            res_mix = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(WATCHDOG_PY),
                    run_id,
                    "--repo-root",
                    str(root),
                    "--brains-json",
                    str(brains_json),
                    "--roster",
                    str(roster),
                    "--once",
                ],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            self.assertEqual(res_mix.returncode, 2)

            # Symlink pane-map rejected before creating monitor dir
            bad_root = root / "isolated"
            bad_root.mkdir()
            sym_map = bad_root / "pane-map.md"
            os.symlink(pane_map, sym_map)
            res_sym = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(WATCHDOG_PY),
                    run_id,
                    "--repo-root",
                    str(bad_root),
                    "--pane-map",
                    str(sym_map),
                    "--once",
                ],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            self.assertEqual(res_sym.returncode, 2)
            self.assertFalse((bad_root / ".agents" / "sessions" / "runs" / run_id / "monitor").exists())

            # Roster engine mismatch rejected
            bad_roster = root / ".agents" / "sessions" / "runs" / run_id / "state" / "bad-roster.json"
            bad_roster.write_text(
                json.dumps(
                    {
                        "prefix": run_id,
                        "state_dir": f".agents/sessions/runs/{run_id}/state",
                        "brains": [
                            {"id": "worker", "engine": "omp"},  # mismatch: map has agy
                            {"id": "scout", "engine": "omp"},
                        ],
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                WD.load_discovery_brains(
                    repo_root=root,
                    run_id=run_id,
                    pane_map_path=pane_map,
                    roster_path=bad_roster,
                )

            # Zero verified peers rejected
            none_map = root / ".agents" / "sessions" / "runs" / run_id / "state" / "none-map.md"
            none_map.write_text(
                f"# {run_id} pane map\n\n"
                "| Brain | Pane | Engine | Model | Scoped Skills | Write boundary | Launch check | Handshake |\n"
                "|---|---|---|---|---|---|---|---|\n"
                f"| {run_id}-worker | p1 | agy | gemini | brave | scripts/ | start_failed | pending |\n",
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                WD.load_discovery_brains(
                    repo_root=root,
                    run_id=run_id,
                    pane_map_path=none_map,
                )


if __name__ == "__main__":
    unittest.main()
