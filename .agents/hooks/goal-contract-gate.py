#!/usr/bin/env python3
"""PreToolUse gate: require an approved, session-bound Goal Contract before modifying engineering surfaces.

Scope is an explicit ALLOWLIST of engineering and governance surfaces (docs/, profiles/,
scripts/, .agents/hooks/, .agents/skills/, .agents/commands/, .claude/, .codex/, plus
root governance files AGENTS.md, WORKFLOW.md, SCOPE.md, CREATIVE-LAW.md, and
.agents/hooks.json). work/ is deliberately ungated; .agents/telemetry/ and
.agents/incidents/ (plus .agents/Incidents.md) are explicitly exempt so proactive
rule_only incident recording and index sync are never blocked.

The oracle is a FILE, not the chat transcript. Runtimes do not reliably persist assistant
text that precedes a tool call (Claude Code stores only short standalone text there, and
Antigravity sends no transcript at all), so transcript text cannot authorize anything.
After the owner approves a Goal Contract in chat, the coordinator records it at

    .agents/sessions/contracts/<session_id>.md

with YAML frontmatter `session_id`, `revision` (integer >= 1; monotonic), `status: approved`,
`owner_approval` (required for revision > 1 and distinct on scope widening), optional
`review_gate: true` + `max_review_rounds` + `review_contract` (required whenever a formal
review verdict gates completion), and a non-empty `write_scope` list, followed by a
`## Goal Contract` block carrying all five labels (Objective, Completion condition,
Evaluator as a single-line runnable command, Out of scope, Ultimate goal). Every gated
target must match a `write_scope` grant: an entry ending in `/` grants strict descendants
of that directory; any other entry grants that exact file. Amendments to existing contracts
must use native file tools (never Bash or append), never decrease revision, and require a
higher revision plus fresh non-placeholder `owner_approval` whenever `write_scope` widens.

Fail-closed semantics: once a gated target or contract mutation is identified, a missing
session_id, a missing, symlinked, or malformed contract, a status other than `approved`,
a non-command Evaluator, unbounded review gate, unauthorized amendment, session mismatch,
out-of-scope target, or any internal error denies the write (exit 2).

Honest limits:
- Passing Evaluator command syntax validation proves structural command form only, never
  that the command was executed or passed (same-turn execution proof belongs to `confidence` E3).
- In Solo/IDE sessions, distinct `owner_approval` strings enforce structural accountability
  rather than cryptographic owner consent (out-of-sandbox enforcement belongs to Tier 1
  Reference Monitor + macOS `sandbox-exec`).
- Runtimes without a native PreToolUse hook runner (lay-user GUIs) enforce these rules as text only.
"""
from __future__ import annotations

import json
import os
import posixpath
import re
import shlex
import sys
from pathlib import Path
from typing import Any

GATED_PREFIXES = (
    "docs/",
    "profiles/",
    "scripts/",
    ".agents/hooks/",
    ".agents/skills/",
    ".agents/commands/",
    ".claude/",
    ".codex/",
)
GATED_EXACT = frozenset({
    "agents.md",
    "workflow.md",
    "scope.md",
    "creative-law.md",
    ".agents/hooks.json",
})
EXEMPT_PREFIXES = (
    ".agents/telemetry/",
    ".agents/incidents/",
)
EXEMPT_EXACT = frozenset({
    ".agents/incidents",
    ".agents/incidents.md",
})

REQUIRED_FIELD_KEYS = (
    "objective",
    "completion condition",
    "evaluator",
    "out of scope",
    "ultimate goal",
)
FIELD_LINE_RE = re.compile(
    r"^\s*(?:[-*]\s*)?(?:\*\*)?(Objective|Completion condition|Evaluator|Out of scope|Ultimate goal)(?:\*\*)?\s*:(?:\*\*)?\s*(.*)$",
    re.I,
)
SAFE_SESSION_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
CONTRACT_DIR = (".agents", "sessions", "contracts")
CONTRACT_DIR_REL = ".agents/sessions/contracts"
CONTRACT_ANCESTORS = frozenset({".agents", ".agents/sessions", ".agents/sessions/contracts"})
SEGMENT_SPLIT = re.compile(r"&&|\|\||;|\||\n")
DATA_FIRMLINK_PREFIX = "/System/Volumes/Data"
REVIEW_VERDICT_RE = re.compile(r"(?i)\bREVIEW_VERDICT:\s*\S")
BANNED_APPROVAL_PLACEHOLDERS = frozenset({
    "none",
    "null",
    "n/a",
    "na",
    "tbd",
    "todo",
    "self",
    "agent",
    "auto",
    "approved",
    "self-approved",
    "self-declared",
})

EDIT_FAMILY_TOOLS = frozenset({
    "Edit",
    "MultiEdit",
    "edit_file",
    "replace_file_content",
    "multi_replace_file_content",
})
WRITE_FAMILY_TOOLS = frozenset({"Write", "write_file", "write_to_file"})
CONTRACT_POST_IMAGE_CAP_BYTES = 256 * 1024

BARE_TEST_RUNNERS = frozenset({"pytest", "vitest", "jest"})
GIT_SUBCOMMANDS = frozenset({
    "status", "diff", "log", "show", "check-ignore", "ls-files", "rev-parse",
    "archive", "fsck", "verify-commit", "ls-remote", "for-each-ref", "grep", "--version",
})
MAKE_TARGETS = frozenset({
    "test", "tests", "check", "lint", "verify", "build", "ci", "all",
    "clean", "fmt", "typecheck", "type-check", "e2e", "unit", "integration",
})
NODE_PM_SUBCOMMANDS = frozenset({"test", "run", "exec", "ci", "check", "lint", "typecheck", "build", "--version"})
CARGO_SUBCOMMANDS = frozenset({"test", "check", "clippy", "build", "fmt", "doc", "run", "--version"})
GO_SUBCOMMANDS = frozenset({"test", "vet", "build", "run", "mod", "fmt", "version"})
SWIFT_SUBCOMMANDS = frozenset({"test", "build", "run", "package"})
JVM_SUBCOMMANDS = frozenset({"test", "verify", "check", "build", "compile", "clean", "package", "validate"})
DOTNET_SUBCOMMANDS = frozenset({"test", "build", "run", "format", "restore", "pack", "publish"})
BUN_SUBCOMMANDS = frozenset({"test", "run", "x", "build", "check", "lint"})
DENO_SUBCOMMANDS = frozenset({"test", "check", "lint", "fmt", "run", "task", "bench", "doc"})
UV_SUBCOMMANDS = frozenset({"run", "sync", "lock", "pip", "tool", "venv", "build"})
POETRY_SUBCOMMANDS = frozenset({"run", "check", "build", "install", "lock"})
RUFF_SUBCOMMANDS = frozenset({"check", "format", "rule", "linter", "version"})
NPX_SUBCOMMANDS = frozenset({"test", "tests", "run", "check", "lint", "build", "verify", "fmt", "typecheck", "e2e", "exec", "audit"})
TEST_UNARY_OPS = frozenset({"-f", "-d", "-e", "-s", "-r", "-w", "-x", "-n", "-z", "-L", "-h"})
TEST_BINARY_OPS = frozenset({"=", "==", "!=", "-eq", "-ne", "-lt", "-le", "-gt", "-ge"})
CURATED_CHECK_BINARIES = frozenset({
    "node", "tsc", "eslint", "mypy", "flake8", "jq", "rg", "grep",
    "diff", "cmp", "stat", "wc", "awk", "sed", "head", "tail", "sort", "uniq",
    "cut", "tr", "find", "ls", "cat", "rustc", "xcodebuild", "tlc",
})
EVAL_CHAIN_SEPS = frozenset({"&&", "||", ";", "|", "|&"})
EVAL_REDIRECT_OPS = frozenset({">", ">>", ">|", "&>", "&>>", ">&", "<", "<&"})
EVAL_PUNCT_CHARS = frozenset(";&|<>")
SHELL_GLOB_CHARS = frozenset("*?[{")
ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=.*$")
CLI_FLAG_RE = re.compile(r"^(?:--[A-Za-z0-9][A-Za-z0-9-]*(?:=\S+)?|-[A-Za-z0-9][A-Za-z0-9-]*)$")
CUSTOM_BIN_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,63}$")


