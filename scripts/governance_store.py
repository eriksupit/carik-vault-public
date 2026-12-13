#!/usr/bin/env python3
"""Validate and maintain the vault-local governance continuity store."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from datetime import date, datetime, time as clock_time
from pathlib import Path


LIMIT_BYTES = 64 * 1024
LIMIT_ENTRIES = 100
KEEP_ENTRIES = 30
COMPACT_ABOVE = 50
COMPACT_KEEP = 20
PRUNE_ABOVE = 200
ARCHIVE_LOCATIONS = {"handoff": "handoff/archived", "design": "docs/design/archived", "plans": "docs/plans/archived"}
FACT_FIELDS = {"title", "date", "updated", "type", "status", "tags", "fact_id", "scope", "stage", "fact_key", "effective", "source"}
ANCHOR_FIELDS = {"title", "date", "updated", "type", "status"}
ARCHIVE_ROW = re.compile(r"^- \[\[([^]|]+)\|[^]]+\]\] — (\d+) entries; SHA-256 `([0-9a-f]{64})`$")
HANDOFF_PROMPT_RE = re.compile(r"^INITIAL-PROMPT-([A-Za-z0-9][A-Za-z0-9._-]*)\.txt$")
HANDOFF_FILE_RE = re.compile(r"^HANDOFF-([A-Za-z0-9][A-Za-z0-9._-]*)\.md$")
HANDOFF_NEW_SUFFIX_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})--(.+)$")
HANDOFF_LEGACY_SUFFIX_RE = re.compile(r"^(.+)-(\d{4}-\d{2}-\d{2})-(\d{6})$")
INCIDENT_FILENAME_RE = re.compile(r"^(INC-\d{4})-([a-z0-9]+(?:-[a-z0-9]+)*)\.md$")
INCIDENT_CANDIDATE_RE = re.compile(r"^INC-\d{4}-[\w-]+\.md$")
INCIDENT_STATUSES = frozenset({"active", "closed", "archived"})
INCIDENT_TRIGGER_CLASSES = frozenset({"rule_only", "pre_tool_command", "pre_tool_path", "stop_token", "bash_command", "file_path"})
DEBT_HEADING_RE = re.compile(r"^## (DEBT-(\d{4}))$")
DEBT_FIELDS = ("status", "origin", "summary", "unblock_condition", "source_evidence", "resolved_by")
DEBT_STATUSES = frozenset({"open", "unblocked", "resolved", "dropped"})
DEBT_ORIGINS = frozenset({"owner-deferred", "agent-finding", "redteam-low"})
DEBT_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class StoreError(ValueError):
    def __init__(self, code: str, path: Path | str, detail: str):
        self.code, self.path, self.detail = code, str(path), detail
        super().__init__(f"{code} {self.path} {detail}")


@dataclass(frozen=True)
class Fact:
    path: Path
    title: str
    fact_id: str
    status: str
    scope: str
    stage: str
    fact_key: str
    effective: str
    supersedes: tuple[str, ...]
    superseded_by: str
    sources: tuple[str, ...]


def parse_frontmatter(path: Path) -> tuple[dict[str, object], str]:
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    if not lines or lines[0] != "---":
        raise StoreError("INVALID_FRONTMATTER", path, "missing opening delimiter")
    try:
        close = lines.index("---", 1)
    except ValueError as error:
        raise StoreError("INVALID_FRONTMATTER", path, "missing closing delimiter") from error
    data: dict[str, object] = {}
    active: str | None = None
    for number, line in enumerate(lines[1:close], 2):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line.startswith("  - "):
            if active not in {"tags", "source"}:
                raise StoreError("INVALID_FRONTMATTER", path, f"unsupported list at line {number}")
            assert isinstance(data[active], list)
            data[active].append(line[4:].strip().strip("\"'"))
            continue
        if line.startswith((" ", "\t")) or ":" not in line:
            raise StoreError("INVALID_FRONTMATTER", path, f"malformed line {number}")
        key, raw = line.split(":", 1)
        if key in data:
            raise StoreError("DUPLICATE_FIELD", path, key)
        active = key
        value = raw.strip().strip("\"'")
        if value.startswith("[") and value.endswith("]"):
            data[key] = tuple(v.strip().strip("\"'") for v in value[1:-1].split(",") if v.strip())
        elif not value and key in {"tags", "source"}:
            data[key] = []
        else:
            data[key] = value
    return data, "\n".join(lines[close + 1 :]).strip()


def load_facts(root: Path) -> list[Fact]:
    facts: list[Fact] = []
    for path in sorted((root / ".agents/memory").glob("*.md")):
        if path.name.startswith("."):
            continue
        data, _ = parse_frontmatter(path)
        missing = sorted(field for field in FACT_FIELDS if not data.get(field))
        if missing:
            raise StoreError("MISSING_FACT_FIELD", path, ",".join(missing))
        status = str(data["status"])
        if status not in {"active", "superseded"}:
            raise StoreError("INVALID_STATUS", path, status)
        sources = data["source"] if isinstance(data["source"], list) else [data["source"]]
        supersedes = data.get("supersedes", ())
        if isinstance(supersedes, str):
            supersedes = (supersedes,) if supersedes else ()
        facts.append(Fact(path, str(data["title"]), str(data["fact_id"]), status, str(data["scope"]), str(data["stage"]), str(data["fact_key"]), str(data["effective"]), tuple(supersedes), str(data.get("superseded_by", "")), tuple(str(v) for v in sources)))
    return facts


def validate_facts(facts: list[Fact], root: Path) -> None:
    by_id: dict[str, Fact] = {}
    slots: dict[tuple[str, str], Fact] = {}
    for fact in facts:
        if fact.fact_id in by_id:
            raise StoreError("DUPLICATE_FACT_ID", fact.path, fact.fact_id)
        by_id[fact.fact_id] = fact
        if fact.status == "active":
            slot = (fact.scope, fact.fact_key)
            if slot in slots:
                raise StoreError("ACTIVE_SLOT_CONFLICT", fact.path, f"{slot[0]}/{slot[1]}")
            slots[slot] = fact
        for source in fact.sources:
            if "://" in source or source.startswith("source_id:"):
                continue
            if (root / source).exists():
                continue
            if source.startswith(("docs/design/", "docs/plans/")):
                prefix, _, name = source.rpartition("/")
                if (root / prefix / "archived" / name).exists():
                    continue
            raise StoreError("MISSING_SOURCE", fact.path, source)
    for fact in facts:
        if fact.superseded_by:
            successor = by_id.get(fact.superseded_by)
            if successor is None:
                raise StoreError("DANGLING_SUCCESSOR", fact.path, fact.superseded_by)
            if fact.fact_id not in successor.supersedes:
                raise StoreError("NONRECIPROCAL_SUCCESSION", fact.path, fact.superseded_by)
        for previous in fact.supersedes:
            old = by_id.get(previous)
            if old is None:
                raise StoreError("DANGLING_PREDECESSOR", fact.path, previous)
            if old.superseded_by != fact.fact_id:
                raise StoreError("NONRECIPROCAL_SUCCESSION", fact.path, previous)
    for start in by_id:
        seen: set[str] = set()
        cursor = start
        while cursor and cursor in by_id:
            if cursor in seen:
                raise StoreError("SUPERSESSION_CYCLE", by_id[start].path, cursor)
            seen.add(cursor)
            cursor = by_id[cursor].superseded_by


def memory_text(root: Path, facts: list[Fact]) -> str:
    current, _ = parse_frontmatter(root / ".agents/Memory.md")
    tags = current.get("tags", ["continuity", "memory"])
    tag_lines = "\n".join(f"  - {tag}" for tag in tags)
    rows = [f"- [[memory/{f.path.stem}|{f.title}]] — {f.scope} / {f.fact_key} (`{f.fact_id}`)" for f in sorted(facts, key=lambda item: (item.scope, item.fact_key, item.fact_id)) if f.status == "active"]

    def render(updated: str) -> str:
        rendered = f"""---
