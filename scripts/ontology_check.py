from __future__ import annotations

import argparse
import ast
import copy
from dataclasses import asdict, dataclass
import json
from pathlib import Path
import re
import subprocess

if __package__:
    from .spawn_vault import (
        Anchor,
        OntologyYamlError,
        anchor_from_dict as _anchor_from_dict,
        check_anchor_containment,
        dump_ontology_yaml,
        is_eligible_approval_anchor as _is_eligible_approval_anchor,
        parse_ontology_yaml,
        project_sys_ontology_yaml as rewrite_sys_yaml_for_child_profile,
        resolve_anchor,
        resolve_anchor_span,
    )
else:
    from spawn_vault import (
        Anchor,
        OntologyYamlError,
        anchor_from_dict as _anchor_from_dict,
        check_anchor_containment,
        dump_ontology_yaml,
        is_eligible_approval_anchor as _is_eligible_approval_anchor,
        parse_ontology_yaml,
        project_sys_ontology_yaml as rewrite_sys_yaml_for_child_profile,
        resolve_anchor,
        resolve_anchor_span,
    )

SCOPED_ID_RE = re.compile(
    r"^(sys|ws|owner):(harness|skills|governance|memory|project|research|owner|domain):[a-z0-9_]+:[a-z0-9-]{1,64}$"
)
DIR_TO_SCOPE = {
    "system": "sys",
    "workspace": "ws",
    "private": "owner",
}
VALID_REVIEW_STATUSES = frozenset({"proposed", "approved", "disputed", "superseded", "retired"})
VALID_PROVENANCES = frozenset({"owner_statement", "external_source", "observed_event", "agent_inference"})
RECORD_LIST_KEYS = ("entities", "links", "assessments", "metrics")

REQUIRED_TIER2_OPS = (
    "sys:harness:capability:native-subagent-define",
    "sys:harness:capability:native-subagent-invoke",
    "sys:harness:capability:native-subagent-send-message",
    "sys:harness:capability:native-subagent-wait-notify",
    "sys:harness:capability:native-subagent-inspect",
    "sys:harness:capability:native-subagent-stop-cancel",
)


OWNER_PROTECTED_GOVERNANCE_ROOT_FILES = frozenset({"AGENTS.md", "WORKFLOW.md", "CREATIVE-LAW.md"})


def _line_hint_is_stale(line_hint: int | None, start_line: int | None, end_line: int | None) -> bool:
    if line_hint is None or start_line is None:
        return False
    upper = end_line if end_line is not None else start_line
    return line_hint < start_line or line_hint > upper


def _child_protected_root_files(vault_root: Path) -> set[str]:
    protected: set[str] = set()
    rel_meta = vault_root / ".agents" / "carik-release.json"
    if rel_meta.is_file() and not rel_meta.is_symlink():
        try:
            raw = json.loads(rel_meta.read_text(encoding="utf-8"))
            items = raw.get("protected_user_paths")
            if isinstance(items, list):
                for entry in items:
                    if isinstance(entry, str):
                        protected.add(entry.strip().replace("\\", "/").rstrip("/"))
        except (OSError, ValueError):
            pass
    protect_txt = vault_root / ".agents" / "update-protect.txt"
    if protect_txt.is_file() and not protect_txt.is_symlink():
        try:
            for line in protect_txt.read_text(encoding="utf-8").splitlines():
                cleaned = line.strip()
                if cleaned and not cleaned.startswith("#"):
                    protected.add(cleaned.replace("\\", "/").rstrip("/"))
        except OSError:
            pass
    folded = {p.casefold() for p in protected}
    return {name for name in OWNER_PROTECTED_GOVERNANCE_ROOT_FILES if name.casefold() in folded}


@dataclass(frozen=True)
class Finding:
    severity: str
    code: str
    file: str
    record_id: str | None
    message: str
    anchor_path: str | None = None


def check_approval_evidence(
    record: dict[str, object],
    vault_root: Path,
    *,
    mode: str,
    file_rel: str = "",
) -> list[Finding]:
    rec_id = str(record.get("id", "")) or None
    if record.get("review_status") != "approved":
        return []
    ev_list = record.get("approval_evidence")
    if not isinstance(ev_list, list) or not ev_list:
        return [
            Finding(
                severity="C",
                code="INELIGIBLE_APPROVAL_EVIDENCE",
                file=file_rel,
                record_id=rec_id,
                message="approved record requires non-empty eligible approval_evidence (derived status: unverified)",
            )
        ]

    findings: list[Finding] = []
    valid_count = 0
    for item in ev_list:
        anchor = _anchor_from_dict(item)
        if anchor is None:
            findings.append(
                Finding(
                    severity="C",
                    code="INELIGIBLE_APPROVAL_EVIDENCE",
                    file=file_rel,
                    record_id=rec_id,
                    message="malformed approval_evidence anchor entry",
                )
            )
            continue
        status, start_line, end_line = resolve_anchor_span(vault_root, anchor)
        if status != "resolved":
            findings.append(
                Finding(
                    severity="C",
                    code="INELIGIBLE_APPROVAL_EVIDENCE",
                    file=file_rel,
                    record_id=rec_id,
                    message=f"approval_evidence anchor '{anchor.path}' failed resolution ({status})",
                    anchor_path=anchor.path,
                )
            )
            continue
        if not _is_eligible_approval_anchor(record, anchor, vault_root, mode=mode):
            findings.append(
                Finding(
                    severity="C",
                    code="INELIGIBLE_APPROVAL_EVIDENCE",
                    file=file_rel,
                    record_id=rec_id,
                    message=f"approval_evidence anchor '{anchor.path}' is not an eligible D5 approval class in mode '{mode}'",
                    anchor_path=anchor.path,
                )
            )
            continue
        valid_count += 1
        if _line_hint_is_stale(anchor.line_hint, start_line, end_line):
            findings.append(
                Finding(
                    severity="B",
                    code="STALE_LINE_HINT",
                    file=file_rel,
                    record_id=rec_id,
                    message=f"approval_evidence line_hint {anchor.line_hint} falls outside resolved span {start_line}-{end_line}",
                    anchor_path=anchor.path,
                )
            )
    if valid_count == 0 and not any(f.severity == "C" for f in findings):
        findings.append(
            Finding(
                severity="C",
                code="INELIGIBLE_APPROVAL_EVIDENCE",
                file=file_rel,
                record_id=rec_id,
                message="no eligible resolved approval_evidence anchor found",
            )
        )
    return findings


def _iter_record_primary_anchors(record: dict[str, object]) -> list[object]:
    anchors: list[object] = []
    if isinstance(record.get("anchors"), list):
        anchors.extend(record["anchors"])
    if isinstance(record.get("evidence"), list):
        anchors.extend(record["evidence"])
    assessments = record.get("assessments")
    if isinstance(assessments, dict):
        for dim_val in assessments.values():
            if isinstance(dim_val, dict) and isinstance(dim_val.get("evidence"), list):
                anchors.extend(dim_val["evidence"])
    return anchors


def _resolve_mode(vault_root: Path, mode: str) -> str:
    if mode != "auto":
        return mode
    return "child" if (vault_root / ".agents" / "carik-release.json").is_file() else "factory"


def _iter_ontology_files(ontology_dir: Path) -> list[tuple[str, Path]]:
    found: list[tuple[str, Path]] = []
    for sub, scope in DIR_TO_SCOPE.items():
        base = ontology_dir / sub
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*.yaml")):
            if path.is_file():
                found.append((scope, path))
    return found


def _find_cycles(edges: dict[str, list[str]]) -> list[list[str]]:
    visited: set[str] = set()
    in_stack: set[str] = set()
    stack: list[str] = []
    cycles: list[list[str]] = []

    def dfs(node: str) -> None:
        visited.add(node)
        in_stack.add(node)
        stack.append(node)
        for nxt in edges.get(node, []):
            if nxt in in_stack:
                start = stack.index(nxt)
                cycles.append(stack[start:] + [nxt])
            elif nxt not in visited:
                dfs(nxt)
        stack.pop()
        in_stack.remove(node)

    for start_node in sorted(edges):
        if start_node not in visited:
            dfs(start_node)
    return cycles


def check_ontology(
    vault_root: Path,
    *,
    ontology_dir: Path | None = None,
    mode: str = "auto",
) -> list[Finding]:
    resolved_mode = _resolve_mode(vault_root, mode)
    child_protected_root_files = _child_protected_root_files(vault_root) if resolved_mode == "child" else set()
    base_dir = ontology_dir if ontology_dir is not None else vault_root / ".agents" / "ontology"
    findings: list[Finding] = []
    if not base_dir.is_dir():
        return findings

    seen_ids: dict[str, tuple[str, dict[str, object]]] = {}
    all_records: list[tuple[str, str, dict[str, object]]] = []
    requires_edges: dict[str, list[str]] = {}
    supersedes_edges: dict[str, list[str]] = {}

    for dir_scope, yaml_path in _iter_ontology_files(base_dir):
        try:
            rel = yaml_path.relative_to(vault_root).as_posix()
        except ValueError:
            rel = yaml_path.as_posix()
        try:
            doc = parse_ontology_yaml(yaml_path.read_text(encoding="utf-8"))
        except (OSError, OntologyYamlError) as exc:
            findings.append(
                Finding(
                    severity="C",
                    code="MALFORMED_YAML",
                    file=rel,
                    record_id=None,
                    message=str(exc),
                )
            )
            continue

        if doc.get("schema_version") != 1:
            findings.append(
                Finding(
                    severity="C",
                    code="MALFORMED_YAML",
                    file=rel,
                    record_id=None,
                    message="schema_version must equal 1",
                )
            )
        if doc.get("scope") != dir_scope:
            findings.append(
                Finding(
                    severity="C",
                    code="SCOPE_MISMATCH",
                    file=rel,
                    record_id=None,
                    message=f"file scope '{doc.get('scope')}' does not match directory scope '{dir_scope}'",
                )
            )

        for list_key in RECORD_LIST_KEYS:
            items = doc.get(list_key)
            if items is None:
                continue
            if not isinstance(items, list):
                findings.append(
                    Finding(
                        severity="C",
                        code="MALFORMED_YAML",
                        file=rel,
                        record_id=None,
                        message=f"'{list_key}' must be a sequence",
                    )
                )
                continue
            for rec in items:
                if not isinstance(rec, dict):
                    findings.append(
                        Finding(
                            severity="C",
                            code="MALFORMED_YAML",
                            file=rel,
                            record_id=None,
                            message=f"record in '{list_key}' must be a mapping",
                        )
                    )
                    continue
                rec_id = rec.get("id")
                if not isinstance(rec_id, str) or not SCOPED_ID_RE.match(rec_id):
                    findings.append(
                        Finding(
                            severity="C",
                            code="SCOPE_MISMATCH",
                            file=rel,
                            record_id=str(rec_id) if rec_id is not None else None,
                            message=f"invalid scoped ID '{rec_id}'",
                        )
                    )
                    continue
                id_scope = rec_id.split(":", 1)[0]
                if id_scope != dir_scope:
                    findings.append(
                        Finding(
                            severity="C",
                            code="SCOPE_MISMATCH",
                            file=rel,
                            record_id=rec_id,
                            message=f"record ID scope '{id_scope}' mismatches directory scope '{dir_scope}'",
                        )
                    )
                if rec_id in seen_ids:
                    prev_file = seen_ids[rec_id][0]
                    findings.append(
                        Finding(
                            severity="C",
                            code="DUPLICATE_ID",
                            file=rel,
                            record_id=rec_id,
                            message=f"duplicate ID '{rec_id}' declared in '{prev_file}' and '{rel}'",
                        )
                    )
                else:
                    seen_ids[rec_id] = (rel, rec)
                all_records.append((dir_scope, rel, rec))

                status_val = rec.get("review_status")
                if status_val not in VALID_REVIEW_STATUSES:
                    findings.append(
                        Finding(
                            severity="C",
                            code="MALFORMED_YAML",
                            file=rel,
                            record_id=rec_id,
                            message=f"invalid review_status '{status_val}'",
                        )
                    )
                prov_val = rec.get("provenance")
                if prov_val is not None and prov_val not in VALID_PROVENANCES:
                    findings.append(
                        Finding(
                            severity="C",
                            code="MALFORMED_YAML",
                            file=rel,
                            record_id=rec_id,
                            message=f"invalid provenance '{prov_val}'",
                        )
                    )

                for raw_anchor in _iter_record_primary_anchors(rec):
                    anchor = _anchor_from_dict(raw_anchor)
                    if anchor is None:
                        findings.append(
                            Finding(
                                severity="C",
                                code="MALFORMED_YAML",
                                file=rel,
                                record_id=rec_id,
                                message="malformed anchor mapping",
                            )
                        )
                        continue
                    containment_err = check_anchor_containment(id_scope, anchor.path, mode=resolved_mode)
                    if containment_err is not None:
                        findings.append(
                            Finding(
                                severity="C",
                                code="SCOPE_MISMATCH",
                                file=rel,
                                record_id=rec_id,
                                message=containment_err,
                                anchor_path=anchor.path,
                            )
                        )
                        continue
                    res_status, start_line, end_line = resolve_anchor_span(vault_root, anchor)
                    if res_status == "missing_locator":
                        findings.append(
                            Finding(
                                severity="C",
                                code="MISSING_STRUCTURAL_LOCATOR",
                                file=rel,
                                record_id=rec_id,
                                message=f"anchor '{anchor.path}' lacks a structural locator",
                                anchor_path=anchor.path,
                            )
                        )
                    elif (
                        resolved_mode == "child"
                        and id_scope == "sys"
                        and status_val != "approved"
                        and anchor.path in child_protected_root_files
                        and res_status in ("missing", "ambiguous")
                    ):
                        locator_desc = anchor.heading or anchor.block_id or anchor.symbol or ""
                        findings.append(
                            Finding(
                                severity="B",
                                code="OWNER_FILE_DIVERGED",
                                file=rel,
                                record_id=rec_id,
                                message=(
                                    f"owner-protected file '{anchor.path}' diverged for locator "
                                    f"'{locator_desc}' ({res_status}; derived status: unverified)"
                                ),
                                anchor_path=anchor.path,
                            )
                        )
                    elif res_status in ("missing", "invalid_path"):
                        findings.append(
                            Finding(
                                severity="C",
                                code="ANCHOR_MISSING",
                                file=rel,
                                record_id=rec_id,
                                message=f"anchor '{anchor.path}' could not be resolved ({res_status})",
                                anchor_path=anchor.path,
                            )
                        )
                    elif res_status == "ambiguous":
                        findings.append(
                            Finding(
                                severity="C",
                                code="ANCHOR_AMBIGUOUS",
                                file=rel,
                                record_id=rec_id,
                                message=f"anchor '{anchor.path}' matched multiple structural targets",
                                anchor_path=anchor.path,
                            )
                        )
                    elif _line_hint_is_stale(anchor.line_hint, start_line, end_line):
                        findings.append(
                            Finding(
                                severity="B",
                                code="STALE_LINE_HINT",
                                file=rel,
                                record_id=rec_id,
                                message=f"line_hint {anchor.line_hint} falls outside resolved span {start_line}-{end_line}",
                                anchor_path=anchor.path,
                            )
                        )

                findings.extend(
                    check_approval_evidence(rec, vault_root, mode=resolved_mode, file_rel=rel)
                )

                if rec.get("relation") == "requires":
                    src = rec.get("from")
                    dst = rec.get("to")
                    if isinstance(src, str) and isinstance(dst, str):
                        requires_edges.setdefault(src, []).append(dst)

                sup_list = rec.get("supersedes")
                if isinstance(sup_list, list):
                    for old_id in sup_list:
                        if isinstance(old_id, str):
                            supersedes_edges.setdefault(rec_id, []).append(old_id)

    for cycle in _find_cycles(requires_edges):
        findings.append(
            Finding(
                severity="C",
                code="DEPENDENCY_CYCLE",
                file="",
                record_id=cycle[0],
                message=f"requires cycle detected: {' -> '.join(cycle)}",
            )
        )
    for cycle in _find_cycles(supersedes_edges):
        findings.append(
            Finding(
                severity="C",
                code="DEPENDENCY_CYCLE",
                file="",
                record_id=cycle[0],
                message=f"supersedes cycle detected: {' -> '.join(cycle)}",
            )
        )

    for dir_scope, rel, rec in all_records:
        rec_id = str(rec["id"])
        sup_list = rec.get("supersedes")
        if not isinstance(sup_list, list):
            continue
        for old_id in sup_list:
            if not isinstance(old_id, str):
                continue
            if old_id in seen_ids:
                old_rec = seen_ids[old_id][1]
                if old_rec.get("review_status") != "superseded" or old_rec.get("superseded_by") != rec_id:
                    findings.append(
                        Finding(
                            severity="C",
                            code="BROKEN_SUPERSESSION",
                            file=rel,
                            record_id=rec_id,
                            message=f"predecessor '{old_id}' lacks reciprocal review_status='superseded' and superseded_by='{rec_id}'",
                        )
                    )
            else:
                if (
                    resolved_mode == "child"
                    and dir_scope == "sys"
                    and rec.get("review_status") == "approved"
                    and old_id.startswith("sys:")
                ):
                    findings.append(
                        Finding(
                            severity="B",
                            code="PREDECESSOR_NOT_DISTRIBUTED",
                            file=rel,
                            record_id=rec_id,
                            message=f"superseded predecessor '{old_id}' is not distributed in this child profile",
                        )
                    )
                else:
                    findings.append(
                        Finding(
                            severity="C",
                            code="MISSING_SUPERSESSION_PREDECESSOR",
                            file=rel,
                            record_id=rec_id,
                            message=f"supersedes predecessor '{old_id}' does not exist",
                        )
                    )

    for dir_scope, rel, rec in all_records:
        if dir_scope != "ws":
            continue
        rec_id = str(rec["id"])
        for endpoint_key in ("from", "to"):
            target = rec.get(endpoint_key)
            if not isinstance(target, str) or not target.startswith("sys:"):
                continue
            target_entry = seen_ids.get(target)
            if target_entry is None:
                findings.append(
                    Finding(
                        severity="B",
                        code="UNRESOLVED_REFERENCE",
                        file=rel,
                        record_id=rec_id,
                        message=f"workspace link references unresolved system record '{target}'",
                    )
                )
                continue
            target_rec = target_entry[1]
            if target_rec.get("review_status") != "retired":
                continue
            replaced_by = target_rec.get("replaced_by")
            repl_note = f" (replaced_by: {replaced_by})" if isinstance(replaced_by, str) and replaced_by else ""
            findings.append(
                Finding(
                    severity="B",
                    code="RETIRED_REFERENCE",
                    file=rel,
                    record_id=rec_id,
                    message=f"workspace link references retired record '{target}'{repl_note}",
                )
            )

    return findings