def _safe_expanduser(s: str) -> str:
    if s == "~" or s.startswith("~/"):
        return os.path.expanduser(s)
    if s.startswith("~"):
        try:
            expanded = os.path.expanduser(s)
            if expanded != s:
                return expanded
        except (RuntimeError, KeyError):
            pass
    return s


def _strip_data_firmlink(path_s: str) -> str:
    norm = posixpath.normpath(path_s.replace("\\", "/"))
    low = norm.casefold()
    prefix = DATA_FIRMLINK_PREFIX.casefold()
    if low == prefix:
        return "/"
    if low.startswith(prefix + "/"):
        return norm[len(DATA_FIRMLINK_PREFIX):]
    return norm


HOW_TO = (
    "After the owner approves the Goal Contract in chat, record it at "
    ".agents/sessions/contracts/<session_id>.md with frontmatter session_id, revision, "
    "status: approved, and a write_scope list covering this path, followed by the "
    "'## Goal Contract' block with all five labels and a runnable Evaluator command (see define-goal/SKILL.md).\n"
)


class GateDeny(Exception):
    """A specific, explainable reason to deny the write."""


def _root_aliases(root: Path) -> tuple[str, ...]:
    aliases: list[str] = []

    def _add(norm_c: str) -> None:
        if norm_c and norm_c not in aliases:
            aliases.append(norm_c)
        stripped = _strip_data_firmlink(norm_c)
        if stripped and stripped not in aliases:
            aliases.append(stripped)
        if norm_c.startswith("/") and not norm_c.casefold().startswith(DATA_FIRMLINK_PREFIX.casefold() + "/"):
            firmlinked = posixpath.normpath(DATA_FIRMLINK_PREFIX + norm_c)
            if firmlinked not in aliases:
                aliases.append(firmlinked)

    for cand in (
        str(root),
        str(root.resolve()),
        os.environ.get("CLAUDE_PROJECT_DIR", ""),
        os.environ.get("AGENT_PROJECT_DIR", ""),
    ):
        raw = cand.strip()
        if not raw:
            continue
        abs_c = os.path.abspath(_safe_expanduser(raw))
        try:
            if Path(abs_c).resolve() == root.resolve():
                norm_c = posixpath.normpath(abs_c.replace("\\", "/"))
                _add(norm_c)
        except OSError:
            continue
    return tuple(aliases)


def _match_root_alias(norm_p: str, aliases: tuple[str, ...]) -> str | None:
    for candidate in (norm_p, _strip_data_firmlink(norm_p)):
        for root_s in aliases:
            if candidate.casefold() == root_s.casefold():
                return ""
            prefix = root_s.rstrip("/") + "/"
            if candidate.casefold().startswith(prefix.casefold()):
                return candidate[len(prefix) :]
    return None


def relative_path(path_str: str, root: Path) -> str | None:
    s = path_str.strip().strip("'\"")
    if not s:
        return None
    s = _safe_expanduser(s).replace("\\", "/")
    if s.startswith("/"):
        norm_p = posixpath.normpath(s)
        aliases = _root_aliases(root)
        matched = _match_root_alias(norm_p, aliases)
        if matched is not None:
            return matched
        try:
            real_p = posixpath.normpath(os.path.realpath(norm_p).replace("\\", "/"))
        except OSError:
            real_p = ""
        if real_p and real_p != norm_p:
            return _match_root_alias(real_p, aliases)
        return None
    rel_norm = posixpath.normpath(s)
    if rel_norm == ".":
        return ""
    if rel_norm == ".." or rel_norm.startswith("../"):
        return None
    return rel_norm


def is_gated_path(rel_path: str) -> bool:
    if not rel_path:
        return False
    low = rel_path.casefold()
    if low in EXEMPT_EXACT:
        return False
    for exempt in EXEMPT_PREFIXES:
        if low == exempt.rstrip("/") or low.startswith(exempt):
            return False
    if low in GATED_EXACT:
        return True
    return any(low.startswith(p) for p in GATED_PREFIXES)


def _expand_cd_destination(dest: str, cwd: str, root: Path | None) -> str | None:
    """Resolve a `cd`/`pushd` destination into a vault-relative cwd or OUTSIDE_VAULT.

    Returns None when the destination is dynamic/unresolvable so the caller keeps the
    previous cwd conservatively and never silently drops gated targets.
    """
    if not dest:
        expanded = _safe_expanduser("~")
    else:
        expanded = dest.strip().strip("'\"")
        if root is not None:
            proj_dir = (os.environ.get("CLAUDE_PROJECT_DIR") or str(root)).strip()
            agent_dir = (os.environ.get("AGENT_PROJECT_DIR") or str(root)).strip()
            if cwd == OUTSIDE_VAULT:
                cur_abs = ""
            elif not cwd:
                cur_abs = str(root)
            elif cwd.startswith("/"):
                cur_abs = cwd
            else:
                cur_abs = posixpath.normpath(posixpath.join(str(root), cwd))
            expanded = (
                expanded.replace("${CLAUDE_PROJECT_DIR}", proj_dir)
                .replace("$CLAUDE_PROJECT_DIR", proj_dir)
                .replace("${AGENT_PROJECT_DIR}", agent_dir)
                .replace("$AGENT_PROJECT_DIR", agent_dir)
            )
            if cur_abs:
                expanded = (
                    expanded.replace("${PWD}", cur_abs)
                    .replace("$PWD", cur_abs)
                    .replace("$(pwd)", cur_abs)
                    .replace("`pwd`", cur_abs)
                )
        home_dir = _safe_expanduser("~")
        expanded = expanded.replace("${HOME}", home_dir).replace("$HOME", home_dir)
        expanded = _safe_expanduser(expanded)

    if "$" in expanded or "`" in expanded:
        return None

    expanded = expanded.replace("\\", "/")
    if expanded.startswith("/"):
        if root is not None:
            rel = relative_path(expanded, root)
            return rel if rel is not None else OUTSIDE_VAULT
        return posixpath.normpath(expanded)

    if cwd == OUTSIDE_VAULT:
        return OUTSIDE_VAULT
    joined = posixpath.normpath(posixpath.join(cwd, expanded))
    if joined == ".":
        return ""
    if joined == ".." or joined.startswith("../"):
        return OUTSIDE_VAULT
    return joined


