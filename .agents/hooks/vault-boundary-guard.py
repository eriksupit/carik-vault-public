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

Threat-model contract (`accidental-crossing guard`):
  This hook (and `public-pretool.py`) is an accidental-crossing guard, NOT an
  adversarial shell sandbox.
  - In contract: catch accidental, unintentional boundary crossings across file tools
    and common shell commands — redirects, common writers, `cd` rebasing, `~`/`$HOME`/
    `../` external paths, macOS `/System/Volumes/Data` firmlink aliases, sensitive
    credential/system zones, `.agents/allow-external`, `.agents/sessions/contracts/`
    writes by delegated actors, and `git -C`/`clone`/`worktree`/`diff --output`/
    `config --global`.
  - Explicitly out of contract (belongs to OS isolation, Tier 1 `sandbox-exec`):
    deliberate adversarial shell evasion — writing and running an in-vault script,
    arbitrary shell variable indirection (`X=..; touch "$X/evil"`, H3),
    command-substitution paths (`cd "$(dirname "$PWD")"`, H3), shell quote/backslash-
    splitting (`'/Users'/<user>/.zshrc`, `/Us\\ers/...`, H1), env-var command hooks
    (`GIT_EXTERNAL_DIFF=...`, `GIT_CONFIG_COUNT`/`GIT_CONFIG_KEY`/`GIT_CONFIG_VALUE`,
    H2), conditional/pipeline `cd` tricks (`false && cd work; touch ../evil`, H4),
    attached short-option values (`sort -o../evil`, H6), and Write-tool content
    scanning (LOW).