title: {current.get('title', 'Agent Memory')}
date: {current.get('date', date.today().isoformat())}
updated: {updated}
type: memory
status: active
tags:
{tag_lines}
---

# Memory

Active durable facts are indexed here. Read linked fact bodies only when relevant; superseded history remains under `memory/`.

## Active facts
"""
        return rendered + (("\n" + "\n".join(rows) + "\n") if rows else "")

    # `updated` means the last substantive content change (WORKFLOW.md), not the last time
    # this command ran. Keep the stored date whenever the rendered index is otherwise
    # identical, so verify_memory_index() compares against a fixed point instead of a value
    # that moves every midnight.
    existing = (root / ".agents/Memory.md").read_text(encoding="utf-8")
    previous = str(current.get("updated", "")).strip() or date.today().isoformat()
    unchanged = render(previous)
    return unchanged if unchanged == existing else render(date.today().isoformat())


def atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_name, path)
    except BaseException:
        Path(temp_name).unlink(missing_ok=True)
        raise


def verify_memory_index(root: Path, facts: list[Fact]) -> None:
    expected = memory_text(root, facts)
    if (root / ".agents/Memory.md").read_text(encoding="utf-8") != expected:
        raise StoreError("STALE_MEMORY_INDEX", ".agents/Memory.md", "run refresh-memory")


def split_anchor(text: str) -> tuple[str, list[str], str]:
    positions = [m.start() for m in re.finditer(r"(?m)^## ", text)]
    archive_start = next((p for p in positions if text[p:].startswith("## Arsip")), len(text))
    entries_at = [p for p in positions if p < archive_start]
    preamble_end = entries_at[0] if entries_at else archive_start
    entries: list[str] = []
    for index, start in enumerate(entries_at):
        end = entries_at[index + 1] if index + 1 < len(entries_at) else archive_start
        entries.append(text[start:end].rstrip() + "\n")
    return text[:preamble_end].rstrip() + "\n", entries, text[archive_start:].strip()


def check_archives(root: Path, anchor: Path) -> None:
    _, _, block = split_anchor(anchor.read_text(encoding="utf-8"))
    for line in block.splitlines():
        match = ARCHIVE_ROW.match(line)
        if not match:
            continue
        path = root / ".agents" / match.group(1)
        if not path.is_file():
            raise StoreError("BROKEN_ARCHIVE_LINK", anchor, str(path))
        if hashlib.sha256(path.read_bytes()).hexdigest() != match.group(3):
            raise StoreError("ARCHIVE_CHECKSUM_MISMATCH", path, match.group(3))


def rotate_one(root: Path, name: str, timestamp: str) -> bool:
    path = root / ".agents" / f"{name}.md"
    original = path.read_text(encoding="utf-8")
    preamble, entries, archive_block = split_anchor(original)
    if len(original.encode()) <= LIMIT_BYTES and len(entries) <= LIMIT_ENTRIES:
        return False
    if len(entries) <= KEEP_ENTRIES:
        raise StoreError("OVERSIZED_ACTIVE_WINDOW", path, f"{len(entries)} entries")
    moved, retained = entries[:-KEEP_ENTRIES], entries[-KEEP_ENTRIES:]
    kind = name.lower()
    archive = root / ".agents/archive" / kind / f"{name}.{timestamp}.md"
    if archive.exists():
        raise StoreError("ARCHIVE_COLLISION", archive, "already exists")
    archive_text = f"""---
title: {name} Archive {timestamp}
date: {date.today().isoformat()}
updated: {date.today().isoformat()}
type: {kind}-archive
status: active
tags:
  - continuity
  - archive
---

# {name} Archive

Archive from `.agents/{name}.md`; the parent retains the newest entries.

