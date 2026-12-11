#!/usr/bin/env python3
"""Monitor-owned JIT skill gates. The caller supplies authenticated review results.

No loader discovers scratch skills. The monitor launches ephemeral scripts from
outside all worker sandboxes. A promotion brief requests protected grants; this
module never grants them or writes to the installed skill store.
"""

from contextlib import ExitStack, contextmanager
import ctypes
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import unicodedata


RUNS = (".agents", "sessions", "runs")
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
FILE_FLAGS = os.O_NOFOLLOW | os.O_NONBLOCK
EXEC_BITS = stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH
SCRIPT_SUFFIXES = frozenset({".sh", ".bash", ".zsh", ".fish", ".ksh", ".py", ".pyw", ".pl", ".pm", ".rb", ".js",
                             ".mjs", ".cjs", ".ts", ".tsx", ".lua", ".php", ".ps1", ".bat", ".cmd", ".jar", ".wasm"})
CREDENTIAL_PATHS = (".ssh", ".aws", ".gnupg", ".kube", ".config/gh", ".git-credentials", ".netrc", ".npmrc",
                    ".docker/config.json", ".claude", ".codex", ".omp", ".pi", "Library/Keychains")


class JitSkillError(ValueError):
    pass


def text(value):
    if not isinstance(value, str) or not value.strip():
        raise JitSkillError("non-empty text required")
    if any(unicodedata.category(char) in ("Cc", "Cf", "Cs", "Zl", "Zp") for char in value):
        raise JitSkillError("unsafe display text")
    return value


def identifier(value, *, slug=False):
    pattern = r"[a-z0-9]+(?:-[a-z0-9]+)*" if slug else r"[A-Za-z0-9_-][A-Za-z0-9._-]*"
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise JitSkillError("invalid run, brain, vault, or skill identifier")
    return value


def relative_parts(value):
    value = text(value)
    parts = tuple(value.split("/"))
    if "\\" in value or any(part in ("", ".", "..") for part in parts):
        raise JitSkillError("expected a safe relative path")
    return parts


def json_bytes(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


@contextmanager
def directory(parent, *parts):
    try:
        with ExitStack() as stack:
            for part in parts:
                parent = os.open(part, DIR_FLAGS, dir_fd=parent)
                stack.callback(os.close, parent)
            yield parent
    except OSError as exc:
        raise JitSkillError("inaccessible directory or unsafe file path") from exc


def file_stamp(info):
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise JitSkillError("expected a single-link regular file")
    return info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns


@contextmanager
def stable_file(parent, name):
    before = file_stamp(os.lstat(name, dir_fd=parent))
    fd = os.open(name, os.O_RDONLY | FILE_FLAGS, dir_fd=parent)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if file_stamp(info) != before:
            raise JitSkillError("file changed before read")
        yield stream, info
        if file_stamp(os.fstat(fd)) != before or file_stamp(os.lstat(name, dir_fd=parent)) != before:
            raise JitSkillError("file changed during read")


def file_paths(root):
    for name in os.listdir(root):
        relative_parts(name)
        info = os.lstat(name, dir_fd=root)
        if stat.S_ISDIR(info.st_mode):
            with directory(root, name) as child:
                for parts in file_paths(child):
                    yield (name, *parts)
        else:
            file_stamp(info)
            yield (name,)


def sbpl_path(path):
    path = Path(path)
    if not path.is_absolute() or ".." in path.parts or path == Path("/"):
        raise JitSkillError("sandbox paths must be absolute and narrower than root")
    return json.dumps(text(str(path)), ensure_ascii=False)


def build_ephemeral_sbpl_profile(script_scratch_dir, host_tmp_dir, *, home=None):
    """Render only the two writable directory scopes and /dev/null."""
    home = Path.home() if home is None else Path(home)
    tmp = Path(host_tmp_dir)
    if len(tmp.parts) < 5 or tmp.name != "tmp" or tmp.parents[2].name != "carik-runs":
        raise JitSkillError("expected the per-brain host-cache tmp directory")
    rules = ["(version 1)", "(allow default)", '(deny file-write* (subpath "/"))',
             "(deny network*)", "(deny signal)", "(allow signal (target same-sandbox))",
             '(deny process-exec (literal "/usr/bin/sandbox-exec"))',
             '(allow file-write* (literal "/dev/null"))',
             f"(allow file-write* (subpath {sbpl_path(script_scratch_dir)}))",
             f"(allow file-write* (subpath {sbpl_path(host_tmp_dir)}))",
             r'(deny file-read* (regex #"/\.env([^/]*)$"))',
             '(deny mach-lookup (global-name "com.apple.SecurityServer") (global-name "com.apple.securityd.xpc") '
             '(global-name "com.apple.security.agent") (global-name "com.apple.secd"))']
    for path in CREDENTIAL_PATHS:
        rules.append(f"(deny file-read* (subpath {sbpl_path(home / path)}))")
    rules.extend((f"(deny file-read* (subpath {sbpl_path(tmp.parents[2])}))",
                  f"(allow file-read* (subpath {sbpl_path(tmp)}))"))
    return "\n".join(rules) + "\n"


def require_unsandboxed_monitor():
    if sys.platform != "darwin":
        raise JitSkillError("ephemeral execution requires a macOS monitor")
    try:
        check = ctypes.CDLL("/usr/lib/libsandbox.1.dylib").sandbox_check
        check.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int)
        check.restype = ctypes.c_int
        if check(os.getpid(), None, 0) == 0:
            return
    except (AttributeError, OSError) as exc:
        raise JitSkillError("cannot verify monitor sandbox status") from exc
    raise JitSkillError("refusing nested sandbox-exec; use an unsandboxed monitor")


