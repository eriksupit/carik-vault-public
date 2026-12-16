#!/usr/bin/env python3
"""Out-of-sandbox Reference Monitor foreground daemon for Tier 1 Peer-Brains runs (DEBT-0002).

Single-run orchestrator that reuses existing Reference Monitor modules without duplicating
gate logic:
  - reference-monitor.py (Goal Contract + phase_permit ledger replay under .ledger.lock)
  - doorbell-broker.py   (sole post wakeup source; STOP halts repair sweeps, not closure)
  - watchdog.py          (persistent instance seeded from durable write-ahead repair ledger)
  - rec-ledger.py        (evidence-verified REC updates only; owner-decide stays owner-only)
  - lease-manager.py     (rebuilt from ledger before each decision)
  - closure-gate.py      (monitor-observed process_exited + monitor-assigned evaluator + full-roster terminal.flag)
  - send-prompt.sh       (serialized allowlisted template dispatch with write-ahead intent receipts)

Security invariants:
  - Strictly single owner-approval channel: ledger-backed CLI (run-start.sh / reference-monitor.py).
  - Peers NEVER author free-text prompts typed into sibling panes (HIGH-1): only monitor-side
    fixed templates mapped from allowlisted dispatch_kind (+ optional validated passive data
    pointer inside requester's own posts/ for phase-gated kinds).
  - Receipt IDs are strictly namespaced by directory-derived requester_brain + filename +
    canonical payload SHA-256 (MED-1); a peer can never suppress another peer's request.
  - Closure evaluator, judge, and countersign path are derived strictly from monitor state (MED-4).
"""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import hashlib
import importlib.util
import json
import os
import pathlib
import platform
import signal
import subprocess
import sys
import time
from typing import Any, Callable

SCRIPTS_DIR = pathlib.Path(__file__).resolve().parent
SEND_PROMPT_SH = SCRIPTS_DIR / "send-prompt.sh"

# Monitor-side dispatch-kind -> required phase allowlist (never read from peer requests).
DISPATCH_KIND_TO_PHASE: dict[str, str] = {
    "design": "design",
    "plan": "plan",
    "implement": "implement",
    "verify": "verify",
    "review": "review",
    "release": "release",
    "merge": "merge",
    "phase_dispatch": "implement",
}

# Explicitly non-phase-sensitive monitor-side dispatch kinds (fixed monitor-side text ONLY).
PHASE_EXEMPT_DISPATCH_KINDS: frozenset[str] = frozenset({
    "read_only_ping",
    "status_query",
})

# Monitor-side fixed dispatch templates (peers may NEVER supply free-text prompt strings).
DISPATCH_TEMPLATES: dict[str, str] = {
    "design": "[MONITOR DISPATCH phase=design] Proceed with the owner-approved design phase for run {run_id}.",
    "plan": "[MONITOR DISPATCH phase=plan] Proceed with the owner-approved planning phase for run {run_id}.",
    "implement": "[MONITOR DISPATCH phase=implement] Proceed with the owner-approved implementation phase for run {run_id}.",
    "verify": "[MONITOR DISPATCH phase=verify] Run the owner-approved verification suite for run {run_id}.",
    "review": "[MONITOR DISPATCH phase=review] Perform the owner-approved review pass for run {run_id}.",
    "release": "[MONITOR DISPATCH phase=release] Proceed with the owner-approved release step for run {run_id}.",
    "merge": "[MONITOR DISPATCH phase=merge] Proceed with the owner-approved merge step for run {run_id}.",
    "phase_dispatch": "[MONITOR DISPATCH phase=implement] Proceed with the owner-approved phase work for run {run_id}.",
    "read_only_ping": "[MONITOR PING] Report current read-only status for run {run_id} by publishing a post.",
    "status_query": "[MONITOR STATUS QUERY] Publish a read-only status post for run {run_id}.",
}

# Forbidden free-text fields on peer dispatch requests (HIGH-1).
FORBIDDEN_DISPATCH_TEXT_FIELDS: frozenset[str] = frozenset({
    "prompt",
    "text",
    "message",
    "command",
    "body",
    "instructions",
})

# Request kinds that are strictly owner-only and must always be rejected if submitted by a peer.
OWNER_ONLY_REQUEST_KINDS: frozenset[str] = frozenset({
    "goal_contract_approve",
    "phase_permit",
    "phase_promote",
    "promote_phase",
    "owner_override",
    "rec_owner_decide",
    "owner_decide",
    "protected_grant_approve",
})

ALLOWED_REQUEST_KINDS: frozenset[str] = frozenset({
    "dispatch",
    "lease_expand",
    "rec_update",
    "close",
})


class DaemonError(Exception):
    """Base error for monitor-daemon fail-closed conditions."""


class DaemonLockError(DaemonError):
    """Raised when monitor/.daemon.lock is already held by another daemon instance."""


class DaemonStartupError(DaemonError):
    """Raised when startup environment invariants fail (sandbox or PM_DENY_HERDR_SOCK!=1)."""


