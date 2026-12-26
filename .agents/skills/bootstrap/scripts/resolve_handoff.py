#!/usr/bin/env python3
"""Resolve the newest validated handoff pair for a project root."""

from __future__ import annotations

import argparse
import json
import re
import shlex
import shutil
import subprocess
import sys
from datetime import date, time as clock_time
from pathlib import Path


PROMPT_RE = re.compile(r"^INITIAL-PROMPT-([A-Za-z0-9][A-Za-z0-9._-]*)\.txt$")
HANDOFF_RE = re.compile(r"^HANDOFF-([A-Za-z0-9][A-Za-z0-9._-]*)\.md$")
PAIRED_HANDOFF_RE = re.compile(
    r"^Paired handoff:[ \t]+(handoff/HANDOFF-[A-Za-z0-9][A-Za-z0-9._-]*\.md)[ \t]*$",
    re.MULTILINE,
)
PAIRED_HANDOFF_LABEL_RE = re.compile(r"^Paired handoff:", re.MULTILINE)
GOAL_RE = re.compile(r"^## Goal\s*$([\s\S]*?)(?=^##\s|\Z)", re.MULTILINE)
GOAL_LABELS = ("Session Goal", "Ultimate Goal", "Linkage")
FRONTMATTER_REQUIRED = ("title", "date", "updated", "type", "status", "tags")
ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
PLAIN_NUMBER_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d+)?|\.\d+)$")
TAG_SCALAR_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]*$")
FRONTMATTER_KEY_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*$")
BOOTSTRAP_RE = re.compile(r"^## Bootstrap Reading.*$([\s\S]*?)(?=^##\s|\Z)", re.MULTILINE)
BACKTICK_RE = re.compile(r"`([^`]+)`")
NEW_SUFFIX_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})--(.+)$")
LEGACY_SUFFIX_RE = re.compile(r"^(.+)-(\d{4}-\d{2}-\d{2})-(\d{6})$")
TERMINAL_STATUSES = frozenset({"completed", "superseded", "archived"})
PRIORITY_RANKS = {"low": 0, "normal": 1, "high": 2}
BRANCH_FIELD_RE = re.compile(r"\*\*Branch:\*\*[ \t]*([^\r\n]*)")
BRANCH_QUOTE_PAIRS = (("`", "`"), ("'", "'"), ("\"", "\""), ("\u2018", "\u2019"), ("\u201c", "\u201d"))
BRANCH_MALFORMED_CHARS = frozenset("()`")


class ResolutionError(Exception):
    pass


def suffix_stamp(suffix: str) -> tuple[str, str | None]:
    """Return (YYYY-MM-DD, HHMMSS or None) for `YYYY-MM-DD--slug` or `<prefix>-YYYY-MM-DD-HHMMSS`."""
    if match := NEW_SUFFIX_RE.fullmatch(suffix):
        day, clock = match.group(1), None
    elif match := LEGACY_SUFFIX_RE.fullmatch(suffix):
        day, clock = match.group(2), match.group(3)
    else:
        raise ResolutionError(
            f"handoff suffix matches neither YYYY-MM-DD--slug nor <prefix>-YYYY-MM-DD-HHMMSS: {suffix}; pass --initial-prompt explicitly"
        )
    try:
        date.fromisoformat(day)
        if clock is not None:
            clock_time(int(clock[:2]), int(clock[2:4]), int(clock[4:]))
    except ValueError as exc:
        raise ResolutionError(f"handoff suffix has an invalid date or time: {suffix}; pass --initial-prompt explicitly") from exc
    return day, clock


def newest_initial_prompt(candidates: list[Path]) -> Path:
    """Pick the chronologically newest prompt; refuse when the newest date cannot be ordered."""
    stamped = [(suffix_stamp(PROMPT_RE.fullmatch(path.name).group(1)), path) for path in candidates]
    stamped.sort(key=lambda item: (item[0][0], item[0][1] or "", item[1].name))
    (top_day, top_clock), top = stamped[-1]
    rivals = [path.name for (day, clock), path in stamped[:-1] if day == top_day and (top_clock is None or clock in (None, top_clock))]
    if rivals:
        names = ", ".join(sorted(rivals + [top.name]))
        raise ResolutionError(f"cannot order handoffs dated {top_day} without HHMMSS: {names}; pass --initial-prompt explicitly")
    return top


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ResolutionError(f"cannot read {path}: {exc}") from exc


