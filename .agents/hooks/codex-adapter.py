#!/usr/bin/env python3
"""Translate Codex hook envelopes and dispatch the canonical shared hooks."""
from __future__ import annotations

import json
import os
import re
import stat
import subprocess
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
HOOKS = Path(__file__).resolve().parent
PATCH_PATH = re.compile(r"^\*\*\* (Add|Update|Delete) File: (.+)$", re.MULTILINE)
MOVE_PATH = re.compile(r"^\*\*\* Move to: (.+)$", re.MULTILINE)


def redacted(value):
    if isinstance(value, dict):
        return {key: redacted(item) for key, item in value.items()}
    if isinstance(value, list):
        return [redacted(item) for item in value]
    if isinstance(value, str):
        value = re.sub(r"/(?:Users|home)/[^\s\"']+", "<USER_PATH>", value)
        return value if len(value) <= 500 else value[:500] + "<TRUNCATED>"
    return value


def record_probe(payload: dict, mode: str, target: str = "") -> None:
    destination = os.environ.get("VAULT_HOOK_PROBE_DIR")
    if not destination:
        return
    try:
        root = Path(destination).resolve()
        if not (str(root).startswith("/private/tmp/") or str(root).startswith("/tmp/")):
            return
        root.mkdir(parents=True, exist_ok=True)
        event = re.sub(r"[^A-Za-z0-9_-]", "_", str(payload.get("hook_event_name", "unknown")))
        body = {"adapter_mode": mode, "target": target, "payload": redacted(payload)}
        (root / f"{event}-{uuid.uuid4().hex}.json").write_text(
            json.dumps(body, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except OSError:
        pass


def load_payload() -> dict:
    try:
        value = json.load(sys.stdin)
        return value if isinstance(value, dict) else {}
    except (json.JSONDecodeError, ValueError):
        return {}


def project_env() -> dict[str, str]:
    env = os.environ.copy()
    if "AGENT_PROJECT_DIR" not in env:
        env["AGENT_PROJECT_DIR"] = str(ROOT)
    if "CLAUDE_PROJECT_DIR" not in env:
        env["CLAUDE_PROJECT_DIR"] = str(ROOT)
    return env


def git_root_matches() -> bool:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=ROOT,
            text=True,
            capture_output=True,
            timeout=5,
            check=False,
        )
        if result.returncode != 0 or not result.stdout.strip():
            # Not a git repository: a generated vault before `git init`. Enforcement
            # must still run — activation never depends on git being present.
            return True
        return Path(result.stdout.strip()).resolve() == ROOT
    except (OSError, subprocess.SubprocessError):
        return True


def run_hook(script: str, payload: dict, args: list[str] | None = None) -> subprocess.CompletedProcess[str] | None:
    target = (HOOKS / script).resolve()
    if target.parent != HOOKS or not target.is_file():
        return None
    try:
        cmd = [sys.executable, str(target)]
        if args:
            cmd.extend(args)
        return subprocess.run(
            cmd,
            input=json.dumps(payload),
            text=True,
            capture_output=True,
            cwd=ROOT,
            env=project_env(),
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        # Present but unrunnable or timed out: fail-closed sentinel for PreToolUse;
        # advisory lifecycle hooks (UserPromptSubmit/Stop/patch_post) inspect _adapter_exec_error
        # and degrade to a clean fail-open no-op instead of blocking prompts or Stop turns.
        cp = subprocess.CompletedProcess([script], 2, "", f"Blocked: {script} could not run or timed out; this fails closed.\n")
        setattr(cp, "_adapter_exec_error", True)
        return cp


_CODEX_UNIVERSAL_FIELDS = (
    ("continue", bool),
    ("stopReason", str),
    ("suppressOutput", bool),
    ("systemMessage", str),
)


def project_codex_output(parsed: dict, event: str) -> dict:
    """Project a child hook JSON object onto Codex CLI's strict wire schema."""
    projected: dict = {}
    for key, expected_type in _CODEX_UNIVERSAL_FIELDS:
        value = parsed.get(key)
        if isinstance(value, expected_type):
            projected[key] = value
    if parsed.get("decision") == "block":
        projected["decision"] = "block"
        raw_reason = parsed.get("reason")
        if isinstance(raw_reason, str) and raw_reason.strip():
            projected["reason"] = raw_reason
        else:
            projected["reason"] = (
                "Hook blocked user prompt."
                if event == "UserPromptSubmit"
                else "Hook requested continuation."
            )
    if event == "UserPromptSubmit":
        hso = parsed.get("hookSpecificOutput")
        if isinstance(hso, dict):
            ctx = hso.get("additionalContext")
            if isinstance(ctx, str) and ctx.strip():
                projected["hookSpecificOutput"] = {
                    "hookEventName": "UserPromptSubmit",
                    "additionalContext": ctx,
                }
    return projected


def emit(result: subprocess.CompletedProcess[str] | None, event: str) -> int:
    if result is None:
        return 0
    if event in ("UserPromptSubmit", "Stop"):
        trimmed = result.stdout.strip() if result.stdout else ""
        if trimmed:
            try:
                parsed = json.loads(trimmed)
            except (json.JSONDecodeError, ValueError):
                parsed = None
            if isinstance(parsed, dict):
                sys.stdout.write(json.dumps(project_codex_output(parsed, event)))
            elif event == "UserPromptSubmit" and not trimmed.startswith(("{", "[")):
                sys.stdout.write(result.stdout)
            elif result.returncode == 0:
                sys.stdout.write("{}")
            else:
                sys.stdout.write(result.stdout)
        elif event == "Stop" and result.returncode == 0:
            sys.stdout.write("{}")
    elif result.stdout:
        sys.stdout.write(result.stdout)
    if result.stderr:
        sys.stderr.write(result.stderr)
    return result.returncode


def patch_targets(payload: dict) -> list[tuple[str, str, str, str]]:
    tool_input = payload.get("tool_input") or {}
    command = tool_input.get("command", "") if isinstance(tool_input, dict) else ""
    if not isinstance(command, str):
        return []
    matches = list(PATCH_PATH.finditer(command))
    targets: list[tuple[str, str, str, str]] = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else command.find("*** End Patch", match.end())
        section = command[match.start() : end if end >= 0 else len(command)]
        action, path = match.group(1), match.group(2).strip()
        move = MOVE_PATH.search(section)
        result_path = move.group(1).strip() if move else path
        targets.append((result_path, action, section, path))
    return list(dict.fromkeys(targets))


def patch_paths(payload: dict) -> list[str]:
    tool_input = payload.get("tool_input") or {}
    command = tool_input.get("command", "") if isinstance(tool_input, dict) else ""
    if not isinstance(command, str):
        return []
    paths = [match.group(2).strip() for match in PATCH_PATH.finditer(command)]
    paths.extend(path.strip() for path in MOVE_PATH.findall(command))
    return list(dict.fromkeys(paths))


MAX_PROJECTION_BYTES = 1024 * 1024
_UNREAD = object()


def read_source_text(path: str) -> str | None:
    """Read a source file once, refusing (None) anything over MAX_PROJECTION_BYTES by fstat size
    before reading, non-regular files, unreadable files, and invalid UTF-8."""
    target = Path(path)
    if not target.is_absolute():
        target = ROOT / target
    try:
        fd = os.open(str(target), os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
    except OSError:
        return None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_PROJECTION_BYTES:
            return None
        raw = os.read(fd, MAX_PROJECTION_BYTES + 1)
        if len(raw) > MAX_PROJECTION_BYTES:
            return None
        return raw.decode("utf-8")
    except (OSError, ValueError):
        return None
    finally:
        os.close(fd)


def projected_text(path: str, action: str, section: str, source_path: str = "", text: object = _UNREAD) -> str:
    """Approximate post-patch text for prose/citation gates (never used as an exact post-image)."""
    if action == "Delete":
        return ""
    if text is _UNREAD:
        text = read_source_text(source_path or path)
    lines = text.splitlines() if isinstance(text, str) else []
    for line in section.splitlines():
        if line.startswith("-") and not line.startswith("---"):
            try:
                lines.remove(line[1:])
            except ValueError:
                pass
        elif line.startswith("+") and not line.startswith("+++"):
            lines.append(line[1:])
    return "\n".join(lines)


def exact_post_image(action: str, section: str, original: str | None) -> str | None:
    """Exact resulting file text of one apply_patch section, or None when it is not knowable without
    guessing: Delete or unknown actions, an unreadable/oversized source, `*** End of File` markers,
    anchored `@@ <context>` hunks, hunks without old lines, or an old block that is absent or occurs
    more than once in the file."""
    if action == "Add":
        body = [ln for ln in section.splitlines() if not ln.startswith("*** ")]
        out = "".join(ln[1:] + "\n" for ln in body if ln.startswith("+"))
        return out if len(out) <= MAX_PROJECTION_BYTES else None
    if action != "Update" or original is None:
        return None
    if any(ln.strip() == "*** End of File" for ln in section.splitlines()):
        return None
    body = [ln for ln in section.splitlines() if not ln.startswith("*** ")]
    lines = original.splitlines()
    hunks: list[list[tuple[str, str]]] = [[]]
    for ln in body:
        if ln.startswith("@@"):
            if ln.strip() != "@@":
                return None
            hunks.append([])
        elif ln[:1] in (" ", "-", "+"):
            hunks[-1].append((ln[0], ln[1:]))
        elif ln == "":
            hunks[-1].append((" ", ""))
        else:
            return None
    cursor = 0
    for hunk in hunks:
        if not hunk:
            continue
        old = [text for tag, text in hunk if tag in (" ", "-")]
        new = [text for tag, text in hunk if tag in (" ", "+")]
        if not old:
            return None
        matches = [i for i in range(len(lines) - len(old) + 1) if lines[i : i + len(old)] == old]
        if len(matches) != 1 or matches[0] < cursor:
            return None
        at = matches[0]
        lines[at : at + len(old)] = new
        cursor = at + len(new)
    out = "\n".join(lines) + ("\n" if original.endswith("\n") or not original else "")
    return out if len(out) <= MAX_PROJECTION_BYTES else None


def file_payload(
    payload: dict, path: str, action: str, section: str, source_path: str = "", *, move_source: bool = False
) -> dict:
    """Per-file payload. The source is read at most once. The vacated source endpoint of a Move
    carries no content and no post_image (it is removed; the destination text is not its image)."""
    result = dict(payload)
    if move_source:
        result["tool_input"] = {"file_path": path, "content": ""}
        return result
    text = read_source_text(source_path or path) if action != "Delete" else None
    tool_input: dict = {
        "file_path": path,
        "content": projected_text(path, action, section, source_path, text=text),
    }
    exact = exact_post_image(action, section, text)
    if exact is not None:
        tool_input["post_image"] = exact
    result["tool_input"] = tool_input
    return result


def direct(payload: dict, script: str, extra_args: list[str] | None = None) -> int:
    event = str(payload.get("hook_event_name") or "")
    result = run_hook(script, payload, extra_args)
    if result is None and script == "vault-boundary-guard.py":
        # The boundary guard ships with every vault; a missing, unreadable, or timed-out guard
        # must never become an allow.
        sys.stderr.write("Blocked: vault-boundary-guard.py is unavailable or timed out; failing closed.\n")
        return 2
    if (
        result is not None
        and getattr(result, "_adapter_exec_error", False)
        and event in ("UserPromptSubmit", "Stop")
        and script != "vault-boundary-guard.py"
    ):
        if event == "Stop":
            sys.stdout.write("{}")
        return 0
    return emit(result, event)


def tool_payloads(payload: dict) -> list[tuple[str, dict]]:
    """Return (action, per-file payload) pairs for apply_patch, Write, and Edit."""
    tool_input = payload.get("tool_input")
    tool_name = payload.get("tool_name")
    if tool_name in ("Write", "Edit") and isinstance(tool_input, dict):
        path = tool_input.get("file_path") or tool_input.get("path")
        if not isinstance(path, str) or not path:
            return []
        return [(tool_name, {**payload, "tool_input": {**tool_input, "file_path": path}})]
    return [
        (action, file_payload(payload, path, action, section, source_path))
        for path, action, section, source_path in patch_targets(payload)
    ]


def patch_pre(payload: dict) -> int:
    tool_input = payload.get("tool_input")
    tool_name = payload.get("tool_name")
    if tool_name in ("Write", "Edit") and isinstance(tool_input, dict):
        items = tool_payloads(payload)
        for action, f_payload in items:
            for script in (
                "goal-contract-gate.py",
                "discussion-intake-gate.py",
                "artifact-research-gate.py",
                "prose-language-gate.py",
                "incident-gate.py",
            ):
                result = run_hook(script, f_payload)
                if result is not None and result.returncode != 0:
                    return emit(result, "PreToolUse")
        return 0

    for result_path, action, section, source_path in patch_targets(payload):
        # P3-EPOCH: Delete and both sides of Move/Rename must pass goal-contract-gate + incident-gate
        if action == "Delete":
            del_payload = file_payload(payload, result_path, action, section, source_path)
            for script in ("goal-contract-gate.py", "incident-gate.py"):
                result = run_hook(script, del_payload)
                if result is not None and result.returncode != 0:
                    return emit(result, "PreToolUse")
            continue

        if source_path and source_path != result_path:
            src_payload = file_payload(payload, source_path, action, section, source_path, move_source=True)
            for script in ("goal-contract-gate.py", "incident-gate.py"):
                result = run_hook(script, src_payload)
                if result is not None and result.returncode != 0:
                    return emit(result, "PreToolUse")

        f_payload = file_payload(payload, result_path, action, section, source_path)
        for script in (
            "goal-contract-gate.py",
            "discussion-intake-gate.py",
            "artifact-research-gate.py",
            "prose-language-gate.py",
            "incident-gate.py",
        ):
            result = run_hook(script, f_payload)
            if result is not None and result.returncode != 0:
                return emit(result, "PreToolUse")
    return 0


def patch_post(payload: dict) -> int:
    for action, f_payload in tool_payloads(payload):
        if action not in ("Write", "Edit"):
            f_payload["tool_name"] = "Edit"
        for script in ("frontmatter-reminder.py", "artifact-preview-gate.py"):
            result = run_hook(script, f_payload)
            if result is not None and result.stderr and not getattr(result, "_adapter_exec_error", False):
                sys.stderr.write(result.stderr)
    return 0


def main() -> int:
    payload = load_payload()
    if not payload or not git_root_matches():
        return 0
    if len(sys.argv) < 2:
        return 0
    mode = sys.argv[1]
    target = sys.argv[2] if len(sys.argv) >= 3 else ""
    extra_args = sys.argv[3:] if len(sys.argv) > 3 else None
    record_probe(payload, mode, target)
    if mode == "direct" and len(sys.argv) >= 3:
        return direct(payload, target, extra_args)
    if mode == "patch-pre":
        return patch_pre(payload)
    if mode == "patch-post":
        return patch_post(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
