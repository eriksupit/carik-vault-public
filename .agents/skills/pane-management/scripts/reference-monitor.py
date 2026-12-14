#!/usr/bin/env python3
"""Out-of-sandbox Reference Monitor core: Goal Contract gate, untrusted request ingress,
fail-closed UTF-8/C0-C1/bidi approval renderer, unified approval registry, and one-shot
break-glass override (M1 Task 2.1).
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import importlib.util
import json
import os
import pathlib
import sys
import time
import unicodedata
from typing import Any

MAX_REQUEST_BYTES = 256 * 1024
MAX_ENVELOPE_MATCH_WARNING = 25
BIDI_CONTROL_CODEPOINTS = frozenset(
    {
        0x061C,  # ARABIC LETTER MARK
        0x200E,  # LEFT-TO-RIGHT MARK
        0x200F,  # RIGHT-TO-LEFT MARK
        0x202A,  # LRE
        0x202B,  # RLE
        0x202C,  # PDF
        0x202D,  # LRO
        0x202E,  # RLO
        0x2066,  # LRI
        0x2067,  # RLI
        0x2068,  # FSI
        0x2069,  # PDI
    }
)


def _load_brief_schema():
    path = pathlib.Path(__file__).resolve().parent / "brief-schema.py"
    spec = importlib.util.spec_from_file_location("brief_schema", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


BS = _load_brief_schema()


class MonitorError(Exception):
    """Fail-closed error raised by the Reference Monitor."""


def validate_safe_display_text(raw: bytes | str) -> str:
    """Fail-closed check: require valid UTF-8 (no surrogates), refuse C0/C1 control bytes
    (except \\n, \\t) and Unicode format/bidi codepoints so rendered text matches hashed bytes 1:1.
    """
    if isinstance(raw, bytes):
        try:
            text = raw.decode("utf-8", errors="strict")
        except UnicodeDecodeError as exc:
            raise MonitorError(f"invalid UTF-8 payload refused: {exc}") from exc
    else:
        try:
            raw.encode("utf-8", errors="strict")
        except UnicodeEncodeError as exc:
            raise MonitorError(f"invalid Unicode surrogate refused: {exc}") from exc
        text = raw

    for idx, ch in enumerate(text):
        cp = ord(ch)
        if ch in ("\n", "\t"):
            continue
        if cp < 0x20 or (0x7F <= cp <= 0x9F) or cp in (0x2028, 0x2029):
            raise MonitorError(f"forbidden C0/C1/line-sep control codepoint U+{cp:04X} at offset {idx}")
        if cp in BIDI_CONTROL_CODEPOINTS or unicodedata.category(ch) == "Cf":
            raise MonitorError(f"forbidden Unicode format/bidi codepoint U+{cp:04X} at offset {idx}")
    return text


def canonical_payload_bytes(payload: dict[str, Any]) -> bytes:
    try:
        serialized = json.dumps(payload, sort_keys=True, indent=2, ensure_ascii=False) + "\n"
        validate_safe_display_text(serialized)
        return serialized.encode("utf-8", errors="strict")
    except (TypeError, ValueError, RecursionError, UnicodeEncodeError) as exc:
        raise MonitorError(f"payload cannot be canonically encoded: {exc}") from exc


def render_approval_block(kind: str, payload: dict[str, Any]) -> tuple[str, str]:
    """Return (rendered_display_block, sha256_hex) with 1:1 display-to-hash guarantee."""
    raw = canonical_payload_bytes(payload)
    text = raw.decode("utf-8")
    digest = hashlib.sha256(raw).hexdigest()
    line_count = text.count("\n")
    block = (
        f"=== MONITOR APPROVAL REQUIRED ({kind}) ===\n"
        f"bytes={len(raw)} lines={line_count} sha256={digest}\n"
        f"--- BEGIN PAYLOAD ---\n"
        f"{text}"
        f"--- END PAYLOAD ---\n"
        f"Type: approve {digest}  OR  override <reason>\n"
    )
    return block, digest


def read_untrusted_request(req_path: pathlib.Path, *, expected_brain: str) -> dict[str, Any]:
    """Open request JSON with O_NOFOLLOW, cap size, validate safe text, catch RecursionError,
    and derive requester identity strictly from the directory name.
    """
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(str(req_path), flags)
    except OSError as exc:
        raise MonitorError(f"refused to open request {req_path}: {exc}") from exc
    try:
        st = os.fstat(fd)
        if st.st_size > MAX_REQUEST_BYTES:
            raise MonitorError(f"request exceeds {MAX_REQUEST_BYTES} bytes: {req_path}")
        raw = os.read(fd, MAX_REQUEST_BYTES + 1)
    finally:
        os.close(fd)

    if len(raw) > MAX_REQUEST_BYTES:
        raise MonitorError(f"request exceeded byte limit during read: {req_path}")
    text = validate_safe_display_text(raw)
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, RecursionError, ValueError) as exc:
        raise MonitorError(f"invalid or deeply nested JSON in request {req_path}: {exc}") from exc
    if not isinstance(data, dict):
        raise MonitorError("request JSON must be an object")

    data = dict(data)
    data["_requester_brain"] = expected_brain
    data["_request_file"] = str(req_path)
    return data


class ReferenceMonitor:
    """Out-of-sandbox Reference Monitor owning the append-only ledger, unified approval registry,
    and one-shot action-scoped break-glass overrides.
    """

    def __init__(self, repo_root: pathlib.Path, run_id: str, *, replay_ledger: bool = False) -> None:
        self.repo_root = repo_root.resolve()
        self.run_id = run_id
        self.monitor_dir = self.repo_root / ".agents" / "sessions" / "runs" / run_id / "monitor"
        self.monitor_dir.mkdir(parents=True, exist_ok=True)
        self.ledger_path = self.monitor_dir / "ledger.jsonl"
        self.pending_approvals: dict[str, dict[str, Any]] = {}
        self.approved_contract_hash: str | None = None
        self.approved_contract: dict[str, Any] | None = None
        self.approved_phase_permits: dict[tuple[str, str, str], str] = {}
        self.consumed_contract_hashes: set[str] = set()
        self.overrides: list[dict[str, Any]] = []
        self.active_overrides: list[dict[str, Any]] = []
        if replay_ledger:
            self._load_ledger()

    def _append_ledger(self, record: dict[str, Any]) -> None:
        entry = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **record}
        line = json.dumps(entry, sort_keys=True, ensure_ascii=False) + "\n"
        with self.ledger_path.open("a", encoding="utf-8") as fh:
            fh.write(line)

    def _load_ledger(self) -> None:
        if not self.ledger_path.is_file():
            return
        for line in self.ledger_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
            except (json.JSONDecodeError, RecursionError):
                continue
            ev = rec.get("event")
            if ev == "goal_contract_approved":
                contract = rec.get("contract")
                claimed = rec.get("sha256")
                if isinstance(contract, dict) and isinstance(claimed, str):
                    try:
                        recomputed = hashlib.sha256(canonical_payload_bytes(contract)).hexdigest()
                    except MonitorError:
                        continue
                    if recomputed == claimed and not BS.validate_goal_contract(contract):
                        self.approved_contract_hash = claimed
                        self.approved_contract = contract
            elif ev == "action_approved":
                kind = rec.get("kind")
                payload = rec.get("payload")
                claimed = rec.get("sha256")
                if kind == "phase_permit" and isinstance(payload, dict) and isinstance(claimed, str):
                    try:
                        recomputed = hashlib.sha256(canonical_payload_bytes(payload)).hexdigest()
                    except MonitorError:
                        continue
                    p_run_id = payload.get("run_id")
                    p_phase = payload.get("phase")
                    p_contract = payload.get("contract_sha256")
                    if (
                        recomputed == claimed
                        and isinstance(p_run_id, str)
                        and p_run_id == self.run_id
                        and isinstance(p_phase, str)
                        and p_phase.strip()
                        and isinstance(p_contract, str)
                        and p_contract.strip()
                    ):
                        self.approved_phase_permits[(p_run_id, p_phase.strip(), p_contract.strip())] = claimed
            elif ev == "launch_bundle_consumed":
                consumed = rec.get("sha256")
                if isinstance(consumed, str) and consumed:
                    self.consumed_contract_hashes.add(consumed)
            elif ev == "owner_override":
                # Audit record only: NEVER re-arm active_overrides from disk
                self.overrides.append(rec)

    def register_pending_approval(self, kind: str, payload: dict[str, Any]) -> tuple[str, str]:
        """Unified approval registry entry for any owner-gated action (goal_contract, protected_grant, etc.)."""
        block, digest = render_approval_block(kind, payload)
        self.pending_approvals[digest] = {"kind": kind, "payload": payload}
        self._append_ledger({"event": f"{kind}_rendered", "sha256": digest})
        return block, digest

    def _envelope_match_warnings(self, envelope: list[str], threshold: int = MAX_ENVELOPE_MATCH_WARNING) -> list[str]:
        warnings: list[str] = []
        for pat in envelope:
            norm = BS.normalize_rel_path(pat)
            count = 0
            for candidate in self.repo_root.rglob("*"):
                if not candidate.is_file():
                    continue
                rel = candidate.relative_to(self.repo_root).as_posix()
                if BS.path_in_envelope(rel, [norm]):
                    count += 1
                    if count > threshold:
                        break
            if count > threshold:
                warnings.append(f"WARNING: write_envelope glob {pat!r} matches >{threshold} existing files")
        return warnings

    def submit_goal_contract(self, contract: dict[str, Any]) -> tuple[str, str]:
        """Exempt from pre-existing Goal Contract gate (breaks circularity)."""
        errs = BS.validate_goal_contract(contract)
        if errs:
            raise MonitorError("Goal Contract rejected: " + "; ".join(errs))
        block, digest = self.register_pending_approval("goal_contract", contract)
        warnings = self._envelope_match_warnings(contract.get("write_envelope", []))
        if warnings:
            block = "\n".join(warnings) + "\n" + block
        return block, digest

    def submit_phase_permit(self, phase: str, *, contract_sha256: str | None = None) -> tuple[str, str]:
        """Render and register an owner-only phase_permit bound to {run_id, phase, contract_sha256}."""
        clean_phase = validate_safe_display_text(phase).strip()
        if not clean_phase:
            raise MonitorError("phase_permit requires a non-empty phase name")
        csha = (contract_sha256 or self.approved_contract_hash or "").strip()
        if not csha:
            raise MonitorError("phase_permit requires an approved Goal Contract sha256")
        payload = {
            "run_id": self.run_id,
            "phase": clean_phase,
            "contract_sha256": csha,
        }
        return self.register_pending_approval("phase_permit", payload)

    def has_phase_permit(self, phase: str, *, contract_sha256: str | None = None) -> bool:
        """Return True iff an owner-approved phase_permit exists for (run_id, phase, contract_sha256)."""
        clean_phase = phase.strip()
        csha = (contract_sha256 or self.approved_contract_hash or "").strip()
        if not clean_phase or not csha:
            return False
        return (self.run_id, clean_phase, csha) in self.approved_phase_permits

    def submit_owner_command(self, line: str) -> dict[str, Any]:
        """Process typed owner command directly in the monitor pane:
        'approve <sha256>' or one-shot break-glass 'override <reason>'.
        """
        cmd = validate_safe_display_text(line).strip()
        if cmd in ("y", "yes", "approve"):
            if len(self.pending_approvals) != 1:
                raise MonitorError(
                    "shorthand 'y'/'approve' requires exactly 1 pending approval; specify 'approve <sha256>'"
                )
            digest = next(iter(self.pending_approvals))
            cmd = f"approve {digest}"

        if cmd.startswith("approve "):
            digest = cmd[len("approve ") :].strip()
            pending = self.pending_approvals.pop(digest, None)
            if not pending:
                raise MonitorError(f"unknown or already consumed approval hash: {digest}")
            if pending["kind"] == "goal_contract":
                self.approved_contract_hash = digest
                self.approved_contract = pending["payload"]
                self._append_ledger(
                    {
                        "event": "goal_contract_approved",
                        "sha256": digest,
                        "contract": pending["payload"],
                    }
                )
            else:
                if pending["kind"] == "phase_permit":
                    p = pending["payload"]
                    self.approved_phase_permits[
                        (str(p["run_id"]), str(p["phase"]).strip(), str(p["contract_sha256"]).strip())
                    ] = digest
                self._append_ledger(
                    {
                        "event": "action_approved",
                        "kind": pending["kind"],
                        "sha256": digest,
                        "payload": pending["payload"],
                    }
                )
            return {
                "status": "approved",
                "kind": pending["kind"],
                "sha256": digest,
                "payload": pending["payload"],
            }

        if cmd.startswith("override "):
            reason = cmd[len("override ") :].strip()
            if not reason:
                raise MonitorError("override requires a non-empty reason")
            override_id = f"ovr-{len(self.overrides) + 1}"
            rec = {"event": "owner_override", "override_id": override_id, "reason": reason}
            self.overrides.append(rec)
            self.active_overrides.append(rec)
            self._append_ledger(rec)
            return {"status": "overridden", "override_id": override_id, "reason": reason}

        raise MonitorError(f"unrecognized owner command: {cmd!r}")

    def require_goal_contract(self, action: str) -> str:
        """Gate every mediated action behind an owner-approved Goal Contract hash,
        or consume a one-shot break-glass override token.
        """
        if action in {"goal_contract_render", "owner_override"}:
            return "exempt"
        if self.approved_contract_hash:
            return self.approved_contract_hash
        if self.active_overrides:
            tok = self.active_overrides.pop(0)
            self._append_ledger(
                {
                    "event": "override_consumed",
                    "override_id": tok.get("override_id", "ovr"),
                    "action": action,
                    "reason": tok.get("reason", ""),
                }
            )
            return f"override:{tok.get('override_id', 'ovr')}"
        raise MonitorError(f"action {action!r} refused: no owner-approved Goal Contract hash in ledger")

    def ingest_brain_requests(self, brain: str) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
        """Ingest all *.json requests for brain, isolating per-file errors so one malformed
        request never crashes the monitor or blocks sibling requests.
        """
        req_dir = self.repo_root / ".agents" / "sessions" / "runs" / self.run_id / brain / "requests"
        if req_dir.is_symlink():
            return [], [{"file": str(req_dir), "error": "symlinked requests directory refused"}]
        if not req_dir.is_dir():
            return [], []
        loaded: list[dict[str, Any]] = []
        errors: list[dict[str, str]] = []
        for req_file in sorted(req_dir.glob("*.json")):
            try:
                loaded.append(read_untrusted_request(req_file, expected_brain=brain))
            except Exception as exc:
                errors.append({"file": str(req_file), "error": str(exc)})
        return loaded, errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Carik out-of-sandbox Reference Monitor.")
    parser.add_argument("--repo-root", type=pathlib.Path, required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--contract", type=pathlib.Path, default=None)
    parser.add_argument("--phase-permit", default=None)
    parser.add_argument("--render-only", action="store_true")
    parser.add_argument("--approve-sha", default=None)
    parser.add_argument("--verify-approved", action="store_true")
    parser.add_argument("--consume-approved", action="store_true")
    args = parser.parse_args(argv)

    if args.phase_permit is not None:
        mon_dir = args.repo_root.resolve() / ".agents" / "sessions" / "runs" / args.run_id / "monitor"
        mon_dir.mkdir(parents=True, exist_ok=True)
        lock_path = mon_dir / ".ledger.lock"
        with lock_path.open("a+", encoding="utf-8") as lock_fh:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX)
            try:
                mon = ReferenceMonitor(args.repo_root, args.run_id, replay_ledger=True)
                if not mon.approved_contract_hash:
                    print(
                        f"ERROR: no owner-approved Goal Contract in {mon.ledger_path}",
                        file=sys.stderr,
                    )
                    return 2
                if args.contract is not None:
                    contract = json.loads(args.contract.read_text(encoding="utf-8"))
                    expected_csha = hashlib.sha256(canonical_payload_bytes(contract)).hexdigest()
                    if mon.approved_contract_hash != expected_csha:
                        print(
                            f"ERROR: contract sha256 mismatch: ledger={mon.approved_contract_hash}, file={expected_csha}",
                            file=sys.stderr,
                        )
                        return 2
                block, expected_digest = mon.submit_phase_permit(args.phase_permit)
                print(block, end="")
                if args.render_only:
                    return 0
                if args.approve_sha is not None:
                    provided = args.approve_sha.strip()
                    if provided != expected_digest:
                        print(
                            f"ERROR: --approve-sha mismatch: got {provided!r}, expected {expected_digest!r}",
                            file=sys.stderr,
                        )
                        return 2
                    res = mon.submit_owner_command(f"approve {provided}")
                    print(json.dumps(res, sort_keys=True))
                    return 0
                for raw_line in sys.stdin:
                    try:
                        res = mon.submit_owner_command(raw_line)
                        print(json.dumps(res, sort_keys=True))
                        if res.get("status") in {"approved", "overridden"}:
                            return 0
                    except MonitorError as exc:
                        print(f"ERROR: {exc}", file=sys.stderr)
                return 1
            finally:
                fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)

    if args.contract is None:
        parser.error("--contract is required unless --phase-permit is specified")

    contract = json.loads(args.contract.read_text(encoding="utf-8"))
    if args.verify_approved or args.consume_approved:
        mon_dir = args.repo_root.resolve() / ".agents" / "sessions" / "runs" / args.run_id / "monitor"
        mon_dir.mkdir(parents=True, exist_ok=True)
        lock_path = mon_dir / ".ledger.lock"
        with lock_path.open("a+", encoding="utf-8") as lock_fh:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX)
            try:
                mon = ReferenceMonitor(args.repo_root, args.run_id, replay_ledger=True)
                expected = hashlib.sha256(canonical_payload_bytes(contract)).hexdigest()
                if mon.approved_contract_hash != expected:
                    print(
                        f"ERROR: Goal Contract sha256={expected} is not approved in {mon.ledger_path}",
                        file=sys.stderr,
                    )
                    return 2
                if expected in mon.consumed_contract_hashes:
                    print(
                        f"ERROR: Goal Contract sha256={expected} already consumed for run {args.run_id} (replay rejected)",
                        file=sys.stderr,
                    )
                    return 2
                if args.consume_approved:
                    mon._append_ledger({"event": "launch_bundle_consumed", "sha256": expected})
                print(expected)
                return 0
            finally:
                fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)

    mon = ReferenceMonitor(args.repo_root, args.run_id)
    block, expected_digest = mon.submit_goal_contract(contract)
    print(block, end="")
    if args.render_only:
        return 0
    if args.approve_sha is not None:
        provided = args.approve_sha.strip()
        if provided != expected_digest:
            print(
                f"ERROR: --approve-sha mismatch: got {provided!r}, expected {expected_digest!r}",
                file=sys.stderr,
            )
            return 2
        res = mon.submit_owner_command(f"approve {provided}")
        print(json.dumps(res, sort_keys=True))
        return 0

    for raw_line in sys.stdin:
        try:
            res = mon.submit_owner_command(raw_line)
            print(json.dumps(res, sort_keys=True))
            if res.get("status") in {"approved", "overridden"}:
                return 0
        except MonitorError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