{chr(10).join(moved).rstrip()}
"""
    digest = hashlib.sha256(archive_text.encode()).hexdigest()
    relative = archive.relative_to(root / ".agents")
    row = f"- [[{relative}|{name} {timestamp}]] — {len(moved)} entries; SHA-256 `{digest}`"
    rows = [line for line in archive_block.splitlines() if line.startswith("- [[")]
    new_block = "## Arsip\n\n" + "\n".join(rows + [row])
    parent_text = preamble + "\n" + "\n".join(retained).rstrip() + "\n\n" + new_block + "\n"
    if len(parent_text.encode()) > LIMIT_BYTES:
        raise StoreError("OVERSIZED_ACTIVE_WINDOW", path, "newest 30 entries exceed 64 KiB")
    archive.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(archive, archive_text)
    try:
        if hashlib.sha256(archive.read_bytes()).hexdigest() != digest:
            raise StoreError("ARCHIVE_CHECKSUM_MISMATCH", archive, digest)
        atomic_write(path, parent_text)
    except BaseException:
        archive.unlink(missing_ok=True)
        raise
    return True


def resolve_active_handoff(root: Path) -> tuple[Path, Path]:
    resolver = root / ".agents/skills/bootstrap/scripts/resolve_handoff.py"
    if not resolver.is_file():
        raise StoreError("MISSING_RESOLVER", resolver, "bootstrap resolver not found")
    result = subprocess.run([sys.executable, str(resolver), "--root", str(root)], capture_output=True, text=True, timeout=10)
    if result.returncode != 0:
        raise StoreError("HANDOFF_RESOLVE_FAILED", root / "handoff", (result.stderr or result.stdout).strip())
    data = json.loads(result.stdout)
    return Path(data["initial_prompt"]), Path(data["handoff"])


def _move_to_archive(root: Path, src: Path, dest: Path) -> None:
    tracked = subprocess.run(
        ["git", "ls-files", "--error-unmatch", str(src.relative_to(root))],
        cwd=root, capture_output=True, text=True,
    ).returncode == 0
    dest.parent.mkdir(parents=True, exist_ok=True)
    if tracked:
        subprocess.run(["git", "mv", str(src.relative_to(root)), str(dest.relative_to(root))], cwd=root, check=True)
    else:
        src.rename(dest)


def rotate_index_rows(index_path: Path, timestamp: str, index_title: str, index_kind: str) -> bool:
    text = index_path.read_text(encoding="utf-8")
    preamble, _, archive_block = split_anchor(text)
    rows = [line for line in archive_block.splitlines() if line.startswith("- ")]
    if len(index_path.read_bytes()) <= LIMIT_BYTES and len(rows) <= LIMIT_ENTRIES:
        return False
    if len(rows) <= KEEP_ENTRIES:
        raise StoreError("OVERSIZED_ACTIVE_WINDOW", index_path, f"{len(rows)} entries")
    moved, retained = rows[:-KEEP_ENTRIES], rows[-KEEP_ENTRIES:]
    sub_index = index_path.parent / f"index-{timestamp}.md"
    if sub_index.exists():
        raise StoreError("ARCHIVE_COLLISION", sub_index, "already exists")
    sub_text = f"""---
title: {index_title} Index {timestamp}
date: {date.today().isoformat()}
updated: {date.today().isoformat()}
type: {index_kind}-index
status: active
tags:
  - archive
---

# {index_title} Index {timestamp}

Archive from `{index_path.relative_to(index_path.parents[1])}`; the parent retains the newest {KEEP_ENTRIES} rows.

