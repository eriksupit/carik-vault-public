#!/usr/bin/env python3
"""PreToolUse guard: block broad staging, force-push, mixed session staging, and private-path leaks.

Reads the Claude Code hook JSON from stdin. Exits 2 on:
- broad staging (`git add`/`git stage` with `-A`, `--all`, `-u`, `--update`, combined short flags
  containing A/u, or whole-tree/wildcard pathspecs `.`, `./`, `:`, `:/`, `*`),
- force-push (`-f`, `--force`, `--force-with-lease`, `+ref`),
- mixing `.agents/sessions` with task files in the same `git add`/`git stage`,
- `git commit` with `-a`/`--all`/`-i`/`--include` (including combined short flags like `-am`),
- staging or committing denylisted private paths (`.agents/Incidents.md`, `.agents/incidents/**`
  except `.agents/incidents/.gitkeep`, `.agents/harness/**`, `.obsidian/appearance.json`),
- any raw command matching `\\bgit\\b` and `\\b(commit|push)\\b` when `git diff --cached --name-status`
  contains a denylisted private path (sole exception: deletion-only `D\\t.agents/Incidents.md` for
  the authorized sterile-template untrack).

Honest limit (R3): shell-command hook parsing is best-effort and cannot parse arbitrary shell
indirection; in Tier 1 Peer-Brains runs, `audit-writes.sh` (scanning staged entries and every
commit in `BASE_HEAD..HEAD`) is the deterministic post-run fence.

The git head is matched by basename, so `/usr/bin/git` and `git.exe` are covered.
Tokenizing uses POSIX `shlex`; native Windows quoting is unverified until P10.
"""
from __future__ import annotations

import json
import os
import posixpath
import re
import shlex
import subprocess
import sys

SEGMENT_SPLIT = re.compile(r"&&|\|\||;|\||\n")
GLOBAL_VALUE_FLAGS = ("-C", "-c", "--git-dir", "--work-tree")
WHOLE_TREE_PATHSPECS = {".", "./", ":", ":/"}
GIT_COMMIT_OR_PUSH_RE = re.compile(r"\bgit(?:\.exe)?\b.*\b(?:commit|push)\b", re.DOTALL)

DENYLIST_EXACT = frozenset({
    ".agents/incidents.md",
    ".obsidian/appearance.json",
    ".agents/incidents",
    ".agents/harness",
})
# Ancestor directories that cover denylisted private paths (RT-H1)
DENYLIST_ANCESTORS = frozenset({
    ".",
    ".agents",
    ".obsidian",
})
ALLOWLIST_EXACT = frozenset({
    ".agents/incidents/.gitkeep",
})


def _norm_rel(raw: str) -> str:
    s = raw.strip().strip("'\"").replace("\\", "/")
    if not s:
        return ""
    norm = posixpath.normpath(s)
    while norm.startswith("./"):
        norm = norm[2:]
    return norm.rstrip("/") if norm != "." else "."


def is_private_path(raw: str) -> bool:
    norm = _norm_rel(raw)
    if not norm:
        return False
    low = norm.casefold()
    if low in ALLOWLIST_EXACT:
        return False
    if low in DENYLIST_EXACT or low in DENYLIST_ANCESTORS or low.startswith(".agents/incidents/"):
        return True
    for exact in (".agents/incidents.md", ".obsidian/appearance.json", ".agents", ".obsidian"):
        if low.endswith("/" + exact):
            return True
    if "/.agents/incidents/" in low and not low.endswith("/.agents/incidents/.gitkeep"):
        return True
    if low.startswith(".agents/harness/") or "/.agents/harness/" in low:
        return True
    if low.endswith(("/.agents/incidents", "/.agents/harness")):
        return True
    return False


_SHELL_OPS = frozenset({"&&", "||", ";", "|", "\n"})


def _tokenize_segments(command: str) -> list[list[str]]:
    """Tokenize with shlex FIRST so quoted chains stay intact before splitting on &&/||/;/|/newline (RT-H1r)."""
    try:
        lex = shlex.shlex(command, posix=True, punctuation_chars=";&|\n")
        lex.whitespace_split = True
        lex.whitespace = " \t\r"
        raw_tokens = list(lex)
    except ValueError:
        raw_tokens = command.split()

    segments: list[list[str]] = []
    cur: list[str] = []
    for tok in raw_tokens:
        if tok in _SHELL_OPS:
            if cur:
                segments.append(cur)
                cur = []
        else:
            cur.append(tok)
    if cur:
        segments.append(cur)
    return segments


