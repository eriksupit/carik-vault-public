#!/usr/bin/env python3
"""Ring for immutable JSON posts without relaying their contents.

A post uses a .json filename. A blind post omits peer and topic (exchange 0).
A direct post names both. The first eligible direction is the challenge, and
the reverse is the only permitted reply (both exchange 1). Publish completed
posts by atomic rename.
The Reference Monitor runs one broker per run, after creating the brain dirs.
"""

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import select
import stat
import subprocess
import sys
import unicodedata


MAX_POST_BYTES = 256 * 1024
RUNS = Path(".agents/sessions/runs")
TOKEN = re.compile(r"[A-Za-z0-9._-]+")
READ_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
DIR_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY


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


def validate_display(value):
    if isinstance(value, str):
        if any(unicodedata.category(ch) in ("Cc", "Cf", "Cs", "Zl", "Zp") for ch in value):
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
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_POST_BYTES:
            raise ValueError("post is not a bounded regular file")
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
        self.exchanges = {}
        self.stopped = False
        with directory(self.run_dir) as run_fd, self.ledger(run_fd) as ledger:
            for line in ledger:
                self.apply_record(json.loads(line))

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
        if record["event"] == "wakeup":
            self.rung += 1
            if "pair" in record:
                self.exchanges.setdefault(record["pair"], set()).add(record["author"])
        if "path" in record:
            self.seen.add(record["path"])
        if record["event"] == "stop" and record["reason"] != "exchange_cap":
            self.stopped = True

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
                            except (OSError, ValueError, RecursionError):
                                continue
                            self.dispatch(ledger, emit, brains, brain, path, post, digest)
                            if self.stopped:
                                return
                except (FileNotFoundError, NotADirectoryError):
                    continue

    def dispatch(self, ledger, emit, brains, brain, path, post, digest):
        exchange = 0
        pair_fields = {}
        if "peer" in post or "topic" in post:
            peer, topic = post.get("peer"), post.get("topic")
            if peer not in brains or peer == brain or not isinstance(topic, str) or not topic.strip():
                return
            pair = hashlib.sha256(json.dumps([*sorted((brain, peer)), topic]).encode()).hexdigest()
            if brain in self.exchanges.get(pair, ()):
                self.record(ledger, "stop", reason="exchange_cap", path=path)
                return
            exchange = 1
            pair_fields["pair"] = pair
        if post.get("position_change") is not True and not self.evidence_exists(post.get("new_evidence")):
            self.record(ledger, "stop", reason="stagnation", path=path)
            return
        self.record(ledger, "wakeup", author=brain, path=path, sha256=digest,
                    exchange=exchange, **pair_fields)
        emit(f"NEW_POST run={self.run_id} author={brain} path={path} sha256={digest} exchange={exchange}")
        if self.rung >= self.post_budget:
            self.record(ledger, "stop", reason="budget")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument("--post-budget", type=int, required=True)
    args = parser.parse_args()
    try:
        broker = DoorbellBroker(args.repo_root, args.run_id, post_budget=args.post_budget)
        if broker.stopped:
            return 0
        with subprocess.Popen(build_fswatch_command(broker.run_dir), stdout=subprocess.PIPE) as watcher:
            try:
                def emit(pointer):
                    print(pointer, flush=True)

                while not broker.stopped:
                    broker.scan_and_dispatch(emit)
                    if broker.stopped:
                        break
                    # Reconcile even if a post arrived before fswatch subscribed.
                    ready, _, _ = select.select([watcher.stdout], [], [], 1)
                    if ready and not os.read(watcher.stdout.fileno(), 4096):
                        raise RuntimeError(f"fswatch exited before the broker stopped (exit {watcher.wait()})")
            finally:
                if watcher.poll() is None:
                    watcher.terminate()
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"doorbell broker: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