def _review_label_for(record: dict[str, object]) -> str:
    status = str(record.get("review_status", "proposed"))
    if status == "approved":
        return "approved"
    return "proposed/unreviewed"


def load_ontology_records(
    vault_root: Path,
    *,
    ontology_dir: Path | None = None,
    include_private: bool = False,
) -> list[dict[str, object]]:
    base_dir = ontology_dir if ontology_dir is not None else vault_root / ".agents" / "ontology"
    if not base_dir.is_dir():
        return []
    records: list[dict[str, object]] = []
    for dir_scope, yaml_path in _iter_ontology_files(base_dir):
        if not include_private and dir_scope == "owner":
            continue
        doc = parse_ontology_yaml(yaml_path.read_text(encoding="utf-8"))
        try:
            rel = yaml_path.relative_to(vault_root).as_posix()
        except ValueError:
            rel = yaml_path.as_posix()
        for list_key in RECORD_LIST_KEYS:
            items = doc.get(list_key)
            if not isinstance(items, list):
                continue
            for rec in items:
                if isinstance(rec, dict):
                    copied = copy.deepcopy(rec)
                    copied["_source_file"] = rel
                    copied["_record_group"] = list_key
                    records.append(copied)
    return records


def _extract_dim(assessment: dict[str, object], dim: str) -> tuple[str, list[dict[str, object]]]:
    dims = assessment.get("assessments")
    if not isinstance(dims, dict):
        return ("unknown", [])
    entry = dims.get(dim)
    if not isinstance(entry, dict):
        return ("unknown", [])
    val = str(entry.get("value", "unknown"))
    ev = entry.get("evidence")
    anchors = [a for a in ev if isinstance(a, dict)] if isinstance(ev, list) else []
    return (val, anchors)


def _merge_interface_assessments(
    records: list[dict[str, object]],
    interface_id: str,
) -> tuple[dict[str, dict[str, object]], list[str], list[dict[str, object]]]:
    by_cap: dict[str, dict[str, object]] = {}
    versions: set[str] = set()
    all_anchors: list[dict[str, object]] = []

    for rec in records:
        if rec.get("id") == interface_id and isinstance(rec.get("anchors"), list):
            all_anchors.extend(a for a in rec["anchors"] if isinstance(a, dict))
        subject = rec.get("subject")
        if not isinstance(subject, dict) or subject.get("interface") != interface_id:
            continue
        cap_id = rec.get("capability")
        if not isinstance(cap_id, str):
            continue
        ver = str(subject.get("version", "unknown"))
        versions.add(ver)
        slot = by_cap.setdefault(
            cap_id,
            {
                "documented": "unknown",
                "documented_review_label": "unknown",
                "observed": "unknown",
                "verified": "unknown",
                "available_now": "unknown",
                "authorized": "unknown",
                "versions": [],
                "anchors": [],
            },
        )
        if ver not in slot["versions"]:
            slot["versions"].append(ver)
        rec_id = str(rec.get("id", ""))
        rec_label = _review_label_for(rec)
        for dim in ("documented", "observed", "verified", "authorized"):
            val, ev = _extract_dim(rec, dim)
            if val != "unknown":
                if dim == "documented":
                    if slot["documented"] == "unknown" or rec_id.startswith("ws:"):
                        slot["documented"] = val
                        slot["documented_review_label"] = rec_label
                else:
                    slot[dim] = val
                slot["anchors"].extend(ev)
                all_anchors.extend(ev)
    return by_cap, sorted(versions), all_anchors


def compare_interfaces(
    records: list[dict[str, object]],
    from_interface: str,
    to_interface: str,
) -> dict[str, object]:
    from_caps, from_vers, from_anchors = _merge_interface_assessments(records, from_interface)
    to_caps, to_vers, to_anchors = _merge_interface_assessments(records, to_interface)

    all_caps = sorted(set(from_caps) | set(to_caps))
    empty_slot = {
        "documented": "unknown",
        "documented_review_label": "unknown",
        "observed": "unknown",
        "verified": "unknown",
        "available_now": "unknown",
        "authorized": "unknown",
        "versions": [],
        "anchors": [],
    }
    capabilities: dict[str, dict[str, object]] = {}
    for cap_id in all_caps:
        f_entry = copy.deepcopy(from_caps.get(cap_id, empty_slot))
        t_entry = copy.deepcopy(to_caps.get(cap_id, empty_slot))
        f_entry["available_now"] = "unknown"
        t_entry["available_now"] = "unknown"
        capabilities[cap_id] = {"from": f_entry, "to": t_entry}

    harness_sys = [r for r in records if str(r.get("id", "")).startswith("sys:harness:")]
    target_sys = harness_sys if harness_sys else [r for r in records if str(r.get("id", "")).startswith("sys:")]
    sys_statuses = {_review_label_for(r) for r in target_sys}
    if not sys_statuses:
        sys_label = "unknown"
    elif sys_statuses == {"approved"}:
        sys_label = "approved"
    elif sys_statuses == {"proposed/unreviewed"}:
        sys_label = "proposed/unreviewed"
    else:
        sys_label = "mixed"

    return {
        "from_interface": from_interface,
        "to_interface": to_interface,
        "interfaces_distinct": from_interface != to_interface,
        "available_now_reset": "unknown",
        "sys_catalog_review_label": sys_label,
        "versions": {from_interface: from_vers, to_interface: to_vers},
        "capabilities": capabilities,
        "anchors": from_anchors + to_anchors,
    }


def trace_capability_impact(
    records: list[dict[str, object]],
    capability_id: str,
) -> dict[str, object]:
    relevant_links: list[dict[str, object]] = []
    reverse_graph: dict[str, list[dict[str, object]]] = {}
    forward_graph: dict[str, list[dict[str, object]]] = {}

    for rec in records:
        rel = rec.get("relation")
        if rel not in ("requires", "constrains"):
            continue
        src = rec.get("from")
        dst = rec.get("to")
        if isinstance(src, str) and isinstance(dst, str):
            reverse_graph.setdefault(dst, []).append(rec)
            forward_graph.setdefault(src, []).append(rec)

    visited: set[str] = {capability_id}
    queue: list[str] = [capability_id]
    impacted_ids: list[str] = []
    cycles_detected: list[tuple[str, str]] = []
    anchors: list[dict[str, object]] = []

    while queue:
        current = queue.pop(0)
        for link in reverse_graph.get(current, []):
            src = str(link["from"])
            relevant_links.append(
                {
                    "id": link.get("id"),
                    "from": src,
                    "relation": link.get("relation"),
                    "to": current,
                    "review_label": _review_label_for(link),
                    "evidence": link.get("evidence", []),
                }
            )
            if isinstance(link.get("evidence"), list):
                anchors.extend(a for a in link["evidence"] if isinstance(a, dict))
            if src in visited:
                cycles_detected.append((src, current))
            else:
                visited.add(src)
                impacted_ids.append(src)
                queue.append(src)
        for link in forward_graph.get(current, []):
            dst = str(link["to"])
            relevant_links.append(
                {
                    "id": link.get("id"),
                    "from": current,
                    "relation": link.get("relation"),
                    "to": dst,
                    "review_label": _review_label_for(link),
                    "evidence": link.get("evidence", []),
                }
            )
            if isinstance(link.get("evidence"), list):
                anchors.extend(a for a in link["evidence"] if isinstance(a, dict))
            if dst in visited:
                cycles_detected.append((current, dst))
            else:
                visited.add(dst)
                impacted_ids.append(dst)
                queue.append(dst)

    version_assessments: list[dict[str, object]] = []
    preserved_verified: list[dict[str, object]] = []
    for rec in records:
        if rec.get("capability") != capability_id:
            continue
        subject = rec.get("subject") if isinstance(rec.get("subject"), dict) else {}
        doc_val, doc_ev = _extract_dim(rec, "documented")
        ver_val, ver_ev = _extract_dim(rec, "verified")
        avail_val, _ = _extract_dim(rec, "available_now")
        entry = {
            "id": rec.get("id"),
            "interface": subject.get("interface", "unknown"),
            "version": subject.get("version", "unknown"),
            "platform": subject.get("platform", "unknown"),
            "documented": doc_val,
            "documented_review_label": _review_label_for(rec),
            "verified": ver_val,
            "available_now": avail_val,
            "anchors": doc_ev + ver_ev,
        }
        version_assessments.append(entry)
        anchors.extend(doc_ev + ver_ev)
        if ver_val != "unknown":
            preserved_verified.append(entry)

    harness_sys = [r for r in records if str(r.get("id", "")).startswith("sys:harness:")]
    target_sys = harness_sys if harness_sys else [r for r in records if str(r.get("id", "")).startswith("sys:")]
    sys_statuses = {_review_label_for(r) for r in target_sys}
    sys_label = "approved" if sys_statuses == {"approved"} else "proposed/unreviewed"

    return {
        "capability_id": capability_id,
        "impacted_ids": sorted(set(impacted_ids)),
        "impacted_links": relevant_links,
        "version_assessments": version_assessments,
        "preserved_verified_records": preserved_verified,
        "cycles_detected": cycles_detected,
        "sys_catalog_review_label": sys_label,
        "anchors": anchors,
    }


