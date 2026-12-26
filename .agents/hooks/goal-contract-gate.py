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

with YAML frontmatter `session_id`, `revision` (integer >= 1), `status: approved`, and a
non-empty `write_scope` list, followed by a `## Goal Contract` block carrying all five
labels (Objective, Completion condition, Evaluator, Out of scope, Ultimate goal). Every
gated target must match a `write_scope` grant: an entry ending in `/` grants strict
descendants of that directory; any other entry grants that exact file. An amendment
replaces the file and raises `revision`. Delegated brains share the coordinator's
session_id, so they inherit its approved scope; `brain-lease-guard.py` reserves
`.agents/sessions/contracts/` so a brain can never write its own approval.

Fail-closed semantics: once a gated target is identified, a missing session_id, a missing,
symlinked, or malformed contract, a status other than `approved`, a session mismatch, an
out-of-scope target, or any internal error denies the write (exit 2).

Honest limit: the gate proves that an approved contract was recorded for this session and
scope; it cannot prove who typed the approval. Owner approval itself remains a governed
text rule (AGENTS.md rule 5 and define-goal/SKILL.md).
"""
from __future__ import annotations

import json
import os
import posixpath
import re
import shlex
import sys
from pathlib import Path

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

REQUIRED_LABELS = (
    re.compile(r"(?i)\bObjective\b\s*:"),
    re.compile(r"(?i)\bCompletion condition\b\s*:"),
    re.compile(r"(?i)\bEvaluator\b\s*:"),
    re.compile(r"(?i)\bOut of scope\b\s*:"),
    re.compile(r"(?i)\bUltimate goal\b\s*:"),
)
SAFE_SESSION_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
CONTRACT_DIR = (".agents", "sessions", "contracts")
SEGMENT_SPLIT = re.compile(r"&&|\|\||;|\||\n")
DATA_FIRMLINK_PREFIX = "/System/Volumes/Data"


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
    "'## Goal Contract' block with all five labels (see define-goal/SKILL.md).\n"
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


def _extract_shell_targets(command: str, _depth: int = 0, root: Path | None = None) -> list[str]:
    """Best-effort extraction of filesystem write targets from shell commands.

    Targets are returned joined to the working directory each segment runs in, so
    `cd scripts && sed -i ... tool.py` yields `scripts/tool.py`.
    """
    if _depth > 3 or not command:
        return []
    raw_targets: list[str] = []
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

    # Each stream item is either ("subshell", "(" | ")") or ("seg", tokens, redirects, prev_sep, next_sep).
    items: list[tuple] = []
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
        # Fail closed on unbalanced quotes: bash may still execute earlier lines before the syntax error.
        for m in re.finditer(r"(?:>>?)\s*([^\s;&|]+)", command):
            tok = m.group(1).strip().strip("'\"")
            if tok and not tok.startswith("&"):
                raw_targets.append(tok)
        for seg in SEGMENT_SPLIT.split(command):
            seg_toks = seg.split()
            if seg_toks:
                items.append(("seg", seg_toks, [], "", ""))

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


def _collect_command_targets(
    tokens: list[str], raw_targets: list[str], _depth: int, root: Path | None = None
) -> None:
    """Append the write targets one shell command names (no redirects; those are per segment)."""
    if tokens:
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
            operands = [a for a in args if not a.startswith("-")]
            if operands:
                raw_targets.append(operands[-1])
        elif cmd in ("touch", "rm", "tee"):
            for a in args:
                if not a.startswith("-"):
                    raw_targets.append(a)
        elif cmd == "sed":
            has_in_place = any(a == "-i" or a.startswith("-i") or a == "--in-place" for a in args)
            if has_in_place:
                operands: list[str] = []
                i = 0
                saw_script = False
                while i < len(args):
                    a = args[i]
                    if a in ("-e", "-f"):
                        saw_script = True
                        i += 2
                        continue
                    if a == "-i":
                        # BSD sed `-i ''` or `-i .bak`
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
                    operands.append(a)
                    i += 1
                raw_targets.extend(operands)
        elif cmd == "perl":
            has_in_place = any(a == "-i" or a.startswith("-i") or (re.fullmatch(r"-[A-Za-z]+", a) and "i" in a[1:]) for a in args)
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
            # YAML flow list: `write_scope: [scripts/, AGENTS.md]`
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


def _contract_block_valid(body: str) -> bool:
    lines = body.splitlines()
    for idx, line in enumerate(lines):
        if line.strip() == "## Goal Contract":
            block: list[str] = []
            for nxt in lines[idx + 1 :]:
                if nxt.strip().startswith("## "):
                    break
                block.append(nxt)
            text = "\n".join(block)
            return all(pat.search(text) for pat in REQUIRED_LABELS)
    return False


def _grant_covers(grant: str, rel_target: str) -> bool:
    g = grant.strip().replace("\\", "/")
    if g.startswith("./"):
        g = g[2:]
    if not g or g.startswith("/") or ".." in g.split("/"):
        return False
    # Case-sensitive on purpose: on a case-sensitive volume `Scripts/` and `scripts/` are different
    # directories, and folding would widen the grant. On a case-insensitive volume a differently
    # cased spelling is denied, which is the safe direction.
    if g.endswith("/"):
        return rel_target.startswith(g) and len(rel_target) > len(g)
    return rel_target == g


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
    meta, body = _parse_frontmatter(path.read_text(encoding="utf-8"))
    if meta.get("session_id") != session_id:
        raise GateDeny("contract session_id does not match this session")
    if meta.get("status") != "approved":
        raise GateDeny("contract status is not approved")
    revision = meta.get("revision")
    if not isinstance(revision, str) or not revision.isdigit() or int(revision) < 1:
        raise GateDeny("contract revision must be an integer >= 1")
    scope = meta.get("write_scope")
    if not isinstance(scope, list) or not scope:
        raise GateDeny("contract write_scope must be a non-empty list")
    if not _contract_block_valid(body):
        raise GateDeny("contract body lacks a '## Goal Contract' block with all five labels")
    return {"scope": scope, "revision": int(revision)}


def main() -> int:
    try:
        payload = json.load(sys.stdin)
        if not isinstance(payload, dict):
            raise GateDeny("payload is not a JSON object")
        root = Path(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()).resolve()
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