def _parse_shell_segments(command: str) -> tuple[list[tuple], list[str]]:
    """Tokenize a shell command into subshell markers and segment tuples.

    Returns (items, fallback_redirects). Each segment item is
    ("seg", tokens, redirects, prev_sep, next_sep).
    """
    redirect_ops = frozenset({">", ">>", ">|", "&>", "&>>"})
    segment_sep_chars = frozenset(";|&()\n")
    punct_chars = frozenset("();<>|&\n")
    shell_ops = (
        "&>>", "&>", ">>", ">|", ">&", "&&", "||", "|&", ";;",
        ">", "<", "|", "&", ";", "(", ")", "\n",
    )

    def _is_segment_sep(tok: str) -> bool:
        return bool(tok) and tok not in redirect_ops and tok != ">&" and all(c in segment_sep_chars for c in tok)

    def _split_punct_tokens(raw_toks: list[str]) -> list[str]:
        out: list[str] = []
        for tok in raw_toks:
            if tok and all(c in punct_chars for c in tok):
                pos = 0
                while pos < len(tok):
                    matched = None
                    for op in shell_ops:
                        if tok.startswith(op, pos):
                            matched = op
                            break
                    if matched is not None:
                        out.append(matched)
                        pos += len(matched)
                    else:
                        out.append(tok[pos])
                        pos += 1
            else:
                out.append(tok)
        return out

    items: list[tuple] = []
    fallback_redirects: list[str] = []
    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars="();<>|&\n")
        lexer.commenters = ""
        lexer.whitespace = " \t\r"
        lexer.whitespace_split = True
        tokens = _split_punct_tokens(list(lexer))
        current: list[str] = []
        current_redirects: list[str] = []
        prev_sep = ""
        i = 0
        while i < len(tokens):
            tok = tokens[i]
            if _is_segment_sep(tok):
                if current or current_redirects:
                    items.append(("seg", current, current_redirects, prev_sep, tok))
                    current, current_redirects = [], []
                if tok in ("(", ")"):
                    items.append(("subshell", tok))
                prev_sep = tok
                i += 1
                continue
            if tok in redirect_ops:
                if i + 1 < len(tokens) and not _is_segment_sep(tokens[i + 1]):
                    target = tokens[i + 1].strip().strip("'\"")
                    if target and not target.startswith("&"):
                        current_redirects.append(target)
                    i += 2
                    continue
                i += 1
                continue
            if tok == ">&":
                if i + 1 < len(tokens) and not _is_segment_sep(tokens[i + 1]):
                    nxt = tokens[i + 1].strip().strip("'\"")
                    if nxt and nxt != "-" and not nxt.isdigit() and not nxt.startswith("&"):
                        current_redirects.append(nxt)
                    i += 2
                    continue
                i += 1
                continue
            current.append(tok)
            i += 1
        if current or current_redirects:
            items.append(("seg", current, current_redirects, prev_sep, ""))
    except ValueError:
        for m in re.finditer(r"(?:>>?)\s*([^\s;&|]+)", command):
            tok = m.group(1).strip().strip("'\"")
            if tok and not tok.startswith("&"):
                fallback_redirects.append(tok)
        for seg in SEGMENT_SPLIT.split(command):
            seg_toks = seg.split()
            if seg_toks:
                items.append(("seg", seg_toks, [], "", ""))
    return items, fallback_redirects


def _extract_shell_targets(command: str, _depth: int = 0, root: Path | None = None) -> list[str]:
    """Best-effort extraction of filesystem write targets from shell commands.

    Targets are returned joined to the working directory each segment runs in, so
    `cd scripts && sed -i ... tool.py` yields `scripts/tool.py`.
    """
    if _depth > 3 or not command:
        return []
    items, fallback_redirects = _parse_shell_segments(command)
    raw_targets: list[str] = list(fallback_redirects)

    cwd = ""
    cwd_stack: list[str] = []
    for item in items:
        if item[0] == "subshell":
            if item[1] == "(":
                cwd_stack.append(cwd)
            elif cwd_stack:
                cwd = cwd_stack.pop()
            continue
        _, tokens, redirects, prev_sep, next_sep = item
        first_new = len(raw_targets)
        raw_targets.extend(redirects)
        if tokens and os.path.basename(tokens[0]) in ("cd", "pushd"):
            dest = next((t for t in tokens[1:] if t != "--" and not t.startswith("-")), "")
            in_pipeline = prev_sep in ("|", "|&") or next_sep in ("|", "|&")
            unconditional = not in_pipeline and prev_sep not in ("&&", "||") and next_sep != "||"
            if not in_pipeline:
                resolved_cwd = _expand_cd_destination(dest, cwd, root)
                if resolved_cwd is not None:
                    if resolved_cwd != OUTSIDE_VAULT or unconditional:
                        cwd = resolved_cwd
            _rebase_targets(raw_targets, first_new, cwd)
            continue
        _collect_command_targets(tokens, raw_targets, _depth, root=root)
        _rebase_targets(raw_targets, first_new, cwd)
    return raw_targets


# Working-directory sentinel for a `cd` that left the vault (home or a dynamic target); targets
# rebased onto it start with `../`, which relative_path() treats as outside the vault.
OUTSIDE_VAULT = "../.outside-vault"


def _rebase_targets(targets: list[str], start: int, cwd: str) -> None:
    """Join relative targets collected for one segment to that segment's working directory."""
    if not cwd:
        return
    for idx in range(start, len(targets)):
        t = targets[idx]
        if t.startswith(("/", "~")):
            continue
        targets[idx] = posixpath.join(cwd, t)


def _split_target_dir_operands(args: list[str]) -> tuple[str | None, list[str]]:
    """Parse GNU `-t <dir>` / `--target-directory=<dir>` plus positional operands."""
    target_dir: str | None = None
    operands: list[str] = []
    i = 0
    end_of_opts = False
    while i < len(args):
        a = args[i]
        if not end_of_opts and a == "--":
            end_of_opts = True
            i += 1
            continue
        if not end_of_opts and a in ("-t", "--target-directory") and i + 1 < len(args):
            target_dir = args[i + 1]
            i += 2
            continue
        if not end_of_opts and a.startswith("--target-directory="):
            target_dir = a.split("=", 1)[1]
            i += 1
            continue
        if not end_of_opts and a.startswith("-"):
            i += 1
            continue
        operands.append(a)
        i += 1
    return target_dir, operands