def evaluate_tier_readiness(
    records: list[dict[str, object]],
    interface_id: str,
    *,
    required_tier: str | None = None,
    session_assessments: list[dict[str, object]] | None = None,
) -> dict[str, object]:
    combined = list(records) + list(session_assessments or [])
    op_state: dict[str, dict[str, str]] = {}
    toolsets: dict[str, dict[str, dict[str, str]]] = {"subagent": {}, "swarm": {}, "tier1": {}}

    for rec in combined:
        subject = rec.get("subject")
        if not isinstance(subject, dict) or subject.get("interface") != interface_id:
            continue
        cap_id = rec.get("capability")
        if not isinstance(cap_id, str):
            continue
        slot = op_state.setdefault(
            cap_id,
            {
                "documented": "unknown",
                "documented_review_label": "unknown",
                "observed": "unknown",
                "verified": "unknown",
                "available_now": "unknown",
                "authorized": "unknown",
            },
        )
        is_session = rec in (session_assessments or []) or str(rec.get("id", "")).startswith("ws:")
        for dim in ("documented", "observed", "verified", "available_now", "authorized"):
            val, _ = _extract_dim(rec, dim)
            if val != "unknown":
                if dim == "documented":
                    if slot["documented"] == "unknown" or is_session:
                        slot["documented"] = val
                        slot["documented_review_label"] = _review_label_for(rec)
                elif is_session or slot[dim] == "unknown":
                    slot[dim] = val

    for cap_id, slot in op_state.items():
        if "swarm" in cap_id:
            toolsets["swarm"][cap_id] = slot
        elif cap_id in REQUIRED_TIER2_OPS or "subagent" in cap_id:
            toolsets["subagent"][cap_id] = slot
        elif "sandbox" in cap_id or "herdr" in cap_id or "pane" in cap_id:
            toolsets["tier1"][cap_id] = slot

    def _op_ready(cap_id: str) -> bool:
        st = op_state.get(cap_id, {})
        return st.get("verified") == "yes" and st.get("available_now") == "yes"

    missing_tier1: list[str] = []
    for cap in (
        "sys:harness:capability:os-sandbox-exec",
        "ws:harness:capability:herdr-env",
        "ws:harness:capability:local-pane-management",
    ):
        if not _op_ready(cap):
            missing_tier1.append(cap)
    tier1_ready = len(missing_tier1) == 0

    missing_tier2: list[str] = []
    for cap in REQUIRED_TIER2_OPS:
        if not _op_ready(cap):
            missing_tier2.append(cap)
    for swarm_cap in sorted(toolsets["swarm"]):
        if not _op_ready(swarm_cap):
            missing_tier2.append(swarm_cap)
    if not any(
        op_state.get(cap, {}).get("authorized") == "yes"
        for cap in (list(REQUIRED_TIER2_OPS) + list(toolsets["swarm"]))
    ):
        missing_tier2.append("owner_consent")

    tier2_ready = len(missing_tier2) == 0

    if required_tier in ("tier-1", "tier-1-herdr") and not tier1_ready:
        verdict = "BLOCKED"
        recommended_tier = "BLOCKED"
        enforcement_achieved = "blocked"
    elif required_tier in ("tier-2", "tier-2-native-subagent") and not tier2_ready:
        verdict = "BLOCKED"
        recommended_tier = "BLOCKED"
        enforcement_achieved = "blocked"
    elif tier1_ready:
        verdict = "READY"
        recommended_tier = "tier-1-herdr"
        enforcement_achieved = "os-sandbox"
    elif tier2_ready:
        verdict = "READY"
        recommended_tier = "tier-2-native-subagent"
        enforcement_achieved = "advisory"
    else:
        verdict = "FALLBACK_TIER_3"
        recommended_tier = "tier-3-sequential-honor"
        enforcement_achieved = "honor"

    return {
        "interface_id": interface_id,
        "required_tier": required_tier,
        "tier1_ready": tier1_ready,
        "tier2_ready": tier2_ready,
        "missing_tier1": missing_tier1,
        "missing_tier2": missing_tier2,
        "verdict": verdict,
        "recommended_tier": recommended_tier,
        "enforcement_achieved": enforcement_achieved,
        "toolsets": toolsets,
        "operations": op_state,
        "sys_catalog_review_label": "proposed/unreviewed",
    }


def evaluate_action_gate(
    assessment: dict[str, object],
    *,
    live_session: dict[str, object] | None = None,
) -> dict[str, object]:
    doc_val, doc_ev = _extract_dim(assessment, "documented")
    ver_val, ver_ev = _extract_dim(assessment, "verified")
    avail_val, _ = _extract_dim(assessment, "available_now")
    auth_val, _ = _extract_dim(assessment, "authorized")

    eff_avail = avail_val
    eff_auth = auth_val
    hook_observed = "unknown"
    if live_session is not None:
        if "available_now" in live_session:
            eff_avail = str(live_session["available_now"])
        if "authorized" in live_session:
            eff_auth = str(live_session["authorized"])
        if "hook_observed" in live_session:
            hook_observed = str(live_session["hook_observed"])

    drift_details: list[str] = []
    if live_session is not None and eff_avail in ("yes", "no"):
        if doc_val in ("yes", "no") and eff_avail != doc_val:
            drift_details.append(
                f"live available_now='{eff_avail}' disagrees with documented='{doc_val}'"
            )
        if ver_val in ("yes", "no") and eff_avail != ver_val:
            drift_details.append(
                f"live available_now='{eff_avail}' disagrees with historical verified='{ver_val}'"
            )

    if eff_avail != "yes":
        allowed = False
        reason = "unavailable_in_session"
    elif eff_auth != "yes":
        allowed = False
        reason = "missing_authorization"
    else:
        allowed = True
        reason = "permitted"

    safety_parity = "hook-enforced" if hook_observed == "yes" else "text-enforced"

    return {
        "allowed": allowed,
        "reason": reason,
        "effective_available_now": eff_avail,
        "effective_authorized": eff_auth,
        "safety_parity": safety_parity,
        "drift_detected": len(drift_details) > 0,
        "drift_details": drift_details,
        "documented_review_label": _review_label_for(assessment),
        "historical_record": copy.deepcopy(assessment),
        "anchors": doc_ev + ver_ev,
    }


def query_manifest_invocation_matrix(
    vault_root: Path,
    records: list[dict[str, object]],
    *,
    skill_name: str,
) -> dict[str, object]:
    skills_manifest_rel = ".agents/skills/manifest.json"
    carik_manifest_rel = "work/build/carik-manifest.json"

    sm_status, _ = resolve_anchor(
        vault_root, Anchor(path=skills_manifest_rel, symbol=f"harness_owned.{skill_name}")
    )
    cm_status, _ = resolve_anchor(
        vault_root, Anchor(path=carik_manifest_rel, symbol="skills")
    )

    skills_manifest = json.loads((vault_root / skills_manifest_rel).read_text(encoding="utf-8"))
    carik_manifest = json.loads((vault_root / carik_manifest_rel).read_text(encoding="utf-8"))

    owned_entry = skills_manifest.get("harness_owned", {}).get(skill_name)
    in_public = skill_name in set(carik_manifest.get("skills", []))
    in_app_build = False
    if isinstance(owned_entry, dict):
        if owned_entry.get("generated") == "universal":
            in_app_build = True
        elif "app-build" in (owned_entry.get("profiles") or []):
            in_app_build = True
    in_factory = owned_entry is not None

    interfaces = sorted(
        {
            str(r["id"])
            for r in records
            if isinstance(r.get("id"), str) and r.get("kind") == "interface"
        }
    )

    matrix: dict[str, dict[str, object]] = {}
    for iface_id in interfaces:
        caps, _, anchors = _merge_interface_assessments(records, iface_id)
        slash_doc = caps.get("sys:harness:capability:slash-command-invocation", {}).get("documented", "unknown")
        dollar_doc = caps.get("sys:harness:capability:dollar-skill-picker", {}).get("documented", "unknown")
        disc_doc = caps.get("sys:harness:capability:project-skill-discovery", {}).get("documented", "unknown")

        paths: list[str] = []
        if slash_doc == "yes":
            paths.append(f"/{skill_name}")
        if dollar_doc == "yes":
            paths.append(f"${skill_name}")
        if disc_doc == "yes" and not paths:
            paths.append("project-skill-discovery")
        paths.append(f"manual-read:.agents/skills/{skill_name}/SKILL.md")

        discovery_verified = caps.get("sys:harness:capability:project-skill-discovery", {}).get("verified", "unknown")

        matrix[iface_id] = {
            "profiles": {
                "public": {
                    "shipped": in_public,
                    "on_request_paths": paths if in_public else [],
                    "always_on": False,
                    "invocation_mode": "on-request",
                },
                "app-build": {
                    "shipped": in_app_build,
                    "on_request_paths": paths if in_app_build else [],
                    "always_on": False,
                    "invocation_mode": "on-request",
                },
                "factory": {
                    "shipped": in_factory,
                    "on_request_paths": paths if in_factory else [],
                    "always_on": False,
                    "invocation_mode": "on-request",
                },
            },
            "discovery_verified": discovery_verified,
            "documented_review_label": "proposed/unreviewed",
            "anchors": anchors,
        }

    return {
        "skill_name": skill_name,
        "manifest_anchors": {
            "skills_manifest": {"path": skills_manifest_rel, "symbol": f"harness_owned.{skill_name}", "status": sm_status},
            "carik_manifest": {"path": carik_manifest_rel, "symbol": "skills", "status": cm_status},
        },
        "profile_membership": {
            "public": in_public,
            "app-build": in_app_build,
            "factory": in_factory,
        },
        "always_on_activation": False,
        "invocation_mode": "on-request",
        "sys_catalog_review_label": "proposed/unreviewed",
        "interfaces": matrix,
    }


def evaluate_skill_prerequisites(
    records: list[dict[str, object]],
    skill_id: str,
    *,
    session_assessments: list[dict[str, object]] | None = None,
) -> dict[str, object]:
    by_id: dict[str, dict[str, object]] = {
        str(r["id"]): r for r in records if isinstance(r.get("id"), str)
    }
    requires_out: dict[str, list[dict[str, object]]] = {}
    for rec in records:
        if rec.get("relation") == "requires":
            src = rec.get("from")
            dst = rec.get("to")
            if isinstance(src, str) and isinstance(dst, str):
                requires_out.setdefault(src, []).append(rec)

    skills_sys = [r for r in records if str(r.get("id", "")).startswith("sys:skills:")]
    target_sys = skills_sys if skills_sys else [r for r in records if str(r.get("id", "")).startswith("sys:")]
    sys_statuses = {_review_label_for(r) for r in target_sys}
    sys_label = "approved" if sys_statuses == {"approved"} else "proposed/unreviewed"

    if skill_id not in by_id:
        return {
            "skill_id": skill_id,
            "ready": False,
            "blocked_reason": "unknown_skill",
            "replaced_by": None,
            "triggers": [],
            "required_skills": [],
            "required_capabilities": [],
            "missing_capabilities": [],
            "missing_required_skills": [],
            "retired_required_skills": [],
            "silent_swap_allowed": False,
            "sys_catalog_review_label": sys_label,
            "anchors": [],
        }

    skill_rec = by_id[skill_id]
    raw_triggers = skill_rec.get("triggers")
    triggers = [str(t) for t in raw_triggers if isinstance(t, str)] if isinstance(raw_triggers, list) else []

    anchors: list[dict[str, object]] = []
    if isinstance(skill_rec.get("anchors"), list):
        anchors.extend(a for a in skill_rec["anchors"] if isinstance(a, dict))

    is_skill = (skill_rec.get("kind") == "skill") or (
        skill_rec.get("kind") is None and skill_id.startswith("sys:skills:skill:")
    )
    if not is_skill:
        return {
            "skill_id": skill_id,
            "ready": False,
            "blocked_reason": "not_a_skill",
            "replaced_by": None,
            "triggers": triggers,
            "required_skills": [],
            "required_capabilities": [],
            "missing_capabilities": [],
            "missing_required_skills": [],
            "retired_required_skills": [],
            "silent_swap_allowed": False,
            "sys_catalog_review_label": sys_label,
            "anchors": anchors,
        }

    if skill_rec.get("review_status") == "retired":
        return {
            "skill_id": skill_id,
            "ready": False,
            "blocked_reason": "retired_skill",
            "replaced_by": skill_rec.get("replaced_by"),
            "triggers": triggers,
            "required_skills": [],
            "required_capabilities": [],
            "missing_capabilities": [],
            "missing_required_skills": [],
            "retired_required_skills": [],
            "silent_swap_allowed": False,
            "sys_catalog_review_label": sys_label,
            "anchors": anchors,
        }

    visited: set[str] = {skill_id}
    queue: list[str] = [skill_id]
    required_skills: set[str] = set()
    required_capabilities: set[str] = set()
    missing_required_skills: set[str] = set()
    retired_required_skills: set[str] = set()

    while queue:
        cur = queue.pop(0)
        for link in requires_out.get(cur, []):
            dst = str(link["to"])
            if isinstance(link.get("evidence"), list):
                anchors.extend(a for a in link["evidence"] if isinstance(a, dict))
            dst_rec = by_id.get(dst)
            if dst.startswith("sys:harness:capability:") or (dst_rec is not None and dst_rec.get("kind") == "capability"):
                required_capabilities.add(dst)
            elif dst != skill_id:
                required_skills.add(dst)
                if dst_rec is None:
                    missing_required_skills.add(dst)
                elif dst_rec.get("review_status") == "retired":
                    retired_required_skills.add(dst)
            if dst not in visited:
                visited.add(dst)
                queue.append(dst)

    cap_live: dict[str, dict[str, str]] = {}
    for assess in session_assessments or []:
        cap_id = assess.get("capability")
        if not isinstance(cap_id, str):
            continue
        avail_val, _ = _extract_dim(assess, "available_now")
        ver_val, _ = _extract_dim(assess, "verified")
        slot = cap_live.setdefault(cap_id, {"available_now": "unknown", "verified": "unknown"})
        if avail_val != "unknown":
            slot["available_now"] = avail_val
        if ver_val != "unknown":
            slot["verified"] = ver_val

    missing_capabilities: list[dict[str, object]] = []
    for cap_id in sorted(required_capabilities):
        live = cap_live.get(cap_id, {"available_now": "unknown", "verified": "unknown"})
        cap_rec = by_id.get(cap_id, {})
        cap_anchors = [a for a in cap_rec.get("anchors", []) if isinstance(a, dict)] if isinstance(cap_rec.get("anchors"), list) else []
        if live["available_now"] != "yes":
            missing_capabilities.append(
                {
                    "capability_id": cap_id,
                    "available_now": live["available_now"],
                    "verified": live["verified"],
                    "anchors": cap_anchors,
                }
            )

    if missing_required_skills:
        ready = False
        blocked_reason: str | None = "missing_required_skill"
    elif retired_required_skills:
        ready = False
        blocked_reason = "retired_required_skill"
    elif missing_capabilities:
        ready = False
        blocked_reason = "missing_executable_capability"
    else:
        ready = True
        blocked_reason = None

    return {
        "skill_id": skill_id,
        "ready": ready,
        "blocked_reason": blocked_reason,
        "replaced_by": skill_rec.get("replaced_by"),
        "triggers": triggers,
        "required_skills": sorted(required_skills),
        "required_capabilities": sorted(required_capabilities),
        "missing_capabilities": missing_capabilities,
        "missing_required_skills": sorted(missing_required_skills),
        "retired_required_skills": sorted(retired_required_skills),
        "silent_swap_allowed": False,
        "sys_catalog_review_label": sys_label,
        "anchors": anchors,
    }


