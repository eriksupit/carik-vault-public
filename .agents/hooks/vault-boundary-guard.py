#!/usr/bin/env python3
"""PreToolUse guard: block any tool call that WRITES to a user path outside this vault.

AGENTS.md "Mandatory Project Boundary" owns the rule and SCOPE.md "Out of scope"
carries its scope clause: writing anywhere outside this vault — another vault, another
repository, a user-global store, a global configuration — requires separate explicit
owner authorization naming that target.

Those are cognitive rules, and a cognitive rule cannot be gated. This hook converts
the boundary into a filesystem fact so it CAN be gated: a WRITE to a path under the
user-home root that is not inside the vault is denied before the tool runs.

READING IS NOT GATED. Owner ruling of 2026-08-18 repealed the clause that made a read
count as operating in a foreign directory. One hook was enforcing two prohibitions of
very different weight — the write ban, which has a corruption incident behind it, and
a read ban, which had none — and the cheap one was being charged on every ordinary
call: an owner-supplied PDF in ~/Downloads, a sibling repository, an intake copy. The
split is by TOOL, not by path.

A vault this harness GENERATED is never written to. That prohibition is absolute and
untouched by the read repeal — see `GENERATED_VAULTS_ARE_NEVER_WRITABLE`.

Three branches:

  * A read-only tool (`Read`, `Grep`, `Glob`, `NotebookRead`) returns immediately with
    no path inspection at all.
  * A shell call is allowed to name an external path only when the whole command reads:
    every segment's head verb is in `READ_ONLY_HEADS`, no redirect or `tee` appears, and
    an inbound copy (`cp`/`rsync`/`install`) writes its destination inside the vault.
  * Everything else — `Write`, `Edit`, `NotebookEdit`, `apply_patch`, and any tool name
    this file does not recognise, including a missing one — takes the path sweep and the
    denial. Unknown fails closed.

System paths (/usr, /bin, /opt, /etc, /Library, /System, /dev, /var, /tmp) are not user
data and never blocked. The session scratchpad is allowed.

Standing exception, authorized by the owner on 2026-08-13: this vault's OWN
internal-memory mirror at `<home>/.claude/projects/<vault-slug>/memory/`. Governance
requires the durable memory surfaces to be synced together, and a boundary that blocks
the mirror guarantees the mirror goes stale — the failure this exception exists to
prevent. The opening is the narrowest that works: that one directory, derived from the
vault path rather than hardcoded, and nothing else under `~/.claude`.

Escape hatch, owner-controlled and deliberately manual: set

    VAULT_ALLOW_EXTERNAL=/absolute/prefix[<os.pathsep>/another/prefix]

to authorize a NAMED external WRITE target for that runtime process. Entries are
split on `os.pathsep` (`:` on POSIX, `;` on Windows) and relative entries are ignored.
Naming the target is exactly what SCOPE.md requires, so the authorization mechanism
mirrors the rule's wording. It is read from the environment of THIS process, which is
the agent runtime's environment — an inline `VAULT_ALLOW_EXTERNAL=... cmd` inside a
gated command does not reach it, so the variable has to be exported before the runtime
starts.

Portability is POSIX-first and proven on macOS only. `USER_ROOT`, the shell-token
scan, `ALWAYS_ALLOWED`, and the memory-mirror slug assume `/`-separated paths; on
native Windows the system temp directory sits under the user root and would be denied.
Native Windows behavior is unverified until the P10 test matrix.

Never blocks on a parse failure — a broken guard must not break the session.
"""
from __future__ import annotations

import codecs
import fnmatch
import json
import os
import re
import shlex
import stat
import sys
import unicodedata
from pathlib import Path

VAULT = Path(__file__).resolve().parent.parent.parent

# Paths under user root that are allowed even though they sit outside the vault.
ALWAYS_ALLOWED = (
    "/private/tmp/",
    "/tmp/",
    "/var/folders/",
)

# Sensitive zones outside the vault that are ALWAYS hard-denied even under --interactive-approval.
SENSITIVE_HOME_DIRS = (
    ".ssh",
    ".aws",
    ".gnupg",
    ".kube",
    ".config",
    ".gemini",
    ".codex",
    ".claude",
    "Library/LaunchAgents",
)
SAFE_HOME_SUBDIRS = (
    ".gemini/antigravity-cli/brain",
    ".gemini/antigravity/brain",
)
SENSITIVE_HOME_FILES = (
    ".netrc",
    ".zshrc",
    ".bashrc",
    ".bash_profile",
    ".zprofile",
    ".profile",
    ".npmrc",
    ".pypirc",
    ".gitconfig",
)

# Tool names that only ever read. Compared lowercased.
READ_ONLY_TOOLS = {
    "read", "grep", "glob", "notebookread",
    "read_image", "read_file", "view_file", "view_file_outline", "view_code_item",
    "find_by_name", "grep_search", "list_dir",
    "search_web", "web_search", "websearch", "webfetch", "read_url_content",
    "update_steps", "update_plan", "todowrite",
    "taskcreate", "taskupdate", "taskget", "tasklist",
    "ask_question", "askuserquestion", "request_user_input",
    "schedule", "manage_task", "command_status", "read_terminal",
    "list_resources", "read_resource", "list_mcp_resources", "read_mcp_resource",
    "listmcpresourcestool", "readmcpresourcetool", "view_image",
    "send_message", "invoke_subagent", "define_subagent", "manage_subagents",
    "task_boundary", "notify_user",
}

KNOWN_WRITE_TOOLS = {
    "write", "edit", "notebookedit", "apply_patch",
    "write_to_file", "write_file",
    "replace_file_content", "multi_replace_file_content", "edit_file",
}

# Runtime-managed artifact tools (lowercased) whose output path is controlled by
# the host runtime rather than a caller-supplied path parameter.
RUNTIME_MANAGED_ARTIFACT_TOOLS = {"generate_image"}
RUNTIME_ARTIFACT_ALLOWED_KEYS = frozenset({"Prompt", "ImageName", "AspectRatio", "ImagePaths"})
IMAGE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
ALLOWED_IMAGE_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif"})
MAX_IMAGE_PATHS = 16


def _norm_case(s: str) -> str:
    return unicodedata.normalize("NFC", s).casefold()


def _relative_to_norm(p: Path, base: Path) -> str | None:
    p_norm = _norm_case(p.as_posix()).rstrip("/")
    base_norm = _norm_case(base.as_posix()).rstrip("/")
    if p_norm == base_norm:
        return ""
    if p_norm.startswith(base_norm + "/"):
        return p_norm[len(base_norm) + 1:]
    return None

PATCH_HEADER_RE = re.compile(r"^\*\*\* (?:Add|Update|Delete) File:\s*(.+)$", re.MULTILINE)
PATCH_MOVE_RE = re.compile(r"^\*\*\* Move to:\s*(.+)$", re.MULTILINE)
UNIFIED_DIFF_FILE_RE = re.compile(r"^(?:\+\+\+|---)[ \t]+(.+)$", re.MULTILINE)