Never blocks on a parse failure — a broken guard must not break the session.
"""
from __future__ import annotations

import codecs
import fnmatch
import json
import os
import posixpath
import re
import shlex
import stat
import sys
import unicodedata
from pathlib import Path

VAULT = Path(__file__).resolve().parent.parent.parent
DATA_FIRMLINK_PREFIX = "/System/Volumes/Data"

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


def _strip_data_firmlink(path_str: str) -> str:
    norm = posixpath.normpath(path_str.replace("\\", "/"))
    low = _norm_case(norm)
    prefix = _norm_case(DATA_FIRMLINK_PREFIX)
    if low == prefix:
        return "/"
    if low.startswith(prefix + "/"):
        return norm[len(DATA_FIRMLINK_PREFIX):]
    return norm


def _safe_expanduser_str(raw: str) -> str:
    """Expand leading `~` / `~/` (or a valid `~user/...`) without crashing or rewriting mid-token `~`."""
    if raw == "~" or raw.startswith("~/"):
        return os.path.expanduser(raw)
    if raw.startswith("~"):
        try:
            expanded = os.path.expanduser(raw)
            if expanded != raw:
                return expanded
        except (RuntimeError, KeyError):
            pass
    return raw


def _safe_expand_tilde_in_token(tok: str) -> str:
    """Expand tilde only at path start (or right after `=`), never inside tokens like `HEAD~1` or `~5%`."""
    if tok == "~" or tok.startswith("~/"):
        return str(Path.home()) + tok[1:]
    if tok.startswith("~"):
        return _safe_expanduser_str(tok)
    if "=" in tok:
        key, val = tok.split("=", 1)
        if val == "~" or val.startswith("~/"):
            return f"{key}={Path.home()}{val[1:]}"
    return tok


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


def _patch_text(tool_input: dict) -> str:
    for key in ("patch", "input", "command", "cmd", "diff", "content"):
        val = tool_input.get(key)
        if isinstance(val, str) and val:
            return val
    return ""


def extract_patch_paths(tool_input: dict) -> list[str]:
    patch_text = _patch_text(tool_input)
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
TILDE_TOKEN = re.compile(r"(?:(?<=^)|(?<=[\s'\"`=(,:;<>|&]))~[^\s'\"`,;:()\[\]{}<>|&]*")
STANDALONE_TILDE_RE = re.compile(r"(?:(?<=^)|(?<=[\s'\"`=(,:;<>|&]))~(?=/|[\s'\"`,;:()\[\]{}<>|&]|$)")


def GENERATED_VAULTS_ARE_NEVER_WRITABLE() -> None:
    """THE HARNESS NEVER CHANGES A VAULT IT GENERATED. NOT ONE FILE."""


MUTATING_HEADS = {
    "cp", "mv", "tee", "touch", "sed", "install", "rm", "truncate", "mkdir",
}
INTERPRETERS = {"python", "python3", "perl", "ruby", "node", "bash", "sh", "zsh"}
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
    expanded = (
        tok.replace("${HOME}", str(Path.home()))
        .replace("$HOME", str(Path.home()))
        .replace("${PWD}", str(current_dir))
        .replace("$PWD", str(current_dir))
        .replace("$(pwd)", str(current_dir))
        .replace("`pwd`", str(current_dir))
    )
    return _safe_expand_tilde_in_token(expanded)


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
        p = Path(_safe_expanduser_str(raw))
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
        p = Path(_safe_expanduser_str(raw))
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
    p = Path(_safe_expanduser_str(exp))
    pat_abs = os.path.abspath(str(p) if p.is_absolute() else os.path.join(str(cwd), str(p)))
    pat_norm = _norm_case(pat_abs).rstrip("/")
    pat_parts = [part for part in pat_norm.split("/") if part]
    for target in _allow_external_targets():
        t_norm = target.rstrip("/")
        # `**` recurses only as `**/<more>` (zsh, bash globstar). A trailing or bare `**` matches
        # one component like `*`, so markdown bold `**` in text never matches a nested file.
        if "**" in pat_parts[:-1]:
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
    # Commas also split sub-candidates (`open('.agents/allow-external','w')`); the whole token
    # stays a candidate above, so brace expansion like `{allow-external,x}` is still checked.
    for sub in re.findall(r"[^\s'\"`;:()\[\]<>|&,]+", tok):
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


def is_foreign_sessions_target(path_str: str, cwd: Path | None = None) -> bool:
    try:
        raw = path_str.strip().strip("'\"")
        if not raw:
            return False
        base = cwd if cwd is not None else VAULT
        p = Path(_safe_expanduser_str(raw))
        lexical = Path(os.path.abspath(p if p.is_absolute() else base / p))
        try:
            resolved = lexical.resolve()
        except Exception:
            resolved = lexical
        vault_roots = tuple(
            dict.fromkeys(
                Path(_strip_data_firmlink(vroot.as_posix()))
                for vroot in (Path(os.path.abspath(VAULT)), VAULT.resolve())
            )
        )
        vroot_norms = {_norm_case(vr.as_posix()).rstrip("/"): vr for vr in vault_roots}

        def _is_foreign_sessions_symlink_chain(anc: Path, vroot: Path) -> bool:
            anc_norm = _norm_case(_strip_data_firmlink(anc.as_posix())).rstrip("/")
            for node in (anc, *anc.parents):
                try:
                    if not node.is_symlink():
                        continue
                except OSError:
                    return True
                node_norm = _norm_case(_strip_data_firmlink(node.as_posix())).rstrip("/")
                if "/.agents/sessions/" not in (node_norm + "/") and not (
                    node_norm.endswith("/.agents") and "/.agents/sessions/" in (anc_norm + "/")
                ):
                    continue
                try:
                    parent_res = Path(_strip_data_firmlink(node.parent.resolve().as_posix()))
                except Exception:
                    return True
                if _relative_to_norm(vroot, parent_res) is None:
                    return True
            return False

        for cand in (lexical, resolved):
            canon = Path(_strip_data_firmlink(cand.as_posix()))
            rel: str | None = None
            for vroot in vault_roots:
                rel = _relative_to_norm(canon, vroot)
                if rel is not None:
                    break
            if rel is None:
                for anc in (canon, *canon.parents):
                    try:
                        anc_res = Path(_strip_data_firmlink(anc.resolve().as_posix()))
                    except Exception:
                        continue
                    matched_vroot = vroot_norms.get(_norm_case(anc_res.as_posix()).rstrip("/"))
                    if matched_vroot is not None:
                        if not _is_foreign_sessions_symlink_chain(anc, matched_vroot):
                            rel = _relative_to_norm(canon, Path(_strip_data_firmlink(anc.as_posix())))
                        break
            if rel is not None:
                if rel == ".agents/sessions" or rel.startswith(".agents/sessions/"):
                    continue
                if "/.agents/sessions/" in ("/" + rel + "/"):
                    return True
            else:
                p_norm = _norm_case(canon.as_posix()).rstrip("/")
                if "/.agents/sessions/" in (p_norm + "/"):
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
                            prefixes.append(_safe_expanduser_str(line))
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
    candidate = _safe_expanduser_str(candidate)
    # Judged before resolve(), which drops the trailing separator of a directory target.
    if _is_sensitive_external_path(candidate, cwd=cwd):
        return True
    if not Path(candidate).is_absolute():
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
    candidate = _strip_data_firmlink(candidate)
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


def _git_subcommand_index(tokens: list[str]) -> tuple[str, int]:
    index = 1
    while index < len(tokens):
        token = tokens[index]
        if token in GIT_VALUE_FLAGS:
            index += 2
            continue
        if token.startswith("-"):
            index += 1
            continue
        return token, index
    return "", -1


GIT_CONFIG_WRITE_FLAGS = frozenset({
    "--unset", "--unset-all", "--add", "--replace-all",
    "--rename-section", "--remove-section", "--edit", "-e",
})
GIT_CONFIG_READ_FLAGS = frozenset({
    "--list", "-l", "--get", "--get-all", "--get-regexp",
    "--get-urlmatch", "--get-color", "--get-colorbool",
})
GIT_CONFIG_VALUE_FLAGS = frozenset({"-f", "--file", "--blob", "--type", "--default"})
GIT_CONFIG_WRITE_SUBCMDS = frozenset({"set", "unset", "edit", "rename-section", "remove-section"})
GIT_CONFIG_READ_SUBCMDS = frozenset({"list", "get"})


def _git_config_global_writes(tokens: list[str]) -> bool:
    """Return True when `git config --global` mutates ~/.gitconfig rather than reading it."""
    sub, sub_idx = _git_subcommand_index(tokens)
    if sub != "config" or sub_idx < 0:
        return False
    cfg_args = tokens[sub_idx + 1:]
    if "--global" not in cfg_args:
        return False
    has_read_flag = False
    positionals: list[str] = []
    idx = 0
    end_opts = False
    while idx < len(cfg_args):
        tok = cfg_args[idx]
        if not end_opts and tok == "--":
            end_opts = True
            idx += 1
            continue
        if not end_opts and tok.startswith("-") and tok != "-":
            if tok in GIT_CONFIG_WRITE_FLAGS:
                return True
            if tok in GIT_CONFIG_READ_FLAGS:
                has_read_flag = True
            if tok in GIT_CONFIG_VALUE_FLAGS:
                idx += 2
                continue
            idx += 1
            continue
        positionals.append(tok)
        idx += 1
    if positionals and positionals[0] in GIT_CONFIG_WRITE_SUBCMDS:
        return True
    if has_read_flag or (positionals and positionals[0] in GIT_CONFIG_READ_SUBCMDS):
        return False
    return len(positionals) >= 2


def _git_write_path_operands(tokens: list[str]) -> list[str]:
    """Extract path operands from mutating `git` invocations (preserving paths with spaces)."""
    sub, sub_idx = _git_subcommand_index(tokens)
    operands: list[str] = []
    has_exec_override = any(
        t in ("-c", "--exec-path") or t.startswith(("--exec-path=", "--config-env"))
        for t in tokens[1:]
    )
    sub_args = tokens[sub_idx + 1:] if sub_idx >= 0 else []
    diff_has_output = sub == "diff" and any(t == "--output" or t.startswith("--output=") for t in sub_args)
    is_read_only_git = (sub in GIT_READ_SUBCOMMANDS) and not has_exec_override and not diff_has_output

    if not is_read_only_git:
        # Global git path flags before the subcommand (`-C <dir>`, `--git-dir`, `--work-tree`).
        limit = sub_idx if sub_idx >= 0 else len(tokens)
        idx = 1
        while idx < limit:
            tok = tokens[idx]
            if tok in ("-C", "--git-dir", "--work-tree") and idx + 1 < limit:
                operands.append(tokens[idx + 1])
                idx += 2
                continue
            for prefix in ("--git-dir=", "--work-tree=", "--exec-path="):
                if tok.startswith(prefix):
                    operands.append(tok[len(prefix):])
                    break
            idx += 1

    # Output-file flags on `diff`, `format-patch`, `archive`
    if sub in ("diff", "format-patch", "archive"):
        idx = 0
        while idx < len(sub_args):
            tok = sub_args[idx]
            if tok == "--":
                break
            if tok == "--output" or (sub in ("format-patch", "archive") and tok == "-o"):
                if idx + 1 < len(sub_args):
                    operands.append(sub_args[idx + 1])
                    idx += 2
                    continue
            elif tok.startswith("--output="):
                operands.append(tok.split("=", 1)[1])
            idx += 1

    # `git clone <src> <dst>` destination path
    if sub == "clone":
        clone_value_flags = {
            "-o", "--origin", "-b", "--branch", "-u", "--upload-pack", "--reference",
            "--reference-if-able", "--depth", "--shallow-since", "--shallow-exclude",
            "--separate-git-dir", "--template", "-c", "--config", "-j", "--jobs", "--filter",
        }
        pos: list[str] = []
        idx = 0
        end_opts = False
        while idx < len(sub_args):
            tok = sub_args[idx]
            if not end_opts and tok == "--":
                end_opts = True
                idx += 1
                continue
            if not end_opts and tok in clone_value_flags:
                idx += 2
                continue
            if not end_opts and tok.startswith("-"):
                idx += 1
                continue
            pos.append(tok)
            idx += 1
        if len(pos) >= 2:
            operands.append(pos[1])

    # `git worktree add|move|remove <path>`
    if sub == "worktree" and sub_args:
        wt_action = sub_args[0]
        if wt_action in ("add", "move", "remove", "repair"):
            wt_value_flags = {"-b", "-B", "--reason"}
            pos = []
            idx = 1
            end_opts = False
            while idx < len(sub_args):
                tok = sub_args[idx]
                if not end_opts and tok == "--":
                    end_opts = True
                    idx += 1
                    continue
                if not end_opts and tok in wt_value_flags:
                    idx += 2
                    continue
                if not end_opts and tok.startswith("-"):
                    idx += 1
                    continue
                pos.append(tok)
                idx += 1
            if wt_action in ("add", "remove") and pos:
                operands.append(pos[0])
            elif wt_action in ("move", "repair") and pos:
                operands.extend(pos)

    return [op for op in operands if op]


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
        # Options that make a "read" command run another program are not reads.
        if head == "rg" and any(t == "--pre" or t.startswith("--pre=") for t in tokens[1:]):
            return False
        if head == "diff" and any(t.startswith("--diff-program") for t in tokens[1:]):
            return False
        if head == "git":
            if any(t in ("-c", "--exec-path") or t.startswith(("--exec-path=", "--config-env")) for t in tokens[1:]):
                return False
            sub = git_subcommand(tokens)
            if sub == "diff" and any(t == "--output" or t.startswith("--output=") for t in tokens[1:]):
                return False
            if sub not in GIT_READ_SUBCOMMANDS:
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


def _path_input_keys(tool_input: dict) -> tuple[str, ...]:
    base = ("file_path", "path", "target_file", "TargetFile", "destination", "notebook_path")
    # Antigravity `edit_file` translates `Target` (old text) + `Replacement` into `target`/`replacement`
    # alongside `file_path`; only inspect `target` as a path when no `file_path`/`replacement` is present.
    if "replacement" in tool_input or any(isinstance(tool_input.get(k), str) and tool_input.get(k).strip() for k in base):
        return base
    return base + ("target",)


def offending_paths(payload: dict) -> list[str]:
    tool_input = payload.get("tool_input") or {}
    if not isinstance(tool_input, dict):
        return []
    
    prefixes = allowed_prefixes()
    offenders: list[str] = []

    for key in _path_input_keys(tool_input):
        val = tool_input.get(key)
        if isinstance(val, str) and val.strip():
            if _is_sensitive_external_path(val):
                # The literal value names a secret even if the cosmetic strip below would not.
                if val not in offenders:
                    offenders.append(val)
                continue
            candidate = val.strip().rstrip(".,'\"")
            if is_external(candidate, prefixes) and candidate not in offenders:
                offenders.append(candidate)

    if str(payload.get("tool_name") or "").lower() == "apply_patch":
        patch_text = _patch_text(tool_input)
        for rx in (PATCH_HEADER_RE, PATCH_MOVE_RE):
            for m in rx.finditer(patch_text):
                # Literal header value: normalization strips trailing quotes/whitespace from the name.
                if _is_sensitive_external_path(m.group(1)) and m.group(1) not in offenders:
                    offenders.append(m.group(1))
        for p_cand in extract_patch_paths(tool_input):
            if _is_sensitive_external_path(p_cand):
                if p_cand not in offenders:
                    offenders.append(p_cand)
                continue
            candidate = p_cand.strip().rstrip(".,'\"")
            if is_external(candidate, prefixes):
                try:
                    exp_c = _safe_expanduser_str(candidate)
                    resolved_c = str((VAULT / exp_c).resolve()) if not Path(exp_c).is_absolute() else exp_c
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
            .replace("${PWD}", str(VAULT))
            .replace("$PWD", str(VAULT))
            .replace("$(pwd)", str(VAULT))
            .replace("`pwd`", str(VAULT))
        )
        expanded = STANDALONE_TILDE_RE.sub(lambda _m: str(Path.home()), expanded)
        if expanded != text:
            expanded_haystack.append(expanded)

    for text in expanded_haystack:
        for match in PATH_TOKEN.findall(text):
            candidate = match.rstrip(".,'\"")
            if is_external(candidate, prefixes) and candidate not in offenders:
                offenders.append(candidate)
        for match in TILDE_TOKEN.findall(text):
            candidate = match.rstrip(".,'\"")
            if _safe_expanduser_str(candidate) == candidate:
                continue  # non-existent ~user or literal like ~5%; not a home expansion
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


def _is_secret_env_path(path: Path, is_dir: bool = False) -> bool:
    """`.env` and every `.env.*` name hold secrets, as a leaf or as any directory on the path.

    Only a regular single-link file leaf named exactly `.env.example` (case-folded) is exempt;
    a `.env.example` directory (``is_dir``: a trailing-separator target or an existing directory)
    or a hard-linked `.env.example` (`st_nlink > 1`) is not.
    """
    parts = tuple(_norm_case(part) for part in path.parts) or ("",)
    *dirs, leaf = parts + ("",) if is_dir else parts
    if any(part == ".env" or part.startswith(".env.") for part in dirs):
        return True
    return leaf == ".env" or (leaf.startswith(".env.") and leaf != ".env.example")


def _is_existing_dir(path: Path) -> bool:
    try:
        return path.is_dir()
    except OSError:
        return False


def _is_hardlinked_env_example(path: Path) -> bool:
    """Return True when an existing `.env.example` (or its symlink target) is a hard-linked regular file (`st_nlink > 1`),
    or when metadata inspection fails with any error other than `FileNotFoundError` on the path itself (fail-closed)."""
    if _norm_case(path.name) != ".env.example":
        return False
    try:
        st = path.lstat()
    except FileNotFoundError:
        return False
    except OSError:
        return True
    if stat.S_ISLNK(st.st_mode):
        try:
            st = path.stat()
        except OSError:
            return True
    return stat.S_ISREG(st.st_mode) and st.st_nlink > 1


def _is_sensitive_external_path(path_str: str, cwd: Path | None = None) -> bool:
    # Judge the literal name too: trailing `.`, `,`, quotes or spaces stripped below are part of
    # the real filename a structured tool writes (`.env.example.` is not `.env.example`).
    raw = path_str.strip().strip("'\"")
    # A trailing separator names a directory: `.env.example/` is not the exempt file.
    dir_target = raw.endswith(("/", "\\"))
    if _is_secret_env_path(Path(path_str), dir_target):
        return True
    if not raw:
        return False
    base = cwd if cwd is not None else VAULT
    expanded = Path(_safe_expanduser_str(raw))
    lexical = Path(os.path.abspath(expanded if expanded.is_absolute() else base / expanded))
    try:
        resolved = lexical.resolve()
    except Exception:
        resolved = lexical

    home_lexical = Path(os.path.abspath(Path.home()))
    home_resolved = Path.home().resolve()
    safe_subs_norm = tuple(_norm_case(sub) for sub in SAFE_HOME_SUBDIRS)
    sens_dirs_norm = tuple(_norm_case(d) for d in SENSITIVE_HOME_DIRS)
    sens_files_norm = frozenset(_norm_case(f) for f in SENSITIVE_HOME_FILES)
    mirror_norm = _norm_case(memory_mirror_prefix().rstrip(os.sep))

    candidates: list[Path] = []
    for base_p in (lexical, resolved):
        candidates.append(base_p)
        stripped = Path(_strip_data_firmlink(base_p.as_posix()))
        if stripped != base_p:
            candidates.append(stripped)

    for p in candidates:
        if _is_secret_env_path(p, dir_target or _is_existing_dir(p)) or _is_hardlinked_env_example(p):
            return True
        p_norm = _norm_case(p.as_posix()).rstrip("/")
        if ".agents/allow-external" in p_norm:
            return True
        if p_norm == mirror_norm or p_norm.startswith(mirror_norm + "/"):
            continue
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
            expanded = Path(_safe_expanduser_str(item.strip()))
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


# Short-option letters that take an argument, per interpreter family, read getopt-style: the rest
# of the cluster (or the next token) is the argument (`-Wonce`, `-MFile::Temp`, `-rset`).
INTERPRETER_ARG_LETTERS = {
    "python": "WXQ",
    "perl": "IMmx",
    "ruby": "IrCEFx",
    "node": "r",
    "sh": "oO",
}
INTERPRETER_INLINE_LETTERS = {
    "python": "c",
    "perl": "eE",
    "ruby": "e",
    "node": "ep",
    "sh": "c",
}
INTERPRETER_INLINE_LONG = {"--eval", "--print", "--command"}
INTERPRETER_ARG_LONG = {"--require", "--import", "--loader", "--input-type", "--experimental-loader"}


def _interpreter_family(head: str) -> str:
    """Interpreter family for a command head, or "" when the head is not an interpreter."""
    if re.fullmatch(r"(python|pypy)[0-9.]*[a-z]?", head):
        return "python"
    if head in ("bash", "sh", "zsh", "dash", "ksh"):
        return "sh"
    if re.fullmatch(r"perl[0-9.]*", head):
        return "perl"
    if re.fullmatch(r"ruby[0-9.]*", head):
        return "ruby"
    if head in ("node", "nodejs"):
        return "node"
    return ""


def _interpreter_invocation(tokens: list[str]) -> tuple[str, str]:
    """Classify `<interpreter> ...` by reading options in order until the script operand.

    Returns ("inline", ""), ("module", ""), ("script", operand), or ("stdin", ""). Options after
    the script operand belong to the script (`python3 tool.py -c` runs tool.py). Other path
    operands (module arguments, preloads) are enforced separately by the generic external-path
    check, so this classification only decides inline-code inspection and the EXECUTES label.
    """
    family = _interpreter_family(os.path.basename(tokens[0]))
    arg_letters = INTERPRETER_ARG_LETTERS.get(family, "")
    inline_letters = INTERPRETER_INLINE_LETTERS.get(family, "")
    index = 1
    while index < len(tokens):
        tok = tokens[index]
        if tok == "--":
            if index + 1 >= len(tokens) or tokens[index + 1] == "-":
                return ("stdin", "")
            return ("script", tokens[index + 1])
        if tok == "-":
            return ("stdin", "")
        if tok in INTERPRETER_INLINE_LONG or tok.split("=", 1)[0] in INTERPRETER_INLINE_LONG:
            return ("inline", "")
        if tok.startswith("--"):
            index += 2 if (tok in INTERPRETER_ARG_LONG and "=" not in tok) else 1
            continue
        if tok.startswith("-") and len(tok) > 1:
            consumed_next = False
            for pos, letter in enumerate(tok[1:], start=1):
                if letter in inline_letters:
                    return ("inline", "")
                if family == "python" and letter == "m":
                    return ("module", "")
                if letter in arg_letters:
                    consumed_next = pos == len(tok) - 1  # argument is the next token
                    break
            index += 2 if consumed_next else 1
            continue
        if tok.startswith("+") and family == "sh":
            index += 1
            continue
        return ("script", tok)
    return ("stdin", "")


def _segment_has_unquoted_expansion(segment: str) -> bool:
    """True when `$` or a backtick appears outside single quotes and unescaped, i.e. the shell
    would expand it. Single-quoted text (`'price$usd.py'`) is literal."""
    in_single = False
    in_double = False
    escaped = False
    for ch in segment:
        if escaped:
            escaped = False
            continue
        if ch == "\\" and not in_single:
            escaped = True
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
            continue
        if ch == '"' and not in_single:
            in_double = not in_double
            continue
        if ch in "$`" and not in_single:
            return True
    return False


def _resolve_operand(operand: str, current_dir: Path, literal: bool = False) -> str | None:
    """Lexically resolve an executed path against the segment's working directory.

    Returns None for a dynamic operand (`$VAR`, backticks) unless `literal` says the segment has no
    shell expansion at all, in which case `$` and backticks are ordinary filename characters.
    """
    expanded = _expand_home_and_pwd(operand.strip("'\""), current_dir)
    if ("$" in expanded or "`" in expanded) and not literal:
        return None
    joined = expanded if os.path.isabs(expanded) else os.path.join(str(current_dir), expanded)
    return os.path.normpath(joined)


def _expand_home_and_pwd(tok: str, current_dir: Path) -> str:
    return _expand_shell_token(tok, current_dir)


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


# Separators that cannot be part of a path a shell would pass on: redirections, assignments,
# whitespace inside quoted code (`bash -c '...'`), and code punctuation (`open("../x","a")`).
PATH_PIECE_SPLIT = re.compile(r"[<>=\s(),;'\"`]")


# Commands whose multi-word quoted arguments are data (commit messages, printed text), never code.
# A command made only of these heads keeps such strings whole; any other head (an interpreter, a
# shell, an unknown program, a heredoc body line) gets every word checked, the fail-safe default.
DATA_TEXT_HEADS = frozenset({
    "git", "echo", "printf", "cat", "tee", "grep", "egrep", "fgrep", "rg", "head", "tail", "wc",
    "sort", "uniq", "ls", "mkdir", "touch", "true", "false", "test", "[", "[[", ":", "cd", "pushd",
    "popd", "pwd", "diff", "cmp", "basename", "dirname", "realpath", "stat", "file", "du",
})


def _command_is_data_only(command: str) -> bool:
    for segment in SEGMENT_SPLIT.split(command):
        try:
            tokens = unwrap_command_tokens(shlex.split(segment))
        except ValueError:
            return False
        if tokens and os.path.basename(tokens[0]) not in DATA_TEXT_HEADS:
            return False
    return True


SPACE_PATH_PREFIXES = ("/", "~/", "../", "./", "$HOME/", "${HOME}/", "$PWD/", "${PWD}/")


def _record_path_pieces(
    tokens: list[str], current_dir: Path, literal: bool, counts: dict[str, int], split_words: bool = True
) -> None:
    """Resolve every path-shaped piece of the tokens against the segment's working directory and
    count it; the caller treats any piece outside the vault as an offender. With split_words off
    (a data-only command), prose arguments are skipped, while path-prefixed arguments containing
    spaces (such as `../other repo`) are still resolved whole so space paths cannot slip past."""
    head = os.path.basename(tokens[0]) if tokens else ""
    skip_next_msg = False
    for idx, tok in enumerate(tokens):
        if skip_next_msg:
            skip_next_msg = False
            continue
        if not split_words and head == "git" and tok in ("-m", "--message") and idx + 1 < len(tokens):
            skip_next_msg = True
            continue
        if not split_words and any(ch.isspace() for ch in tok):
            if head in ("echo", "printf") or (head == "git" and tok.startswith(("-m", "--message="))):
                continue
            cand = tok.split("=", 1)[1] if ("=" in tok and tok.startswith("-")) else tok
            if cand.startswith(SPACE_PATH_PREFIXES):
                resolved_whole = _resolve_operand(cand, current_dir, literal)
                if resolved_whole:
                    counts[resolved_whole] = counts.get(resolved_whole, 0) + 1
            continue
        for piece in PATH_PIECE_SPLIT.split(tok):
            if not piece or piece.startswith("-") and "/" not in piece:
                continue
            resolved_piece = _resolve_operand(piece, current_dir, literal)
            if resolved_piece:
                counts[resolved_piece] = counts.get(resolved_piece, 0) + 1


def _norm_ref(path: str) -> str:
    return _strip_data_firmlink(os.path.normpath(_safe_expanduser_str(path.strip("'\""))))


def _external_execution_message(
    offenders: list[str],
    exec_records: list[tuple[str, str]],
    deferred_external: list[str],
    mention_counts: dict[str, int],
) -> str | None:
    """Label a decision as EXECUTION only when every offender is an executed external script.

    The decision itself is made by the caller from the same records; this only selects the
    message. The WRITES label is kept when the command names any non-script external path, when
    a script path is itself a write target (redirect, copy destination, mutating command), or
    when a script path is mentioned anywhere besides its own operand (`curl -o`, `f.py f.py`).
    Mentions are counted per segment against that segment's working directory.
    """
    if not exec_records:
        return None
    scripts = {_norm_ref(path): (interp, path) for interp, path in exec_records}
    if any(_norm_ref(o) not in scripts for o in offenders):
        return None
    if any(_norm_ref(d) in scripts for d in deferred_external):
        return None
    if any(mention_counts.get(key, 0) != 1 for key in scripts):
        return None
    lines = ["Blocked: this tool call EXECUTES a script outside the vault; the guard cannot verify what that script writes."]
    for interp, path in scripts.values():
        lines.append(f"  {path}")
        twin = _vault_local_twin(path)
        if twin:
            lines.append(f"  hint: This vault ships its own copy. Run it instead: {f'{interp} {twin}'.strip()}")
    return "\n".join(lines) + "\n"


# Advisory lines carry a `  hint:` prefix so wrappers that parse indented stderr lines as
# offending paths (public-pretool.py) can skip them.
NO_VERIFIED_APPROVAL = (
    "  hint: This runtime has no verified approval prompt, so the guard denies instead of asking.\n"
    "  hint: To authorize this exact destination, the owner adds it to .agents/allow-external or\n"
    "  hint: exports VAULT_ALLOW_EXTERNAL before starting the runtime (explicit authorization per destination).\n"
)


# Marks a deny whose target is sensitive (.env* secrets, credential zones): wrappers must
# hard-deny it and never turn it into an approval prompt, whatever path label they re-check.
SENSITIVE_TARGET_HINT = "  hint: sensitive target; hard-denied, never asked.\n"


def _is_runtime_owned_artifact(target: str) -> bool:
    """Antigravity's own brain artifact stores under the user home (SAFE_HOME_SUBDIRS).

    Both the lexical path and its resolved form must sit inside a store, so a symlink planted
    in a brain store cannot redirect a write elsewhere.
    """
    lexical = Path(os.path.abspath(_safe_expanduser_str(target.strip("'\""))))
    try:
        resolved = lexical.resolve()
    except (OSError, RuntimeError):
        return False

    def _inside_store(p: Path) -> bool:
        for home in (Path(os.path.abspath(Path.home())), Path.home().resolve()):
            rel = _relative_to_norm(p, home)
            if rel and any(rel == _norm_case(sub) or rel.startswith(_norm_case(sub) + "/") for sub in SAFE_HOME_SUBDIRS):
                return True
        return False

    return _inside_store(lexical) and _inside_store(resolved)


def _handle_external_write(
    targets: list[str],
    payload: dict,
    interactive: bool,
    runtime: str,
    deny_message: str,
    ask_action: str = "menulis ke folder",
) -> int:
    """Apply hard-deny or interactive-approval policy for external write targets."""
    sensitive = any(_is_sensitive_external_path(t) for t in targets)
    if not interactive or not targets or sensitive:
        sys.stderr.write(deny_message + (SENSITIVE_TARGET_HINT if sensitive else ""))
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
    if runtime == "antigravity" and all(_is_runtime_owned_artifact(t) for t in targets):
        return 0
    sys.stderr.write(deny_message + NO_VERIFIED_APPROVAL)
    return 2


CONTRACTS_MARKER = ".agents/sessions/contracts"
CONTRACTS_REL_PARTS = (".agents", "sessions", "contracts")
CONTRACTS_SHELL_REDIRECT_RE = re.compile(r"(?:\d*>>?|&>>?|>\||>&)\s*([^\s;&|]+)")

# Strictly single-quoted `git commit -m "$(cat <<'TAG'\n<body>\nTAG\n)"` commit-message idiom
# (NOT a general heredoc parser): only replaces the literal message body when single-quoted
# and free of command-substitution breakout (`)"`) or embedded closing delimiters.
GIT_COMMIT_QUOTED_MSG_RE = re.compile(
    r"(?P<prefix>(?:^|[;&|\n])\s*git\b[^;&|\n`$]*?\bcommit\b[^;&|\n`$]*?(?:-m\s+|--message=))"
    r'"\$\(cat\s+<<-?\'(?P<tag>[A-Za-z_][A-Za-z0-9_]*)\'\r?\n'
    r"(?P<body>.*?)"
    r'\r?\n[ \t]*(?P=tag)\r?\n[ \t]*\)"',
    re.DOTALL,
)


def _sanitize_safe_git_commit_heredoc_message(command: str) -> str:
    """Replace only strictly single-quoted `git commit -m "$(cat <<'TAG'...)"` message literals
    with a neutral placeholder, leaving all git flags, paths, and chained commands untouched."""
    def _replace(match: re.Match[str]) -> str:
        tag = match.group("tag")
        body = match.group("body")
        if ')"' in body:
            return match.group(0)
        if any(line.strip(" \t") == tag for line in body.splitlines()):
            return match.group(0)
        return f'{match.group("prefix")}"COMMIT_MSG"'

    return GIT_COMMIT_QUOTED_MSG_RE.sub(_replace, command)


def _is_contracts_abs_path(abs_path: str) -> bool:
    norm = posixpath.normpath(abs_path.replace("\\", "/"))
    contracts_norm = tuple(_norm_case(p) for p in CONTRACTS_REL_PARTS)
    for cand in (norm, _strip_data_firmlink(norm)):
        parts = tuple(_norm_case(p) for p in cand.split("/") if p)
        for idx in range(len(parts) - len(contracts_norm) + 1):
            if parts[idx : idx + len(contracts_norm)] == contracts_norm:
                return True
        for root_base in (str(VAULT), str(VAULT.resolve())):
            contracts_root = posixpath.normpath(
                posixpath.join(root_base.replace("\\", "/"), *CONTRACTS_REL_PARTS)
            )
            c_low = _norm_case(cand)
            r_low = _norm_case(contracts_root)
            if c_low == r_low or c_low.startswith(r_low + "/"):
                return True
    return False


def _path_touches_contracts(raw_path: str, cwd: Path | None = None) -> bool:
    cleaned = raw_path.strip().strip("'\"")
    if not cleaned:
        return False
    base = cwd if cwd is not None else VAULT
    expanded = (
        cleaned.replace("${CLAUDE_PROJECT_DIR}", str(VAULT))
        .replace("$CLAUDE_PROJECT_DIR", str(VAULT))
        .replace("${AGENT_PROJECT_DIR}", str(VAULT))
        .replace("$AGENT_PROJECT_DIR", str(VAULT))
    )
    expanded = _expand_shell_token(expanded, base).replace("\\", "/")
    joined = expanded if expanded.startswith("/") else posixpath.join(str(base).replace("\\", "/"), expanded)
    lexical = posixpath.normpath(joined)
    if _is_contracts_abs_path(lexical):
        return True
    try:
        resolved = os.path.realpath(lexical)
    except OSError:
        return False
    return _is_contracts_abs_path(resolved)


def _shell_touches_contracts(command: str, cwd: Path | None = None, _depth: int = 0) -> bool:
    if _depth > 3 or not command:
        return False
    cur_dir = cwd if cwd is not None else VAULT
    for raw_seg in SEGMENT_SPLIT.split(command):
        seg = raw_seg.strip()
        if not seg:
            continue
        for r_target in CONTRACTS_SHELL_REDIRECT_RE.findall(seg):
            if not r_target.startswith("&") and _path_touches_contracts(r_target, cur_dir):
                return True
        try:
            tokens = shlex.split(seg)
        except ValueError:
            tokens = seg.split()
        tokens = unwrap_command_tokens(tokens)
        if not tokens:
            continue
        head = os.path.basename(tokens[0])
        if head in ("cd", "pushd"):
            dest = next((t for t in tokens[1:] if t != "--" and not t.startswith("-")), "")
            if dest:
                if _path_touches_contracts(dest, cur_dir):
                    return True
                exp = _expand_shell_token(
                    dest.strip("'\"")
                    .replace("${CLAUDE_PROJECT_DIR}", str(VAULT))
                    .replace("$CLAUDE_PROJECT_DIR", str(VAULT))
                    .replace("${AGENT_PROJECT_DIR}", str(VAULT))
                    .replace("$AGENT_PROJECT_DIR", str(VAULT)),
                    cur_dir,
                ).replace("\\", "/")
                if "$" not in exp and "`" not in exp:
                    nxt = exp if exp.startswith("/") else posixpath.join(str(cur_dir).replace("\\", "/"), exp)
                    try:
                        cur_dir = Path(os.path.realpath(posixpath.normpath(nxt)))
                    except OSError:
                        cur_dir = Path(posixpath.normpath(nxt))
            continue
        if head in ("sh", "bash", "zsh", "dash"):
            for idx, tok in enumerate(tokens[1:], start=1):
                if tok == "--":
                    break
                if re.fullmatch(r"-[A-Za-z]*c", tok) and idx + 1 < len(tokens):
                    if _shell_touches_contracts(tokens[idx + 1], cur_dir, _depth=_depth + 1):
                        return True
                    break
        elif head == "eval":
            eval_args = [t for t in tokens[1:] if t != "--"]
            if eval_args and _shell_touches_contracts(" ".join(eval_args), cur_dir, _depth=_depth + 1):
                return True
        for tok in tokens[1:]:
            if tok == "--":
                continue
            cand_list = [tok]
            if "=" in tok:
                cand_list.append(tok.split("=", 1)[1])
            for raw_cand in cand_list:
                cleaned = re.sub(r"^(?:\d*>>?|<|&>>?|>\||>&)", "", raw_cand.strip().strip("'\""))
                if cleaned and _path_touches_contracts(cleaned, cur_dir):
                    return True
    return False


def _agent_touches_contracts(payload: dict, tool_input: dict) -> bool:
    """A delegated actor (any payload with an agent_id) may never write an approval record."""
    if not payload.get("agent_id"):
        return False
    inputs = [tool_input]
    if isinstance(payload.get("tool_input"), dict) and payload["tool_input"] is not tool_input:
        inputs.append(payload["tool_input"])
    for inp in inputs:
        for key in _path_input_keys(inp):
            val = inp.get(key)
            if isinstance(val, str) and val.strip() and _path_touches_contracts(val):
                return True
        for p_cand in extract_patch_paths(inp):
            if _path_touches_contracts(p_cand):
                return True
        cmd = inp.get("command")
        if isinstance(cmd, str) and cmd and _shell_touches_contracts(cmd):
            return True
    return False


def main() -> int:
    try:
        return _main()
    except Exception as exc:  # fail closed: exit 1 would be non-blocking in Claude Code
        sys.stderr.write(f"Blocked: vault-boundary-guard failed closed ({type(exc).__name__}).\n")
        return 2


def _main() -> int:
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

    if _agent_touches_contracts(payload, tool_input):
        sys.stderr.write(
            "Blocked: a delegated agent may not touch .agents/sessions/contracts/; "
            "only the main agent records an owner-approved Goal Contract.\n"
        )
        return 2

    # Anti-privilege escalation on tool write/edit/apply_patch
    escalation_candidates = [
        val.strip()
        for key in _path_input_keys(tool_input)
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
            exec_records: list[tuple[str, str]] = []
            mention_counts: dict[str, int] = {}
            # Heredoc bodies stay under scan: a lexical guard cannot model bash's heredoc grammar
            # (quoting, continuations, substitutions, process substitution) without parser
            # differentials, and a body the guard skips is a body bash may execute.
            # Only the single-quoted `git commit -m "$(cat <<'TAG'...)"` message literal is
            # neutralized before scanning so markdown `../` links in commit prose do not false-positive.
            scan_command = _sanitize_safe_git_commit_heredoc_message(command)
            data_only_command = _command_is_data_only(scan_command)
            for segment in SEGMENT_SPLIT.split(scan_command):
                # Evaluate shell redirections within this segment against current_dir
                for target in REDIRECT_TARGET.findall(segment):
                    if target.startswith("&"):
                        continue
                    clean_target = target.strip("'\"")
                    target_exp = _expand_shell_token(clean_target, current_dir)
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
                    if is_foreign_sessions_target(target_exp, cwd=current_dir):
                        sys.stderr.write("Blocked: writing to foreign .agents/sessions/ is strictly prohibited.\n")
                        return 2
                    if is_external(target_exp, prefixes, cwd=current_dir):
                        sensitive = _is_sensitive_external_path(target_exp, cwd=current_dir)
                        if sensitive:
                            sys.stderr.write(
                                "Blocked: shell redirection WRITES to a user path outside the vault.\n"
                                f"  {target_exp}\n" + (SENSITIVE_TARGET_HINT if sensitive else "")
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
                    # An unparseable fragment (e.g. `find ... \;` split at the escaped `;`) still
                    # contributes its path pieces to the external-path check.
                    _record_path_pieces(segment.split(), current_dir, False, mention_counts)
                    continue
                tokens = unwrap_command_tokens(tokens)
                if _bash_references_allow_external(segment, tokens, current_dir):
                    sys.stderr.write(
                        "Blocked: Bash commands referencing .agents/allow-external are strictly prohibited (use native Read).\n"
                    )
                    return 2
                if not tokens:
                    continue
                segment_literal = not _segment_has_unquoted_expansion(segment)
                _record_path_pieces(tokens, current_dir, segment_literal, mention_counts, split_words=not data_only_command)
                head = os.path.basename(tokens[0])
                if head == "git":
                    if _git_config_global_writes(tokens):
                        gitconfig_path = str(Path.home() / ".gitconfig")
                        sys.stderr.write(
                            "Blocked: git config --global WRITES to user global config outside the vault.\n"
                            f"  {gitconfig_path}\n"
                        )
                        return 2
                    for git_op in _git_write_path_operands(tokens):
                        exp_op = _expand_shell_token(git_op, current_dir)
                        if is_allow_external_target(exp_op, cwd=current_dir):
                            sys.stderr.write(
                                "Blocked: agent modification to .agents/allow-external is strictly prohibited.\n"
                            )
                            return 2
                        if is_foreign_sessions_target(exp_op, cwd=current_dir):
                            sys.stderr.write("Blocked: writing to foreign .agents/sessions/ is strictly prohibited.\n")
                            return 2
                        if is_external(exp_op, prefixes, cwd=current_dir):
                            resolved_op = _resolve_operand(git_op, current_dir, segment_literal) or exp_op
                            sensitive = _is_sensitive_external_path(resolved_op)
                            if sensitive:
                                sys.stderr.write(
                                    "Blocked: this tool call WRITES to a user path outside the vault.\n"
                                    f"  {resolved_op}\n" + (SENSITIVE_TARGET_HINT if sensitive else "")
                                )
                                return 2
                            if resolved_op not in deferred_external:
                                deferred_external.append(resolved_op)
                elif head in ("cd", "pushd"):
                    args = [t for t in tokens[1:] if not t.startswith("-") and t != "--"]
                    dest = args[0] if args else "~"
                    dest_exp = _expand_shell_token(dest, current_dir)
                    lexical_dest = Path(dest_exp) if Path(dest_exp).is_absolute() else current_dir / dest_exp
                    try:
                        resolved_dest = lexical_dest.resolve()
                    except (OSError, RuntimeError):
                        # A symlink loop (RuntimeError on Python <= 3.12) must not crash the guard.
                        sys.stderr.write(
                            "Blocked: the cd destination cannot be resolved (symlink loop?); this fails closed.\n"
                            f"  {dest_exp}\n"
                        )
                        return 2
                    if is_external(str(resolved_dest), prefixes, cwd=current_dir):
                        sensitive = _is_sensitive_external_path(str(resolved_dest))
                        if sensitive:
                            sys.stderr.write(
                                "Blocked: this tool call changes directory outside the vault.\n"
                                f"  {dest_exp}\n" + (SENSITIVE_TARGET_HINT if sensitive else "")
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
                        expanded_tok = _expand_shell_token(dest_tok, current_dir)
                        if is_allow_external_target(expanded_tok):
                            sys.stderr.write(
                                "Blocked: agent modification to .agents/allow-external is strictly prohibited.\n"
                            )
                            return 2
                        if is_foreign_sessions_target(expanded_tok, cwd=current_dir):
                            sys.stderr.write("Blocked: writing to foreign .agents/sessions/ is strictly prohibited.\n")
                            return 2
                        if is_external(expanded_tok, prefixes, cwd=current_dir):
                            sensitive = _is_sensitive_external_path(expanded_tok, cwd=current_dir)
                            if sensitive:
                                sys.stderr.write(
                                    "Blocked: this tool call WRITES to a user path outside the vault.\n"
                                    f"  {expanded_tok}\n" + (SENSITIVE_TARGET_HINT if sensitive else "")
                                )
                                return 2
                            if expanded_tok not in deferred_external:
                                deferred_external.append(expanded_tok)
                elif head in MUTATING_HEADS:
                    for tok in tokens[1:]:
                        if tok == "--" or tok.startswith("-"):
                            continue
                        expanded_tok = _expand_shell_token(tok, current_dir)
                        if head == "mkdir":
                            # A mkdir operand is always a directory, even before it exists.
                            expanded_tok = expanded_tok.rstrip("/\\") + "/"
                        if is_allow_external_target(expanded_tok):
                            sys.stderr.write(
                                "Blocked: agent modification to .agents/allow-external is strictly prohibited.\n"
                            )
                            return 2
                        if is_foreign_sessions_target(expanded_tok, cwd=current_dir):
                            sys.stderr.write("Blocked: writing to foreign .agents/sessions/ is strictly prohibited.\n")
                            return 2
                        if is_external(expanded_tok, prefixes, cwd=current_dir):
                            sensitive = _is_sensitive_external_path(expanded_tok, cwd=current_dir)
                            if sensitive:
                                sys.stderr.write(
                                    "Blocked: this tool call WRITES to a user path outside the vault.\n"
                                    f"  {expanded_tok}\n" + (SENSITIVE_TARGET_HINT if sensitive else "")
                                )
                                return 2
                            if expanded_tok not in deferred_external:
                                deferred_external.append(expanded_tok)
                elif head in INTERPRETERS or _interpreter_family(head):
                    kind, operand = _interpreter_invocation(tokens)
                    if kind == "inline":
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
                    elif kind == "script":
                        resolved_script = _resolve_operand(operand, current_dir, segment_literal)
                        if resolved_script is None:
                            sys.stderr.write(
                                "Blocked: the executed script path is dynamic and cannot be resolved; this fails closed.\n"
                                f"  {operand}\n"
                            )
                            return 2
                        if is_external(resolved_script, prefixes, cwd=current_dir):
                            exec_records.append((head, resolved_script))
                elif "/" in tokens[0]:
                    resolved_exec = _resolve_operand(tokens[0], current_dir, segment_literal)
                    if resolved_exec is None:
                        sys.stderr.write(
                            "Blocked: the executed program path is dynamic and cannot be resolved; this fails closed.\n"
                            f"  {tokens[0]}\n"
                        )
                        return 2
                    if is_external(resolved_exec, prefixes, cwd=current_dir):
                        exec_records.append(("", resolved_exec))

            if not deferred_external and not exec_records and bash_reads_only(scan_command):
                return 0

            # Check absolute or tilde offender paths in command
            scan_payload = payload
            if scan_command != command:
                scan_input = dict(tool_input)
                scan_input["command"] = scan_command
                scan_payload = dict(payload, tool_input=scan_input)
            offenders = offending_paths(scan_payload)
            # A relative path is the absolute path it resolves to: every token that resolves
            # (against its segment's working directory) outside the vault is an offender, whatever
            # wraps it (timeout, sudo, xargs, find -exec, source, bash -c, a subshell).
            relative_external = [
                piece for piece in mention_counts
                if piece not in {_norm_ref(o) for o in offenders} and is_external(piece, prefixes)
            ]
            for item in deferred_external + [path for _interp, path in exec_records] + relative_external:
                if _norm_ref(item) not in {_norm_ref(o) for o in offenders}:
                    offenders.append(item)
            if offenders:
                listed = "\n".join(f"  {p}" for p in offenders[:5])
                try:
                    exec_message = _external_execution_message(offenders, exec_records, deferred_external, mention_counts)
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
        for key in _path_input_keys(tool_input):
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