def _collect_command_targets(
    tokens: list[str], raw_targets: list[str], _depth: int, root: Path | None = None
) -> None:
    """Append the write targets one shell command names (no redirects; those are per segment)."""
    if not tokens:
        return
    cmd = os.path.basename(tokens[0])
    args = tokens[1:]
    if cmd in ("sh", "bash", "zsh", "dash"):
        i = 0
        while i < len(args):
            a = args[i]
            if a == "--":
                break
            if re.fullmatch(r"-[A-Za-z]*c", a) and i + 1 < len(args):
                raw_targets.extend(_extract_shell_targets(args[i + 1], _depth=_depth + 1, root=root))
                break
            i += 1
    elif cmd == "eval":
        eval_args = [a for a in args if a != "--"]
        if eval_args:
            raw_targets.extend(_extract_shell_targets(" ".join(eval_args), _depth=_depth + 1, root=root))
    elif cmd in ("cp", "mv", "install", "ln"):
        target_dir, operands = _split_target_dir_operands(args)
        if target_dir:
            raw_targets.append(target_dir)
        elif operands:
            raw_targets.append(operands[-1])
    elif cmd in ("touch", "rm", "unlink", "rmdir", "tee"):
        for a in args:
            if not a.startswith("-"):
                raw_targets.append(a)
    elif cmd == "sed":
        has_in_place = any(a == "-i" or a.startswith("-i") or a == "--in-place" for a in args)
        if has_in_place:
            operands_sed: list[str] = []
            i = 0
            saw_script = False
            while i < len(args):
                a = args[i]
                if a in ("-e", "-f"):
                    saw_script = True
                    i += 2
                    continue
                if a == "-i":
                    if i + 1 < len(args) and (args[i + 1] == "" or args[i + 1].startswith(".")):
                        i += 2
                    else:
                        i += 1
                    continue
                if a.startswith("-"):
                    i += 1
                    continue
                if not saw_script:
                    saw_script = True
                    i += 1
                    continue
                operands_sed.append(a)
                i += 1
            raw_targets.extend(operands_sed)
    elif cmd == "perl":
        has_in_place = any(
            a == "-i" or a.startswith("-i") or (re.fullmatch(r"-[A-Za-z]+", a) and "i" in a[1:]) for a in args
        )
        if has_in_place:
            i = 0
            while i < len(args):
                a = args[i]
                if a in ("-e", "-E", "-I", "-M"):
                    i += 2
                    continue
                if a.startswith("-"):
                    i += 1
                    continue
                raw_targets.append(a)
                i += 1


def _contract_rel_forms(path_str: str, root: Path) -> list[str]:
    """Return vault-relative lexical and realpath forms for a candidate path."""
    forms: list[str] = []
    rel = relative_path(path_str, root)
    if rel is not None and rel:
        forms.append(rel)
        try:
            real = os.path.realpath(os.path.join(str(root), rel))
            real_rel = relative_path(real, root)
            if real_rel and real_rel not in forms:
                forms.append(real_rel)
        except OSError:
            pass
    return forms


def _is_contract_path(rel: str) -> bool:
    low = rel.casefold().rstrip("/")
    return low == CONTRACT_DIR_REL or low.startswith(CONTRACT_DIR_REL + "/")


def _is_contract_file_path(rel: str) -> bool:
    low = rel.casefold().rstrip("/")
    return low.startswith(CONTRACT_DIR_REL + "/")


def _is_contract_or_ancestor(rel: str) -> bool:
    low = rel.casefold().rstrip("/")
    return low in CONTRACT_ANCESTORS or low.startswith(CONTRACT_DIR_REL + "/")


def _disk_path_exists(root: Path, rel: str) -> bool:
    try:
        os.lstat(root / rel)
        return True
    except OSError:
        return False


def _has_glob_or_brace(path_s: str) -> bool:
    return any(ch in path_s for ch in SHELL_GLOB_CHARS)


def _glob_prefix_touches_contracts(rel: str) -> bool:
    """When rel contains glob/brace metacharacters, check whether its glob-free directory prefix
    is an ancestor of or inside `.agents/sessions/contracts` (fail closed on ancestor/intermediate globs)."""
    if not _has_glob_or_brace(rel):
        return False
    parts = [p for p in rel.replace("\\", "/").split("/") if p and p != "."]
    prefix_parts: list[str] = []
    for part in parts:
        if _has_glob_or_brace(part):
            break
        prefix_parts.append(part)
    prefix = "/".join(prefix_parts).casefold()
    return prefix in CONTRACT_ANCESTORS or prefix.startswith(CONTRACT_DIR_REL + "/")


def _collect_contract_shell_events(command: str, root: Path, _depth: int = 0) -> list[tuple[str, str]]:
    """Extract (kind, raw_path) shell mutation events relevant to `.agents/sessions/contracts/`.

    Kinds:
    - "destructive": mv source / rm / unlink / rmdir / ln endpoint (ancestor or contract/glob hits deny)
    - "write": redirect/tee/sed -i/perl -i/touch/mv-dest/cp-dest/install-dest (existing contract, contracts dir, or glob hit denies)
    - "cp_dir": cp/install/mv with dynamic source targeting the contracts directory itself
    """
    if _depth > 3 or not command:
        return []
    items, fallback_redirects = _parse_shell_segments(command)
    events: list[tuple[str, str]] = [("write", r) for r in fallback_redirects]

    cwd = ""
    cwd_stack: list[str] = []
    for item in items:
        if item[0] == "subshell":
            if item[1] == "(":
                cwd_stack.append(cwd)
            elif cwd_stack:
                cwd = cwd_stack.pop()
            continue
        _, tokens, redirects, prev_sep, next_sep = item
        seg_events: list[tuple[str, str]] = [("write", r) for r in redirects]
        if tokens and os.path.basename(tokens[0]) in ("cd", "pushd"):
            dest = next((t for t in tokens[1:] if t != "--" and not t.startswith("-")), "")
            in_pipeline = prev_sep in ("|", "|&") or next_sep in ("|", "|&")
            unconditional = not in_pipeline and prev_sep not in ("&&", "||") and next_sep != "||"
            if not in_pipeline:
                resolved_cwd = _expand_cd_destination(dest, cwd, root)
                if resolved_cwd is not None:
                    if resolved_cwd != OUTSIDE_VAULT or unconditional:
                        cwd = resolved_cwd
        elif tokens:
            cmd = os.path.basename(tokens[0])
            args = tokens[1:]
            if cmd in ("sh", "bash", "zsh", "dash"):
                i = 0
                while i < len(args):
                    if args[i] == "--":
                        break
                    if re.fullmatch(r"-[A-Za-z]*c", args[i]) and i + 1 < len(args):
                        for kind, path_s in _collect_contract_shell_events(args[i + 1], root, _depth=_depth + 1):
                            seg_events.append((kind, path_s))
                        break
                    i += 1
            elif cmd == "eval":
                eval_args = [a for a in args if a != "--"]
                if eval_args:
                    for kind, path_s in _collect_contract_shell_events(" ".join(eval_args), root, _depth=_depth + 1):
                        seg_events.append((kind, path_s))
            elif cmd == "mv":
                target_dir, operands = _split_target_dir_operands(args)
                if target_dir:
                    dest = target_dir
                    srcs = operands
                elif len(operands) >= 2:
                    dest = operands[-1]
                    srcs = operands[:-1]
                else:
                    dest = ""
                    srcs = operands
                for src in srcs:
                    seg_events.append(("destructive", src))
                if dest:
                    seg_events.append(("write", dest))
                    for src in srcs:
                        if _has_glob_or_brace(src) or "$" in src or "`" in src:
                            seg_events.append(("cp_dir", dest))
                        else:
                            base = posixpath.basename(src.rstrip("/"))
                            if base:
                                seg_events.append(("write", posixpath.join(dest.rstrip("/"), base)))
            elif cmd == "ln":
                target_dir, operands = _split_target_dir_operands(args)
                if target_dir:
                    seg_events.append(("destructive", target_dir))
                for op in operands:
                    seg_events.append(("destructive", op))
            elif cmd in ("rm", "unlink", "rmdir"):
                for a in args:
                    if a != "--" and not a.startswith("-"):
                        seg_events.append(("destructive", a))
            elif cmd in ("cp", "install"):
                target_dir, operands = _split_target_dir_operands(args)
                if target_dir:
                    dest = target_dir
                    srcs = operands
                elif len(operands) >= 2:
                    dest = operands[-1]
                    srcs = operands[:-1]
                elif operands:
                    dest = operands[-1]
                    srcs = []
                else:
                    dest = ""
                    srcs = []
                if dest:
                    seg_events.append(("write", dest))
                    # Compute effective destinations when copying into a directory (e.g. .agents/sessions/contracts/)
                    for src in srcs:
                        if _has_glob_or_brace(src) or "$" in src or "`" in src:
                            seg_events.append(("cp_dir", dest))
                        else:
                            base = posixpath.basename(src.rstrip("/"))
                            if base:
                                seg_events.append(("write", posixpath.join(dest.rstrip("/"), base)))
            elif cmd in ("touch", "tee", "sed", "perl"):
                sub_targets: list[str] = []
                _collect_command_targets(tokens, sub_targets, _depth, root=root)
                for t in sub_targets:
                    seg_events.append(("write", t))

        for kind, raw_p in seg_events:
            if cwd and not raw_p.startswith(("/", "~")):
                events.append((kind, posixpath.join(cwd, raw_p)))
            else:
                events.append((kind, raw_p))
    return events