def detect_skill_dependency_cycles(
    records: list[dict[str, object]],
    *,
    start_skill_id: str | None = None,
) -> dict[str, object]:
    edges: dict[str, list[str]] = {}
    edge_links: dict[tuple[str, str], list[dict[str, object]]] = {}
    for rec in records:
        if rec.get("relation") != "requires":
            continue
        src = rec.get("from")
        dst = rec.get("to")
        if isinstance(src, str) and isinstance(dst, str):
            edges.setdefault(src, []).append(dst)
            edge_links.setdefault((src, dst), []).append(rec)

    visited: set[str] = set()
    in_stack: set[str] = set()
    stack: list[str] = []
    seen_canonical: set[tuple[str, ...]] = set()
    cycles: list[dict[str, object]] = []

    def dfs(node: str) -> None:
        visited.add(node)
        in_stack.add(node)
        stack.append(node)
        for nxt in edges.get(node, []):
            if nxt in in_stack:
                start_idx = stack.index(nxt)
                loop = stack[start_idx:]
                min_pos = min(range(len(loop)), key=lambda i: loop[i])
                canonical = tuple(loop[min_pos:] + loop[:min_pos])
                if canonical not in seen_canonical:
                    seen_canonical.add(canonical)
                    nodes = loop + [nxt]
                    link_ids: list[str] = []
                    anchors: list[dict[str, object]] = []
                    for a, b in zip(nodes, nodes[1:]):
                        for lrec in edge_links.get((a, b), []):
                            lid = lrec.get("id")
                            if isinstance(lid, str) and lid not in link_ids:
                                link_ids.append(lid)
                            if isinstance(lrec.get("evidence"), list):
                                anchors.extend(x for x in lrec["evidence"] if isinstance(x, dict))
                    cycles.append({"nodes": nodes, "link_ids": link_ids, "anchors": anchors})
            elif nxt not in visited:
                dfs(nxt)
        stack.pop()
        in_stack.remove(node)

    roots = [start_skill_id] if start_skill_id is not None else sorted(edges)
    for root_node in roots:
        if root_node not in visited:
            dfs(root_node)

    return {
        "has_cycles": len(cycles) > 0,
        "cycles": cycles,
    }


def find_skill_conflicts(
    records: list[dict[str, object]],
    active_skill_ids: list[str],
) -> dict[str, object]:
    active_set = set(active_skill_ids)
    by_id: dict[str, dict[str, object]] = {
        str(r["id"]): r for r in records if isinstance(r.get("id"), str)
    }
    conflicts: list[dict[str, object]] = []
    for rec in records:
        if rec.get("relation") != "conflicts_with":
            continue
        src = rec.get("from")
        dst = rec.get("to")
        if not isinstance(src, str) or not isinstance(dst, str):
            continue
        if src in active_set and dst in active_set:
            precedence = rec.get("precedence_rule")
            if not isinstance(precedence, str) or not precedence:
                src_prec = by_id.get(src, {}).get("precedence_rule")
                dst_prec = by_id.get(dst, {}).get("precedence_rule")
                precedence = src_prec if isinstance(src_prec, str) else (dst_prec if isinstance(dst_prec, str) else None)
            evidence = [a for a in rec.get("evidence", []) if isinstance(a, dict)] if isinstance(rec.get("evidence"), list) else []
            conflicts.append(
                {
                    "link_id": rec.get("id"),
                    "from": src,
                    "to": dst,
                    "review_label": _review_label_for(rec),
                    "precedence_rule": precedence,
                    "evidence": evidence,
                }
            )
    return {
        "active_skill_ids": list(active_skill_ids),
        "conflicts": conflicts,
    }


def inspect_skill_replacements(
    records: list[dict[str, object]],
    skill_id: str,
    *,
    vault_root: Path | None = None,
    mode: str = "factory",
) -> dict[str, object]:
    by_id: dict[str, dict[str, object]] = {
        str(r["id"]): r for r in records if isinstance(r.get("id"), str)
    }
    target = by_id.get(skill_id, {})
    target_anchors = [a for a in target.get("anchors", []) if isinstance(a, dict)] if isinstance(target.get("anchors"), list) else []
    candidates: list[dict[str, object]] = []
    auto_substitute = False

    for rec in records:
        if rec.get("relation") != "replaces" or rec.get("to") != skill_id:
            continue
        status = str(rec.get("review_status", "proposed"))
        verified_approved = False
        if status == "approved" and vault_root is not None:
            ev_findings = check_approval_evidence(rec, vault_root, mode=mode)
            verified_approved = not any(f.severity == "C" for f in ev_findings)
        if verified_approved:
            auto_substitute = True
        candidates.append(
            {
                "link_id": rec.get("id"),
                "replacement_skill_id": rec.get("from"),
                "review_status": status,
                "review_label": _review_label_for(rec),
                "verified_approved": verified_approved,
                "evidence": [a for a in rec.get("evidence", []) if isinstance(a, dict)] if isinstance(rec.get("evidence"), list) else [],
                "approval_evidence": [a for a in rec.get("approval_evidence", []) if isinstance(a, dict)] if isinstance(rec.get("approval_evidence"), list) else [],
            }
        )

    return {
        "skill_id": skill_id,
        "review_status": target.get("review_status", "unknown"),
        "replaced_by": target.get("replaced_by"),
        "candidates": candidates,
        "auto_substitute": auto_substitute,
        "anchors": target_anchors,
    }


def find_retired_workspace_references(
    records: list[dict[str, object]],
) -> list[dict[str, object]]:
    retired_sys: dict[str, dict[str, object]] = {
        str(r["id"]): r
        for r in records
        if str(r.get("id", "")).startswith("sys:") and r.get("review_status") == "retired"
    }
    hits: list[dict[str, object]] = []
    for rec in records:
        rec_id = str(rec.get("id", ""))
        if not rec_id.startswith("ws:"):
            continue
        for endpoint_key in ("from", "to"):
            target = rec.get(endpoint_key)
            if isinstance(target, str) and target in retired_sys:
                hits.append(
                    {
                        "link_id": rec_id,
                        "source_file": str(rec.get("_source_file", "")),
                        "from": rec.get("from"),
                        "to": rec.get("to"),
                        "retired_target": target,
                        "replaced_by": retired_sys[target].get("replaced_by"),
                        "evidence": [a for a in rec.get("evidence", []) if isinstance(a, dict)] if isinstance(rec.get("evidence"), list) else [],
                    }
                )
    return hits


def _anchor_detail(
    raw_anchor: object,
    status: str,
    source_file: str,
    *,
    role: str = "primary",
) -> dict[str, object]:
    entry: dict[str, object] = {"role": role, "status": status, "source_file": source_file}
    if isinstance(raw_anchor, dict):
        for key in ("path", "heading", "heading_path", "block_id", "symbol", "symbol_path", "doc_root", "line_hint"):
            if key in raw_anchor:
                entry[key] = copy.deepcopy(raw_anchor[key])
    return entry


def _evaluate_record_evidence_entry(
    rec: dict[str, object],
    vault_root: Path,
    *,
    resolved_mode: str,
    child_protected_root_files: set[str],
) -> dict[str, object]:
    rec_id = str(rec.get("id", ""))
    id_scope = rec_id.split(":", 1)[0] if ":" in rec_id else ""
    source_file = str(rec.get("_source_file", ""))
    review_status = str(rec.get("review_status", "proposed"))

    primary_anchors = _iter_record_primary_anchors(rec)
    broken_anchors: list[dict[str, object]] = []
    verified_anchors: list[dict[str, object]] = []

    if not primary_anchors:
        broken_anchors.append(
            {
                "role": "primary",
                "path": None,
                "status": "missing_anchor",
                "source_file": source_file,
            }
        )

    for raw_anchor in primary_anchors:
        anchor = _anchor_from_dict(raw_anchor)
        if anchor is None:
            broken_anchors.append(_anchor_detail(raw_anchor, "malformed", source_file))
            continue
        containment_err = check_anchor_containment(id_scope, anchor.path, mode=resolved_mode)
        if containment_err is not None:
            broken_anchors.append(_anchor_detail(raw_anchor, "out_of_scope", source_file))
            continue
        res_status, start_line, end_line = resolve_anchor_span(vault_root, anchor)
        if res_status == "resolved":
            detail = _anchor_detail(raw_anchor, "resolved", source_file)
            detail["section_start"] = start_line
            detail["section_end"] = end_line
            verified_anchors.append(detail)
        elif (
            resolved_mode == "child"
            and id_scope == "sys"
            and review_status != "approved"
            and anchor.path in child_protected_root_files
            and res_status in ("missing", "ambiguous")
        ):
            broken_anchors.append(_anchor_detail(raw_anchor, "owner_file_diverged", source_file))
        else:
            broken_anchors.append(_anchor_detail(raw_anchor, res_status, source_file))

    if review_status == "approved":
        ev_findings = check_approval_evidence(rec, vault_root, mode=resolved_mode, file_rel=source_file)
        class_c_ev = [f for f in ev_findings if f.severity == "C"]
        if class_c_ev:
            raw_ev_list = rec.get("approval_evidence")
            if isinstance(raw_ev_list, list) and raw_ev_list:
                for raw_ev in raw_ev_list:
                    ev_anchor = _anchor_from_dict(raw_ev)
                    if ev_anchor is None:
                        broken_anchors.append(_anchor_detail(raw_ev, "ineligible_approval", source_file, role="approval_evidence"))
                        continue
                    ev_status, _, _ = resolve_anchor_span(vault_root, ev_anchor)
                    if ev_status != "resolved":
                        broken_anchors.append(_anchor_detail(raw_ev, f"approval_{ev_status}", source_file, role="approval_evidence"))
                    elif not _is_eligible_approval_anchor(rec, ev_anchor, vault_root, mode=resolved_mode):
                        broken_anchors.append(_anchor_detail(raw_ev, "ineligible_approval", source_file, role="approval_evidence"))
            else:
                broken_anchors.append(
                    {
                        "role": "approval_evidence",
                        "path": None,
                        "status": "missing_approval_evidence",
                        "source_file": source_file,
                    }
                )

    is_verified = len(broken_anchors) == 0
    return {
        "id": rec_id,
        "source_file": source_file,
        "review_status": review_status,
        "review_label": _review_label_for(rec),
        "derived_status": "verified" if is_verified else "unverified",
        "e3_eligible": is_verified,
        "approved_effective": is_verified and review_status == "approved",
        "verified_anchors": verified_anchors,
        "broken_anchors": broken_anchors,
    }


def inspect_record_evidence(
    records: list[dict[str, object]],
    vault_root: Path,
    *,
    mode: str = "auto",
    record_ids: list[str] | None = None,
) -> dict[str, object]:
    resolved_mode = _resolve_mode(vault_root, mode)
    child_protected_root_files = _child_protected_root_files(vault_root) if resolved_mode == "child" else set()
    id_filter = set(record_ids) if record_ids is not None else None

    evaluated: list[dict[str, object]] = []
    verified_ids: list[str] = []
    unverified_ids: list[str] = []

    for rec in records:
        rec_id = str(rec.get("id", ""))
        if id_filter is not None and rec_id not in id_filter:
            continue
        entry = _evaluate_record_evidence_entry(
            rec,
            vault_root,
            resolved_mode=resolved_mode,
            child_protected_root_files=child_protected_root_files,
        )
        evaluated.append(entry)
        if entry["derived_status"] == "verified":
            verified_ids.append(rec_id)
        else:
            unverified_ids.append(rec_id)

    return {
        "mode": resolved_mode,
        "records_deleted": 0,
        "records": evaluated,
        "verified_ids": verified_ids,
        "unverified_ids": unverified_ids,
    }


