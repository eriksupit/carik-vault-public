"""Reproducible unsandboxed real-Herdr live acceptance test for monitor-daemon.py (DEBT-0002 MED-3 / T3).

Skips when invoked inside a macOS Seatbelt sandbox or outside Herdr (HERDR_ENV != 1).
Run unsandboxed from a Herdr owner shell with:
    python3 -B -m unittest -v .agents/skills/pane-management/tests/test_monitor_daemon_live.py
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import pathlib
import platform
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[4]
SCRIPTS_DIR = REPO_ROOT / ".agents" / "skills" / "pane-management" / "scripts"
SBPL_SH = SCRIPTS_DIR / "sbpl-profile.sh"
MONITOR_PY = SCRIPTS_DIR / "reference-monitor.py"
DAEMON_PY = SCRIPTS_DIR / "monitor-daemon.py"


def _live_herdr_unavailable() -> bool:
    if platform.system() != "Darwin":
        return True
    if os.environ.get("HERDR_ENV") != "1" or not shutil.which("herdr"):
        return True
    res = subprocess.run(
        ["sandbox-exec", "-p", "(version 1)(allow default)", "/usr/bin/true"],
        capture_output=True,
        check=False,
    )
    return res.returncode != 0


def _load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS_DIR / filename)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


RM = _load("live_rm_mod", "reference-monitor.py")
MD = _load("live_md_mod", "monitor-daemon.py")
RL = _load("live_rl_mod", "rec-ledger.py")
RC = _load("live_rc_mod", "respawn-controller.py")
CG = _load("live_cg_mod", "closure-gate.py")


def _write_json(path: pathlib.Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _wait_until(predicate, *, timeout: float = 15.0, interval: float = 0.25) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return bool(predicate())


@unittest.skipIf(
    _live_herdr_unavailable(),
    "macOS unsandboxed Herdr environment (HERDR_ENV=1 + herdr CLI) required",
)
class TestMonitorDaemonLive(unittest.TestCase):
    def test_real_herdr_six_stage_monitor_daemon_lifecycle(self) -> None:
        created_panes: list[str] = []
        daemon_procs: list[subprocess.Popen[str]] = []
        anchor_pane = os.environ.get("HERDR_PANE_ID", "")

        def _cleanup_all() -> None:
            for proc in daemon_procs:
                if proc.poll() is None:
                    try:
                        proc.terminate()
                        proc.wait(timeout=5)
                    except Exception:
                        try:
                            proc.kill()
                            proc.wait(timeout=2)
                        except Exception:
                            pass
                for stream in (proc.stdout, proc.stderr):
                    if stream is not None:
                        try:
                            stream.close()
                        except Exception:
                            pass
            for pid in reversed(created_panes):
                subprocess.run(["herdr", "pane", "close", pid], capture_output=True, text=True, timeout=10, check=False)

        self.addCleanup(_cleanup_all)

        with tempfile.TemporaryDirectory() as tmp:
            repo = pathlib.Path(tmp).resolve() / "factory-live"
            repo.mkdir()
            for sub in ("work/build/app", "work/b", "work/c"):
                (repo / sub).mkdir(parents=True)
            cache_home = pathlib.Path(tmp).resolve() / "cache-home"
            cache_home.mkdir()

            run_id = "live-debt2"
            brains = [f"{run_id}-a", f"{run_id}-b", f"{run_id}-c"]
            for b in brains:
                (repo / ".agents" / "sessions" / "runs" / run_id / b / "posts").mkdir(parents=True, exist_ok=True)
                (cache_home / "carik-runs" / run_id / b).mkdir(parents=True, exist_ok=True)
                (cache_home / "carik-runs" / run_id / b / "state.tmp").write_text("x\n", encoding="utf-8")

            # Spawn 3 real Herdr panes running sandbox-exec profiles with PM_DENY_HERDR_SOCK=1
            pane_ids: dict[str, str] = {}
            profiles: dict[str, pathlib.Path] = {}
            work_dirs = {
                f"{run_id}-a": repo / "work" / "build" / "app",
                f"{run_id}-b": repo / "work" / "b",
                f"{run_id}-c": repo / "work" / "c",
            }
            for b in brains:
                split_cmd = ["herdr", "pane", "split"]
                if anchor_pane:
                    split_cmd.extend(["--pane", anchor_pane])
                split_cmd.extend(["--direction", "right", "--ratio", "0.5", "--cwd", str(repo), "--no-focus"])
                sp = subprocess.run(split_cmd, capture_output=True, text=True, timeout=15, check=True)
                pid = json.loads(sp.stdout)["result"]["pane"]["pane_id"]
                created_panes.append(pid)
                pane_ids[b] = pid
                subprocess.run(["herdr", "pane", "rename", pid, b], capture_output=True, text=True, timeout=10, check=True)

                prof = repo / ".agents" / "sessions" / "runs" / run_id / b / f"{b}.sb"
                sb = subprocess.run(
                    [
                        "/bin/bash", str(SBPL_SH),
                        "--cwd", str(repo),
                        "--git-write", "0",
                        "--run-dir", str(repo / ".agents" / "sessions" / "runs" / run_id / b),
                        "--host-cache", str(cache_home / "carik-runs" / run_id / b),
                        "--write", str(work_dirs[b]),
                        "--deny-herdr-sock", "1",
                    ],
                    capture_output=True, text=True, timeout=15, check=True,
                )
                prof.write_text(sb.stdout, encoding="utf-8")
                profiles[b] = prof
                subprocess.run(
                    ["herdr", "pane", "run", pid, f"sandbox-exec -f '{prof}' /bin/sh"],
                    capture_output=True, text=True, timeout=15, check=True,
                )

            # Verify Seatbelt profile denies Herdr socket inside sandbox (PM_DENY_HERDR_SOCK=1)
            sock_probe = subprocess.run(
                ["sandbox-exec", "-f", str(profiles[f"{run_id}-a"]), "herdr", "pane", "list"],
                capture_output=True, text=True, timeout=15, check=False,
            )
            self.assertNotEqual(sock_probe.returncode, 0, "Herdr socket unexpectedly accessible inside sandbox")

            # Write real pane-map.md
            pane_map_path = repo / ".agents" / "sessions" / "runs" / run_id / "pane-map.md"
            pane_map_lines = ["| Brain | Pane |", "| --- | --- |"]
            for b in brains:
                pane_map_lines.append(f"| {b} | {pane_ids[b]} |")
            pane_map_path.write_text("\n".join(pane_map_lines) + "\n", encoding="utf-8")

            roster = {
                "prefix": run_id,
                "monitor": {"write": []},
                "brains": [
                    {"id": "a", "engine": "omp", "skills": ["brave"], "objective": "A", "write": ["work/build/app/"], "effects": []},
                    {"id": "b", "engine": "pi", "skills": ["brave"], "objective": "B", "write": ["work/b/"], "effects": []},
                    {"id": "c", "engine": "agy", "skills": ["brave"], "objective": "C", "write": ["work/c/"], "effects": []},
                ],
            }
            contract = {
                "objective": "Real-Herdr 6-stage DEBT-0002 acceptance",
                "completion_condition": "All 6 stages pass with real Herdr panes and daemon subprocess",
                "evaluator": {"kind": "non-author-brain", "check": "All ledger assertions pass"},
                "out_of_scope": "External repos",
                "ultimate_goal": "Verified Tier 1 monitor-daemon orchestration",
                "write_envelope": ["work/build/app/**", "work/b/**", "work/c/**"],
                "max_expansions": 5,
                "budget": {"posts": 48, "max_rounds": 8, "max_wall_seconds": 3600},
                "purpose": "Real-Herdr live acceptance test",
                "material_decisions": ["Single CLI approval channel via reference-monitor.py"],
                "target_paths": ["work/build/app/probe.md", "work/b/out.txt", "work/c/out.txt"],
                "git_delivery": "local_only",
            }
            roster_file = repo / "roster.json"
            contract_file = repo / "contract.json"
            _write_json(roster_file, roster)
            _write_json(contract_file, contract)
            csha = hashlib.sha256(RM.canonical_payload_bytes(contract)).hexdigest()

            env = {**os.environ, "PM_DENY_HERDR_SOCK": "1"}
            env.pop("PM_INSIDE_SANDBOX", None)

            monitor_dir = repo / ".agents" / "sessions" / "runs" / run_id / "monitor"
            req_a = repo / ".agents" / "sessions" / "runs" / run_id / f"{run_id}-a" / "requests"
            req_b = repo / ".agents" / "sessions" / "runs" / run_id / f"{run_id}-b" / "requests"
            req_c = repo / ".agents" / "sessions" / "runs" / run_id / f"{run_id}-c" / "requests"

            # Stage 1: Start real monitor-daemon.py subprocess BEFORE Goal Contract approval;
            # submit dispatch request -> must be refused (0 completed dispatch receipts).
            _write_json(req_a / "01-dispatch.json", {
                "kind": "dispatch", "dispatch_kind": "implement", "target_brain": f"{run_id}-b",
            })
            proc1 = subprocess.Popen(
                [
                    sys.executable, "-B", str(DAEMON_PY),
                    "--repo-root", str(repo), "--run-id", run_id,
                    "--roster", str(roster_file), "--pane-map", str(pane_map_path),
                    "--cache-home", str(cache_home), "--poll-interval", "0.2",
                ],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env,
            )
            daemon_procs.append(proc1)
            self.assertTrue(
                _wait_until(lambda: any(r.get("event") == "dispatch_refused" for r in MD._read_jsonl(monitor_dir / "daemon-events.jsonl"))),
                "Stage 1: daemon did not refuse dispatch before Goal Contract approval",
            )
            self.assertEqual(
                [r for r in MD._read_jsonl(monitor_dir / "daemon-receipts.jsonl") if r.get("event") == "completed"],
                [],
            )

            # Stage 2: Owner-approve Goal Contract + phase_permit via single CLI channel (reference-monitor.py)
            subprocess.run(
                [
                    sys.executable, "-B", str(MONITOR_PY),
                    "--repo-root", str(repo), "--run-id", run_id,
                    "--contract", str(contract_file), "--approve-sha", csha,
                ],
                capture_output=True, text=True, env=env, check=True,
            )
            psha = hashlib.sha256(
                RM.canonical_payload_bytes({"run_id": run_id, "phase": "implement", "contract_sha256": csha})
            ).hexdigest()
            subprocess.run(
                [
                    sys.executable, "-B", str(MONITOR_PY),
                    "--repo-root", str(repo), "--run-id", run_id,
                    "--contract", str(contract_file), "--phase-permit", "implement", "--approve-sha", psha,
                ],
                capture_output=True, text=True, env=env, check=True,
            )

            # Submit fresh post-permit dispatch request and assert exactly ONE terminal receipt across ticks
            _write_json(req_a / "02-dispatch-permitted.json", {
                "kind": "dispatch", "dispatch_kind": "implement", "target_brain": f"{run_id}-b",
            })

            def _permitted_dispatch_terminal_receipts() -> list[dict]:
                return [
                    r for r in MD._read_jsonl(monitor_dir / "daemon-receipts.jsonl")
                    if str(r.get("request_id") or "").startswith(f"{run_id}-a:02-dispatch-permitted.json:")
                    and r.get("event") in ("completed", "refused")
                ]

            self.assertTrue(
                _wait_until(lambda: len(_permitted_dispatch_terminal_receipts()) >= 1, timeout=20.0),
                "Stage 2: permitted dispatch did not record a terminal receipt after phase_permit approval",
            )
            time.sleep(0.6)  # allow multiple subsequent 0.2s ticks
            disp_receipts = _permitted_dispatch_terminal_receipts()
            self.assertEqual(len(disp_receipts), 1, f"Stage 2: expected exactly 1 dispatch receipt, got {disp_receipts}")
            if disp_receipts[0].get("event") == "refused":
                self.assertTrue(
                    str(disp_receipts[0].get("reason") or "").startswith("send_prompt_rc="),
                    f"Stage 2: unexpected refusal reason for permitted dispatch: {disp_receipts[0]}",
                )

            # Stage 3: REC-1 created by A, B requests update, C provides assigned digest-bound PASS -> daemon updates REC-1
            ledger = RL.RecLedger(repo, run_id)
            ledger.record_position("REC-1", f"{run_id}-a", "pos-1", "initial")
            ev_rel = f".agents/sessions/runs/{run_id}/{run_id}-b/proof.txt"
            (repo / ev_rel).write_text("verified live evidence\n", encoding="utf-8")
            _write_json(req_b / "01-rec-upd.json", {
                "kind": "rec_update", "decision_key": "REC-1",
                "new_position": "pos-2", "rationale": "live evidence",
                "new_evidence": [ev_rel], "signer_brain": f"{run_id}-c",
                "countersign_path": "posts/001-rec-pass.json",
            })
            time.sleep(0.5)
            self.assertEqual([r for r in ledger.show("REC-1") if "position" in r][-1]["position"], "pos-1")

            assign = ledger.assign_blind_signer(
                "REC-1", brains, [f"{run_id}-a", f"{run_id}-b"],
                updater_brain=f"{run_id}-b", new_position="pos-2", new_evidence=[ev_rel],
            )
            c_rec_post = repo / ".agents" / "sessions" / "runs" / run_id / f"{run_id}-c" / "posts" / "001-rec-pass.json"
            _write_json(c_rec_post, {"verdict": "PASS", "proposal_sha256": assign["packet"]["proposal_sha256"], "reason": "ok"})
            self.assertTrue(
                _wait_until(lambda: [r for r in ledger.show("REC-1") if "position" in r][-1]["position"] == "pos-2"),
                "Stage 3: daemon did not apply REC-1 update after assigned independent signer PASS",
            )

            # Stage 4: Real SIGTERM to monitor-daemon.py subprocess -> exits 0, releases .daemon.lock, NO terminal.flag
            proc1.send_signal(signal.SIGTERM)
            rc1 = proc1.wait(timeout=10)
            self.assertEqual(rc1, 0, f"Stage 4: daemon SIGTERM exit={rc1}, stderr={proc1.stderr.read() if proc1.stderr else ''}")
            self.assertFalse((monitor_dir / "terminal.flag").exists(), "SIGTERM must NEVER write terminal.flag")

            # Stage 4b: Real-Herdr bounded repair (--brains-json for live-c) with valid checkpoint + real sbpl profile
            run_c = repo / ".agents" / "sessions" / "runs" / run_id / f"{run_id}-c"
            host_cache_c = cache_home / "carik-runs" / run_id / f"{run_id}-c"
            (host_cache_c / "tmp").mkdir(parents=True, exist_ok=True)
            RC.write_checkpoint(
                run_c,
                repo_root=repo,
                progress="checkpoint before live fault",
                leased_files=[],
                next_step="resume",
                mark_ready=True,
            )
            brains_json_path = repo / "brains-repair.json"
            _write_json(brains_json_path, [{
                "id": f"{run_id}-c",
                "pane_id": pane_ids[f"{run_id}-c"],
                "parent_pane_id": anchor_pane,
                "engine": "/bin/sh",
                "run_dir": str(run_c),
                "host_cache": str(host_cache_c),
                "profile_path": str(profiles[f"{run_id}-c"]),
                "write_set": ["work/c/"],
                "git_write": False,
                "deny_herdr_sock": "1",
            }])

            proc_rep1 = subprocess.Popen(
                [
                    sys.executable, "-B", str(DAEMON_PY),
                    "--repo-root", str(repo), "--run-id", run_id,
                    "--roster", str(roster_file), "--contract", str(contract_file),
                    "--pane-map", str(pane_map_path), "--cache-home", str(cache_home),
                    "--brains-json", str(brains_json_path), "--max-respawns", "1",
                    "--poll-interval", "0.2",
                ],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env,
            )
            daemon_procs.append(proc_rep1)

            # Kill live-c's real Herdr pane -> assert 1 repair_reserved + 1 respawned + new live Herdr pane
            subprocess.run(["herdr", "pane", "close", pane_ids[f"{run_id}-c"]], capture_output=True, text=True, timeout=10, check=True)
            self.assertTrue(
                _wait_until(
                    lambda: any(
                        r.get("event") == "respawned" and r.get("brain") == f"{run_id}-c"
                        for r in MD._read_jsonl(monitor_dir / "watchdog-ledger.jsonl")
                    ),
                    timeout=25.0,
                ),
                "Stage 4b: daemon did not respawn live-c after real Herdr pane close",
            )
            wd_rows1 = MD._read_jsonl(monitor_dir / "watchdog-ledger.jsonl")
            respawned_rows = [r for r in wd_rows1 if r.get("event") == "respawned" and r.get("brain") == f"{run_id}-c"]
            self.assertEqual(len(respawned_rows), 1)
            new_c_pane = str(respawned_rows[0].get("pane_id") or "")
            self.assertTrue(new_c_pane and new_c_pane != pane_ids[f"{run_id}-c"], f"expected new pane_id, got {new_c_pane!r}")
            created_panes.append(new_c_pane)
            pane_ids[f"{run_id}-c"] = new_c_pane

            # Verify new respawned pane is genuinely live in Herdr
            pg_new = subprocess.run(["herdr", "pane", "get", new_c_pane], capture_output=True, text=True, timeout=10, check=False)
            self.assertEqual(pg_new.returncode, 0, f"respawned pane {new_c_pane} not live: {pg_new.stderr}")
            res_rows1 = [r for r in MD._read_jsonl(monitor_dir / "repair-reservations.jsonl") if r.get("event") == "repair_reserved"]
            self.assertEqual(len(res_rows1), 1)

            # SIGTERM & restart daemon with updated pane_id -> close respawned pane -> assert escalate_owner & NO 2nd repair_reserved
            proc_rep1.send_signal(signal.SIGTERM)
            self.assertEqual(proc_rep1.wait(timeout=10), 0)
            self.assertFalse((monitor_dir / "terminal.flag").exists())

            # Update pane-map.md and brains-repair.json with the respawned pane_id so Stage 4b+6 track the new pane
            pane_map_path.write_text(
                "\n".join(["| Brain | Pane |", "| --- | --- |"] + [f"| {b} | {pane_ids[b]} |" for b in brains]) + "\n",
                encoding="utf-8",
            )
            _write_json(brains_json_path, [{
                "id": f"{run_id}-c",
                "pane_id": new_c_pane,
                "parent_pane_id": anchor_pane,
                "engine": "/bin/sh",
                "run_dir": str(run_c),
                "host_cache": str(host_cache_c),
                "profile_path": str(profiles[f"{run_id}-c"]),
                "write_set": ["work/c/"],
                "git_write": False,
                "deny_herdr_sock": "1",
            }])

            proc2 = subprocess.Popen(
                [
                    sys.executable, "-B", str(DAEMON_PY),
                    "--repo-root", str(repo), "--run-id", run_id,
                    "--roster", str(roster_file), "--contract", str(contract_file),
                    "--pane-map", str(pane_map_path), "--cache-home", str(cache_home),
                    "--brains-json", str(brains_json_path), "--max-respawns", "1",
                    "--poll-interval", "0.2",
                ],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env,
            )
            daemon_procs.append(proc2)

            # Close respawned live-c pane -> 2nd fault must escalate_owner with NO second repair_reserved row
            subprocess.run(["herdr", "pane", "close", new_c_pane], capture_output=True, text=True, timeout=10, check=True)
            self.assertTrue(
                _wait_until(
                    lambda: any(
                        r.get("event") == "escalate_owner" and r.get("brain") == f"{run_id}-c"
                        for r in MD._read_jsonl(monitor_dir / "watchdog-ledger.jsonl")
                    ),
                    timeout=15.0,
                ),
                "Stage 4b: second fault on restarted daemon did not record escalate_owner",
            )
            res_rows2 = [r for r in MD._read_jsonl(monitor_dir / "repair-reservations.jsonl") if r.get("event") == "repair_reserved"]
            self.assertEqual(len(res_rows2), 1, "Stage 4b: restarted daemon violated max_respawns=1 cap")

            # Stage 5: Real DONE closure for R2 brain live-a with monitor-assigned evaluator live-b countersign
            dod_file = repo / "work" / "build" / "app" / "probe.md"
            dod_file.write_text("# deliverable\n", encoding="utf-8")
            sub_a = {"state": "DONE", "dod_paths": ["work/build/app/probe.md"]}
            dod_hashes = {"work/build/app/probe.md": hashlib.sha256(dod_file.read_bytes()).hexdigest()}
            sub_digest = CG.submission_digest(run_id, f"{run_id}-a", sub_a, dod_hashes)

            # Monitor-assigned evaluator for live-a is live-b (first sorted non-author)
            b_cs = repo / ".agents" / "sessions" / "runs" / run_id / f"{run_id}-b" / "posts" / "001-cs-a.json"
            _write_json(b_cs, {"verdict": "PASS", "submission_sha256": sub_digest, "author": f"{run_id}-a"})

            # Submit close while live-a's real Herdr pane is STILL ALIVE -> must be refused
            _write_json(req_a / "90-close-done.json", {
                "kind": "close", "process_exited": True, "submission": sub_a,
            })
            self.assertTrue(
                _wait_until(lambda: any(r.get("event") == "refused" and r.get("author") == f"{run_id}-a" for r in MD._read_jsonl(monitor_dir / "closure-ledger.jsonl"))),
                "Stage 5: premature DONE close while Herdr pane alive was not refused",
            )
            self.assertFalse((monitor_dir / "terminal.flag").exists())

            # Close live-a's real Herdr pane -> daemon observes alive=False via herdr pane get -> closes DONE & wipes cache
            subprocess.run(["herdr", "pane", "close", pane_ids[f"{run_id}-a"]], capture_output=True, text=True, timeout=10, check=True)
            self.assertTrue(
                _wait_until(lambda: any(r.get("event") == "terminal" and r.get("author") == f"{run_id}-a" and r.get("state") == "DONE" for r in MD._read_jsonl(monitor_dir / "closure-ledger.jsonl"))),
                "Stage 5: daemon did not close live-a as DONE after real Herdr pane exit",
            )
            self.assertFalse((cache_home / "carik-runs" / run_id / f"{run_id}-a").exists())
            self.assertFalse((monitor_dir / "terminal.flag").exists(), "terminal.flag must stay absent while live-b/c remain open")

            # Stage 6: Close remaining real Herdr pane live-b (live-c already closed in Stage 4b) -> full-roster terminal.flag & exit 0
            subprocess.run(["herdr", "pane", "close", pane_ids[f"{run_id}-b"]], capture_output=True, text=True, timeout=10, check=True)
            for b, rdir in ((f"{run_id}-b", req_b), (f"{run_id}-c", req_c)):
                _write_json(rdir / "99-close.json", {"kind": "close", "submission": {"state": "ABANDONED"}})

            self.assertTrue(
                _wait_until(lambda: (monitor_dir / "terminal.flag").is_file(), timeout=20.0),
                "Stage 6: terminal.flag was not published after full registered roster closed",
            )
            rc2 = proc2.wait(timeout=10)
            self.assertEqual(rc2, 0, f"Stage 6: daemon did not exit 0 on terminal.flag (rc={rc2})")
            for b in brains:
                self.assertFalse((cache_home / "carik-runs" / run_id / b).exists())


if __name__ == "__main__":
    unittest.main()