def derive_taint_in(web_enabled, advisory_inputs, prior_taint=False):
    paths = [Path(text(path).replace("\\", "/")).parts for path in advisory_inputs]
    return (prior_taint is not False or web_enabled is not False
            or any(part.casefold() == "raw-kb" for path in paths for part in path))


class JitSkillRunner:
    def __init__(self, repo_root, run_id, author_brain, skill_name, *, cache_home):
        self.repo = Path(repo_root).resolve(strict=True)
        self.run_id = identifier(run_id)
        self.author = identifier(author_brain)
        self.name = identifier(skill_name, slug=True)
        if self.author == "monitor":
            raise JitSkillError("monitor is not a skill author")
        self.run_parts = (*RUNS, self.run_id)
        self.skill_parts = (self.author, "scratch", "skills", self.name)
        self.skill_path = self.repo.joinpath(*self.run_parts, *self.skill_parts)
        cache_root = Path(cache_home).absolute()
        if ".." in cache_root.parts or cache_root.is_relative_to(self.repo):
            raise JitSkillError("host cache must be outside the repository")
        self.host_tmp = cache_root / "carik-runs" / self.run_id / self.author / "tmp"

    @contextmanager
    def state(self):
        with directory(None, self.repo, *self.run_parts) as run, directory(run, "monitor") as monitor:
            flags = os.O_RDWR | os.O_APPEND | os.O_CREAT | FILE_FLAGS
            fd = os.open("jit-skills.jsonl", flags, 0o600, dir_fd=monitor)
            with os.fdopen(fd, "a+b") as ledger:
                file_stamp(os.fstat(fd))
                fcntl.flock(fd, fcntl.LOCK_EX)
                ledger.seek(0)
                rows = [json.loads(line.decode("utf-8")) for line in ledger]
                yield run, monitor, ledger, rows

    def append(self, ledger, event, **fields):
        row = {"event": event, "author": self.author, "skill": self.name, **fields}
        ledger.write(json_bytes(row) + b"\n")
        ledger.flush()
        os.fsync(ledger.fileno())
        return row

    def skill_events(self, rows, event):
        return (row for row in rows if row["event"] == event and row["author"] == self.author
                and row["skill"] == self.name)

    def snapshot(self):
        digest = hashlib.sha256()
        contains_scripts = False
        seen = {}
        with directory(None, self.repo, *self.run_parts, *self.skill_parts) as root:
            for parts in sorted(file_paths(root), key="/".join):
                rel = "/".join(parts)
                with directory(root, *parts[:-1]) as parent, stable_file(parent, parts[-1]) as (stream, info):
                    executable = bool(info.st_mode & EXEC_BITS)
                    digest.update(json_bytes([rel, info.st_size, executable]) + b"\n")
                    first = stream.read(128 * 1024)
                    contains_scripts |= (executable or "scripts" in parts[:-1]
                                         or Path(rel).suffix.casefold() in SCRIPT_SUFFIXES
                                         or first.startswith((b"#!", b"\x7fELF", b"MZ", b"\xca\xfe\xba\xbe",
                                                              b"\xcf\xfa\xed\xfe", b"\xfe\xed\xfa\xcf")))
                    digest.update(first)
                    for chunk in iter(lambda: stream.read(128 * 1024), b""):
                        digest.update(chunk)
                    seen[parts] = file_stamp(info)
            for parts in file_paths(root):
                with directory(root, *parts[:-1]) as parent:
                    if seen.pop(parts, None) != file_stamp(os.lstat(parts[-1], dir_fd=parent)):
                        raise JitSkillError("skill directory changed during hashing")
            if seen:
                raise JitSkillError("skill directory changed during hashing")
        return {"dir_sha256": digest.hexdigest(), "contains_scripts": contains_scripts}

    def verify_ephemeral(self, verifier_brain, *, read_only, verdict):
        identifier(verifier_brain)
        if verifier_brain in (self.author, "monitor") or read_only is not True or verdict != "PASS":
            raise JitSkillError("reuse needs PASS from a non-author read-only brain")
        with self.state() as (run, _, ledger, _):
            with directory(run, verifier_brain):
                pass
            return self.append(ledger, "verified", verifier_brain=verifier_brain, **self.snapshot())

    def fixture_proof(self, run, fixture):
        if not isinstance(fixture, dict):
            raise JitSkillError("candidacy requires two distinct tasks or a frozen held-out fixture")
        author = identifier(fixture.get("fixture_author"))
        parts = relative_parts(fixture.get("path"))
        expected = (*self.run_parts, author)
        if author in (self.author, "monitor") or parts[:len(expected)] != expected or len(parts) <= len(expected):
            raise JitSkillError("held-out fixture must belong to a different brain in this run")
        with directory(run, *parts[len(self.run_parts):-1]) as parent, stable_file(parent, parts[-1]) as (stream, _):
            digest = hashlib.sha256()
            for chunk in iter(lambda: stream.read(128 * 1024), b""):
                digest.update(chunk)
        if digest.hexdigest() != fixture.get("sha256"):
            raise JitSkillError("held-out fixture does not match the frozen hash")
        return {"path": "/".join(parts), "fixture_author": author, "sha256": digest.hexdigest()}

    def recorded_taint(self, monitor, rows):
        if any(row["event"] == "tainted" and row["author"] == self.author for row in rows):
            return True
        try:
            with stable_file(monitor, "leases-state.json") as (stream, _):
                lease_taint = json.load(stream).get("taint_in", {}).get(self.author, False)
        except FileNotFoundError:
            lease_taint = False
        return lease_taint is not False

    def taint(self, monitor, ledger, rows, web_enabled, advisory_inputs, prior_taint):
        observed = self.recorded_taint(monitor, rows)
        derived = derive_taint_in(web_enabled, advisory_inputs, observed or prior_taint is not False)
        if derived and not any(row["event"] == "tainted" and row["author"] == self.author for row in rows):
            self.append(ledger, "tainted")
        return derived

    def record_candidate(self, task_ids, *, matched_baselines, negative_trigger, clean_context,
                         web_enabled=None, advisory_inputs=(), prior_taint=False,
                         clean_room_verified=False, held_out_fixture=None):
        if not isinstance(task_ids, (list, tuple)) or not isinstance(advisory_inputs, (list, tuple)):
            raise JitSkillError("task IDs and advisory inputs must be lists")
        tasks = sorted({text(task) for task in task_ids})
        with self.state() as (run, monitor, ledger, rows):
            taint = self.taint(monitor, ledger, rows, web_enabled, advisory_inputs, prior_taint)
            if (not isinstance(matched_baselines, dict) or matched_baselines.get("closest_skill") != "PASS"
                    or matched_baselines.get("no_skill") != "PASS"):
                raise JitSkillError("both matched baselines must pass")
            if negative_trigger != "PASS" or clean_context is not True:
                raise JitSkillError("negative-trigger check must pass in clean context")
            fixture = self.fixture_proof(run, held_out_fixture) if len(tasks) < 2 else None
            snapshot = self.snapshot()
            if (taint or snapshot["contains_scripts"]) and clean_room_verified is not True:
                raise JitSkillError("taint or scripts require clean-room verification")
            details = {"stage": "CANDIDATE", **snapshot, "taint_in": taint, "task_ids": tasks,
                       "held_out_fixture": fixture, "clean_room_verified": clean_room_verified is True}
            candidates = [row for row in rows if row["event"] == "candidate"]
            existing = next((row for row in reversed(candidates) if row["author"] == self.author
                             and row["skill"] == self.name and all(row[k] == v for k, v in details.items())), None)
            if existing is None:
                existing = self.append(ledger, "candidate", **details)
                candidates.append(existing)
            self.write_candidate_note(monitor, candidates)
            return existing

    @staticmethod
    def write_candidate_note(monitor, candidates):
        pending = ".skill-candidates.md.pending"
        fd = os.open(pending, os.O_WRONLY | os.O_CREAT | FILE_FLAGS, 0o600, dir_fd=monitor)
        with os.fdopen(fd, "wb") as note:
            file_stamp(os.fstat(fd))
            note.truncate(0)
            note.write(b"# JIT skill candidates\n")
            for row in candidates:
                note.write(b"\n```json\n" + json_bytes(row) + b"\n```\n")
            note.flush()
            os.fsync(fd)
        os.replace(pending, "skill-candidates.md", src_dir_fd=monitor, dst_dir_fd=monitor)

    def promotion_target(self, vault):
        name = f"{identifier(vault, slug=True)}-{self.name}"
        with directory(None, self.repo, ".agents", "skills") as store:
            with stable_file(store, "manifest.json") as (stream, _):
                manifest = json.load(stream)
            if not isinstance(manifest, dict) or not isinstance(manifest.get("harness_owned"), dict):
                raise JitSkillError("invalid skill manifest ownership data")
            if any(name in manifest.get(key, ()) for key in ("harness_owned", "upstream_locked", "global_only", "retired")):
                raise JitSkillError("promotion collides with an upstream-locked skill name")
            try:
                os.lstat(name, dir_fd=store)
            except FileNotFoundError:
                return name
            raise JitSkillError("promotion would overwrite an existing skill")

    def candidate_digest(self, monitor, rows):
        digest = self.snapshot()["dir_sha256"]
        tainted = self.recorded_taint(monitor, rows)
        if not any(row["dir_sha256"] == digest and (not tainted or row["clean_room_verified"])
                   for row in self.skill_events(rows, "candidate")):
            raise JitSkillError("directory bytes do not match a validated candidate")
        return digest

    def render_promotion(self, vault, capability, golden_cases):
        capability = text(capability)
        if not isinstance(golden_cases, (list, tuple)) or not golden_cases:
            raise JitSkillError("at least one golden case is required")
        golden = [text(case) for case in golden_cases]
        with self.state() as (_, monitor, ledger, rows):
            name = self.promotion_target(vault)
            digest = self.candidate_digest(monitor, rows)
            existing = next((row for row in self.skill_events(rows, "approval_rendered")
                             if row["target"] == name and row["dir_sha256"] == digest), None)
            if existing is None:
                self.append(ledger, "approval_rendered", target=name, dir_sha256=digest,
                            capability=capability, golden_cases=golden)
            elif (existing["capability"], existing["golden_cases"]) != (capability, golden):
                raise JitSkillError("approval content already rendered for these candidate bytes")
            return "\n".join([f"PROMOTION {name}", f"Directory SHA-256: {digest}", f"Capability: {capability}",
                              "Golden cases:", *(f"- {case}" for case in golden), f"Approve with: approve {digest}"])

    def approve_promotion(self, vault, owner_command):
        with self.state() as (_, monitor, _, rows):
            name = self.promotion_target(vault)
            digest = self.candidate_digest(monitor, rows)
            command = f"approve {digest}"
            if owner_command != command:
                raise JitSkillError("promotion requires the exact owner approve command for these bytes")
            approval = next((row for row in self.skill_events(rows, "approval_rendered")
                             if row["target"] == name and row["dir_sha256"] == digest), None)
            if approval is None:
                raise JitSkillError("render the approval before accepting the owner command")
            writes = [f".agents/skills/{name}/", ".agents/skills/manifest.json"]
            return {"kind": "promotion-brief", "stage": "PROMOTED", "run_id": self.run_id, "skill": name,
                    "source_dir": self.skill_path.relative_to(self.repo).as_posix(), "dir_sha256": digest,
                    "objective": f"Promote the approved candidate {name}", "risk_class": "R2", "max_risk_class": "R2",
                    "write_set": writes, "write_envelope": [], "max_expansions": 0, "effects": ["durable"],
                    "protected_grant": {"required": True, "paths": writes},
                    "evaluator": {"kind": "script", "check": "python3 -B scripts/sync-skills.py --check"},
                    "done_when": "Install only the approved bytes and pass the skill synchronization check",
                    "capability": approval["capability"], "golden_cases": approval["golden_cases"]}