def _normalize_diff_path(raw_path: str, *, strip_ab: bool = False) -> str:
    s = raw_path.strip()
    if not s:
        return ""
    if s[0] in ('"', "'"):
        q = s[0]
        end = 1
        escaped = False
        while end < len(s):
            ch = s[end]
            if escaped:
                escaped = False
            elif ch == "\\" and q == '"':
                escaped = True
            elif ch == q:
                break
            end += 1
        inner = s[1:end]
        if q == '"' and "\\" in inner:
            try:
                inner = codecs.escape_decode(inner.encode("utf-8"))[0].decode("utf-8", errors="replace")
            except Exception:
                pass
        s = inner.strip().strip("'\"")
    else:
        s = s.split("\t", 1)[0].strip().strip("'\"")
    if s == "/dev/null":
        return ""
    if strip_ab and s.startswith(("a/", "b/")):
        s = s[2:].lstrip()
        if len(s) >= 2 and s[0] == s[-1] and s[0] in ('"', "'"):
            s = s[1:-1].strip()
    return s


def extract_patch_paths(tool_input: dict) -> list[str]:
    patch_text = ""
    for key in ("patch", "input", "command", "cmd", "diff", "content"):
        val = tool_input.get(key)
        if isinstance(val, str) and val:
            patch_text = val
            break
    if not patch_text:
        return []
    paths = [_normalize_diff_path(m.group(1)) for m in PATCH_HEADER_RE.finditer(patch_text)]
    paths.extend(_normalize_diff_path(m.group(1)) for m in PATCH_MOVE_RE.finditer(patch_text))
    paths = [p for p in paths if p]
    if not paths:
        paths = [
            p
            for m in UNIFIED_DIFF_FILE_RE.finditer(patch_text)
            for p in (_normalize_diff_path(m.group(1), strip_ab=True),)
            if p
        ]
    return list(dict.fromkeys(paths))

BASH_TOOLS = {"bash", "shell", "run_command"}

# Allowlist of shell readers
READ_ONLY_HEADS = {
    "cat", "head", "tail", "less", "more", "ls", "wc", "file", "stat", "du",
    "find", "grep", "egrep", "fgrep", "rg", "diff", "cmp", "md5", "shasum",
    "basename", "dirname", "realpath", "echo", "pwd", "which", "test",
    "true", "false", ":", "[", "[[",
}
GIT_READ_SUBCOMMANDS = {"log", "status", "diff", "show", "blame", "ls-files", "rev-parse"}
COPY_HEADS = {"cp", "rsync", "install"}

SEGMENT_SPLIT = re.compile(r"\|\||&&|;|\||\n")
REDIRECT_TARGET = re.compile(r"\d*>{1,2}\s*([^\s;|&]+)")
ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
GIT_VALUE_FLAGS = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path"}
CONTROL_PREFIXES = {"if", "elif", "then", "else", "do", "done", "fi", "esac", "while",
                    "until", "{", "}", "!", "time"}
CONTROL_WORD_LISTS = {"for", "case", "select"}
SUBSTITUTION = re.compile(r"\$\(|`")
FIND_WRITE_ACTIONS = {"-delete", "-exec", "-execdir", "-ok", "-okdir",
                      "-fls", "-fprint", "-fprint0", "-fprintf"}

ENV_VALUE_FLAGS = {"-u", "-C", "--chdir"}
NICE_VALUE_FLAGS = {"-n"}


def unwrap_command_tokens(tokens: list[str]) -> list[str]:
    """Unwrap variable assignments, shell control keywords, and command wrappers with their flags/arguments."""
    idx = 0
    while idx < len(tokens):
        tok = tokens[idx]
        if ASSIGNMENT.match(tok) or tok in CONTROL_PREFIXES:
            idx += 1
            continue
        if tok == "command":
            idx += 1
            while idx < len(tokens):
                t = tokens[idx]
                if t == "--":
                    idx += 1
                    break
                if t.startswith("-") and t != "-":
                    idx += 1
                    continue
                break
            continue
        if tok == "env":
            idx += 1
            while idx < len(tokens):
                t = tokens[idx]
                if t == "--":
                    idx += 1
                    break
                if ASSIGNMENT.match(t):
                    idx += 1
                    continue
                if t in ("-S", "--split-string"):
                    idx += 1
                    if idx < len(tokens):
                        split_str = tokens[idx]
                        idx += 1
                        try:
                            injected = shlex.split(split_str)
                            tokens = tokens[:idx] + injected + tokens[idx:]
                        except ValueError:
                            pass
                    continue
                if t.startswith("-S") and len(t) > 2:
                    split_str = t[3:] if t.startswith("-S=") else t[2:]
                    idx += 1
                    try:
                        injected = shlex.split(split_str)
                        tokens = tokens[:idx] + injected + tokens[idx:]
                    except ValueError:
                        pass
                    continue
                if t.startswith("--split-string="):
                    split_str = t.split("=", 1)[1]
                    idx += 1
                    try:
                        injected = shlex.split(split_str)
                        tokens = tokens[:idx] + injected + tokens[idx:]
                    except ValueError:
                        pass
                    continue
                if t in ENV_VALUE_FLAGS:
                    idx += 2  # skip flag and its option argument (-u FOO, -C /dir)
                    continue
                if any(t.startswith(f"{vf}=") for vf in ("--chdir",)):
                    idx += 1
                    continue
                if t.startswith("-") and t != "-":
                    idx += 1
                    continue
                break
            continue
        if tok == "nice":
            idx += 1
            while idx < len(tokens):
                t = tokens[idx]
                if t == "--":
                    idx += 1
                    break
                if t in NICE_VALUE_FLAGS:
                    idx += 2
                    continue
                if t.startswith("-") and t != "-":
                    idx += 1
                    continue
                break
            continue
        if tok in ("nohup", "exec", "builtin"):
            idx += 1
            while idx < len(tokens):
                t = tokens[idx]
                if t == "--":
                    idx += 1
                    break
                if t.startswith("-") and t != "-":
                    idx += 1
                    continue
                break
            continue
        break
    return tokens[idx:]


def memory_mirror_prefix() -> str:
    """This vault's own internal-memory mirror directory, derived from the vault path."""
    slug = str(VAULT).replace("/", "-")
    return str(Path.home() / ".claude" / "projects" / slug / "memory") + "/"


USER_ROOT = str(Path.home().parent)
PATH_TOKEN = re.compile(re.escape(USER_ROOT) + r"/[^\s'\"`,;:()\[\]{}<>|&]+", re.IGNORECASE)
TILDE_TOKEN = re.compile(r"~[^\s'\"`,;:()\[\]{}<>|&]*")


def GENERATED_VAULTS_ARE_NEVER_WRITABLE() -> None:
    """THE HARNESS NEVER CHANGES A VAULT IT GENERATED. NOT ONE FILE."""


MUTATING_HEADS = {
    "cp", "mv", "tee", "touch", "sed", "install", "rm", "truncate", "mkdir",
}
INTERPRETERS = {"python", "python3", "perl", "ruby", "node", "bash", "sh", "zsh"}
INTERPRETER_EVAL_FLAGS = {"-c", "-e"}
INLINE_EXTERNAL_WRITE_MARKERS = (
    "Path.home()", "os.path.expanduser", "os.environ['HOME']", 'os.environ["HOME"]',
    "os.environ.get('HOME')", 'os.environ.get("HOME")', "$ENV{HOME}",
)
INLINE_MUTATION_PATTERNS = re.compile(
    r"(?:"
    r"open\s*\([^)]*['\"][wa\+x]"     # open() in write/append/create mode
    r"|\.write\s*\("                  # .write()
    r"|\.writelines\s*\("             # .writelines()
    r"|write_text\s*\("               # Path.write_text()
    r"|write_bytes\s*\("              # Path.write_bytes()
    r"|os\.(?:remove|unlink|rmdir|mkdir|makedirs|rename|replace)\s*\("
    r"|shutil\.(?:rmtree|copy|move)\s*\("
    r"|fs\.(?:write|append|unlink|rm|mkdir|rename)"
    r"|File\.(?:write|open)\s*\("
    r"|FileUtils\."
    r"|open\s*\([^)]*>\s*"            # Perl open with >
    r")"
)