{chr(10).join(moved).rstrip()}
"""
    digest = hashlib.sha256(sub_text.encode()).hexdigest()
    relative = sub_index.relative_to(index_path.parent)
    pointer_row = f"- [[{relative}|{index_title} Index {timestamp}]] — {len(moved)} entries; SHA-256 `{digest}`"
    new_block = "## Arsip\n\n" + "\n".join([pointer_row] + retained)
    parent_text = preamble.rstrip() + "\n\n" + new_block + "\n"
    if len(parent_text.encode()) > LIMIT_BYTES:
        raise StoreError("OVERSIZED_ACTIVE_WINDOW", index_path, f"newest {KEEP_ENTRIES} rows exceed 64 KiB")
    atomic_write(sub_index, sub_text)
    try:
        if hashlib.sha256(sub_index.read_bytes()).hexdigest() != digest:
            raise StoreError("ARCHIVE_CHECKSUM_MISMATCH", sub_index, digest)
        atomic_write(index_path, parent_text)
    except BaseException:
        sub_index.unlink(missing_ok=True)
        raise
    return True


def append_index_rows(index_path: Path, new_rows: list[str], timestamp: str, index_title: str, index_kind: str) -> None:
    if not index_path.is_file():
        raise StoreError("MISSING_ARCHIVE_INDEX", index_path, f"{index_path} must exist before archiving")
    text = index_path.read_text(encoding="utf-8")
    preamble, _, archive_block = split_anchor(text)
    existing_rows = [line for line in archive_block.splitlines() if line.startswith("- ")]
    new_block = "## Arsip\n\n" + "\n".join(existing_rows + new_rows)
    parent_text = preamble.rstrip() + "\n\n" + new_block + "\n"
    atomic_write(index_path, parent_text)
    rotate_index_rows(index_path, timestamp, index_title, index_kind)


def rotate_handoff_index(root: Path, timestamp: str) -> bool:
    return rotate_index_rows(root / "handoff/archived/README.md", timestamp, "Handoff Archive", "handoff-archive")


def append_handoff_index_rows(root: Path, rows: list[tuple[str, str, str]], timestamp: str) -> None:
    today = date.today().isoformat()
    new_rows = [f"- `{suffix}` — archived {today} — HANDOFF SHA-256 `{handoff_digest}`; INITIAL-PROMPT SHA-256 `{prompt_digest}`" for suffix, handoff_digest, prompt_digest in rows]
    append_index_rows(root / "handoff/archived/README.md", new_rows, timestamp, "Handoff Archive", "handoff-archive")


TERMINAL_HANDOFF_STATUSES = frozenset({"completed", "superseded", "archived"})


def command_archive_handoff(root: Path, timestamp: str) -> None:
    handoff_dir = root / "handoff"
    archived_dir = handoff_dir / "archived"
    if not handoff_dir.is_dir():
        raise StoreError("MISSING_HANDOFF_DIR", handoff_dir, "not found")

    prompts: dict[str, Path] = {}
    handoffs: dict[str, Path] = {}
    for path in handoff_dir.iterdir():
        if not path.is_file():
            continue
        match = HANDOFF_PROMPT_RE.fullmatch(path.name)
        if match:
            prompts[match.group(1)] = path
            continue
        match = HANDOFF_FILE_RE.fullmatch(path.name)
        if match:
            handoffs[match.group(1)] = path

    if not prompts and not handoffs:
        return

    statuses: dict[str, str] = {}
    for suffix, initial in sorted(prompts.items()):
        handoff = handoffs.get(suffix)
        if handoff is None:
            raise StoreError("UNPAIRED_HANDOFF", initial, f"missing HANDOFF-{suffix}.md")
        frontmatter, _ = parse_frontmatter(handoff)
        statuses[suffix] = str(frontmatter.get("status", "active")).strip().lower()

    actionable_suffixes = [suffix for suffix in prompts if statuses[suffix] not in TERMINAL_HANDOFF_STATUSES]
    if not actionable_suffixes:
        retained_suffixes: set[str] = set()
        to_archive = sorted(prompts.keys())
    else:
        active_initial, _active_handoff = resolve_active_handoff(root)
        active_match = HANDOFF_PROMPT_RE.fullmatch(active_initial.name)
        if not active_match:
            raise StoreError("HANDOFF_RESOLVE_FAILED", active_initial, "resolved initial prompt has an unexpected name")
        active_suffix = active_match.group(1)
        queued_suffixes = {suffix for suffix in actionable_suffixes if statuses[suffix] == "queued"}
        retained_suffixes = {active_suffix} | queued_suffixes
        to_archive = sorted(suffix for suffix in prompts if suffix not in retained_suffixes)

    if not to_archive:
        return

    archived_dir.mkdir(parents=True, exist_ok=True)
    rows: list[tuple[str, str, str]] = []
    for suffix in to_archive:
        initial = prompts[suffix]
        handoff = handoffs.get(suffix)
        if handoff is None:
            raise StoreError("UNPAIRED_HANDOFF", initial, f"missing HANDOFF-{suffix}.md")
        for src in (handoff, initial):
            dest = archived_dir / src.name
            if dest.exists():
                raise StoreError("ARCHIVE_COLLISION", dest, "already exists")
        handoff_digest = hashlib.sha256(handoff.read_bytes()).hexdigest()
        prompt_digest = hashlib.sha256(initial.read_bytes()).hexdigest()
        _move_to_archive(root, handoff, archived_dir / handoff.name)
        _move_to_archive(root, initial, archived_dir / initial.name)
        rows.append((suffix, handoff_digest, prompt_digest))

    append_handoff_index_rows(root, rows, timestamp)

    remaining = [
        p for p in handoff_dir.iterdir()
        if p.is_file() and (HANDOFF_PROMPT_RE.fullmatch(p.name) or HANDOFF_FILE_RE.fullmatch(p.name))
    ]
    expected_remaining = 2 * len(retained_suffixes)
    if len(remaining) != expected_remaining:
        raise StoreError(
            "HANDOFF_INVARIANT_VIOLATION",
            handoff_dir,
            f"{len(remaining)} files remain at top level (expected {expected_remaining})",
        )


# Escape hatch for consumers that must hold a completed plan out of archiving.
DOC_ARCHIVE_EXCLUDED_STEMS: set[str] = set()


APPROVED_DESIGN_RE = re.compile(r"^\*\*Approved design:\*\*\s*(.+?)\s*$", re.MULTILINE | re.IGNORECASE)
MARKDOWN_LINK_RE = re.compile(r"\[[^\]]*\]\(([^)]+)\)")


def resolve_paired_design(root: Path, plan_path: Path) -> Path | None:
    """Locate the design document a plan pairs with.

    Prefers the plan's explicit `**Approved design:**` pointer, which is the
    authoritative link and the only one that works when design and plan carry
    different slugs (this harness pairs e.g. `…-skill-store-remediation-…` with
    `…-skill-store-canonical-sync-and-validation`, which no stem rule derives).
    Accepts either a markdown link (`[title](../design/x.md)`) or a bare or
    backticked path (`docs/design/x.md`); the former resolves against the plan's
    own directory, the latter against the repository root. Falls back to stem
    derivation for plans written before the pointer became conventional.
    """
    match = APPROVED_DESIGN_RE.search(plan_path.read_text(encoding="utf-8"))
    if match:
        target = match.group(1).strip()
        link = MARKDOWN_LINK_RE.search(target)
        if link:
            declared = (plan_path.parent / link.group(1)).resolve()
        else:
            declared = root / target.strip("`")
        if declared.is_file():
            return declared
    stem = plan_path.stem
    if stem.endswith("-implementation"):
        stem = stem[: -len("-implementation")]
    candidate = root / "docs/design" / f"{stem}.md"
    return candidate if candidate.is_file() else None


def rewrite_pair_links(text: str) -> str:
    text = text.replace("](../design/", "](../../design/archived/")
    text = text.replace("](../plans/", "](../../plans/archived/")
    return text


def command_archive_docs(root: Path, timestamp: str) -> None:
    plans_dir = root / "docs/plans"
    design_dir = root / "docs/design"
    if not plans_dir.is_dir() or not design_dir.is_dir():
        raise StoreError("MISSING_DOCS_DIR", root / "docs", "docs/design or docs/plans not found")

    eligible: list[tuple[Path, Path]] = []
    for plan_path in sorted(plans_dir.iterdir()):
        if not plan_path.is_file() or plan_path.suffix != ".md":
            continue
        data, _ = parse_frontmatter(plan_path)
        if str(data.get("status", "")) != "completed":
            continue
        if plan_path.stem in DOC_ARCHIVE_EXCLUDED_STEMS:
            continue
        design_path = resolve_paired_design(root, plan_path)
        if design_path is None:
            raise StoreError("UNRESOLVED_DESIGN_PAIR", plan_path, "no matching design file for a completed plan")
        design_data, _ = parse_frontmatter(design_path)
        if str(design_data.get("status", "")) != "approved":
            continue
        eligible.append((plan_path, design_path))

    if not eligible:
        return

    design_archive = design_dir / "archived"
    plans_archive = plans_dir / "archived"
    design_archive.mkdir(parents=True, exist_ok=True)
    plans_archive.mkdir(parents=True, exist_ok=True)

    rows: list[tuple[str, str, str]] = []
    for plan_path, design_path in eligible:
        plan_dest = plans_archive / plan_path.name
        design_dest = design_archive / design_path.name
        for dest in (plan_dest, design_dest):
            if dest.exists():
                raise StoreError("ARCHIVE_COLLISION", dest, "already exists")
        atomic_write(plan_path, rewrite_pair_links(plan_path.read_text(encoding="utf-8")))
        atomic_write(design_path, rewrite_pair_links(design_path.read_text(encoding="utf-8")))
        plan_digest = hashlib.sha256(plan_path.read_bytes()).hexdigest()
        design_digest = hashlib.sha256(design_path.read_bytes()).hexdigest()
        _move_to_archive(root, plan_path, plan_dest)
        _move_to_archive(root, design_path, design_dest)
        rows.append((plan_path.stem, design_digest, plan_digest))

    today = date.today().isoformat()
    design_rows = [f"- `{stem}` — archived {today} — DESIGN SHA-256 `{design_digest}`" for stem, design_digest, _plan_digest in rows]
    plan_rows = [f"- `{stem}` — archived {today} — PLAN SHA-256 `{plan_digest}`" for stem, _design_digest, plan_digest in rows]
    _ensure_index_scaffold(design_archive / "README.md", "Archived Design Documents")
    _ensure_index_scaffold(plans_archive / "README.md", "Archived Implementation Plans")
    append_index_rows(design_archive / "README.md", design_rows, timestamp, "Design Archive", "design-archive")
    append_index_rows(plans_archive / "README.md", plan_rows, timestamp, "Plans Archive", "plans-archive")


def _ensure_index_scaffold(index_path: Path, title: str) -> None:
    if index_path.is_file():
        return
    atomic_write(index_path, f"""---