def run_ephemeral_script(skill, script, args=(), *, timeout=30):
    """Launch one named executable, never an engine or auto-discovered skill."""
    parts = relative_parts(script)
    if not isinstance(args, (tuple, list)) or any(not isinstance(arg, str) or "\x00" in arg for arg in args):
        raise JitSkillError("script arguments must be strings without NUL bytes")
    require_unsandboxed_monitor()
    path = skill.skill_path.joinpath(*parts)
    with skill.state() as (run, _, ledger, rows):
        snapshot = skill.snapshot()
        if any(skill.skill_events(rows, "used")) and not any(
                event["dir_sha256"] == snapshot["dir_sha256"] for event in skill.skill_events(rows, "verified")):
            raise JitSkillError("same-run reuse requires non-author read-only verification of the current bytes")
        with directory(run, *skill.skill_parts, *parts[:-1]) as parent:
            with stable_file(parent, parts[-1]) as (_, info):
                if not info.st_mode & EXEC_BITS:
                    raise JitSkillError("ephemeral script must be executable")
        with directory(None, *skill.host_tmp.parts):
            pass
        profile = build_ephemeral_sbpl_profile(path.parent, skill.host_tmp)
        skill.append(ledger, "used", script=script, **snapshot)
    env = {"PATH": "/usr/bin:/bin", "HOME": str(skill.host_tmp), "TMPDIR": str(skill.host_tmp), "LANG": "C"}
    return subprocess.run(["/usr/bin/sandbox-exec", "-p", profile, str(path), *args],
                          cwd=path.parent, env=env, capture_output=True, timeout=timeout, check=False)
