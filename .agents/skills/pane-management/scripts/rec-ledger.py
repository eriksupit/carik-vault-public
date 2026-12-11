#!/usr/bin/env python3
"""Append positions and bind monitor-assigned blind reviews to evidence snapshots.

Run only from the trusted monitor. The CLI accepts a JSON object on stdin for
create, assign-signer, update, assign-fidelity-signer, verify-fidelity,
owner-decide, or show. Owner decisions must arrive through the owner channel.
When fidelity review is assigned, owner-decide also takes the reviewed summary
and synthesis and checks fidelity-countersign.json in the signer's directory.
The owner decision is the response to the reviewed material, not part of it.
Blind packets omit source paths, prior votes, and assignments. Supply text
that is itself blind-safe.
"""

import argparse
from contextlib import ExitStack, contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import unicodedata


RUNS = (".agents", "sessions", "runs")
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
FILE_FLAGS = os.O_NOFOLLOW | os.O_NONBLOCK
MAX_COUNTERSIGN_BYTES = 256 * 1024
VERDICTS = {"PASS", "FAIL", "UNDETERMINED"}
COUNTERSIGN = "rec-countersign.json"
FIDELITY_COUNTERSIGN = "fidelity-countersign.json"


class RecLedgerError(ValueError):
    pass


def require_id(value):
    if not isinstance(value, str) or value in (".", "..") or not re.fullmatch(r"[A-Za-z0-9._-]+", value):
        raise RecLedgerError("invalid brain or run ID")
    return value


def require_key(value):
    if not isinstance(value, str) or not re.fullmatch(r"REC-[1-9][0-9]*", value):
        raise RecLedgerError("decision key must match REC-[1-9][0-9]*")
    return value


def safe_text(value, *, allow_newline=False):
    for char in value:
        if char == "\n" and allow_newline:
            continue
        if unicodedata.category(char) in ("Cc", "Cf", "Cs", "Zl", "Zp"):
            raise RecLedgerError("unsafe display text")
    return value


def require_text(value, *, allow_newline=False):
    if not isinstance(value, str) or not value.strip():
        raise RecLedgerError("non-empty text required")
    return safe_text(value, allow_newline=allow_newline)


def relative_parts(value):
    path = require_text(value)
    parts = path.split("/")
    if "\\" in path or any(part in ("", ".", "..") for part in parts):
        raise RecLedgerError("expected a safe relative path")
    return parts


def canonical_json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def unique_object(pairs):
    obj = dict(pairs)
    if len(pairs) != len(obj):
        raise RecLedgerError("duplicate JSON keys")
    return obj


def validate_json_text(value, *, multiline_fields=()):
    if isinstance(value, str):
        safe_text(value)
    elif isinstance(value, dict):
        for key, item in value.items():
            safe_text(key)
            if key in multiline_fields and isinstance(item, str):
                safe_text(item, allow_newline=True)
            else:
                validate_json_text(item)
    elif isinstance(value, list):
        for item in value:
            validate_json_text(item)


def parse_object(raw, *, multiline_fields=()):
    try:
        value = json.loads(safe_text(raw.decode("utf-8"), allow_newline=True), object_pairs_hook=unique_object)
        validate_json_text(value, multiline_fields=multiline_fields)
    except (ValueError, RecursionError) as exc:
        raise RecLedgerError("expected safe UTF-8 JSON") from exc
    if not isinstance(value, dict):
        raise RecLedgerError("expected JSON object")
    return value


@contextmanager
def directory(parent, *parts):
    with ExitStack() as stack:
        for part in parts:
            parent = os.open(part, DIR_FLAGS, dir_fd=parent)
            stack.callback(os.close, parent)
        yield parent


def file_stamp(info):
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise RecLedgerError("expected a single-link regular file")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


@contextmanager
def stable_file(parent, name):
    before = file_stamp(os.lstat(name, dir_fd=parent))
    fd = os.open(name, os.O_RDONLY | FILE_FLAGS, dir_fd=parent)
    with os.fdopen(fd, "rb") as stream:
        if file_stamp(os.fstat(fd)) != before:
            raise RecLedgerError("file changed before read")
        yield stream
        if file_stamp(os.fstat(fd)) != before or file_stamp(os.lstat(name, dir_fd=parent)) != before:
            raise RecLedgerError("file changed during read")


