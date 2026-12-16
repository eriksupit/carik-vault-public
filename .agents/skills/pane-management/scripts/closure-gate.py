#!/usr/bin/env python3
"""Record closure decisions for the Reference Monitor.

The caller supplies observed activity, pane liveness, confirmed process exit,
write scope, effects, and evaluator assignments separately from the untrusted
submission. The CLI reads these monitor inputs from stdin as one JSON object.
Visible brain directories, explicit registrations, and recorded brains all
count toward run closure.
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
LEASE_GRANTS = {"initial_lease_granted", "expansion_granted", "protected_grant_approved"}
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
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ClosureError("expected single-link regular file")
        yield stream


def refuse_tree_links(root, device):
    for name in os.listdir(root):
        info = os.stat(name, dir_fd=root, follow_symlinks=False)
        if stat.S_ISLNK(info.st_mode) or info.st_dev != device:
            raise ClosureError("host cache contains a symlink or mount")
        if stat.S_ISDIR(info.st_mode):
            with directory(root, name) as child:
                refuse_tree_links(child, device)


def wipe_run_host_cache(cache_home, run_id, brain):
    """Remove one exited brain's cache. Never remove the run or sibling caches."""
    require_id(run_id)
    require_id(brain)
    root = Path(cache_home).absolute()
    if ".." in root.parts or not shutil.rmtree.avoids_symlink_attacks:
        raise ClosureError("unsafe host cache root or deletion implementation")
    try:
        with directory(None, *root.parts, "carik-runs", run_id) as parent:
            with directory(parent, brain) as target:
                info = os.fstat(target)
                if info.st_dev != os.fstat(parent).st_dev:
                    raise ClosureError("brain cache is a mount")
                refuse_tree_links(target, info.st_dev)
            shutil.rmtree(brain, dir_fd=parent)
    except FileNotFoundError:
        if os.path.lexists(root / "carik-runs" / run_id / brain):
            raise ClosureError("brain cache changed before teardown") from None
    except OSError as exc:
        raise ClosureError("cannot safely wipe run host cache") from exc