title: {title}
date: {date.today().isoformat()}
updated: {date.today().isoformat()}
type: documentation
status: active
tags:
  - archive
---

# {title}

## Arsip

""")


GOAL_BLOCK_RE = re.compile(r"^## Goal\s*$([\s\S]*?)(?=^##\s|\Z)", re.MULTILINE)


def _archive_dir(root: Path, location: str) -> Path:
    if location not in ARCHIVE_LOCATIONS:
        raise StoreError("INVALID_LOCATION", location, "must be one of: " + ", ".join(sorted(ARCHIVE_LOCATIONS)))
    return root / ARCHIVE_LOCATIONS[location]


def _handoff_stamp(suffix: str) -> tuple[str, str]:
    """(YYYY-MM-DD, HHMMSS or "") for `YYYY-MM-DD--slug` or `<prefix>-YYYY-MM-DD-HHMMSS`."""
    if match := HANDOFF_NEW_SUFFIX_RE.fullmatch(suffix):
        day, clock = match.group(1), ""
    elif match := HANDOFF_LEGACY_SUFFIX_RE.fullmatch(suffix):
        day, clock = match.group(2), match.group(3)
    else:
        raise StoreError("UNDATED_HANDOFF", suffix, "suffix matches neither YYYY-MM-DD--slug nor <prefix>-YYYY-MM-DD-HHMMSS")
    try:
        date.fromisoformat(day)
        if clock:
            clock_time(int(clock[:2]), int(clock[2:4]), int(clock[4:]))
    except ValueError as exc:
        raise StoreError("UNDATED_HANDOFF", suffix, "invalid date or HHMMSS") from exc
    return day, clock


def _raw_entries(root: Path, location: str) -> list[str]:
    """Oldest-first stable identifiers for raw archived items. One identifier per pair for handoff (ordered by suffix date and HHMMSS), per document otherwise."""
    directory = _archive_dir(root, location)
    if not directory.is_dir():
        return []
    if location == "handoff":
        suffixes: set[str] = set()
        for path in directory.iterdir():
            if not path.is_file():
                continue
            match = HANDOFF_PROMPT_RE.fullmatch(path.name) or HANDOFF_FILE_RE.fullmatch(path.name)
            if match:
                suffixes.add(match.group(1))
        return sorted(suffixes, key=lambda suffix: (*_handoff_stamp(suffix), suffix))
    identifiers = []
    for path in directory.iterdir():
        if not path.is_file() or path.suffix != ".md":
            continue
        if path.name in {"README.md", "COMPACTION-LOG.md"} or path.name.startswith("index-"):
            continue
        identifiers.append(path.stem)
    return sorted(identifiers)


def _compaction_eligible(raw: list[str], location: str) -> list[str]:
    """Oldest entries beyond COMPACT_KEEP; refuse when the cut splits handoffs whose order is undecidable."""
    if len(raw) <= COMPACT_ABOVE:
        return []
    cut = len(raw) - COMPACT_KEEP
    if location == "handoff":
        split_day = _handoff_stamp(raw[cut - 1])[0]
        if _handoff_stamp(raw[cut])[0] == split_day:
            clocks = [clock for day, clock in map(_handoff_stamp, raw) if day == split_day]
            if "" in clocks or len(set(clocks)) != len(clocks):
                raise StoreError("AMBIGUOUS_HANDOFF_ORDER", split_day, "retention cut splits a date whose handoffs lack distinct HHMMSS; rename with HHMMSS before compacting")
    return raw[:cut]


def _log_path(root: Path, location: str) -> Path:
    return _archive_dir(root, location) / "COMPACTION-LOG.md"


def _logged_entries(root: Path, location: str) -> list[str]:
    log = _log_path(root, location)
    if not log.is_file():
        return []
    rows = []
    for line in log.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^- `([^`]+)`", line)
        if match:
            rows.append(match.group(1))
    return rows


def check_retention(root: Path) -> list[dict]:
    findings: list[dict] = []
    for location in sorted(ARCHIVE_LOCATIONS):
        raw = _raw_entries(root, location)
        logged = _logged_entries(root, location)
        eligible = _compaction_eligible(raw, location)
        if eligible:
            findings.append({"location": location, "action": "compact", "eligible_count": len(eligible), "oldest_identifiers": eligible[:5]})
        total = len(raw) + len(logged)
        if total > PRUNE_ABOVE and logged:
            prune_eligible = logged[: total - PRUNE_ABOVE]
            if prune_eligible:
                findings.append({"location": location, "action": "prune", "eligible_count": len(prune_eligible), "oldest_identifiers": prune_eligible[:5]})
    return findings


def command_check_retention(root: Path) -> None:
    findings = check_retention(root)
    if not findings:
        print("OK check-retention")
        return
    for finding in findings:
        ids = ", ".join(finding["oldest_identifiers"])
        print(f"RETENTION {finding['location']} {finding['action']} eligible={finding['eligible_count']} oldest=[{ids}]")


def _entry_paths(root: Path, location: str, identifier: str) -> list[Path]:
    directory = _archive_dir(root, location)
    if location == "handoff":
        return [directory / f"HANDOFF-{identifier}.md", directory / f"INITIAL-PROMPT-{identifier}.txt"]
    return [directory / f"{identifier}.md"]


def _summary_for(root: Path, location: str, identifier: str) -> str:
    if location == "handoff":
        handoff_path = _archive_dir(root, location) / f"HANDOFF-{identifier}.md"
        if handoff_path.is_file():
            match = GOAL_BLOCK_RE.search(handoff_path.read_text(encoding="utf-8"))
            if match:
                first_line = next((line.strip() for line in match.group(1).splitlines() if line.strip()), "")
                if first_line:
                    return first_line[:120]
        return identifier
    doc_path = _archive_dir(root, location) / f"{identifier}.md"
    if doc_path.is_file():
        data, _ = parse_frontmatter(doc_path)
        return f"{data.get('title', identifier)} ({data.get('date', '')})"
    return identifier


def _new_compaction_log(location: str, today: str) -> str:
    return f"""---
