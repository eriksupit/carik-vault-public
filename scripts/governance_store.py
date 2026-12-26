#!/usr/bin/env python3
"""Validate and maintain the vault-local governance continuity store."""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import secrets
import stat
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from datetime import date, datetime, time as clock_time
from pathlib import Path
from typing import Iterator

try:
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX fallback
    fcntl = None  # type: ignore[assignment]


LIMIT_BYTES = 64 * 1024
LIMIT_ENTRIES = 100
KEEP_ENTRIES = 30
MAX_ENTRY_LINES = 4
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
INCIDENT_FILENAME_RE = re.compile(r"^(INC-[0-9]{4})-([a-z0-9]+(?:-[a-z0-9]+)*)\.md$", re.ASCII)
INCIDENT_CANDIDATE_RE = re.compile(r"^INC-[0-9]{4}-[\w-]+\.md$", re.ASCII)
INCIDENT_STATUSES = frozenset({"active", "closed", "archived"})
INCIDENT_TRIGGER_CLASSES = frozenset({"rule_only", "pre_tool_command", "pre_tool_path", "stop_token", "bash_command", "file_path"})
CANONICAL_LESSON_INC_RE = re.compile(
    r"^- Lesson \[(INC-([0-9]{4}))\]\(((?:\.\./\.\./)?(?:incidents/)?(?:[^/]+/)?INC-\2-[^)]+\.md)\):",
    re.ASCII,
)
OCCURRENCE_LINE_RE = re.compile(r"^[ \t]*Occurrence:[ \t]*(.*)$", re.MULTILINE)
RECURRENCE_LINE_RE = re.compile(r"^[ \t]*Recurrence:[ \t]*(.*)$", re.MULTILINE)
DEBT_HEADING_RE = re.compile(r"^## (DEBT-([0-9]{4}))$", re.ASCII)
DEBT_ARCHIVE_FILENAME_RE = re.compile(r"^(DEBT-([0-9]{4}))\.md$", re.ASCII)
DEBT_FIELDS = ("status", "origin", "summary", "unblock_condition", "source_evidence", "resolved_by")
DEBT_STATUSES = frozenset({"open", "unblocked", "resolved", "dropped"})
DEBT_ORIGINS = frozenset({"owner-deferred", "agent-finding", "redteam-low"})
DEBT_ISO_DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$", re.ASCII)
DEBT_FRAGMENT_RE = re.compile(r"^#?(debt-([0-9]{4}))$", re.IGNORECASE | re.ASCII)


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
            if not isinstance(data[active], list):
                raise StoreError("INVALID_FRONTMATTER", path, f"mixed scalar/list at line {number}")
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


def _assert_no_symlink_chain(root: Path, target: Path) -> None:
    """Reject symlinks on target or any intermediate directory under root."""
    real_root = root.resolve()
    try:
        rel = target.relative_to(root)
    except ValueError:
        try:
            rel = target.relative_to(real_root)
        except ValueError:
            if target.is_symlink():
                raise StoreError("SYMLINK_FORBIDDEN", target, "target must not be a symlink")
            return
    cursor = root
    for part in rel.parts:
        cursor = cursor / part
        if cursor.is_symlink():
            raise StoreError("SYMLINK_FORBIDDEN", cursor, "symlinks are forbidden in governance store paths")


def _snapshot_file(path: Path, root: Path | None = None) -> tuple[str, int, int] | None:
    """Capture (sha256, st_dev, st_ino) for an existing regular file."""
    if root is not None:
        _assert_no_symlink_chain(root, path)
    elif path.is_symlink():
        raise StoreError("SYMLINK_FORBIDDEN", path, "target must not be a symlink")
    if not path.exists():
        return None
    st = os.lstat(path)
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        raise StoreError("INVALID_FILE_TYPE", path, "expected regular non-symlink file")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return digest, st.st_dev, st.st_ino


def _verify_snapshot_unchanged(path: Path, expected: tuple[str, int, int] | None, root: Path | None = None) -> None:
    current = _snapshot_file(path, root=root)
    if current != expected:
        raise StoreError("CONCURRENT_MODIFICATION", path, "parent file changed during critical section")


def _pin_dir_identity(directory: Path) -> tuple[int, int]:
    st = os.lstat(directory)
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
        raise StoreError("SYMLINK_FORBIDDEN", directory, "parent directory must be a real non-symlink directory")
    return st.st_dev, st.st_ino


def _verify_dir_pinned(directory: Path, expected_id: tuple[int, int]) -> None:
    if _pin_dir_identity(directory) != expected_id:
        raise StoreError("CONCURRENT_MODIFICATION", directory, "parent directory identity changed during operation")


@contextlib.contextmanager
def governance_lock(root: Path, *, allow_unlocked: bool = False) -> Iterator[Path]:
    """Cooperative exclusive advisory lock at `.agents/.governance.lock`.

    Only mutating store commands acquire this lock. Read-only commands, dry-runs,
    and absent-store no-ops must never create or open this lock file. Fails closed
    when `fcntl` is unavailable unless explicit exclusive-owner override is set.
    """
    agents_dir = root / ".agents"
    _assert_no_symlink_chain(root, agents_dir)
    agents_dir.mkdir(parents=True, exist_ok=True)
    agents_dir_id = _pin_dir_identity(agents_dir)
    lock_path = agents_dir / ".governance.lock"
    _assert_no_symlink_chain(root, lock_path)

    exclusive_override = allow_unlocked or os.environ.get("CARIK_GOVERNANCE_EXCLUSIVE_OWNER") == "1"
    if fcntl is None and not exclusive_override:
        raise StoreError(
            "LOCK_UNSUPPORTED",
            lock_path,
            "fcntl advisory locking unavailable; set CARIK_GOVERNANCE_EXCLUSIVE_OWNER=1 only when single-writer ownership is externally guaranteed",
        )

    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(lock_path, flags, 0o600)
    except OSError as exc:
        raise StoreError("LOCK_ERROR", lock_path, str(exc)) from exc
    try:
        if fcntl is not None:
            fcntl.flock(fd, fcntl.LOCK_EX)
        _verify_dir_pinned(agents_dir, agents_dir_id)
        fd_st = os.fstat(fd)
        path_st = os.lstat(lock_path)
        if stat.S_ISLNK(path_st.st_mode) or (fd_st.st_dev, fd_st.st_ino) != (path_st.st_dev, path_st.st_ino):
            raise StoreError("LOCK_INODE_MISMATCH", lock_path, "lock file replaced or symlinked")
        yield lock_path
        _verify_dir_pinned(agents_dir, agents_dir_id)
        end_st = os.lstat(lock_path)
        if stat.S_ISLNK(end_st.st_mode) or (fd_st.st_dev, fd_st.st_ino) != (end_st.st_dev, end_st.st_ino):
            raise StoreError("LOCK_INODE_MISMATCH", lock_path, "lock file replaced during critical section")
    finally:
        try:
            if fcntl is not None:
                fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def _create_unique_temp(parent: Path, stem: str, payload: bytes) -> tuple[Path, str]:
    """Create a fresh O_CREAT|O_EXCL|O_NOFOLLOW temp file, fsync, and verify complete bytes."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    expected_digest = hashlib.sha256(payload).hexdigest()
    for _ in range(16):
        candidate = parent / f".{stem}.tmp.{os.getpid()}.{secrets.token_hex(8)}"
        try:
            fd = os.open(candidate, flags, 0o600)
        except FileExistsError:
            continue
        try:
            with os.fdopen(fd, "wb") as stream:
                written = stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            if written != len(payload):
                raise StoreError("SHORT_WRITE", candidate, f"wrote {written} of {len(payload)} bytes")
            actual = candidate.read_bytes()
            if len(actual) != len(payload) or hashlib.sha256(actual).hexdigest() != expected_digest:
                raise StoreError("TEMP_VERIFY_FAILED", candidate, "written bytes checksum mismatch")
            return candidate, expected_digest
        except BaseException:
            candidate.unlink(missing_ok=True)
            raise
    raise StoreError("TEMP_CREATE_FAILED", parent, "could not allocate unique temp file")


def publish_no_clobber(path: Path, content: str, *, root: Path | None = None) -> tuple[str, bool]:
    """Publish an immutable archive file via O_CREAT|O_EXCL|O_NOFOLLOW temp + os.link.

    Pins parent directory identity across temp creation and link. Returns
    (sha256, created_new). If `path` already exists with identical bytes, treats
    it as idempotent recovery (created_new=False). Divergent existing target
    fails closed with ARCHIVE_COLLISION.
    """
    if root is not None:
        _assert_no_symlink_chain(root, path)
    elif path.is_symlink():
        raise StoreError("SYMLINK_FORBIDDEN", path, "target must not be a symlink")
    path.parent.mkdir(parents=True, exist_ok=True)
    parent_id = _pin_dir_identity(path.parent)
    payload = content.encode("utf-8")
    tmp_path, digest = _create_unique_temp(path.parent, path.name, payload)
    try:
        _verify_dir_pinned(path.parent, parent_id)
        try:
            os.link(tmp_path, path)
            return digest, True
        except FileExistsError:
            if path.is_symlink() or not path.is_file():
                raise StoreError("ARCHIVE_COLLISION", path, "existing non-regular or symlink target")
            if path.read_bytes() == payload:
                return digest, False
            raise StoreError("ARCHIVE_COLLISION", path, "divergent archive target already exists")
    finally:
        tmp_path.unlink(missing_ok=True)


def atomic_write(
    path: Path,
    content: str,
    *,
    expected_snapshot: tuple[str, int, int] | None = None,
    check_snapshot: bool = False,
    root: Path | None = None,
) -> None:
    if root is not None:
        _assert_no_symlink_chain(root, path)
    elif path.is_symlink():
        raise StoreError("SYMLINK_FORBIDDEN", path, "target must not be a symlink")
    path.parent.mkdir(parents=True, exist_ok=True)
    parent_id = _pin_dir_identity(path.parent)
    payload = content.encode("utf-8")
    tmp_path, _digest = _create_unique_temp(path.parent, path.name, payload)
    try:
        _verify_dir_pinned(path.parent, parent_id)
        if check_snapshot:
            _verify_snapshot_unchanged(path, expected_snapshot, root=root)
        os.replace(tmp_path, path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def verify_memory_index(root: Path, facts: list[Fact]) -> None:
    expected = memory_text(root, facts)
    if (root / ".agents/Memory.md").read_text(encoding="utf-8") != expected:
        raise StoreError("STALE_MEMORY_INDEX", ".agents/Memory.md", "run refresh-memory")


def _normalize_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")


def _iter_h2_outside_fences(norm_text: str) -> list[tuple[int, int, str]]:
    """Return list of (char_offset, 1_based_line_no, line_text) for `## ` headings outside fenced code blocks."""
    results: list[tuple[int, int, str]] = []
    fence_char = ""
    fence_len = 0
    offset = 0
    for lno, line in enumerate(norm_text.split("\n"), 1):
        fm = _FENCE_RE.match(line)
        if fm:
            marker = fm.group(1)
            if not fence_char:
                fence_char, fence_len = marker[0], len(marker)
            elif marker[0] == fence_char and len(marker) >= fence_len and not line[fm.end() :].strip():
                fence_char, fence_len = "", 0
        elif not fence_char and line.startswith("## "):
            results.append((offset, lno, line))
        offset += len(line) + 1
    return results


def _heading_slug(heading: str) -> str:
    """Convert an H2 heading (`## ...`) to a lowercase Markdown anchor slug (preserving unicode alnum)."""
    raw = heading[3:].strip() if heading.startswith("## ") else heading.strip()
    cleaned = "".join(ch.lower() if (ch.isalnum() or ch in (" ", "-")) else "" for ch in raw)
    slug = re.sub(r"\s+", "-", cleaned).strip("-")
    return slug or "entry"


def _entry_nonblank_lines(entry: str) -> list[str]:
    norm = _normalize_newlines(entry)
    return [ln for ln in norm.split("\n") if ln.strip()]


def split_anchor_full(text: str) -> tuple[str, list[str], str, list[str]]:
    """Split an anchor into (preamble, entries, arsip_block, misplaced_entries_after_arsip).

    Normalizes CRLF -> LF, ignores `## ` and `## Arsip` inside fenced code blocks,
    matches ONLY exact `## Arsip` as the archive footer, preserves multiline footer
    content verbatim, and captures any `## ` entries stranded after `## Arsip`.
    """
    norm = _normalize_newlines(text)
    h2s = _iter_h2_outside_fences(norm)
    positions = [pos for pos, _lno, _ln in h2s]
    arsip_idx = next((i for i, (_pos, _lno, ln) in enumerate(h2s) if ln.strip() == "## Arsip"), None)
    if arsip_idx is None:
        archive_start = len(norm)
        entries_at = positions
        arsip_block = ""
        misplaced_at: list[int] = []
    else:
        archive_start = positions[arsip_idx]
        entries_at = positions[:arsip_idx]
        next_after_arsip = positions[arsip_idx + 1] if arsip_idx + 1 < len(positions) else len(norm)
        arsip_block = norm[archive_start:next_after_arsip].strip()
        misplaced_at = positions[arsip_idx + 1 :]
    preamble_end = entries_at[0] if entries_at else archive_start
    entries: list[str] = []
    for index, start in enumerate(entries_at):
        end = entries_at[index + 1] if index + 1 < len(entries_at) else archive_start
        entries.append(norm[start:end].rstrip() + "\n")
    misplaced: list[str] = []
    for index, start in enumerate(misplaced_at):
        end = misplaced_at[index + 1] if index + 1 < len(misplaced_at) else len(norm)
        misplaced.append(norm[start:end].rstrip() + "\n")
    return norm[:preamble_end].rstrip() + "\n", entries, arsip_block, misplaced


def split_anchor(text: str) -> tuple[str, list[str], str]:
    preamble, entries, arsip_block, _misplaced = split_anchor_full(text)
    return preamble, entries, arsip_block


def check_anchor_hygiene(root: Path, name: str) -> list[str]:
    """Return advisory WARN lines for oversized (>MAX_ENTRY_LINES) and post-## Arsip entries."""
    path = root / ".agents" / f"{name}.md"
    rel = f".agents/{name}.md"
    norm = _normalize_newlines(path.read_text(encoding="utf-8"))
    _, entries, _arsip, misplaced = split_anchor_full(norm)
    warnings: list[str] = []

    h2s = _iter_h2_outside_fences(norm)
    arsip_h2_pos = next((i for i, (_, _, ln) in enumerate(h2s) if ln.strip() == "## Arsip"), len(h2s))
    normal_line_nos = [lno for _, lno, _ in h2s[:arsip_h2_pos]]
    misplaced_line_nos = [lno for _, lno, _ in h2s[arsip_h2_pos + 1 :]] if arsip_h2_pos < len(h2s) else []

    for entry, lno in zip(entries, normal_line_nos):
        nonblank = _entry_nonblank_lines(entry)
        heading = nonblank[0] if nonblank else "## <empty>"
        if len(nonblank) > MAX_ENTRY_LINES:
            warnings.append(
                f"WARN ANCHOR_ENTRY_LENGTH {rel}:{lno} {heading} lines={len(nonblank)} max={MAX_ENTRY_LINES}"
            )

    for entry, lno in zip(misplaced, misplaced_line_nos):
        nonblank = _entry_nonblank_lines(entry)
        heading = nonblank[0] if nonblank else "## <empty>"
        warnings.append(f"WARN ANCHOR_MISPLACED_AFTER_ARSIP {rel}:{lno} {heading}")
        if len(nonblank) > MAX_ENTRY_LINES:
            warnings.append(
                f"WARN ANCHOR_ENTRY_LENGTH {rel}:{lno} {heading} lines={len(nonblank)} max={MAX_ENTRY_LINES}"
            )
    return warnings