def _check_bash_contract_mutations(command: str, root: Path) -> None:
    events = _collect_contract_shell_events(command, root)
    for kind, raw_p in events:
        forms = _contract_rel_forms(raw_p, root)
        for rel in forms:
            if _glob_prefix_touches_contracts(rel):
                raise GateDeny("amend existing Goal Contract files with a native file tool, not Bash")
            low = rel.casefold().rstrip("/")
            if kind == "destructive":
                if _is_contract_or_ancestor(rel):
                    if low in CONTRACT_ANCESTORS or _disk_path_exists(root, rel):
                        raise GateDeny("amend existing Goal Contract files with a native file tool, not Bash")
            elif kind == "cp_dir":
                if low == CONTRACT_DIR_REL:
                    raise GateDeny("amend existing Goal Contract files with a native file tool, not Bash")
            elif kind == "write":
                if (
                    (_is_contract_file_path(rel) and _disk_path_exists(root, rel))
                    or (low == CONTRACT_DIR_REL and _disk_path_exists(root, rel))
                ):
                    raise GateDeny("amend existing Goal Contract files with a native file tool, not Bash")


def _gated_forms(path_str: str, root: Path) -> list[str]:
    """Gated vault-relative forms of a target: the lexical path and, when different, its realpath
    (a symlink inside work/ that points at scripts/x.py is gated as scripts/x.py)."""
    forms: list[str] = []
    rel = relative_path(path_str, root)
    if rel and is_gated_path(rel):
        forms.append(rel)
    if rel is not None and rel:
        real = os.path.realpath(os.path.join(str(root), rel))
        real_rel = relative_path(real, root)
        if real_rel and is_gated_path(real_rel) and real_rel not in forms:
            forms.append(real_rel)
    return forms


def extract_gated_targets(payload: dict, root: Path) -> list[str]:
    tool_input = payload.get("tool_input") or {}
    if not isinstance(tool_input, dict):
        return []
    candidates: list[str] = []
    for key in ("file_path", "path", "target_file", "TargetFile", "destination", "notebook_path"):
        val = tool_input.get(key)
        if isinstance(val, str) and val.strip():
            candidates.append(val.strip())
    command = tool_input.get("command")
    if isinstance(command, str) and command:
        candidates.extend(_extract_shell_targets(command, root=root))
    targets: list[str] = []
    for cand in candidates:
        for form in _gated_forms(cand, root):
            if form not in targets:
                targets.append(form)
    return targets


def _parse_frontmatter(text: str) -> tuple[dict[str, object], str]:
    """Parse the YAML subset contracts use: `key: scalar`, a block list (`key:` then `  - item`
    lines), or a flow list (`key: [a, b]`). Anything else is rejected, never guessed."""
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        raise GateDeny("contract has no YAML frontmatter")
    meta: dict[str, object] = {}
    current_list: list[str] | None = None
    end = None
    for idx in range(1, len(lines)):
        line = lines[idx]
        if line.strip() == "---":
            end = idx
            break
        if not line.strip():
            continue
        item = re.match(r"^\s+-\s+(.*)$", line)
        if item:
            if current_list is None:
                raise GateDeny("contract frontmatter has a list item without a key")
            value = item.group(1).strip().strip("'\"")
            if value:
                current_list.append(value)
            continue
        kv = re.match(r"^([A-Za-z_][A-Za-z0-9_]*):\s*(.*)$", line)
        if not kv:
            raise GateDeny("contract frontmatter line is malformed")
        key, value = kv.group(1), kv.group(2).strip()
        if key in meta:
            raise GateDeny(f"contract frontmatter repeats {key}")
        if value.startswith("[") and value.endswith("]"):
            meta[key] = [item.strip().strip("'\"") for item in value[1:-1].split(",") if item.strip().strip("'\"")]
            current_list = None
        elif value:
            meta[key] = value.strip("'\"")
            current_list = None
        else:
            current_list = []
            meta[key] = current_list
    if end is None:
        raise GateDeny("contract frontmatter is not closed")
    return meta, "\n".join(lines[end + 1 :])


def _extract_contract_fields(body: str) -> dict[str, str]:
    """Extract all five required fields inside the `## Goal Contract` block."""
    lines = body.splitlines()
    for idx, line in enumerate(lines):
        if line.strip() == "## Goal Contract":
            fields: dict[str, list[str]] = {}
            active_key: str | None = None
            for nxt in lines[idx + 1 :]:
                if nxt.strip().startswith("## "):
                    break
                m = FIELD_LINE_RE.match(nxt)
                if m:
                    active_key = m.group(1).lower()
                    fields[active_key] = [m.group(2).strip()]
                elif active_key is not None and nxt.strip():
                    fields[active_key].append(nxt.strip())
            result: dict[str, str] = {}
            for key in REQUIRED_FIELD_KEYS:
                if key not in fields:
                    raise GateDeny("contract body lacks a '## Goal Contract' block with all five labels")
                val = "\n".join(fields[key]).strip()
                if not val:
                    raise GateDeny("contract body lacks a '## Goal Contract' block with all five labels")
                result[key] = val
            return result
    raise GateDeny("contract body lacks a '## Goal Contract' block with all five labels")


def _looks_like_path_token(tok: str) -> bool:
    """Return True for path-like tokens (dir/file, app.js, ., ..), rejecting trailing sentence periods."""
    return tok in (".", "..") or "/" in tok or ("." in tok and not tok.endswith("."))


def _skip_leading_flags(args: list[str], value_flags: frozenset[str]) -> list[str]:
    i = 0
    n = len(args)
    while i < n and args[i].startswith("-"):
        tok = args[i]
        if tok == "--":
            return args[i + 1 :]
        if tok in value_flags and i + 1 < n:
            i += 2
            continue
        i += 1
    return args[i:]