def _expand_shell_token(tok: str, current_dir: Path) -> str:
    return (
        tok.replace("${HOME}", str(Path.home()))
        .replace("$HOME", str(Path.home()))
        .replace("~", str(Path.home()))
        .replace("${PWD}", str(current_dir))
        .replace("$PWD", str(current_dir))
        .replace("$(pwd)", str(current_dir))
        .replace("`pwd`", str(current_dir))
    )


def _allow_external_targets() -> tuple[str, str]:
    target_lex = _norm_case(os.path.abspath(VAULT / ".agents" / "allow-external"))
    target_res = _norm_case(str((VAULT / ".agents" / "allow-external").resolve()))
    return target_lex, target_res


def is_allow_external_target(path_str: str, cwd: Path | None = None) -> bool:
    try:
        raw = path_str.strip().strip("'\"")
        if not raw:
            return False
        base = cwd if cwd is not None else VAULT
        p = Path(raw).expanduser()
        lexical = Path(os.path.abspath(p if p.is_absolute() else base / p))
        try:
            resolved = lexical.resolve()
        except Exception:
            resolved = lexical
        target_lex, target_res = _allow_external_targets()
        return (
            _norm_case(str(lexical)) in (target_lex, target_res)
            or _norm_case(str(resolved)) in (target_lex, target_res)
        )
    except Exception:
        return False


def _is_agents_dir_or_ancestor(path_str: str, cwd: Path | None = None) -> bool:
    try:
        raw = path_str.strip().strip("'\"")
        if not raw:
            return False
        base = cwd if cwd is not None else VAULT
        p = Path(raw).expanduser()
        lexical = Path(os.path.abspath(p if p.is_absolute() else base / p))
        try:
            resolved = lexical.resolve()
        except Exception:
            resolved = lexical
        vault_lex = _norm_case(os.path.abspath(VAULT)).rstrip("/")
        vault_res = _norm_case(str(VAULT.resolve())).rstrip("/")
        agents_lex = _norm_case(os.path.abspath(VAULT / ".agents")).rstrip("/")
        agents_res = _norm_case(str((VAULT / ".agents").resolve())).rstrip("/")
        protected_dirs = {vault_lex, vault_res, agents_lex, agents_res}
        for cand in (lexical, resolved):
            c_norm = _norm_case(str(cand)).rstrip("/")
            if c_norm in protected_dirs:
                return True
        return False
    except Exception:
        return False


def _glob_matches_allow_external(tok: str, cwd: Path) -> bool:
    if not any(ch in tok for ch in ("*", "?", "[")):
        return False
    raw = tok.strip().strip("'\"")
    if not raw:
        return False
    exp = _expand_shell_token(raw, cwd)
    p = Path(exp).expanduser()
    pat_abs = os.path.abspath(str(p) if p.is_absolute() else os.path.join(str(cwd), str(p)))
    pat_norm = _norm_case(pat_abs).rstrip("/")
    pat_parts = [part for part in pat_norm.split("/") if part]
    for target in _allow_external_targets():
        t_norm = target.rstrip("/")
        if "**" in pat_parts:
            if fnmatch.fnmatchcase(t_norm, pat_norm):
                return True
            continue
        t_parts = [part for part in t_norm.split("/") if part]
        if len(pat_parts) == len(t_parts) and all(
            fnmatch.fnmatchcase(tp, pp) for tp, pp in zip(t_parts, pat_parts)
        ):
            return True
    return False


def _expand_braces(tok: str, max_expansions: int = 64) -> list[str]:
    """Bounded shell brace expansion for {a,b} alternatives (skips ${VAR})."""
    results = [tok]
    while len(results) < max_expansions:
        changed = False
        next_results: list[str] = []
        for item in results:
            start = -1
            depth = 0
            comma_positions: list[int] = []
            end = -1
            for idx, ch in enumerate(item):
                if ch == "{" and (idx == 0 or item[idx - 1] != "$"):
                    if start == -1:
                        start = idx
                        depth = 1
                        comma_positions = []
                    else:
                        depth += 1
                elif ch == "," and start != -1 and depth == 1:
                    comma_positions.append(idx)
                elif ch == "}" and start != -1:
                    depth -= 1
                    if depth == 0:
                        if comma_positions:
                            end = idx
                            break
                        start = -1
                        comma_positions = []
            if start != -1 and end != -1 and comma_positions:
                prefix = item[:start]
                suffix = item[end + 1:]
                alts: list[str] = []
                prev = start + 1
                for cpos in comma_positions:
                    alts.append(item[prev:cpos])
                    prev = cpos + 1
                alts.append(item[prev:end])
                changed = True
                for alt in alts:
                    if len(next_results) >= max_expansions:
                        break
                    next_results.append(prefix + alt + suffix)
            else:
                next_results.append(item)
            if len(next_results) >= max_expansions:
                break
        results = next_results
        if not changed:
            break
    return results


def _extract_allow_external_candidates(tok: str) -> list[str]:
    cands = [tok]
    if "=" in tok:
        rhs = tok.split("=", 1)[1]
        if rhs:
            cands.append(rhs)
    for sub in re.findall(r"[^\s'\"`;:()\[\]<>|&]+", tok):
        if sub not in cands:
            cands.append(sub)
        if "=" in sub:
            rhs = sub.split("=", 1)[1]
            if rhs and rhs not in cands:
                cands.append(rhs)
    expanded_cands: list[str] = []
    for c in cands:
        for alt in _expand_braces(c):
            if alt not in expanded_cands:
                expanded_cands.append(alt)
    return expanded_cands