def ensure_within_root(root: Path, candidate: Path) -> Path:
    resolved = candidate.resolve()
    try:
        resolved.relative_to(root.resolve())
    except ValueError as exc:
        raise ResolutionError(f"path escapes project root: {candidate}") from exc
    return resolved


def goal_block(text: str, label: str) -> str:
    matches = list(GOAL_RE.finditer(text))
    if not matches:
        raise ResolutionError(f"missing ## Goal block in {label}")
    if len(matches) != 1:
        raise ResolutionError(f"expected exactly one ## Goal block in {label}")
    block = matches[0].group(1).strip().replace("\r\n", "\n")
    if not block:
        raise ResolutionError(f"empty ## Goal block in {label}")
    for field in GOAL_LABELS:
        pattern = re.compile(rf"^- \*\*{re.escape(field)}:\*\*[ \t]+(.+)$", re.MULTILINE)
        values = pattern.findall(block)
        if len(values) != 1 or not values[0].strip():
            raise ResolutionError(f"missing or duplicate {field} in {label}")
    return block


def yaml_text_scalar(raw_value: str) -> str | None:
    value = raw_value.strip()
    if not value or value.startswith("#"):
        return None
    quoted = value[0] in {"\"", "'"}
    if quoted:
        quote = value[0]
        if len(value) < 2 or value[-1] != quote:
            return None
        value = value[1:-1].strip()
        # Accept a deliberately strict YAML quoted-scalar subset: no escapes or nested quote marks.
        if "\\" in value or quote in value:
            return None
    else:
        value = value.split(" #", 1)[0].strip()
        if re.search(r":[ \t]", value):
            return None
    if not value or value.lower() in {"null", "~"}:
        return None
    if not quoted:
        if value[0] in "-?:,[]{}&*!|>%@`" or "\t" in value:
            return None
        if value.lower() in {"true", "false", "yes", "no", "on", "off"}:
            return None
        if PLAIN_NUMBER_RE.fullmatch(value):
            return None
    return value


def valid_tag_scalar(raw_value: str) -> bool:
    value = yaml_text_scalar(raw_value)
    return value is not None and bool(TAG_SCALAR_RE.fullmatch(value))


def valid_inline_tags(raw_value: str) -> bool:
    value = raw_value.strip()
    if not (value.startswith("[") and value.endswith("]")):
        return False
    body = value[1:-1].strip()
    if not body:
        return False
    items = [item.strip() for item in body.split(",")]
    return all(valid_tag_scalar(item) for item in items)


def validate_handoff_frontmatter(text: str, label: str) -> dict[str, str]:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise ResolutionError(f"missing YAML frontmatter in {label}")
    try:
        end = next(index for index, line in enumerate(lines[1:], start=1) if line.strip() == "---")
    except StopIteration as exc:
        raise ResolutionError(f"unclosed YAML frontmatter in {label}") from exc

    values: dict[str, str] = {}
    tag_items: list[str] = []
    invalid_tag_item = False
    active_key: str | None = None
    for raw_line in lines[1:end]:
        if raw_line.startswith((" ", "\t")):
            item = raw_line.strip()
            if not item or item.startswith("#"):
                continue
            if active_key == "tags":
                inline_parent = values.get("tags", "").split(" #", 1)[0].strip()
                if inline_parent or not item.startswith("-") or not valid_tag_scalar(item[1:]):
                    invalid_tag_item = True
                else:
                    tag_items.append(yaml_text_scalar(item[1:]) or "")
                continue
            raise ResolutionError(f"invalid YAML frontmatter in {label}")
        active_key = None
        if not raw_line.strip() or raw_line.lstrip().startswith("#"):
            continue
        if ":" not in raw_line:
            raise ResolutionError(f"invalid YAML frontmatter in {label}")
        key, value = raw_line.split(":", 1)
        key = key.strip()
        if not FRONTMATTER_KEY_RE.fullmatch(key):
            raise ResolutionError(f"invalid YAML frontmatter in {label}")
        if key in values:
            raise ResolutionError(f"duplicate frontmatter property {key} in {label}")
        values[key] = value.strip()
        active_key = key

    missing = [key for key in FRONTMATTER_REQUIRED if key not in values]
    if missing:
        raise ResolutionError(f"missing frontmatter properties in {label}: {', '.join(missing)}")
    priority = "normal"
    if "priority" in values:
        raw_priority = yaml_text_scalar(values["priority"])
        if raw_priority is None or raw_priority.lower() not in PRIORITY_RANKS:
            raise ResolutionError(
                f"invalid priority in {label}: {values['priority']}; expected one of high, normal, low"
            )
        priority = raw_priority.lower()
    for key, raw_value in values.items():
        if key == "priority":
            continue
        if key not in FRONTMATTER_REQUIRED and raw_value and yaml_text_scalar(raw_value) is None:
            raise ResolutionError(f"invalid YAML frontmatter in {label}")
    for key in ("title", "type", "status"):
        if yaml_text_scalar(values[key]) is None:
            raise ResolutionError(f"empty frontmatter property {key} in {label}")
    for key in ("date", "updated"):
        value = yaml_text_scalar(values[key])
        if value is None or not ISO_DATE_RE.fullmatch(value):
            raise ResolutionError(f"invalid {key} in {label}: {values[key]}")
        try:
            date.fromisoformat(value)
        except ValueError as exc:
            raise ResolutionError(f"invalid {key} in {label}: {values[key]}") from exc
    inline_list = valid_inline_tags(values["tags"])
    if invalid_tag_item or (not tag_items and not inline_list):
        raise ResolutionError(f"tags must be a non-empty YAML list in {label}")
    status = (yaml_text_scalar(values["status"]) or "").lower()
    return {"status": status, "priority": priority}