title: {location.title()} Archive Compaction Log
date: {today}
updated: {today}
type: documentation
status: active
tags:
  - archive
  - compaction-log
---

# {location.title()} Archive Compaction Log

Permanent, append-only record of raw archived entries removed by `compact-archive`. Never rotated, never pruned. Each row's SHA-256 is the checksum of the entry's raw content at the moment it was compacted, so identity survives even after the raw file is gone.

"""


def command_compact_archive(root: Path, location: str) -> None:
    eligible = _compaction_eligible(_raw_entries(root, location), location)
    if not eligible:
        return
    today = date.today().isoformat()
    digests: dict[str, str] = {}
    new_rows = []
    for identifier in eligible:
        paths = _entry_paths(root, location, identifier)
        for path in paths:
            if not path.is_file():
                raise StoreError("MISSING_ARCHIVE_ENTRY", path, "expected raw archived file not found")
        digest = hashlib.sha256(b"".join(path.read_bytes() for path in paths)).hexdigest()
        digests[identifier] = digest
        new_rows.append(f"- `{identifier}` — SHA-256 `{digest}` — compacted {today} — {_summary_for(root, location, identifier)}")

    log_path = _log_path(root, location)
    existing_text = log_path.read_text(encoding="utf-8") if log_path.is_file() else _new_compaction_log(location, today)
    new_text = existing_text.rstrip("\n") + "\n" + "\n".join(new_rows) + "\n"
    atomic_write(log_path, new_text)

    written = log_path.read_text(encoding="utf-8")
    for identifier, digest in digests.items():
        if f"`{identifier}`" not in written or digest not in written:
            raise StoreError("COMPACTION_LOG_VERIFY_FAILED", log_path, identifier)

    for identifier in eligible:
        for path in _entry_paths(root, location, identifier):
            if path.is_file():
                path.unlink()


def command_prune_archive(root: Path, location: str) -> None:
    raw = _raw_entries(root, location)
    logged = _logged_entries(root, location)
    total = len(raw) + len(logged)
    if total <= PRUNE_ABOVE or not logged:
        return
    eligible = logged[: total - PRUNE_ABOVE]
    if not eligible:
        return
    log_path = _log_path(root, location)
    eligible_set = set(eligible)
    remaining = len(eligible)
    kept_lines = []
    for line in log_path.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^- `([^`]+)`", line)
        if match and match.group(1) in eligible_set and remaining > 0:
            remaining -= 1
            continue
        kept_lines.append(line)
    atomic_write(log_path, "\n".join(kept_lines) + "\n")


def _parse_incident_record(path: Path) -> tuple[str, str, str]:
    """Validate an incident record and return (id, status, title)."""
    if path.is_symlink():
        raise StoreError("SYMLINK_INCIDENT", path, "incident records must not be symlinks")
    match = INCIDENT_FILENAME_RE.fullmatch(path.name)
    if not match:
        raise StoreError("INVALID_INCIDENT_FILENAME", path, "expected INC-NNNN-<lowercase-slug>.md")
    expected_id = match.group(1)
    try:
        text = path.read_text(encoding="utf-8-sig", errors="strict")
    except (OSError, UnicodeDecodeError) as exc:
        raise StoreError("INVALID_INCIDENT_ENCODING", path, str(exc)) from exc

    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise StoreError("INVALID_INCIDENT_FRONTMATTER", path, "missing opening delimiter")
    try:
        close = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    except StopIteration as exc:
        raise StoreError("INVALID_INCIDENT_FRONTMATTER", path, "missing closing delimiter") from exc

    meta: dict[str, object] = {}
    current_parent: str | None = None
    for idx, raw_line in enumerate(lines[1:close], 2):
        line = raw_line.rstrip()
        if not line or line.strip().startswith("#"):
            continue
        indent = len(line) - len(line.lstrip(" "))
        if "\t" in line[: len(line) - len(line.lstrip())] or ":" not in line.strip():
            raise StoreError("INVALID_INCIDENT_FRONTMATTER", path, f"malformed line {idx}")
        key, raw_val = line.strip().split(":", 1)
        key = key.strip()
        val = raw_val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        if indent == 0:
            if key in meta:
                raise StoreError("DUPLICATE_INCIDENT_FIELD", path, key)
            if not raw_val.strip():
                current_parent = key
                meta[key] = {}
            else:
                current_parent = None
                meta[key] = val
        elif indent > 0 and current_parent and isinstance(meta.get(current_parent), dict):
            if key in meta[current_parent]:
                raise StoreError("DUPLICATE_INCIDENT_FIELD", path, f"{current_parent}.{key}")
            meta[current_parent][key] = val
        else:
            raise StoreError("INVALID_INCIDENT_FRONTMATTER", path, f"unexpected indentation at line {idx}")

    rec_id = str(meta.get("id") or "")
    if rec_id != expected_id:
        raise StoreError("INCIDENT_ID_MISMATCH", path, f"expected {expected_id}, got {rec_id!r}")
    status = str(meta.get("status") or "")
    if status not in INCIDENT_STATUSES:
        raise StoreError("INVALID_INCIDENT_STATUS", path, status or "<missing>")
    tclass = str(meta.get("trigger_class") or "")
    if tclass not in INCIDENT_TRIGGER_CLASSES:
        raise StoreError("INVALID_INCIDENT_CLASS", path, tclass or "<missing>")

    if tclass == "rule_only":
        if "activation_predicate" in meta:
            raise StoreError("INVALID_INCIDENT_PREDICATE", path, "rule_only must omit activation_predicate")
    else:
        pred = meta.get("activation_predicate")
        if not isinstance(pred, dict) or not pred:
            raise StoreError("INVALID_INCIDENT_PREDICATE", path, "missing or empty activation_predicate")
        if tclass in {"pre_tool_command", "bash_command", "stop_token"}:
            if set(pred.keys()) != {"token"} or not str(pred.get("token") or ""):
                raise StoreError("INVALID_INCIDENT_PREDICATE", path, "expected non-empty token")
        elif tclass == "pre_tool_path":
            if not set(pred.keys()).issubset({"token", "glob"}) or len(pred) != 1 or not all(str(v) for v in pred.values()):
                raise StoreError("INVALID_INCIDENT_PREDICATE", path, "expected exactly one of token or glob")
        elif tclass == "file_path":
            if not set(pred.keys()).issubset({"token", "glob"}) or not all(str(v) for v in pred.values()):
                raise StoreError("INVALID_INCIDENT_PREDICATE", path, "invalid legacy file_path predicate")

    body_lines = lines[close + 1 :]
    h1s = [ln[2:].strip() for ln in body_lines if ln.startswith("# ") and not ln.startswith("## ")]
    if len(h1s) != 1 or not h1s[0]:
        raise StoreError("INVALID_INCIDENT_BODY", path, "expected exactly one non-empty H1 title")
    h2_indices = [(i, ln[3:].strip()) for i, ln in enumerate(body_lines) if ln.startswith("## ")]
    if [name for _, name in h2_indices] != ["WHEN", "DO", "VERIFY"]:
        raise StoreError("INVALID_INCIDENT_BODY", path, "expected H2 sections WHEN, DO, VERIFY in order")
    for pos, (start_idx, sec_name) in enumerate(h2_indices):
        end_idx = h2_indices[pos + 1][0] if pos + 1 < len(h2_indices) else len(body_lines)
        sec_body = "\n".join(body_lines[start_idx + 1 : end_idx]).strip()
        if not sec_body:
            raise StoreError("INVALID_INCIDENT_BODY", path, f"empty {sec_name} section")

    return expected_id, status, h1s[0]


def render_incidents_index(root: Path) -> str:
    """Validate all active and archived INC-NNNN-*.md records and render .agents/Incidents.md."""
    inc_dir = root / ".agents" / "incidents"
    if inc_dir.is_symlink() or (inc_dir.exists() and not inc_dir.is_dir()):
        raise StoreError("INVALID_INCIDENTS_DIR", inc_dir, "must be a real directory")

    seen_ids: dict[str, Path] = {}
    active_rows: list[tuple[str, str, str]] = []

    if inc_dir.is_dir():
        for entry in sorted(inc_dir.iterdir(), key=lambda p: p.name):
            if not INCIDENT_CANDIDATE_RE.match(entry.name):
                continue
            rec_id, status, title = _parse_incident_record(entry)
            if rec_id in seen_ids:
                raise StoreError("DUPLICATE_INCIDENT_ID", entry, rec_id)
            seen_ids[rec_id] = entry
            if status == "active":
                active_rows.append((rec_id, entry.name, title))

        arch_dir = inc_dir / "archive"
        if arch_dir.is_symlink() or (arch_dir.exists() and not arch_dir.is_dir()):
            raise StoreError("INVALID_INCIDENTS_ARCHIVE", arch_dir, "must be a real directory")
        if arch_dir.is_dir():
            for entry in sorted(arch_dir.iterdir(), key=lambda p: p.name):
                if not INCIDENT_CANDIDATE_RE.match(entry.name):
                    continue
                rec_id, status, _title = _parse_incident_record(entry)
                if rec_id in seen_ids:
                    raise StoreError("DUPLICATE_INCIDENT_ID", entry, rec_id)
                seen_ids[rec_id] = entry
                if status == "active":
                    raise StoreError("ACTIVE_INCIDENT_IN_ARCHIVE", entry, rec_id)

    active_rows.sort(key=lambda row: row[0])
    header = "# Incidents\n\n## Active incidents\n\n"
    if not active_rows:
        return header + "No active incidents.\n"
    body = "\n".join(f"- [{rec_id}](incidents/{fname}) {title}" for rec_id, fname, title in active_rows)
    return header + body + "\n"


def command_refresh_incidents(root: Path) -> None:
    expected = render_incidents_index(root)
    atomic_write(root / ".agents" / "Incidents.md", expected)


def command_check_incidents(root: Path) -> None:
    expected = render_incidents_index(root)
    index_path = root / ".agents" / "Incidents.md"
    if not index_path.is_file() or index_path.is_symlink():
        raise StoreError("MISSING_INCIDENTS_INDEX", index_path, "run refresh-incidents")
    if index_path.read_text(encoding="utf-8-sig") != expected:
        raise StoreError("STALE_INCIDENTS_INDEX", index_path, "run refresh-incidents")


def check_debt_advisory(root: Path) -> list[str]:
    """Advisory-only schema validator for `.agents/Debt.md`.

    Silently skips when absent. Never modifies the ledger, never fetches links,
    and returns warning strings without failing continuity store checks.
    """
    debt_path = root / ".agents" / "Debt.md"
    rel = ".agents/Debt.md"
    if not debt_path.exists() and not debt_path.is_symlink():
        return []

    warnings: list[str] = []
    if debt_path.is_symlink() or not debt_path.is_file():
        return [f"WARN DEBT {rel}:1 debt ledger must be a regular non-symlink file"]

    try:
        text = debt_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return [f"WARN DEBT {rel}:1 unreadable UTF-8 debt ledger ({exc})"]

    lines = text.splitlines()
    if not lines or lines[0] != "---":
        warnings.append(f"WARN DEBT {rel}:1 missing opening frontmatter delimiter")
        return warnings
    try:
        close_idx = lines.index("---", 1)
    except ValueError:
        warnings.append(f"WARN DEBT {rel}:1 missing closing frontmatter delimiter")
        return warnings

    try:
        meta, _ = parse_frontmatter(debt_path)
    except (StoreError, AssertionError, AttributeError, ValueError) as exc:
        detail = exc.detail if isinstance(exc, StoreError) else (str(exc) or type(exc).__name__)
        warnings.append(f"WARN DEBT {rel}:1 invalid frontmatter ({detail})")
        return warnings

    for field in ("title", "date", "updated", "type", "status", "tags"):
        if not meta.get(field):
            warnings.append(f"WARN DEBT {rel}:1 missing required frontmatter field '{field}'")
    if str(meta.get("type", "")) != "debt-ledger":
        warnings.append(f"WARN DEBT {rel}:1 expected frontmatter type 'debt-ledger', got {meta.get('type')!r}")
    if str(meta.get("status", "")) != "active":
        warnings.append(f"WARN DEBT {rel}:1 expected frontmatter status 'active', got {meta.get('status')!r}")
    for dfield in ("date", "updated"):
        dval = str(meta.get(dfield, ""))
        if dval and not DEBT_ISO_DATE_RE.fullmatch(dval):
            warnings.append(f"WARN DEBT {rel}:1 frontmatter '{dfield}' is not an ISO date ({dval!r})")

    body_start_line = close_idx + 2  # 1-based line number of first body line
    body_lines = lines[close_idx + 1 :]
    h1_lines = [
        (body_start_line + idx, ln)
        for idx, ln in enumerate(body_lines)
        if ln.startswith("# ") and not ln.startswith("## ")
    ]
    if len(h1_lines) != 1 or h1_lines[0][1].strip() != "# Engineering Debt":
        warnings.append(f"WARN DEBT {rel}:{body_start_line} expected single H1 '# Engineering Debt'")

    h2_positions = [
        (idx, body_start_line + idx, ln)
        for idx, ln in enumerate(body_lines)
        if ln.startswith("## ")
    ]
    seen_ids: set[str] = set()
    for pos, (start_idx, line_no, heading) in enumerate(h2_positions):
        end_idx = h2_positions[pos + 1][0] if pos + 1 < len(h2_positions) else len(body_lines)
        m = DEBT_HEADING_RE.fullmatch(heading.strip())
        if not m:
            warnings.append(f"WARN DEBT {rel}:{line_no} invalid debt heading {heading!r} (expected '## DEBT-nnnn')")
            continue
        debt_id, digits = m.group(1), m.group(2)
        if digits == "0000":
            warnings.append(f"WARN DEBT {rel}:{line_no} invalid debt id {debt_id} (range is DEBT-0001..DEBT-9999)")
        if debt_id in seen_ids:
            warnings.append(f"WARN DEBT {rel}:{line_no} duplicate debt id {debt_id}")
        seen_ids.add(debt_id)

        nonblank = [
            (body_start_line + i, body_lines[i])
            for i in range(start_idx + 1, end_idx)
            if body_lines[i].strip()
        ]
        if len(nonblank) != len(DEBT_FIELDS):
            warnings.append(
                f"WARN DEBT {rel}:{line_no} {debt_id} has {len(nonblank)} field line(s), expected {len(DEBT_FIELDS)}"
            )
            continue

        parsed_fields: dict[str, tuple[int, str]] = {}
        order_ok = True
        for expected_key, (flno, fline) in zip(DEBT_FIELDS, nonblank):
            prefix = f"- {expected_key}: "
            if not fline.startswith(prefix):
                warnings.append(
                    f"WARN DEBT {rel}:{flno} {debt_id} expected field '{expected_key}' in exact schema order"
                )
                order_ok = False
                continue
            val = fline[len(prefix) :].strip()
            if not val:
                warnings.append(f"WARN DEBT {rel}:{flno} {debt_id} field '{expected_key}' must not be empty")
            parsed_fields[expected_key] = (flno, val)

        if not order_ok:
            continue

        st_lno, st_val = parsed_fields["status"]
        if st_val not in DEBT_STATUSES:
            warnings.append(f"WARN DEBT {rel}:{st_lno} {debt_id} invalid status {st_val!r}")

        orig_lno, orig_val = parsed_fields["origin"]
        if orig_val not in DEBT_ORIGINS:
            warnings.append(f"WARN DEBT {rel}:{orig_lno} {debt_id} invalid origin {orig_val!r}")

        ev_lno, ev_val = parsed_fields["source_evidence"]
        if ev_val and not MARKDOWN_LINK_RE.search(ev_val):
            warnings.append(f"WARN DEBT {rel}:{ev_lno} {debt_id} source_evidence must include Markdown link(s)")

        res_lno, res_val = parsed_fields["resolved_by"]
        if st_val in ("open", "unblocked") and res_val != "none":
            warnings.append(f"WARN DEBT {rel}:{res_lno} {debt_id} status '{st_val}' requires resolved_by: none")
        elif st_val in ("resolved", "dropped") and (not res_val or res_val == "none"):
            warnings.append(
                f"WARN DEBT {rel}:{res_lno} {debt_id} terminal status '{st_val}' requires non-empty resolved_by evidence"
            )

    return warnings


def command_check(root: Path) -> None:
    facts = load_facts(root)
    validate_facts(facts, root)
    verify_memory_index(root, facts)
    for name in ("Context", "Lessons"):
        path = root / ".agents" / f"{name}.md"
        data, _ = parse_frontmatter(path)
        missing = sorted(field for field in ANCHOR_FIELDS if not data.get(field))
        if missing:
            raise StoreError("MISSING_ANCHOR_FIELD", path, ",".join(missing))
        _, entries, _ = split_anchor(path.read_text(encoding="utf-8"))
        if len(path.read_bytes()) > LIMIT_BYTES and len(entries) <= KEEP_ENTRIES:
            raise StoreError("OVERSIZED_ACTIVE_WINDOW", path, f"{len(entries)} entries")
        check_archives(root, path)
    for warning in check_debt_advisory(root):
        print(warning)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command",
        choices=(
            "check",
            "refresh-memory",
            "rotate-anchors",
            "archive-handoff",
            "archive-docs",
            "check-retention",
            "compact-archive",
            "prune-archive",
            "refresh-incidents",
            "check-incidents",
        ),
    )
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--timestamp", default=datetime.now().strftime("%Y%m%dT%H%M%S"))
    parser.add_argument("--location", choices=tuple(sorted(ARCHIVE_LOCATIONS)))
    args = parser.parse_args()
    root = args.root.resolve()
    if args.command in ("compact-archive", "prune-archive") and not args.location:
        print(f"ERROR --location is required for {args.command}")
        return 2
    if args.command == "check" and not (root / ".agents/Memory.md").is_file() and not (root / ".agents/memory").is_dir():
        print("SKIP check (no .agents/Memory.md or .agents/memory/; public clone without governance store)")
        return 0
    try:
        if args.command == "refresh-incidents":
            command_refresh_incidents(root)
            print(f"OK {args.command}")
            return 0
        if args.command == "check-incidents":
            command_check_incidents(root)
            print(f"OK {args.command}")
            return 0
        facts = load_facts(root)
        validate_facts(facts, root)
        if args.command == "refresh-memory":
            atomic_write(root / ".agents/Memory.md", memory_text(root, facts))
        elif args.command == "rotate-anchors":
            rotate_one(root, "Context", args.timestamp)
            rotate_one(root, "Lessons", args.timestamp)
        elif args.command == "archive-handoff":
            command_archive_handoff(root, args.timestamp)
        elif args.command == "archive-docs":
            command_archive_docs(root, args.timestamp)
        elif args.command == "check-retention":
            command_check_retention(root)
            return 0
        elif args.command == "compact-archive":
            command_compact_archive(root, args.location)
        elif args.command == "prune-archive":
            command_prune_archive(root, args.location)
        else:
            command_check(root)
    except (OSError, StoreError) as error:
        if isinstance(error, StoreError):
            print(error)
        else:
            print(f"IO_ERROR {getattr(error, 'filename', root)} {error}")
        return 1
    print(f"OK {args.command}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
