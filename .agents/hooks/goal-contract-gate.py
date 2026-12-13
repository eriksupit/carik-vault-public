#!/usr/bin/env python3
"""PreToolUse gate: enforce ## Goal Contract before modifying engineering surfaces.

Scope is an explicit ALLOWLIST of engineering and governance surfaces (docs/, profiles/,
scripts/, .agents/hooks/, .agents/skills/, .agents/commands/, .claude/, .codex/, plus
root governance files AGENTS.md, WORKFLOW.md, SCOPE.md, CREATIVE-LAW.md, and
.agents/hooks.json). work/ is deliberately ungated; .agents/telemetry/ and
.agents/incidents/ (plus .agents/Incidents.md) are explicitly exempt (R1) so proactive
rule_only incident recording and index sync are never blocked.

The oracle is STRUCTURED and turn-scoped (P3-EPOCH):
- Only assistant text blocks count (ignoring user/tool payloads, blockquotes, and code
  fences).
- A valid block must have an exact `^## Goal Contract$` heading line followed by all 5
  required labels (`Objective`, `Completion condition`, `Evaluator`, `Out of scope`,
  `Ultimate goal`).
- Same-turn tool calls reuse the current turn's valid block; a prior turn's block does
  NOT satisfy a new user turn unless the current turn carries an explicit continuation
  marker `<!-- goal-contract-continue: turn=<id> scope=<sha256_or_monitor_digest> -->`
  whose scope matches a prior valid block SHA-256 or an approved monitor ledger digest.
- Honest limit (R6): without a monitor ledger digest, the continuation marker is
  agent-asserted (a recency proxy, not semantic task detection).
- Honest limit (H1): shell-command mutation detection is best-effort, not deterministic;
  physical sandbox leases remain the deterministic boundary.

Fail-open semantics: a missing transcript path, an inaccessible transcript, or
unrecognized non-JSON transcript format emits a redacted stderr diagnostic and exits 0
without claiming the contract was verified.
"""
from __future__ import annotations

import hashlib
import json
import os
import posixpath
import re
import shlex
import subprocess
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
CONTINUE_RE = re.compile(
    r"<!--\s*goal-contract-continue:\s*turn=([^\s>]+)\s+scope=([0-9a-fA-F]{64})\s*-->"
)
SEGMENT_SPLIT = re.compile(r"&&|\|\||;|\||\n")

DENY_MESSAGE = (
    "Blocked: Goal Contract missing.\n"
    "Per AGENTS.md and define-goal/SKILL.md, you must post the '## Goal Contract' block "
    "visibly in chat (Objective, Completion condition, Evaluator, Out of scope, Ultimate goal) "
    "in the current turn before performing mutating actions on substantive files.\n"
)


def _root_aliases(root: Path) -> tuple[str, ...]:
    aliases: list[str] = []
    for cand in (
        str(root),
        str(root.resolve()),
        os.environ.get("CLAUDE_PROJECT_DIR", ""),
        os.environ.get("AGENT_PROJECT_DIR", ""),
    ):
        raw = cand.strip()
        if not raw:
            continue
        abs_c = os.path.abspath(os.path.expanduser(raw))
        try:
            if Path(abs_c).resolve() == root.resolve():
                norm_c = posixpath.normpath(abs_c.replace("\\", "/"))
                if norm_c not in aliases:
                    aliases.append(norm_c)
        except OSError:
            continue
    return tuple(aliases)


def relative_path(path_str: str, root: Path) -> str | None:
    s = path_str.strip().strip("'\"")
    if not s:
        return None
    s = os.path.expanduser(s).replace("\\", "/")
    if s.startswith("/"):
        norm_p = posixpath.normpath(s)
        for root_s in _root_aliases(root):
            if norm_p.casefold() == root_s.casefold():
                return ""
            prefix = root_s.rstrip("/") + "/"
            if norm_p.casefold().startswith(prefix.casefold()):
                return norm_p[len(prefix) :]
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


