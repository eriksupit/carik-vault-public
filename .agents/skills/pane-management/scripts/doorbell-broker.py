#!/usr/bin/env python3
"""Ring for immutable JSON posts without relaying their contents.

Publish completed .json posts by atomic rename. Blind and status posts use
exchange 0. A direct post names a peer in target. The first eligible direction
is the challenge, and the reverse is the only permitted reply (both exchange 1).
The Reference Monitor runs one broker per run, after creating the brain dirs.
"""

import argparse
from contextlib import contextmanager, nullcontext
import hashlib
import json
import os
from pathlib import Path
import re
import select
import shutil
import stat
import subprocess
import sys
import time
import unicodedata


MAX_POST_BYTES = 256 * 1024
RUNS = Path(".agents/sessions/runs")
TOKEN = re.compile(r"[A-Za-z0-9._-]+")
READ_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
DIR_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY
STATUS_POSTS = ("BLOCKED", "DONE", "NEEDS_CONTEXT", "READY")
KNOWN_POST_FIELDS = frozenset(
    {
        "status",
        "state",
        "body",
        "target",
        "peer",
        "verdict",
        "position_change",
        "new_evidence",
        "dod_paths",
        "dod_hashes",
        "blocker",
        "owner_only_fact",
        "author",
        "topic",
    }
)


def safe_token(value):
    return isinstance(value, str) and value not in (".", "..") and TOKEN.fullmatch(value) is not None


@contextmanager
def directory(path, parent=None):
    fd = os.open(path, DIR_FLAGS, dir_fd=parent)
    try:
        yield fd
    finally:
        os.close(fd)


@contextmanager
def posts_directory(run_fd, brain):
    with directory(brain, run_fd) as brain_fd, directory("posts", brain_fd) as posts_fd:
        yield posts_fd


def brains_with_posts(run_fd):
    for brain in sorted(os.listdir(run_fd)):
        if brain == "monitor" or not safe_token(brain):
            continue
        try:
            with posts_directory(run_fd, brain):
                pass
        except OSError:
            continue
        yield brain


def build_fswatch_command(run_dir):
    """Use fswatch batch counts as wake signals; never interpret event paths."""
    run_dir = Path(run_dir).absolute()
    with directory(run_dir) as run_fd:
        paths = [str(run_dir / brain / "posts") for brain in brains_with_posts(run_fd)]
    if not paths:
        raise ValueError("run has no real brain posts directories")
    return ["fswatch", "-o", "--", *paths]


def unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON keys")
    return obj


# Line feed and tab are ordinary in multi-line post bodies; every other control,
# format (bidi), surrogate, and Unicode line/paragraph separator stays refused.
DISPLAY_SAFE_CONTROLS = frozenset("\n\t")


def validate_display(value):
    if isinstance(value, str):
        if any(ch not in DISPLAY_SAFE_CONTROLS
               and unicodedata.category(ch) in ("Cc", "Cf", "Cs", "Zl", "Zp") for ch in value):
            raise ValueError("unsafe display text")
    elif isinstance(value, dict):
        for key, item in value.items():
            validate_display(key)
            validate_display(item)
    elif isinstance(value, list):
        for item in value:
            validate_display(item)


def read_post(posts_fd, name):
    fd = os.open(name, READ_FLAGS, dir_fd=posts_fd)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_POST_BYTES:
            raise ValueError("post is not a bounded, single-link regular file")
        raw = stream.read(MAX_POST_BYTES + 1)
    if len(raw) > MAX_POST_BYTES:
        raise ValueError("post exceeded byte limit during read")
    post = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object)
    if not isinstance(post, dict):
        raise ValueError("post must be a JSON object")
    validate_display(post)
    return post, hashlib.sha256(raw).hexdigest()