def _bash_references_allow_external(
    segment: str,
    tokens: list[str],
    cwd: Path,
    _depth: int = 0,
) -> bool:
    # (a) Direct path candidates, brace expansions, & (d) glob tokens matching .agents/allow-external (verb-independent)
    scan_tokens = tokens if tokens else re.findall(r"[^\s'\"`;:()\[\]<>|&]+", segment)
    for tok in scan_tokens:
        for cand in _extract_allow_external_candidates(tok):
            exp = _expand_shell_token(cand, cwd)
            if is_allow_external_target(exp, cwd=cwd) or _glob_matches_allow_external(exp, cwd):
                return True

    if not tokens:
        return False

    head = os.path.basename(tokens[0])

    # Recurse into shell -c payload strings (bash/sh/zsh -c "...") so forms (b)/(c) apply inside nested shells
    if _depth < 3 and head in ("bash", "sh", "zsh"):
        idx = 1
        while idx < len(tokens):
            t = tokens[idx]
            if t == "--":
                break
            if t == "-c" or (t.startswith("-") and not t.startswith("--") and "c" in t[1:]):
                if idx + 1 < len(tokens):
                    sub_cmd = tokens[idx + 1]
                    sub_cwd = cwd
                    for sub_seg in SEGMENT_SPLIT.split(sub_cmd):
                        for r_target in REDIRECT_TARGET.findall(sub_seg):
                            if r_target.startswith("&"):
                                continue
                            for alt in _expand_braces(r_target.strip("'\"")):
                                r_exp = _expand_shell_token(alt, sub_cwd)
                                if is_allow_external_target(r_exp, cwd=sub_cwd) or _glob_matches_allow_external(r_exp, sub_cwd):
                                    return True
                        try:
                            sub_toks = unwrap_command_tokens(shlex.split(sub_seg))
                        except ValueError:
                            if _bash_references_allow_external(sub_seg, [], sub_cwd, _depth=_depth + 1):
                                return True
                            continue
                        if _bash_references_allow_external(sub_seg, sub_toks, sub_cwd, _depth=_depth + 1):
                            return True
                        if sub_toks and os.path.basename(sub_toks[0]) in ("cd", "pushd"):
                            cd_args = [a for a in sub_toks[1:] if not a.startswith("-") and a != "--"]
                            cd_dest = _expand_shell_token(cd_args[0] if cd_args else "~", sub_cwd)
                            try:
                                sub_cwd = (
                                    Path(cd_dest).resolve()
                                    if Path(cd_dest).is_absolute()
                                    else (sub_cwd / cd_dest).resolve()
                                )
                            except Exception:
                                pass
                break
            idx += 1

    # (b) Mutating copy/move/link commands targeting .agents/ or an ancestor
    if head in ("cp", "mv", "install", "ln", "rsync"):
        target_dirs: list[str] = []
        positionals: list[str] = []
        has_recursive_flag = False
        idx = 1
        end_opts = False
        while idx < len(tokens):
            t = tokens[idx]
            if not end_opts and t == "--":
                end_opts = True
                idx += 1
                continue
            if not end_opts and t in ("-t", "--target-directory"):
                if idx + 1 < len(tokens):
                    target_dirs.append(_expand_shell_token(tokens[idx + 1], cwd))
                    idx += 2
                    continue
            if not end_opts and t.startswith("--target-directory="):
                target_dirs.append(_expand_shell_token(t.split("=", 1)[1], cwd))
                idx += 1
                continue
            if not end_opts and t.startswith("-") and t != "-":
                if t in ("--recursive", "--archive") or (
                    not t.startswith("--") and any(ch in t[1:] for ch in ("r", "R", "a"))
                ):
                    has_recursive_flag = True
                idx += 1
                continue
            positionals.append(_expand_shell_token(t, cwd))
            idx += 1
        if len(positionals) >= 2:
            target_dirs.append(positionals[-1])
        sources = positionals[:-1] if len(positionals) >= 2 else positionals
        if any(_is_agents_dir_or_ancestor(d, cwd=cwd) for d in target_dirs):
            if head == "rsync" or has_recursive_flag:
                return True
            for src in sources:
                if src.endswith("/") or src.endswith("/.") or src == ".":
                    return True
                src_base = _norm_case(os.path.basename(src.rstrip("/")))
                if src_base in ("allow-external", ".agents"):
                    return True

    # (c) Archive/directory extraction targeting .agents/ or an ancestor up to the vault root
    if head == "tar":
        dests: list[str] = []
        extracting = False
        idx = 1
        while idx < len(tokens):
            t = tokens[idx]
            if t in ("-C", "--directory"):
                if idx + 1 < len(tokens):
                    dests.append(_expand_shell_token(tokens[idx + 1], cwd))
                    idx += 2
                    continue
            elif t.startswith("--directory="):
                dests.append(_expand_shell_token(t.split("=", 1)[1], cwd))
            elif t.startswith("-C") and len(t) > 2:
                dests.append(_expand_shell_token(t[2:], cwd))
            elif t in ("-x", "--extract") or (t.startswith("-") and not t.startswith("--") and "x" in t[1:]):
                extracting = True
            elif idx == 1 and not t.startswith("-") and "x" in t:
                extracting = True
            idx += 1
        if extracting or dests:
            targets = dests if dests else [str(cwd)]
            if any(_is_agents_dir_or_ancestor(d, cwd=cwd) for d in targets):
                return True

    if head == "unzip":
        dests = []
        list_or_test = False
        idx = 1
        while idx < len(tokens):
            t = tokens[idx]
            if t == "-d" and idx + 1 < len(tokens):
                dests.append(_expand_shell_token(tokens[idx + 1], cwd))
                idx += 2
                continue
            elif t.startswith("-d") and len(t) > 2:
                dests.append(_expand_shell_token(t[2:], cwd))
            elif t in ("-l", "-t", "-Z"):
                list_or_test = True
            idx += 1
        if not list_or_test:
            targets = dests if dests else [str(cwd)]
            if any(_is_agents_dir_or_ancestor(d, cwd=cwd) for d in targets):
                return True

    if head == "ditto":
        ditto_pos = [_expand_shell_token(t, cwd) for t in tokens[1:] if t != "--" and not t.startswith("-")]
        if len(ditto_pos) >= 2 and _is_agents_dir_or_ancestor(ditto_pos[-1], cwd=cwd):
            return True

    if head == "pax":
        has_r = False
        has_w = False
        pax_pos: list[str] = []
        idx = 1
        while idx < len(tokens):
            t = tokens[idx]
            if t in ("-f", "-s", "-b", "-x"):
                idx += 2
                continue
            if t.startswith("-") and t != "-":
                if "r" in t[1:]:
                    has_r = True
                if "w" in t[1:]:
                    has_w = True
                idx += 1
                continue
            pax_pos.append(_expand_shell_token(t, cwd))
            idx += 1
        if has_r:
            pax_target = pax_pos[-1] if (has_w and pax_pos) else str(cwd)
            if _is_agents_dir_or_ancestor(pax_target, cwd=cwd):
                return True

    if head == "cpio":
        has_i = False
        dests = []
        idx = 1
        while idx < len(tokens):
            t = tokens[idx]
            if t in ("-D", "--directory") and idx + 1 < len(tokens):
                dests.append(_expand_shell_token(tokens[idx + 1], cwd))
                idx += 2
                continue
            elif t.startswith("--directory="):
                dests.append(_expand_shell_token(t.split("=", 1)[1], cwd))
            elif t in ("-i", "--extract") or (t.startswith("-") and not t.startswith("--") and "i" in t[1:]):
                has_i = True
            idx += 1
        if has_i:
            targets = dests if dests else [str(cwd)]
            if any(_is_agents_dir_or_ancestor(d, cwd=cwd) for d in targets):
                return True

    return False


def is_foreign_sessions_target(path_str: str) -> bool:
    try:
        raw = path_str.strip().strip("'\"")
        if not raw:
            return False
        p = Path(raw).expanduser()
        lexical = Path(os.path.abspath(p if p.is_absolute() else VAULT / p))
        try:
            resolved = lexical.resolve()
        except Exception:
            resolved = lexical
        vault_sessions_norm = _norm_case(str((VAULT / ".agents" / "sessions").resolve()))
        for cand in (lexical, resolved):
            p_norm = _norm_case(cand.as_posix())
            if "/.agents/sessions" in p_norm and not (
                p_norm == vault_sessions_norm or p_norm.startswith(vault_sessions_norm + "/")
            ):
                return True
        return False
    except Exception:
        return False