def _iter_shell_token_segments(command: str, *, _depth: int = 0):
    """Yield `(tokens, cur_cwd)` for flat and unwrapped shell wrapper commands, tracking `cd` (RT-H1r)."""
    if _depth > 3:
        return
    cur_cwd = ""
    for tokens in _tokenize_segments(command):
        if not tokens:
            continue
        if tokens[0] == "cd" and len(tokens) >= 2:
            target_dir = tokens[1].strip("'\"")
            joined = target_dir if target_dir.startswith("/") else (f"{cur_cwd}/{target_dir}" if cur_cwd else target_dir)
            norm = _norm_rel(joined)
            cur_cwd = "" if norm in ("", ".") else norm
            continue
        yield tokens, cur_cwd
        # Unwrap `sh -c '...'`, `bash -lc '...'`, `zsh -c '...'` AFTER shlex kept the quoted chain intact
        for idx, tok in enumerate(tokens[:-1]):
            base = os.path.basename(tok)
            if base in ("sh", "bash", "zsh") and idx + 2 < len(tokens):
                flag = tokens[idx + 1]
                if flag == "-c" or (re.fullmatch(r"-[A-Za-z]+", flag) and "c" in flag[1:]):
                    yield from _iter_shell_token_segments(tokens[idx + 2], _depth=_depth + 1)
                    break


def _git_args_with_cwd(command: str, subcommands: str | tuple[str, ...]):
    """Yield `(args, cur_cwd)` for every `git <subcommand>` simple command in `command`."""
    wanted = (subcommands,) if isinstance(subcommands, str) else subcommands
    for tokens, cur_cwd in _iter_shell_token_segments(command):
        head = next((i for i, t in enumerate(tokens) if os.path.basename(t) in ("git", "git.exe")), None)
        if head is None:
            continue
        rest = tokens[head + 1 :]
        eff_cwd = cur_cwd
        i = 0
        while i < len(rest) and rest[i].startswith("-"):
            if rest[i] == "-C" and i + 1 < len(rest):
                cdir = rest[i + 1]
                joined = cdir if cdir.startswith("/") else (f"{eff_cwd}/{cdir}" if eff_cwd else cdir)
                norm = _norm_rel(joined)
                eff_cwd = "" if norm in ("", ".") else norm
                i += 2
            else:
                i += 2 if rest[i] in GLOBAL_VALUE_FLAGS else 1
        if i < len(rest) and rest[i] in wanted:
            yield rest[i + 1 :], eff_cwd


def git_args(command: str, subcommands: str | tuple[str, ...]):
    """Yield the arguments of every `git <subcommand>` simple command in `command`."""
    for args, _ in _git_args_with_cwd(command, subcommands):
        yield args


def git_alias_bypass_check(command: str) -> str | None:
    """Reject inline `git -c alias.<name>=...` commands that smuggle commit/add/push flags (RT-H1)."""
    for tokens, _ in _iter_shell_token_segments(command):
        head = next((i for i, t in enumerate(tokens) if os.path.basename(t) in ("git", "git.exe")), None)
        if head is None:
            continue
        rest = tokens[head + 1 :]
        i = 0
        while i + 1 < len(rest):
            if rest[i] == "-c" and rest[i + 1].lower().startswith("alias."):
                return rest[i + 1]
            i += 1
    return None


def split_pathspecs(args: list[str]) -> tuple[list[str], list[str]]:
    """Separate option flags from pathspecs; everything after `--` is a pathspec."""
    flags: list[str] = []
    paths: list[str] = []
    after_dash_dash = False
    for a in args:
        if a == "--" and not after_dash_dash:
            after_dash_dash = True
        elif not after_dash_dash and a.startswith("-"):
            flags.append(a)
        else:
            paths.append(a)
    return flags, paths


def forced_push_check(command: str) -> str | None:
    for args in git_args(command, "push"):
        for a in args:
            if a in ("-f", "--force") or a.startswith("--force-with-lease") or a.startswith("+"):
                return a
            if re.fullmatch(r"-[A-Za-z]+", a) and "f" in a[1:]:
                return a
    return None


def session_path_mixed_check(command: str) -> bool:
    for args in git_args(command, ("add", "stage")):
        _, paths = split_pathspecs(args)
        session = [p.startswith(".agents/sessions") or ".agents/sessions/" in p for p in paths]
        if any(session) and not all(session):
            return True
    return False


def broad_git_add(command: str) -> str | None:
    for args in git_args(command, ("add", "stage")):
        flags, paths = split_pathspecs(args)
        for a in flags:
            if a in ("-A", "--all", "-u", "--update"):
                return a
            if re.fullmatch(r"-[A-Za-z]+", a) and ("A" in a[1:] or "u" in a[1:]):
                return a
        for p in paths:
            if p in WHOLE_TREE_PATHSPECS or "*" in p or "?" in p:
                return p
    return None


