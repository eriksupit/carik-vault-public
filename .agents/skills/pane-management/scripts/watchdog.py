#!/usr/bin/env python3
"""Permanent Reference Monitor watchdog for Tier 1 Peer-Brains runs (Package P4).

Monitors peer-brain panes via status/screen inspection and post activity, detects
token/quota exhaustion, rate limits, and stalls, enforces bounded
repair-without-takeover (max_respawns=1 via respawn-controller.py, zero takeover
branch), and emits monitor auto-wakeup events on `target == "monitor"` posts
alongside doorbell-broker.py.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import pathlib
import re
import shlex
import subprocess
import sys
import time
from typing import Any, Callable

SCRIPTS_DIR = pathlib.Path(__file__).resolve().parent
RESPAWN_CONTROLLER_PY = SCRIPTS_DIR / "respawn-controller.py"
HERDR_HELPERS_PY = SCRIPTS_DIR / "herdr_helpers.py"

HEALTHY_STATUSES = frozenset({"idle", "done"})
INTENTIONAL_BROKER_STOPS = frozenset({"budget", "exchange_cap", "stagnation"})
# RT-M8: Anchored error-banner patterns evaluated ONLY on blocked/dead panes (never healthy working prose)
NON_RECOVERABLE_SCREEN_RE = re.compile(
    r"(?im)(?:^|\b)(?:http\s+429\b|status\s+429\b|error:\s*(?:quota|rate[\s_-]*limit|unauthorized|billing)|"
    r"insufficient_quota|quota[\s_-]*exceeded|rate[\s_-]*limit[\s_-]*exceeded|"
    r"sandbox_apply:\s*operation not permitted|oauth\s+login\s+required)"
)


def _load_respawn_controller():
    spec = importlib.util.spec_from_file_location("respawn_controller", RESPAWN_CONTROLLER_PY)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


RC = _load_respawn_controller()


def _load_herdr_helpers():
    spec = importlib.util.spec_from_file_location("herdr_helpers", HERDR_HELPERS_PY)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


HH = _load_herdr_helpers()


def _default_pane_get(pane_id: str) -> dict[str, Any]:
    try:
        res = subprocess.run(
            ["herdr", "pane", "get", pane_id],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
        return {"agent_status": "unknown", "alive": True}
    if res.returncode != 0 or not res.stdout.strip():
        return {"agent_status": "unknown", "alive": True}
    try:
        data = json.loads(res.stdout)
        pane = data.get("result", {}).get("pane", {})
        status = str(pane.get("agent_status") or "unknown")
        return {
            "agent": pane.get("agent", ""),
            "agent_status": status,
            "alive": status not in ("exited", "dead"),
        }
    except ValueError:
        return {"agent_status": "unknown", "alive": True}


def _default_pane_screen(pane_id: str) -> str:
    try:
        res = subprocess.run(
            ["herdr", "pane", "read", pane_id, "--lines", "45"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        return res.stdout if res.returncode == 0 else ""
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
        return ""


def _default_ping(brain: str, pane_id: str) -> None:
    target = pane_id or HH.resolve_pane_id(brain) or brain
    try:
        subprocess.run(
            [
                "herdr",
                "agent",
                "prompt",
                target,
                "[WATCHDOG PING] Status check: publish your current progress or BLOCKED post in your posts/ directory.",
            ],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
        pass


def _build_respawn_command(cfg: dict[str, Any], profile_path: pathlib.Path, run_id: str = "") -> str:
    """Build shell-quoted respawn command preserving env, model, and Session Brief args (RT-M9r)."""
    engine = str(cfg.get("engine") or "omp")
    host_cache = pathlib.Path(cfg.get("host_cache") or "/tmp")
    tmp_dir = host_cache / "tmp"
    eng_state = host_cache / "engine-state"
    sbpl_floor = RC._parse_strict_floor(cfg.get("sbpl_floor", "0"), default="0")
    parts = ["env", "-u", "SSH_AUTH_SOCK"]
    if run_id:
        parts.append(f"CARIK_PEER_RUN={shlex.quote(run_id)}")
    parts.append(f"TMPDIR={shlex.quote(str(tmp_dir))}")
    if sbpl_floor == "1":
        parts.extend([
            f"PI_CODING_AGENT_DIR={shlex.quote(str(eng_state / engine))}",
            f"XDG_STATE_HOME={shlex.quote(str(eng_state / 'state'))}",
            f"XDG_CACHE_HOME={shlex.quote(str(eng_state / 'cache'))}",
        ])
    parts.extend(["sandbox-exec", "-f", shlex.quote(str(profile_path)), shlex.quote(engine)])
    brief_path = str(cfg.get("brief_path") or "")
    if engine == "agy":
        parts.extend(["--mode", "auto", "--settings", shlex.quote('{"enableTerminalSandbox":false}')])
    elif brief_path:
        parts.extend(["--append-system-prompt", shlex.quote(brief_path)])
    model = str(cfg.get("model") or "")
    if model:
        parts.extend(["--model", shlex.quote(model)])
    if engine == "agy" and brief_path:
        parts.append(
            f"-i \"$(printf '%s\\n\\n' 'The Session Brief below is your system instruction for this entire session. "
            f"Do not run any tools right now; reply with the single word READY and wait for the next instruction.'; "
            f"cat {shlex.quote(brief_path)})\""
        )
    return " ".join(parts)


def _make_herdr_transport(brains: list[dict[str, Any]], *, repo_root: pathlib.Path | None = None, run_id: str = ""):
    """Build real Herdr-backed stop/is_alive/spawn callbacks for production CLI mode (RT-M9r, RT-M10r)."""
    by_id = {b["id"]: b for b in brains}
    cwd_str = str((repo_root or pathlib.Path.cwd()).resolve())

    def _resolve_brain_pane(brain_id: str) -> str:
        cfg = by_id.get(brain_id, {})
        pm = pathlib.Path(cfg["pane_map_path"]) if cfg.get("pane_map_path") else None
        resolved = HH.resolve_pane_id(
            brain_id,
            pane_map_path=pm,
            configured_pane_id=cfg.get("pane_id"),
            prefer_live_label=False,
        )
        return resolved or cfg.get("pane_id") or brain_id

    def stop_fn(brain_id: str) -> None:
        pane_id = _resolve_brain_pane(brain_id)
        try:
            subprocess.run(["herdr", "pane", "close", pane_id], capture_output=True, text=True, timeout=15, check=False)
        except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
            pass

    def is_alive_fn(brain_id: str) -> bool:
        pane_id = _resolve_brain_pane(brain_id)
        info = _default_pane_get(pane_id)
        return bool(info.get("alive", False)) and info.get("agent_status") not in ("dead", "exited", "unknown")

    def spawn_fn(brain_id: str, profile_path: pathlib.Path, cp_path: pathlib.Path) -> dict[str, Any]:
        cfg = by_id.get(brain_id, {})
        parent_pane = str(cfg.get("parent_pane_id") or os.environ.get("HERDR_PANE_ID") or "")
        split_cmd = ["herdr", "pane", "split"]
        if parent_pane:
            split_cmd.extend(["--pane", parent_pane])
        split_cmd.extend(["--direction", "right", "--ratio", "0.5", "--cwd", cwd_str, "--no-focus"])
        try:
            split_res = subprocess.run(split_cmd, capture_output=True, text=True, timeout=15, check=False)
        except (subprocess.TimeoutExpired, FileNotFoundError, OSError) as exc:
            return {"pane_id": "", "returncode": 1, "error": f"pane_split_error:{exc}"}
        if split_res.returncode != 0:
            return {"pane_id": "", "returncode": split_res.returncode, "error": "pane_split_failed"}
        try:
            new_pane = json.loads(split_res.stdout).get("result", {}).get("pane", {}).get("pane_id", "")
        except ValueError:
            new_pane = ""
        if not isinstance(new_pane, str) or not new_pane:
            return {"pane_id": "", "returncode": 1, "error": "pane_split_missing_pane_id"}

        cmd = _build_respawn_command(cfg, profile_path, run_id)
        try:
            res = subprocess.run(
                ["herdr", "pane", "run", new_pane, cmd],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            if res.returncode == 0:
                cfg["pane_id"] = new_pane
            return {"pane_id": new_pane, "returncode": res.returncode, "checkpoint": str(cp_path)}
        except (subprocess.TimeoutExpired, FileNotFoundError, OSError) as exc:
            return {"pane_id": new_pane, "returncode": 1, "error": str(exc)}

    return stop_fn, is_alive_fn, spawn_fn


def _latest_mtime(run_dir: pathlib.Path) -> float:
    latest = 0.0
    if not run_dir.is_dir():
        return latest
    for sub in (run_dir, run_dir / "posts", run_dir / "scratch"):
        if not sub.is_dir() or sub.is_symlink():
            continue
        try:
            for entry in sub.iterdir():
                if entry.is_symlink():
                    continue
                try:
                    m = entry.stat().st_mtime
                    if m > latest:
                        latest = m
                except OSError:
                    continue
        except OSError:
            continue
    return latest


def _broker_stop_reason(monitor_dir: pathlib.Path) -> str | None:
    ledger = monitor_dir / "doorbell-ledger.jsonl"
    if not ledger.is_file() or ledger.is_symlink():
        return None
    stop_reason: str | None = None
    try:
        for line in ledger.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            rec = json.loads(line)
            if rec.get("event") == "stop" and "pair" not in rec and "path" not in rec:
                reason = rec.get("reason")
                if isinstance(reason, str):
                    stop_reason = reason
    except (OSError, ValueError):
        return None
    return stop_reason


class ReferenceMonitorWatchdog:
    """Bounded repair-without-takeover watchdog for one Peer-Brains run."""

    def __init__(
        self,
        *,
        repo_root: pathlib.Path,
        run_id: str,
        brains: list[dict[str, Any]],
        max_respawns: int = 1,
        stall_timeout_seconds: float = 180.0,
        ping_grace_seconds: float = 45.0,
        clock_fn: Callable[[], float] = time.monotonic,
        wall_clock_fn: Callable[[], float] = time.time,
        pane_get_fn: Callable[[str], dict[str, Any]] = _default_pane_get,
        pane_screen_fn: Callable[[str], str] = _default_pane_screen,
        resolve_pane_fn: Callable[[dict[str, Any]], str] | None = None,
        ping_fn: Callable[[str, str], None] | None = _default_ping,
        stop_fn: Callable[[str], None] | None = None,
        is_alive_fn: Callable[[str], bool] | None = None,
        spawn_fn: Callable[[str, pathlib.Path, pathlib.Path], Any] | None = None,
        notify_monitor_fn: Callable[[dict[str, Any]], None] | None = None,
        discovery_only: bool = False,
    ) -> None:
        if max_respawns < 0 or max_respawns > 1:
            raise ValueError("max_respawns must be 0 or 1 (bounded repair invariant)")
        self.repo_root = pathlib.Path(repo_root).resolve()
        self.run_id = run_id
        self.brains = list(brains)
        self.discovery_only = bool(discovery_only)
        self.max_respawns = 0 if self.discovery_only else max_respawns
        self.stall_timeout_seconds = stall_timeout_seconds
        self.ping_grace_seconds = ping_grace_seconds
        self.clock_fn = clock_fn
        self.wall_clock_fn = wall_clock_fn
        self.pane_get_fn = pane_get_fn
        self.pane_screen_fn = pane_screen_fn
        self.resolve_pane_fn = resolve_pane_fn
        self.ping_fn = None if self.discovery_only else ping_fn
        self.stop_fn = None if self.discovery_only else stop_fn
        self.is_alive_fn = None if self.discovery_only else is_alive_fn
        self.spawn_fn = None if self.discovery_only else spawn_fn
        self.notify_monitor_fn = notify_monitor_fn

        self.run_root = self.repo_root / ".agents" / "sessions" / "runs" / run_id
        self.monitor_dir = self.run_root / "monitor"
        self.monitor_dir.mkdir(parents=True, exist_ok=True)
        self.ledger_path = self.monitor_dir / "watchdog-ledger.jsonl"

        now = self.clock_fn()
        self.last_mtime: dict[str, float] = {}
        self.last_progress_at: dict[str, float] = {}
        self.pinged_at: dict[str, float] = {}
        self.respawn_counts: dict[str, int] = {}
        self.respawn_started_wall: dict[str, float] = {}
        self.ready_confirmed: dict[str, bool] = {}
        self.confirmed_ready_paths: set[tuple[str, str]] = set()
        self.escalated: dict[str, str] = {}
        self.seen_monitor_posts: set[str] = set()

        for b in self.brains:
            bid = b["id"]
            bdir = self.run_root / bid
            self.last_mtime[bid] = _latest_mtime(bdir)
            self.last_progress_at[bid] = now
            self.respawn_counts[bid] = 0
            self.ready_confirmed[bid] = False

    def _log(self, event: str, **fields: Any) -> dict[str, Any]:
        rec = {"event": event, "run_id": self.run_id, "t": round(self.clock_fn(), 3), **fields}
        with self.ledger_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, sort_keys=True) + "\n")
        return rec

    def _emit_monitor_wakeup(self, event: dict[str, Any]) -> None:
        if self.notify_monitor_fn is not None:
            self.notify_monitor_fn(event)
        else:
            print(
                f"MONITOR_WAKEUP run={self.run_id} author={event['author']} "
                f"path={event['path']} sha256={event['sha256']} status={event.get('status', '')}",
                flush=True,
            )

    def scan_monitor_posts(self) -> list[dict[str, Any]]:
        """Detect unseen posts targeting `monitor` and trigger monitor auto-wakeup."""
        wakeups: list[dict[str, Any]] = []
        for b in self.brains:
            bid = b["id"]
            posts_dir = self.run_root / bid / "posts"
            if not posts_dir.is_dir() or posts_dir.is_symlink():
                continue
            for entry in sorted(posts_dir.iterdir(), key=lambda p: p.name):
                if entry.is_symlink() or not entry.is_file() or not entry.name.endswith(".json"):
                    continue
                rel = entry.relative_to(self.repo_root).as_posix()
                try:
                    raw = entry.read_bytes()
                    post = json.loads(raw.decode("utf-8"))
                except (OSError, ValueError):
                    continue
                if not isinstance(post, dict):
                    continue

                # Fresh post-start READY check (#21, RT-M7): compare wall-clock mtime against
                # wall-clock respawn timestamp and deduplicate confirmation log per (brain, path)
                if post.get("status") == "READY" and bid in self.respawn_started_wall:
                    try:
                        if entry.stat().st_mtime > self.respawn_started_wall[bid]:
                            self.ready_confirmed[bid] = True
                            key = (bid, rel)
                            if key not in self.confirmed_ready_paths:
                                self.confirmed_ready_paths.add(key)
                                self._log("fresh_ready_confirmed", brain=bid, path=rel)
                    except OSError:
                        pass

                if rel in self.seen_monitor_posts:
                    continue
                target = post.get("target", post.get("peer"))
                if target == "monitor":
                    self.seen_monitor_posts.add(rel)
                    digest = hashlib.sha256(raw).hexdigest()
                    ev = self._log(
                        "monitor_wakeup",
                        author=bid,
                        path=rel,
                        sha256=digest,
                        status=str(post.get("status") or ""),
                    )
                    self._emit_monitor_wakeup(ev)
                    wakeups.append(ev)
        return wakeups

    def _classify_and_act_brain(self, brain_cfg: dict[str, Any], *, now: float) -> dict[str, Any]:
        bid = brain_cfg["id"]
        if self.resolve_pane_fn is not None:
            pane_id = self.resolve_pane_fn(brain_cfg) or brain_cfg.get("pane_id", bid)
        elif self.discovery_only:
            # Discovery mode pins the verified physical pane_id from the generated map;
            # never silently switch pane identities or fall back to a guessed pane.
            pane_id = str(brain_cfg.get("pane_id") or "")
        else:
            pm = pathlib.Path(brain_cfg["pane_map_path"]) if brain_cfg.get("pane_map_path") else None
            pane_id = HH.resolve_pane_id(
                bid,
                pane_map_path=pm,
                configured_pane_id=brain_cfg.get("pane_id"),
                prefer_live_label=False,
            ) or brain_cfg.get("pane_id", bid)
        bdir = self.run_root / bid

        # Check owner hold flag
        if (self.monitor_dir / "owner-hold.flag").is_file():
            self.escalated[bid] = "owner_hold"
            return self._log("escalate_owner", brain=bid, reason="owner_hold")

        # Update file progress clock
        cur_mtime = _latest_mtime(bdir)
        if cur_mtime > self.last_mtime.get(bid, 0.0):
            self.last_mtime[bid] = cur_mtime
            self.last_progress_at[bid] = now
            self.pinged_at.pop(bid, None)

        try:
            info = self.pane_get_fn(pane_id) or {}
        except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
            return {"brain": bid, "action": "observe", "status": "unknown"}

        status = str(info.get("agent_status") or "unknown").lower()
        alive = bool(info.get("alive", status not in ("dead", "exited", "")))

        # P4: For manifest-none engines (e.g. omp), derive working vs idle from braille spinner on screen
        engine_name = str(brain_cfg.get("engine") or info.get("agent") or "").lower()
        manifest_none_flag = brain_cfg.get("manifest_none", info.get("manifest_none"))
        use_spinner = bool(manifest_none_flag) if manifest_none_flag is not None else (engine_name in HH.MANIFEST_NONE_ENGINES)
        if alive and use_spinner and status in ("idle", "unknown"):
            try:
                screen_for_spinner = self.pane_screen_fn(pane_id) or ""
            except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
                screen_for_spinner = ""
            status = HH.effective_agent_status(
                status, engine=engine_name, screen_text=screen_for_spinner, manifest_none=True
            )

        # Healthy / non-fault statuses MUST NOT trigger repair (and clear transient escalation)
        if alive and status in HEALTHY_STATUSES:
            self.escalated.pop(bid, None)
            return {"brain": bid, "action": "healthy", "status": status}

        if bid in self.escalated:
            return {"brain": bid, "action": "escalated", "reason": self.escalated[bid]}

        # RT-M8: Inspect screen for non-recoverable error banners ONLY on blocked/dead panes
        if (not alive) or status in ("blocked", "dead", "exited"):
            try:
                screen = self.pane_screen_fn(pane_id) or ""
            except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
                screen = ""
            m = NON_RECOVERABLE_SCREEN_RE.search(screen)
            if m:
                reason = f"non_recoverable_fault:{m.group(0).strip().lower()}"
                self.escalated[bid] = reason
                return self._log("escalate_owner", brain=bid, reason=reason)

        # Determine recoverable fault: dead process, blocked pane, or working stall
        is_fault = (not alive) or (status == "blocked")
        if not is_fault and status == "working":
            stalled_for = now - self.last_progress_at.get(bid, now)
            if stalled_for < self.stall_timeout_seconds:
                return {"brain": bid, "action": "working", "stalled_for": round(stalled_for, 3)}
            if self.discovery_only:
                reason = "discovery_mode_stall_repair_required"
                self.escalated[bid] = reason
                return self._log("escalate_owner", brain=bid, reason=reason, stalled_for=round(stalled_for, 3))
            # First stall detection: send 1 bounded idle_ping before respawning
            if bid not in self.pinged_at:
                self.pinged_at[bid] = now
                if self.ping_fn is not None:
                    self.ping_fn(bid, pane_id)
                return self._log("idle_ping", brain=bid, stalled_for=round(stalled_for, 3))
            if (now - self.pinged_at[bid]) < self.ping_grace_seconds:
                return {"brain": bid, "action": "awaiting_ping_reply"}
            is_fault = True

        if not is_fault:
            return {"brain": bid, "action": "observe", "status": status}

        if self.discovery_only:
            reason = f"discovery_mode_repair_required:{status}"
            self.escalated[bid] = reason
            return self._log("escalate_owner", brain=bid, reason=reason, status=status)

        # Bounded repair-without-takeover: enforce max_respawns=1
        if self.respawn_counts.get(bid, 0) >= self.max_respawns:
            self.escalated[bid] = "max_respawns_exhausted"
            return self._log("escalate_owner", brain=bid, reason="max_respawns_exhausted")

        # W4: Missing checkpoint -> escalate cleanly, NEVER fake recovery or take over
        cp_path = bdir / "checkpoint.md"
        if not cp_path.is_file():
            self.escalated[bid] = "missing_checkpoint"
            return self._log("escalate_owner", brain=bid, reason="missing_checkpoint")

        if self.stop_fn is None or self.is_alive_fn is None or self.spawn_fn is None:
            self.escalated[bid] = "respawn_transport_unconfigured"
            return self._log("escalate_owner", brain=bid, reason="respawn_transport_unconfigured")

        # W3 + RT-M9r: Pre-spawn validation BEFORE closing old pane so a refused respawn never destroys it
        # RT-M10r: Catch RespawnError cleanly so failed stop/respawn escalates instead of crashing the loop
        write_set = list(brain_cfg.get("write_set", []))
        engine = str(brain_cfg.get("engine") or "")
        try:
            sbpl_floor = RC._parse_strict_floor(brain_cfg.get("sbpl_floor", "0"), default="0")
            git_write = RC._parse_strict_bool(brain_cfg.get("git_write", False), field_name="git_write", default=False)
            for w in write_set:
                RC._validate_no_symlink_components(self.repo_root, w, run_id=self.run_id, brain=bid)
            RC.verify_leased_file_hashes(
                cp_path, self.repo_root, expected_leased_files=brain_cfg.get("expected_leased_files")
            )
            raw_git_dirs = brain_cfg.get("git_dirs")
            git_dirs = [pathlib.Path(g) for g in raw_git_dirs] if raw_git_dirs else None
            res = RC.execute_single_pane_respawn(
                repo_root=self.repo_root,
                run_id=self.run_id,
                brain=bid,
                run_dir=bdir,
                host_cache=pathlib.Path(brain_cfg["host_cache"]),
                profile_path=pathlib.Path(brain_cfg["profile_path"]),
                new_write_set=write_set,
                stop_fn=self.stop_fn,
                is_alive_fn=self.is_alive_fn,
                spawn_fn=self.spawn_fn,
                git_write=git_write,
                expected_leased_files=brain_cfg.get("expected_leased_files"),
                git_dirs=git_dirs,
                deny_herdr_sock=str(brain_cfg.get("deny_herdr_sock", "1")),
                home_dir=pathlib.Path(brain_cfg["home_dir"]) if brain_cfg.get("home_dir") else None,
                engine=engine,
                sbpl_floor=sbpl_floor,
            )
            spawn_res = res.get("spawn_result")
            if isinstance(spawn_res, dict):
                if spawn_res.get("returncode", 0) != 0:
                    raise RC.RespawnError(
                        f"spawn_failed rc={spawn_res.get('returncode')} ({spawn_res.get('error', 'pane_run_failed')})"
                    )
                new_pane_id = spawn_res.get("pane_id")
                if isinstance(new_pane_id, str) and new_pane_id:
                    brain_cfg["pane_id"] = new_pane_id
        except RC.RespawnError as exc:
            self.respawn_counts[bid] = self.respawn_counts.get(bid, 0) + 1
            reason = f"respawn_failed:{exc}"
            self.escalated[bid] = reason
            return self._log("escalate_owner", brain=bid, reason=reason)
        self.respawn_counts[bid] = self.respawn_counts.get(bid, 0) + 1
        self.respawn_started_wall[bid] = self.wall_clock_fn()
        self.ready_confirmed[bid] = False
        self.pinged_at.pop(bid, None)
        self.last_progress_at[bid] = self.clock_fn()
        return self._log(
            "respawned",
            brain=bid,
            pane_id=brain_cfg.get("pane_id", pane_id),
            respawn_count=self.respawn_counts[bid],
            profile_path=res["profile_path"],
        )

    def poll_once(self) -> dict[str, Any]:
        """Run one non-blocking watchdog sweep across monitor posts and all peer brains."""
        wakeups = self.scan_monitor_posts()
        broker_stop = _broker_stop_reason(self.monitor_dir)
        if broker_stop in INTENTIONAL_BROKER_STOPS:
            return {
                "stopped_by_broker": broker_stop,
                "wakeups": wakeups,
                "brains": [],
            }
        now = self.clock_fn()
        results = [self._classify_and_act_brain(b, now=now) for b in self.brains]
        return {
            "stopped_by_broker": None,
            "wakeups": wakeups,
            "brains": results,
        }


def _verify_run_brain_dirs(repo_root: pathlib.Path, run_id: str, brains: list[dict[str, Any]]) -> None:
    """Confirm each discovered brain has a real (non-symlink) directory under `.agents/sessions/runs/<run_id>/`."""
    if not hasattr(os, "O_NOFOLLOW") or not hasattr(os, "O_DIRECTORY"):
        raise ValueError("platform lacks O_NOFOLLOW/O_DIRECTORY primitives")
    dir_flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY
    cur_fd = os.open(str(repo_root.resolve(strict=True)), os.O_RDONLY | os.O_DIRECTORY)
    try:
        for comp in (".agents", "sessions", "runs", run_id):
            nxt = os.open(comp, dir_flags, dir_fd=cur_fd)
            os.close(cur_fd)
            cur_fd = nxt
        for b in brains:
            bid = b["id"]
            try:
                bfd = os.open(bid, dir_flags, dir_fd=cur_fd)
                os.close(bfd)
            except OSError as exc:
                raise ValueError(f"verified brain {bid!r} has no real run directory under runs/{run_id}: {exc}") from exc
    except OSError as exc:
        raise ValueError(f"run directory unavailable for {run_id!r}: {exc}") from exc
    finally:
        os.close(cur_fd)


def load_discovery_brains(
    *,
    repo_root: pathlib.Path,
    run_id: str,
    pane_map_path: pathlib.Path,
    roster_path: pathlib.Path | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    """Load and validate discovery-mode peers from a generated pane-map.md (and optional roster.json)."""
    map_result = HH.parse_strict_pane_map(pane_map_path, repo_root=repo_root, run_id=run_id)
    if roster_path is not None:
        HH.reconcile_roster_with_pane_map(
            roster_path,
            repo_root=repo_root,
            run_id=run_id,
            map_result=map_result,
        )
    verified = map_result["verified"]
    skipped = map_result["skipped"]
    if not verified:
        raise ValueError("pane map contains zero launch-verified peer brains")
    _verify_run_brain_dirs(repo_root, run_id, verified)
    return verified, skipped


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Carik Reference Monitor Watchdog (bounded repair-without-takeover).")
    parser.add_argument("run_id")
    parser.add_argument("--repo-root", type=pathlib.Path, default=pathlib.Path.cwd())
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--brains-json", type=pathlib.Path, help="JSON list of brain config objects (explicit repair mode).")
    source.add_argument("--pane-map", type=pathlib.Path, help="Generated pane-map.md (read-only discovery monitoring mode).")
    parser.add_argument("--roster", type=pathlib.Path, default=None, help="Optional roster.json for identity/engine consistency check (only with --pane-map).")
    parser.add_argument("--stall-timeout", type=float, default=180.0)
    parser.add_argument("--ping-grace", type=float, default=45.0)
    parser.add_argument("--interval", type=float, default=5.0)
    parser.add_argument("--once", action="store_true")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2

    if not HH._safe_token(args.run_id):
        print(f"watchdog: unsafe run_id: {args.run_id!r}", file=sys.stderr, flush=True)
        return 2
    if args.roster is not None and args.pane_map is None:
        print("watchdog: --roster may only be used with --pane-map", file=sys.stderr, flush=True)
        return 2

    try:
        repo_root = args.repo_root.resolve(strict=True)
    except OSError as exc:
        print(f"watchdog: invalid --repo-root: {exc}", file=sys.stderr, flush=True)
        return 1

    if args.pane_map is not None:
        try:
            brains, skipped = load_discovery_brains(
                repo_root=repo_root,
                run_id=args.run_id,
                pane_map_path=args.pane_map,
                roster_path=args.roster,
            )
        except ValueError as exc:
            print(f"watchdog: config error: {exc}", file=sys.stderr, flush=True)
            return 2
        for item in skipped:
            print(
                f"watchdog: skipped non-verified brain {item['id']} (launch_check={item['launch_check']})",
                file=sys.stderr,
                flush=True,
            )
        print(
            f"watchdog: mode=discovery run={args.run_id} verified={len(brains)} "
            "(read-only monitoring; no automatic ping/stop/respawn)",
            file=sys.stderr,
            flush=True,
        )
        try:
            wd = ReferenceMonitorWatchdog(
                repo_root=repo_root,
                run_id=args.run_id,
                brains=brains,
                max_respawns=0,
                stall_timeout_seconds=args.stall_timeout,
                ping_grace_seconds=args.ping_grace,
                discovery_only=True,
            )
        except (OSError, ValueError) as exc:
            print(f"watchdog: startup error: {exc}", file=sys.stderr, flush=True)
            return 1
    else:
        try:
            raw_brains = args.brains_json.read_text(encoding="utf-8")
        except OSError as exc:
            print(f"watchdog: cannot read --brains-json: {exc}", file=sys.stderr, flush=True)
            return 1
        try:
            brains = json.loads(raw_brains)
            if not isinstance(brains, list) or not all(isinstance(b, dict) and isinstance(b.get("id"), str) for b in brains):
                raise ValueError("--brains-json must be a JSON list of brain config objects with string 'id'")
        except ValueError as exc:
            print(f"watchdog: invalid --brains-json: {exc}", file=sys.stderr, flush=True)
            return 2
        print(
            f"watchdog: mode=repair run={args.run_id} brains={len(brains)} (explicit --brains-json; max_respawns=1)",
            file=sys.stderr,
            flush=True,
        )
        try:
            stop_fn, is_alive_fn, spawn_fn = _make_herdr_transport(brains, repo_root=repo_root, run_id=args.run_id)
            wd = ReferenceMonitorWatchdog(
                repo_root=repo_root,
                run_id=args.run_id,
                brains=brains,
                max_respawns=1,
                stall_timeout_seconds=args.stall_timeout,
                ping_grace_seconds=args.ping_grace,
                stop_fn=stop_fn,
                is_alive_fn=is_alive_fn,
                spawn_fn=spawn_fn,
            )
        except (OSError, ValueError) as exc:
            print(f"watchdog: startup error: {exc}", file=sys.stderr, flush=True)
            return 1

    try:
        while True:
            report = wd.poll_once()
            if args.once or report["stopped_by_broker"] is not None:
                print(json.dumps(report, sort_keys=True), flush=True)
                return 0
            time.sleep(args.interval)
    except OSError as exc:
        print(f"watchdog: operational error: {exc}", file=sys.stderr, flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
