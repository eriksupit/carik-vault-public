#!/usr/bin/env python3
"""Exclusive per-path lease manager for adaptive write_set expansion (M1 Task 2.2).

Enforces:
- Fixed protected list (case-insensitive APFS safe) + unconditional cross-run-dir realpath lease refusal
- Contract hash integrity verification in __init__
- Fail-closed defaults: unknown brains refused, taint_in defaults to True unless explicitly cleared
- Process-exit-before-lease-release invariant (never releases on DONE/BLOCKED/TTL alone)
- Persistent (run, brain) max_expansions counter across respawns
- Monotonic taint_in per (run, brain) across respawns (tainted => 0 auto-expansions)
- Wait-for-graph cycle deadlock refusal (BLOCKED + owner_only_fact naming holder)
- Per-path owner-approved protected_grant (never in write_envelope, released at pane exit)
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import pathlib
import time
from typing import Any


def _load_sibling(name: str, filename: str):
    path = pathlib.Path(__file__).resolve().parent / filename
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


BS = _load_sibling("brief_schema", "brief-schema.py")
RM = _load_sibling("reference_monitor", "reference-monitor.py")


class LeaseError(Exception):
    """Raised when a lease invariant is violated."""


def _paths_overlap(a: str, b: str) -> bool:
    na = BS.normalize_rel_path(a).casefold()
    nb = BS.normalize_rel_path(b).casefold()
    return na == nb or na.startswith(nb + "/") or nb.startswith(na + "/")


class LeaseManager:
    def __init__(
        self,
        repo_root: pathlib.Path,
        run_id: str,
        contract: dict[str, Any],
        *,
        approved_contract_hash: str | None = None,
        monitor: Any | None = None,
    ) -> None:
        self.repo_root = repo_root.resolve()
        self.run_id = run_id
        self.contract = contract
        self.monitor = monitor
        if approved_contract_hash is not None:
            expected_hash = hashlib.sha256(RM.canonical_payload_bytes(contract)).hexdigest()
            if approved_contract_hash != expected_hash:
                raise LeaseError(
                    f"approved_contract_hash mismatch: expected {expected_hash}, got {approved_contract_hash}"
                )
        self.approved_contract_hash = approved_contract_hash
        self.monitor_dir = self.repo_root / ".agents" / "sessions" / "runs" / run_id / "monitor"
        self.monitor_dir.mkdir(parents=True, exist_ok=True)
        self.state_path = self.monitor_dir / "leases-state.json"
        self.ledger_path = self.monitor_dir / "leases-ledger.jsonl"

        self.leases: dict[str, dict[str, Any]] = {}
        self.expansions_used: dict[str, int] = {}
        self.taint_in: dict[str, bool] = {}
        self.registered_brains: set[str] = set()
        self.read_only_brains: set[str] = set()
        self.wait_for: dict[str, set[str]] = {}
        self.pending_protected: dict[str, dict[str, Any]] = {}
        self._load_state()

    def _append_ledger(self, record: dict[str, Any]) -> None:
        entry = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "run_id": self.run_id, **record}
        with self.ledger_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, sort_keys=True, ensure_ascii=False) + "\n")

    def _save_state(self) -> None:
        data = {
            "leases": self.leases,
            "expansions_used": self.expansions_used,
            "taint_in": self.taint_in,
            "registered_brains": sorted(self.registered_brains),
            "read_only_brains": sorted(self.read_only_brains),
            "wait_for": {k: sorted(v) for k, v in self.wait_for.items()},
        }
        self.state_path.write_text(json.dumps(data, sort_keys=True, indent=2) + "\n", encoding="utf-8")

    def _load_state(self) -> None:
        if not self.state_path.is_file():
            return
        data = json.loads(self.state_path.read_text(encoding="utf-8"))
        self.leases = data.get("leases", {})
        self.expansions_used = {k: int(v) for k, v in data.get("expansions_used", {}).items()}
        self.taint_in = {k: bool(v) for k, v in data.get("taint_in", {}).items()}
        self.registered_brains = set(data.get("registered_brains", []))
        self.read_only_brains = set(data.get("read_only_brains", []))
        self.wait_for = {k: set(v) for k, v in data.get("wait_for", {}).items()}

    def register_brain(
        self,
        brain: str,
        *,
        initial_write_set: list[str] | None = None,
        web_enabled: bool = True,
        has_raw_kb_input: bool = False,
    ) -> None:
        """Register a brain from the run roster; derives read-only status and monotonic taint_in."""
        self.registered_brains.add(brain)
        ws = list(initial_write_set or [])
        if not ws:
            self.read_only_brains.add(brain)
        # Monotonic taint_in: default True unless explicitly launched with web_enabled=False and no raw-kb
        incoming_taint = bool(web_enabled or has_raw_kb_input)
        prev = self.taint_in.get(brain)
        self.taint_in[brain] = incoming_taint if prev is None else (prev or incoming_taint)
        self._save_state()
        for p in ws:
            self.grant_initial_lease(brain, p)

    def resolve_and_check_target(self, brain: str, rel_path: str) -> str:
        """Resolve realpath against repo_root; refuse unsafe chars, symlinks escaping repo,
        or any path under another brain's run dir.
        """
        if not BS.is_safe_rel_path(rel_path):
            raise LeaseError(f"unsafe relative path: {rel_path!r}")
        norm = BS.normalize_rel_path(rel_path)
        resolved = (self.repo_root / norm).resolve()
        try:
            real_rel = resolved.relative_to(self.repo_root).as_posix()
        except ValueError as exc:
            raise LeaseError(f"path escapes repository root: {rel_path!r} -> {resolved}") from exc

        runs_prefix = f".agents/sessions/runs/{self.run_id}/".casefold()
        folded = real_rel.casefold()
        if folded.startswith(runs_prefix):
            rest = folded[len(runs_prefix) :]
            owner_segment = rest.split("/", 1)[0]
            if owner_segment != brain.casefold():
                raise LeaseError(
                    f"cross-run-dir lease unconditionally refused: {brain!r} cannot lease {real_rel!r}"
                )
        elif folded == ".agents/sessions/runs" or folded.startswith(".agents/sessions/runs/"):
            raise LeaseError(f"other-run directory lease refused: {real_rel!r}")
        return real_rel

    def set_taint(self, brain: str, *, web_enabled: bool = True, has_raw_kb_input: bool = False) -> bool:
        """Monotonic taint_in per (run, brain): once True, never resets to False across respawns."""
        incoming = bool(web_enabled or has_raw_kb_input)
        prev = self.taint_in.get(brain)
        self.taint_in[brain] = incoming if prev is None else (prev or incoming)
        self._save_state()
        return self.taint_in[brain]

    def _find_conflicting_holders(self, brain: str, real_rel: str) -> list[tuple[str, str]]:
        conflicts: list[tuple[str, str]] = []
        for leased_path, meta in self.leases.items():
            if meta["brain"] == brain:
                continue
            if _paths_overlap(leased_path, real_rel):
                conflicts.append((leased_path, meta["brain"]))
        return conflicts

    def _would_create_cycle(self, waiter: str, holders: set[str]) -> bool:
        visited: set[str] = set()
        stack = list(holders)
        while stack:
            cur = stack.pop()
            if cur == waiter:
                return True
            if cur in visited:
                continue
            visited.add(cur)
            stack.extend(self.wait_for.get(cur, set()))
        return False

    def grant_initial_lease(self, brain: str, rel_path: str) -> dict[str, Any]:
        """Grant an initial Brief.write_set lease at spawn time (does not consume max_expansions)."""
        if not self.approved_contract_hash:
            raise LeaseError("cannot grant initial lease without owner-approved Goal Contract hash")
        self.registered_brains.add(brain)
        real_rel = self.resolve_and_check_target(brain, rel_path)
        if BS.is_own_run_dir(real_rel, self.run_id, brain):
            return {"status": "exempt_own_run_dir", "path": real_rel}
        if BS.is_protected_path(real_rel, run_id=self.run_id, brain=brain):
            raise LeaseError(f"protected path cannot be in initial write_set: {real_rel!r}")
        if not BS.path_in_envelope(real_rel, self.contract.get("write_envelope", [])):
            raise LeaseError(f"initial write_set path outside write_envelope: {real_rel!r}")
        conflicts = self._find_conflicting_holders(brain, real_rel)
        if conflicts:
            raise LeaseError(f"initial write_set conflict on {real_rel!r}: held by {conflicts}")
        self.leases[real_rel] = {"brain": brain, "kind": "envelope", "pending_stop": False}
        self._save_state()
        self._append_ledger({"event": "initial_lease_granted", "brain": brain, "path": real_rel})
        return {"status": "granted", "path": real_rel}

    def request_expansion(
        self,
        brain: str,
        rel_path: str,
        *,
        effects: list[str] | None = None,
    ) -> dict[str, Any]:
        """Evaluate all conditions for automatic write_set expansion (fail-closed)."""
        if not self.approved_contract_hash:
            return {"status": "refused", "reason": "no owner-approved Goal Contract hash"}

        if brain not in self.registered_brains:
            reason = f"unregistered brain {brain!r} refused (fail-closed)"
            self._append_ledger({"event": "expansion_refused_unknown_brain", "brain": brain, "path": rel_path})
            return {"status": "refused", "reason": reason}

        try:
            real_rel = self.resolve_and_check_target(brain, rel_path)
        except LeaseError as exc:
            self._append_ledger({"event": "expansion_refused", "brain": brain, "path": rel_path, "reason": str(exc)})
            return {"status": "refused", "reason": str(exc)}

        if BS.is_own_run_dir(real_rel, self.run_id, brain):
            return {"status": "exempt_own_run_dir", "path": real_rel}

        if BS.is_protected_path(real_rel, run_id=self.run_id, brain=brain):
            reason = f"protected path requires per-path protected_grant: {real_rel!r}"
            self._append_ledger({"event": "expansion_requires_owner", "brain": brain, "path": real_rel, "reason": reason})
            return {"status": "requires_protected_grant", "path": real_rel, "reason": reason}

        if not BS.path_in_envelope(real_rel, self.contract.get("write_envelope", [])):
            reason = f"path outside approved write_envelope: {real_rel!r}"
            self._append_ledger({"event": "expansion_requires_amendment", "brain": brain, "path": real_rel, "reason": reason})
            return {"status": "requires_contract_amendment", "path": real_rel, "reason": reason}

        # Fail-closed taint_in default: True unless explicitly recorded False in ledger
        if self.taint_in.get(brain, True):
            reason = f"brain {brain!r} has taint_in=True (default fail-closed); automatic expansion barred"
            self._append_ledger({"event": "expansion_refused_tainted", "brain": brain, "path": real_rel})
            return {"status": "requires_owner_approval", "path": real_rel, "reason": reason}

        derived = BS.derive_risk_class([real_rel], list(effects or []), run_id=self.run_id, brain=brain)
        max_risk = self.contract.get("max_risk_class", "R2")
        if BS.RISK_ORDER[derived] > BS.RISK_ORDER[max_risk]:
            reason = f"derived risk {derived} exceeds max_risk_class {max_risk}"
            self._append_ledger({"event": "expansion_refused_risk", "brain": brain, "path": real_rel, "derived": derived})
            return {"status": "requires_owner_approval", "path": real_rel, "reason": reason}

        if brain in self.read_only_brains and derived in {"R2", "R3"}:
            reason = f"read-only brain {brain!r} first durable write ({derived}) requires owner approve"
            self._append_ledger({"event": "expansion_requires_owner_ro_upgrade", "brain": brain, "path": real_rel})
            return {"status": "requires_owner_approval", "path": real_rel, "reason": reason}

        used = self.expansions_used.get(brain, 0)
        cap = int(self.contract.get("max_expansions", 0))
        if used >= cap:
            reason = f"brain {brain!r} reached max_expansions ({used}/{cap})"
            self._append_ledger({"event": "expansion_refused_cap", "brain": brain, "path": real_rel, "used": used, "cap": cap})
            return {"status": "refused", "path": real_rel, "reason": reason}

        conflicts = self._find_conflicting_holders(brain, real_rel)
        if conflicts:
            holders = {h for _, h in conflicts}
            if self._would_create_cycle(brain, holders):
                fact = f"wait-for cycle detected involving {brain} -> {sorted(holders)} on {real_rel}"
                self._append_ledger({"event": "expansion_deadlock_blocked", "brain": brain, "path": real_rel, "holders": sorted(holders)})
                return {"status": "BLOCKED", "path": real_rel, "holders": sorted(holders), "owner_only_fact": fact}
            self.wait_for.setdefault(brain, set()).update(holders)
            self._save_state()
            self._append_ledger({"event": "expansion_queued", "brain": brain, "path": real_rel, "holders": sorted(holders)})
            return {"status": "queued", "path": real_rel, "holders": sorted(holders)}

        self.leases[real_rel] = {"brain": brain, "kind": "envelope", "pending_stop": False}
        self.expansions_used[brain] = used + 1
        self.wait_for.pop(brain, None)
        self._save_state()
        self._append_ledger(
            {"event": "expansion_granted", "brain": brain, "path": real_rel, "expansions_used": used + 1}
        )
        return {"status": "granted", "path": real_rel, "expansions_used": used + 1}

    def request_protected_grant(self, brain: str, rel_path: str, reason: str) -> tuple[str, str]:
        """Render an individual owner approval block for a per-path protected_grant."""
        if not self.approved_contract_hash:
            raise LeaseError("cannot request protected_grant without owner-approved Goal Contract")
        real_rel = self.resolve_and_check_target(brain, rel_path)
        if not BS.is_protected_path(real_rel, run_id=self.run_id, brain=brain):
            raise LeaseError(f"path is not protected: {real_rel!r}")
        conflicts = self._find_conflicting_holders(brain, real_rel)
        if conflicts:
            raise LeaseError(f"protected_grant conflict on {real_rel!r}: held by {conflicts}")
        payload = {"op": "protected_grant", "run_id": self.run_id, "brain": brain, "path": real_rel, "reason": reason}
        if self.monitor is not None:
            block, digest = self.monitor.register_pending_approval("protected_grant", payload)
        else:
            block, digest = RM.render_approval_block("protected_grant", payload)
        self.pending_protected[digest] = payload
        self._append_ledger({"event": "protected_grant_rendered", "brain": brain, "path": real_rel, "sha256": digest})
        return block, digest

    def approve_protected_grant(self, sha256_hex: str) -> dict[str, Any]:
        spec = self.pending_protected.pop(sha256_hex, None)
        if not spec:
            raise LeaseError(f"unknown protected_grant sha256: {sha256_hex}")
        brain = spec["brain"]
        real_rel = spec["path"]
        conflicts = self._find_conflicting_holders(brain, real_rel)
        if conflicts:
            raise LeaseError(f"protected_grant conflict at approval time: {conflicts}")
        self.leases[real_rel] = {"brain": brain, "kind": "protected_grant", "pending_stop": False}
        self._save_state()
        self._append_ledger({"event": "protected_grant_approved", "brain": brain, "path": real_rel, "sha256": sha256_hex})
        return {"status": "granted", "kind": "protected_grant", "brain": brain, "path": real_rel}

    def mark_state_change(self, brain: str, state: str) -> dict[str, Any]:
        held = [p for p, m in self.leases.items() if m["brain"] == brain]
        for p in held:
            self.leases[p]["pending_stop"] = True
        self._save_state()
        self._append_ledger({"event": "holder_state_changed_leases_retained", "brain": brain, "state": state, "held": held})
        return {"status": "leases_retained_until_exit", "brain": brain, "held": held}

    def confirm_process_exit(self, brain: str, *, removed_paths: list[str] | None = None) -> list[str]:
        released: list[str] = []
        target_set = {BS.normalize_rel_path(x).casefold() for x in removed_paths} if removed_paths is not None else None
        for p in list(self.leases.keys()):
            if self.leases[p]["brain"] != brain:
                continue
            if target_set is None or BS.normalize_rel_path(p).casefold() in target_set:
                del self.leases[p]
                released.append(p)
        for w in list(self.wait_for.keys()):
            self.wait_for[w].discard(brain)
            if not self.wait_for[w]:
                del self.wait_for[w]
        self._save_state()
        self._append_ledger({"event": "leases_released_after_exit", "brain": brain, "released": released})
        return released

    def active_leases_for(self, brain: str) -> list[str]:
        return sorted(p for p, m in self.leases.items() if m["brain"] == brain)