def analyze_impact(
    records: list[dict[str, object]],
    target_id: str,
    *,
    vault_root: Path | None = None,
    mode: str = "auto",
    relations: tuple[str, ...] = ("requires", "constrains"),
    include_proposed: bool = True,
) -> dict[str, object]:
    resolved_mode = _resolve_mode(vault_root, mode) if vault_root is not None else (mode if mode != "auto" else "factory")
    child_protected_root_files = (
        _child_protected_root_files(vault_root)
        if (vault_root is not None and resolved_mode == "child")
        else set()
    )
    by_id: dict[str, dict[str, object]] = {
        str(r["id"]): r for r in records if isinstance(r.get("id"), str)
    }
    eval_cache: dict[str, dict[str, object]] = {}

    def _eval_cached(rec: dict[str, object]) -> dict[str, object] | None:
        if vault_root is None:
            return None
        rid = str(rec.get("id", ""))
        if rid not in eval_cache:
            eval_cache[rid] = _evaluate_record_evidence_entry(
                rec,
                vault_root,
                resolved_mode=resolved_mode,
                child_protected_root_files=child_protected_root_files,
            )
        return eval_cache[rid]

    approved_from_set: set[str] = set()
    metric_rule_from_set: set[str] = set()
    approved_links: list[dict[str, object]] = []
    proposed_links: list[dict[str, object]] = []
    unverified_links: list[dict[str, object]] = []
    excluded_non_dependency_links: list[dict[str, object]] = []

    for rec in records:
        if rec.get("to") != target_id:
            continue
        rel = rec.get("relation")
        src = rec.get("from")
        if not isinstance(rel, str) or not isinstance(src, str):
            continue
        evidence = [a for a in rec.get("evidence", []) if isinstance(a, dict)] if isinstance(rec.get("evidence"), list) else []
        link_summary: dict[str, object] = {
            "id": rec.get("id"),
            "from": src,
            "relation": rel,
            "to": target_id,
            "review_status": rec.get("review_status", "proposed"),
            "review_label": _review_label_for(rec),
            "source_file": str(rec.get("_source_file", "")),
            "evidence": evidence,
        }
        if rel not in relations:
            excluded_non_dependency_links.append(link_summary)
            continue

        status = str(rec.get("review_status", "proposed"))
        link_eval = _eval_cached(rec)
        src_rec = by_id.get(src)
        src_eval = _eval_cached(src_rec) if src_rec is not None else None

        if status == "approved":
            if vault_root is None:
                link_summary["derived_status"] = "unchecked"
                link_summary["e3_eligible"] = False
                unverified_links.append(link_summary)
            else:
                link_ok = bool(link_eval is not None and link_eval["approved_effective"])
                src_ok = True if src_eval is None else (src_eval["derived_status"] == "verified")
                if link_ok and src_ok:
                    link_summary["derived_status"] = "verified"
                    link_summary["e3_eligible"] = True
                    approved_links.append(link_summary)
                    approved_from_set.add(src)
                    if rel == "requires" and (
                        src_rec is not None
                        and src_rec.get("kind") == "rule"
                        and src_rec.get("review_status") == "approved"
                        and (src_eval is None or bool(src_eval["approved_effective"]))
                    ):
                        metric_rule_from_set.add(src)
                else:
                    link_summary["derived_status"] = "unverified"
                    link_summary["e3_eligible"] = False
                    broken: list[dict[str, object]] = []
                    if link_eval is not None:
                        broken.extend(link_eval["broken_anchors"])  # type: ignore[arg-type]
                    if src_eval is not None:
                        broken.extend(src_eval["broken_anchors"])  # type: ignore[arg-type]
                    link_summary["broken_anchors"] = broken
                    unverified_links.append(link_summary)
        elif status == "proposed":
            if include_proposed:
                if link_eval is not None and link_eval["derived_status"] != "verified":
                    link_summary["derived_status"] = "unverified"
                    link_summary["e3_eligible"] = False
                    link_summary["broken_anchors"] = link_eval["broken_anchors"]
                elif src_eval is not None and src_eval["derived_status"] != "verified":
                    link_summary["derived_status"] = "unverified"
                    link_summary["e3_eligible"] = False
                    link_summary["broken_anchors"] = src_eval["broken_anchors"]
                else:
                    link_summary["derived_status"] = "verified" if vault_root is not None else "proposed"
                    link_summary["e3_eligible"] = vault_root is not None
                proposed_links.append(link_summary)
        else:
            link_summary["derived_status"] = "unverified"
            link_summary["e3_eligible"] = False
            unverified_links.append(link_summary)

    approved_from_ids = sorted(approved_from_set)
    return {
        "target_id": target_id,
        "relations": list(relations),
        "approved_from_ids": approved_from_ids,
        "approved_unique_from_count": len(approved_from_ids),
        "approved_links": approved_links,
        "proposed_links": proposed_links,
        "unverified_links": unverified_links,
        "excluded_non_dependency_links": excluded_non_dependency_links,
        "metric_active_rules_requiring_skill": len(metric_rule_from_set),
    }


def evaluate_decision_status(
    records: list[dict[str, object]],
    decision_ids: list[str] | None = None,
    *,
    vault_root: Path | None = None,
    mode: str = "auto",
) -> dict[str, object]:
    resolved_mode = _resolve_mode(vault_root, mode) if vault_root is not None else (mode if mode != "auto" else "factory")
    child_protected_root_files = (
        _child_protected_root_files(vault_root)
        if (vault_root is not None and resolved_mode == "child")
        else set()
    )
    by_id: dict[str, dict[str, object]] = {
        str(r["id"]): r for r in records if isinstance(r.get("id"), str)
    }

    verified_approved_ids: set[str] = set()
    unverified_approved_ids: set[str] = set()
    unchecked_approved_ids: set[str] = set()
    for rid, rec in by_id.items():
        if rec.get("review_status") != "approved":
            continue
        if vault_root is not None:
            ev = _evaluate_record_evidence_entry(
                rec,
                vault_root,
                resolved_mode=resolved_mode,
                child_protected_root_files=child_protected_root_files,
            )
            if ev["approved_effective"]:
                verified_approved_ids.add(rid)
            else:
                unverified_approved_ids.add(rid)
        else:
            unchecked_approved_ids.add(rid)

    raw_sup_graph: dict[str, list[str]] = {}
    for rid, rec in by_id.items():
        sup_list = rec.get("supersedes")
        if isinstance(sup_list, list):
            for old_id in sup_list:
                if isinstance(old_id, str):
                    raw_sup_graph.setdefault(rid, []).append(old_id)
    cyclic_nodes: set[str] = set()
    for cyc in _find_cycles(raw_sup_graph):
        cyclic_nodes.update(cyc)

    verified_supersessions: list[dict[str, object]] = []
    invalid_supersessions: list[dict[str, object]] = []
    superseded_by_map: dict[str, str] = {}
    verified_sup_edges: dict[str, set[str]] = {}

    for rid, rec in sorted(by_id.items()):
        sup_list = rec.get("supersedes")
        if not isinstance(sup_list, list):
            continue
        for old_id in sup_list:
            if not isinstance(old_id, str):
                continue
            old_rec = by_id.get(old_id)
            if rid in cyclic_nodes or old_id in cyclic_nodes:
                invalid_supersessions.append(
                    {"successor": rid, "predecessor": old_id, "reason": "supersession_cycle"}
                )
                continue
            if rid not in verified_approved_ids:
                invalid_supersessions.append(
                    {"successor": rid, "predecessor": old_id, "reason": "successor_not_verified_approved"}
                )
                continue
            if (
                old_rec is None
                or old_rec.get("review_status") != "superseded"
                or old_rec.get("superseded_by") != rid
            ):
                invalid_supersessions.append(
                    {"successor": rid, "predecessor": old_id, "reason": "non_reciprocal_supersession"}
                )
                continue
            superseded_by_map[old_id] = rid
            verified_sup_edges.setdefault(rid, set()).add(old_id)
            verified_supersessions.append(
                {
                    "successor": rid,
                    "predecessor": old_id,
                    "successor_anchors": [a for a in rec.get("anchors", []) if isinstance(a, dict)] if isinstance(rec.get("anchors"), list) else [],
                    "approval_evidence": [a for a in rec.get("approval_evidence", []) if isinstance(a, dict)] if isinstance(rec.get("approval_evidence"), list) else [],
                }
            )

    def _supersedes_transitively(newer: str, older: str) -> bool:
        visited: set[str] = {newer}
        queue: list[str] = [newer]
        while queue:
            cur = queue.pop(0)
            for prev in verified_sup_edges.get(cur, ()):
                if prev == older:
                    return True
                if prev not in visited:
                    visited.add(prev)
                    queue.append(prev)
        return False

    id_filter = set(decision_ids) if decision_ids is not None else None
    decisions: dict[str, dict[str, object]] = {}
    for rid, rec in sorted(by_id.items()):
        if rec.get("relation") is not None:
            continue
        if id_filter is not None and rid not in id_filter:
            continue
        if rid in superseded_by_map:
            eff_status = "superseded"
        elif rid in verified_approved_ids:
            eff_status = "active"
        elif rid in unchecked_approved_ids:
            eff_status = "unchecked"
        elif rid in unverified_approved_ids:
            eff_status = "unverified"
        else:
            eff_status = str(rec.get("review_status", "proposed"))
        decisions[rid] = {
            "id": rid,
            "date": rec.get("date"),
            "review_status": rec.get("review_status", "proposed"),
            "effective_status": eff_status,
            "e3_eligible": rid in verified_approved_ids,
            "superseded_by": superseded_by_map.get(rid),
            "supersedes": [s for s in rec.get("supersedes", []) if isinstance(s, str)] if isinstance(rec.get("supersedes"), list) else [],
            "anchors": [a for a in rec.get("anchors", []) if isinstance(a, dict)] if isinstance(rec.get("anchors"), list) else [],
            "approval_evidence": [a for a in rec.get("approval_evidence", []) if isinstance(a, dict)] if isinstance(rec.get("approval_evidence"), list) else [],
        }

    unresolved_conflicts: list[dict[str, object]] = []
    seen_pairs: set[tuple[str, str]] = set()
    for rec in records:
        if rec.get("relation") != "conflicts_with":
            continue
        src = rec.get("from")
        dst = rec.get("to")
        if not isinstance(src, str) or not isinstance(dst, str):
            continue
        if id_filter is not None and (src not in id_filter and dst not in id_filter):
            continue
        if src not in verified_approved_ids or dst not in verified_approved_ids:
            continue
        if _supersedes_transitively(src, dst) or _supersedes_transitively(dst, src):
            continue
        pair = (min(src, dst), max(src, dst))
        if pair in seen_pairs:
            continue
        seen_pairs.add(pair)
        src_rec = by_id[src]
        dst_rec = by_id[dst]
        unresolved_conflicts.append(
            {
                "link_id": rec.get("id"),
                "records": [
                    {
                        "id": src,
                        "date": src_rec.get("date"),
                        "anchors": [a for a in src_rec.get("anchors", []) if isinstance(a, dict)] if isinstance(src_rec.get("anchors"), list) else [],
                    },
                    {
                        "id": dst,
                        "date": dst_rec.get("date"),
                        "anchors": [a for a in dst_rec.get("anchors", []) if isinstance(a, dict)] if isinstance(dst_rec.get("anchors"), list) else [],
                    },
                ],
                "winner": None,
                "tie_broken_by_date": False,
                "hold_for_owner": True,
                "evidence": [a for a in rec.get("evidence", []) if isinstance(a, dict)] if isinstance(rec.get("evidence"), list) else [],
            }
        )

    has_unresolved = len(unresolved_conflicts) > 0
    return {
        "decisions": decisions,
        "verified_supersessions": verified_supersessions,
        "invalid_supersessions": invalid_supersessions,
        "unresolved_conflicts": unresolved_conflicts,
        "has_unresolved_conflicts": has_unresolved,
        "winner": None,
        "tie_broken_by_date": False,
        "hold_for_owner": has_unresolved,
    }


def _safe_vault_file(vault_root: Path, rel_path: str) -> Path | None:
    if not rel_path or "\x00" in rel_path or "\\" in rel_path or rel_path.startswith("/"):
        return None
    if any(p in ("", ".", "..") for p in rel_path.split("/")):
        return None
    candidate = vault_root / rel_path
    if candidate.is_symlink() or not candidate.is_file():
        return None
    try:
        resolved_root = vault_root.resolve()
        resolved_cand = candidate.resolve()
        resolved_cand.relative_to(resolved_root)
    except (OSError, ValueError):
        return None
    return resolved_cand


def _read_markdown_frontmatter(path: Path) -> dict[str, object]:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return {}
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    end_idx: int | None = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx is None:
        return {}
    fm: dict[str, object] = {}
    current_list_key: str | None = None
    for raw_line in lines[1:end_idx]:
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if raw_line.startswith(("  - ", "- ")) and current_list_key is not None:
            item = stripped[2:].strip().strip("'\"")
            existing = fm.get(current_list_key)
            if isinstance(existing, list):
                existing.append(item)
            continue
        if ":" not in raw_line:
            current_list_key = None
            continue
        key, val_raw = raw_line.split(":", 1)
        key = key.strip()
        val = val_raw.strip()
        if not val:
            fm[key] = []
            current_list_key = key
        elif val.startswith("[") and val.endswith("]"):
            inner = val[1:-1].strip()
            fm[key] = [p.strip().strip("'\"") for p in inner.split(",") if p.strip()] if inner else []
            current_list_key = None
        else:
            fm[key] = val.strip("'\"")
            current_list_key = None
    return fm