def check_archives(root: Path, anchor: Path) -> None:
    _, _, block, _ = split_anchor_full(anchor.read_text(encoding="utf-8"))
    for line in block.splitlines():
        match = ARCHIVE_ROW.match(line)
        if not match:
            continue
        path = root / ".agents" / match.group(1)
        if path.is_symlink() or not path.is_file():
            raise StoreError("BROKEN_ARCHIVE_LINK", anchor, str(path))
        if hashlib.sha256(path.read_bytes()).hexdigest() != match.group(3):
            raise StoreError("ARCHIVE_CHECKSUM_MISMATCH", path, match.group(3))


def _condense_entry(entry: str, archive_rel_posix: str, anchor_slug: str, *, anchor_name: str = "") -> str:
    """Condense an oversized (>MAX_ENTRY_LINES) entry to <= MAX_ENTRY_LINES lines outside any code fence.

    Prioritizes `- Current position:` for Context.md and actionable `- Lesson` / rule lines for Lessons.md.
    """
    nonblank = _entry_nonblank_lines(entry)
    if len(nonblank) <= MAX_ENTRY_LINES:
        return entry
    heading = nonblank[0]
    safe_body: list[str] = []
    in_fence = False
    fence_char = ""
    fence_len = 0
    for ln in nonblank[1:]:
        fm = _FENCE_RE.match(ln)
        if fm:
            marker = fm.group(1)
            if not in_fence:
                in_fence, fence_char, fence_len = True, marker[0], len(marker)
            elif marker[0] == fence_char and len(marker) >= fence_len and not ln[fm.end() :].strip():
                in_fence, fence_char, fence_len = False, "", 0
            continue
        if in_fence:
            continue
        safe_body.append(ln)
    if not safe_body:
        safe_body = ["- Summary: Condensed code/structured entry; see archive for full text."]

    max_body = MAX_ENTRY_LINES - 2  # 2 lines (heading + 2 body + archive link = 4)
    if len(safe_body) <= max_body:
        kept_body = safe_body
    elif anchor_name.lower() == "context":
        pos_line = next((ln for ln in safe_body if ln.lower().startswith("- current position:")), None)
        what_line = next((ln for ln in safe_body if ln.lower().startswith("- what happened:")), None)
        if pos_line is not None:
            first = what_line if (what_line is not None and what_line != pos_line) else next((ln for ln in safe_body if ln != pos_line), safe_body[0])
            kept_body = [first, pos_line] if first != pos_line else [pos_line]
        else:
            kept_body = safe_body[:max_body]
    elif anchor_name.lower() == "lessons":
        rule_line = next((ln for ln in safe_body if ln.lower().startswith("- lesson")), None) or safe_body[0]
        why_line = next((ln for ln in safe_body if ln != rule_line and ln.lower().startswith("- why:")), None)
        second = why_line if why_line is not None else next((ln for ln in safe_body if ln != rule_line), None)
        kept_body = [rule_line, second] if second is not None else [rule_line]
    else:
        kept_body = safe_body[:max_body]

    link_line = f"- Full entry: [archive]({archive_rel_posix}#{anchor_slug})"
    return "\n".join([heading, *kept_body[:max_body], link_line]) + "\n"


def _assign_unique_slugs(entries: list[str]) -> list[str]:
    """Compute globally unique Markdown anchor slugs across all entries (no Alpha/Alpha/Alpha-2 collisions)."""
    used: set[str] = set()
    slugs: list[str] = []
    for entry in entries:
        nonblank = _entry_nonblank_lines(entry)
        first_line = nonblank[0] if nonblank else "## entry"
        base = _heading_slug(first_line)
        candidate = base
        suffix = 2
        while candidate in used:
            candidate = f"{base}-{suffix}"
            suffix += 1
        used.add(candidate)
        slugs.append(candidate)
    return slugs


def _preserve_arsip_footer(archive_block: str, new_row: str | None) -> str:
    """Preserve the entire multiline `## Arsip` footer verbatim and append `new_row` if not already present."""
    norm = _normalize_newlines(archive_block).strip()
    if not norm:
        return f"## Arsip\n\n{new_row}" if new_row else ""
    body = norm[len("## Arsip") :].strip("\n")
    if new_row and new_row not in body.splitlines():
        body = (body.rstrip("\n") + "\n" + new_row) if body.strip() else new_row
    return f"## Arsip\n\n{body.strip()}"


def rotate_one(root: Path, name: str, timestamp: str, *, trim_oversized: bool = False) -> bool:
    path = root / ".agents" / f"{name}.md"
    _assert_no_symlink_chain(root, path)
    snap = _snapshot_file(path, root=root)
    original = path.read_text(encoding="utf-8")
    preamble, normal_entries, archive_block, misplaced = split_anchor_full(original)
    all_entries = normal_entries + misplaced

    over_threshold = len(original.encode("utf-8")) > LIMIT_BYTES or len(all_entries) > LIMIT_ENTRIES
    has_oversized = any(len(_entry_nonblank_lines(e)) > MAX_ENTRY_LINES for e in all_entries)
    has_misplaced = bool(misplaced)

    if not over_threshold and not (trim_oversized and (has_oversized or has_misplaced)):
        return False

    if over_threshold:
        if len(all_entries) <= KEEP_ENTRIES:
            if not (trim_oversized and has_oversized):
                raise StoreError("OVERSIZED_ACTIVE_WINDOW", path, f"{len(all_entries)} entries")
            moved: list[str] = []
            retained_raw = list(all_entries)
        else:
            moved, retained_raw = all_entries[:-KEEP_ENTRIES], all_entries[-KEEP_ENTRIES:]
    else:
        moved = []
        retained_raw = list(all_entries)

    oversized_retained_indices = [
        idx
        for idx, e in enumerate(retained_raw)
        if len(_entry_nonblank_lines(e)) > MAX_ENTRY_LINES
    ]

    kind = name.lower()
    archive = root / ".agents/archive" / kind / f"{name}.{timestamp}.md"
    _assert_no_symlink_chain(root, archive)
    relative_posix = archive.relative_to(root / ".agents").as_posix()

    archived_entries = list(moved) + [retained_raw[idx] for idx in oversized_retained_indices]
    need_archive = bool(archived_entries)

    if need_archive:
        archive_slugs = _assign_unique_slugs(archived_entries)
        slug_for_retained: dict[int, str] = {}
        offset = len(moved)
        for pos, ret_idx in enumerate(oversized_retained_indices):
            slug_for_retained[ret_idx] = archive_slugs[offset + pos]
        retained = [
            _condense_entry(e, relative_posix, slug_for_retained[idx], anchor_name=name)
            if idx in slug_for_retained
            else e
            for idx, e in enumerate(retained_raw)
        ]
        # Render archive entries with explicit <a id="..."></a> targets matching every globally unique slug
        rendered_archive_entries = [
            f'<a id="{slug}"></a>\n{entry.rstrip()}'
            for slug, entry in zip(archive_slugs, archived_entries)
        ]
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