def _resolve_with_cwd(pathspec: str, cur_cwd: str) -> str:
    if not cur_cwd or pathspec.startswith("/") or pathspec.startswith(":"):
        return pathspec
    return f"{cur_cwd}/{pathspec}"


def private_staging_or_commit_flag_check(command: str) -> str | None:
    for args, cur_cwd in _git_args_with_cwd(command, ("add", "stage")):
        _, paths = split_pathspecs(args)
        for p in paths:
            resolved = _resolve_with_cwd(p, cur_cwd)
            if is_private_path(resolved):
                return f"private path `{resolved}`"

    commit_val_flags = {
        "-m", "--message", "-F", "--file", "-C", "--reuse-message",
        "-c", "--reedit-message", "--author", "--date", "-t", "--template", "-S", "--gpg-sign",
    }
    for args, cur_cwd in _git_args_with_cwd(command, "commit"):
        flags, _ = split_pathspecs(args)
        for a in flags:
            if a in ("-a", "--all", "-i", "--include"):
                return f"broad commit flag `{a}`"
            if re.fullmatch(r"-[A-Za-z]+", a) and ("a" in a[1:] or "i" in a[1:]):
                return f"broad commit flag `{a}`"
        after_dash = False
        i = 0
        while i < len(args):
            tok = args[i]
            if tok == "--" and not after_dash:
                after_dash = True
                i += 1
                continue
            if not after_dash:
                if tok in commit_val_flags:
                    i += 2
                    continue
                if tok.startswith("-"):
                    i += 1
                    continue
            resolved = _resolve_with_cwd(tok, cur_cwd)
            if is_private_path(resolved):
                return f"private path `{resolved}`"
            i += 1
    return None


def _extract_git_cwd(command: str) -> str:
    for segment in SEGMENT_SPLIT.split(command):
        try:
            tokens = shlex.split(segment)
        except ValueError:
            tokens = segment.split()
        head = next((i for i, t in enumerate(tokens) if os.path.basename(t) in ("git", "git.exe")), None)
        if head is None:
            continue
        rest = tokens[head + 1 :]
        i = 0
        while i + 1 < len(rest) and rest[i].startswith("-"):
            if rest[i] == "-C":
                return rest[i + 1]
            i += 2 if rest[i] in GLOBAL_VALUE_FLAGS else 1
    return os.getcwd()


def cached_private_path_check(command: str) -> str | None:
    """Inspect `git diff --cached --name-status` when raw command invokes git commit/push."""
    if not GIT_COMMIT_OR_PUSH_RE.search(command):
        return None
    cwd = _extract_git_cwd(command)
    try:
        res = subprocess.run(
            ["git", "diff", "--cached", "--name-status"],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except OSError:
        return None
    if res.returncode != 0:
        return None
    for line in res.stdout.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        status = parts[0].strip()
        paths = parts[1:]
        for p in paths:
            if not is_private_path(p):
                continue
            if status == "D" and _norm_rel(p).casefold() == ".agents/incidents.md":
                continue
            return f"staged private path `{p}` (status `{status}`)"
    return None


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        return 0  # never block on a parse failure
    command = (payload.get("tool_input") or {}).get("command", "")
    if not isinstance(command, str) or not command:
        return 0

    fp_flag = forced_push_check(command)
    if fp_flag:
        sys.stderr.write(
            f"Blocked: forced push is strictly prohibited (`{fp_flag}` violates team coordination and history immutability rules).\n"
        )
        return 2

    if session_path_mixed_check(command):
        sys.stderr.write(
            "Blocked: session continuity files cannot be staged together with project task files in the same commit.\n"
        )
        return 2

    flag = broad_git_add(command)
    if flag:
        sys.stderr.write(
            f"Blocked: broad staging `{flag}` violates the isolated-commit rule.\n"
            "Stage explicit task paths only: `git add -- <path>...` "
            "(see WORKFLOW.md, Isolated Git Commit and GitHub Push).\n"
        )
        return 2

    alias_val = git_alias_bypass_check(command)
    if alias_val:
        sys.stderr.write(
            f"Blocked: inline git alias `{alias_val}` is prohibited by the git-scope-guard.\n"
        )
        return 2

    priv = private_staging_or_commit_flag_check(command)
    if priv:
        sys.stderr.write(
            f"Blocked: {priv} is prohibited by the private-path release fence.\n"
            "Never stage or commit `.agents/Incidents.md`, `.agents/incidents/**`, `.agents/harness/**`, or `.obsidian/appearance.json`.\n"
        )
        return 2

    staged_priv = cached_private_path_check(command)
    if staged_priv:
        sys.stderr.write(
            f"Blocked: {staged_priv} violates the private-path release fence.\n"
            "Unstage private paths before committing or pushing.\n"
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