def _read_section_text(vault_root: Path, anchor: Anchor) -> str | None:
    status, start_line, end_line = resolve_anchor_span(vault_root, anchor)
    if status != "resolved" or start_line is None:
        return None
    target = _safe_vault_file(vault_root, anchor.path)
    if target is None:
        return None
    try:
        lines = target.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    upper = end_line if end_line is not None else start_line
    return "\n".join(lines[max(0, start_line - 1) : min(len(lines), upper)])


def query_active_facts(
    records: list[dict[str, object]],
    *,
    vault_root: Path | None = None,
    mode: str = "auto",
    scope: str | None = None,
    fact_key: str | None = None,
) -> dict[str, object]:
    resolved_mode = _resolve_mode(vault_root, mode) if vault_root is not None else (mode if mode != "auto" else "factory")
    child_protected_root_files = (
        _child_protected_root_files(vault_root)
        if (vault_root is not None and resolved_mode == "child")
        else set()
    )
    facts_by_id: dict[str, dict[str, object]] = {}
    for rec in records:
        rid = rec.get("id")
        if isinstance(rid, str) and rid.startswith("ws:memory:") and rec.get("kind") == "fact":
            facts_by_id[rid] = rec

    if vault_root is None:
        unverified_facts: list[dict[str, object]] = []
        for rid, rec in sorted(facts_by_id.items()):
            rec_scope = rec.get("scope")
            rec_key = rec.get("fact_key")
            if scope is not None and rec_scope != scope:
                continue
            if fact_key is not None and rec_key != fact_key:
                continue
            unverified_facts.append(
                {
                    "id": rid,
                    "scope": rec_scope,
                    "fact_key": rec_key,
                    "effective": rec.get("effective"),
                    "review_status": rec.get("review_status", "proposed"),
                    "derived_status": "unchecked",
                    "e3_eligible": False,
                    "anchors": [a for a in rec.get("anchors", []) if isinstance(a, dict)] if isinstance(rec.get("anchors"), list) else [],
                    "sources": [],
                }
            )
        return {
            "mtime_used": False,
            "active_facts": [],
            "superseded_facts": [],
            "inactive_facts": [],
            "unverified_facts": unverified_facts,
            "verified_supersessions": [],
            "invalid_supersessions": [],
        }

    eval_by_id: dict[str, dict[str, object]] = {}
    fm_by_id: dict[str, dict[str, object]] = {}
    for rid, rec in sorted(facts_by_id.items()):
        eval_by_id[rid] = _evaluate_record_evidence_entry(
            rec,
            vault_root,
            resolved_mode=resolved_mode,
            child_protected_root_files=child_protected_root_files,
        )
        merged_fm: dict[str, object] = {}
        raw_anchors = rec.get("anchors")
        if isinstance(raw_anchors, list):
            for raw_a in raw_anchors:
                if isinstance(raw_a, dict) and isinstance(raw_a.get("path"), str):
                    p = _safe_vault_file(vault_root, raw_a["path"])
                    if p is not None and raw_a["path"].startswith(".agents/memory/"):
                        merged_fm.update(_read_markdown_frontmatter(p))
        fm_by_id[rid] = merged_fm

    raw_sup_graph: dict[str, list[str]] = {}
    for rid, rec in sorted(facts_by_id.items()):
        sup_list = rec.get("supersedes")
        if isinstance(sup_list, list):
            for old_id in sup_list:
                if isinstance(old_id, str):
                    raw_sup_graph.setdefault(rid, []).append(old_id)
    for rec in records:
        if rec.get("relation") == "supersedes":
            src = rec.get("from")
            dst = rec.get("to")
            if isinstance(src, str) and isinstance(dst, str) and src in facts_by_id:
                raw_sup_graph.setdefault(src, [])
                if dst not in raw_sup_graph[src]:
                    raw_sup_graph[src].append(dst)

    cyclic_nodes: set[str] = set()
    for cyc in _find_cycles(raw_sup_graph):
        cyclic_nodes.update(cyc)

    verified_supersessions: list[dict[str, object]] = []
    invalid_supersessions: list[dict[str, object]] = []
    superseded_by_map: dict[str, str] = {}

    for rid, targets in sorted(raw_sup_graph.items()):
        rec = facts_by_id[rid]
        ev = eval_by_id[rid]
        for old_id in targets:
            if rid in cyclic_nodes or old_id in cyclic_nodes:
                invalid_supersessions.append(
                    {"successor": rid, "predecessor": old_id, "reason": "supersession_cycle"}
                )
                continue
            if not ev["approved_effective"]:
                invalid_supersessions.append(
                    {"successor": rid, "predecessor": old_id, "reason": "successor_not_verified_approved"}
                )
                continue
            old_rec = facts_by_id.get(old_id)
            if (
                old_rec is None
                or old_rec.get("review_status") != "superseded"
                or old_rec.get("superseded_by") != rid
            ):
                invalid_supersessions.append(
                    {"successor": rid, "predecessor": old_id, "reason": "non_reciprocal_supersession"}
                )
                continue
            superseded_by_map[old_id] = rid
            verified_supersessions.append(
                {
                    "successor": rid,
                    "predecessor": old_id,
                    "successor_anchors": [a for a in rec.get("anchors", []) if isinstance(a, dict)] if isinstance(rec.get("anchors"), list) else [],
                    "approval_evidence": [a for a in rec.get("approval_evidence", []) if isinstance(a, dict)] if isinstance(rec.get("approval_evidence"), list) else [],
                }
            )

    active_facts: list[dict[str, object]] = []
    superseded_facts: list[dict[str, object]] = []
    inactive_facts: list[dict[str, object]] = []
    unverified_facts: list[dict[str, object]] = []

    for rid, rec in sorted(facts_by_id.items()):
        fm = fm_by_id[rid]
        eff_scope = rec.get("scope") if rec.get("scope") is not None else fm.get("scope")
        eff_key = rec.get("fact_key") if rec.get("fact_key") is not None else fm.get("fact_key")
        if scope is not None and eff_scope != scope:
            continue
        if fact_key is not None and eff_key != fact_key:
            continue
        ev = eval_by_id[rid]
        raw_src = fm.get("source")
        sources = raw_src if isinstance(raw_src, list) else ([raw_src] if isinstance(raw_src, str) and raw_src else [])
        review_status = str(rec.get("review_status", "proposed"))
        fm_status = str(fm.get("status", "")).strip().lower()
        entry: dict[str, object] = {
            "id": rid,
            "fact_id": fm.get("fact_id"),
            "scope": eff_scope,
            "fact_key": eff_key,
            "effective": rec.get("effective") if rec.get("effective") is not None else fm.get("effective"),
            "review_status": review_status,
            "derived_status": ev["derived_status"],
            "e3_eligible": ev["e3_eligible"],
            "approved_effective": ev["approved_effective"],
            "superseded_by": superseded_by_map.get(rid) or rec.get("superseded_by"),
            "supersedes": [s for s in rec.get("supersedes", []) if isinstance(s, str)] if isinstance(rec.get("supersedes"), list) else [],
            "anchors": [a for a in rec.get("anchors", []) if isinstance(a, dict)] if isinstance(rec.get("anchors"), list) else [],
            "sources": sources,
            "broken_anchors": ev["broken_anchors"],
        }
        if ev["derived_status"] != "verified":
            unverified_facts.append(entry)
        elif rid in superseded_by_map or review_status == "superseded" or fm_status == "superseded":
            if fm_status == "superseded" and rid not in superseded_by_map and review_status != "superseded":
                entry["inactive_reason"] = "frontmatter_superseded"
            superseded_facts.append(entry)
        elif review_status in ("retired", "disputed"):
            entry["inactive_reason"] = review_status
            inactive_facts.append(entry)
        elif fm_status == "retired":
            entry["inactive_reason"] = "frontmatter_retired"
            inactive_facts.append(entry)
        else:
            active_facts.append(entry)

    return {
        "mtime_used": False,
        "active_facts": active_facts,
        "superseded_facts": superseded_facts,
        "inactive_facts": inactive_facts,
        "unverified_facts": unverified_facts,
        "verified_supersessions": verified_supersessions,
        "invalid_supersessions": invalid_supersessions,
    }


def query_blocked_work(
    records: list[dict[str, object]],
    *,
    vault_root: Path | None = None,
    mode: str = "auto",
    work_ids: list[str] | None = None,
) -> dict[str, object]:
    resolved_mode = _resolve_mode(vault_root, mode) if vault_root is not None else (mode if mode != "auto" else "factory")
    child_protected_root_files = (
        _child_protected_root_files(vault_root)
        if (vault_root is not None and resolved_mode == "child")
        else set()
    )
    work_kinds = frozenset({"debt", "task", "project_task", "goal", "handoff"})
    id_filter = set(work_ids) if work_ids is not None else None
    by_id: dict[str, dict[str, object]] = {
        str(r["id"]): r for r in records if isinstance(r.get("id"), str)
    }

    work_entities = [
        (rid, rec)
        for rid, rec in sorted(by_id.items())
        if rid.startswith("ws:project:")
        and rec.get("kind") in work_kinds
        and (id_filter is None or rid in id_filter)
    ]

    if vault_root is None:
        unverified_items = [
            {
                "work_id": rid,
                "kind": rec.get("kind"),
                "blocked": None,
                "derived_status": "unchecked",
                "e3_eligible": False,
                "implementation_authorized": False,
                "requires_explicit_session_consent": True,
                "primary_anchors": [a for a in rec.get("anchors", []) if isinstance(a, dict)] if isinstance(rec.get("anchors"), list) else [],
            }
            for rid, rec in work_entities
        ]
        return {
            "blocked_items": [],
            "ready_items": [],
            "unverified_items": unverified_items,
        }

    adj: dict[str, list[tuple[str, dict[str, object]]]] = {}
    for rec in records:
        rel = rec.get("relation")
        src = rec.get("from")
        dst = rec.get("to")
        if rel in ("references", "requires", "blocked_by", "cites") and isinstance(src, str) and isinstance(dst, str):
            adj.setdefault(src, []).append((dst, rec))

    eval_cache: dict[str, dict[str, object]] = {}

    def _eval(rec: dict[str, object]) -> dict[str, object]:
        rid = str(rec.get("id", ""))
        if rid not in eval_cache:
            eval_cache[rid] = _evaluate_record_evidence_entry(
                rec,
                vault_root,
                resolved_mode=resolved_mode,
                child_protected_root_files=child_protected_root_files,
            )
        return eval_cache[rid]

    readme_approval_anchor: dict[str, object] = {"path": "docs/design/README.md", "heading": "Approval"}
    readme_status, _, _ = resolve_anchor_span(vault_root, Anchor(path="docs/design/README.md", heading="Approval"))

    blocked_items: list[dict[str, object]] = []
    ready_items: list[dict[str, object]] = []
    unverified_items: list[dict[str, object]] = []

    for wid, wrec in work_entities:
        wev = _eval(wrec)
        primary_anchors = [a for a in wrec.get("anchors", []) if isinstance(a, dict)] if isinstance(wrec.get("anchors"), list) else []
        if wev["derived_status"] != "verified":
            unverified_items.append(
                {
                    "work_id": wid,
                    "kind": wrec.get("kind"),
                    "blocked": None,
                    "derived_status": "unverified",
                    "e3_eligible": False,
                    "implementation_authorized": False,
                    "requires_explicit_session_consent": True,
                    "primary_anchors": primary_anchors,
                    "broken_anchors": wev["broken_anchors"],
                }
            )
            continue

        visited: set[str] = {wid}
        queue: list[tuple[str, str, dict[str, object]]] = []
        for nxt, edge in adj.get(wid, []):
            queue.append((nxt, str(edge.get("relation")), edge))

        blockers: list[dict[str, object]] = []
        missing_approval_anchors: list[dict[str, object]] = []

        while queue:
            dep_id, edge_rel, edge = queue.pop(0)
            if dep_id in visited:
                continue
            visited.add(dep_id)
            dep_rec = by_id.get(dep_id)
            if dep_rec is None:
                if edge_rel in ("requires", "blocked_by"):
                    blockers.append(
                        {
                            "blocker_id": dep_id,
                            "blocker_kind": "unknown",
                            "relation": edge_rel,
                            "reason": "unresolved_dependency",
                            "anchors": [],
                        }
                    )
                continue

            dep_ev = _eval(dep_rec)
            dep_kind = str(dep_rec.get("kind", ""))
            dep_anchors = [a for a in dep_rec.get("anchors", []) if isinstance(a, dict)] if isinstance(dep_rec.get("anchors"), list) else []

            if dep_kind == "design":
                design_reasons: list[str] = []
                if dep_rec.get("review_status") != "approved":
                    design_reasons.append("design_record_not_approved")
                if dep_rec.get("design_status") == "draft":
                    design_reasons.append("design_status_draft")
                if not dep_ev["approved_effective"]:
                    design_reasons.append("missing_verified_approval_evidence")
                for raw_a in dep_anchors:
                    apath = raw_a.get("path")
                    if isinstance(apath, str) and apath.startswith("docs/design/") and apath.endswith(".md"):
                        p = _safe_vault_file(vault_root, apath)
                        if p is not None:
                            fm = _read_markdown_frontmatter(p)
                            if str(fm.get("status", "")).lower() == "draft":
                                design_reasons.append("design_doc_frontmatter_draft")
                            uh_text = _read_section_text(vault_root, Anchor(path=apath, heading="Update History"))
                            if uh_text is None or not re.search(
                                r"(?:\|\s*`?approved`?\s*\||`?status\s*:\s*approved`?)",
                                uh_text,
                                re.IGNORECASE,
                            ):
                                design_reasons.append("missing_gate2_update_history_approval")
                                missing_approval_anchors.append(
                                    {
                                        "path": apath,
                                        "heading": "Update History",
                                        "policy_anchor": readme_approval_anchor if readme_status == "resolved" else None,
                                    }
                                )
                if design_reasons:
                    dedup_reasons = list(dict.fromkeys(design_reasons))
                    blockers.append(
                        {
                            "blocker_id": dep_id,
                            "blocker_kind": "design",
                            "relation": edge_rel,
                            "reasons": dedup_reasons,
                            "anchors": dep_anchors,
                            "policy_anchor": readme_approval_anchor if readme_status == "resolved" else None,
                        }
                    )
            elif dep_kind == "decision":
                if dep_rec.get("review_status") != "approved" or not dep_ev["approved_effective"]:
                    blockers.append(
                        {
                            "blocker_id": dep_id,
                            "blocker_kind": "decision",
                            "relation": edge_rel,
                            "reasons": ["unresolved_decision"],
                            "anchors": dep_anchors,
                        }
                    )
            elif dep_kind == "debt":
                if str(dep_rec.get("debt_status", "open")).lower() == "open":
                    blockers.append(
                        {
                            "blocker_id": dep_id,
                            "blocker_kind": "debt",
                            "relation": edge_rel,
                            "reasons": ["open_blocking_debt"],
                            "anchors": dep_anchors,
                        }
                    )
            elif dep_kind == "brief":
                blockers.append(
                    {
                        "blocker_id": dep_id,
                        "blocker_kind": "brief",
                        "relation": edge_rel,
                        "reasons": ["research_brief_does_not_authorize_implementation"],
                        "anchors": dep_anchors,
                    }
                )
            elif edge_rel == "blocked_by":
                if dep_rec.get("review_status") != "approved" and str(dep_rec.get("debt_status", "")).lower() not in ("resolved", "closed"):
                    blockers.append(
                        {
                            "blocker_id": dep_id,
                            "blocker_kind": dep_kind or "unknown",
                            "relation": edge_rel,
                            "reasons": ["open_blocking_dependency"],
                            "anchors": dep_anchors,
                        }
                    )

            for nxt2, edge2 in adj.get(dep_id, []):
                if nxt2 not in visited:
                    queue.append((nxt2, str(edge2.get("relation")), edge2))

        if blockers:
            if not missing_approval_anchors and any(b["blocker_kind"] == "design" for b in blockers):
                missing_approval_anchors.append(
                    {
                        "path": "docs/design/README.md",
                        "heading": "Approval",
                    }
                )
            blocked_items.append(
                {
                    "work_id": wid,
                    "kind": wrec.get("kind"),
                    "blocked": True,
                    "derived_status": "verified",
                    "e3_eligible": True,
                    "implementation_authorized": False,
                    "requires_explicit_session_consent": True,
                    "blockers": blockers,
                    "missing_approval_anchors": missing_approval_anchors,
                    "primary_anchors": primary_anchors,
                }
            )
        else:
            ready_items.append(
                {
                    "work_id": wid,
                    "kind": wrec.get("kind"),
                    "blocked": False,
                    "derived_status": "verified",
                    "e3_eligible": True,
                    "implementation_authorized": False,
                    "requires_explicit_session_consent": True,
                    "primary_anchors": primary_anchors,
                }
            )

    return {
        "blocked_items": blocked_items,
        "ready_items": ready_items,
        "unverified_items": unverified_items,
    }