def _is_valid_command_segment(tokens: list[str]) -> bool:
    """Validate one command segment (after redirects and env assignments are stripped)."""
    while tokens and ENV_ASSIGN_RE.match(tokens[0]):
        tokens = tokens[1:]
    if not tokens:
        return False
    cmd = tokens[0]
    args = tokens[1:]
    base = os.path.basename(cmd)

    # Strict known-runner precedence: never fall through to (c) or (d) for known runners.
    if base in BARE_TEST_RUNNERS:
        return True
    if base in ("python3", "python"):
        return bool(args) and (args[0].startswith("-") or args[0].endswith(".py"))
    if base in ("bash", "sh", "zsh", "dash"):
        return bool(args) and (
            args[0].startswith("-")
            or args[0].endswith(".sh")
            or args[0].startswith(("./", "/", "scripts/", ".agents/"))
        )
    if base == "git":
        rem = _skip_leading_flags(args, frozenset({"-C", "-c", "--git-dir", "--work-tree", "--namespace"}))
        return bool(rem) and rem[0] in GIT_SUBCOMMANDS
    if base == "make":
        rem = _skip_leading_flags(args, frozenset({"-f", "-C", "-j"}))
        return bool(args) and (args[0].startswith("-") or (bool(rem) and rem[0] in MAKE_TARGETS))
    if base in ("npm", "pnpm", "yarn"):
        rem = _skip_leading_flags(args, frozenset({"-C", "--dir", "--prefix", "--cwd", "--filter", "-F"}))
        if len(rem) >= 3 and rem[0] == "workspace":
            rem = rem[2:]
        return bool(rem) and rem[0] in NODE_PM_SUBCOMMANDS
    if base == "cargo":
        rem = _skip_leading_flags(args, frozenset({"--manifest-path", "-C"}))
        return bool(rem) and rem[0] in CARGO_SUBCOMMANDS
    if base == "go":
        rem = _skip_leading_flags(args, frozenset({"-C"}))
        return bool(rem) and rem[0] in GO_SUBCOMMANDS
    if base == "swift":
        rem = _skip_leading_flags(args, frozenset({"--package-path"}))
        return (bool(rem) and rem[0] in SWIFT_SUBCOMMANDS) or (bool(args) and bool(CLI_FLAG_RE.match(args[0])))
    if base in ("mvn", "gradle", "gradlew"):
        rem = _skip_leading_flags(args, frozenset({"-f", "-p", "--project-dir"}))
        return (bool(rem) and rem[0] in JVM_SUBCOMMANDS) or (bool(args) and bool(CLI_FLAG_RE.match(args[0])))
    if base == "dotnet":
        rem = _skip_leading_flags(args, frozenset())
        return (bool(rem) and rem[0] in DOTNET_SUBCOMMANDS) or (bool(args) and bool(CLI_FLAG_RE.match(args[0])))
    if base == "bun":
        rem = _skip_leading_flags(args, frozenset({"--cwd"}))
        return (bool(rem) and rem[0] in BUN_SUBCOMMANDS) or (bool(args) and bool(CLI_FLAG_RE.match(args[0])))
    if base == "deno":
        rem = _skip_leading_flags(args, frozenset())
        return (bool(rem) and rem[0] in DENO_SUBCOMMANDS) or (bool(args) and bool(CLI_FLAG_RE.match(args[0])))
    if base == "uv":
        rem = _skip_leading_flags(args, frozenset({"--directory", "--project"}))
        return bool(rem) and rem[0] in UV_SUBCOMMANDS
    if base == "poetry":
        rem = _skip_leading_flags(args, frozenset({"-C", "--directory"}))
        return bool(rem) and rem[0] in POETRY_SUBCOMMANDS
    if base == "ruff":
        rem = _skip_leading_flags(args, frozenset({"--config"}))
        return (bool(rem) and rem[0] in RUFF_SUBCOMMANDS) or any(
            CLI_FLAG_RE.match(a) or _looks_like_path_token(a) for a in args
        )
    if base in ("npx", "bunx"):
        rem = _skip_leading_flags(args, frozenset({"-p", "--package"}))
        if not rem or not re.fullmatch(r"[@a-z0-9][@a-z0-9._/-]{0,63}", rem[0]):
            return False
        return (
            _is_valid_command_segment(rem)
            or any(CLI_FLAG_RE.match(a) for a in args)
            or (len(rem) >= 2 and rem[1] in NPX_SUBCOMMANDS)
        )
    if base in ("test", "["):
        expr = list(args)
        if base == "[":
            if not expr or expr[-1] != "]":
                return False
            expr = expr[:-1]
        if expr and expr[0] == "!":
            expr = expr[1:]
        if len(expr) == 2 and expr[0] in TEST_UNARY_OPS:
            return True
        if len(expr) == 3 and expr[1] in TEST_BINARY_OPS:
            return True
        return False
    if base == "tee":
        return bool(args) and any(not a.startswith("-") and not a.endswith(".") for a in args)
    if base in CURATED_CHECK_BINARIES:
        return bool(args) and any(CLI_FLAG_RE.match(a) or _looks_like_path_token(a) for a in args)

    # (c) Explicit non-runner executable path invocation (never bare repo file references)
    if not cmd.endswith("/") and cmd.startswith(("./", "/bin/", "/usr/bin/")):
        return True

    # (d) Custom CLI binary with explicit CLI flag (supports numeric and camelCase flags)
    if CUSTOM_BIN_RE.fullmatch(cmd) and any(CLI_FLAG_RE.match(a) for a in args):
        has_prose_punct = any(
            len(a) > 1 and a.endswith((",", ".")) and not ("/" in a or a.startswith("-"))
            for a in args
        )
        if not has_prose_punct:
            return True
    return False


def _strip_eval_redirects(seg: list[str]) -> list[str] | None:
    """Remove valid shell redirections (including 2>&1, >/dev/null) from a segment, or None if malformed."""
    out: list[str] = []
    i = 0
    n = len(seg)
    while i < n:
        tok = seg[i]
        if tok.isdigit() and len(tok) == 1 and i + 1 < n and seg[i + 1] in EVAL_REDIRECT_OPS:
            if i + 2 >= n or seg[i + 2] in EVAL_REDIRECT_OPS or seg[i + 2] in EVAL_CHAIN_SEPS:
                return None
            i += 3
            continue
        if tok in EVAL_REDIRECT_OPS:
            if i + 1 >= n or seg[i + 1] in EVAL_REDIRECT_OPS or seg[i + 1] in EVAL_CHAIN_SEPS:
                return None
            i += 2
            continue
        out.append(tok)
        i += 1
    return out


