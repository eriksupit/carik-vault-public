#!/usr/bin/env python3
"""Record closure decisions for the Reference Monitor.

The caller supplies observed activity, pane liveness, write scope, effects,
and assigned evaluator separately from the untrusted closure submission.
The CLI reads these monitor inputs from stdin as one JSON object.
"""

import argparse
from contextlib import ExitStack, contextmanager
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import unicodedata


TERMINAL = {"DONE", "BLOCKED", "ABANDONED"}
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
FILE_FLAGS = os.O_NOFOLLOW | os.O_NONBLOCK
MAX_COUNTERSIGN_BYTES = 256 * 1024


class ClosureError(ValueError):
    pass


def require_id(value):
    if not isinstance(value, str) or value in (".", "..") or not re.fullmatch(r"[A-Za-z0-9._-]+", value):
        raise ClosureError("invalid identifier")
    return value


def safe_text(value):
    if isinstance(value, str):
        if any(unicodedata.category(ch) in ("Cc", "Cf", "Cs", "Zl", "Zp") for ch in value):
            raise ClosureError("unsafe display text")
    elif isinstance(value, list):
        for item in value:
            safe_text(item)
    elif isinstance(value, dict):
        for key, item in value.items():
            safe_text(key)
            safe_text(item)


def require_text(value):
    if not isinstance(value, str) or not value.strip():
        raise ClosureError("non-empty text required")
    safe_text(value)
    return value


def unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ClosureError("duplicate JSON keys")
    return obj


def relative_parts(value):
    value = require_text(value)
    parts = value.split("/")
    if "\\" in value or any(part in ("", ".", "..") for part in parts):
        raise ClosureError("expected safe relative path")
    return parts


@contextmanager
def directory(parent, *parts):
    with ExitStack() as stack:
        for part in parts:
            parent = os.open(part, DIR_FLAGS, dir_fd=parent)
            stack.callback(os.close, parent)
        yield parent


@contextmanager
def regular_file(root, name, flags, mode):
    fd = os.open(name, flags | FILE_FLAGS, 0o600, dir_fd=root)
    with os.fdopen(fd, mode, encoding="utf-8" if "b" not in mode else None) as stream:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ClosureError("expected regular file")
        yield stream


def refuse_tree_links(root, device):
    for name in os.listdir(root):
        info = os.stat(name, dir_fd=root, follow_symlinks=False)
        if stat.S_ISLNK(info.st_mode) or info.st_dev != device:
            raise ClosureError("host cache contains a symlink or mount")
        if stat.S_ISDIR(info.st_mode):
            with directory(root, name) as child:
                refuse_tree_links(child, device)


def wipe_run_host_cache(cache_home, run_id):
    """Remove only <cache_home>/carik-runs/<run_id>; absence is already clean."""
    require_id(run_id)
    root = Path(cache_home).absolute()
    if ".." in root.parts or not shutil.rmtree.avoids_symlink_attacks:
        raise ClosureError("unsafe host cache root or deletion implementation")
    try:
        with directory(None, *root.parts, "carik-runs") as parent:
            with directory(parent, run_id) as target:
                info = os.fstat(target)
                if info.st_dev != os.fstat(parent).st_dev:
                    raise ClosureError("host run cache is a mount")
                refuse_tree_links(target, info.st_dev)
            shutil.rmtree(run_id, dir_fd=parent)
    except FileNotFoundError:
        # Only absence of the designated run is an idempotent success.
        if os.path.lexists(root / "carik-runs" / run_id):
            raise ClosureError("host run cache changed before teardown") from None
    except OSError as exc:
        raise ClosureError("cannot safely wipe run host cache") from exc