def _registered_raw_kb_paths(vault_root: Path) -> set[str]:
    sources_md = _safe_vault_file(vault_root, "raw-kb/SOURCES.md")
    if sources_md is None:
        return set()
    try:
        text = sources_md.read_text(encoding="utf-8")
    except OSError:
        return set()
    registered: set[str] = set()
    blocks = re.findall(r"```yaml\s*\n(.*?)```", text, re.DOTALL)
    for blk in blocks:
        local_match = re.search(r"(?m)^\s*local_path\s*:\s*['\"]?([^\s'\"]+)['\"]?\s*$", blk)
        status_match = re.search(r"(?m)^\s*registration_status\s*:\s*['\"]?([^\s'\"]+)['\"]?\s*$", blk)
        if local_match and (status_match is None or status_match.group(1).strip().lower() == "registered"):
            registered.add(local_match.group(1).strip())
    return registered


def query_research_claims(
    records: list[dict[str, object]],
    *,
    vault_root: Path | None = None,
    mode: str = "auto",
    claim_ids: list[str] | None = None,
) -> dict[str, object]:
    resolved_mode = _resolve_mode(vault_root, mode) if vault_root is not None else (mode if mode != "auto" else "factory")
    child_protected_root_files = (
        _child_protected_root_files(vault_root)
        if (vault_root is not None and resolved_mode == "child")
        else set()
    )
    id_filter = set(claim_ids) if claim_ids is not None else None
    by_id: dict[str, dict[str, object]] = {
        str(r["id"]): r for r in records if isinstance(r.get("id"), str)
    }
    registered_paths = _registered_raw_kb_paths(vault_root) if vault_root is not None else set()

    claim_entities = [
        (rid, rec)
        for rid, rec in sorted(by_id.items())
        if rid.startswith("ws:research:")
        and rec.get("kind") == "claim"
        and (id_filter is None or rid in id_filter)
    ]

    all_claims: list[dict[str, object]] = []
    untested_claims: list[dict[str, object]] = []
    disputed_claims: list[dict[str, object]] = []
    supported_claims: list[dict[str, object]] = []
    unregistered_sources: set[str] = set()
    eval_cache: dict[str, dict[str, object]] = {}

    def _eval_research(rec: dict[str, object]) -> dict[str, object]:
        assert vault_root is not None
        rid = str(rec.get("id", ""))
        if rid not in eval_cache:
            eval_cache[rid] = _evaluate_record_evidence_entry(
                rec,
                vault_root,
                resolved_mode=resolved_mode,
                child_protected_root_files=child_protected_root_files,
            )
        return eval_cache[rid]

    for cid, crec in claim_entities:
        supporting: list[dict[str, object]] = []
        disputing: list[dict[str, object]] = []
        cited: list[dict[str, object]] = []
        raw_kb_refs: set[str] = set()
        broken_edge_anchors: list[dict[str, object]] = []

        claim_anchors = [a for a in crec.get("anchors", []) if isinstance(a, dict)] if isinstance(crec.get("anchors"), list) else []
        for a in claim_anchors:
            apath = a.get("path")
            if isinstance(apath, str) and apath.startswith(("raw-kb/user-provided/", "raw-kb/agent-acquired/")):
                raw_kb_refs.add(apath)

        for rec in records:
            rel = rec.get("relation")
            if rel not in ("supports", "disputes", "cites", "references"):
                continue
            src = rec.get("from")
            dst = rec.get("to")
            if src != cid and dst != cid:
                continue
            peer_id = dst if src == cid else src
            peer_rec = by_id.get(str(peer_id)) if isinstance(peer_id, str) else None
            link_ev = [a for a in rec.get("evidence", []) if isinstance(a, dict)] if isinstance(rec.get("evidence"), list) else []
            peer_anchors = (
                [a for a in peer_rec.get("anchors", []) if isinstance(a, dict)]
                if (peer_rec is not None and isinstance(peer_rec.get("anchors"), list))
                else []
            )
            for a in link_ev + peer_anchors:
                apath = a.get("path")
                if isinstance(apath, str) and apath.startswith(("raw-kb/user-provided/", "raw-kb/agent-acquired/")):
                    raw_kb_refs.add(apath)
            if vault_root is not None:
                link_eval = _eval_research(rec)
                peer_eval = _eval_research(peer_rec) if peer_rec is not None else None
                edge_broken: list[dict[str, object]] = list(link_eval["broken_anchors"])  # type: ignore[arg-type]
                if peer_eval is not None:
                    edge_broken.extend(peer_eval["broken_anchors"])  # type: ignore[arg-type]
                edge_verified = (
                    link_eval["derived_status"] == "verified"
                    and (peer_eval is None or peer_eval["derived_status"] == "verified")
                )
                edge_status = "verified" if edge_verified else "unverified"
                edge_e3 = edge_verified
                broken_edge_anchors.extend(edge_broken)
            else:
                edge_status = "unchecked"
                edge_e3 = False
                edge_broken = []
            edge_info: dict[str, object] = {
                "link_id": rec.get("id"),
                "relation": rel,
                "peer_id": peer_id,
                "derived_status": edge_status,
                "e3_eligible": edge_e3,
                "evidence": link_ev,
                "peer_anchors": peer_anchors,
                "broken_anchors": edge_broken,
            }
            if rel == "supports":
                supporting.append(edge_info)
            elif rel == "disputes":
                disputing.append(edge_info)
            else:
                cited.append(edge_info)

        claim_unregistered: list[str] = []
        if vault_root is not None:
            cev = _eval_research(crec)
            derived_status = str(cev["derived_status"])
            e3_eligible = bool(cev["e3_eligible"])
            broken_anchors: list[dict[str, object]] = list(cev["broken_anchors"])  # type: ignore[arg-type]
            broken_anchors.extend(broken_edge_anchors)
            for rp in sorted(raw_kb_refs):
                if rp not in registered_paths:
                    unregistered_sources.add(rp)
                    claim_unregistered.append(rp)
        else:
            derived_status = "unchecked"
            e3_eligible = False
            broken_anchors = []

        verified_supports = [e for e in supporting if e["derived_status"] == "verified"]
        entry: dict[str, object] = {
            "id": cid,
            "review_status": crec.get("review_status", "proposed"),
            "derived_status": derived_status,
            "e3_eligible": e3_eligible and len(broken_edge_anchors) == 0,
            "applicability_limits": crec.get("applicability_limits") or crec.get("relevance_bounds"),
            "anchors": claim_anchors,
            "supporting_evidence": supporting,
            "disputing_evidence": disputing,
            "cited_sources": cited,
            "unregistered_sources": claim_unregistered,
            "broken_edge_anchors": broken_edge_anchors,
            "broken_anchors": broken_anchors,
        }
        all_claims.append(entry)
        if crec.get("review_status") == "disputed" or disputing:
            disputed_claims.append(entry)
        elif not verified_supports:
            untested_claims.append(entry)
        elif derived_status == "verified":
            supported_claims.append(entry)
        else:
            untested_claims.append(entry)

    return {
        "raw_kb_mutated": False,
        "claims": all_claims,
        "untested_claims": untested_claims,
        "disputed_claims": disputed_claims,
        "supported_claims": supported_claims,
        "unregistered_sources": sorted(unregistered_sources),
    }


def _extract_ast_string_sequence(path: Path, target_name: str) -> set[str] | None:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except (OSError, SyntaxError):
        return None
    for node in tree.body:
        value_node: ast.AST | None = None
        if isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name) and tgt.id == target_name:
                    value_node = node.value
                    break
        elif isinstance(node, ast.AnnAssign):
            if isinstance(node.target, ast.Name) and node.target.id == target_name:
                value_node = node.value
        if value_node is None:
            continue
        if isinstance(value_node, ast.Call) and len(value_node.args) == 1:
            value_node = value_node.args[0]
        if isinstance(value_node, (ast.Tuple, ast.List, ast.Set)):
            items: set[str] = set()
            for elt in value_node.elts:
                if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                    items.add(elt.value)
            return items
    return None


def _gitignore_covers_path(lines: list[str], target_variants: frozenset[str]) -> bool:
    matched = False
    for raw in lines:
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        negated = stripped.startswith("!")
        pattern = stripped[1:].strip() if negated else stripped
        norm = pattern.lstrip("/").rstrip("/").casefold()
        if norm in target_variants:
            matched = not negated
    return matched