def _evaluator_is_runnable_command(evaluator_text: str) -> bool:
    """Check whether Evaluator is a syntactically runnable single-line shell command."""
    if not isinstance(evaluator_text, str):
        return False
    text = evaluator_text.strip()
    if not text or "\n" in text or "\r" in text:
        return False
    text = re.sub(r"^`?script`?\s*[—:-]\s*", "", text, flags=re.I).strip()
    if text.startswith("`") and text.endswith("`") and text.count("`") == 2:
        text = text[1:-1].strip()
    if not text:
        return False
    try:
        lexer = shlex.shlex(text, posix=True, punctuation_chars=";&|<>")
        lexer.commenters = ""
        lexer.whitespace_split = True
        tokens = list(lexer)
    except ValueError:
        return False
    if not tokens:
        return False

    segments: list[list[str]] = []
    cur: list[str] = []
    for tok in tokens:
        if tok in EVAL_CHAIN_SEPS:
            if not cur:
                return False
            segments.append(cur)
            cur = []
            continue
        if tok and all(c in EVAL_PUNCT_CHARS for c in tok) and tok not in EVAL_REDIRECT_OPS:
            return False
        cur.append(tok)
    if not cur:
        return False
    segments.append(cur)

    saw_real_command = False
    for seg in segments:
        cleaned = _strip_eval_redirects(seg)
        if not cleaned:
            return False
        if cleaned[0] == "cd":
            if len(cleaned) != 2 or not cleaned[1] or cleaned[1].endswith(","):
                return False
            continue
        if not _is_valid_command_segment(cleaned):
            return False
        saw_real_command = True
    return saw_real_command


def _check_reviewer_bounds(meta: dict[str, object], fields: dict[str, str], root: Path) -> None:
    """Enforce bounded review rounds and a real in-vault review_contract when formal review gating is declared."""
    review_gate_raw = meta.get("review_gate")
    triggered = (
        (isinstance(review_gate_raw, str) and review_gate_raw.strip().lower() == "true")
        or "max_review_rounds" in meta
        or "review_contract" in meta
        or bool(REVIEW_VERDICT_RE.search(fields.get("completion condition", "")))
    )
    if not triggered:
        return

    max_rounds = meta.get("max_review_rounds")
    if not isinstance(max_rounds, str) or not max_rounds.isdigit() or int(max_rounds) < 1:
        raise GateDeny("reviewer-based contract requires frontmatter max_review_rounds >= 1")

    rc_raw = meta.get("review_contract")
    if not isinstance(rc_raw, str) or not rc_raw.strip():
        raise GateDeny("reviewer-based contract requires frontmatter review_contract pointing to an existing regular file inside the vault")
    rc_path_str = rc_raw.split("#", 1)[0].strip().replace("\\", "/")
    if (
        not rc_path_str
        or rc_path_str.startswith("/")
        or any(ord(c) < 32 for c in rc_path_str)
        or ".." in rc_path_str.split("/")
    ):
        raise GateDeny("reviewer-based contract requires frontmatter review_contract pointing to an existing regular file inside the vault")

    # Verify every path component under root has no symlinks (parents and leaf)
    cur = root
    for part in Path(rc_path_str).parts:
        if part in ("", "."):
            continue
        cur = cur / part
        if cur.is_symlink():
            raise GateDeny("reviewer-based contract requires frontmatter review_contract pointing to an existing regular file inside the vault")
    try:
        resolved = cur.resolve(strict=True)
    except OSError:
        raise GateDeny("reviewer-based contract requires frontmatter review_contract pointing to an existing regular file inside the vault")
    if not resolved.is_relative_to(root) or not resolved.is_file():
        raise GateDeny("reviewer-based contract requires frontmatter review_contract pointing to an existing regular file inside the vault")


def _normalize_grant(grant: str) -> str | None:
    g = grant.strip().replace("\\", "/")
    if g.startswith("./"):
        g = g[2:]
    if not g or g.startswith("/") or ".." in g.split("/"):
        return None
    return g


def _grant_covers(grant: str, rel_target: str) -> bool:
    g = _normalize_grant(grant)
    if g is None:
        return False
    # Case-sensitive on purpose: on a case-sensitive volume `Scripts/` and `scripts/` are different
    # directories, and folding would widen the grant. On a case-insensitive volume a differently
    # cased spelling is denied, which is the safe direction.
    if g.endswith("/"):
        return rel_target.startswith(g) and len(rel_target) > len(g)
    return rel_target == g


def _scope_widened(old_scope: list[str], new_scope: list[str]) -> bool:
    norm_old = [n for n in (_normalize_grant(g) for g in old_scope) if n is not None]
    for raw_ng in new_scope:
        ng = _normalize_grant(raw_ng)
        if ng is None:
            return True
        covered = False
        for og in norm_old:
            if og == ng or (og.endswith("/") and ng.startswith(og)):
                covered = True
                break
        if not covered:
            return True
    return False


def _is_valid_owner_approval(value: object) -> bool:
    if not isinstance(value, str):
        return False
    cleaned = value.strip()
    if len(cleaned) < 8:
        return False
    return cleaned.casefold() not in BANNED_APPROVAL_PLACEHOLDERS


def _validate_contract_text(text: str, root: Path, session_id: str | None = None) -> dict[str, object]:
    meta, body = _parse_frontmatter(text)
    if session_id is not None and meta.get("session_id") != session_id:
        raise GateDeny("contract session_id does not match this session")
    if meta.get("status") != "approved":
        raise GateDeny("contract status is not approved")
    revision = meta.get("revision")
    if not isinstance(revision, str) or not revision.isdigit() or int(revision) < 1:
        raise GateDeny("contract revision must be an integer >= 1")
    rev_int = int(revision)
    approval_raw = meta.get("owner_approval")
    if rev_int > 1 and not _is_valid_owner_approval(approval_raw):
        raise GateDeny("contract revision > 1 requires non-placeholder frontmatter owner_approval")
    scope = meta.get("write_scope")
    if not isinstance(scope, list) or not scope or not all(isinstance(g, str) for g in scope):
        raise GateDeny("contract write_scope must be a non-empty list")
    fields = _extract_contract_fields(body)
    if not _evaluator_is_runnable_command(fields["evaluator"]):
        raise GateDeny("contract Evaluator must be a runnable command or test invocation")
    _check_reviewer_bounds(meta, fields, root)
    return {
        "scope": scope,
        "revision": rev_int,
        "owner_approval": approval_raw.strip() if isinstance(approval_raw, str) else "",
    }


def _truthy_flag(item: dict[str, Any]) -> bool:
    return any(item.get(k) is True for k in ("replace_all", "replaceAll", "AllowMultiple", "allow_multiple"))


def _apply_one_edit(text: str, old_s: Any, new_s: Any, replace_all: bool) -> str | None:
    if not isinstance(old_s, str) or not isinstance(new_s, str) or not old_s:
        return None
    count = text.count(old_s)
    if count == 0 or (count != 1 and not replace_all):
        return None
    if len(text) + count * (len(new_s) - len(old_s)) > CONTRACT_POST_IMAGE_CAP_BYTES:
        return None
    return text.replace(old_s, new_s) if replace_all else text.replace(old_s, new_s, 1)


def _extract_edit_pair(item: dict[str, Any]) -> tuple[Any, Any]:
    for old_k, new_k in (("old_string", "new_string"), ("target", "replacement"), ("Target", "Replacement")):
        if isinstance(item.get(old_k), str) and isinstance(item.get(new_k), str):
            return item.get(old_k), item.get(new_k)
    return None, None