class DoorbellBroker:
    def __init__(self, repo_root, run_id, *, post_budget):
        if not safe_token(run_id) or type(post_budget) is not int or post_budget < 1:
            raise ValueError("a safe run ID and a positive integer post budget are required")
        self.repo_root = Path(repo_root).resolve(strict=True)
        self.run_id = run_id
        self.run_relative = RUNS / run_id
        self.run_dir = self.repo_root / self.run_relative
        self.post_budget = post_budget
        self.rung = 0
        self.seen = set()
        self.exchanges = set()
        self.legacy_challengers = set()
        self.stagnant_pairs = set()
        self.stop_reason = None
        with directory(self.run_dir) as run_fd, self.ledger(run_fd) as ledger:
            for line in ledger:
                self.apply_record(json.loads(line))

    @property
    def stopped(self):
        return self.stop_reason is not None

    @contextmanager
    def ledger(self, run_fd):
        with directory("monitor", run_fd) as monitor_fd:
            fd = os.open("doorbell-ledger.jsonl", os.O_RDWR | os.O_APPEND | os.O_CREAT
                         | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600, dir_fd=monitor_fd)
            with os.fdopen(fd, "a+", encoding="utf-8") as stream:
                if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                    raise ValueError("doorbell ledger is not a regular file")
                stream.seek(0)
                yield stream

    def apply_record(self, record):
        if "path" in record:
            self.seen.add(record["path"])
        if record["event"] == "wakeup":
            self.rung += 1
            if "target" in record:
                self.exchanges.add((record["author"], record["target"]))
            elif record.get("exchange") == 1:
                # Pre-hardening rows contain a topic hash but no recoverable target.
                self.legacy_challengers.add(record["author"])
        elif record["event"] == "stop":
            if "pair" in record:
                self.stagnant_pairs.add(tuple(record["pair"]))
            elif "path" not in record:
                self.stop_reason = record["reason"]

    def record(self, ledger, event, **fields):
        record = {"event": event, **fields}
        ledger.write(json.dumps(record) + "\n")
        ledger.flush()
        self.apply_record(record)

    def evidence_exists(self, value):
        if not isinstance(value, str) or not value:
            return False
        path = Path(value)
        if path.is_absolute() or not path.parts or ".." in path.parts:
            return False
        try:
            return (self.repo_root / path).resolve(strict=True).is_relative_to(self.repo_root)
        except (OSError, RuntimeError):
            return False

    def scan_and_dispatch(self, emit):
        """Scan in directory/name order, calling emit with each accepted pointer."""
        if self.stopped:
            return
        with directory(self.run_dir) as run_fd, self.ledger(run_fd) as ledger:
            if self.rung >= self.post_budget:
                self.record(ledger, "stop", reason="budget")
                return
            brains = tuple(brains_with_posts(run_fd))
            for brain in brains:
                try:
                    with posts_directory(run_fd, brain) as posts_fd:
                        names = sorted(os.listdir(posts_fd))
                        for name in names:
                            if not safe_token(name) or not name.endswith(".json"):
                                continue
                            path = (self.run_relative / brain / "posts" / name).as_posix()
                            if path in self.seen:
                                continue
                            try:
                                post, digest = read_post(posts_fd, name)
                            except (OSError, ValueError, RecursionError) as exc:
                                self.record(ledger, "reject", reason="unreadable", path=path)
                                # A silent reject leaves the monitor waiting on a post it never sees.
                                emit(f"REJECT run={self.run_id} author={brain} path={path} "
                                     f"reason=unreadable detail={type(exc).__name__}:{exc}")
                                continue
                            self.dispatch(ledger, emit, brains, brain, path, post, digest)
                            if self.stopped:
                                return
                except (FileNotFoundError, NotADirectoryError):
                    continue

    def dispatch(self, ledger, emit, brains, brain, path, post, digest):
        target = post.get("target", post.get("peer"))
        status = post.get("status")
        if (isinstance(status, str) and status in STATUS_POSTS) or target in (None, "monitor"):
            target = None
        elif isinstance(target, str) and not target.strip():
            target = None

        exchange = 0
        fields = {}
        if target is not None:
            if target not in brains or target == brain:
                self.record(ledger, "reject", reason="invalid_target", path=path)
                emit(f"REJECT run={self.run_id} author={brain} path={path} reason=invalid_target")
                return
            pair = tuple(sorted((brain, target)))
            if pair in self.stagnant_pairs:
                self.record(ledger, "reject", reason="pair_stopped", path=path)
                emit(f"REJECT run={self.run_id} author={brain} path={path} reason=pair_stopped")
                return
            if brain in self.legacy_challengers or (brain, target) in self.exchanges:
                self.record(ledger, "stop", reason="exchange_cap", path=path)
                emit(f"REJECT run={self.run_id} author={brain} path={path} reason=exchange_cap")
                return
            if post.get("position_change") is not True and not self.evidence_exists(post.get("new_evidence")):
                self.record(ledger, "stop", reason="stagnation", path=path, pair=pair)
                emit(f"REJECT run={self.run_id} author={brain} path={path} reason=stagnation")
                return
            exchange = 1
            fields["target"] = target
        unknown_count = sum(1 for k in post if k not in KNOWN_POST_FIELDS)
        if unknown_count:
            emit(
                f"WARNING run={self.run_id} author={brain} path={path} "
                f"unknown_fields={unknown_count}"
            )
        self.record(ledger, "wakeup", author=brain, path=path, sha256=digest,
                    exchange=exchange, **fields)
        emit(f"NEW_POST run={self.run_id} author={brain} path={path} sha256={digest} exchange={exchange}")
        if self.rung >= self.post_budget:
            self.record(ledger, "stop", reason="budget")

    def read_terminal_countersigns(self):
        """Read terminal countersign posts directly from the monitor outside the wakeup budget (CG-4, M3)."""
        found = []
        with directory(self.run_dir) as run_fd:
            for brain in brains_with_posts(run_fd):
                try:
                    with posts_directory(run_fd, brain) as posts_fd:
                        for name in sorted(os.listdir(posts_fd)):
                            if not safe_token(name) or not name.endswith(".json"):
                                continue
                            try:
                                post, digest = read_post(posts_fd, name)
                            except (OSError, ValueError, RecursionError):
                                continue
                            if post.get("verdict") in ("PASS", "FAIL", "UNDETERMINED"):
                                found.append({
                                    "brain": brain,
                                    "path": (self.run_relative / brain / "posts" / name).as_posix(),
                                    "sha256": digest,
                                    "post": post,
                                })
                except (FileNotFoundError, NotADirectoryError):
                    continue
        return found


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument("--post-budget", type=int, required=True)
    parser.add_argument("--poll", action="store_true", help="poll even when fswatch is available")
    args = parser.parse_args()

    def emit(pointer):
        print(pointer, flush=True)

    try:
        broker = DoorbellBroker(args.repo_root, args.run_id, post_budget=args.post_budget)
        watcher_context = nullcontext()
        if not broker.stopped and not args.poll and shutil.which("fswatch") is not None:
            watcher_context = subprocess.Popen(build_fswatch_command(broker.run_dir), stdout=subprocess.PIPE)
        with watcher_context as watcher:
            try:
                while not broker.stopped:
                    broker.scan_and_dispatch(emit)
                    if broker.stopped:
                        break
                    if watcher is None:
                        time.sleep(1)
                        continue
                    # Reconcile even if a post arrived before fswatch subscribed.
                    ready, _, _ = select.select([watcher.stdout], [], [], 1)
                    if ready and not os.read(watcher.stdout.fileno(), 4096):
                        raise RuntimeError(f"fswatch exited before the broker stopped (exit {watcher.wait()})")
            finally:
                if watcher is not None and watcher.poll() is None:
                    watcher.terminate()
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"doorbell broker: {exc}", file=sys.stderr)
        return 1
    emit(f"STOP run={broker.run_id} reason={broker.stop_reason}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