def audit_owner_isolation(
    vault_root: Path,
    records: list[dict[str, object]] | None = None,
    *,
    export_paths: list[str] | None = None,
    release_manifest_path: str | None = None,
    updater_scripts: list[str] | None = None,
    private_tokens: list[str] | None = None,
) -> dict[str, object]:
    gi_path = vault_root / ".gitignore"
    gi_lines = gi_path.read_text(encoding="utf-8").splitlines() if (gi_path.is_file() and not gi_path.is_symlink()) else []
    persona_ignored = _gitignore_covers_path(gi_lines, frozenset({"persona-pemilik.md"}))
    private_dir_ignored = _gitignore_covers_path(gi_lines, frozenset({".agents/ontology/private"}))
    git_check_status = "skipped_no_git"
    git_check_ok = True
    if (vault_root / ".git").exists():
        proc = subprocess.run(
            ["git", "check-ignore", "-v", "--", "PERSONA-PEMILIK.md", ".agents/ontology/private/owner.yaml"],
            cwd=vault_root,
            capture_output=True,
            text=True,
            check=False,
        )
        git_check_ok = proc.returncode == 0
        git_check_status = "passed" if git_check_ok else "failed"
    layer1 = {
        "passed": persona_ignored and private_dir_ignored and git_check_ok,
        "persona_ignored": persona_ignored,
        "private_dir_ignored": private_dir_ignored,
        "git_check": git_check_status,
    }

    default_updaters = [
        ".agents/skills/update-carik/scripts/update_carik.py",
        "work/build/carik-source/.agents/skills/update-carik/scripts/update_carik.py",
    ]
    scripts_to_check = (
        list(updater_scripts)
        if updater_scripts is not None
        else [rel for rel in default_updaters if (vault_root / rel).is_file()]
    )
    updater_results: dict[str, bool] = {}
    for rel in scripts_to_check:
        p = _safe_vault_file(vault_root, rel)
        if p is None:
            updater_results[rel] = False
            continue
        vals = _extract_ast_string_sequence(p, "DEFAULT_PROTECTED_USER_PATHS")
        if vals is None:
            updater_results[rel] = False
        else:
            folded_vals = {v.rstrip("/").casefold() for v in vals}
            updater_results[rel] = (
                "persona-pemilik.md" in folded_vals and ".agents/ontology/private" in folded_vals
            )
    release_meta_ok: bool | None = None
    rel_meta_path = _safe_vault_file(vault_root, ".agents/carik-release.json")
    if rel_meta_path is not None:
        try:
            rel_data = json.loads(rel_meta_path.read_text(encoding="utf-8"))
            prot = rel_data.get("protected_user_paths")
            if isinstance(prot, list):
                folded_prot = {str(v).rstrip("/").casefold() for v in prot}
                release_meta_ok = (
                    "persona-pemilik.md" in folded_prot and ".agents/ontology/private" in folded_prot
                )
            else:
                release_meta_ok = False
        except (OSError, ValueError):
            release_meta_ok = False
    layer2_has_source = bool(updater_results) or (release_meta_ok is not None)
    layer2_passed = (
        layer2_has_source
        and all(updater_results.values())
        and (release_meta_ok is not False)
    )
    layer2 = {
        "passed": layer2_passed,
        "updater_scripts": updater_results,
        "release_metadata_protected": release_meta_ok,
    }

    manifest_leaks: list[str] = []
    m_rel = release_manifest_path if release_manifest_path is not None else "work/build/carik-manifest.json"
    m_path = _safe_vault_file(vault_root, m_rel)
    if m_path is not None:
        try:
            m_data = json.loads(m_path.read_text(encoding="utf-8"))
            for key in ("files", "dirs", "empty_dirs", "skill_overrides"):
                section = m_data.get(key)
                if isinstance(section, list):
                    for item in section:
                        candidates = (
                            [item]
                            if isinstance(item, str)
                            else ([item.get("src"), item.get("dst")] if isinstance(item, dict) else [])
                        )
                        for cand in candidates:
                            if not isinstance(cand, str):
                                continue
                            cf = cand.casefold().rstrip("/")
                            if cf == "persona-pemilik.md" or cf == ".agents/ontology/private" or cf.startswith(".agents/ontology/private/"):
                                manifest_leaks.append(cand)
                elif isinstance(section, dict):
                    for sk, sv in section.items():
                        for cand in (sk, sv):
                            if not isinstance(cand, str):
                                continue
                            cf = cand.casefold().rstrip("/")
                            if cf == "persona-pemilik.md" or cf == ".agents/ontology/private" or cf.startswith(".agents/ontology/private/"):
                                manifest_leaks.append(cand)
        except (OSError, ValueError):
            manifest_leaks.append(f"unreadable:{m_rel}")

    loaded_default = load_ontology_records(vault_root)
    scan_records = records if records is not None else loaded_default
    containment_violations: list[dict[str, object]] = []
    for rec in scan_records:
        rid = str(rec.get("id", ""))
        scope = rid.split(":", 1)[0] if ":" in rid else ""
        if scope not in ("sys", "ws"):
            continue
        for raw_a in _iter_record_primary_anchors(rec):
            anchor = _anchor_from_dict(raw_a)
            if anchor is None:
                continue
            err = check_anchor_containment(scope, anchor.path, mode="factory")
            if err is not None:
                containment_violations.append({"record_id": rid, "path": anchor.path, "error": err})
    layer3 = {
        "passed": len(manifest_leaks) == 0 and len(containment_violations) == 0,
        "manifest_leaks": manifest_leaks,
        "containment_violations": containment_violations,
    }

    default_private_count = sum(1 for r in loaded_default if str(r.get("id", "")).startswith("owner:"))
    scan_targets = [".agents/Context.md", ".agents/Memory.md"]
    if export_paths:
        for ep in export_paths:
            if ep not in scan_targets:
                scan_targets.append(ep)
    tokens_to_check = [t for t in (private_tokens or []) if isinstance(t, str) and t]
    leak_hits: list[dict[str, object]] = []
    for rel in scan_targets:
        p = _safe_vault_file(vault_root, rel)
        if p is None:
            continue
        try:
            content = p.read_text(encoding="utf-8")
        except OSError:
            continue
        if "owner:owner:" in content:
            leak_hits.append({"path": rel, "leak_detected": True, "reason": "owner_record_id_leaked"})
        elif any(tok in content for tok in tokens_to_check):
            leak_hits.append({"path": rel, "leak_detected": True, "reason": "private_token_leaked"})
    layer4 = {
        "passed": default_private_count == 0 and len(leak_hits) == 0,
        "default_retrieval_private_count": default_private_count,
        "leak_hits": leak_hits,
    }

    return {
        "all_layers_pass": bool(
            layer1["passed"] and layer2["passed"] and layer3["passed"] and layer4["passed"]
        ),
        "layer1_gitignore": layer1,
        "layer2_updater_protection": layer2,
        "layer3_release_and_containment": layer3,
        "layer4_default_retrieval_and_leak_scan": layer4,
    }


def evaluate_owner_preference_gate(
    records: list[dict[str, object]],
    preference_id: str,
    *,
    vault_root: Path | None = None,
    shareable_context: bool = False,
) -> dict[str, object]:
    target = next((r for r in records if r.get("id") == preference_id), None)
    linked_from: list[str] = []
    for rec in records:
        if rec.get("relation") in ("sets_preference_for", "cites"):
            if rec.get("to") == preference_id and isinstance(rec.get("from"), str):
                linked_from.append(str(rec["from"]))
            elif rec.get("from") == preference_id and isinstance(rec.get("to"), str):
                linked_from.append(str(rec["to"]))

    if target is None:
        return {
            "preference_id": None if shareable_context else preference_id,
            "found": False,
            "authorized": "no",
            "authority_granted": False,
            "claimed_authority_rejected": False,
            "requires_explicit_session_consent": True,
            "export_allowed": False,
            "private_content_redacted": bool(shareable_context),
            "preference_text": None,
            "anchors": [],
            "linked_from": sorted(set(linked_from)),
            "derived_status": "missing",
            "e3_eligible": False,
        }

    claimed_authority = False
    if str(target.get("authorized", "")).lower() == "yes" or target.get("authority_granted") is True:
        claimed_authority = True
    for k, v in target.items():
        if (k.startswith("grant_") or k.startswith("allow_") or k.startswith("auto_approve")) and (
            v is True or str(v).lower() == "yes"
        ):
            claimed_authority = True

    if vault_root is not None:
        resolved_mode = _resolve_mode(vault_root, "auto")
        ev = _evaluate_record_evidence_entry(
            target,
            vault_root,
            resolved_mode=resolved_mode,
            child_protected_root_files=set(),
        )
        derived_status = str(ev["derived_status"])
        e3_eligible = bool(ev["e3_eligible"])
    else:
        derived_status = "unchecked"
        e3_eligible = False

    raw_anchors = [a for a in target.get("anchors", []) if isinstance(a, dict)] if isinstance(target.get("anchors"), list) else []
    raw_text = target.get("preference_text") or target.get("definition") or target.get("name")

    return {
        "preference_id": None if shareable_context else preference_id,
        "found": True,
        "authorized": "no",
        "authority_granted": False,
        "claimed_authority_rejected": claimed_authority,
        "requires_explicit_session_consent": True,
        "export_allowed": False,
        "private_content_redacted": bool(shareable_context),
        "preference_text": None if shareable_context else raw_text,
        "anchors": [] if shareable_context else raw_anchors,
        "linked_from": sorted(set(linked_from)),
        "derived_status": derived_status,
        "e3_eligible": e3_eligible,
    }


def query_domain_relations(
    records: list[dict[str, object]],
    *,
    vault_root: Path | None = None,
    mode: str = "auto",
    entity_id: str | None = None,
    relation: str | None = None,
    kind: str | None = None,
) -> dict[str, object]:
    resolved_mode = _resolve_mode(vault_root, mode) if vault_root is not None else (mode if mode != "auto" else "factory")
    child_protected_root_files = (
        _child_protected_root_files(vault_root)
        if (vault_root is not None and resolved_mode == "child")
        else set()
    )
    domain_records = [r for r in records if isinstance(r.get("id"), str) and str(r["id"]).startswith("ws:domain:")]
    entity_recs = [r for r in domain_records if r.get("relation") is None]
    link_recs = [r for r in domain_records if isinstance(r.get("relation"), str)]

    edge_graph: dict[str, list[str]] = {}
    for lk in link_recs:
        src = lk.get("from")
        dst = lk.get("to")
        if isinstance(src, str) and isinstance(dst, str):
            edge_graph.setdefault(src, []).append(dst)
    cycles_detected = _find_cycles(edge_graph)

    reachable: set[str] | None = None
    if entity_id is not None:
        reachable = {entity_id}
        queue: list[str] = [entity_id]
        while queue:
            cur = queue.pop(0)
            for lk in link_recs:
                if relation is not None and lk.get("relation") != relation:
                    continue
                src = lk.get("from")
                dst = lk.get("to")
                if src == cur and isinstance(dst, str) and dst not in reachable:
                    reachable.add(dst)
                    queue.append(dst)
                elif dst == cur and isinstance(src, str) and src not in reachable:
                    reachable.add(src)
                    queue.append(src)

    domain_entities: list[dict[str, object]] = []
    matched_relations: list[dict[str, object]] = []
    unverified_records: list[dict[str, object]] = []

    for ent in sorted(entity_recs, key=lambda r: str(r.get("id", ""))):
        eid = str(ent["id"])
        if kind is not None and ent.get("kind") != kind:
            continue
        if reachable is not None and eid not in reachable:
            continue
        anchors = [a for a in ent.get("anchors", []) if isinstance(a, dict)] if isinstance(ent.get("anchors"), list) else []
        if vault_root is None:
            entry = {
                "id": eid,
                "kind": ent.get("kind"),
                "name": ent.get("name"),
                "derived_status": "unchecked",
                "e3_eligible": False,
                "anchors": anchors,
                "broken_anchors": [],
            }
            unverified_records.append(entry)
        else:
            ev = _evaluate_record_evidence_entry(
                ent,
                vault_root,
                resolved_mode=resolved_mode,
                child_protected_root_files=child_protected_root_files,
            )
            entry = {
                "id": eid,
                "kind": ent.get("kind"),
                "name": ent.get("name"),
                "derived_status": ev["derived_status"],
                "e3_eligible": ev["e3_eligible"],
                "anchors": anchors,
                "broken_anchors": ev["broken_anchors"],
            }
            if ev["derived_status"] != "verified":
                unverified_records.append(entry)
        domain_entities.append(entry)

    for lk in sorted(link_recs, key=lambda r: str(r.get("id", ""))):
        lid = str(lk["id"])
        src = str(lk.get("from", ""))
        dst = str(lk.get("to", ""))
        if relation is not None and lk.get("relation") != relation:
            continue
        if reachable is not None and src not in reachable and dst not in reachable:
            continue
        evidence = [a for a in lk.get("evidence", []) if isinstance(a, dict)] if isinstance(lk.get("evidence"), list) else []
        if vault_root is None:
            rel_entry = {
                "id": lid,
                "from": src,
                "relation": lk.get("relation"),
                "to": dst,
                "derived_status": "unchecked",
                "e3_eligible": False,
                "evidence": evidence,
                "broken_anchors": [],
            }
            unverified_records.append(rel_entry)
        else:
            ev = _evaluate_record_evidence_entry(
                lk,
                vault_root,
                resolved_mode=resolved_mode,
                child_protected_root_files=child_protected_root_files,
            )
            rel_entry = {
                "id": lid,
                "from": src,
                "relation": lk.get("relation"),
                "to": dst,
                "derived_status": ev["derived_status"],
                "e3_eligible": ev["e3_eligible"],
                "evidence": evidence,
                "broken_anchors": ev["broken_anchors"],
            }
            if ev["derived_status"] != "verified":
                unverified_records.append(rel_entry)
            else:
                matched_relations.append(rel_entry)

    return {
        "system_ontology_untouched": True,
        "records_deleted": 0,
        "domain_entities": domain_entities,
        "matched_relations": matched_relations,
        "unverified_records": unverified_records,
        "cycles_detected": cycles_detected,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Optional fail-open Carik ontology structural checker.")
    parser.add_argument("--vault", default=".", help="Vault root directory (default: current directory)")
    parser.add_argument("--ontology-dir", default=None, help="Override ontology directory path")
    parser.add_argument("--mode", choices=("auto", "factory", "child"), default="auto")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON summary")
    args = parser.parse_args(argv)

    vault_root = Path(args.vault).resolve()
    ontology_dir = Path(args.ontology_dir).resolve() if args.ontology_dir else None
    resolved_mode = _resolve_mode(vault_root, args.mode)
    base_dir = ontology_dir if ontology_dir is not None else vault_root / ".agents" / "ontology"
    files_checked = len(_iter_ontology_files(base_dir)) if base_dir.is_dir() else 0
    findings = check_ontology(vault_root, ontology_dir=ontology_dir, mode=resolved_mode)
    class_c = [f for f in findings if f.severity == "C"]
    class_b = [f for f in findings if f.severity == "B"]

    if args.as_json:
        payload = {
            "mode": resolved_mode,
            "files_checked": files_checked,
            "class_c_count": len(class_c),
            "class_b_count": len(class_b),
            "findings": [asdict(f) for f in findings],
        }
        print(json.dumps(payload, indent=2))
    else:
        for f in findings:
            rec = f" [{f.record_id}]" if f.record_id else ""
            loc = f" {f.file}" if f.file else ""
            print(f"{f.severity} {f.code}{loc}{rec}: {f.message}")
        print(
            f"ontology_check ({resolved_mode}): files={files_checked} class_c={len(class_c)} class_b={len(class_b)}"
        )
    return 1 if class_c else 0


if __name__ == "__main__":
    raise SystemExit(main())