def transcript_text(transcript_path: Path) -> str | None:
    try:
        return transcript_path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        pass
    except OSError:
        return None
    try:
        result = subprocess.run(
            ["zstd", "-dc", str(transcript_path)],
            text=True,
            capture_output=True,
            timeout=30,
            check=False,
        )
        if result.returncode == 0:
            return result.stdout
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def _extract_valid_contract_blocks(text: str) -> list[str]:
    """Return canonical text of every valid 5-label ## Goal Contract block outside fences/quotes."""
    lines = text.splitlines()
    in_fence = False
    blocks: list[str] = []
    i = 0
    while i < len(lines):
        stripped = lines[i].strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            i += 1
            continue
        if in_fence or stripped.startswith(">"):
            i += 1
            continue
        if stripped == "## Goal Contract":
            buf = [stripped]
            j = i + 1
            inner_fence = False
            while j < len(lines):
                s = lines[j].strip()
                if s.startswith("```"):
                    inner_fence = not inner_fence
                    break
                if not inner_fence and s.startswith("## ") and s != "## Goal Contract":
                    break
                if not s.startswith(">"):
                    buf.append(lines[j])
                j += 1
            block_text = "\n".join(buf).strip()
            if all(pat.search(block_text) for pat in REQUIRED_LABELS):
                blocks.append(block_text)
            i = j
            continue
        i += 1
    return blocks


def _is_user_turn_entry(entry: dict) -> bool:
    etype = str(entry.get("type") or "").lower()
    role = str(entry.get("role") or (entry.get("message") or {}).get("role") or "").lower()
    is_user = ("user" in etype) or (role == "user")
    if not is_user:
        return False
    # Exclude pure tool_result plumbing envelopes
    content = (entry.get("message") or {}).get("content") or entry.get("content")
    if isinstance(content, list) and content:
        if all(isinstance(b, dict) and b.get("type") == "tool_result" for b in content):
            return False
    return True


def _extract_assistant_text_from_entry(entry: dict) -> str:
    etype = str(entry.get("type") or "").lower()
    role = str(entry.get("role") or (entry.get("message") or {}).get("role") or "").lower()
    if not ("assistant" in etype or "response" in etype or role == "assistant"):
        return ""
    content = (entry.get("message") or {}).get("content") or entry.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if not isinstance(block, dict):
                continue
            btype = block.get("type")
            if btype in (None, "text") and isinstance(block.get("text"), str):
                parts.append(block["text"])
        return "\n".join(parts)
    return ""


def _monitor_approved_digests(root: Path | None) -> set[str]:
    """Collect ONLY exact 64-hex sha256 values from `goal_contract_approved` events (RT-M6, H3)."""
    if root is None:
        return set()
    runs_dir = root / ".agents" / "sessions" / "runs"
    if not runs_dir.is_dir():
        return set()
    digests: set[str] = set()
    hex64 = re.compile(r"^[0-9a-fA-F]{64}$")
    try:
        for ledger in runs_dir.glob("*/monitor/ledger.jsonl"):
            if ledger.is_symlink() or not ledger.is_file():
                continue
            for line in ledger.read_text(encoding="utf-8", errors="ignore").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(rec, dict) or rec.get("event") != "goal_contract_approved":
                    continue
                val = rec.get("sha256")
                if isinstance(val, str) and hex64.fullmatch(val):
                    digests.add(val.lower())
    except OSError:
        pass
    return digests


def has_goal_contract_in_transcript(transcript_path: Path, root: Path | None = None) -> bool:
    text = transcript_text(transcript_path)
    if text is None:
        return False
    json_lines = [ln.strip() for ln in text.splitlines() if ln.strip().startswith("{")]
    if not json_lines:
        sys.stderr.write("[goal-contract-gate] unrecognized non-JSON transcript format; failing open.\n")
        return True

    current_turn = 0
    last_valid_turn = -1
    prior_hashes: set[str] = set()
    current_turn_texts: list[str] = []

    for line in json_lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if not isinstance(entry, dict):
            continue
        if _is_user_turn_entry(entry):
            current_turn += 1
            current_turn_texts = []
            continue
        atext = _extract_assistant_text_from_entry(entry)
        if not atext:
            continue
        current_turn_texts.append(atext)
        for blk in _extract_valid_contract_blocks(atext):
            digest = hashlib.sha256(blk.encode("utf-8")).hexdigest().lower()
            prior_hashes.add(digest)
            last_valid_turn = current_turn

    if last_valid_turn == current_turn:
        return True

    if not prior_hashes and not current_turn_texts:
        return False

    # Cross-turn carry-forward allowed ONLY via explicit structured continuation marker
    # matching BOTH exact current turn index and exact 64-hex approved scope (RT-M6, H3)
    approved_scopes = prior_hashes | _monitor_approved_digests(root)
    if not approved_scopes:
        return False
    valid_turn_tokens = {str(current_turn), f"t{current_turn}"}
    for atext in current_turn_texts:
        for m in CONTINUE_RE.finditer(atext):
            turn_tok = m.group(1).strip().lower()
            scope = m.group(2).lower()
            if turn_tok in valid_turn_tokens and scope in approved_scopes:
                return True
    return False