{chr(10).join(rendered_archive_entries).rstrip()}
"""
        digest = hashlib.sha256(archive_text.encode("utf-8")).hexdigest()
        row = f"- [[{relative_posix}|{name} {timestamp}]] — {len(archived_entries)} entries; SHA-256 `{digest}`"
        new_block = _preserve_arsip_footer(archive_block, row)
        parent_text = preamble + "\n" + "\n".join(retained).rstrip() + "\n\n" + new_block + "\n"
    else:
        retained = list(retained_raw)
        new_block = _preserve_arsip_footer(archive_block, None)
        if new_block:
            parent_text = preamble + "\n" + "\n".join(retained).rstrip() + "\n\n" + new_block + "\n"
        else:
            parent_text = preamble + "\n" + "\n".join(retained).rstrip() + "\n"

    if len(parent_text.encode("utf-8")) > LIMIT_BYTES:
        raise StoreError("OVERSIZED_ACTIVE_WINDOW", path, f"newest {len(retained)} entries exceed 64 KiB")

    if need_archive:
        published_digest, created_new = publish_no_clobber(archive, archive_text, root=root)
        arch_st = os.lstat(archive)
        arch_id = (arch_st.st_dev, arch_st.st_ino)
        parent_replaced = False
        try:
            if hashlib.sha256(archive.read_bytes()).hexdigest() != published_digest:
                raise StoreError("ARCHIVE_CHECKSUM_MISMATCH", archive, published_digest)
            atomic_write(path, parent_text, expected_snapshot=snap, check_snapshot=True, root=root)
            parent_replaced = True
        except BaseException:
            # HIGH 2: NEVER unlink archive on unknown/unreadable parent state; unlink ONLY when
            # parent is proven byte-identical to pre-write snapshot AND archive identity is owned.
            if created_new and not parent_replaced and snap is not None:
                try:
                    live_bytes = path.read_bytes()
                    live_arch_st = os.lstat(archive)
                    if (
                        hashlib.sha256(live_bytes).hexdigest() == snap[0]
                        and (live_arch_st.st_dev, live_arch_st.st_ino) == arch_id
                        and hashlib.sha256(archive.read_bytes()).hexdigest() == published_digest
                    ):
                        archive.unlink(missing_ok=True)
                except OSError:
                    pass
            raise
    else:
        atomic_write(path, parent_text, expected_snapshot=snap, check_snapshot=True, root=root)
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


RUNS_KEEP = 10
PREVIEWS_KEEP = 30


def check_memory_hygiene(root: Path) -> list[str]:
    """Flag non-fact subdirectories or non-fact files under `.agents/memory/`.

    Durable memory holds only regular fact `*.md` files and `.gitkeep`.
    """
    mem_dir = root / ".agents" / "memory"
    if not mem_dir.exists() and not mem_dir.is_symlink():
        return []
    if mem_dir.is_symlink() or not mem_dir.is_dir():
        return ["WARN MEMORY_NON_FACT_SUBDIR .agents/memory must be a regular non-symlink directory"]
    warnings: list[str] = []
    for entry in sorted(mem_dir.iterdir(), key=lambda p: p.name):
        if entry.name == ".gitkeep" and entry.is_file() and not entry.is_symlink():
            continue
        if entry.is_symlink():
            warnings.append(f"WARN MEMORY_NON_FACT_SUBDIR .agents/memory/{entry.name} symlink entry forbidden in durable memory")
        elif entry.is_dir():
            warnings.append(f"WARN MEMORY_NON_FACT_SUBDIR .agents/memory/{entry.name} non-fact directory in durable memory")
        elif entry.suffix != ".md":
            warnings.append(f"WARN MEMORY_NON_FACT_SUBDIR .agents/memory/{entry.name} non-markdown file in durable memory")
    return warnings


VALID_TERMINAL_FLAG_BYTES = frozenset({b"DONE\n", b"BLOCKED\n", b"ABANDONED\n"})


def _is_valid_terminal_flag(run_dir: Path) -> bool:
    """Validate exact closure-gate.py terminal.flag bytes (DONE\\n|BLOCKED\\n|ABANDONED\\n) with non-symlink monitor parent."""
    monitor_dir = run_dir / "monitor"
    if monitor_dir.is_symlink() or not monitor_dir.is_dir():
        return False
    flag_path = monitor_dir / "terminal.flag"
    if flag_path.is_symlink() or not flag_path.is_file():
        return False
    try:
        raw = flag_path.read_bytes()
    except OSError:
        return False
    return raw in VALID_TERMINAL_FLAG_BYTES


def _legacy_pane_run_has_active_or_unverifiable_ref(entry: Path, active_run_names: set[str]) -> bool:
    """Return True unless affirmative zero-reference metadata proves the legacy dir is inactive.

    Missing/incomplete/unreadable metadata, symlinks, locks, pins, or active run references
    are treated as ineligible/unknown (fail closed).
    """
    if (entry / "PINNED").exists() or (entry / ".spawn.lock").exists():
        return True
    if entry.name in active_run_names:
        return True

    verified_any_metadata = False
    for meta_name in ("roster.json", "pane-map.md", "run.env"):
        meta_path = entry / meta_name
        if meta_path.is_symlink():
            return True
        if not meta_path.exists():
            continue
        if not meta_path.is_file():
            return True
        try:
            content = meta_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return True
        if meta_name == "roster.json":
            try:
                data = json.loads(content)
            except json.JSONDecodeError:
                return True
            if not isinstance(data, dict):
                return True
            pref = data.get("prefix")
            brains = data.get("brains")
            if not isinstance(pref, str) or not pref.strip():
                return True
            if not isinstance(brains, list) or not brains:
                return True
            if not all(isinstance(b, dict) and isinstance(b.get("id"), str) and b["id"].strip() for b in brains):
                return True
            if pref in active_run_names:
                return True
            verified_any_metadata = True
        elif meta_name == "run.env":
            seen_keys: dict[str, list[str]] = {}
            for raw_ln in content.splitlines():
                ln = raw_ln.strip()
                if not ln or ln.startswith("#") or "=" not in ln:
                    continue
                k, v = ln.split("=", 1)
                k = k.strip()
                v = v.strip()
                if k in ("RUN_ID", "CWD", "PREFIX"):
                    seen_keys.setdefault(k, []).append(v)
            # Reject duplicate/conflicting identity keys or empty identity values
            if any(len(vals) > 1 or any(not v for v in vals) for vals in seen_keys.values()):
                return True
            if "RUN_ID" not in seen_keys and "CWD" not in seen_keys:
                return True
            for key in ("PREFIX", "RUN_ID"):
                for val in seen_keys.get(key, []):
                    if val in active_run_names:
                        return True
            verified_any_metadata = True
        elif meta_name == "pane-map.md":
            if "| Brain |" not in content:
                return True
            header_cols: int | None = None
            data_rows: list[str] = []
            for ln in content.splitlines():
                s = ln.strip()
                if not s.startswith("|"):
                    continue
                if header_cols is None:
                    if not s.endswith("|"):
                        return True
                    cells = [c.strip() for c in s.strip("|").split("|")]
                    if cells and cells[0] == "Brain" and all(bool(c) for c in cells):
                        header_cols = len(cells)
                    continue
                if not s.endswith("|"):
                    return True
                cells = [c.strip() for c in s.strip("|").split("|")]
                if cells and all(set(c) <= {"-", ":", " "} for c in cells if c) and any("-" in c for c in cells):
                    continue
                # Reject incomplete rows missing any header column or containing empty cells
                if len(cells) != header_cols or not all(bool(c) for c in cells):
                    return True
                data_rows.append(cells[0])
            if header_cols is None or not data_rows:
                return True
            for active in active_run_names:
                if any(b == active or b.startswith(f"{active}-") for b in data_rows):
                    return True
            verified_any_metadata = True

    # Affirmative zero-reference evidence required: absent metadata => unknown => ineligible
    return not verified_any_metadata


def check_retention_hygiene(root: Path) -> list[dict]:
    """Separate read-only retention check for runtime/ephemeral directories.

    NEVER shares `ARCHIVE_LOCATIONS` with `compact-archive` or `prune-archive`.
    Performs zero filesystem mutations.
    """
    findings: list[dict] = []

    # 1. .agents/sessions/runs/ — keep newest RUNS_KEEP completed runs (verified terminal.flag)
    runs_dir = root / ".agents" / "sessions" / "runs"
    if runs_dir.is_symlink():
        findings.append({"location": "sessions/runs", "action": "symlink-refused", "eligible_count": 0, "oldest_identifiers": [".agents/sessions/runs"]})
    elif runs_dir.is_dir():
        completed: list[tuple[int, str]] = []
        for entry in sorted(runs_dir.iterdir(), key=lambda p: p.name):
            if entry.name.startswith(".") or entry.is_symlink() or not entry.is_dir():
                continue
            if (entry / "PINNED").exists() or (entry / "monitor" / "PINNED").exists():
                continue
            if not _is_valid_terminal_flag(entry):
                continue
            flag = entry / "monitor" / "terminal.flag"
            completed.append((flag.stat().st_mtime_ns, entry.name))
        completed.sort(key=lambda item: (item[0], item[1]))
        if len(completed) > RUNS_KEEP:
            eligible = [name for _, name in completed[: len(completed) - RUNS_KEEP]]
            findings.append({
                "location": "sessions/runs",
                "action": "review-cleanup",
                "eligible_count": len(eligible),
                "oldest_identifiers": eligible[:5],
            })

    # 2. .agents/previews/ — keep newest PREVIEWS_KEEP *.html files (protect style.css, pins, symlinks)
    previews_dir = root / ".agents" / "previews"
    if previews_dir.is_symlink():
        findings.append({"location": "previews", "action": "symlink-refused", "eligible_count": 0, "oldest_identifiers": [".agents/previews"]})
    elif previews_dir.is_dir():
        pinned_names: set[str] = set()
        pin_manifest = previews_dir / "PINNED"
        if pin_manifest.is_file() and not pin_manifest.is_symlink():
            pinned_names = {ln.strip() for ln in pin_manifest.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.strip().startswith("#")}
        html_items: list[tuple[int, str]] = []
        for entry in sorted(previews_dir.iterdir(), key=lambda p: p.name):
            if entry.name.startswith(".") or entry.name == "style.css" or entry.is_symlink() or not entry.is_file():
                continue
            if entry.suffix.lower() != ".html":
                continue
            if entry.name in pinned_names or (previews_dir / f"{entry.name}.pinned").exists():
                continue
            html_items.append((entry.stat().st_mtime_ns, entry.name))
        html_items.sort(key=lambda item: (item[0], item[1]))
        if len(html_items) > PREVIEWS_KEEP:
            eligible = [name for _, name in html_items[: len(html_items) - PREVIEWS_KEEP]]
            findings.append({
                "location": "previews",
                "action": "review-cleanup",
                "eligible_count": len(eligible),
                "oldest_identifiers": eligible[:5],
            })

    # 3. .agents/pane-runs/ — legacy dirs reported only after verifying zero active/unverifiable references
    pane_runs_dir = root / ".agents" / "pane-runs"
    if pane_runs_dir.is_symlink():
        findings.append({"location": "pane-runs", "action": "symlink-refused", "eligible_count": 0, "oldest_identifiers": [".agents/pane-runs"]})
    elif pane_runs_dir.is_dir():
        active_run_names: set[str] = set()
        if runs_dir.is_dir() and not runs_dir.is_symlink():
            for r_entry in runs_dir.iterdir():
                if r_entry.is_dir() and not r_entry.is_symlink() and not _is_valid_terminal_flag(r_entry):
                    active_run_names.add(r_entry.name)
        legacy_eligible: list[str] = []
        for entry in sorted(pane_runs_dir.iterdir(), key=lambda p: p.name):
            if entry.name.startswith(".") or entry.is_symlink() or not entry.is_dir():
                continue
            if _legacy_pane_run_has_active_or_unverifiable_ref(entry, active_run_names):
                continue
            legacy_eligible.append(entry.name)
        if legacy_eligible:
            findings.append({
                "location": "pane-runs",
                "action": "review-retire",
                "eligible_count": len(legacy_eligible),
                "oldest_identifiers": legacy_eligible[:5],
            })

    return findings


def command_check_retention(root: Path) -> None:
    findings = check_retention(root)
    hygiene = check_retention_hygiene(root)
    if not findings and not hygiene:
        print("OK check-retention")
        return
    for finding in findings:
        ids = ", ".join(finding["oldest_identifiers"])
        print(f"RETENTION {finding['location']} {finding['action']} eligible={finding['eligible_count']} oldest=[{ids}]")
    for item in hygiene:
        ids = ", ".join(item["oldest_identifiers"])
        print(f"RETENTION_HYGIENE {item['location']} {item['action']} eligible={item['eligible_count']} oldest=[{ids}]")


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
    when_body = ""
    for pos, (start_idx, sec_name) in enumerate(h2_indices):
        end_idx = h2_indices[pos + 1][0] if pos + 1 < len(h2_indices) else len(body_lines)
        sec_body = "\n".join(body_lines[start_idx + 1 : end_idx]).strip()
        if not sec_body:
            raise StoreError("INVALID_INCIDENT_BODY", path, f"empty {sec_name} section")
        if sec_name == "WHEN":
            when_body = sec_body

    raw_occ = [m.group(1).strip() for m in OCCURRENCE_LINE_RE.finditer(when_body)]
    if len(raw_occ) > 1:
        raise StoreError("AMBIGUOUS_OCCURRENCE_REF", path, f"multiple Occurrence: lines in ## WHEN ({len(raw_occ)})")
    if len(raw_occ) == 1 and not raw_occ[0]:
        raise StoreError("INVALID_OCCURRENCE_REF", path, "empty Occurrence: reference in ## WHEN")
    # Recurrence: lines log later events of the same rule; any count is allowed, but each needs a
    # value and each value is unique within the record (one event is logged once).
    # They never feed occurrence_ref, so they never take part in INCIDENT_DUPLICATE_OCCURRENCE.
    raw_rec = [m.group(1).strip() for m in RECURRENCE_LINE_RE.finditer(when_body)]
    if any(not value for value in raw_rec):
        raise StoreError("INVALID_RECURRENCE_REF", path, "empty Recurrence: reference in ## WHEN")
    seen_rec: set[str] = set()
    for value in raw_rec:
        if value in seen_rec:
            raise StoreError("DUPLICATE_RECURRENCE_REF", path, f"Recurrence: {value!r} appears more than once in ## WHEN")
        seen_rec.add(value)
    occ_ref = raw_occ[0] if raw_occ else ""
    return expected_id, status, h1s[0], occ_ref, tclass, frozenset(meta.keys())


INERT_DUPLICATE_KEY_WHITELIST = frozenset({"id", "status", "trigger_class"})


@dataclass(frozen=True)
class IncidentRecordInfo:
    path: Path
    status: str
    occurrence_ref: str
    trigger_class: str
    location: str  # "active", "closed", "archive"
    frontmatter_keys: frozenset[str] = INERT_DUPLICATE_KEY_WHITELIST


def _scan_incidents(
    root: Path,
) -> tuple[list[tuple[str, str, str]], dict[str, list[tuple[str, str, str]]], dict[str, IncidentRecordInfo], list[str]]:
    """Scan flat .agents/incidents/, 1-level session subdirs, closed/, and archive/.

    Mirrors `.agents/hooks/incident-gate.py:309-310,324-367` narrow historical inert
    duplicate exception: tolerates ONLY 1 non-archive + 1 archived copy when BOTH are
    strictly verified `rule_only` with exact 3-key frontmatter (`id`, `status`,
    `trigger_class`) and archive status is `closed|archived`, emitting a warning
    without rewriting; every other duplicate remains fatal.
    """
    inc_dir = root / ".agents" / "incidents"
    if inc_dir.is_symlink() or (inc_dir.exists() and not inc_dir.is_dir()):
        raise StoreError("INVALID_INCIDENTS_DIR", inc_dir, "must be a real directory")

    seen_ids: dict[str, IncidentRecordInfo] = {}
    active_rows: list[tuple[str, str, str]] = []
    session_rows: dict[str, list[tuple[str, str, str]]] = {}
    scan_warnings: list[str] = []
    seen_archive_dups: set[str] = set()

    if inc_dir.is_dir():
        for entry in sorted(inc_dir.iterdir(), key=lambda p: p.name):
            if entry.is_symlink():
                if INCIDENT_CANDIDATE_RE.match(entry.name) or entry.name in {"archive", "closed"}:
                    raise StoreError("SYMLINK_INCIDENT", entry, "incident paths must not be symlinks")
                continue
            if entry.is_file():
                if not INCIDENT_CANDIDATE_RE.match(entry.name):
                    continue
                rec_id, status, title, occ_ref, tclass, fm_keys = _parse_incident_record(entry)
                if rec_id in seen_ids:
                    raise StoreError("DUPLICATE_INCIDENT_ID", entry, rec_id)
                seen_ids[rec_id] = IncidentRecordInfo(entry, status, occ_ref, tclass, "active", fm_keys)
                if status == "active":
                    active_rows.append((rec_id, f"incidents/{entry.name}", title))
            elif entry.is_dir() and entry.name not in {"archive", "closed"} and not entry.name.startswith("."):
                sub_active: list[tuple[str, str, str]] = []
                found_any = False
                for sub_entry in sorted(entry.iterdir(), key=lambda p: p.name):
                    if not INCIDENT_CANDIDATE_RE.match(sub_entry.name):
                        continue
                    found_any = True
                    rec_id, status, title, occ_ref, tclass, fm_keys = _parse_incident_record(sub_entry)
                    if rec_id in seen_ids:
                        raise StoreError("DUPLICATE_INCIDENT_ID", sub_entry, rec_id)
                    seen_ids[rec_id] = IncidentRecordInfo(sub_entry, status, occ_ref, tclass, "active", fm_keys)
                    if status == "active":
                        active_rows.append((rec_id, f"incidents/{entry.name}/{sub_entry.name}", title))
                        sub_active.append((rec_id, sub_entry.name, title))
                if found_any:
                    sub_active.sort(key=lambda row: row[0])
                    session_rows[entry.name] = sub_active

        for non_active_dir_name, err_code in (("closed", "INVALID_INCIDENTS_CLOSED"), ("archive", "INVALID_INCIDENTS_ARCHIVE")):
            sub_dir = inc_dir / non_active_dir_name
            if sub_dir.is_symlink() or (sub_dir.exists() and not sub_dir.is_dir()):
                raise StoreError(err_code, sub_dir, "must be a real directory")
            if sub_dir.is_dir():
                for entry in sorted(sub_dir.iterdir(), key=lambda p: p.name):
                    if not INCIDENT_CANDIDATE_RE.match(entry.name):
                        continue
                    rec_id, status, _title, occ_ref, tclass, fm_keys = _parse_incident_record(entry)
                    if status == "active":
                        raise StoreError("ACTIVE_INCIDENT_IN_ARCHIVE", entry, rec_id)
                    if rec_id in seen_ids:
                        existing = seen_ids[rec_id]
                        # Mirror incident-gate.py:309-310,324-367 exact 3-key whitelist on both members
                        if (
                            non_active_dir_name == "archive"
                            and existing.location == "active"
                            and existing.trigger_class == "rule_only"
                            and tclass == "rule_only"
                            and existing.frontmatter_keys == INERT_DUPLICATE_KEY_WHITELIST
                            and fm_keys == INERT_DUPLICATE_KEY_WHITELIST
                            and status in {"closed", "archived"}
                            and rec_id not in seen_archive_dups
                        ):
                            seen_archive_dups.add(rec_id)
                            scan_warnings.append(
                                f"WARN INCIDENT_DUPLICATE_INERT_ARCHIVE {rec_id} "
                                f"active={existing.path.relative_to(root).as_posix()} archive={entry.relative_to(root).as_posix()}"
                            )
                            continue
                        raise StoreError("DUPLICATE_INCIDENT_ID", entry, rec_id)
                    seen_ids[rec_id] = IncidentRecordInfo(entry, status, occ_ref, tclass, non_active_dir_name, fm_keys)

    active_rows.sort(key=lambda row: row[0])
    return active_rows, session_rows, seen_ids, scan_warnings


def _render_session_index(session_name: str, rows: list[tuple[str, str, str]]) -> str:
    header = f"# Incidents — {session_name}\n\n## Active incidents\n\n"
    if not rows:
        return header + "No active incidents.\n"
    body = "\n".join(f"- [{rec_id}]({fname}) {title}" for rec_id, fname, title in rows)
    return header + body + "\n"


def render_incidents_index(root: Path) -> str:
    """Validate all active, session-subdir, closed, and archived INC-NNNN-*.md records and render .agents/Incidents.md."""
    active_rows, _session_rows, _seen_ids, _warnings = _scan_incidents(root)
    header = "# Incidents\n\n## Active incidents\n\n"
    if not active_rows:
        return header + "No active incidents.\n"
    body = "\n".join(f"- [{rec_id}]({rel_path}) {title}" for rec_id, rel_path, title in active_rows)
    return header + body + "\n"


def check_lessons_incident_pointers(root: Path) -> list[str]:
    """Validate canonical `Lessons.md` -> `INC-NNNN` pointers across active and archived lessons.

    - Validates each pointer against scanned canonical ID + exact path (rejecting
      wrong-session paths and unregistered files outside the incident registry).
    - Restricts relocation fallback strictly to real `closed/` or `archive/` moves.
    - Reports missing pointers for occurrence-tagged active incidents even when `Lessons.md` is absent.
    - Deduplicates retained condensed entries whose verbatim backup sits in `.agents/archive/lessons/`.
    - Flags duplicate occurrence_ref collisions across distinct active records.
    """
    inc_dir = root / ".agents" / "incidents"
    inc_index = root / ".agents" / "Incidents.md"
    lessons_path = root / ".agents" / "Lessons.md"
    if not inc_dir.is_dir() and not inc_index.is_file():
        return []

    _active_rows, _session_rows, seen_ids, _scan_warnings = _scan_incidents(root)
    warnings: list[str] = []

    # Check duplicate occurrence_ref across distinct active incidents
    occ_to_ids: dict[str, list[str]] = {}
    for inc_id, info in sorted(seen_ids.items()):
        if info.status == "active" and info.occurrence_ref:
            occ_to_ids.setdefault(info.occurrence_ref, []).append(inc_id)
    for occ_ref, ids in sorted(occ_to_ids.items()):
        if len(ids) > 1:
            warnings.append(f"WARN INCIDENT_DUPLICATE_OCCURRENCE occurrence={occ_ref!r} ids=[{', '.join(ids)}]")

    sources: list[tuple[Path, str, bool]] = []
    if lessons_path.is_file() and not lessons_path.is_symlink():
        sources.append((lessons_path, ".agents/Lessons.md", False))
    arch_lessons = root / ".agents" / "archive" / "lessons"
    if arch_lessons.is_dir() and not arch_lessons.is_symlink():
        for arch_file in sorted(arch_lessons.glob("*.md")):
            if not arch_file.is_symlink() and arch_file.is_file():
                sources.append((arch_file, arch_file.relative_to(root).as_posix(), True))

    # MED 2: Track retained entries in Lessons.md that link to a specific archive fragment AND
    # carry a canonical INC-NNNN pointer, so backup suppression requires exact (archive_file, fragment, inc_id).
    retained_archive_backup_ids: set[tuple[str, str, str]] = set()
    if lessons_path.is_file() and not lessons_path.is_symlink():
        _, retained_entries, _, _ = split_anchor_full(lessons_path.read_text(encoding="utf-8"))
        for entry in retained_entries:
            entry_inc_ids = {
                m_inc.group(1)
                for ln in _normalize_newlines(entry).split("\n")
                for m_inc in [CANONICAL_LESSON_INC_RE.match(ln.strip())]
                if m_inc
            }
            if not entry_inc_ids:
                continue
            for m_link in re.finditer(r"\[archive\]\((archive/lessons/[^)#]+\.md)#([^)]+)\)", entry):
                arch_rel, frag = f".agents/{m_link.group(1)}", m_link.group(2)
                for eid in entry_inc_ids:
                    retained_archive_backup_ids.add((arch_rel, frag, eid))

    pointer_locations: dict[str, list[tuple[str, int]]] = {}
    for src_path, rel_src, is_archived_lesson in sources:
        norm = _normalize_newlines(src_path.read_text(encoding="utf-8"))
        current_anchor_id = ""
        for lno, line in enumerate(norm.split("\n"), 1):
            am = re.match(r'^<a\s+id="([^"]+)"></a>\s*$', line.strip())
            if am:
                current_anchor_id = am.group(1)
                continue
            m = CANONICAL_LESSON_INC_RE.match(line.strip())
            if not m:
                continue
            inc_id, target_rel = m.group(1), m.group(3)
            # Suppress ONLY when exact (archive_file, fragment, inc_id) matches a retained condensed pointer
            if is_archived_lesson and current_anchor_id and (rel_src, current_anchor_id, inc_id) in retained_archive_backup_ids:
                continue
            pointer_locations.setdefault(inc_id, []).append((rel_src, lno))

            if inc_id not in seen_ids:
                warnings.append(
                    f"WARN LESSONS_DANGLING_INCIDENT_POINTER {rel_src}:{lno} {inc_id} unregistered target={target_rel}"
                )
                continue

            info = seen_ids[inc_id]
            canonical_resolved = info.path.resolve()
            target_resolved = (src_path.parent / target_rel).resolve()

            # Exact path match against scanned canonical record
            path_valid = (target_resolved == canonical_resolved) and canonical_resolved.is_file()

            # Allow relocation fallback ONLY if the canonical record actually moved to closed/ or archive/
            # (or if an archived lesson still holds the pre-rotation relative path `incidents/...` to the exact canonical record)
            if not path_valid and info.location in ("closed", "archive"):
                path_valid = (
                    Path(target_rel).name == info.path.name
                    and (target_rel.startswith("incidents/") or (is_archived_lesson and target_rel.startswith("../../incidents/")))
                )
            if not path_valid and is_archived_lesson and target_rel.startswith("incidents/"):
                # Pre-rotation Lessons.md entry moved verbatim into .agents/archive/lessons/
                pre_rot_resolved = (root / ".agents" / target_rel).resolve()
                path_valid = pre_rot_resolved == canonical_resolved

            if not path_valid:
                warnings.append(
                    f"WARN LESSONS_DANGLING_INCIDENT_POINTER {rel_src}:{lno} {inc_id} target={target_rel} expected={info.path.relative_to(root).as_posix()}"
                )

    for inc_id, locs in sorted(pointer_locations.items()):
        if len(locs) > 1:
            loc_str = ", ".join(f"{r}:{ln}" for r, ln in locs)
            warnings.append(f"WARN LESSONS_DUPLICATE_INCIDENT_POINTER {inc_id} locations=[{loc_str}]")

    for inc_id, info in sorted(seen_ids.items()):
        if info.status == "active" and info.occurrence_ref and inc_id not in pointer_locations:
            rel_rec = info.path.relative_to(root).as_posix()
            warnings.append(f"WARN LESSONS_MISSING_INCIDENT_POINTER {rel_rec} {inc_id} missing canonical Lessons.md pointer")

    return warnings


def command_refresh_incidents(root: Path) -> list[str]:
    with governance_lock(root):
        active_rows, session_rows, _seen_ids, scan_warnings = _scan_incidents(root)
        header = "# Incidents\n\n## Active incidents\n\n"
        if not active_rows:
            expected = header + "No active incidents.\n"
        else:
            body = "\n".join(f"- [{rec_id}]({rel_path}) {title}" for rec_id, rel_path, title in active_rows)
            expected = header + body + "\n"
        for session_name, rows in sorted(session_rows.items()):
            session_index = root / ".agents" / "incidents" / session_name / "INDEX.md"
            snap_s = _snapshot_file(session_index, root=root)
            atomic_write(
                session_index,
                _render_session_index(session_name, rows),
                expected_snapshot=snap_s,
                check_snapshot=True,
                root=root,
            )
        root_index = root / ".agents" / "Incidents.md"
        snap_r = _snapshot_file(root_index, root=root)
        atomic_write(root_index, expected, expected_snapshot=snap_r, check_snapshot=True, root=root)
        return scan_warnings


def command_check_incidents(root: Path) -> list[str]:
    active_rows, session_rows, _seen_ids, scan_warnings = _scan_incidents(root)
    header = "# Incidents\n\n## Active incidents\n\n"
    if not active_rows:
        expected = header + "No active incidents.\n"
    else:
        body = "\n".join(f"- [{rec_id}]({rel_path}) {title}" for rec_id, rel_path, title in active_rows)
        expected = header + body + "\n"
    index_path = root / ".agents" / "Incidents.md"
    if not index_path.is_file() or index_path.is_symlink():
        raise StoreError("MISSING_INCIDENTS_INDEX", index_path, "run refresh-incidents")
    if index_path.read_text(encoding="utf-8-sig") != expected:
        raise StoreError("STALE_INCIDENTS_INDEX", index_path, "run refresh-incidents")
    for session_name, rows in sorted(session_rows.items()):
        session_index = root / ".agents" / "incidents" / session_name / "INDEX.md"
        expected_session = _render_session_index(session_name, rows)
        if not session_index.is_file() or session_index.is_symlink():
            raise StoreError("MISSING_SESSION_INCIDENTS_INDEX", session_index, "run refresh-incidents")
        if session_index.read_text(encoding="utf-8-sig") != expected_session:
            raise StoreError("STALE_SESSION_INCIDENTS_INDEX", session_index, "run refresh-incidents")
    return scan_warnings + check_lessons_incident_pointers(root)


@dataclass(frozen=True)
class DebtRecord:
    debt_id: str
    numeric_id: int
    fields: dict[str, str]
    raw_block: str
    line_no: int


def _parse_debt_records_strict(path: Path, *, require_ledger_header: bool = False) -> tuple[dict[str, object], list[DebtRecord], str]:
    """Strict parser for `.agents/Debt.md` or `.agents/archive/debt/DEBT-nnnn.md`.

    Returns (meta, records, raw_preamble_before_first_h2) so unrecognized frontmatter
    and preamble content are preserved verbatim on rewrite.
    """
    if path.is_symlink() or not path.is_file():
        raise StoreError("INVALID_DEBT_FILE", path, "must be a regular non-symlink file")
    try:
        text = _normalize_newlines(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as exc:
        raise StoreError("UNREADABLE_DEBT_FILE", path, str(exc)) from exc
    meta, _ = parse_frontmatter(path)
    lines = text.split("\n")
    close_idx = lines.index("---", 1)
    body_start_line = close_idx + 2
    body_lines = lines[close_idx + 1 :]
    if require_ledger_header:
        if str(meta.get("type", "")) != "debt-ledger":
            raise StoreError("INVALID_DEBT_LEDGER", path, f"expected frontmatter type 'debt-ledger', got {meta.get('type')!r}")
        if str(meta.get("status", "")) != "active":
            raise StoreError("INVALID_DEBT_LEDGER", path, f"expected frontmatter status 'active', got {meta.get('status')!r}")
        h1_lines = [ln.strip() for ln in body_lines if ln.startswith("# ") and not ln.startswith("## ")]
        if len(h1_lines) != 1 or h1_lines[0] != "# Engineering Debt":
            raise StoreError("INVALID_DEBT_LEDGER", path, "expected single H1 '# Engineering Debt'")

    h2_positions = [
        (idx, body_start_line + idx, ln)
        for idx, ln in enumerate(body_lines)
        if ln.startswith("## ")
    ]
    preamble_end_idx = close_idx + 1 + (h2_positions[0][0] if h2_positions else len(body_lines))
    raw_preamble = "\n".join(lines[:preamble_end_idx]).rstrip("\n")

    records: list[DebtRecord] = []
    seen: set[str] = set()
    for pos, (start_idx, line_no, heading) in enumerate(h2_positions):
        end_idx = h2_positions[pos + 1][0] if pos + 1 < len(h2_positions) else len(body_lines)
        m = DEBT_HEADING_RE.fullmatch(heading.strip())
        if not m:
            raise StoreError("INVALID_DEBT_HEADING", path, f"line {line_no}: {heading!r}")
        debt_id, digits = m.group(1), m.group(2)
        if digits == "0000":
            raise StoreError("INVALID_DEBT_ID", path, f"line {line_no}: {debt_id} is out of range")
        if debt_id in seen:
            raise StoreError("DUPLICATE_DEBT_ID", path, f"line {line_no}: {debt_id}")
        seen.add(debt_id)
        nonblank = [
            (body_start_line + i, body_lines[i])
            for i in range(start_idx + 1, end_idx)
            if body_lines[i].strip()
        ]
        if len(nonblank) != len(DEBT_FIELDS):
            raise StoreError("INVALID_DEBT_SCHEMA", path, f"{debt_id}: expected {len(DEBT_FIELDS)} fields, got {len(nonblank)}")
        fields: dict[str, str] = {}
        for expected_key, (flno, fline) in zip(DEBT_FIELDS, nonblank):
            prefix = f"- {expected_key}: "
            if not fline.startswith(prefix):
                raise StoreError("INVALID_DEBT_SCHEMA", path, f"line {flno}: {debt_id} expected '{expected_key}'")
            val = fline[len(prefix) :].strip()
            if not val:
                raise StoreError("INVALID_DEBT_SCHEMA", path, f"line {flno}: {debt_id} empty '{expected_key}'")
            fields[expected_key] = val
        st = fields["status"]
        if st not in DEBT_STATUSES:
            raise StoreError("INVALID_DEBT_STATUS", path, f"{debt_id}: {st!r}")
        if fields["origin"] not in DEBT_ORIGINS:
            raise StoreError("INVALID_DEBT_ORIGIN", path, f"{debt_id}: {fields['origin']!r}")
        if not MARKDOWN_LINK_RE.search(fields["source_evidence"]):
            raise StoreError("INVALID_DEBT_EVIDENCE", path, f"{debt_id}: source_evidence must include Markdown link(s)")
        if st in ("open", "unblocked") and fields["resolved_by"] != "none":
            raise StoreError("INVALID_DEBT_RESOLVED_BY", path, f"{debt_id}: status '{st}' requires resolved_by: none")
        if st in ("resolved", "dropped") and (not fields["resolved_by"] or fields["resolved_by"] == "none"):
            raise StoreError("INVALID_DEBT_RESOLVED_BY", path, f"{debt_id}: terminal status '{st}' requires resolved_by evidence")
        raw_block = "\n".join(body_lines[start_idx:end_idx]).rstrip()
        records.append(DebtRecord(debt_id, int(digits), fields, raw_block, line_no))
    return meta, records, raw_preamble


def _scan_debt_archive(root: Path) -> dict[str, tuple[Path, DebtRecord, dict[str, object]]]:
    """Scan `.agents/archive/debt/DEBT-*.md` fail-closed on symlinks, mismatches, duplicates, or non-terminal status."""
    arch_dir = root / ".agents" / "archive" / "debt"
    if not arch_dir.exists() and not arch_dir.is_symlink():
        return {}
    _assert_no_symlink_chain(root, arch_dir)
    if not arch_dir.is_dir():
        raise StoreError("INVALID_DEBT_ARCHIVE_DIR", arch_dir, "must be a real directory")
    archived: dict[str, tuple[Path, DebtRecord, dict[str, object]]] = {}
    for entry in sorted(arch_dir.iterdir(), key=lambda p: p.name):
        if entry.name.startswith("."):
            continue
        if entry.is_symlink():
            raise StoreError("SYMLINK_FORBIDDEN", entry, "archived debt record must not be a symlink")
        if entry.name == "INDEX.md":
            if not entry.is_file():
                raise StoreError("INVALID_DEBT_ARCHIVE_INDEX", entry, "INDEX.md must be a regular file")
            continue
        m = DEBT_ARCHIVE_FILENAME_RE.fullmatch(entry.name)
        if not m:
            raise StoreError("INVALID_DEBT_ARCHIVE_FILENAME", entry, "expected DEBT-nnnn.md")
        expected_id, digits = m.group(1), m.group(2)
        if digits == "0000":
            raise StoreError("INVALID_DEBT_ID", entry, "DEBT-0000 is forbidden")
        meta, recs, _ = _parse_debt_records_strict(entry)
        if str(meta.get("type", "")) != "debt-archive":
            raise StoreError("INVALID_DEBT_ARCHIVE_TYPE", entry, f"expected type 'debt-archive', got {meta.get('type')!r}")
        if len(recs) != 1 or recs[0].debt_id != expected_id:
            raise StoreError("DEBT_ARCHIVE_ID_MISMATCH", entry, f"expected single {expected_id} record")
        rec = recs[0]
        if rec.fields["status"] not in ("resolved", "dropped"):
            raise StoreError("NON_TERMINAL_ARCHIVED_DEBT", entry, f"{expected_id} has status {rec.fields['status']!r}")
        if expected_id in archived:
            raise StoreError("DUPLICATE_DEBT_ID", entry, expected_id)
        archived[expected_id] = (entry, rec, meta)
    return archived


def next_debt_id(root: Path) -> str:
    """Allocate the next monotonic `DEBT-nnnn` across `.agents/Debt.md` and `.agents/archive/debt/`."""
    archived = _scan_debt_archive(root)
    max_num = max((rec.numeric_id for _, rec, _ in archived.values()), default=0)
    debt_path = root / ".agents" / "Debt.md"
    if debt_path.exists() or debt_path.is_symlink():
        _assert_no_symlink_chain(root, debt_path)
        _meta, active_recs, _ = _parse_debt_records_strict(debt_path, require_ledger_header=True)
        for rec in active_recs:
            if rec.debt_id in archived:
                raise StoreError("DUPLICATE_DEBT_ID", debt_path, f"{rec.debt_id} already exists in archive")
            if rec.numeric_id > max_num:
                max_num = rec.numeric_id
    if max_num >= 9999:
        raise StoreError("DEBT_ID_EXHAUSTED", root / ".agents/Debt.md", "DEBT-9999 reached; cannot allocate next ID")
    return f"DEBT-{max_num + 1:04d}"


_MD_LINK_FULL_RE = re.compile(r"(\[[^\]]*\])\(([^)]+)\)")


def _markdown_heading_slugs(md_path: Path) -> set[str]:
    """Extract all valid Markdown heading anchor slugs (and explicit `<a id="...">` anchors) from a Markdown file."""
    text = _normalize_newlines(md_path.read_text(encoding="utf-8"))
    slugs: set[str] = set()
    counts: dict[str, int] = {}
    fence_char = ""
    fence_len = 0
    for line in text.split("\n"):
        fm = _FENCE_RE.match(line)
        if fm:
            marker = fm.group(1)
            if not fence_char:
                fence_char, fence_len = marker[0], len(marker)
            elif marker[0] == fence_char and len(marker) >= fence_len and not line[fm.end() :].strip():
                fence_char, fence_len = "", 0
            continue
        if fence_char:
            continue
        for am in re.finditer(r'<a\s+id="([^"]+)"', line):
            slugs.add(am.group(1).lower())
        hm = re.match(r"^#{1,6}\s+(.+?)\s*$", line)
        if hm:
            raw = hm.group(1)
            cleaned = "".join(ch.lower() if (ch.isalnum() or ch in (" ", "-")) else "" for ch in raw)
            base = re.sub(r"\s+", "-", cleaned).strip("-")
            if base:
                seen = counts.get(base, 0) + 1
                counts[base] = seen
                slugs.add(base if seen == 1 else f"{base}-{seen}")
    return slugs


def _rebase_debt_link_field(
    value: str,
    root: Path,
    *,
    archived_ids: set[str],
    active_ids: set[str],
) -> str:
    """Rebase relative links from `.agents/` depth to `.agents/archive/debt/` depth.

    Preserves `https://`/`http://` URLs, resolves unique legacy `handoff/archived/<basename>`
    targets with provenance, verifies actual Markdown heading fragments (rejecting missing
    fragments), and resolves fragment-only/cross-debt links via stable ID lookup.
    """
    agents_dir = (root / ".agents").resolve()
    arch_dir = (root / ".agents" / "archive" / "debt").resolve()
    real_root = root.resolve()

    def _replace(match: re.Match[str]) -> str:
        label_bracket, target = match.group(1), match.group(2).strip()
        if target.startswith(("https://", "http://", "mailto:")):
            return match.group(0)

        path_part, sep, frag = target.partition("#")
        # Fragment-only (#debt-nnnn) or cross-debt (Debt.md#debt-nnnn) or archive/debt/DEBT-nnnn.md
        if not path_part or path_part in ("Debt.md", "./Debt.md"):
            frag_match = DEBT_FRAGMENT_RE.fullmatch(frag) if frag else None
            if frag_match:
                ref_id = f"DEBT-{frag_match.group(2)}"
                if ref_id in archived_ids:
                    return f"{label_bracket}(./{ref_id}.md#{ref_id.lower()})"
                if ref_id in active_ids:
                    return f"{label_bracket}(INDEX.md#{ref_id.lower()})"
                raise StoreError("UNRESOLVED_DEBT_LINK", root / ".agents/Debt.md", f"unknown debt target {target!r}")
            if path_part in ("Debt.md", "./Debt.md") and not frag:
                return f"{label_bracket}(../../Debt.md)"
            raise StoreError("UNRESOLVED_DEBT_LINK", root / ".agents/Debt.md", f"unverifiable fragment link {target!r}")

        candidate = (agents_dir / path_part).resolve()
        try:
            candidate.relative_to(real_root)
        except ValueError as exc:
            raise StoreError("UNSAFE_DEBT_LINK", root / ".agents/Debt.md", f"link escapes vault root: {target!r}") from exc

        suffix = f"#{frag}" if sep else ""
        if candidate.exists():
            if sep and candidate.is_file() and candidate.suffix.lower() == ".md":
                valid_slugs = _markdown_heading_slugs(candidate)
                if frag.lower() not in valid_slugs:
                    raise StoreError(
                        "UNRESOLVED_ARCHIVE_FRAGMENT",
                        root / ".agents/Debt.md",
                        f"fragment #{frag} not found in {path_part}",
                    )
            rebased = Path(os.path.relpath(candidate, arch_dir)).as_posix()
            return f"{label_bracket}({rebased}{suffix})"

        # Legacy archived handoff resolution: ../handoff/<basename> -> handoff/archived/<basename>
        norm_rel = Path(path_part).as_posix()
        if norm_rel.startswith("../handoff/") and "/" not in norm_rel[len("../handoff/") :]:
            basename = norm_rel[len("../handoff/") :]
            handoff_arch = root / "handoff" / "archived"
            if handoff_arch.is_dir() and not handoff_arch.is_symlink():
                matches = [
                    p for p in handoff_arch.iterdir()
                    if p.is_file() and not p.is_symlink() and p.name == basename
                ]
                if len(matches) == 1:
                    if sep and matches[0].suffix.lower() == ".md":
                        if frag.lower() not in _markdown_heading_slugs(matches[0]):
                            raise StoreError(
                                "UNRESOLVED_ARCHIVE_FRAGMENT",
                                root / ".agents/Debt.md",
                                f"fragment #{frag} not found in {matches[0].name}",
                            )
                    rebased = Path(os.path.relpath(matches[0].resolve(), arch_dir)).as_posix()
                    return f"{label_bracket}({rebased}{suffix}) (archived from `{norm_rel}`)"
                if len(matches) > 1:
                    raise StoreError("AMBIGUOUS_ARCHIVE_LINK", root / ".agents/Debt.md", f"multiple archived matches for {norm_rel}")

        raise StoreError("UNRESOLVED_ARCHIVE_LINK", root / ".agents/Debt.md", f"missing target for link {target!r}")

    return _MD_LINK_FULL_RE.sub(_replace, value)


def _render_archived_debt_file(rec: DebtRecord, rebased_source: str, rebased_resolved: str, date_str: str, updated_str: str | None = None) -> str:
    upd = updated_str or date_str
    return (
        "---\n"
        f"title: {rec.debt_id} Archive\n"
        f"date: {date_str}\n"
        f"updated: {upd}\n"
        "type: debt-archive\n"
        "status: active\n"
        "tags:\n"
        "  - governance\n"
        "  - debt\n"
        "  - archive\n"
        "---\n\n"
        f"# {rec.debt_id}\n\n"
        f"## {rec.debt_id}\n"
        f"- status: {rec.fields['status']}\n"
        f"- origin: {rec.fields['origin']}\n"
        f"- summary: {rec.fields['summary']}\n"
        f"- unblock_condition: {rec.fields['unblock_condition']}\n"
        f"- source_evidence: {rebased_source}\n"
        f"- resolved_by: {rebased_resolved}\n"
    )


def _rebase_active_debt_block(raw_block: str, archived_ids: set[str]) -> str:
    """Update cross-debt links in retained active Debt.md blocks when their target has been archived."""
    def _replace(match: re.Match[str]) -> str:
        label_bracket, target = match.group(1), match.group(2).strip()
        if target.startswith(("https://", "http://", "mailto:")):
            return match.group(0)
        path_part, _sep, frag = target.partition("#")
        if not path_part or path_part in ("Debt.md", "./Debt.md"):
            frag_match = DEBT_FRAGMENT_RE.fullmatch(frag) if frag else None
            if frag_match:
                ref_id = f"DEBT-{frag_match.group(2)}"
                if ref_id in archived_ids:
                    return f"{label_bracket}(archive/debt/{ref_id}.md#{ref_id.lower()})"
        return match.group(0)

    return _MD_LINK_FULL_RE.sub(_replace, raw_block)


def _render_debt_archive_index(archived_ids: set[str], active_ids: set[str], today: str) -> str:
    """Render `.agents/archive/debt/INDEX.md` with durable `<a id="debt-nnnn"></a>` redirect anchors."""
    all_ids = sorted(archived_ids | active_ids)
    lines = [
        "---",
        "title: Debt Archive Index",
        f"date: {today}",
        f"updated: {today}",
        "type: debt-archive-index",
        "status: active",
        "tags:",
        "  - governance",
        "  - debt",
        "  - archive",
        "---",
        "",
        "# Debt Archive Index",
        "",
    ]
    for debt_id in all_ids:
        slug = debt_id.lower()
        if debt_id in archived_ids:
            lines.append(f'- <a id="{slug}"></a>[{debt_id}]({debt_id}.md#{slug}) (archived)')
        else:
            lines.append(f'- <a id="{slug}"></a>[{debt_id}](../../Debt.md#{slug}) (active)')
    return "\n".join(lines) + "\n"


def _render_active_debt_ledger(
    raw_preamble: str,
    active_records: list[DebtRecord],
    today: str,
    *,
    archived_ids: set[str] | None = None,
) -> str:
    """Preserve original frontmatter fields and preamble verbatim while updating `updated:` and rewriting active blocks."""
    lines = _normalize_newlines(raw_preamble).split("\n")
    close_idx = lines.index("---", 1)
    fm_lines = lines[1:close_idx]
    new_fm = []
    updated_set = False
    for ln in fm_lines:
        if ln.startswith("updated:"):
            new_fm.append(f"updated: {today}")
            updated_set = True
        else:
            new_fm.append(ln)
    if not updated_set:
        new_fm.append(f"updated: {today}")
    preamble_out = "\n".join(["---", *new_fm, "---", *lines[close_idx + 1 :]]).rstrip("\n") + "\n"
    if not active_records:
        return preamble_out
    arch_set = archived_ids or set()
    blocks = "\n\n".join(_rebase_active_debt_block(rec.raw_block, arch_set) for rec in active_records)
    return preamble_out + "\n" + blocks + "\n"


def _plan_archive_debt(root: Path) -> tuple[list[tuple[Path, str, str, bool]], str, str]:
    """Read, validate, rebase, and plan debt archival. Caller must hold governance_lock for mutations."""
    debt_path = root / ".agents" / "Debt.md"
    _assert_no_symlink_chain(root, debt_path)
    archived_existing = _scan_debt_archive(root)
    _meta, records, raw_preamble = _parse_debt_records_strict(debt_path, require_ledger_header=True)

    terminal = [r for r in records if r.fields["status"] in ("resolved", "dropped")]
    active = [r for r in records if r.fields["status"] in ("open", "unblocked")]
    # Active (non-terminal) duplicate against archive always fails closed
    for rec in active:
        if rec.debt_id in archived_existing:
            raise StoreError("DUPLICATE_DEBT_ID", debt_path, f"{rec.debt_id} already exists in archive")

    if not terminal:
        return [], "", ""

    future_archived_ids = set(archived_existing.keys()) | {r.debt_id for r in terminal}
    future_active_ids = {r.debt_id for r in active}
    today = date.today().isoformat()

    planned: list[tuple[Path, str, str, bool]] = []
    for rec in terminal:
        rebased_src = _rebase_debt_link_field(
            rec.fields["source_evidence"], root, archived_ids=future_archived_ids, active_ids=future_active_ids
        )
        rebased_res = _rebase_debt_link_field(
            rec.fields["resolved_by"], root, archived_ids=future_archived_ids, active_ids=future_active_ids
        )
        dest = root / ".agents" / "archive" / "debt" / f"{rec.debt_id}.md"
        if rec.debt_id in archived_existing:
            # HIGH 2: Allow resuming an interrupted archive ONLY if existing archive matches canonical payload
            existing_path, _existing_rec, existing_meta = archived_existing[rec.debt_id]
            existing_date = str(existing_meta.get("date", today))
            existing_upd = str(existing_meta.get("updated", existing_date))
            expected_existing = _render_archived_debt_file(rec, rebased_src, rebased_res, existing_date, existing_upd)
            if _normalize_newlines(existing_path.read_text(encoding="utf-8")) != expected_existing:
                raise StoreError("ARCHIVE_COLLISION", existing_path, f"divergent archived record for {rec.debt_id}")
            planned.append((dest, expected_existing, rec.debt_id, True))
        else:
            content = _render_archived_debt_file(rec, rebased_src, rebased_res, today)
            planned.append((dest, content, rec.debt_id, False))

    new_ledger = _render_active_debt_ledger(raw_preamble, active, today, archived_ids=future_archived_ids)
    new_index = _render_debt_archive_index(future_archived_ids, future_active_ids, today)
    return planned, new_ledger, new_index


def command_archive_debt(root: Path, *, dry_run: bool = False) -> list[str]:
    """Archive resolved/dropped records from `.agents/Debt.md` into `.agents/archive/debt/DEBT-nnnn.md`.

    Sterile absent-ledger is a zero-mutation exit 0 no-op (no lock file created).
    `--dry-run` performs full validation and rebasing read-only without lock.
    Mutating runs perform ALL read, scan, validation, planning, snapshot, and publication
    strictly inside `governance_lock(root)`.
    """
    debt_path = root / ".agents" / "Debt.md"
    if not debt_path.exists() and not debt_path.is_symlink():
        return []
    if dry_run:
        planned, _new_ledger, _new_index = _plan_archive_debt(root)
        return [debt_id for _, _, debt_id, _ in planned]

    with governance_lock(root):
        if not debt_path.exists() and not debt_path.is_symlink():
            return []
        snap = _snapshot_file(debt_path, root=root)
        planned, new_ledger, new_index = _plan_archive_debt(root)
        if not planned:
            return []
        arch_dir = root / ".agents" / "archive" / "debt"
        _assert_no_symlink_chain(root, arch_dir)
        arch_dir.mkdir(parents=True, exist_ok=True)
        index_path = arch_dir / "INDEX.md"
        _assert_no_symlink_chain(root, index_path)
        published_new: list[tuple[Path, str, tuple[int, int]]] = []
        index_write_started = False
        parent_replaced = False
        try:
            for dest, content, _debt_id, is_resume in planned:
                if is_resume:
                    continue
                digest, created_new = publish_no_clobber(dest, content, root=root)
                if hashlib.sha256(dest.read_bytes()).hexdigest() != digest:
                    raise StoreError("ARCHIVE_CHECKSUM_MISMATCH", dest, digest)
                if created_new:
                    dst_st = os.lstat(dest)
                    published_new.append((dest, digest, (dst_st.st_dev, dst_st.st_ino)))
            index_write_started = True
            atomic_write(index_path, new_index, root=root)
            atomic_write(debt_path, new_ledger, expected_snapshot=snap, check_snapshot=True, root=root)
            parent_replaced = True
        except BaseException:
            # HIGH 2 & MED 3: NEVER unlink archives once INDEX.md might have committed (or on unknown/unreadable
            # parent state) so prior immutable references through INDEX.md never dangle and exact resume works.
            if not parent_replaced and not index_write_started and snap is not None and published_new:
                try:
                    live_bytes = debt_path.read_bytes()
                    if hashlib.sha256(live_bytes).hexdigest() == snap[0]:
                        for created_path, expected_digest, expected_id in published_new:
                            try:
                                cur_st = os.lstat(created_path)
                                if (
                                    (cur_st.st_dev, cur_st.st_ino) == expected_id
                                    and hashlib.sha256(created_path.read_bytes()).hexdigest() == expected_digest
                                ):
                                    created_path.unlink(missing_ok=True)
                            except OSError:
                                pass
                except OSError:
                    pass
            raise
    return [debt_id for _, _, debt_id, _ in planned]


def resolve_debt_id_target(root: Path, debt_id: str) -> Path | None:
    """Durable cross-debt ID resolver across active `.agents/Debt.md` and `.agents/archive/debt/DEBT-nnnn.md`.

    Returns the existing file holding `## <debt_id>` (active ledger or immutable archive),
    or None if the ID does not exist in either location.
    """
    m = DEBT_FRAGMENT_RE.fullmatch(debt_id.strip())
    if not m:
        return None
    canonical_id = f"DEBT-{m.group(2)}"
    arch_file = root / ".agents" / "archive" / "debt" / f"{canonical_id}.md"
    if arch_file.is_file() and not arch_file.is_symlink():
        if f"## {canonical_id}" in arch_file.read_text(encoding="utf-8"):
            return arch_file
    debt_path = root / ".agents" / "Debt.md"
    if debt_path.is_file() and not debt_path.is_symlink():
        if f"## {canonical_id}" in debt_path.read_text(encoding="utf-8"):
            return debt_path
    return None


def _validate_debt_cross_links(root: Path, src_path: Path, rel_src: str, rec_id: str, line_no: int, field_val: str) -> list[str]:
    """Validate literal stored cross-debt links (`INDEX.md#debt-nnnn`, `./DEBT-nnnn.md#debt-nnnn`, `Debt.md#debt-nnnn`)."""
    warnings: list[str] = []
    real_root = root.resolve()
    for m in _MD_LINK_FULL_RE.finditer(field_val):
        target = m.group(2).strip()
        if target.startswith(("https://", "http://", "mailto:")):
            continue
        path_part, _sep, frag = target.partition("#")
        frag_match = DEBT_FRAGMENT_RE.fullmatch(frag) if frag else None
        is_debt_ref = (
            frag_match is not None
            and (
                not path_part
                or Path(path_part).name in ("Debt.md", "INDEX.md", f"DEBT-{frag_match.group(2)}.md")
            )
        )
        if is_debt_ref and frag_match is not None:
            resolved = src_path if not path_part else (src_path.parent / path_part).resolve()
            try:
                resolved.relative_to(real_root)
            except ValueError:
                warnings.append(f"WARN DEBT {rel_src}:{line_no} {rec_id} cross-debt link escapes vault: {target!r}")
                continue
            if not resolved.is_file() or resolved.is_symlink():
                warnings.append(f"WARN DEBT {rel_src}:{line_no} {rec_id} unresolved cross-debt link {target!r}")
            elif frag.lower() not in _markdown_heading_slugs(resolved):
                warnings.append(f"WARN DEBT {rel_src}:{line_no} {rec_id} missing anchor/heading fragment #{frag} in {resolved.name}")
    return warnings


def check_debt_advisory(root: Path) -> list[str]:
    """Advisory-only schema validator for `.agents/Debt.md` and `.agents/archive/debt/`.

    Silently skips when absent. Never modifies the ledger, never fetches links,
    and returns warning strings without failing continuity store checks.
    """
    debt_path = root / ".agents" / "Debt.md"
    arch_dir = root / ".agents" / "archive" / "debt"
    has_ledger = debt_path.exists() or debt_path.is_symlink()
    has_arch = arch_dir.exists() or arch_dir.is_symlink()
    if not has_ledger and not has_arch:
        return []

    warnings: list[str] = []
    seen_ids: set[str] = set()

    if has_ledger:
        rel = ".agents/Debt.md"
        if debt_path.is_symlink() or not debt_path.is_file():
            warnings.append(f"WARN DEBT {rel}:1 debt ledger must be a regular non-symlink file")
        else:
            try:
                text = debt_path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError) as exc:
                warnings.append(f"WARN DEBT {rel}:1 unreadable UTF-8 debt ledger ({exc})")
                text = ""

            if text:
                lines = _normalize_newlines(text).split("\n")
                if not lines or lines[0] != "---":
                    warnings.append(f"WARN DEBT {rel}:1 missing opening frontmatter delimiter")
                elif "---" not in lines[1:]:
                    warnings.append(f"WARN DEBT {rel}:1 missing closing frontmatter delimiter")
                else:
                    close_idx = lines.index("---", 1)
                    meta: dict[str, object] | None = None
                    try:
                        meta, _ = parse_frontmatter(debt_path)
                    except (StoreError, AssertionError, AttributeError, ValueError) as exc:
                        detail = exc.detail if isinstance(exc, StoreError) else (str(exc) or type(exc).__name__)
                        warnings.append(f"WARN DEBT {rel}:1 invalid frontmatter ({detail})")
                    if meta is not None:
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

                        body_start_line = close_idx + 2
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

    if has_arch:
        if arch_dir.is_symlink() or not arch_dir.is_dir():
            warnings.append("WARN DEBT .agents/archive/debt:1 archive directory must be a regular non-symlink directory")
        else:
            for entry in sorted(arch_dir.iterdir(), key=lambda p: p.name):
                if entry.name.startswith("."):
                    continue
                rel_a = f".agents/archive/debt/{entry.name}"
                if entry.is_symlink():
                    warnings.append(f"WARN DEBT {rel_a}:1 archived debt record must not be a symlink")
                    continue
                if entry.name == "INDEX.md":
                    if not entry.is_file():
                        warnings.append(f"WARN DEBT {rel_a}:1 INDEX.md must be a regular file")
                    else:
                        try:
                            idx_lines = _normalize_newlines(entry.read_text(encoding="utf-8")).split("\n")
                        except (OSError, UnicodeDecodeError) as exc:
                            warnings.append(f"WARN DEBT {rel_a}:1 unreadable INDEX.md ({exc})")
                        else:
                            idx_entry_re = re.compile(
                                r'^- <a id="(debt-([0-9]{4}))"></a>\[(DEBT-[0-9]{4})\]\(([^)]+)\) \((active|archived)\)$',
                                re.ASCII,
                            )
                            real_root = root.resolve()
                            for idx_lno, idx_ln in enumerate(idx_lines, 1):
                                if not (idx_ln.startswith("- ") or "](" in idx_ln):
                                    continue
                                im = idx_entry_re.fullmatch(idx_ln)
                                if not im:
                                    warnings.append(f"WARN DEBT {rel_a}:{idx_lno} malformed INDEX.md entry")
                                    continue
                                anchor_slug, digits, label, target, kind = im.groups()
                                expected_id = f"DEBT-{digits}"
                                expected_target = (
                                    f"../../Debt.md#{anchor_slug}" if kind == "active" else f"{expected_id}.md#{anchor_slug}"
                                )
                                if label != expected_id or target != expected_target:
                                    warnings.append(
                                        f"WARN DEBT {rel_a}:{idx_lno} {expected_id} mismatched INDEX.md target {target!r} (expected {expected_target!r})"
                                    )
                                    continue
                                path_part, _sep, frag = target.partition("#")
                                resolved = (entry.parent / path_part).resolve()
                                try:
                                    resolved.relative_to(real_root)
                                except ValueError:
                                    warnings.append(f"WARN DEBT {rel_a}:{idx_lno} {expected_id} INDEX.md target escapes vault: {target!r}")
                                    continue
                                if not resolved.is_file() or resolved.is_symlink():
                                    warnings.append(f"WARN DEBT {rel_a}:{idx_lno} {expected_id} unresolved cross-debt link {target!r}")
                                elif frag.lower() not in _markdown_heading_slugs(resolved):
                                    warnings.append(f"WARN DEBT {rel_a}:{idx_lno} {expected_id} missing anchor/heading fragment #{frag} in {resolved.name}")
                    continue
                m = DEBT_ARCHIVE_FILENAME_RE.fullmatch(entry.name)
                if not m:
                    warnings.append(f"WARN DEBT {rel_a}:1 invalid archived debt filename (expected DEBT-nnnn.md)")
                    continue
                expected_id, digits = m.group(1), m.group(2)
                if digits == "0000":
                    warnings.append(f"WARN DEBT {rel_a}:1 invalid debt id {expected_id}")
                    continue
                try:
                    arch_meta, arch_recs, _ = _parse_debt_records_strict(entry)
                except StoreError as exc:
                    warnings.append(f"WARN DEBT {rel_a}:1 {exc.code} ({exc.detail})")
                    continue
                if str(arch_meta.get("type", "")) != "debt-archive":
                    warnings.append(f"WARN DEBT {rel_a}:1 expected type 'debt-archive', got {arch_meta.get('type')!r}")
                if len(arch_recs) != 1 or arch_recs[0].debt_id != expected_id:
                    warnings.append(f"WARN DEBT {rel_a}:1 archived file must contain single matching {expected_id} record")
                    continue
                rec = arch_recs[0]
                if rec.fields["status"] not in ("resolved", "dropped"):
                    warnings.append(
                        f"WARN DEBT {rel_a}:{rec.line_no} archived debt {expected_id} has non-terminal status {rec.fields['status']!r}"
                    )
                if expected_id in seen_ids:
                    warnings.append(f"WARN DEBT {rel_a}:{rec.line_no} duplicate debt id {expected_id} across active and archive")
                seen_ids.add(expected_id)
                warnings.extend(_validate_debt_cross_links(root, entry, rel_a, expected_id, rec.line_no, rec.fields["source_evidence"]))
                warnings.extend(_validate_debt_cross_links(root, entry, rel_a, expected_id, rec.line_no, rec.fields["resolved_by"]))

    if has_ledger and debt_path.is_file() and not debt_path.is_symlink():
        try:
            _, active_recs_for_links, _ = _parse_debt_records_strict(debt_path)
        except StoreError:
            active_recs_for_links = []
        for rec in active_recs_for_links:
            warnings.extend(_validate_debt_cross_links(root, debt_path, ".agents/Debt.md", rec.debt_id, rec.line_no, rec.fields["source_evidence"]))
            warnings.extend(_validate_debt_cross_links(root, debt_path, ".agents/Debt.md", rec.debt_id, rec.line_no, rec.fields["resolved_by"]))

    return warnings


def command_check(root: Path, *, strict_entry_length: bool = False) -> None:
    facts = load_facts(root)
    validate_facts(facts, root)
    verify_memory_index(root, facts)
    anchor_warnings: list[str] = []
    for name in ("Context", "Lessons"):
        path = root / ".agents" / f"{name}.md"
        data, _ = parse_frontmatter(path)
        missing = sorted(field for field in ANCHOR_FIELDS if not data.get(field))
        if missing:
            raise StoreError("MISSING_ANCHOR_FIELD", path, ",".join(missing))
        _, entries, _arsip, misplaced = split_anchor_full(path.read_text(encoding="utf-8"))
        if len(path.read_bytes()) > LIMIT_BYTES and len(entries) + len(misplaced) <= KEEP_ENTRIES:
            raise StoreError("OVERSIZED_ACTIVE_WINDOW", path, f"{len(entries) + len(misplaced)} entries")
        check_archives(root, path)
        anchor_warnings.extend(check_anchor_hygiene(root, name))
    for warning in anchor_warnings:
        print(warning)
    if strict_entry_length and anchor_warnings:
        raise StoreError("ANCHOR_ENTRY_LENGTH", root / ".agents", f"{len(anchor_warnings)} anchor hygiene violation(s)")

    # Run incident checks only when the optional incident store exists
    if (root / ".agents" / "incidents").exists() or (root / ".agents" / "Incidents.md").exists():
        for warning in command_check_incidents(root):
            print(warning)

    for warning in check_memory_hygiene(root):
        print(warning)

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
            "archive-debt",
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
    parser.add_argument("--dry-run", action="store_true", help="preview archive-debt without mutating files or creating lock")
    parser.add_argument("--trim-oversized", action="store_true", help="with rotate-anchors, archive and condense >4-line entries even below size threshold")
    parser.add_argument("--strict-entry-length", action="store_true", help="with check, fail non-zero on >4-line or post-## Arsip anchor entries")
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
            for warning in command_refresh_incidents(root):
                print(warning)
            print(f"OK {args.command}")
            return 0
        if args.command == "check-incidents":
            for warning in command_check_incidents(root):
                print(warning)
            print(f"OK {args.command}")
            return 0
        if args.command == "archive-debt":
            archived_ids = command_archive_debt(root, dry_run=args.dry_run)
            if args.dry_run:
                label = ", ".join(archived_ids) if archived_ids else "none"
                print(f"DRY_RUN archive-debt eligible=[{label}]")
            print(f"OK {args.command}")
            return 0
        if args.command == "refresh-memory":
            with governance_lock(root):
                facts = load_facts(root)
                validate_facts(facts, root)
                mem_path = root / ".agents/Memory.md"
                snap = _snapshot_file(mem_path, root=root)
                atomic_write(mem_path, memory_text(root, facts), expected_snapshot=snap, check_snapshot=True, root=root)
            print(f"OK {args.command}")
            return 0
        facts = load_facts(root)
        validate_facts(facts, root)
        if args.command == "rotate-anchors":
            with governance_lock(root):
                rotate_one(root, "Context", args.timestamp, trim_oversized=args.trim_oversized)
                rotate_one(root, "Lessons", args.timestamp, trim_oversized=args.trim_oversized)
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
            command_check(root, strict_entry_length=args.strict_entry_length)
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
