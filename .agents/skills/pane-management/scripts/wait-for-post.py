#!/usr/bin/env python3
"""Event-driven single-brain post waiter for Tier 1 Peer-Brains runs.

Waits for one new valid immutable JSON post under
`.agents/sessions/runs/<run>/<brain>/posts/` relative to a pre-dispatch baseline
(`--after-file` exclusion set or `--after-seq` numeric cutoff). Uses macOS
stdlib `select.kqueue` vnode notifications with a bounded 0.5 s reconciliation
fallback, fd-pinned no-follow reads reusing doorbell-broker validation, and
optional independent `--detect-idle` observation.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import math
import os
import pathlib
import re
import select
import signal
import stat
import subprocess
import sys
import threading
import time
import unicodedata
from typing import Any, Callable

SCRIPTS_DIR = pathlib.Path(__file__).resolve().parent
DOORBELL_BROKER_PY = SCRIPTS_DIR / "doorbell-broker.py"
HERDR_HELPERS_PY = SCRIPTS_DIR / "herdr_helpers.py"

RECONCILE_INTERVAL_SECONDS = 0.5
IDLE_CONFIRM_SECONDS = 1.0
IDLE_MIN_SAMPLES = 2
IDLE_PROBE_INTERVAL_SECONDS = 0.5
HERDR_SUBPROCESS_TIMEOUT_SECONDS = 10.0

SEQ_FILENAME_RE = re.compile(r"^([0-9]+)-(.+)\.json$")
NON_NEG_INT_RE = re.compile(r"^[0-9]+$")


def _load_module(name: str, path: pathlib.Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


DB = _load_module("doorbell_broker_waiter", DOORBELL_BROKER_PY)
HH = _load_module("herdr_helpers_waiter", HERDR_HELPERS_PY)


class ConfigError(ValueError):
    """CLI or explicit configuration error (exit code 2)."""


class OperationalError(RuntimeError):
    """Directory open/watch/read/topology failure (exit code 1)."""


class _TerminatedBySignal(BaseException):
    """Raised on SIGTERM so finally blocks run child and fd cleanup before exit 143."""


def _sanitize_detail(exc: BaseException, max_len: int = 240) -> str:
    raw = f"{type(exc).__name__}:{exc}"
    cleaned = "".join(
        " " if ch in ("\r", "\n", "\t")
        else "" if unicodedata.category(ch) in ("Cc", "Cf", "Cs", "Zl", "Zp")
        else ch
        for ch in raw
    )
    return " ".join(cleaned.split())[:max_len]


class _SingleOptionAction(argparse.Action):
    """Reject repeated singleton CLI flags fail-closed."""

    def __call__(self, parser, namespace, values, option_string=None):
        seen = getattr(namespace, "_seen_singletons", None)
        if seen is None:
            seen = set()
            setattr(namespace, "_seen_singletons", seen)
        if self.dest in seen:
            raise argparse.ArgumentError(self, f"flag {option_string} may not be repeated")
        seen.add(self.dest)
        setattr(namespace, self.dest, values)


def _reject_nonfinite_floats(value: Any) -> None:
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("nonstandard JSON float constant (NaN/Infinity)")
    elif isinstance(value, dict):
        for v in value.values():
            _reject_nonfinite_floats(v)
    elif isinstance(value, list):
        for item in value:
            _reject_nonfinite_floats(item)


def validate_post_shape(post: dict[str, Any]) -> None:
    """Validate waiter-level post structure on top of doorbell-broker.read_post."""
    _reject_nonfinite_floats(post)
    body = post.get("body")
    if not isinstance(body, str) or not body.strip():
        raise ValueError("post body must be a nonblank string")
    if "status" in post:
        status = post["status"]
        if not isinstance(status, str) or status not in DB.STATUS_POSTS:
            raise ValueError(f"unrecognized status: {status!r}")
    for field in ("target", "peer"):
        if field in post:
            val = post[field]
            if val is not None and not isinstance(val, str):
                raise ValueError(f"{field} must be a string or null")


def _open_posts_dir_fd(repo_root: pathlib.Path, run_id: str, brain: str) -> tuple[int, tuple[int, int]]:
    """Open `.agents/sessions/runs/<run>/<brain>/posts` one component at a time with O_DIRECTORY|O_NOFOLLOW."""
    if not hasattr(os, "O_NOFOLLOW") or not hasattr(os, "O_DIRECTORY"):
        raise OperationalError("platform lacks O_NOFOLLOW/O_DIRECTORY primitives")
    dir_flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY
    try:
        cur_fd = os.open(str(repo_root), os.O_RDONLY | os.O_DIRECTORY)
    except OSError as exc:
        raise OperationalError(f"cannot open repo root {repo_root}: {exc}") from exc

    components = (".agents", "sessions", "runs", run_id, brain, "posts")
    try:
        for comp in components:
            nxt = os.open(comp, dir_flags, dir_fd=cur_fd)
            os.close(cur_fd)
            cur_fd = nxt
        st = os.fstat(cur_fd)
        if not stat.S_ISDIR(st.st_mode):
            os.close(cur_fd)
            raise OperationalError("posts target is not a directory")
        return cur_fd, (st.st_dev, st.st_ino)
    except OSError as exc:
        try:
            os.close(cur_fd)
        except OSError:
            pass
        raise OperationalError(f"cannot safely open posts directory for {run_id}/{brain}: {exc}") from exc


def _verify_posts_dir_identity(
    repo_root: pathlib.Path,
    run_id: str,
    brain: str,
    posts_fd: int,
    expected_id: tuple[int, int],
) -> None:
    """Confirm the pinned posts fd is still live and matches the live directory path."""
    try:
        st_pinned = os.fstat(posts_fd)
    except OSError as exc:
        raise OperationalError(f"pinned posts directory unavailable: {exc}") from exc
    if st_pinned.st_nlink == 0:
        raise OperationalError("watched posts directory was deleted")
    check_fd, live_id = _open_posts_dir_fd(repo_root, run_id, brain)
    os.close(check_fd)
    if live_id != expected_id:
        raise OperationalError("watched posts directory was replaced or moved")


def _candidate_names(
    posts_fd: int,
    *,
    after_files: frozenset[str] | None,
    after_seq: int | None,
) -> list[str]:
    """List eligible candidate `.json` basenames in deterministic order."""
    try:
        entries = os.listdir(posts_fd)
    except OSError as exc:
        raise OperationalError(f"failed to list posts directory: {exc}") from exc

    if after_seq is not None:
        numbered: list[tuple[int, str]] = []
        for name in entries:
            if name.startswith(".") or not DB.safe_token(name) or not name.endswith(".json"):
                continue
            m = SEQ_FILENAME_RE.fullmatch(name)
            if not m:
                continue
            seq = int(m.group(1))
            if seq > after_seq:
                numbered.append((seq, name))
        numbered.sort(key=lambda pair: (pair[0], pair[1]))
        return [name for _, name in numbered]

    assert after_files is not None
    eligible = [
        name
        for name in entries
        if name not in after_files
        and not name.startswith(".")
        and DB.safe_token(name)
        and name.endswith(".json")
    ]
    eligible.sort()
    return eligible


def _scan_posts(
    posts_fd: int,
    *,
    run_id: str,
    brain: str,
    after_files: frozenset[str] | None,
    after_seq: int | None,
    pending_rejected: dict[str, float],
    now: float,
    reconcile_interval: float,
) -> tuple[int, dict[str, Any]] | None:
    """Scan pinned posts_fd and return the first valid post (0) or matured rejection (5)."""
    candidates = _candidate_names(posts_fd, after_files=after_files, after_seq=after_seq)
    candidate_set = set(candidates)
    for stale in [k for k in pending_rejected if k not in candidate_set]:
        del pending_rejected[stale]

    matured_rejection: tuple[str, str, str] | None = None
    for name in candidates:
        failure_exc: BaseException | None = None
        reason = ""
        try:
            post, digest = DB.read_post(posts_fd, name)
        except FileNotFoundError:
            pending_rejected.pop(name, None)
            continue
        except (OSError, ValueError, RecursionError) as exc:
            reason = "unreadable"
            failure_exc = exc
        else:
            try:
                validate_post_shape(post)
            except (ValueError, RecursionError) as exc:
                reason = "invalid_shape"
                failure_exc = exc

        if failure_exc is None:
            pending_rejected.pop(name, None)
            rel_path = (DB.RUNS / run_id / brain / "posts" / name).as_posix()
            return 0, {
                "event": "post",
                "run": run_id,
                "brain": brain,
                "path": rel_path,
                "sha256": digest,
            }

        first_failed = pending_rejected.get(name)
        if first_failed is None:
            pending_rejected[name] = now
        elif (now - first_failed) >= reconcile_interval and matured_rejection is None:
            matured_rejection = (name, reason, _sanitize_detail(failure_exc))

    if matured_rejection is not None:
        rej_name, rej_reason, rej_detail = matured_rejection
        rel_path = (DB.RUNS / run_id / brain / "posts" / rej_name).as_posix()
        return 5, {
            "event": "post_rejected",
            "run": run_id,
            "brain": brain,
            "path": rel_path,
            "reason": rej_reason,
            "detail": rej_detail,
        }
    return None


class _IdleProbeController:
    """Bounded single-flight background Herdr idle observer with clean subprocess teardown."""

    def __init__(
        self,
        *,
        pane_id: str | None = None,
        resolve_label: str | None = None,
        label_runner: Callable[..., Any] | None = None,
        engine: str = "",
        probe_fn: Callable[[str, str], str] | None = None,
        clock_fn: Callable[[], float] = time.monotonic,
        probe_interval: float = IDLE_PROBE_INTERVAL_SECONDS,
        idle_confirm_seconds: float = IDLE_CONFIRM_SECONDS,
        min_idle_samples: int = IDLE_MIN_SAMPLES,
    ) -> None:
        self.pane_id = pane_id or ""
        self._resolve_label = resolve_label
        self._label_runner = label_runner
        self.engine = engine.strip().lower()
        self._custom_probe_fn = probe_fn
        self.clock_fn = clock_fn
        self.probe_interval = probe_interval
        self.idle_confirm_seconds = idle_confirm_seconds
        self.min_idle_samples = min_idle_samples

        self._stop_event = threading.Event()
        self._idle_event = threading.Event()
        self._lock = threading.Lock()
        self._active_proc: subprocess.Popen[str] | None = None
        self._manifest_none: bool | None = True if self.engine in HH.MANIFEST_NONE_ENGINES else None
        self._warned_unavailable = False
        self._seen_working = False
        self._idle_since: float | None = None
        self._idle_samples = 0
        self._thread: threading.Thread | None = None

    @property
    def idle_triggered(self) -> bool:
        return self._idle_event.is_set()

    def _run_herdr(self, cmd: list[str], timeout: float = HERDR_SUBPROCESS_TIMEOUT_SECONDS) -> tuple[int, str]:
        if self._stop_event.is_set():
            return -1, ""
        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
        except (FileNotFoundError, OSError):
            return -1, ""
        with self._lock:
            if self._stop_event.is_set():
                try:
                    proc.terminate()
                except OSError:
                    pass
                try:
                    proc.wait(timeout=1.0)
                except (subprocess.TimeoutExpired, OSError):
                    try:
                        proc.kill()
                    except OSError:
                        pass
                return -1, ""
            self._active_proc = proc
        try:
            stdout, _ = proc.communicate(timeout=timeout)
            return proc.returncode, stdout or ""
        except subprocess.TimeoutExpired:
            try:
                proc.terminate()
                proc.communicate(timeout=1.0)
            except (subprocess.TimeoutExpired, OSError):
                try:
                    proc.kill()
                    proc.communicate(timeout=1.0)
                except (subprocess.TimeoutExpired, OSError):
                    pass
            return -1, ""
        finally:
            with self._lock:
                if self._active_proc is proc:
                    self._active_proc = None

    def _default_probe(self) -> str:
        rc, out = self._run_herdr(["herdr", "pane", "get", self.pane_id])
        if rc != 0 or not out.strip():
            self._warn_once("idle observation unavailable: herdr pane get failed")
            return "unknown"
        try:
            data = json.loads(out)
        except ValueError:
            self._warn_once("idle observation unavailable: malformed herdr JSON")
            return "unknown"
        pane = data.get("result", {}).get("pane")
        if not isinstance(pane, dict):
            self._warn_once("idle observation unavailable: missing pane object")
            return "unknown"

        raw_status = str(pane.get("agent_status") or "").strip().lower()
        agent_name = str(pane.get("agent") or self.engine or "").strip().lower()

        if self._manifest_none is None:
            if agent_name in HH.MANIFEST_NONE_ENGINES:
                self._manifest_none = True
            else:
                rc_exp, out_exp = self._run_herdr(["herdr", "agent", "explain", self.pane_id])
                if rc_exp == 0:
                    self._manifest_none = any(
                        ln.strip().startswith("manifest: none") for ln in out_exp.splitlines()
                    )
                else:
                    self._manifest_none = False

        if self._manifest_none:
            if raw_status in ("dead", "exited", "blocked", "done"):
                return "unknown"
            rc_scr, screen_text = self._run_herdr(["herdr", "pane", "read", self.pane_id, "--lines", "45"])
            if rc_scr != 0 or not screen_text.strip():
                self._warn_once("idle observation unavailable: empty or failed screen read for manifest-none pane")
                return "unknown"
            if HH.has_braille_spinner(screen_text):
                return "working"
            return "idle"

        if raw_status == "working":
            return "working"
        if raw_status == "idle":
            return "idle"
        return "unknown"

    def _warn_once(self, message: str) -> None:
        if not self._warned_unavailable:
            self._warned_unavailable = True
            print(f"wait-for-post: {message}", file=sys.stderr, flush=True)

    def record_sample(self, state: str, now: float) -> bool:
        """Advance idle state machine with one sample (`working|idle|unknown`)."""
        norm = (state or "unknown").strip().lower()
        if norm == "working":
            self._seen_working = True
            self._idle_since = None
            self._idle_samples = 0
            return False
        if norm == "idle":
            if not self._seen_working:
                return False
            if self._idle_since is None:
                self._idle_since = now
                self._idle_samples = 1
                return False
            self._idle_samples += 1
            if self._idle_samples >= self.min_idle_samples and (now - self._idle_since) >= self.idle_confirm_seconds:
                self._idle_event.set()
                return True
            return False
        # Any unknown/error/dead/done/blocked breaks continuous idle
        self._idle_since = None
        self._idle_samples = 0
        return False

    def _resolve_pane_in_background(self) -> bool:
        if self.pane_id:
            return True
        if not self._resolve_label:
            return False
        if self._label_runner is not None:
            resolved_id, reason = HH.find_pane_by_label_strict(self._resolve_label, runner=self._label_runner)
        else:
            def _bounded_runner(cmd, **_kwargs):
                rc, out = self._run_herdr(cmd)
                return subprocess.CompletedProcess(cmd, rc, stdout=out, stderr="")
            resolved_id, reason = HH.find_pane_by_label_strict(self._resolve_label, runner=_bounded_runner)
        if self._stop_event.is_set():
            return False
        if not resolved_id:
            self._warn_once(
                f"idle observation unavailable for {self._resolve_label} ({reason}); continuing post wait"
            )
            return False
        self.pane_id = resolved_id
        return True

    def _loop(self) -> None:
        if not self._resolve_pane_in_background():
            return
        while not self._stop_event.is_set() and not self._idle_event.is_set():
            try:
                if self._custom_probe_fn is not None:
                    state = self._custom_probe_fn(self.pane_id, self.engine)
                else:
                    state = self._default_probe()
            except Exception:
                state = "unknown"
            if self._stop_event.is_set():
                break
            now = self.clock_fn()
            if self.record_sample(state, now):
                break
            self._stop_event.wait(self.probe_interval)

    def start(self) -> None:
        tname = self.pane_id or self._resolve_label or "unknown"
        self._thread = threading.Thread(target=self._loop, name=f"idle-probe-{tname}", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        with self._lock:
            proc = self._active_proc
        if proc is not None:
            try:
                proc.terminate()
            except OSError:
                pass
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            with self._lock:
                proc = self._active_proc
            if proc is not None and proc.poll() is None:
                try:
                    proc.kill()
                    proc.wait(timeout=1.0)
                except (subprocess.TimeoutExpired, OSError):
                    pass


def _resolve_explicit_idle_target(
    *,
    repo_root: pathlib.Path,
    run_id: str,
    brain: str,
    pane_map: pathlib.Path | None,
    pane_id: str | None,
) -> tuple[str | None, str]:
    """Validate explicit --pane-id or --pane-map without invoking Herdr. Returns (None, '') for live label mode."""
    if pane_id is not None:
        if not HH._safe_pane_id(pane_id):
            raise ConfigError(f"invalid --pane-id: {pane_id!r}")
        return pane_id, ""

    if pane_map is not None:
        try:
            parsed = HH.parse_strict_pane_map(pane_map, repo_root=repo_root, run_id=run_id)
        except ValueError as exc:
            raise ConfigError(f"invalid --pane-map: {exc}") from exc
        for row in parsed["verified"]:
            if row["id"] == brain:
                return row["pane_id"], row["engine"]
        raise ConfigError(f"brain {brain!r} not found as launch-verified row in {pane_map}")

    return None, ""


def wait_for_post(
    *,
    repo_root: pathlib.Path,
    run_id: str,
    brain: str,
    after_files: frozenset[str] | None = None,
    after_seq: int | None = None,
    timeout: float = 180.0,
    detect_idle: bool = False,
    pane_map: pathlib.Path | None = None,
    pane_id: str | None = None,
    use_kqueue: bool = True,
    reconcile_interval: float = RECONCILE_INTERVAL_SECONDS,
    probe_fn: Callable[[str, str], str] | None = None,
    label_runner: Callable[..., Any] | None = None,
    clock_fn: Callable[[], float] = time.monotonic,
    idle_probe_interval: float = IDLE_PROBE_INTERVAL_SECONDS,
    idle_confirm_seconds: float = IDLE_CONFIRM_SECONDS,
) -> tuple[int, dict[str, Any]]:
    """Wait for one new valid post or optional idle-without-post / timeout."""
    deadline = clock_fn() + timeout
    root = pathlib.Path(repo_root).resolve(strict=True)
    resolved_pane: str | None = None
    resolved_engine = ""
    if detect_idle:
        resolved_pane, resolved_engine = _resolve_explicit_idle_target(
            repo_root=root,
            run_id=run_id,
            brain=brain,
            pane_map=pane_map,
            pane_id=pane_id,
        )

    posts_fd, expected_dir_id = _open_posts_dir_fd(root, run_id, brain)
    kq = None
    idle_ctrl: _IdleProbeController | None = None
    pending_rejected: dict[str, float] = {}

    try:
        # Register kernel vnode watcher BEFORE initial reconciliation to close subscription races.
        if use_kqueue and hasattr(select, "kqueue") and hasattr(select, "KQ_FILTER_VNODE"):
            try:
                kq = select.kqueue()
                vnode_flags = (
                    select.KQ_NOTE_WRITE
                    | select.KQ_NOTE_EXTEND
                    | select.KQ_NOTE_ATTRIB
                    | select.KQ_NOTE_DELETE
                    | select.KQ_NOTE_RENAME
                    | select.KQ_NOTE_REVOKE
                )
                ev = select.kevent(
                    posts_fd,
                    filter=select.KQ_FILTER_VNODE,
                    flags=select.KQ_EV_ADD | select.KQ_EV_CLEAR,
                    fflags=vnode_flags,
                )
                kq.control([ev], 0, 0)
            except OSError:
                if kq is not None:
                    try:
                        kq.close()
                    except OSError:
                        pass
                kq = None

        # Initial reconciliation catches posts written before waiter startup or kqueue registration.
        outcome = _scan_posts(
            posts_fd,
            run_id=run_id,
            brain=brain,
            after_files=after_files,
            after_seq=after_seq,
            pending_rejected=pending_rejected,
            now=clock_fn(),
            reconcile_interval=reconcile_interval,
        )
        if outcome is not None:
            return outcome

        if detect_idle:
            idle_ctrl = _IdleProbeController(
                pane_id=resolved_pane,
                resolve_label=brain if resolved_pane is None else None,
                label_runner=label_runner,
                engine=resolved_engine,
                probe_fn=probe_fn,
                clock_fn=clock_fn,
                probe_interval=idle_probe_interval,
                idle_confirm_seconds=idle_confirm_seconds,
            )
            idle_ctrl.start()

        topology_loss_flags = (
            getattr(select, "KQ_NOTE_DELETE", 0)
            | getattr(select, "KQ_NOTE_RENAME", 0)
            | getattr(select, "KQ_NOTE_REVOKE", 0)
        )

        while True:
            now = clock_fn()
            remaining = deadline - now
            if remaining <= 0:
                break

            wait_s = min(reconcile_interval, remaining)
            if pending_rejected:
                next_grace = min(
                    max(0.0, (first_ts + reconcile_interval) - now)
                    for first_ts in pending_rejected.values()
                )
                wait_s = min(wait_s, next_grace)

            if kq is not None:
                try:
                    events = kq.control(None, 8, wait_s)
                except OSError as exc:
                    raise OperationalError(f"kqueue wait failed: {exc}") from exc
                for ev in events:
                    if ev.fflags & topology_loss_flags:
                        raise OperationalError("watched posts directory was deleted, renamed, or revoked")
            else:
                time.sleep(wait_s)

            _verify_posts_dir_identity(root, run_id, brain, posts_fd, expected_dir_id)
            outcome = _scan_posts(
                posts_fd,
                run_id=run_id,
                brain=brain,
                after_files=after_files,
                after_seq=after_seq,
                pending_rejected=pending_rejected,
                now=clock_fn(),
                reconcile_interval=reconcile_interval,
            )
            if outcome is not None:
                return outcome

            if idle_ctrl is not None and idle_ctrl.idle_triggered:
                _verify_posts_dir_identity(root, run_id, brain, posts_fd, expected_dir_id)
                outcome = _scan_posts(
                    posts_fd,
                    run_id=run_id,
                    brain=brain,
                    after_files=after_files,
                    after_seq=after_seq,
                    pending_rejected=pending_rejected,
                    now=clock_fn(),
                    reconcile_interval=reconcile_interval,
                )
                if outcome is not None:
                    return outcome
                return 3, {
                    "event": "idle_without_post",
                    "run": run_id,
                    "brain": brain,
                    "pane_id": idle_ctrl.pane_id,
                }

        _verify_posts_dir_identity(root, run_id, brain, posts_fd, expected_dir_id)
        outcome = _scan_posts(
            posts_fd,
            run_id=run_id,
            brain=brain,
            after_files=after_files,
            after_seq=after_seq,
            pending_rejected=pending_rejected,
            now=clock_fn(),
            reconcile_interval=reconcile_interval,
        )
        if outcome is not None:
            return outcome
        return 4, {"event": "timeout", "run": run_id, "brain": brain}
    finally:
        if idle_ctrl is not None:
            idle_ctrl.stop()
        if kq is not None:
            try:
                kq.close()
            except OSError:
                pass
        try:
            os.close(posts_fd)
        except OSError:
            pass


def _parse_cli(argv: list[str] | None = None) -> dict[str, Any]:
    parser = argparse.ArgumentParser(
        prog="wait-for-post.py",
        description="Event-driven single-brain post waiter for Peer-Brains runs.",
    )
    parser.add_argument("--run", dest="run_id", required=True, action=_SingleOptionAction)
    parser.add_argument("--brain", dest="brain", required=True, action=_SingleOptionAction)
    parser.add_argument("--after-file", dest="after_files", action="append", default=None)
    parser.add_argument("--after-seq", dest="after_seq", default=None, action=_SingleOptionAction)
    parser.add_argument("--timeout", dest="timeout", default=None, action=_SingleOptionAction)
    parser.add_argument("--detect-idle", dest="detect_idle", action="store_true")
    parser.add_argument("--pane-map", dest="pane_map", default=None, action=_SingleOptionAction)
    parser.add_argument("--pane-id", dest="pane_id", default=None, action=_SingleOptionAction)
    parser.add_argument("--repo-root", dest="repo_root", default=None, action=_SingleOptionAction)

    args = parser.parse_args(argv)

    if not DB.safe_token(args.run_id):
        raise ConfigError(f"unsafe --run value: {args.run_id!r}")
    if not DB.safe_token(args.brain) or args.brain == "monitor":
        raise ConfigError(f"unsafe or forbidden --brain value: {args.brain!r}")

    has_files = args.after_files is not None
    has_seq = args.after_seq is not None
    if has_files == has_seq:
        raise ConfigError("specify exactly one baseline mode: --after-file or --after-seq")

    after_files_set: frozenset[str] | None = None
    after_seq_int: int | None = None

    if has_files:
        raw_list: list[str] = args.after_files
        if "" in raw_list:
            if len(raw_list) > 1:
                raise ConfigError("--after-file '' (empty baseline) cannot be combined with other --after-file flags")
            after_files_set = frozenset()
        else:
            cleaned: set[str] = set()
            for item in raw_list:
                if (
                    not item
                    or "/" in item
                    or "\\" in item
                    or item in (".", "..")
                    or not item.endswith(".json")
                ):
                    raise ConfigError(f"invalid --after-file basename: {item!r}")
                cleaned.add(item)
            after_files_set = frozenset(cleaned)
    else:
        raw_seq = str(args.after_seq)
        if not NON_NEG_INT_RE.fullmatch(raw_seq):
            raise ConfigError(f"--after-seq must be a non-negative integer, got {raw_seq!r}")
        after_seq_int = int(raw_seq)

    timeout = 180.0
    if args.timeout is not None:
        try:
            timeout = float(args.timeout)
        except ValueError as exc:
            raise ConfigError(f"invalid --timeout: {args.timeout!r}") from exc
        if not math.isfinite(timeout) or timeout <= 0:
            raise ConfigError(f"--timeout must be a finite positive number, got {args.timeout!r}")

    if (args.pane_map is not None or args.pane_id is not None) and not args.detect_idle:
        raise ConfigError("--pane-map and --pane-id require --detect-idle")
    if args.pane_map is not None and args.pane_id is not None:
        raise ConfigError("--pane-map and --pane-id are mutually exclusive")

    repo_root = pathlib.Path(args.repo_root) if args.repo_root is not None else pathlib.Path.cwd()
    pane_map = pathlib.Path(args.pane_map) if args.pane_map is not None else None

    return {
        "repo_root": repo_root,
        "run_id": args.run_id,
        "brain": args.brain,
        "after_files": after_files_set,
        "after_seq": after_seq_int,
        "timeout": timeout,
        "detect_idle": bool(args.detect_idle),
        "pane_map": pane_map,
        "pane_id": args.pane_id,
    }


def main(argv: list[str] | None = None) -> int:
    def _handle_sigint(_signum, _frame):
        raise KeyboardInterrupt

    def _handle_sigterm(_signum, _frame):
        raise _TerminatedBySignal

    prev_sigint = signal.getsignal(signal.SIGINT)
    prev_sigterm = signal.getsignal(signal.SIGTERM)
    signal.signal(signal.SIGINT, _handle_sigint)
    signal.signal(signal.SIGTERM, _handle_sigterm)
    try:
        try:
            cfg = _parse_cli(argv)
        except SystemExit as exc:
            return int(exc.code) if isinstance(exc.code, int) else 2
        except ConfigError as exc:
            print(f"wait-for-post: {exc}", file=sys.stderr, flush=True)
            return 2

        try:
            rc, payload = wait_for_post(**cfg)
        except ConfigError as exc:
            print(f"wait-for-post: {exc}", file=sys.stderr, flush=True)
            return 2
        except (OperationalError, OSError) as exc:
            print(f"wait-for-post: {exc}", file=sys.stderr, flush=True)
            return 1

        print(json.dumps(payload, separators=(",", ":")), flush=True)
        return rc
    except KeyboardInterrupt:
        return 130
    except _TerminatedBySignal:
        return 143
    finally:
        signal.signal(signal.SIGINT, prev_sigint)
        signal.signal(signal.SIGTERM, prev_sigterm)


if __name__ == "__main__":
    raise SystemExit(main())