def _load_sibling(module_name: str, filename: str):
    path = SCRIPTS_DIR / filename
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise DaemonError(f"cannot load sibling module {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


RM = _load_sibling("reference_monitor_mod", "reference-monitor.py")
DB = _load_sibling("doorbell_broker_mod", "doorbell-broker.py")
WD = _load_sibling("watchdog_mod", "watchdog.py")
RL = _load_sibling("rec_ledger_mod", "rec-ledger.py")
LM = _load_sibling("lease_manager_mod", "lease-manager.py")
CG = _load_sibling("closure_gate_mod", "closure-gate.py")


def _default_is_sandboxed() -> bool:
    if os.environ.get("PM_INSIDE_SANDBOX") == "1":
        return True
    if platform.system() == "Darwin":
        res = subprocess.run(
            ["sandbox-exec", "-p", "(version 1)(allow default)", "/usr/bin/true"],
            capture_output=True,
            check=False,
        )
        return res.returncode != 0
    return False


def _default_herdr_pane_probe(pane_id: str) -> dict[str, Any]:
    """Probe a single Herdr pane for exit status without falsely treating a closed pane as alive.
    Returns alive=False ONLY when Herdr confirms the pane is gone or its agent_status is dead/exited.
    Fails closed (alive=True, agent_status='unknown') when Herdr is unreachable or times out.
    """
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

    combined = f"{res.stdout}\n{res.stderr}".lower()
    if res.returncode == 0 and res.stdout.strip():
        try:
            data = json.loads(res.stdout)
            if isinstance(data, dict):
                if data.get("ok") is False:
                    err_txt = json.dumps(data.get("error", "")).lower()
                    if any(tok in err_txt for tok in ("not found", "no such pane", "does not exist", "unknown pane", "closed")):
                        return {"agent_status": "exited", "alive": False}
                    return {"agent_status": "unknown", "alive": True}
                pane = data.get("result", {}).get("pane", {})
                status = str(pane.get("agent_status") or "unknown").lower()
                return {
                    "agent": pane.get("agent", ""),
                    "agent_status": status,
                    "alive": status not in ("exited", "dead"),
                }
        except ValueError:
            return {"agent_status": "unknown", "alive": True}

    if any(tok in combined for tok in ("not found", "no such pane", "does not exist", "unknown pane", "closed")):
        return {"agent_status": "exited", "alive": False}

    # Confirm via `herdr pane list` that Herdr is reachable and pane_id is genuinely absent.
    try:
        ls = subprocess.run(
            ["herdr", "pane", "list"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        if ls.returncode == 0 and ls.stdout.strip():
            ldata = json.loads(ls.stdout)
            panes = ldata.get("result", {}).get("panes")
            if isinstance(panes, list):
                live_ids = {str(p.get("pane_id") or "") for p in panes if isinstance(p, dict)}
                if pane_id not in live_ids:
                    return {"agent_status": "exited", "alive": False}
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError, ValueError):
        pass

    return {"agent_status": "unknown", "alive": True}


def _assert_no_symlink_components(base_root: pathlib.Path, rel_path: pathlib.PurePosixPath, *, label: str) -> pathlib.Path:
    """Walk each component of `rel_path` under `base_root` and reject any symlink component BEFORE `.resolve()`."""
    cur = base_root
    for part in rel_path.parts:
        cur = cur / part
        if cur.is_symlink():
            raise ValueError(f"{label} contains symlink component: {cur}")
    return cur


def _validate_pane_map_path(
    candidate: pathlib.Path,
    expected_state_dir: pathlib.Path,
    *,
    label: str = "pane-map",
) -> pathlib.Path:
    """Validate that a pane-map path is non-symlink (no symlink ancestors/leaf), exact filename `pane-map.md`, inside `expected_state_dir`."""
    if ".." in candidate.parts:
        raise ValueError(f"{label} must not contain parent traversal: {candidate}")
    if candidate.is_symlink():
        raise ValueError(f"{label} must not be a symlink: {candidate}")
    cur_parent = candidate.parent
    if cur_parent.is_symlink():
        raise ValueError(f"{label} parent must not be a symlink: {cur_parent}")
    resolved = candidate.resolve()
    if resolved.parent != expected_state_dir or resolved.name != "pane-map.md":
        raise ValueError(
            f"{label} {candidate} does not match roster state_dir {expected_state_dir / 'pane-map.md'}"
        )
    return resolved


def _make_herdr_process_exited_fn(
    registered_brains: list[str],
    *,
    pane_map_path: pathlib.Path | None = None,
    expected_state_dir: pathlib.Path | None = None,
    brains_cfg: list[dict[str, Any]] | None = None,
    pane_get_fn: Callable[[str], dict[str, Any]] | None = None,
    resolve_pane_fn: Callable[[str], str | None] | None = None,
) -> Callable[[str], bool]:
    """Monitor-observed process exit probe via Herdr pane metadata (MED-2).
    Returns True ONLY when the pane is confirmed gone (alive is False) or
    agent_status is 'dead'/'exited'. Fails closed to False on unknown/error.
    """
    hh = WD._load_herdr_helpers()
    by_id = {str(b.get("id") or ""): b for b in (brains_cfg or []) if isinstance(b, dict)}
    if expected_state_dir is not None:
        for b_cfg in by_id.values():
            if b_cfg.get("pane_map_path"):
                _validate_pane_map_path(
                    pathlib.Path(b_cfg["pane_map_path"]),
                    expected_state_dir,
                    label=f"per-brain pane_map_path ({b_cfg.get('id')})",
                )
    get_pane = pane_get_fn or _default_herdr_pane_probe

    def _resolve(brain_id: str) -> str | None:
        if resolve_pane_fn is not None:
            return resolve_pane_fn(brain_id)
        cfg = by_id.get(brain_id, {})
        if cfg.get("pane_map_path"):
            pm_raw = pathlib.Path(cfg["pane_map_path"])
            pm = (
                _validate_pane_map_path(pm_raw, expected_state_dir, label=f"per-brain pane_map_path ({brain_id})")
                if expected_state_dir is not None
                else pm_raw
            )
        else:
            pm = pane_map_path
        return hh.resolve_pane_id(
            brain_id,
            pane_map_path=pm,
            configured_pane_id=cfg.get("pane_id"),
            prefer_live_label=False,
        ) or cfg.get("pane_id")

    def is_process_exited(brain_id: str) -> bool:
        if brain_id not in registered_brains:
            return False
        pane_id = _resolve(brain_id)
        if not pane_id:
            return False
        try:
            info = get_pane(pane_id) or {}
        except Exception:
            return False
        if not isinstance(info, dict):
            return False
        if info.get("alive") is False:
            return True
        status = str(info.get("agent_status") or "").lower()
        return status in ("dead", "exited")

    return is_process_exited


def _fsync_append_jsonl(path: pathlib.Path, record: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    entry = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **record}
    line = json.dumps(entry, sort_keys=True, ensure_ascii=False) + "\n"
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        os.write(fd, line.encode("utf-8"))
        os.fsync(fd)
    finally:
        os.close(fd)


def _read_jsonl(path: pathlib.Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    rows: list[dict[str, Any]] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        if not raw.strip():
            continue
        try:
            obj = json.loads(raw)
        except (json.JSONDecodeError, ValueError):
            continue
        if isinstance(obj, dict):
            rows.append(obj)
    return rows


def _extract_registered_brains(roster: dict[str, Any]) -> list[str]:
    prefix = str(roster.get("prefix") or "").strip()
    brains: list[str] = []
    for item in roster.get("brains") or []:
        if not isinstance(item, dict):
            continue
        bid = str(item.get("id") or "").strip()
        if not bid:
            continue
        full_name = f"{prefix}-{bid}" if (prefix and not bid.startswith(f"{prefix}-")) else bid
        if full_name not in brains:
            brains.append(full_name)
    return brains


def _brain_entry_map(roster: dict[str, Any]) -> dict[str, dict[str, Any]]:
    prefix = str(roster.get("prefix") or "").strip()
    mapping: dict[str, dict[str, Any]] = {}
    for item in roster.get("brains") or []:
        if not isinstance(item, dict):
            continue
        bid = str(item.get("id") or "").strip()
        if not bid:
            continue
        full_name = f"{prefix}-{bid}" if (prefix and not bid.startswith(f"{prefix}-")) else bid
        mapping[full_name] = item
    return mapping


class ReferenceMonitorDaemon:
    """Foreground single-run Reference Monitor orchestrator."""

    def __init__(
        self,
        *,
        repo_root: pathlib.Path,
        run_id: str,
        roster: dict[str, Any],
        expected_contract_hash: str | None = None,
        post_budget: int = 48,
        poll_interval_seconds: float = 0.5,
        cache_home: pathlib.Path | None = None,
        repair_brains: list[dict[str, Any]] | None = None,
        max_respawns: int = 1,
        stall_timeout_seconds: float = 120.0,
        ping_grace_seconds: float = 30.0,
        sandbox_check_fn: Callable[[], bool] | None = None,
        env: dict[str, str] | None = None,
        send_prompt_fn: Callable[[str, str], int] | None = None,
        is_process_exited_fn: Callable[[str], bool] | None = None,
        watchdog_kwargs: dict[str, Any] | None = None,
        notify_owner_fn: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self.repo_root = repo_root.resolve()
        self.run_id = run_id
        self.roster = roster
        self.registered_brains = _extract_registered_brains(roster)
        self.brain_entries = _brain_entry_map(roster)
        if not self.registered_brains:
            raise DaemonStartupError("roster must declare at least one registered brain")

        self.env = dict(os.environ) if env is None else dict(env)
        self._sandbox_check_fn = sandbox_check_fn or _default_is_sandboxed
        self._verify_startup_environment()

        self.run_dir = self.repo_root / ".agents" / "sessions" / "runs" / run_id
        self.monitor_dir = self.run_dir / "monitor"
        self.monitor_dir.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.monitor_dir, 0o700)
        except OSError:
            pass

        self.daemon_lock_path = self.monitor_dir / ".daemon.lock"
        self.ledger_lock_path = self.monitor_dir / ".ledger.lock"
        self.receipts_path = self.monitor_dir / "daemon-receipts.jsonl"
        self.repair_ledger_path = self.monitor_dir / "repair-reservations.jsonl"
        self.events_path = self.monitor_dir / "daemon-events.jsonl"

        self._lock_fh: Any = None
        self._stop_requested = False
        self._helper_children: list[subprocess.Popen[Any]] = []
        self._logged_transient_refusals: set[tuple[str, str]] = set()
        self.repair_halted = False
        self.poll_interval_seconds = poll_interval_seconds
        self.cache_home = cache_home or (pathlib.Path.home() / "Library" / "Caches")
        self._notify_owner_fn = notify_owner_fn
        self._send_prompt_fn = send_prompt_fn or self._default_send_prompt
        self._is_process_exited_fn = is_process_exited_fn or (lambda _brain: False)

        # Acquire exclusive nonblocking lock on monitor/.daemon.lock before touching state.
        self._acquire_daemon_lock()

        # Bind expected_contract_hash from explicit arg or current approved ledger hash.
        self.expected_contract_hash = expected_contract_hash
        with self._ledger_lock():
            init_mon = RM.ReferenceMonitor(self.repo_root, self.run_id, replay_ledger=True)
            if self.expected_contract_hash is None and init_mon.approved_contract_hash:
                self.expected_contract_hash = init_mon.approved_contract_hash

        # Sole post wakeup source: DoorbellBroker
        self.broker = DB.DoorbellBroker(self.repo_root, self.run_id, post_budget=post_budget)

        # Persistent watchdog seeded from durable write-ahead repair reservations
        self.watchdog: Any = None
        self._repair_brains = list(repair_brains) if repair_brains else []
        self._max_respawns = max_respawns if self._repair_brains else 0
        self._escalated_repairs: set[str] = self._load_escalated_repairs()
        if self._repair_brains:
            self._init_watchdog(
                stall_timeout_seconds=stall_timeout_seconds,
                ping_grace_seconds=ping_grace_seconds,
                watchdog_kwargs=watchdog_kwargs or {},
            )

        self._log_event({"event": "daemon_started", "pid": os.getpid(), "run_id": self.run_id})

    def _verify_startup_environment(self) -> None:
        if self._sandbox_check_fn():
            raise DaemonStartupError("refusing to start monitor-daemon inside a sandbox")
        if self.env.get("PM_DENY_HERDR_SOCK") != "1":
            raise DaemonStartupError("refusing to start monitor-daemon without PM_DENY_HERDR_SOCK=1")

    def _acquire_daemon_lock(self) -> None:
        fh = self.daemon_lock_path.open("a+", encoding="utf-8")
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            fh.close()
            raise DaemonLockError(f"another monitor-daemon already holds {self.daemon_lock_path}") from exc
        except OSError as exc:
            fh.close()
            raise DaemonLockError(f"cannot lock {self.daemon_lock_path}: {exc}") from exc
        # Diagnostic PID only (flock is the sole authority)
        fh.seek(0)
        fh.truncate()
        fh.write(f"{os.getpid()}\n")
        fh.flush()
        os.fsync(fh.fileno())
        self._lock_fh = fh

    def close(self) -> None:
        """Graceful shutdown: reap daemon-owned helper children only, preserve receipts,
        release .daemon.lock, and NEVER write terminal.flag or tear down peer panes.
        """
        self._reap_helper_children()
        if self._lock_fh is not None:
            try:
                self._log_event({"event": "daemon_stopped", "pid": os.getpid()})
            except Exception:
                pass
            try:
                fcntl.flock(self._lock_fh.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
            try:
                self._lock_fh.close()
            except OSError:
                pass
            self._lock_fh = None

    def _reap_helper_children(self) -> None:
        for proc in list(self._helper_children):
            if proc.poll() is None:
                try:
                    proc.terminate()
                except OSError:
                    pass
                try:
                    proc.wait(timeout=3.0)
                except subprocess.TimeoutExpired:
                    try:
                        proc.kill()
                        proc.wait(timeout=2.0)
                    except OSError:
                        pass
            self._helper_children.remove(proc)

    def _spawn_helper(self, cmd: list[str], *, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env or self.env,
        )
        self._helper_children.append(proc)
        try:
            out, err = proc.communicate()
            return subprocess.CompletedProcess(cmd, proc.returncode, out, err)
        finally:
            if proc in self._helper_children:
                self._helper_children.remove(proc)

    def _default_send_prompt(self, target_brain: str, text: str) -> int:
        res = self._spawn_helper(["/bin/bash", str(SEND_PROMPT_SH), target_brain, text])
        return res.returncode

    @contextlib.contextmanager
    def _ledger_lock(self):
        self.ledger_lock_path.parent.mkdir(parents=True, exist_ok=True)
        with self.ledger_lock_path.open("a+", encoding="utf-8") as fh:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)

    def _log_event(self, record: dict[str, Any]) -> None:
        _fsync_append_jsonl(self.events_path, record)
        if record.get("escalate") and self._notify_owner_fn is not None:
            self._notify_owner_fn(record)

    def _log_transient_refusal_once(self, rid: str, reason: str, record: dict[str, Any]) -> None:
        key = (rid, reason)
        if key in self._logged_transient_refusals:
            return
        self._logged_transient_refusals.add(key)
        self._log_event(record)

    def _record_terminal_refusal(self, rid: str, kind: str, reason: str, record: dict[str, Any]) -> None:
        """Persist a terminal 'refused' receipt (L1) so repeated 0.5s ticks never flood events."""
        _fsync_append_jsonl(
            self.receipts_path,
            {"event": "refused", "request_id": rid, "kind": kind, "reason": reason},
        )
        self._log_event(record)

    def _load_receipts(self) -> tuple[set[str], set[str], set[str]]:
        intents: set[str] = set()
        completed: set[str] = set()
        refused: set[str] = set()
        for row in _read_jsonl(self.receipts_path):
            rid = row.get("request_id")
            if not isinstance(rid, str) or not rid:
                continue
            ev = row.get("event")
            if ev == "intent":
                intents.add(rid)
            elif ev == "completed":
                completed.add(rid)
            elif ev == "refused":
                refused.add(rid)
        return intents, completed, refused

    def _load_repair_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for row in _read_jsonl(self.repair_ledger_path):
            if row.get("event") == "repair_reserved":
                brain = row.get("brain")
                if isinstance(brain, str) and brain:
                    counts[brain] = counts.get(brain, 0) + 1
        return counts

    def _load_escalated_repairs(self) -> set[str]:
        escalated: set[str] = set()
        for row in _read_jsonl(self.events_path):
            if row.get("event") == "repair_escalated":
                brain = row.get("brain")
                if isinstance(brain, str) and brain:
                    escalated.add(brain)
        return escalated

    def _init_watchdog(
        self,
        *,
        stall_timeout_seconds: float,
        ping_grace_seconds: float,
        watchdog_kwargs: dict[str, Any],
    ) -> None:
        kw = dict(watchdog_kwargs)
        orig_stop = kw.pop("stop_fn", None)
        orig_notify = kw.pop("notify_monitor_fn", None)

        def wrapped_stop(brain: str) -> None:
            current = self._load_repair_counts().get(brain, 0)
            _fsync_append_jsonl(
                self.repair_ledger_path,
                {"event": "repair_reserved", "brain": brain, "attempt": current + 1},
            )
            if orig_stop is not None:
                orig_stop(brain)

        def wrapped_notify(ev: dict[str, Any]) -> None:
            ev_name = ev.get("event")
            brain = str(ev.get("brain") or "")
            if ev_name == "escalate_owner" and brain:
                if brain in self._escalated_repairs:
                    return
                self._escalated_repairs.add(brain)
                self._log_event({"event": "repair_escalated", "brain": brain, "escalate": True, "detail": ev})
            if orig_notify is not None:
                orig_notify(ev)

        wd = WD.ReferenceMonitorWatchdog(
            repo_root=self.repo_root,
            run_id=self.run_id,
            brains=self._repair_brains,
            max_respawns=self._max_respawns,
            stall_timeout_seconds=stall_timeout_seconds,
            ping_grace_seconds=ping_grace_seconds,
            stop_fn=wrapped_stop,
            notify_monitor_fn=wrapped_notify,
            discovery_only=(self._max_respawns == 0),
            **kw,
        )
        # Seed respawn_counts from durable write-ahead repair ledger (never reset on restart)
        durable_counts = self._load_repair_counts()
        for brain, count in durable_counts.items():
            wd.respawn_counts[brain] = count
        # DoorbellBroker is the sole post wakeup source (never run watchdog as a second post dispatcher)
        wd.scan_monitor_posts = lambda: []
        self.watchdog = wd

    def _fresh_monitor_and_leases(self, *, need_leases: bool = False) -> tuple[Any, Any | None]:
        """Must be called while holding self._ledger_lock()."""
        mon = RM.ReferenceMonitor(self.repo_root, self.run_id, replay_ledger=True)
        if not mon.approved_contract_hash or not mon.approved_contract:
            raise DaemonError("no owner-approved Goal Contract in ledger")
        if self.expected_contract_hash and mon.approved_contract_hash != self.expected_contract_hash:
            raise DaemonError(
                f"contract_sha256 changed: expected {self.expected_contract_hash}, ledger has {mon.approved_contract_hash}"
            )
        if mon.active_overrides:
            raise DaemonError("active owner break-glass override cannot be consumed by automatic daemon actions")
        lease_mgr = None
        if need_leases:
            lease_mgr = LM.LeaseManager(
                self.repo_root,
                self.run_id,
                mon.approved_contract,
                approved_contract_hash=mon.approved_contract_hash,
                monitor=mon,
            )
            for brain_name, entry in self.brain_entries.items():
                if brain_name not in lease_mgr.registered_brains:
                    lease_mgr.register_brain(
                        brain_name,
                        initial_write_set=list(entry.get("write") or []),
                        web_enabled=bool(entry.get("web_enabled", False)),
                        has_raw_kb_input=bool(entry.get("has_raw_kb_input", False)),
                    )
        return mon, lease_mgr

    def _resolve_required_phase(self, dispatch_kind: str, approved_contract: dict[str, Any]) -> str | None:
        """Derive required phase strictly from monitor-side allowlist (or owner-approved contract).
        Returns None ONLY for explicitly PHASE_EXEMPT_DISPATCH_KINDS.
        Raises DaemonError on unknown dispatch_kind (fail closed).
        """
        dk = str(dispatch_kind or "").strip()
        if dk in PHASE_EXEMPT_DISPATCH_KINDS:
            return None
        phase_map = dict(DISPATCH_KIND_TO_PHASE)
        contract_map = approved_contract.get("dispatch_kind_to_phase")
        if isinstance(contract_map, dict):
            for k, v in contract_map.items():
                if isinstance(k, str) and isinstance(v, str) and v.strip():
                    phase_map[k.strip()] = v.strip()
        if dk not in phase_map:
            raise DaemonError(f"unknown dispatch_kind {dk!r} refused fail-closed")
        return phase_map[dk]

    def _validate_requester_post_pointer(self, requester_brain: str, post_path: str) -> str:
        """Validate an optional passive-data pointer strictly inside requester_brain's own posts/."""
        raw = RM.validate_safe_display_text(post_path).strip()
        if not raw or raw.startswith("/") or ".." in pathlib.PurePosixPath(raw).parts:
            raise DaemonError(f"invalid post_path {post_path!r}")
        parts = pathlib.PurePosixPath(raw).parts
        if len(parts) != 2 or parts[0] != "posts" or not parts[1].endswith(".json"):
            raise DaemonError(f"post_path must be 'posts/<file>.json' inside requester posts/: {post_path!r}")
        posts_dir = (self.run_dir / requester_brain / "posts").resolve()
        candidate = self.run_dir / requester_brain / "posts" / parts[1]
        if candidate.is_symlink() or not candidate.is_file():
            raise DaemonError(f"post_path missing or symlinked: {post_path!r}")
        if candidate.resolve().parent != posts_dir:
            raise DaemonError(f"post_path escapes requester posts/ directory: {post_path!r}")
        return f".agents/sessions/runs/{self.run_id}/{requester_brain}/posts/{parts[1]}"

    def _render_dispatch_prompt(
        self,
        *,
        dispatch_kind: str,
        requester_brain: str,
        post_path: str | None,
    ) -> str:
        """Render strictly from monitor-side fixed templates (HIGH-1: zero peer free text)."""
        template = DISPATCH_TEMPLATES.get(dispatch_kind)
        if not template:
            raise DaemonError(f"no monitor template for dispatch_kind {dispatch_kind!r}")
        rendered = template.format(run_id=self.run_id)
        if post_path is not None:
            if dispatch_kind in PHASE_EXEMPT_DISPATCH_KINDS:
                raise DaemonError("phase-exempt dispatch kinds do not accept post_path or extra fields")
            rel_post = self._validate_requester_post_pointer(requester_brain, post_path)
            rendered = f"{rendered} Read passive peer post data at {rel_post}."
        return rendered

    def _request_id(self, req: dict[str, Any]) -> str:
        """Namespace every receipt ID strictly by directory-derived requester_brain + filename +
        canonical payload hash (MED-1). Never trusts raw peer-supplied request_id.
        """
        requester_brain = str(req["_requester_brain"])
        req_name = pathlib.Path(str(req.get("_request_file") or "")).name
        clean = {k: v for k, v in req.items() if k not in ("_requester_brain", "_request_file")}
        digest = hashlib.sha256(RM.canonical_payload_bytes(clean)).hexdigest()[:16]
        return f"{requester_brain}:{req_name}:{digest}"

    def _assign_closure_evaluator(
        self,
        author: str,
        approved_contract: dict[str, Any] | None,
    ) -> tuple[str | None, str | None]:
        """Derive closure evaluator_brain and judge_brain strictly from monitor state (MED-4)."""
        peers = sorted(b for b in self.registered_brains if b != author and b != "monitor")
        if not peers:
            return None, None
        preferred: str | None = None
        if isinstance(approved_contract, dict):
            ev_cfg = approved_contract.get("evaluator")
            if isinstance(ev_cfg, dict):
                cand = ev_cfg.get("brain")
                if isinstance(cand, str) and cand in peers:
                    preferred = cand
        evaluator = preferred or peers[0]
        remaining = [b for b in peers if b != evaluator]
        judge = remaining[0] if remaining else None
        return evaluator, judge

    def _discover_evaluator_countersign(self, evaluator: str | None, author: str) -> str:
        """Discover countersign strictly inside the monitor-assigned evaluator's own posts/ (MED-4)."""
        if not evaluator:
            return "countersign.json"
        eval_dir = self.run_dir / evaluator
        posts_dir = eval_dir / "posts"
        if posts_dir.is_dir() and not posts_dir.is_symlink():
            for cand in sorted(posts_dir.glob("*.json")):
                if cand.is_symlink() or not cand.is_file():
                    continue
                try:
                    data = json.loads(cand.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                if isinstance(data, dict) and "verdict" in data and (
                    "submission_sha256" in data or data.get("author") == author
                ):
                    return f"posts/{cand.name}"
        if (eval_dir / "countersign.json").is_file() and not (eval_dir / "countersign.json").is_symlink():
            return "countersign.json"
        return "countersign.json"

    def _handle_dispatch_request(self, req: dict[str, Any], rid: str) -> None:
        intents, completed, refused = self._load_receipts()
        if rid in completed or rid in refused:
            return
        if rid in intents:
            self._record_terminal_refusal(
                rid,
                "dispatch",
                "incomplete_intent",
                {
                    "event": "escalated_incomplete_intent",
                    "request_id": rid,
                    "kind": "dispatch",
                    "escalate": True,
                },
            )
            return

        requester_brain = str(req["_requester_brain"])
        # HIGH-1: reject ANY free-text prompt/message field from peers
        present_forbidden = sorted(k for k in FORBIDDEN_DISPATCH_TEXT_FIELDS if k in req)
        if present_forbidden:
            reason = f"peer free-text dispatch fields forbidden: {present_forbidden}"
            self._record_terminal_refusal(
                rid,
                "dispatch",
                reason,
                {"event": "dispatch_refused", "request_id": rid, "brain": requester_brain, "reason": reason},
            )
            return

        target_brain = str(req.get("target_brain") or "").strip()
        dispatch_kind = str(req.get("dispatch_kind") or "").strip()
        raw_post_path = req.get("post_path")
        if raw_post_path is not None and not isinstance(raw_post_path, str):
            reason = "post_path must be a string"
            self._record_terminal_refusal(
                rid,
                "dispatch",
                reason,
                {"event": "dispatch_refused", "request_id": rid, "brain": requester_brain, "reason": reason},
            )
            return

        if target_brain not in self.registered_brains:
            reason = f"unregistered target_brain {target_brain!r}"
            self._record_terminal_refusal(
                rid,
                "dispatch",
                reason,
                {"event": "dispatch_refused", "request_id": rid, "brain": requester_brain, "reason": reason},
            )
            return

        try:
            prompt_text = self._render_dispatch_prompt(
                dispatch_kind=dispatch_kind,
                requester_brain=requester_brain,
                post_path=raw_post_path,
            )
        except DaemonError as exc:
            self._record_terminal_refusal(
                rid,
                "dispatch",
                str(exc),
                {"event": "dispatch_refused", "request_id": rid, "brain": requester_brain, "reason": str(exc)},
            )
            return

        with self._ledger_lock():
            try:
                mon, _ = self._fresh_monitor_and_leases(need_leases=False)
                required_phase = self._resolve_required_phase(dispatch_kind, mon.approved_contract)
            except Exception as exc:
                reason = str(exc)
                # Missing Goal Contract is transient; unknown dispatch_kind is permanent
                if "unknown dispatch_kind" in reason:
                    self._record_terminal_refusal(
                        rid,
                        "dispatch",
                        reason,
                        {"event": "dispatch_refused", "request_id": rid, "reason": reason, "escalate": True},
                    )
                else:
                    self._log_transient_refusal_once(
                        rid,
                        reason,
                        {"event": "dispatch_refused", "request_id": rid, "reason": reason, "escalate": True},
                    )
                return

            if required_phase is not None and not mon.has_phase_permit(required_phase):
                reason = f"missing owner-approved phase_permit for phase={required_phase!r}"
                self._log_transient_refusal_once(
                    rid,
                    reason,
                    {
                        "event": "dispatch_refused",
                        "request_id": rid,
                        "reason": reason,
                        "required_phase": required_phase,
                        "escalate": True,
                    },
                )
                return

            # Write-ahead intent receipt before invoking send-prompt.sh
            _fsync_append_jsonl(
                self.receipts_path,
                {
                    "event": "intent",
                    "request_id": rid,
                    "kind": "dispatch",
                    "requester_brain": requester_brain,
                    "target_brain": target_brain,
                    "dispatch_kind": dispatch_kind,
                    "required_phase": required_phase,
                    "contract_sha256": mon.approved_contract_hash,
                },
            )

        rc = self._send_prompt_fn(target_brain, prompt_text)
        if rc == 0:
            _fsync_append_jsonl(
                self.receipts_path,
                {"event": "completed", "request_id": rid, "kind": "dispatch", "status": "dispatched"},
            )
            self._log_event({
                "event": "dispatched",
                "request_id": rid,
                "target_brain": target_brain,
                "dispatch_kind": dispatch_kind,
            })
        else:
            self._record_terminal_refusal(
                rid,
                "dispatch",
                f"send_prompt_rc={rc}",
                {
                    "event": "dispatch_failed",
                    "request_id": rid,
                    "target_brain": target_brain,
                    "rc": rc,
                    "escalate": True,
                },
            )

    def _handle_lease_expand_request(self, req: dict[str, Any], rid: str) -> None:
        intents, completed, refused = self._load_receipts()
        if rid in completed or rid in refused:
            return
        if rid in intents:
            self._record_terminal_refusal(
                rid,
                "lease_expand",
                "incomplete_intent",
                {
                    "event": "escalated_incomplete_intent",
                    "request_id": rid,
                    "kind": "lease_expand",
                    "escalate": True,
                },
            )
            return

        brain = str(req["_requester_brain"])
        rel_path = str(req.get("path") or "").strip()
        effects = list(req.get("effects") or [])
        if not rel_path:
            self._record_terminal_refusal(
                rid,
                "lease_expand",
                "empty path",
                {"event": "lease_refused", "request_id": rid, "brain": brain, "reason": "empty path"},
            )
            return

        with self._ledger_lock():
            try:
                mon, lease_mgr = self._fresh_monitor_and_leases(need_leases=True)
                assert lease_mgr is not None
            except Exception as exc:
                self._log_transient_refusal_once(
                    rid,
                    str(exc),
                    {"event": "lease_refused", "request_id": rid, "brain": brain, "path": rel_path, "reason": str(exc), "escalate": True},
                )
                return

            _fsync_append_jsonl(
                self.receipts_path,
                {
                    "event": "intent",
                    "request_id": rid,
                    "kind": "lease_expand",
                    "brain": brain,
                    "path": rel_path,
                    "contract_sha256": mon.approved_contract_hash,
                },
            )
            try:
                result = lease_mgr.request_expansion(brain, rel_path, effects=effects)
            except Exception as exc:
                # L2: record terminal refused receipt so a failed request_expansion never orphans an intent
                self._record_terminal_refusal(
                    rid,
                    "lease_expand",
                    str(exc),
                    {
                        "event": "lease_refused",
                        "request_id": rid,
                        "brain": brain,
                        "path": rel_path,
                        "reason": str(exc),
                        "escalate": True,
                    },
                )
                return

        status = str(result.get("status") or "")
        _fsync_append_jsonl(
            self.receipts_path,
            {"event": "completed", "request_id": rid, "kind": "lease_expand", "status": status},
        )
        self._log_event({
            "event": "lease_processed",
            "request_id": rid,
            "brain": brain,
            "path": rel_path,
            "status": status,
            "escalate": status not in {"granted", "already_held"},
        })

    def _handle_rec_update_request(self, req: dict[str, Any], rid: str) -> None:
        _, completed, refused = self._load_receipts()
        if rid in completed or rid in refused:
            return
        brain = str(req["_requester_brain"])
        decision_key = str(req.get("decision_key") or "").strip()
        new_position = str(req.get("new_position") or "").strip()
        rationale = str(req.get("rationale") or "").strip()
        new_evidence = list(req.get("new_evidence") or [])
        signer_brain = str(req.get("signer_brain") or "").strip()
        countersign_path = str(req.get("countersign_path") or "").strip()

        ledger = RL.RecLedger(self.repo_root, self.run_id)
        try:
            res = ledger.update_position(
                decision_key,
                updater_brain=brain,
                new_position=new_position,
                rationale=rationale,
                new_evidence=new_evidence,
                signer_brain=signer_brain,
                countersign_path=countersign_path,
            )
        except Exception as exc:
            self._log_transient_refusal_once(
                rid,
                str(exc),
                {
                    "event": "rec_update_refused",
                    "request_id": rid,
                    "brain": brain,
                    "decision_key": decision_key,
                    "reason": str(exc),
                },
            )
            return

        _fsync_append_jsonl(
            self.receipts_path,
            {"event": "completed", "request_id": rid, "kind": "rec_update", "decision_key": decision_key},
        )
        self._log_event({
            "event": "rec_updated",
            "request_id": rid,
            "brain": brain,
            "decision_key": decision_key,
            "seq": res.get("seq"),
        })

    def _handle_close_request(self, req: dict[str, Any], rid: str) -> None:
        _, completed, refused = self._load_receipts()
        if rid in completed or rid in refused:
            return
        brain = str(req["_requester_brain"])
        submission = req.get("submission")
        if not isinstance(submission, dict):
            self._record_terminal_refusal(
                rid,
                "close",
                "missing submission",
                {"event": "close_refused", "request_id": rid, "brain": brain, "reason": "missing submission"},
            )
            return

        # Monitor-derived facts ONLY (MED-4: IGNORE request evaluator_brain, judge_brain, countersign_path, process_exited)
        entry = self.brain_entries.get(brain, {})
        write_set = [str(w).rstrip("/") for w in (entry.get("write") or []) if str(w).rstrip("/")]
        effects = list(entry.get("effects") or [])
        process_exited = bool(self._is_process_exited_fn(brain))

        with self._ledger_lock():
            try:
                mon, lease_mgr = self._fresh_monitor_and_leases(need_leases=True)
                assert lease_mgr is not None
                evaluator_brain, judge_brain = self._assign_closure_evaluator(brain, mon.approved_contract)
                countersign_path = self._discover_evaluator_countersign(evaluator_brain, brain)
                if process_exited:
                    lease_mgr.confirm_process_exit(brain)
                max_rounds = int((mon.approved_contract.get("budget") or {}).get("max_rounds") or 8)
                gate = CG.ClosureGate(
                    self.repo_root,
                    self.run_id,
                    max_rounds=max_rounds,
                    cache_home=self.cache_home,
                    registered_brains=self.registered_brains,
                    lease_manager=lease_mgr,
                )
                result = gate.close(
                    brain,
                    submission,
                    write_set=write_set,
                    effects=effects,
                    evaluator_brain=evaluator_brain,
                    countersign_path=countersign_path,
                    judge_brain=judge_brain,
                    pane_alive=not process_exited,
                    process_exited=process_exited,
                )
            except Exception as exc:
                self._log_transient_refusal_once(
                    rid,
                    str(exc),
                    {"event": "close_refused", "request_id": rid, "brain": brain, "reason": str(exc)},
                )
                return

        ev = str(result.get("event") or "")
        if ev == "terminal":
            _fsync_append_jsonl(
                self.receipts_path,
                {"event": "completed", "request_id": rid, "kind": "close", "brain": brain, "state": result.get("state")},
            )
            self._log_event({"event": "brain_closed", "request_id": rid, "brain": brain, "result": result})
        else:
            self._log_transient_refusal_once(
                rid,
                ev or "not_terminal",
                {"event": "close_refused", "request_id": rid, "brain": brain, "result": result},
            )

    def _process_requests(self) -> None:
        _, completed, refused = self._load_receipts()
        ingress_mon = RM.ReferenceMonitor(self.repo_root, self.run_id, replay_ledger=False)
        for brain in self.registered_brains:
            reqs, errs = ingress_mon.ingest_brain_requests(brain)
            for err in errs:
                self._log_transient_refusal_once(
                    f"{brain}:{err.get('file', '')}",
                    str(err.get("error", "")),
                    {"event": "request_ingest_error", "brain": brain, **err},
                )
            for req in reqs:
                rid = self._request_id(req)
                if rid in completed or rid in refused:
                    continue
                kind = str(req.get("kind") or "").strip()
                if kind in OWNER_ONLY_REQUEST_KINDS or kind not in ALLOWED_REQUEST_KINDS:
                    self._record_terminal_refusal(
                        rid,
                        kind or "unknown",
                        "forged_or_owner_only",
                        {
                            "event": "forged_or_owner_only_rejected",
                            "request_id": rid,
                            "brain": brain,
                            "kind": kind,
                        },
                    )
                    continue
                if kind == "dispatch":
                    self._handle_dispatch_request(req, rid)
                elif kind == "lease_expand":
                    self._handle_lease_expand_request(req, rid)
                elif kind == "rec_update":
                    self._handle_rec_update_request(req, rid)
                elif kind == "close":
                    self._handle_close_request(req, rid)

    def run_once(self) -> dict[str, Any]:
        """Execute one serialized reconciliation sweep across broker, watchdog, and requests."""
        broker_events: list[dict[str, Any]] = []
        self.broker.scan_and_dispatch(broker_events.append)
        for ev in broker_events:
            self._log_event({"event": "broker_event", "detail": ev})
        if self.broker.stopped and not self.repair_halted:
            self.repair_halted = True
            self._log_event({"event": "repair_halted_on_broker_stop"})

        wd_events: list[dict[str, Any]] = []
        if self.watchdog is not None and not self.repair_halted:
            wd_res = self.watchdog.poll_once()
            wd_events = list(wd_res.get("brains") or []) if isinstance(wd_res, dict) else []
            for wev in wd_events:
                if isinstance(wev, dict) and wev.get("event") == "escalate_owner":
                    brain = str(wev.get("brain") or "")
                    if brain and brain not in self._escalated_repairs:
                        self._escalated_repairs.add(brain)
                        self._log_event({
                            "event": "repair_escalated",
                            "brain": brain,
                            "escalate": True,
                            "detail": wev,
                        })

        self._process_requests()
        return {
            "broker_events": broker_events,
            "watchdog_events": wd_events,
            "repair_halted": self.repair_halted,
            "terminal": (self.monitor_dir / "terminal.flag").is_file(),
        }

    def run_forever(self, *, max_ticks: int | None = None) -> int:
        """Foreground loop until SIGTERM/SIGINT/SIGHUP, terminal.flag, or max_ticks."""
        def _handle_sig(_signum: int, _frame: Any) -> None:
            self._stop_requested = True

        prev_handlers: dict[int, Any] = {}
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            prev_handlers[sig] = signal.getsignal(sig)
            signal.signal(sig, _handle_sig)

        ticks = 0
        try:
            while not self._stop_requested:
                summary = self.run_once()
                ticks += 1
                if summary["terminal"]:
                    break
                if max_ticks is not None and ticks >= max_ticks:
                    break
                if self._stop_requested:
                    break
                time.sleep(self.poll_interval_seconds)
        finally:
            for sig, prev in prev_handlers.items():
                signal.signal(sig, prev)
            self.close()
        return 0


def build_cli_daemon(args: argparse.Namespace, *, sandbox_check_fn: Callable[[], bool] | None = None) -> ReferenceMonitorDaemon:
    """Construct a production ReferenceMonitorDaemon wired with real Herdr transports (MED-2)."""
    roster = json.loads(args.roster.read_text(encoding="utf-8"))
    expected_contract_hash: str | None = None
    if args.contract is not None:
        contract = json.loads(args.contract.read_text(encoding="utf-8"))
        expected_contract_hash = hashlib.sha256(RM.canonical_payload_bytes(contract)).hexdigest()
    repair_brains = None
    if args.brains_json is not None:
        repair_brains = json.loads(args.brains_json.read_text(encoding="utf-8"))

    # HIGH 5: Reconcile explicit/default pane-map strictly against roster state_dir (allowing legacy reads only for verified legacy runs)
    real_repo = args.repo_root.resolve()
    roster_sd_raw = roster.get("state_dir") if isinstance(roster, dict) else None
    if not isinstance(roster_sd_raw, str) or not roster_sd_raw.strip():
        raise ValueError("roster missing non-empty state_dir")
    roster_sd = pathlib.PurePosixPath(roster_sd_raw.strip().rstrip("/"))
    if roster_sd.is_absolute() or ".." in roster_sd.parts:
        raise ValueError(f"unsafe roster state_dir: {roster_sd_raw!r}")
    sd_posix = roster_sd.as_posix()
    canonical_sd = f".agents/sessions/runs/{args.run_id}/state"
    legacy_sd = f".agents/memory/{args.run_id}"
    if sd_posix.casefold() not in (canonical_sd.casefold(), legacy_sd.casefold()):
        raise ValueError(f"roster state_dir {sd_posix!r} must match {canonical_sd!r} (or verified legacy {legacy_sd!r})")
    _assert_no_symlink_components(real_repo, roster_sd, label="roster state_dir")
    expected_state_dir = (real_repo / sd_posix).resolve()
    expected_map = expected_state_dir / "pane-map.md"

    pane_map_path = args.pane_map
    if pane_map_path is not None:
        pane_map_path = _validate_pane_map_path(pane_map_path, expected_state_dir, label="explicit --pane-map")
    elif expected_map.is_file() and not expected_map.is_symlink():
        pane_map_path = _validate_pane_map_path(expected_map, expected_state_dir, label="default pane-map")

    registered = _extract_registered_brains(roster)
    is_process_exited_fn = _make_herdr_process_exited_fn(
        registered,
        pane_map_path=pane_map_path,
        expected_state_dir=expected_state_dir,
        brains_cfg=repair_brains,
    )

    watchdog_kwargs: dict[str, Any] = {}
    if repair_brains:
        stop_fn, is_alive_fn, spawn_fn = WD._make_herdr_transport(repair_brains, repo_root=args.repo_root)
        watchdog_kwargs = {
            "pane_get_fn": _default_herdr_pane_probe,
            "stop_fn": stop_fn,
            "is_alive_fn": is_alive_fn,
            "spawn_fn": spawn_fn,
        }

    return ReferenceMonitorDaemon(
        repo_root=args.repo_root,
        run_id=args.run_id,
        roster=roster,
        expected_contract_hash=expected_contract_hash,
        post_budget=args.post_budget,
        poll_interval_seconds=args.poll_interval,
        cache_home=args.cache_home,
        repair_brains=repair_brains,
        max_respawns=args.max_respawns,
        sandbox_check_fn=sandbox_check_fn,
        is_process_exited_fn=is_process_exited_fn,
        watchdog_kwargs=watchdog_kwargs,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Out-of-sandbox Reference Monitor foreground daemon.")
    parser.add_argument("--repo-root", type=pathlib.Path, required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--roster", type=pathlib.Path, required=True)
    parser.add_argument("--contract", type=pathlib.Path, default=None)
    parser.add_argument("--pane-map", type=pathlib.Path, default=None)
    parser.add_argument("--post-budget", type=int, default=48)
    parser.add_argument("--poll-interval", type=float, default=0.5)
    parser.add_argument("--cache-home", type=pathlib.Path, default=None)
    parser.add_argument("--brains-json", type=pathlib.Path, default=None)
    parser.add_argument("--max-respawns", type=int, default=1)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args(argv)

    try:
        daemon = build_cli_daemon(args)
    except DaemonError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    if args.once:
        try:
            summary = daemon.run_once()
            print(json.dumps(summary, sort_keys=True))
            return 0
        finally:
            daemon.close()

    return daemon.run_forever()


if __name__ == "__main__":
    raise SystemExit(main())