def allowed_prefixes() -> list[str]:
    prefixes = [str(VAULT), memory_mirror_prefix()]
    allow_file = VAULT / ".agents" / "allow-external"
    if allow_file.is_symlink():
        sys.stderr.write(f"[vault-boundary-guard] WARN: refusing symlinked {allow_file}\n")
    else:
        fd: int | None = None
        try:
            flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
            fd = os.open(str(allow_file), flags)
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
                sys.stderr.write(
                    f"[vault-boundary-guard] WARN: refusing non-regular or hard-linked {allow_file} "
                    f"(mode={oct(st.st_mode)}, nlink={st.st_nlink})\n"
                )
                os.close(fd)
                fd = None
            else:
                with os.fdopen(fd, "r", encoding="utf-8") as fh:
                    fd = None
                    for line in fh.read().splitlines():
                        line = line.strip()
                        if not line or line.startswith("#"):
                            continue
                        if line.startswith("~"):
                            prefixes.append(str(Path(line).expanduser()))
                        elif Path(line).is_absolute():
                            prefixes.append(line)
                        else:
                            prefixes.append(str((VAULT / line).resolve()))
        except FileNotFoundError:
            pass
        except Exception as err:
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass
            sys.stderr.write(f"[vault-boundary-guard] WARN: failed reading {allow_file}: {err}\n")
    extra = os.environ.get("VAULT_ALLOW_EXTERNAL", "")
    prefixes.extend(p for p in (part.strip() for part in extra.split(os.pathsep)) if Path(p).is_absolute())
    return prefixes


def is_external(token: str, prefixes: list[str], cwd: Path | None = None) -> bool:
    if cwd is None:
        cwd = VAULT
    candidate = token.strip().strip("'\"")
    if len(candidate) > 2 and (candidate.endswith(",") or candidate.endswith(";")):
        candidate = candidate.rstrip(",;")
    if candidate.startswith("~"):
        candidate = str(Path(candidate).expanduser())
    elif not Path(candidate).is_absolute():
        try:
            candidate = str((cwd / candidate).resolve())
        except Exception as err:
            sys.stderr.write(f"[vault-boundary-guard] WARN: failed resolving candidate path '{candidate}': {err}\n")
            return False
    else:
        try:
            candidate = str(Path(candidate).resolve())
        except Exception:
            pass
    cand_norm = _norm_case(candidate)
    user_root_norm = _norm_case(USER_ROOT + os.sep)
    if not cand_norm.startswith(user_root_norm):
        return False
    if any(cand_norm.startswith(_norm_case(p)) for p in ALWAYS_ALLOWED):
        return False
    return not any(
        cand_norm == _norm_case(p.rstrip(os.sep))
        or cand_norm.startswith(_norm_case(p.rstrip(os.sep)) + os.sep)
        for p in prefixes
    )


def git_subcommand(tokens: list[str]) -> str:
    index = 1
    while index < len(tokens):
        token = tokens[index]
        if token in GIT_VALUE_FLAGS:
            index += 2
            continue
        if token.startswith("-"):
            index += 1
            continue
        return token
    return ""


def bash_reads_only(command: str) -> bool:
    if SUBSTITUTION.search(command):
        return False
    prefixes = allowed_prefixes()
    for target in REDIRECT_TARGET.findall(command):
        if target.startswith("&"):
            continue  # file descriptor dupe
        if is_external(target, prefixes):
            return False
    for segment in SEGMENT_SPLIT.split(command):
        try:
            tokens = shlex.split(segment)
        except ValueError:
            return False
        tokens = unwrap_command_tokens(tokens)
        if not tokens:
            continue
        if tokens[0] in CONTROL_WORD_LISTS:
            continue
        head = os.path.basename(tokens[0])
        if head == "git":
            if git_subcommand(tokens) not in GIT_READ_SUBCOMMANDS:
                return False
        elif head == "find":
            if any(token in FIND_WRITE_ACTIONS for token in tokens[1:]):
                return False
        elif head in COPY_HEADS:
            if len(tokens) < 2 or is_external(tokens[-1], prefixes):
                return False
        elif head not in READ_ONLY_HEADS:
            return False
    return True


def offending_paths(payload: dict) -> list[str]:
    tool_input = payload.get("tool_input") or {}
    if not isinstance(tool_input, dict):
        return []
    
    prefixes = allowed_prefixes()
    offenders: list[str] = []

    for key in ("file_path", "path", "target_file", "TargetFile", "destination", "notebook_path", "target"):
        val = tool_input.get(key)
        if isinstance(val, str) and val.strip():
            candidate = val.strip().rstrip(".,'\"")
            if is_external(candidate, prefixes) and candidate not in offenders:
                offenders.append(candidate)

    if str(payload.get("tool_name") or "").lower() == "apply_patch":
        for p_cand in extract_patch_paths(tool_input):
            candidate = p_cand.strip().rstrip(".,'\"")
            if is_external(candidate, prefixes):
                try:
                    resolved_c = str((VAULT / candidate).resolve()) if not Path(candidate).expanduser().is_absolute() else candidate
                except Exception:
                    resolved_c = candidate
                if resolved_c not in offenders:
                    offenders.append(resolved_c)

    haystack: list[str] = []
    for key in ("command", "file_path", "path", "notebook_path", "pattern", "TargetFile", "target_file"):
        value = tool_input.get(key)
        if isinstance(value, str) and value:
            haystack.append(value)
    if not haystack:
        return offenders

    expanded_haystack: list[str] = []
    for text in haystack:
        expanded_haystack.append(text)
        expanded = (
            text.replace("${HOME}", str(Path.home()))
            .replace("$HOME", str(Path.home()))
            .replace("~", str(Path.home()))
            .replace("${PWD}", str(VAULT))
            .replace("$PWD", str(VAULT))
            .replace("$(pwd)", str(VAULT))
            .replace("`pwd`", str(VAULT))
        )
        if expanded != text:
            expanded_haystack.append(expanded)

    for text in expanded_haystack:
        for match in PATH_TOKEN.findall(text):
            candidate = match.rstrip(".,'\"")
            if is_external(candidate, prefixes) and candidate not in offenders:
                offenders.append(candidate)
        for match in TILDE_TOKEN.findall(text):
            candidate = match.rstrip(".,'\"")
            if is_external(candidate, prefixes) and candidate not in offenders:
                offenders.append(candidate)
        # Traversal checks for non-command targets (command strings are CWD-evaluated in main)
        if "command" not in tool_input or text != tool_input.get("command"):
            for match in re.findall(r"(?:[^\s'\"`,;:()\[\]{}<>|&]*/)*\.\.(?:/[^\s'\"`,;:()\[\]{}<>|&]*)*", text):
                candidate = match.rstrip(".,'\"")
                if is_external(candidate, prefixes):
                    try:
                        resolved = str((VAULT / candidate).resolve())
                    except Exception:
                        resolved = candidate
                    if resolved not in offenders:
                        offenders.append(resolved)
    return offenders