def submission_digest(run_id, author, submission, dod_hashes):
    """Hash the exact submission and its evidence snapshot for the evaluator."""
    envelope = {"run_id": run_id, "author": author, "submission": submission, "dod_hashes": dod_hashes}
    raw = json.dumps(envelope, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return hashlib.sha256(raw).hexdigest()


def load_brief_schema():
    path = Path(__file__).resolve().with_name("brief-schema.py")
    spec = importlib.util.spec_from_file_location("brief_schema", path)
    schema = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(schema)
    return schema


def load_herdr_helpers():
    path = Path(__file__).resolve().with_name("herdr_helpers.py")
    spec = importlib.util.spec_from_file_location("herdr_helpers", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


BS = load_brief_schema()
HH = load_herdr_helpers()


def resolve_brain_pane_id(brain, *, pane_map_path=None, configured_pane_id=None, runner=None):
    """Resolve brain name to pane_id via pane label or pane-map.md (P5: survives wiped agent names)."""
    kwargs = {"pane_map_path": pane_map_path, "configured_pane_id": configured_pane_id}
    if runner is not None:
        kwargs["runner"] = runner
    return HH.resolve_pane_id(brain, **kwargs)


class ClosureGate:
    def __init__(self, repo_root, run_id, *, max_rounds, cache_home,
                 registered_brains=None, lease_ledger=None, lease_manager=None):
        self.repo = Path(repo_root).resolve(strict=True)
        self.run_id = require_id(run_id)
        self.cache_home = Path(cache_home)
        if type(max_rounds) is not int or max_rounds < 0:
            raise ClosureError("max_rounds must be a non-negative integer")
        self.max_rounds = max_rounds
        if lease_manager is not None and (lease_manager.run_id != run_id or lease_manager.repo_root != self.repo):
            raise ClosureError("lease manager belongs to another run")
        self.lease_manager = lease_manager
        self.lease_ledger = lease_ledger
        self.registered = self.roster([] if registered_brains is None else registered_brains)
        if lease_manager is not None:
            self.registered |= self.roster(lease_manager.registered_brains)

    @staticmethod
    def roster(brains):
        if not isinstance(brains, (list, tuple, set, frozenset)):
            raise ClosureError("registered_brains must be a collection of brain IDs")
        result = frozenset(require_id(brain) for brain in brains)
        if "monitor" in result:
            raise ClosureError("monitor is not a brain")
        return result

    @staticmethod
    def update_run_flag(monitor, closed, registered):
        if registered <= closed.keys():
            state = next(state for state in ("ABANDONED", "BLOCKED", "DONE") if state in closed.values())
            ClosureGate.terminal_flag(monitor, state)
        elif closed:
            try:
                os.unlink("terminal.flag", dir_fd=monitor)
            except FileNotFoundError:
                pass

    @contextmanager
    def locked_run(self):
        with directory(None, self.repo, ".agents", "sessions", "runs", self.run_id) as run:
            with directory(run, "monitor") as monitor:
                flags = os.O_RDWR | os.O_APPEND | os.O_CREAT
                with regular_file(monitor, "closure-ledger.jsonl", flags, "a+") as ledger:
                    fcntl.flock(ledger, fcntl.LOCK_EX)
                    ledger.seek(0)
                    registered = set(self.registered)
                    with os.scandir(run) as entries:
                        registered.update(require_id(entry.name) for entry in entries
                                          if entry.name not in ("monitor", "state", "state-legacy")
                                          and not entry.name.startswith(".")
                                          and entry.is_dir(follow_symlinks=False))
                    if not registered:
                        raise ClosureError("run has no registered brains or visible brain directories")
                    pings, closed = {}, {}
                    for line in ledger:
                        record = json.loads(line)
                        if record["event"] == "ping":
                            brain = require_id(record["brain"])
                            registered.add(brain)
                            pings[brain] = pings.get(brain, 0) + 1
                        elif record["event"] == "judge":
                            registered.add(require_id(record["author"]))
                        elif record["event"] == "terminal":
                            author = require_id(record["author"])
                            closed[author] = record["state"]
                            registered.add(author)
                            registered.update(self.roster(record.get("registered_brains", [])))
                    self.update_run_flag(monitor, closed, registered)
                    yield run, monitor, ledger, pings, closed, registered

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
        with self.locked_run() as (_, _, ledger, pings, closed, registered):
            if brain not in registered or brain in closed or pings.get(brain, 0) >= self.max_rounds:
                return None
            text = require_text(unmet_done_when)
            self.append(ledger, "ping", brain=brain, unmet_done_when=text)
            return f"PING_IDLE run={self.run_id} brain={brain} unmet_done_when={text}"

    def evidence_hashes(self, paths):
        if not isinstance(paths, list) or not paths:
            raise ClosureError("DONE requires DoD evidence paths")
        hashes = {}
        for value in paths:
            *dirs, name = relative_parts(value)
            try:
                with directory(None, self.repo, *dirs) as parent:
                    with regular_file(parent, name, os.O_RDONLY, "rb") as stream:
                        before = os.fstat(stream.fileno())
                        digest = hashlib.sha256()
                        for chunk in iter(lambda: stream.read(128 * 1024), b""):
                            digest.update(chunk)
                        after = os.fstat(stream.fileno())
                        current = os.stat(name, dir_fd=parent, follow_symlinks=False)
                        if ((before.st_size, before.st_mtime_ns, before.st_ctime_ns) !=
                                (after.st_size, after.st_mtime_ns, after.st_ctime_ns)
                                or (current.st_dev, current.st_ino, current.st_ctime_ns) !=
                                (after.st_dev, after.st_ino, after.st_ctime_ns)
                                or after.st_nlink != 1):
                            raise ClosureError("DoD evidence changed during hashing")
                hashes[value] = digest.hexdigest()
            except OSError as exc:
                raise ClosureError("DoD evidence path is not accessible without following links") from exc
        return hashes

    def lease_paths(self, monitor, author):
        paths = set()

        def read_history(rows):
            for line in rows:
                row = json.loads(line)
                if row.get("run_id") != self.run_id or row.get("brain") != author:
                    continue
                event = row.get("event")
                if event in LEASE_GRANTS:
                    paths.add("/".join(relative_parts(row.get("path"))))
                elif event in ("leases_released_after_exit", "holder_state_changed_leases_retained"):
                    key = "released" if event == "leases_released_after_exit" else "held"
                    paths.update("/".join(relative_parts(path)) for path in row[key])

        def read_active(leases):
            for path, lease in leases.items():
                if lease["brain"] == author:
                    paths.add("/".join(relative_parts(path)))

        default = self.repo / ".agents/sessions/runs" / self.run_id / "monitor/leases-ledger.jsonl"
        try:
            with regular_file(monitor, default.name, os.O_RDONLY, "r") as rows:
                read_history(rows)
        except FileNotFoundError:
            pass
        try:
            with regular_file(monitor, "leases-state.json", os.O_RDONLY, "r") as state:
                read_active(json.load(state)["leases"])
        except FileNotFoundError:
            pass
        additional = [self.lease_ledger]
        if self.lease_manager is not None:
            read_active(self.lease_manager.leases)
            additional.append(self.lease_manager.ledger_path)
        for path in {Path(p).absolute() for p in additional if p is not None} - {default}:
            with directory(None, path.parent) as parent:
                with regular_file(parent, path.name, os.O_RDONLY, "r") as rows:
                    read_history(rows)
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

    @staticmethod
    def verify_two_signer_receipt(
        signers: list[dict], *, author: str, expected_digests: dict[str, str]
    ) -> dict:
        """Validate a run-level two-signer non-author PASS receipt over identical artifact digests (CG-5, M3)."""
        if not isinstance(signers, list) or len(signers) != 2:
            raise ClosureError("two-signer receipt requires exactly 2 distinct non-author PASS signers")
        seen_ids: set[str] = set()
        for entry in signers:
            if not isinstance(entry, dict):
                raise ClosureError("invalid signer entry in two-signer receipt")
            sid = entry.get("signer") or entry.get("author")
            if not isinstance(sid, str) or not sid or sid in (author, "monitor") or sid in seen_ids:
                raise ClosureError("signers must be two distinct non-author brains")
            seen_ids.add(sid)
            if entry.get("verdict") != "PASS":
                raise ClosureError(f"signer {sid} verdict must be PASS")
            if entry.get("unresolved_high", 0) != 0 or entry.get("unresolved_med", 0) != 0:
                raise ClosureError(f"signer {sid} has unresolved HIGH/MED findings")
            if entry.get("artifact_digests") != expected_digests:
                raise ClosureError(f"signer {sid} artifact_digests do not match canonical manifest")
        return {"verified": True, "signers": sorted(seen_ids), "artifact_digests": expected_digests}

    def close(self, author, submission, *, write_set=None, effects=None,
              evaluator_brain=None, countersign_path="countersign.json", judge_brain=None,
              pane_alive=True, timed_out=False, process_exited=False):
        require_id(author)
        if author == "monitor":
            raise ClosureError("monitor is not a brain")
        with self.locked_run() as (run, monitor, ledger, _, closed, registered):
            try:
                with directory(run, author):
                    pass
                if author in closed:
                    raise ClosureError("brain is already terminal")
                if author not in registered:
                    raise ClosureError("brain is not registered for this run")
                state = submission.get("state") if isinstance(submission, dict) else None
                if not isinstance(state, str) or state not in TERMINAL:
                    raise ClosureError("expected a terminal state")
                details = {"author": author, "state": state}
                if state == "DONE":
                    safe_text(submission)
                    paths = submission.get("dod_paths")
                    hashes = self.evidence_hashes(paths)
                    if "dod_hashes" in submission and submission["dod_hashes"] != hashes:
                        raise ClosureError("DoD evidence differs from submitted hashes")
                    if not isinstance(write_set, (list, tuple)) or not isinstance(effects, (list, tuple)):
                        raise ClosureError("DONE needs monitor write_set and effects")
                    writes = {"/".join(relative_parts(item)) for item in write_set}
                    writes.update(self.lease_paths(monitor, author))
                    for item in effects:
                        require_text(item)
                    risk = BS.derive_risk_class(writes, effects, run_id=self.run_id, brain=author)
                    digest = submission_digest(self.run_id, author, submission, hashes)
                    details.update(dod_paths=paths, dod_hashes=hashes, risk_class=risk, submission_sha256=digest)
                    if risk in ("R2", "R3"):
                        evaluator = require_id(evaluator_brain)
                        if evaluator in (author, "monitor"):
                            raise ClosureError("DONE requires a non-author brain countersign")
                        verdict = self.countersign(run, evaluator, countersign_path, digest)
                        details["evaluator_brain"] = evaluator
                        if risk == "R3" or verdict == "UNDETERMINED":
                            judge = require_id(judge_brain)
                            if judge in (author, evaluator, "monitor"):
                                raise ClosureError("judge must be independent of author and evaluator")
                            details["judge"] = judge
                        if verdict == "UNDETERMINED":
                            return self.append(ledger, "judge", **details, verdict=verdict)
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
                if process_exited is not True:
                    raise ClosureError("brain process exit must be confirmed before closure")
                wipe_run_host_cache(self.cache_home, self.run_id, author)
            except (OSError, ValueError, KeyError, AttributeError, TypeError, RecursionError) as exc:
                reason = str(exc) if isinstance(exc, ClosureError) else "invalid closure input or inaccessible run"
                self.append(ledger, "refused", author=author, reason=reason)
                raise ClosureError(reason) from exc
            details["registered_brains"] = sorted(registered)
            row = self.append(ledger, "terminal", **details)
            closed[author] = state
            self.update_run_flag(monitor, closed, registered)
            return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    parser.add_argument("operation", choices=("ping", "close"))
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument("--cache-home", type=Path, default=Path.home() / "Library/Caches")
    parser.add_argument("--max-rounds", type=int, required=True)
    parser.add_argument("--brain", action="append", dest="registered_brains", help="repeat for each registered brain")
    parser.add_argument("--lease-ledger", type=Path)
    args = parser.parse_args()
    try:
        gate = ClosureGate(args.repo_root, args.run_id, max_rounds=args.max_rounds, cache_home=args.cache_home,
                           registered_brains=args.registered_brains, lease_ledger=args.lease_ledger)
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