def _project_contract_post_image(disk_path: Path, tinput: dict[str, Any], tool_name: str) -> str:
    """Compute exact resulting contract text for native or adapter-translated edits (aligned with incident-gate.py)."""
    if tool_name == "apply_patch":
        exact = tinput.get("post_image")
        if isinstance(exact, str) and exact.strip():
            return exact
        raise GateDeny("cannot remove, move, or replace an existing Goal Contract without an exact verified post_image")
    if tool_name == "NotebookEdit":
        raise GateDeny("cannot mutate an existing Goal Contract with NotebookEdit")
    if tool_name in WRITE_FAMILY_TOOLS:
        if tinput.get("append") is True or tinput.get("Append") is True:
            raise GateDeny("cannot append to an existing Goal Contract; replace or edit it explicitly")
        content = tinput.get("content") if isinstance(tinput.get("content"), str) else tinput.get("CodeContent")
        if isinstance(content, str) and content.strip():
            return content
        raise GateDeny("cannot replace an existing Goal Contract with empty or missing content")
    if tool_name in EDIT_FAMILY_TOOLS:
        try:
            existing = disk_path.read_text(encoding="utf-8")
        except OSError:
            raise GateDeny("existing Goal Contract could not be read for amendment verification")
        edits = tinput.get("edits")
        if isinstance(edits, list) and edits:
            projected = existing
            for item in edits:
                if not isinstance(item, dict):
                    raise GateDeny("ambiguous or unresolvable edit on existing Goal Contract")
                old_s, new_s = _extract_edit_pair(item)
                nxt = _apply_one_edit(projected, old_s, new_s, _truthy_flag(item))
                if nxt is None:
                    raise GateDeny("ambiguous or unresolvable edit on existing Goal Contract")
                projected = nxt
            return projected
        old_s, new_s = _extract_edit_pair(tinput)
        nxt = _apply_one_edit(existing, old_s, new_s, _truthy_flag(tinput))
        if nxt is None:
            raise GateDeny("ambiguous or unresolvable edit on existing Goal Contract")
        return nxt
    raise GateDeny("unsupported tool mutation on existing Goal Contract")


def _check_contract_mutations(payload: dict, root: Path) -> None:
    """Intercept and validate mutations targeting `.agents/sessions/contracts/` before gated-path filtering."""
    tool_name = str(payload.get("tool_name") or "")
    tool_input = payload.get("tool_input")
    if not isinstance(tool_input, dict):
        return

    command = tool_input.get("command")
    if isinstance(command, str) and command:
        _check_bash_contract_mutations(command, root)

    file_candidates: list[str] = []
    for key in ("file_path", "path", "target_file", "TargetFile", "destination", "notebook_path"):
        val = tool_input.get(key)
        if isinstance(val, str) and val.strip():
            file_candidates.append(val.strip())

    seen_contracts: set[str] = set()
    for cand in file_candidates:
        for rel in _contract_rel_forms(cand, root):
            if not _is_contract_file_path(rel):
                continue
            key_rel = rel.casefold()
            if key_rel in seen_contracts:
                continue
            seen_contracts.add(key_rel)
            disk_path = root / rel

            if not _disk_path_exists(root, rel):
                # New contract creation: validate immediately if full text is carried; allow empty-body probe.
                if tool_name == "apply_patch":
                    exact = tool_input.get("post_image")
                    if isinstance(exact, str) and exact.strip():
                        _validate_contract_text(exact, root)
                elif tool_name in WRITE_FAMILY_TOOLS:
                    content = (
                        tool_input.get("content")
                        if isinstance(tool_input.get("content"), str)
                        else tool_input.get("CodeContent")
                    )
                    if isinstance(content, str) and content.strip():
                        _validate_contract_text(content, root)
                continue

            # Existing contract mutation: fail closed on symlinks, malformed-old, rollbacks, or unapproved widening.
            if disk_path.is_symlink() or not disk_path.is_file():
                raise GateDeny("existing Goal Contract must be a regular file, not a symlink")
            try:
                old_text = disk_path.read_text(encoding="utf-8")
                old_meta, _ = _parse_frontmatter(old_text)
                old_rev_raw = old_meta.get("revision")
                old_scope = old_meta.get("write_scope")
                if (
                    not isinstance(old_rev_raw, str)
                    or not old_rev_raw.isdigit()
                    or int(old_rev_raw) < 1
                    or not isinstance(old_scope, list)
                    or not old_scope
                    or not all(isinstance(g, str) and _normalize_grant(g) is not None for g in old_scope)
                ):
                    raise GateDeny("malformed")
                old_rev = int(old_rev_raw)
                old_approval = (
                    old_meta.get("owner_approval").strip()
                    if isinstance(old_meta.get("owner_approval"), str)
                    else ""
                )
            except (OSError, GateDeny):
                raise GateDeny("existing Goal Contract is malformed and cannot be safely diffed; manual owner repair is required")

            post_image = _project_contract_post_image(disk_path, tool_input, tool_name)
            new_info = _validate_contract_text(post_image, root)
            new_rev = int(new_info["revision"])
            new_scope = list(new_info["scope"])
            new_approval = str(new_info["owner_approval"])

            if new_rev < old_rev:
                raise GateDeny("contract revision cannot decrease")
            if _scope_widened(old_scope, new_scope):
                if new_rev <= old_rev:
                    raise GateDeny("widening Goal Contract write_scope requires raising revision with owner_approval")
                if not _is_valid_owner_approval(new_approval) or new_approval == old_approval:
                    raise GateDeny("widening Goal Contract write_scope requires a fresh owner_approval distinct from the prior revision")


# Runtimes fall back to these when they have no real session id; a contract under such a name
# would authorize every unidentified session at once.
UNBOUND_SESSION_IDS = frozenset({"unknown", "none", "null", "undefined", "default"})


def load_contract(root: Path, session_id: str) -> dict[str, object]:
    if not SAFE_SESSION_ID.fullmatch(session_id) or session_id.casefold() in UNBOUND_SESSION_IDS:
        raise GateDeny("payload carries no usable session_id")
    path = root.joinpath(*CONTRACT_DIR, f"{session_id}.md")
    if not path.exists():
        raise GateDeny(
            f"no approved Goal Contract recorded for session {session_id} "
            f"(expected .agents/sessions/contracts/{session_id}.md)"
        )
    if path.is_symlink() or not path.is_file():
        raise GateDeny("contract file must be a regular file, not a symlink")
    return _validate_contract_text(path.read_text(encoding="utf-8"), root, session_id=session_id)


def main() -> int:
    try:
        payload = json.load(sys.stdin)
        if not isinstance(payload, dict):
            raise GateDeny("payload is not a JSON object")
        root = Path(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()).resolve()
        # Check contract mutations first, without short-circuiting ordinary gated targets in mixed payloads.
        _check_contract_mutations(payload, root)
        targets = extract_gated_targets(payload, root)
        if not targets:
            return 0
        session_id = payload.get("session_id")
        contract = load_contract(root, session_id if isinstance(session_id, str) else "")
        outside = [t for t in targets if not any(_grant_covers(g, t) for g in contract["scope"])]
        if outside:
            raise GateDeny(
                f"target outside the approved write_scope (revision {contract['revision']}): " + ", ".join(outside[:3])
            )
        return 0
    except GateDeny as deny:
        sys.stderr.write(f"Blocked: Goal Contract gate: {deny}.\n{HOW_TO}")
        return 2
    except Exception as exc:  # fail closed: an installed gate never authorizes on its own error
        sys.stderr.write(f"Blocked: Goal Contract gate failed closed ({type(exc).__name__}).\n{HOW_TO}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