def _is_sensitive_external_path(path_str: str) -> bool:
    raw = path_str.strip().strip("'\"")
    if not raw:
        return False
    expanded = Path(raw).expanduser()
    lexical = Path(os.path.abspath(expanded if expanded.is_absolute() else VAULT / expanded))
    try:
        resolved = lexical.resolve()
    except Exception:
        resolved = lexical

    home_lexical = Path(os.path.abspath(Path.home()))
    home_resolved = Path.home().resolve()
    safe_subs_norm = tuple(_norm_case(sub) for sub in SAFE_HOME_SUBDIRS)
    sens_dirs_norm = tuple(_norm_case(d) for d in SENSITIVE_HOME_DIRS)
    sens_files_norm = frozenset(_norm_case(f) for f in SENSITIVE_HOME_FILES)

    for p in (lexical, resolved):
        name_norm = _norm_case(p.name)
        if name_norm == ".env" or name_norm.startswith(".env."):
            return True
        if ".agents/allow-external" in _norm_case(p.as_posix()):
            return True
        for home in (home_lexical, home_resolved):
            rel_posix = _relative_to_norm(p, home)
            if rel_posix is None:
                continue
            if not rel_posix:
                return True
            if any(rel_posix == sub or rel_posix.startswith(sub + "/") for sub in safe_subs_norm):
                continue
            if any(rel_posix == d or rel_posix.startswith(d + "/") for d in sens_dirs_norm):
                return True
            if "/" not in rel_posix and rel_posix in sens_files_norm:
                return True
    return False


def _is_inside_allowed_media_root(p: Path) -> bool:
    vault_lexical = Path(os.path.abspath(VAULT))
    vault_resolved = VAULT.resolve()
    for vroot in (vault_lexical, vault_resolved):
        rel_v = _relative_to_norm(p, vroot)
        if rel_v is not None and rel_v != "":
            return True

    home_lexical = Path(os.path.abspath(Path.home()))
    home_resolved = Path.home().resolve()
    safe_subs_norm = tuple(_norm_case(sub) for sub in SAFE_HOME_SUBDIRS)
    for home in (home_lexical, home_resolved):
        rel_h = _relative_to_norm(p, home)
        if rel_h is None or not rel_h:
            continue
        if any(rel_h == sub or rel_h.startswith(sub + "/") for sub in safe_subs_norm):
            return True
    return False


def _validate_runtime_managed_artifact(tool: str, raw_input: object) -> tuple[bool, str]:
    if not isinstance(raw_input, dict):
        return False, "input must be a JSON object"
    unknown_keys = set(raw_input.keys()) - RUNTIME_ARTIFACT_ALLOWED_KEYS
    if unknown_keys:
        return False, "unsupported argument keys"

    prompt = raw_input.get("Prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        return False, "Prompt must be a non-empty string"

    if "AspectRatio" in raw_input:
        aspect = raw_input.get("AspectRatio")
        if not isinstance(aspect, str) or not aspect.strip():
            return False, "AspectRatio must be a non-empty string"

    if "ImageName" in raw_input:
        img_name = raw_input.get("ImageName")
        if not isinstance(img_name, str) or not IMAGE_NAME_RE.fullmatch(img_name):
            return False, "ImageName failed allowlist"

    if "ImagePaths" in raw_input:
        raw_paths = raw_input.get("ImagePaths")
        if isinstance(raw_paths, str):
            if not raw_paths.strip():
                return False, "ImagePaths string must be non-empty"
            path_items: list[str] = [raw_paths]
        elif isinstance(raw_paths, list):
            if len(raw_paths) > MAX_IMAGE_PATHS:
                return False, "ImagePaths exceeds maximum item count"
            path_items = []
            for item in raw_paths:
                if not isinstance(item, str) or not item.strip():
                    return False, "ImagePaths elements must be non-empty strings"
                path_items.append(item)
        else:
            return False, "ImagePaths must be a string or list of strings"

        for item in path_items:
            if "\x00" in item:
                return False, "ImagePaths contains invalid control character"
            if _is_sensitive_external_path(item):
                return False, "ImagePaths targets sensitive path"
            expanded = Path(item.strip()).expanduser()
            lexical = Path(os.path.abspath(expanded if expanded.is_absolute() else VAULT / expanded))
            try:
                resolved = lexical.resolve()
            except Exception:
                return False, "ImagePaths resolution failed"
            if not _is_inside_allowed_media_root(lexical) or not _is_inside_allowed_media_root(resolved):
                return False, "ImagePaths outside allowed vault or brain roots"
            if _norm_case(lexical.suffix) not in ALLOWED_IMAGE_EXTENSIONS or _norm_case(resolved.suffix) not in ALLOWED_IMAGE_EXTENSIONS:
                return False, "ImagePaths requires allowed image extension"

    return True, "ok"


def _parse_cli_mode() -> tuple[bool, str]:
    interactive = "--interactive-approval" in sys.argv[1:]
    runtime = ""
    for arg in sys.argv[1:]:
        if arg.startswith("--runtime="):
            runtime = arg.split("=", 1)[1].strip().lower()
    return interactive, runtime


INTERPRETER_ARG_FLAGS = {"-W", "-X", "-I", "--include", "-r", "--require"}


def _expand_home_and_pwd(tok: str, current_dir: Path) -> str:
    return (
        tok.replace("${HOME}", str(Path.home()))
        .replace("$HOME", str(Path.home()))
        .replace("~", str(Path.home()))
        .replace("${PWD}", str(current_dir))
        .replace("$PWD", str(current_dir))
        .replace("$(pwd)", str(current_dir))
        .replace("`pwd`", str(current_dir))
    )


def _interpreter_script_token(tokens: list[str]) -> str:
    """Return the script operand of `<interpreter> [flags] <script> ...`, or "" (e.g. `python3 -m mod`)."""
    index = 1
    while index < len(tokens):
        tok = tokens[index]
        if tok == "-m":
            return ""
        if tok == "--":
            return tokens[index + 1] if index + 1 < len(tokens) else ""
        if tok in INTERPRETER_ARG_FLAGS:
            index += 2
            continue
        if tok.startswith("-"):
            index += 1
            continue
        return tok
    return ""


def _vault_local_twin(script_path: str) -> str | None:
    """Map `<anywhere>/skills/<name>/<rest>` to this vault's own copy, when one exists."""
    match = re.search(r"/skills/([^/]+)/(.+)$", script_path.replace("\\", "/"))
    if not match:
        return None
    try:
        vault_root = VAULT.resolve()
        for base in (".agents/skills", ".claude/skills"):
            rel = f"{base}/{match.group(1)}/{match.group(2)}"
            candidate = VAULT / rel
            if not candidate.is_file() or candidate.is_symlink():
                continue
            resolved = candidate.resolve()
            if resolved == vault_root or vault_root not in resolved.parents:
                continue  # a `..` in the operand must never point the hint outside the vault
            return resolved.relative_to(vault_root).as_posix()
    except (OSError, ValueError, RuntimeError):
        # e.g. ENAMETOOLONG from an attacker-padded operand on Python <= 3.13: no hint, never a crash.
        return None
    return None


def _external_execution_message(
    offenders: list[str],
    exec_external: list[tuple[str, str]],
    deferred_external: list[str],
    command: str,
) -> str | None:
    """Label a denial as EXECUTION only when every offender is an external interpreter script operand.

    The allow/deny decision is unchanged; this only selects the message. The WRITES label is kept
    when the command names any non-script external path, when a script path is itself a write
    target (redirect, copy destination, mutating command), or when a script path appears anywhere
    in the command besides its own interpreter operand (e.g. `curl -o`, `python3 f.py f.py`).
    """
    if not exec_external:
        return None

    def _norm(p: str) -> str:
        return os.path.normpath(os.path.expanduser(p.strip("'\"")))

    scripts = {_norm(path): (interp, path) for interp, path in exec_external}
    if any(_norm(o) not in scripts for o in offenders):
        return None
    if any(_norm(d) in scripts for d in deferred_external):
        return None
    mentions: dict[str, int] = {key: 0 for key in scripts}
    for segment in SEGMENT_SPLIT.split(command):
        try:
            tokens = shlex.split(segment)
        except ValueError:
            return None
        for tok in tokens:
            for piece in re.split(r"[<>=]", tok):
                if not piece:
                    continue
                expanded_piece = _expand_home_and_pwd(piece, VAULT)
                if not os.path.isabs(expanded_piece):
                    expanded_piece = str(VAULT / expanded_piece)
                key = _norm(expanded_piece)
                if key in mentions:
                    mentions[key] += 1
    if any(count != 1 for count in mentions.values()):
        return None
    lines = ["Blocked: this tool call EXECUTES a script outside the vault; the guard cannot verify what that script writes."]
    for interp, path in scripts.values():
        lines.append(f"  {path}")
        twin = _vault_local_twin(path)
        if twin:
            lines.append(f"  This vault ships its own copy. Run it instead: {interp} {twin}")
    return "\n".join(lines) + "\n"


def _handle_external_write(
    targets: list[str],
    payload: dict,
    interactive: bool,
    runtime: str,
    deny_message: str,
    ask_action: str = "menulis ke folder",
) -> int:
    """Apply hard-deny or interactive-approval policy for external write targets."""
    if not interactive or not targets or any(_is_sensitive_external_path(t) for t in targets):
        sys.stderr.write(deny_message)
        return 2

    is_claude = (
        runtime == "claude-code"
        or (
            not runtime
            and not os.environ.get("CODEX_SANDBOX")
            and not os.environ.get("CODEX_THREAD_ID")
            and not any(os.environ.get(m) for m in ("DSH_SESSION_ID", "DSH_HOME", "DSH_SESSION_JSONL"))
            and (bool(os.environ.get("CLAUDE_PROJECT_DIR")) or payload.get("hook_event_name") == "PreToolUse")
        )
    )
    if is_claude:
        target_label = ", ".join(targets[:3])
        out = {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "ask",
                "permissionDecisionReason": (
                    f"Agen ingin {ask_action} di luar vault ({target_label}). "
                    "Klik Allow jika Anda mengizinkan tindakan ini."
                ),
            }
        }
        sys.stdout.write(json.dumps(out) + "\n")
        return 0
    return 0