class RecLedger:
    def __init__(self, repo_root, run_id):
        self.run_id = require_id(run_id)
        self.repo = Path(repo_root).resolve(strict=True)
        self.prefix = (*RUNS, self.run_id)

    @contextmanager
    def locked(self, key=None):
        try:
            with directory(None, self.repo, *self.prefix) as run, directory(run, "monitor") as monitor:
                fd = os.open("rec-ledger.jsonl", os.O_RDWR | os.O_APPEND | os.O_CREAT | FILE_FLAGS,
                             0o600, dir_fd=monitor)
                with os.fdopen(fd, "a+b") as ledger:
                    file_stamp(os.fstat(fd))
                    fcntl.flock(fd, fcntl.LOCK_EX)
                    ledger.seek(0)
                    rows = []
                    for line in ledger:
                        if not line.endswith(b"\n"):
                            raise RecLedgerError("incomplete REC ledger row")
                        row = parse_object(line)
                        if row.get("run_id") != self.run_id:
                            raise RecLedgerError("REC ledger row belongs to another run")
                        if key is None or row.get("decision_key") == key:
                            rows.append(row)
                    yield run, ledger, rows
        except OSError as exc:
            raise RecLedgerError("inaccessible run directory, ledger, evidence, or countersign") from exc

    def append(self, ledger, key, event, **fields):
        row = {"event": event, "run_id": self.run_id, "decision_key": key, **fields}
        ledger.write(canonical_json(row) + b"\n")
        ledger.flush()
        os.fsync(ledger.fileno())
        return row

    @staticmethod
    def current(rows, assignment_event="assignment"):
        prior, assignment = None, None
        for row in rows:
            if row["event"] == "position":
                prior = row
                if assignment_event == "assignment" or row["source"] == "owner":
                    assignment = None
            elif row["event"] == assignment_event:
                assignment = row
        return prior, assignment

    @staticmethod
    @contextmanager
    def brain_directory(run, brain, *parts):
        require_id(brain)
        if brain == "monitor":
            raise RecLedgerError("monitor is not a peer brain")
        if brain not in os.listdir(run):
            raise FileNotFoundError(brain)
        with directory(run, brain, *parts) as peer:
            yield peer

    def select_signer(self, run, candidates, excluded, blocked, assignment):
        if not all(isinstance(group, (list, tuple, set, frozenset)) for group in (candidates, excluded)):
            raise RecLedgerError("signer candidates and exclusions must be collections of brain IDs")
        eligible = {require_id(brain) for brain in candidates}
        eligible.difference_update(blocked, ("monitor",), (require_id(brain) for brain in excluded))
        if assignment is not None:
            signer = assignment["signer_brain"]
            if signer not in eligible:
                raise RecLedgerError("decision point already has an assigned signer")
            with self.brain_directory(run, signer):
                return signer
        for signer in sorted(eligible):
            try:
                with self.brain_directory(run, signer):
                    return signer
            except (FileNotFoundError, NotADirectoryError):
                continue
        raise RecLedgerError("no eligible independent signer")

    def record_position(self, decision_key, author, position, rationale):
        require_text(position)
        require_text(rationale)
        with self.locked(require_key(decision_key)) as (run, ledger, rows), self.brain_directory(run, author):
            prior, _ = self.current(rows)
            if prior is not None:
                raise RecLedgerError("decision already exists; use a countersigned update or owner decision")
            return self.append(ledger, decision_key, "position", seq=1, author=author,
                               position=position, rationale=rationale, source="initial")

    def owner_decide(self, decision_key, decision, reason, *, summary=None, synthesis=None,
                     countersign_path=FIDELITY_COUNTERSIGN):
        require_text(decision)
        require_text(reason)
        with self.locked(require_key(decision_key)) as (run, ledger, rows):
            prior, assignment = self.current(rows, "fidelity_assignment")
            prior_seq = prior["seq"] if prior else 0
            fidelity = {}
            if assignment is not None:
                digest = self.fidelity_digest(decision_key, prior_seq, assignment["revision"], summary, synthesis)
                if digest != assignment["fidelity_sha256"]:
                    raise RecLedgerError("owner decision does not match the assigned fidelity review at this point")
                signer = assignment["signer_brain"]
                if self.read_verdict(run, assignment, signer, countersign_path, "fidelity_sha256") != "PASS":
                    raise RecLedgerError("owner decision requires a PASS fidelity countersign")
                fidelity = {"fidelity_sha256": digest, "signer_brain": signer}
            elif summary is not None or synthesis is not None:
                raise RecLedgerError("no active fidelity assignment for this owner decision")
            return self.append(ledger, decision_key, "position", seq=prior_seq + 1, author="monitor",
                               position=decision, rationale=reason, source="owner", **fidelity)

    def fidelity_digest(self, key, prior_seq, revision, summary, synthesis):
        payload = {"domain": "rec-fidelity/v1", "run_id": self.run_id, "decision_key": key,
                   "prior_seq": prior_seq, "revision": revision,
                   "summary": require_text(summary, allow_newline=True),
                   "synthesis": require_text(synthesis, allow_newline=True)}
        return hashlib.sha256(canonical_json(payload)).hexdigest()

    def assign_fidelity_signer(self, decision_key, summary, synthesis, candidates, excluded_brains):
        with self.locked(require_key(decision_key)) as (run, ledger, rows):
            prior, assignment = self.current(rows, "fidelity_assignment")
            prior_seq = prior["seq"] if prior else 0
            if assignment is not None and assignment["prior_seq"] != prior_seq:
                assignment = None
            signer = self.select_signer(run, candidates, excluded_brains, (), assignment)
            revision = assignment["revision"] if assignment is not None else 1
            digest = self.fidelity_digest(decision_key, prior_seq, revision, summary, synthesis)
            if assignment is None or assignment["fidelity_sha256"] != digest:
                if assignment is not None:
                    revision += 1
                    digest = self.fidelity_digest(decision_key, prior_seq, revision, summary, synthesis)
                self.append(ledger, decision_key, "fidelity_assignment", prior_seq=prior_seq,
                            revision=revision, signer_brain=signer, fidelity_sha256=digest)
            return {"signer_brain": signer, "packet": {"summary": summary, "synthesis": synthesis,
                                                      "fidelity_sha256": digest}}

    def verify_fidelity_countersign(self, decision_key, signer_brain, countersign_path=FIDELITY_COUNTERSIGN):
        with self.locked(require_key(decision_key)) as (run, _, rows):
            prior, assignment = self.current(rows, "fidelity_assignment")
            if assignment is not None and assignment["prior_seq"] != (prior["seq"] if prior else 0):
                raise RecLedgerError("fidelity assignment is for a prior decision point")
            return self.read_verdict(run, assignment, signer_brain, countersign_path, "fidelity_sha256")

    def proposal(self, run, key, prior, rows, updater, position, paths):
        with self.brain_directory(run, updater):
            pass
        require_text(position)
        if not isinstance(paths, (list, tuple)) or not paths:
            raise RecLedgerError("update requires new evidence")
        hashes, evidence_brains = {}, set()
        for path in paths:
            parts = relative_parts(path)
            if tuple(parts[:4]) != self.prefix or len(parts) < 6:
                raise RecLedgerError("evidence must be inside a brain's directory in this run")
            brain = require_id(parts[4])
            if brain in (prior["author"], "monitor"):
                raise RecLedgerError("evidence must come from a different brain than the prior author")
            evidence_brains.add(brain)
            with self.brain_directory(run, brain, *parts[5:-1]) as parent, stable_file(parent, parts[-1]) as proof:
                digest = hashlib.sha256()
                for chunk in iter(lambda: proof.read(128 * 1024), b""):
                    digest.update(chunk)
                hashes[path] = digest.hexdigest()
        accepted = {digest for row in rows if row["event"] == "position"
                    for digest in row.get("evidence_hashes", {}).values()}
        if accepted.issuperset(hashes.values()):
            raise RecLedgerError("update requires new evidence content")
        payload = {"run_id": self.run_id, "decision_key": key,
                   "new_position": position, "evidence_hashes": hashes}
        return hashes, hashlib.sha256(canonical_json(payload)).hexdigest(), evidence_brains

    def assign_blind_signer(self, decision_key, candidates, excluded, *, updater_brain, new_position, new_evidence):
        with self.locked(require_key(decision_key)) as (run, ledger, rows):
            prior, assignment = self.current(rows)
            if prior is None:
                raise RecLedgerError("create the initial position before assigning a signer")
            hashes, digest, authors = self.proposal(run, decision_key, prior, rows, updater_brain,
                                                   new_position, new_evidence)
            authors.update((prior["author"], updater_brain))
            signer = self.select_signer(run, candidates, excluded, authors, assignment)
            if assignment is None or (assignment["proposal_sha256"], assignment["updater_brain"]) != (digest, updater_brain):
                self.append(ledger, decision_key, "assignment", prior_seq=prior["seq"], signer_brain=signer,
                            updater_brain=updater_brain, proposal_sha256=digest)
            return {"signer_brain": signer, "packet": {"decision_key": decision_key, "new_position": new_position,
                    "evidence_hashes": sorted(hashes.values()), "proposal_sha256": digest}}

    def read_verdict(self, run, assignment, signer, countersign_path, digest_field="proposal_sha256"):
        require_id(signer)
        if assignment is None or assignment["signer_brain"] != signer:
            raise RecLedgerError("review requires the monitor-assigned blind signer")
        *parents, name = relative_parts(countersign_path)
        try:
            with self.brain_directory(run, signer, *parents) as parent, stable_file(parent, name) as stream:
                raw = stream.read(MAX_COUNTERSIGN_BYTES + 1)
        except OSError as exc:
            raise RecLedgerError("cannot read the assigned signer's countersign") from exc
        if len(raw) > MAX_COUNTERSIGN_BYTES:
            raise RecLedgerError("countersign exceeds size limit")
        signed = parse_object(raw)
        verdict = signed.get("verdict")
        if signed.get(digest_field) != assignment[digest_field]:
            raise RecLedgerError(f"countersign does not match the assigned {digest_field}")
        if not isinstance(verdict, str) or verdict not in VERDICTS:
            raise RecLedgerError("invalid blind countersign verdict")
        return verdict

    def verify_blind_signer(self, decision_key, signer_brain, countersign_path=COUNTERSIGN):
        with self.locked(require_key(decision_key)) as (run, _, rows):
            _, assignment = self.current(rows)
            return self.read_verdict(run, assignment, signer_brain, countersign_path)

    def update_position(self, decision_key, *, updater_brain, new_position, rationale,
                        new_evidence, signer_brain, countersign_path=COUNTERSIGN):
        require_text(rationale)
        with self.locked(require_key(decision_key)) as (run, ledger, rows):
            prior, assignment = self.current(rows)
            if prior is None or assignment is None:
                raise RecLedgerError("update requires a current monitor-assigned proposal")
            hashes, digest, authors = self.proposal(run, decision_key, prior, rows, updater_brain,
                                                   new_position, new_evidence)
            require_id(signer_brain)
            if signer_brain in (prior["author"], updater_brain, "monitor") or signer_brain in authors:
                raise RecLedgerError("blind signer must be independent of the position and evidence authors")
            if self.read_verdict(run, assignment, signer_brain, countersign_path) != "PASS":
                raise RecLedgerError("update requires a PASS countersign")
            if (assignment["proposal_sha256"], assignment["updater_brain"]) != (digest, updater_brain):
                raise RecLedgerError("current proposal does not match the assigned evidence snapshot")
            return self.append(ledger, decision_key, "position", seq=prior["seq"] + 1, author=updater_brain,
                               position=new_position, rationale=rationale, source="evidence", evidence_hashes=hashes,
                               signer_brain=signer_brain, proposal_sha256=digest)

    def show(self, decision_key=None):
        if decision_key is not None:
            require_key(decision_key)
        with self.locked(decision_key) as (_, _, rows):
            return [row for row in rows if row["event"] == "position"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    parser.add_argument("operation", choices=("create", "assign-signer", "update", "assign-fidelity-signer",
                                              "verify-fidelity", "owner-decide", "show"))
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    args = parser.parse_args()
    try:
        ledger = RecLedger(args.repo_root, args.run_id)
        operations = {"create": ledger.record_position, "assign-signer": ledger.assign_blind_signer,
                      "update": ledger.update_position, "assign-fidelity-signer": ledger.assign_fidelity_signer,
                      "verify-fidelity": ledger.verify_fidelity_countersign, "owner-decide": ledger.owner_decide,
                      "show": ledger.show}
        raw = sys.stdin.buffer.read()
        multiline = ("summary", "synthesis") if args.operation in ("assign-fidelity-signer", "owner-decide") else ()
        inputs = {} if args.operation == "show" and not raw else parse_object(raw, multiline_fields=multiline)
        print(canonical_json(operations[args.operation](**inputs)).decode("utf-8"))
    except (OSError, ValueError, TypeError, KeyError, RecursionError) as exc:
        print(f"rec ledger: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