def submission_sha256(run_id, author, submission):
    """Hash canonical JSON of the run, author, and exact submission."""
    envelope = {"run_id": run_id, "author": author, "submission": submission}
    raw = json.dumps(envelope, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return hashlib.sha256(raw).hexdigest()


def load_brief_schema():
    path = Path(__file__).resolve().with_name("brief-schema.py")
    spec = importlib.util.spec_from_file_location("brief_schema", path)
    schema = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(schema)
    return schema


BS = load_brief_schema()


class ClosureGate:
    def __init__(self, repo_root, run_id, *, max_rounds, cache_home):
        self.repo = Path(repo_root).resolve(strict=True)
        self.run_id = require_id(run_id)
        self.cache_home = Path(cache_home)
        if type(max_rounds) is not int or max_rounds < 0:
            raise ClosureError("max_rounds must be a non-negative integer")
        self.max_rounds = max_rounds

    @contextmanager
    def locked_run(self):
        with directory(None, self.repo, ".agents", "sessions", "runs", self.run_id) as run:
            with directory(run, "monitor") as monitor:
                flags = os.O_RDWR | os.O_APPEND | os.O_CREAT
                with regular_file(monitor, "closure-ledger.jsonl", flags, "a+") as ledger:
                    fcntl.flock(ledger, fcntl.LOCK_EX)
                    ledger.seek(0)
                    pings, terminal = 0, None
                    for line in ledger:
                        record = json.loads(line)
                        if record["event"] == "ping":
                            pings += 1
                        if record["event"] == "terminal":
                            terminal = record["state"]
                    if terminal:
                        self.terminal_flag(monitor, terminal)
                    else:
                        try:
                            with regular_file(monitor, "terminal.flag", os.O_RDONLY, "r"):
                                terminal = True
                        except FileNotFoundError:
                            pass
                    yield run, monitor, ledger, pings, terminal

    def append(self, ledger, event, **fields):
        row = {"event": event, "run_id": self.run_id, **fields}
        ledger.write(json.dumps(row, allow_nan=False) + "\n")
        ledger.flush()
        if event == "terminal":
            os.fsync(ledger.fileno())
        return row

    @staticmethod
    def terminal_flag(monitor, state):
        try:
            with regular_file(monitor, "terminal.flag", os.O_RDONLY, "r") as flag:
                if flag.read(len(state) + 2) != state + "\n":
                    raise ClosureError("terminal flag disagrees with closure ledger")
                return
        except FileNotFoundError:
            pass
        pending = ".terminal.flag.pending"
        with regular_file(monitor, pending, os.O_WRONLY | os.O_CREAT, "w") as flag:
            flag.truncate(0)
            flag.write(state + "\n")
        os.replace(pending, "terminal.flag", src_dir_fd=monitor, dst_dir_fd=monitor)

    def idle_ping(self, brain, unmet_done_when, *, active=True, held=False):
        require_id(brain)
        if active is not True or held is not False:
            return None
        with self.locked_run() as (_, _, ledger, pings, terminal):
            if terminal or pings >= self.max_rounds:
                return None
            text = require_text(unmet_done_when)
            self.append(ledger, "ping", brain=brain, unmet_done_when=text)
            return f"PING_IDLE run={self.run_id} brain={brain} unmet_done_when={text}"

    def evidence(self, paths):
        if not isinstance(paths, list) or not paths:
            raise ClosureError("DONE requires DoD evidence paths")
        for value in paths:
            try:
                path = self.repo.joinpath(*relative_parts(value)).resolve(strict=True)
                if not path.is_relative_to(self.repo) or not path.is_file():
                    raise ClosureError("DoD evidence must be an in-repo file")
            except (OSError, RuntimeError) as exc:
                raise ClosureError("DoD evidence path is not accessible") from exc
        return paths

    @staticmethod
    def countersign(run, evaluator, path, digest):
        *dirs, name = relative_parts(path)
        try:
            with directory(run, evaluator, *dirs) as parent:
                with regular_file(parent, name, os.O_RDONLY, "rb") as stream:
                    raw = stream.read(MAX_COUNTERSIGN_BYTES + 1)
            if len(raw) > MAX_COUNTERSIGN_BYTES:
                raise ClosureError("countersign exceeds size limit")
            signed = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object)
            safe_text(signed)
        except (OSError, ValueError, RecursionError) as exc:
            raise ClosureError("cannot read safe evaluator countersign") from exc
        if not isinstance(signed, dict) or signed.get("submission_sha256") != digest:
            raise ClosureError("countersign does not match submission SHA-256")
        return signed.get("verdict")

    def close(self, author, submission, *, write_set=None, effects=None,
              evaluator_brain=None, countersign_path="countersign.json", judge=None,
              pane_alive=True, timed_out=False):
        require_id(author)
        if author == "monitor":
            raise ClosureError("monitor is not a brain")
        with self.locked_run() as (run, monitor, ledger, _, terminal):
            try:
                with directory(run, author):
                    pass
                if terminal:
                    raise ClosureError("run is already terminal")
                state = submission.get("state") if isinstance(submission, dict) else None
                if not isinstance(state, str) or state not in TERMINAL:
                    raise ClosureError("expected a terminal state")
                details = {"author": author, "state": state}
                if state == "DONE":
                    safe_text(submission)
                    details["dod_paths"] = self.evidence(submission.get("dod_paths"))
                    if not isinstance(write_set, (list, tuple)) or not isinstance(effects, (list, tuple)):
                        raise ClosureError("DONE needs monitor write_set and effects")
                    for item in write_set:
                        relative_parts(item)
                    for item in effects:
                        require_text(item)
                    risk = BS.derive_risk_class(write_set, effects, run_id=self.run_id, brain=author)
                    digest = submission_sha256(self.run_id, author, submission)
                    details.update(risk_class=risk, submission_sha256=digest)
                    if risk in ("R2", "R3"):
                        evaluator = require_id(evaluator_brain)
                        if evaluator in (author, "monitor"):
                            raise ClosureError("DONE requires a non-author brain countersign")
                        verdict = self.countersign(run, evaluator, countersign_path, digest)
                        details["evaluator_brain"] = evaluator
                        if verdict == "UNDETERMINED":
                            return self.append(ledger, "judge", **details, judge=require_id(judge), verdict=verdict)
                        if verdict != "PASS":
                            raise ClosureError("countersign verdict must be PASS")
                elif state == "BLOCKED":
                    details["blocker"] = require_text(submission.get("blocker"))
                    details["owner_only_fact"] = require_text(submission.get("owner_only_fact"))
                elif pane_alive is False:
                    details["reason"] = "dead_pane"
                elif timed_out is True:
                    details["reason"] = "timeout"
                else:
                    raise ClosureError("ABANDONED requires a dead pane or timeout")
                wipe_run_host_cache(self.cache_home, self.run_id)
            except (OSError, ValueError, RecursionError) as exc:
                reason = str(exc) if isinstance(exc, ClosureError) else "invalid closure input or inaccessible run"
                self.append(ledger, "refused", author=author, reason=reason)
                raise ClosureError(reason) from exc
            row = self.append(ledger, "terminal", **details)
            self.terminal_flag(monitor, state)
            return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    parser.add_argument("operation", choices=("ping", "close"))
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument("--cache-home", type=Path, default=Path.home() / "Library/Caches")
    parser.add_argument("--max-rounds", type=int, required=True)
    args = parser.parse_args()
    try:
        gate = ClosureGate(args.repo_root, args.run_id, max_rounds=args.max_rounds, cache_home=args.cache_home)
        inputs = json.load(sys.stdin, object_pairs_hook=unique_object)
        if args.operation == "ping":
            result = gate.idle_ping(**inputs)
            if result is not None:
                print(result)
        else:
            result = gate.close(**inputs)
            print(json.dumps(result))
            if result["event"] == "judge":
                return 2
    except (OSError, ValueError, TypeError, RecursionError) as exc:
        print(f"closure gate: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