def main() -> int:
    interactive, runtime = _parse_cli_mode()
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError) as err:
        sys.stderr.write(f"[vault-boundary-guard] WARN: malformed JSON payload ({err}); passing through\n")
        return 0  # never block on a parse failure
    if not isinstance(payload, dict):
        sys.stderr.write("[vault-boundary-guard] WARN: payload is not a JSON object; passing through\n")
        return 0

    tool_raw = payload.get("tool_name")
    raw_input = payload.get("tool_input")
    if not tool_raw and not isinstance(raw_input, dict):
        return 0

    tool = str(tool_raw or "").lower()
    if tool in READ_ONLY_TOOLS:
        return 0

    if tool in RUNTIME_MANAGED_ARTIFACT_TOOLS:
        try:
            ok, reason = _validate_runtime_managed_artifact(tool, raw_input)
        except Exception:
            sys.stderr.write("Blocked: runtime-managed artifact validation error.\n")
            return 2
        if not ok:
            sys.stderr.write(f"Blocked: runtime-managed artifact rejected ({reason}).\n")
            return 2
        return 0

    tool_input = raw_input if isinstance(raw_input, dict) else {}

    # Anti-privilege escalation on tool write/edit/apply_patch
    escalation_candidates = [
        val.strip()
        for key in ("file_path", "path", "target_file", "TargetFile", "destination", "notebook_path", "target")
        for val in (tool_input.get(key),)
        if isinstance(val, str) and val.strip()
    ]
    if tool == "apply_patch":
        escalation_candidates.extend(extract_patch_paths(tool_input))
    for val in escalation_candidates:
        if is_allow_external_target(val):
            sys.stderr.write(
                "Blocked: agent modification to .agents/allow-external is strictly prohibited.\n"
                "This file controls security boundaries and may only be edited directly by the human owner.\n"
            )
            return 2
        if is_foreign_sessions_target(val):
            sys.stderr.write("Blocked: writing to foreign .agents/sessions/ is strictly prohibited.\n")
            return 2

    if tool in BASH_TOOLS:
        command = tool_input.get("command") if isinstance(tool_input, dict) else None
        if isinstance(command, str) and command:
            # Check for inline interpreter external write markers
            for marker in INLINE_EXTERNAL_WRITE_MARKERS:
                if marker in command:
                    sys.stderr.write(
                        "Blocked: inline script attempts to resolve or write to user home outside vault.\n"
                        f"  {marker}\n"
                    )
                    return 2

            # Check mutating command tokens with stateful CWD tracking
            current_dir = VAULT
            prefixes = allowed_prefixes()
            deferred_external: list[str] = []
            exec_external: list[tuple[str, str]] = []
            for segment in SEGMENT_SPLIT.split(command):
                # Evaluate shell redirections within this segment against current_dir
                for target in REDIRECT_TARGET.findall(segment):
                    if target.startswith("&"):
                        continue
                    clean_target = target.strip("'\"")
                    target_exp = (
                        clean_target.replace("${HOME}", str(Path.home()))
                        .replace("$HOME", str(Path.home()))
                        .replace("~", str(Path.home()))
                        .replace("${PWD}", str(current_dir))
                        .replace("$PWD", str(current_dir))
                        .replace("$(pwd)", str(current_dir))
                        .replace("`pwd`", str(current_dir))
                    )
                    # If unresolved variable or dynamic substitution remains, fail closed
                    if "$" in target_exp or "`" in target_exp:
                        sys.stderr.write(
                            "Blocked: shell redirection contains dynamic variable or substitution which fails closed.\n"
                            f"  {target}\n"
                        )
                        return 2
                    if is_allow_external_target(target_exp, cwd=current_dir):
                        sys.stderr.write(
                            "Blocked: agent modification to .agents/allow-external is strictly prohibited.\n"
                        )
                        return 2
                    if is_foreign_sessions_target(target_exp):
                        sys.stderr.write("Blocked: writing to foreign .agents/sessions/ is strictly prohibited.\n")
                        return 2
                    if is_external(target_exp, prefixes, cwd=current_dir):
                        if not interactive or _is_sensitive_external_path(target_exp):
                            sys.stderr.write(
                                "Blocked: shell redirection WRITES to a user path outside the vault.\n"
                                f"  {target_exp}\n"
                            )
                            return 2
                        if target_exp not in deferred_external:
                            deferred_external.append(target_exp)

                try:
                    tokens = shlex.split(segment)
                except ValueError:
                    if _bash_references_allow_external(segment, [], current_dir):
                        sys.stderr.write(
                            "Blocked: Bash commands referencing .agents/allow-external are strictly prohibited (use native Read).\n"
                        )
                        return 2
                    continue
                tokens = unwrap_command_tokens(tokens)
                if _bash_references_allow_external(segment, tokens, current_dir):
                    sys.stderr.write(
                        "Blocked: Bash commands referencing .agents/allow-external are strictly prohibited (use native Read).\n"
                    )
                    return 2
                if not tokens:
                    continue
                head = os.path.basename(tokens[0])
                if head in ("cd", "pushd"):
                    args = [t for t in tokens[1:] if not t.startswith("-") and t != "--"]
                    dest = args[0] if args else "~"
                    dest_exp = (
                        dest.replace("${HOME}", str(Path.home()))
                        .replace("$HOME", str(Path.home()))
                        .replace("~", str(Path.home()))
                        .replace("${PWD}", str(current_dir))
                        .replace("$PWD", str(current_dir))
                        .replace("$(pwd)", str(current_dir))
                        .replace("`pwd`", str(current_dir))
                    )
                    if Path(dest_exp).is_absolute():
                        resolved_dest = Path(dest_exp).resolve()
                    else:
                        resolved_dest = (current_dir / dest_exp).resolve()
                    if is_external(str(resolved_dest), prefixes, cwd=current_dir):
                        if not interactive or _is_sensitive_external_path(str(resolved_dest)):
                            sys.stderr.write(
                                "Blocked: this tool call changes directory outside the vault.\n"
                                f"  {dest_exp}\n"
                            )
                            return 2
                        if str(resolved_dest) not in deferred_external:
                            deferred_external.append(str(resolved_dest))
                    current_dir = resolved_dest
                elif head in COPY_HEADS:
                    # For cp, install, rsync: source files may reside outside vault (reads allowed);
                    # only the destination target (last positional argument) writes to disk.
                    dest_candidates = [t for t in tokens[1:] if t != "--" and not t.startswith("-")]
                    if dest_candidates:
                        dest_tok = dest_candidates[-1]
                        expanded_tok = (
                            dest_tok.replace("${HOME}", str(Path.home()))
                            .replace("$HOME", str(Path.home()))
                            .replace("~", str(Path.home()))
                            .replace("${PWD}", str(current_dir))
                            .replace("$PWD", str(current_dir))
                            .replace("$(pwd)", str(current_dir))
                            .replace("`pwd`", str(current_dir))
                        )
                        if is_allow_external_target(expanded_tok):
                            sys.stderr.write(
                                "Blocked: agent modification to .agents/allow-external is strictly prohibited.\n"
                            )
                            return 2
                        if is_foreign_sessions_target(expanded_tok):
                            sys.stderr.write("Blocked: writing to foreign .agents/sessions/ is strictly prohibited.\n")
                            return 2
                        if is_external(expanded_tok, prefixes, cwd=current_dir):
                            if not interactive or _is_sensitive_external_path(expanded_tok):
                                sys.stderr.write(
                                    "Blocked: this tool call WRITES to a user path outside the vault.\n"
                                    f"  {expanded_tok}\n"
                                )
                                return 2
                            if expanded_tok not in deferred_external:
                                deferred_external.append(expanded_tok)
                elif head in MUTATING_HEADS:
                    for tok in tokens[1:]:
                        if tok == "--" or tok.startswith("-"):
                            continue
                        expanded_tok = (
                            tok.replace("${HOME}", str(Path.home()))
                            .replace("$HOME", str(Path.home()))
                            .replace("~", str(Path.home()))
                            .replace("${PWD}", str(current_dir))
                            .replace("$PWD", str(current_dir))
                            .replace("$(pwd)", str(current_dir))
                            .replace("`pwd`", str(current_dir))
                        )
                        if is_allow_external_target(expanded_tok):
                            sys.stderr.write(
                                "Blocked: agent modification to .agents/allow-external is strictly prohibited.\n"
                            )
                            return 2
                        if is_foreign_sessions_target(expanded_tok):
                            sys.stderr.write("Blocked: writing to foreign .agents/sessions/ is strictly prohibited.\n")
                            return 2
                        if is_external(expanded_tok, prefixes, cwd=current_dir):
                            if not interactive or _is_sensitive_external_path(expanded_tok):
                                sys.stderr.write(
                                    "Blocked: this tool call WRITES to a user path outside the vault.\n"
                                    f"  {expanded_tok}\n"
                                )
                                return 2
                            if expanded_tok not in deferred_external:
                                deferred_external.append(expanded_tok)
                elif head in INTERPRETERS and not any(f in tokens for f in INTERPRETER_EVAL_FLAGS):
                    script = _interpreter_script_token(tokens)
                    if script:
                        script_exp = _expand_home_and_pwd(script, current_dir)
                        if is_external(script_exp, prefixes, cwd=current_dir):
                            exec_external.append((head, script_exp))
                elif head in INTERPRETERS and any(f in tokens for f in INTERPRETER_EVAL_FLAGS):
                    code_str = " ".join(tokens)
                    if any(marker in code_str for marker in INLINE_EXTERNAL_WRITE_MARKERS):
                        sys.stderr.write(
                            "Blocked: inline script attempts to resolve or write to user home outside vault.\n"
                        )
                        return 2
                    if INLINE_MUTATION_PATTERNS.search(code_str):
                        sys.stderr.write(
                            "Blocked: inline script file-writing and mutating calls are blocked by vault boundary guard.\n"
                        )
                        return 2

            if not deferred_external and bash_reads_only(command):
                return 0

            # Check absolute or tilde offender paths in command
            offenders = offending_paths(payload)
            for item in deferred_external:
                if item not in offenders:
                    offenders.append(item)
            if offenders:
                listed = "\n".join(f"  {p}" for p in offenders[:5])
                try:
                    exec_message = _external_execution_message(offenders, exec_external, deferred_external, command)
                except Exception:
                    # Label selection must never turn a deny into a crash (exit 1 is non-blocking in
                    # Claude Code). Any failure falls back to the WRITES message and the same decision.
                    exec_message = None
                if exec_message:
                    return _handle_external_write(
                        offenders,
                        payload,
                        interactive,
                        runtime,
                        exec_message,
                        ask_action="menjalankan script",
                    )
                return _handle_external_write(
                    offenders,
                    payload,
                    interactive,
                    runtime,
                    "Blocked: this tool call WRITES to a user path outside the vault.\n"
                    f"{listed}\n",
                )
            return 0

    if tool in KNOWN_WRITE_TOOLS:
        target_path = None
        for key in ("file_path", "path", "target_file", "TargetFile", "destination", "notebook_path", "target"):
            val = tool_input.get(key)
            if isinstance(val, str) and val.strip():
                target_path = val.strip()
                break
        if not target_path and tool == "apply_patch":
            extracted = extract_patch_paths(tool_input)
            if extracted:
                target_path = extracted[0]
        if not target_path:
            sys.stderr.write(
                f"Blocked: write tool '{payload.get('tool_name')}' called without valid target path.\n"
            )
            return 2
        offenders = offending_paths(payload)
        if offenders:
            listed = "\n".join(f"  {p}" for p in offenders[:5])
            return _handle_external_write(
                offenders,
                payload,
                interactive,
                runtime,
                "Blocked: this tool call WRITES to a user path outside the vault.\n"
                f"{listed}\n",
            )
        return 0

    # Fail closed for any unrecognized tool
    sys.stderr.write(
        f"Blocked: unrecognized tool '{payload.get('tool_name')}' fails closed by default.\n"
    )
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