def _extract_shell_targets(command: str, _depth: int = 0) -> list[str]:
    """Best-effort extraction of filesystem write targets from shell commands."""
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

    segments: list[list[str]] = []
    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars="();<>|&\n")
        lexer.commenters = ""
        lexer.whitespace = " \t\r"
        lexer.whitespace_split = True
        tokens = _split_punct_tokens(list(lexer))
        current: list[str] = []
        i = 0
        while i < len(tokens):
            tok = tokens[i]
            if _is_segment_sep(tok):
                if current:
                    segments.append(current)
                    current = []
                i += 1
                continue
            if tok in redirect_ops:
                if i + 1 < len(tokens) and not _is_segment_sep(tokens[i + 1]):
                    target = tokens[i + 1].strip().strip("'\"")
                    if target and not target.startswith("&"):
                        raw_targets.append(target)
                    i += 2
                    continue
                i += 1
                continue
            if tok == ">&":
                if i + 1 < len(tokens) and not _is_segment_sep(tokens[i + 1]):
                    nxt = tokens[i + 1].strip().strip("'\"")
                    if nxt and nxt != "-" and not nxt.isdigit() and not nxt.startswith("&"):
                        raw_targets.append(nxt)
                    i += 2
                    continue
                i += 1
                continue
            current.append(tok)
            i += 1
        if current:
            segments.append(current)
    except ValueError:
        # Fail closed on unbalanced quotes: bash may still execute earlier lines before the syntax error.
        for m in re.finditer(r"(?:>>?)\s*([^\s;&|]+)", command):
            tok = m.group(1).strip().strip("'\"")
            if tok and not tok.startswith("&"):
                raw_targets.append(tok)
        for seg in SEGMENT_SPLIT.split(command):
            seg_toks = seg.split()
            if seg_toks:
                segments.append(seg_toks)

    for tokens in segments:
        if not tokens:
            continue
        cmd = os.path.basename(tokens[0])
        args = tokens[1:]
        if cmd in ("sh", "bash", "zsh", "dash"):
            i = 0
            while i < len(args):
                a = args[i]
                if a == "--":
                    break
                if re.fullmatch(r"-[A-Za-z]*c", a) and i + 1 < len(args):
                    raw_targets.extend(_extract_shell_targets(args[i + 1], _depth=_depth + 1))
                    break
                i += 1
        elif cmd == "eval":
            eval_args = [a for a in args if a != "--"]
            if eval_args:
                raw_targets.extend(_extract_shell_targets(" ".join(eval_args), _depth=_depth + 1))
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
    return raw_targets


def extract_gated_targets(payload: dict, root: Path) -> list[str]:
    tool_input = payload.get("tool_input") or {}
    if not isinstance(tool_input, dict):
        return []
    targets: list[str] = []
    for key in ("file_path", "path", "target_file", "TargetFile", "destination"):
        val = tool_input.get(key)
        if isinstance(val, str) and val.strip():
            rel = relative_path(val.strip(), root)
            if rel and is_gated_path(rel) and rel not in targets:
                targets.append(rel)

    command = tool_input.get("command")
    if isinstance(command, str) and command:
        for token in _extract_shell_targets(command):
            rel = relative_path(token, root)
            if rel and is_gated_path(rel) and rel not in targets:
                targets.append(rel)
    return targets


def transcript_accessible(transcript_path: Path) -> bool:
    if not transcript_path.is_file():
        return False
    return transcript_text(transcript_path) is not None


def main() -> int:
    try:
        payload = json.load(sys.stdin)
        root = Path(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()).resolve()
        targets = extract_gated_targets(payload, root)
        if not targets:
            return 0

        transcript_str = payload.get("transcript_path", "")
        if not transcript_str:
            return 0

        t_path = Path(transcript_str)
        if not transcript_accessible(t_path):
            return 0

        if not has_goal_contract_in_transcript(t_path, root=root):
            sys.stderr.write(DENY_MESSAGE)
            return 2

        return 0
    except Exception:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
