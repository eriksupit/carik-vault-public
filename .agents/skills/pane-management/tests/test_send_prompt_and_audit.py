from __future__ import annotations

import json
import os
import pathlib
import subprocess
import tempfile
import unittest

SKILL_DIR = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS_DIR = SKILL_DIR / "scripts"
SEND_PROMPT_SH = SCRIPTS_DIR / "send-prompt.sh"
SPAWN_TEAM_SH = SCRIPTS_DIR / "spawn-team.sh"
AUDIT_WRITES_SH = SCRIPTS_DIR / "audit-writes.sh"


def _write_exec(path: pathlib.Path, body: str) -> None:
    path.write_text("#!/bin/bash\n" + body, encoding="utf-8")
    path.chmod(0o700)


def _extract_launch_await() -> str:
    text = SPAWN_TEAM_SH.read_text(encoding="utf-8")
    start = text.index("launch_await() {")
    end = text.index("\n}\n", start) + 3
    return text[start:end]


class TestSendPromptAndAudit(unittest.TestCase):
    def test_send_prompt_blocked_agent_exits_2_with_zero_enter_keystrokes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            bin_dir = root / "bin"
            bin_dir.mkdir()
            log_file = root / "herdr.log"
            _write_exec(
                bin_dir / "herdr",
                f"""printf '%s\\n' "$*" >> {str(log_file)!r}
case "$1 $2" in
  'agent get') echo '{{"result":{{"agent":{{"name":"brain-x","agent_status":"blocked"}}}}}}' ; exit 0 ;;
  'agent explain') echo 'manifest: agy' ; exit 0 ;;
  'agent wait') exit 1 ;;
  'agent prompt') exit 0 ;;
  'agent send-keys') exit 0 ;;
esac
exit 0
""",
            )
            env = dict(os.environ, PATH=f"{bin_dir}:{os.environ['PATH']}")
            res = subprocess.run(
                ["/bin/bash", str(SEND_PROMPT_SH), "brain-x", "hello"],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
            calls = log_file.read_text(encoding="utf-8").splitlines()
            self.assertFalse(any("send-keys" in c for c in calls), f"unexpected Enter keystrokes: {calls}")

    def test_send_prompt_transitions_to_blocked_after_prompt_sends_zero_enter(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            bin_dir = root / "bin"
            bin_dir.mkdir()
            log_file = root / "herdr.log"
            state_file = root / "state.txt"
            state_file.write_text("idle", encoding="utf-8")
            _write_exec(
                bin_dir / "herdr",
                f"""printf '%s\\n' "$*" >> {str(log_file)!r}
case "$1 $2" in
  'agent get')
    st=$(cat {str(state_file)!r})
    printf '{{"result":{{"agent":{{"name":"brain-x","status":"%s"}}}}}}\\n' "$st"
    exit 0 ;;
  'agent explain') echo 'manifest: agy' ; exit 0 ;;
  'agent prompt') printf 'blocked' > {str(state_file)!r} ; exit 0 ;;
  'agent wait') exit 1 ;;
  'agent send-keys') exit 0 ;;
esac
exit 0
""",
            )
            env = dict(os.environ, PATH=f"{bin_dir}:{os.environ['PATH']}")
            res = subprocess.run(
                ["/bin/bash", str(SEND_PROMPT_SH), "brain-x", "hello"],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
            calls = log_file.read_text(encoding="utf-8").splitlines()
            self.assertFalse(any("send-keys" in c for c in calls), f"unexpected Enter keystrokes: {calls}")

    def test_send_prompt_resends_enter_only_when_idle_and_succeeds_on_working(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            bin_dir = root / "bin"
            bin_dir.mkdir()
            log_file = root / "herdr.log"
            enters_file = root / "enters.txt"
            enters_file.write_text("0", encoding="utf-8")
            _write_exec(
                bin_dir / "herdr",
                f"""printf '%s\\n' "$*" >> {str(log_file)!r}
case "$1 $2" in
  'agent get')
    n=$(cat {str(enters_file)!r})
    if [ "$n" -ge 1 ]; then
      echo '{{"result":{{"agent":{{"name":"brain-x","status":"working"}}}}}}'
    else
      echo '{{"result":{{"agent":{{"name":"brain-x","status":"idle"}}}}}}'
    fi
    exit 0 ;;
  'agent explain') echo 'manifest: agy' ; exit 0 ;;
  'agent prompt') exit 0 ;;
  'agent wait')
    n=$(cat {str(enters_file)!r})
    [ "$n" -ge 1 ] && exit 0 || exit 1 ;;
  'agent send-keys')
    n=$(cat {str(enters_file)!r})
    echo $((n + 1)) > {str(enters_file)!r}
    exit 0 ;;
esac
exit 0
""",
            )
            env = dict(os.environ, PATH=f"{bin_dir}:{os.environ['PATH']}")
            res = subprocess.run(
                ["/bin/bash", str(SEND_PROMPT_SH), "brain-x", "hello"],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            calls = log_file.read_text(encoding="utf-8").splitlines()
            enter_calls = [c for c in calls if "send-keys" in c and "Enter" in c]
            self.assertEqual(len(enter_calls), 1, f"expected 1 Enter resend: {calls}")

    def _run_launch_await(self, screen_text: str, *, posts_dir: pathlib.Path | None = None, loops: int = 1) -> str:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp).resolve()
            bin_dir = root / "bin"
            bin_dir.mkdir()
            screen_file = root / "screen.txt"
            screen_file.write_text(screen_text, encoding="utf-8")
            _write_exec(
                bin_dir / "herdr",
                f"""case "$1 $2" in
  'pane get') echo '{{"result":{{"pane":{{"agent":"agy","agent_status":"idle"}}}}}}' ;;
  'pane read') cat {str(screen_file)!r} ;;
esac
""",
            )
            fn_src = _extract_launch_await()
            harness = root / "harness.sh"
            posts_arg = str(posts_dir) if posts_dir is not None else ""
            harness.write_text(
                f"#!/bin/bash\n{fn_src}\nlaunch_await p2 agy {posts_arg!r}\n",
                encoding="utf-8",
            )
            env = dict(os.environ, PATH=f"{bin_dir}:{os.environ['PATH']}", PM_LAUNCH_AWAIT_LOOPS=str(loops))
            res = subprocess.run(
                ["/bin/bash", str(harness)],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            return res.stdout.strip()

    def test_launch_await_idle_agy_with_echoed_prompt_only_is_not_ready(self) -> None:
        echoed = (
            "The Session Brief below is your system instruction for this entire session. "
            "Do not run any tools right now; reply with the single word READY and wait for the next instruction.\n"
            "Include status (`READY`, `DONE`, `BLOCKED`, or `NEEDS_CONTEXT`).\n"
            "Error: RESOURCE_EXHAUSTED quota exceeded\n"
        )
        out = self._run_launch_await(echoed, loops=1)
        self.assertTrue(out.startswith("not_ready:"), f"expected not_ready:*, got {out!r}")

    def test_launch_await_signed_out_agy_reports_not_signed_in(self) -> None:
        out = self._run_launch_await("You are not signed in. Please run agy login.\n", loops=1)
        self.assertEqual(out, "not_ready:agy_not_signed_in")

    def test_launch_await_idle_agy_accepts_standalone_ready_line_or_ready_post(self) -> None:
        out_line = self._run_launch_await(
            "Do not run any tools right now; reply with the single word READY and wait.\n\nREADY\n",
            loops=1,
        )
        self.assertEqual(out_line, "ok")

        with tempfile.TemporaryDirectory() as tmp:
            posts_dir = pathlib.Path(tmp) / "posts"
            posts_dir.mkdir()
            (posts_dir / "0001-ready.json").write_text(
                json.dumps({"status": "READY", "position_change": True, "body": "ready"}),
                encoding="utf-8",
            )
            out_post = self._run_launch_await(
                "Do not run any tools right now; reply with the single word READY and wait.\n",
                posts_dir=posts_dir,
                loops=1,
            )
            self.assertEqual(out_post, "ok")

    def test_audit_writes_attributes_run_dirs_and_flags_unleased_or_cross_brain_writes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = pathlib.Path(tmp).resolve()
            subprocess.run(["/usr/bin/git", "init", "-q"], cwd=repo, check=True)
            subprocess.run(["/usr/bin/git", "config", "user.email", "test@example.com"], cwd=repo, check=True)
            subprocess.run(["/usr/bin/git", "config", "user.name", "Test"], cwd=repo, check=True)
            (repo / "README.md").write_text("base\n", encoding="utf-8")
            subprocess.run(["/usr/bin/git", "add", "README.md"], cwd=repo, check=True)
            subprocess.run(["/usr/bin/git", "commit", "-q", "-m", "init"], cwd=repo, check=True)
            base_head = subprocess.check_output(["/usr/bin/git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()

            state_dir = repo / ".agents/sessions/runs/r1/state"
            state_dir.mkdir(parents=True)
            (state_dir / "run.env").write_text(f"CWD={repo}\nBASE_HEAD={base_head}\n", encoding="utf-8")
            (state_dir / "baseline.tsv").write_text("", encoding="utf-8")
            roster = state_dir / "roster.json"
            roster.write_text(
                json.dumps(
                    {
                        "prefix": "r1",
                        "state_dir": ".agents/sessions/runs/r1/state",
                        "monitor": {"write": [".agents/sessions/runs/r1/state/"]},
                        "brains": [
                            {"id": "worker", "engine": "omp", "skills": ["brave"], "objective": "work", "write": ["work/a/"]},
                            {"id": "reviewer", "engine": "omp", "skills": ["brave"], "objective": "review", "write": []},
                        ],
                    }
                ),
                encoding="utf-8",
            )

            # Owned writes: worker run dir, monitor ledger dir, worker leased dir
            worker_post = repo / ".agents/sessions/runs/r1/r1-worker/posts/0001.json"
            worker_post.parent.mkdir(parents=True)
            worker_post.write_text('{"status":"READY"}\n', encoding="utf-8")
            mon_ledger = repo / ".agents/sessions/runs/r1/monitor/ledger.jsonl"
            mon_ledger.parent.mkdir(parents=True)
            mon_ledger.write_text("{}\n", encoding="utf-8")
            leased_file = repo / "work/a/out.txt"
            leased_file.parent.mkdir(parents=True)
            leased_file.write_text("ok\n", encoding="utf-8")

            env = dict(os.environ)
            probe = subprocess.run(
                ["sandbox-exec", "-p", "(version 1)(allow default)", "/usr/bin/true"],
                capture_output=True,
                check=False,
            )
            if probe.returncode != 0:
                stub_dir = pathlib.Path(tempfile.mkdtemp(prefix="pm-sb-stub-"))
                self.addCleanup(lambda: subprocess.run(["/bin/rm", "-rf", str(stub_dir)], check=False))
                _write_exec(stub_dir / "sandbox-exec", 'shift 2\nexec "$@"\n')
                env["PATH"] = f"{stub_dir}:{env['PATH']}"

            ok = subprocess.run(
                ["/bin/bash", str(AUDIT_WRITES_SH), str(roster)],
                cwd=repo,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
            self.assertIn("OK .agents/sessions/runs/r1/r1-worker/posts/0001.json -> worker", ok.stdout)
            self.assertIn("OK .agents/sessions/runs/r1/monitor/ledger.jsonl -> monitor", ok.stdout)
            self.assertIn("OK work/a/out.txt -> worker", ok.stdout)

            # Even an otherwise leased fit record must not be staged or committed.
            config = json.loads(roster.read_text())
            config['brains'][0]['write'].append('.agents/harness/')
            roster.write_text(json.dumps(config))
            record = repo / '.agents/harness/x.md'
            record.parent.mkdir(parents=True)
            record.write_text('fixture')
            for args, marker in [(['add', '-f', '.agents/harness/x.md'], 'staged private path'),
                                 (['commit', '-qm', 'fixture'], 'commit')]:
                with self.subTest(action=args[0]):
                    subprocess.run(['/usr/bin/git', *args], cwd=repo, check=True)
                    audit = subprocess.run(['/bin/bash', str(AUDIT_WRITES_SH), str(roster)],
                                           cwd=repo, env=env, capture_output=True, text=True)
                    self.assertEqual(audit.returncode, 5, audit.stdout + audit.stderr)
                    self.assertIn('VIOLATION ' + marker, audit.stdout)
                    self.assertIn('private path .agents/harness/x.md', audit.stdout)
            new_head = subprocess.check_output(['/usr/bin/git', 'rev-parse', 'HEAD'], cwd=repo, text=True).strip()
            (state_dir / 'run.env').write_text(f'CWD={repo}\nBASE_HEAD={new_head}\n')

            # Unleased / cross-brain write (unknown brain run dir + unleased work/b) -> VIOLATION exit 5
            stray_run = repo / ".agents/sessions/runs/r1/r1-intruder/posts/0001.json"
            stray_run.parent.mkdir(parents=True)
            stray_run.write_text('{"status":"DONE"}\n', encoding="utf-8")
            unleased = repo / "work/b/leak.txt"
            unleased.parent.mkdir(parents=True)
            unleased.write_text("leak\n", encoding="utf-8")

            bad = subprocess.run(
                ["/bin/bash", str(AUDIT_WRITES_SH), str(roster)],
                cwd=repo,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(bad.returncode, 5, bad.stdout + bad.stderr)
            self.assertIn("VIOLATION .agents/sessions/runs/r1/r1-intruder/posts/0001.json", bad.stdout)
            self.assertIn("VIOLATION work/b/leak.txt", bad.stdout)

    def test_audit_writes_non_git_baseline_ds_store_parity_and_violations(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vault = pathlib.Path(tmp).resolve()
            (vault / ".gitignore").write_text(
                ".DS_Store\n/.agents/index/\nbackup-*.zip\n**/generated-media/**\n!**/generated-media/**/\n!**/generated-media/**/*.md\n",
                encoding="utf-8",
            )
            (vault / "work/drafts").mkdir(parents=True)
            (vault / "work/drafts/grant-proposal.md").write_text("original proposal\n", encoding="utf-8")
            (vault / "work/canon").mkdir(parents=True)
            (vault / "work/canon/approved.md").write_text("canon\n", encoding="utf-8")

            state_dir = vault / ".agents/sessions/runs/ng1/state"
            state_dir.mkdir(parents=True)
            (state_dir / "run.env").write_text(f"CWD={vault}\nBASE_HEAD=\n", encoding="utf-8")
            roster = state_dir / "roster.json"
            roster.write_text(
                json.dumps(
                    {
                        "prefix": "ng1",
                        "state_dir": ".agents/sessions/runs/ng1/state",
                        "monitor": {"write": [".agents/sessions/runs/ng1/state/"]},
                        "brains": [
                            {
                                "id": "writer",
                                "engine": "omp",
                                "skills": ["brave"],
                                "objective": "Write dossier",
                                "write": ["work/concept/grant-review-dossier.md"],
                                "cache_write": [".tool-cache/"],
                                "effects": ["durable"],
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )

            # Snapshot non-Git baseline (same command spawn-team.sh runs in non-Git mode)
            snap = subprocess.run(
                [
                    "python3",
                    "-B",
                    str(SCRIPTS_DIR / "brief-schema.py"),
                    "--snapshot-non-git",
                    str(roster),
                    "--cwd",
                    str(vault),
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            (state_dir / "baseline.tsv").write_text(snap.stdout, encoding="utf-8")
            self.assertIn("work/drafts/grant-proposal.md\t", snap.stdout)
            self.assertIn("work/canon/approved.md\t", snap.stdout)

            # Clean owned write + ignored Finder/cache/run-state/gitignore artifacts
            dossier = vault / "work/concept/grant-review-dossier.md"
            dossier.parent.mkdir(parents=True)
            dossier.write_text("# Dossier\n", encoding="utf-8")
            (vault / ".DS_Store").write_bytes(b"\x00\x00\x00\x01Bud1")
            (vault / "work/.DS_Store").write_bytes(b"\x00\x00\x00\x01Bud1")
            (vault / "__pycache__").mkdir()
            (vault / "__pycache__/mod.pyc").write_bytes(b"pyc")
            (vault / ".agents/index").mkdir(parents=True)
            (vault / ".agents/index/vault-fts5.sqlite").write_bytes(b"db")
            (vault / ".agents/sessions/runs/ng1/monitor").mkdir(parents=True)
            (vault / ".agents/sessions/runs/ng1/monitor/ledger.jsonl").write_text("{}\n", encoding="utf-8")
            (vault / ".tool-cache").mkdir()
            (vault / ".tool-cache/tmp.json").write_text("{}\n", encoding="utf-8")
            (vault / "backup-2026.zip").write_bytes(b"PK")
            (vault / "work/generated-media").mkdir(parents=True)
            (vault / "work/generated-media/img.png").write_bytes(b"png")

            ok = subprocess.run(
                ["/bin/bash", str(AUDIT_WRITES_SH), str(roster)],
                cwd=vault,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
            self.assertIn("OK work/concept/grant-review-dossier.md -> writer", ok.stdout)
            self.assertIn("AUDIT checked=1 violations=0", ok.stdout)

            # Unowned write + modification of baseline file -> exit 5
            (vault / "work/canon/unauthorized.md").write_text("oops\n", encoding="utf-8")
            (vault / "work/drafts/grant-proposal.md").write_text("mutated\n", encoding="utf-8")
            bad = subprocess.run(
                ["/bin/bash", str(AUDIT_WRITES_SH), str(roster)],
                cwd=vault,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(bad.returncode, 5, bad.stdout + bad.stderr)
            self.assertIn("VIOLATION work/canon/unauthorized.md", bad.stdout)
            self.assertIn("VIOLATION work/drafts/grant-proposal.md", bad.stdout)

            # Teardown without flag must refuse without dangling INC-0028 reference
            td = subprocess.run(
                ["/bin/bash", str(SCRIPTS_DIR / "teardown-team.sh"), str(roster)],
                cwd=vault,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(td.returncode, 1)
            self.assertNotIn("INC-0028", td.stderr)
            self.assertIn("--owner-approved-teardown", td.stderr)

    def test_audit_writes_non_git_ignores_ds_store_without_gitignore(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vault = pathlib.Path(tmp).resolve()
            self.assertFalse((vault / ".gitignore").exists())
            (vault / "work/concept").mkdir(parents=True)
            (vault / "work/drafts").mkdir(parents=True)
            (vault / "work/drafts/proposal.md").write_text("base\n", encoding="utf-8")

            state_dir = vault / ".agents/sessions/runs/ng2/state"
            state_dir.mkdir(parents=True)
            (state_dir / "run.env").write_text(f"CWD={vault}\nBASE_HEAD=\n", encoding="utf-8")
            roster = state_dir / "roster.json"
            roster.write_text(
                json.dumps(
                    {
                        "prefix": "ng2",
                        "state_dir": ".agents/sessions/runs/ng2/state",
                        "monitor": {"write": [".agents/sessions/runs/ng2/state/"]},
                        "brains": [
                            {
                                "id": "writer",
                                "engine": "omp",
                                "skills": ["brave"],
                                "objective": "Write dossier",
                                "write": ["work/concept/out.md"],
                                "effects": ["durable"],
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )

            snap = subprocess.run(
                [
                    "python3",
                    "-B",
                    str(SCRIPTS_DIR / "brief-schema.py"),
                    "--snapshot-non-git",
                    str(roster),
                    "--cwd",
                    str(vault),
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            (state_dir / "baseline.tsv").write_text(snap.stdout, encoding="utf-8")

            # Write owned deliverable + root and nested .DS_Store with NO .gitignore present
            (vault / "work/concept/out.md").write_text("# Out\n", encoding="utf-8")
            (vault / ".DS_Store").write_bytes(b"\x00\x00\x00\x01Bud1")
            (vault / "work/drafts/.DS_Store").write_bytes(b"\x00\x00\x00\x01Bud1")

            ok = subprocess.run(
                ["/bin/bash", str(AUDIT_WRITES_SH), str(roster)],
                cwd=vault,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
            self.assertIn("OK work/concept/out.md -> writer", ok.stdout)
            self.assertIn("AUDIT checked=1 violations=0", ok.stdout)


if __name__ == "__main__":
    unittest.main()