def expected_branch(handoff_text: str, label: str) -> str | None:
    """Return the handoff's exact `**Branch:**` value, or None when absent, empty, `n/a`, or a `<placeholder>`.

    A value opening with a backtick or quote runs to the matching closer on that line, so a
    `|` inside it belongs to the name (Git allows `|`; such names must be wrapped). Otherwise
    the value runs to the next `|` or end of line. Surrounding whitespace and ONE pair of
    surrounding backticks or quotes are removed, nothing else. A value that still carries
    whitespace, `(`, `)`, or a backtick (including text after the closing quote) is
    malformed metadata, never guessed at.
    """
    match = BRANCH_FIELD_RE.search(handoff_text)  # first line carrying **Branch:** wins
    if not match:
        return None  # legacy package without a Branch field
    rest = match.group(1)
    raw = rest.split("|", 1)[0].strip()
    value = raw
    trailing_text = False
    for opener, closer in BRANCH_QUOTE_PAIRS:
        if not rest.startswith(opener):
            continue
        end = rest.find(closer, len(opener))
        if end == -1:
            break  # unclosed quote: keep the pipe-bounded raw value, judged below
        tail = rest[end + len(closer) :].split("|", 1)[0]
        raw = (rest[: end + len(closer)] + tail).strip()
        value = rest[len(opener) : end]
        trailing_text = bool(tail.strip())  # e.g. "`feat/x` (pushed)"
        break
    if not trailing_text and (
        not value or value.lower() == "n/a" or (value.startswith("<") and value.endswith(">"))
    ):
        return None
    if trailing_text or any(char.isspace() or char in BRANCH_MALFORMED_CHARS for char in value):
        raise ResolutionError(
            f"HANDOFF_BRANCH_MALFORMED: {label} has **Branch:** value '{raw}'; "
            "write the exact branch name, or n/a for a detached or branchless session"
        )
    return value


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[str] | None:
    try:
        return subprocess.run(["git", "-C", str(root), *args], text=True, capture_output=True, check=False, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return None


def check_branch(root: Path, handoff_text: str, label: str) -> None:
    """Refuse to resume when the handoff names a branch other than the one checked out."""
    expected = expected_branch(handoff_text, label)
    if expected is None or shutil.which("git") is None:
        return
    inside = _git(root, "rev-parse", "--is-inside-work-tree")
    if inside is None or inside.returncode != 0 or inside.stdout.strip() != "true":
        return  # not a git work tree
    current = _git(root, "branch", "--show-current")
    if current is None or current.returncode != 0:
        return  # git too old or unusable to report the branch
    name = current.stdout.strip()
    if name != expected:
        shown = name or "(detached HEAD)"
        other = _worktree_for_branch(root, expected)
        hint = f"cd {shlex.quote(other)}" if other else f"git checkout {shlex.quote(expected)}"
        raise ResolutionError(
            f"BRANCH_MISMATCH: {label} expects branch '{expected}' but current branch is '{shown}'; recover with: {hint}"
        )


def _worktree_for_branch(root: Path, branch: str) -> str | None:
    """Best effort: path of another worktree that already has `branch` checked out (checkout would fail there)."""
    listing = _git(root, "worktree", "list", "--porcelain")
    if listing is None or listing.returncode != 0:
        return None
    path: str | None = None
    for line in listing.stdout.splitlines():
        if line.startswith("worktree "):
            path = line[len("worktree ") :]
        elif line == f"branch refs/heads/{branch}" and path:
            try:
                return str(Path(path).resolve())
            except (OSError, RuntimeError):
                return path
    return None


def bootstrap_paths(initial_text: str, root: Path) -> list[str]:
    section = BOOTSTRAP_RE.search(initial_text)
    if not section:
        return []
    paths: list[str] = []
    for line in section.group(1).splitlines():
        if "lazy-on-demand" in line.lower() or "optional:" in line.lower():
            continue
        for token in BACKTICK_RE.findall(line):
            candidate = Path(token)
            if candidate.is_absolute() or ".." in candidate.parts:
                raise ResolutionError(f"unsafe bootstrap path: {token}")
            resolved = ensure_within_root(root, root / candidate)
            if token.endswith("/"):
                if not resolved.is_dir():
                    raise ResolutionError(f"missing mandatory bootstrap directory: {token}")
                continue  # safe existing directory shorthand is not returned as a file
            if "/" in token or candidate.suffix:
                resolved = ensure_within_root(root, root / candidate)
                if not resolved.is_file():
                    raise ResolutionError(f"missing mandatory bootstrap file: {token}")
                paths.append(token)
    return list(dict.fromkeys(paths))


def select_initial(root: Path, handoff_dir: Path, initial_prompt: Path | None) -> Path:
    if initial_prompt is None:
        candidates: list[Path] = []
        for path in handoff_dir.iterdir():
            if not path.is_file() or not PROMPT_RE.fullmatch(path.name):
                continue
            ensure_within_root(root, path)
            if path.is_symlink():
                raise ResolutionError(f"initial prompt must not be a symlink: {path}")
            candidates.append(path)
        if not candidates:
            raise ResolutionError("no handoff/INITIAL-PROMPT-*.txt package found")
        return newest_initial_prompt(candidates)

    if initial_prompt.is_absolute() or ".." in initial_prompt.parts:
        raise ResolutionError(f"unsafe initial prompt path: {initial_prompt}")
    initial = root / initial_prompt
    ensure_within_root(root, initial)
    if initial.is_symlink():
        raise ResolutionError(f"initial prompt must not be a symlink: {initial}")
    if initial.parent != handoff_dir or not initial.is_file() or not PROMPT_RE.fullmatch(initial.name):
        raise ResolutionError(f"missing or malformed initial prompt: {initial}")
    return initial


def _inspect_pair(root: Path, handoff_dir: Path, initial: Path) -> dict[str, object]:
    suffix = PROMPT_RE.fullmatch(initial.name).group(1)
    initial_text = read_text(initial)
    explicit = PAIRED_HANDOFF_RE.findall(initial_text)
    labels = PAIRED_HANDOFF_LABEL_RE.findall(initial_text)
    if len(labels) != len(explicit):
        raise ResolutionError("malformed paired handoff field")
    if len(explicit) > 1:
        raise ResolutionError("initial prompt declares more than one paired handoff")
    handoff = root / explicit[0] if explicit else handoff_dir / f"HANDOFF-{suffix}.md"
    ensure_within_root(root, handoff)
    if handoff.is_symlink():
        raise ResolutionError(f"paired handoff must not be a symlink: {handoff}")
    match = HANDOFF_RE.fullmatch(handoff.name)
    if handoff.parent != handoff_dir or not handoff.is_file() or not match:
        raise ResolutionError(f"missing or malformed paired handoff: {handoff}")
    if match.group(1) != suffix:
        raise ResolutionError("paired handoff suffix does not match initial prompt")
    handoff_text = read_text(handoff)
    meta = validate_handoff_frontmatter(handoff_text, str(handoff.relative_to(root)))
    return {
        "initial": initial,
        "handoff": handoff,
        "suffix": suffix,
        "initial_text": initial_text,
        "handoff_text": handoff_text,
        "status": meta["status"],
        "priority": meta["priority"],
    }


def resolve(root: Path, initial_prompt: Path | None = None) -> dict[str, object]:
    root = root.resolve()
    handoff_dir = root / "handoff"
    if not handoff_dir.is_dir():
        raise ResolutionError(f"missing handoff directory: {handoff_dir}")

    if initial_prompt is not None:
        initial = select_initial(root, handoff_dir, initial_prompt)
        selected = _inspect_pair(root, handoff_dir, initial)
        queue: list[dict[str, str]] = []
        completed_pending_archive: list[str] = []
    else:
        candidates: list[Path] = []
        for path in handoff_dir.iterdir():
            if not path.is_file() or not PROMPT_RE.fullmatch(path.name):
                continue
            ensure_within_root(root, path)
            if path.is_symlink():
                raise ResolutionError(f"initial prompt must not be a symlink: {path}")
            candidates.append(path)
        if not candidates:
            raise ResolutionError("no handoff/INITIAL-PROMPT-*.txt package found")

        inspected: list[dict[str, object]] = []
        for cand in candidates:
            suffix = PROMPT_RE.fullmatch(cand.name).group(1)
            day, clock = suffix_stamp(suffix)
            info = _inspect_pair(root, handoff_dir, cand)
            info["day"] = day
            info["clock"] = clock
            inspected.append(info)

        terminal = [item for item in inspected if item["status"] in TERMINAL_STATUSES]
        actionable = [item for item in inspected if item["status"] not in TERMINAL_STATUSES]
        completed_pending_archive = sorted(str(item["suffix"]) for item in terminal)

        if not actionable:
            raise ResolutionError(
                f"no actionable handoff pairs found; terminal pairs pending archive: {', '.join(completed_pending_archive)}"
            )

        actionable.sort(
            key=lambda item: (
                PRIORITY_RANKS[str(item["priority"])],
                str(item["day"]),
                str(item["clock"] or ""),
                Path(item["initial"]).name,
            )
        )
        selected = actionable[-1]
        top_rank = PRIORITY_RANKS[str(selected["priority"])]
        top_day = str(selected["day"])
        top_clock = selected["clock"]
        rivals = [
            Path(item["initial"]).name
            for item in actionable[:-1]
            if PRIORITY_RANKS[str(item["priority"])] == top_rank
            and str(item["day"]) == top_day
            and (top_clock is None or item["clock"] in (None, top_clock))
        ]
        if rivals:
            names = ", ".join(sorted(rivals + [Path(selected["initial"]).name]))
            raise ResolutionError(
                f"cannot order handoffs dated {top_day} with priority {selected['priority']} without HHMMSS: {names}; pass --initial-prompt explicitly"
            )
        queue = [
            {
                "suffix": str(item["suffix"]),
                "status": str(item["status"]),
                "priority": str(item["priority"]),
                "handoff": str(item["handoff"]),
                "initial_prompt": str(item["initial"]),
            }
            for item in reversed(actionable[:-1])
        ]

    initial = Path(selected["initial"])
    handoff = Path(selected["handoff"])
    initial_text = str(selected["initial_text"])
    handoff_text = str(selected["handoff_text"])
    if goal_block(initial_text, str(initial.relative_to(root))) != goal_block(handoff_text, str(handoff.relative_to(root))):
        raise ResolutionError("paired ## Goal blocks do not match exactly")
    check_branch(root, handoff_text, str(handoff.relative_to(root)))
    return {
        "root": str(root),
        "initial_prompt": str(initial),
        "handoff": str(handoff),
        "timestamp_suffix": str(selected["suffix"]),
        "goal_match": True,
        "bootstrap_files": bootstrap_paths(initial_text, root),
        "status": str(selected["status"]),
        "priority": str(selected["priority"]),
        "queue": queue,
        "completed_pending_archive": completed_pending_archive,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=".", help="project root containing handoff/")
    parser.add_argument(
        "--initial-prompt",
        type=Path,
        help="root-relative handoff/INITIAL-PROMPT-<suffix>.txt to validate; default: latest",
    )
    args = parser.parse_args()
    try:
        result = resolve(Path(args.root), args.initial_prompt)
    except ResolutionError as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
