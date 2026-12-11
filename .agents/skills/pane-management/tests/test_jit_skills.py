import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/jit-skill-runner.py"


class JitSkillTest(unittest.TestCase):
    def setUp(self):
        self.assertTrue(SCRIPT.is_file(), "JIT skill runner is not implemented")
        spec = importlib.util.spec_from_file_location("jit_skill_runner", SCRIPT)
        self.api = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.api)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.repo = self.root / "repo"
        self.run = self.repo / ".agents/sessions/runs/run-1"
        self.monitor = self.run / "monitor"
        self.monitor.mkdir(parents=True)
        (self.run / "reviewer").mkdir()
        self.skill = self.run / "author/scratch/skills/summarize"
        self.skill.mkdir(parents=True)
        self.skill_file = self.skill / "SKILL.md"
        self.skill_file.write_text("Summarize plain text\n")
        self.cache = self.root / "Caches"
        self.tmp = self.cache / "carik-runs/run-1/author/tmp"
        self.tmp.mkdir(parents=True)
        self.store = self.repo / ".agents/skills"
        self.store.mkdir()
        self.manifest = self.store / "manifest.json"
        self.manifest.write_text('{"harness_owned": {}, "global_only": [], "retired": []}')
        self.jit = self.new_runner()

    def new_runner(self, name="summarize"):
        return self.api.JitSkillRunner(self.repo, "run-1", "author", name, cache_home=self.cache)

    def candidate(self, **changes):
        values = {"task_ids": ["one", "two"], "matched_baselines": {"closest_skill": "PASS", "no_skill": "PASS"},
                  "negative_trigger": "PASS", "clean_context": True, "web_enabled": False, **changes}
        return self.jit.record_candidate(**values)

    def shell_script(self):
        scripts = self.skill / "scripts"
        scripts.mkdir(exist_ok=True)
        script = scripts / "hello.sh"
        script.write_text("#!/bin/sh\nprintf hello\n")
        script.chmod(0o700)
        return script

    def test_ephemeral_profile_only_allows_scratch_tmp_and_dev_null_writes(self):
        scratch = self.shell_script().parent
        home = self.root / "home"
        home.mkdir()
        profile = self.api.build_ephemeral_sbpl_profile(scratch, self.tmp, home=home).splitlines()
        self.assertIn('(deny network*)', profile)
        self.assertLess(profile.index('(allow default)'), profile.index('(deny file-write* (subpath "/"))'))
        self.assertLess(profile.index('(deny signal)'), profile.index('(allow signal (target same-sandbox))'))
        self.assertIn(f'(deny file-read* (subpath "{home}/.ssh"))', profile)
        self.assertIn('(deny process-exec (literal "/usr/bin/sandbox-exec"))', profile)
        cache_deny = f'(deny file-read* (subpath "{self.cache}/carik-runs"))'
        tmp_read = f'(allow file-read* (subpath "{self.tmp}"))'
        self.assertLess(profile.index(cache_deny), profile.index(tmp_read))
        allows = [line for line in profile if line.startswith('(allow file-write*')]
        self.assertEqual(set(allows), {f'(allow file-write* (subpath "{scratch}"))',
                                       f'(allow file-write* (subpath "{self.tmp}"))',
                                       '(allow file-write* (literal "/dev/null"))'})
        self.assertTrue(all(profile.index(line) > profile.index('(deny file-write* (subpath "/"))')
                            for line in allows))

    def test_ephemeral_reuse_requires_non_author_read_only_verification_of_current_bytes(self):
        script = self.shell_script()
        popen = subprocess.Popen
        with patch.object(self.api, "require_unsandboxed_monitor"), patch.object(
                self.api.subprocess, "Popen", side_effect=lambda command, **kwargs: popen(command[3:], **kwargs)) as run:
            result = self.api.run_ephemeral_script(self.jit, "scripts/hello.sh", ["$(not shell syntax)"])
            self.assertEqual((result.returncode, result.stdout), (0, b"hello"))
            command = run.call_args.args[0]
            self.assertEqual(command[:2], ["/usr/bin/sandbox-exec", "-p"])
            self.assertEqual(command[3:], [str(script), "$(not shell syntax)"])
            self.assertEqual(run.call_args.kwargs["cwd"], script.parent)
            self.assertTrue(run.call_args.kwargs["start_new_session"])
            self.assertEqual(run.call_args.kwargs["stdout"], subprocess.PIPE)
            self.assertEqual(run.call_args.kwargs["stderr"], subprocess.PIPE)
            self.assertEqual(run.call_args.kwargs["env"]["TMPDIR"], str(self.tmp))
            self.assertNotIn("SSH_AUTH_SOCK", run.call_args.kwargs["env"])
            self.jit = self.new_runner()
            with self.assertRaisesRegex(self.api.JitSkillError, "read-only verification"):
                self.api.run_ephemeral_script(self.jit, "scripts/hello.sh")
            for verifier, read_only in (("author", True), ("monitor", True), ("reviewer", False)):
                with self.assertRaises(self.api.JitSkillError):
                    self.jit.verify_ephemeral(verifier, read_only=read_only, verdict="PASS")
            self.jit.verify_ephemeral("reviewer", read_only=True, verdict="PASS")
            self.api.run_ephemeral_script(self.jit, "scripts/hello.sh")
            with script.open("a") as handle:
                handle.write("\n# changed\n")
            with self.assertRaisesRegex(self.api.JitSkillError, "read-only verification"):
                self.api.run_ephemeral_script(self.jit, "scripts/hello.sh")
            self.assertEqual(run.call_count, 2)

    def test_nested_monitor_refusal_does_not_launch_child(self):
        self.shell_script()
        with patch.object(self.api, "require_unsandboxed_monitor", side_effect=self.api.JitSkillError("nested")), \
                patch.object(self.api.subprocess, "Popen") as launch:
            with self.assertRaisesRegex(self.api.JitSkillError, "nested"):
                self.api.run_ephemeral_script(self.jit, "scripts/hello.sh")
            launch.assert_not_called()

    def test_ephemeral_output_flood_kills_group_and_caps_each_stream(self):
        script = self.shell_script()
        script.write_text(f"#!{sys.executable}\nimport os, sys\n"
                          "while True: os.write(int(sys.argv[1]), b'x' * 16384)\n")
        popen, killpg = subprocess.Popen, os.killpg
        children = []
        def launch(command, **kwargs):
            proc = popen(command[3:], **kwargs)
            children.append(proc)
            return proc
        with patch.object(self.api, "require_unsandboxed_monitor"), \
                patch.object(self.api.subprocess, "Popen", side_effect=launch), \
                patch.object(self.api.os, "killpg", wraps=killpg) as kill:
            for fd, stream in ((1, "stdout"), (2, "stderr")):
                with self.subTest(stream=stream), self.assertRaisesRegex(self.api.JitSkillError, stream + " exceeded"):
                    self.api.run_ephemeral_script(self.jit, "scripts/hello.sh", [str(fd)], max_output_bytes=1024)
                kill.assert_called_with(children[-1].pid, signal.SIGKILL)
                self.assertEqual(children[-1].returncode, -signal.SIGKILL)
                self.jit.verify_ephemeral("reviewer", read_only=True, verdict="PASS")

    def test_ephemeral_timeout_kills_process_group_after_leader_exits(self):
        script = self.shell_script()
        group = self.root / "descendant-group"
        child = f"import os,time; open({str(group)!r}, 'w').write(str(os.getpgrp())); time.sleep(60)"
        script.write_text(f"#!{sys.executable}\nimport subprocess,sys\n"
                          f"subprocess.Popen([sys.executable, '-B', '-c', {child!r}])\n")
        popen, killpg = subprocess.Popen, os.killpg
        with patch.object(self.api, "require_unsandboxed_monitor"), patch.object(
                self.api.subprocess, "Popen", side_effect=lambda command, **kwargs: popen(command[3:], **kwargs)), \
                patch.object(self.api.os, "killpg", wraps=killpg) as kill:
            with self.assertRaises(subprocess.TimeoutExpired):
                self.api.run_ephemeral_script(self.jit, "scripts/hello.sh", timeout=2)
            kill.assert_called_once_with(int(group.read_text()), signal.SIGKILL)

    def test_rejects_traversal_symlinks_and_hardlinks(self):
        for value in ("../summarize", "../other", "bad/skill", ".."):
            with self.subTest(value=value), self.assertRaises(self.api.JitSkillError):
                self.new_runner(value)
        with self.assertRaises(self.api.JitSkillError):
            self.api.run_ephemeral_script(self.jit, "../other.sh")
        linked = self.skill / "linked.md"
        linked.symlink_to(self.skill_file)
        with self.assertRaises(self.api.JitSkillError):
            self.jit.snapshot()
        linked.unlink()
        os.link(self.skill_file, linked)
        with self.assertRaises(self.api.JitSkillError):
            self.jit.snapshot()
        linked.unlink()
        alias = self.skill.with_name("alias")
        alias.symlink_to(self.skill, target_is_directory=True)
        with self.assertRaises(self.api.JitSkillError):
            self.new_runner("alias").snapshot()

    def test_candidate_requires_two_distinct_tasks_and_every_clean_baseline_gate(self):
        failures = ({"task_ids": ["one", "one"]}, {"matched_baselines": {"closest_skill": "PASS"}},
                    {"matched_baselines": {"closest_skill": "FAIL", "no_skill": "PASS"}},
                    {"matched_baselines": {"closest_skill": "PASS", "no_skill": "FAIL"}},
                    {"negative_trigger": "FAIL"}, {"clean_context": False})
        note = self.monitor / "skill-candidates.md"
        for changes in failures:
            with self.subTest(changes=changes), self.assertRaises(self.api.JitSkillError):
                self.candidate(**changes)
            self.assertFalse(note.exists())
        result = self.candidate()
        self.assertEqual(result["stage"], "CANDIDATE")
        self.assertIn(result["dir_sha256"], note.read_text())
        self.assertIn("summarize", note.read_text())

    def test_frozen_non_author_fixture_alternatively_qualifies_for_candidacy(self):
        proof = self.run / "reviewer/fixture.txt"
        proof.write_bytes(b"frozen case")
        fixture = {"path": proof.relative_to(self.repo).as_posix(), "fixture_author": "reviewer",
                   "sha256": hashlib.sha256(proof.read_bytes()).hexdigest()}
        for invalid in ({**fixture, "fixture_author": "author"}, {**fixture, "sha256": "0" * 64}):
            with self.assertRaises(self.api.JitSkillError):
                self.candidate(task_ids=[], held_out_fixture=invalid)
        self.assertEqual(self.candidate(task_ids=[], held_out_fixture=fixture)["stage"], "CANDIDATE")

    def test_taint_defaults_true_and_cannot_be_cleared_across_runner_instances(self):
        with self.assertRaisesRegex(self.api.JitSkillError, "clean-room"):
            self.candidate(web_enabled=None)
        self.jit = self.new_runner()
        with self.assertRaisesRegex(self.api.JitSkillError, "clean-room"):
            self.candidate()
        self.assertTrue(self.candidate(clean_room_verified=True)["taint_in"])

    def test_raw_kb_taint_and_monitor_lease_taint_are_enforced(self):
        with self.assertRaisesRegex(self.api.JitSkillError, "clean-room"):
            self.candidate(advisory_inputs=["work/../raw-kb/sources.md"])
        self.assertTrue(self.candidate(advisory_inputs=["raw-kb/sources.md"], clean_room_verified=True)["taint_in"])
        (self.monitor / "leases-state.json").write_text(json.dumps({"taint_in": {"author": True}}))
        other = self.skill.with_name("other")
        other.mkdir()
        (other / "SKILL.md").write_text("Text only")
        self.jit = self.new_runner("other")
        self.assertTrue(self.candidate(clean_room_verified=True)["taint_in"])

    def test_script_requires_clean_room_even_when_web_and_raw_kb_are_absent(self):
        self.shell_script()
        with self.assertRaisesRegex(self.api.JitSkillError, "clean-room"):
            self.candidate()
        accepted = self.candidate(clean_room_verified=True)
        self.assertFalse(accepted["taint_in"])
        self.assertTrue(accepted["contains_scripts"])

    def render(self, **changes):
        return self.jit.render_promotion(**{"vault": "demo", "capability": "Summarize notes",
                                            "golden_cases": ["Given notes, keep all facts"], **changes})

    def test_promotion_rejects_unsafe_text_and_any_unapproved_directory_change(self):
        with self.assertRaises(self.api.JitSkillError):
            self.render()
        candidate = self.candidate()
        for char in ("\x00", "\n", "\x85", "\u200b", "\u202e", "\ud800"):
            with self.subTest(char=repr(char)), self.assertRaises(self.api.JitSkillError):
                self.render(capability="unsafe " + char)
        digest = candidate["dir_sha256"]
        block = self.render()
        self.assertIn(f"approve {digest}", block)
        self.assertIn("Given notes, keep all facts", block)
        self.skill_file.write_text("Modified skill\n")
        with self.assertRaises(self.api.JitSkillError):
            self.jit.approve_promotion("demo", f"approve {digest}")

    def test_promotion_rejects_upstream_locked_name_and_rechecks_at_approval(self):
        candidate = self.candidate()
        self.manifest.write_text('{"harness_owned": {"demo-summarize": {}}}')
        with self.assertRaisesRegex(self.api.JitSkillError, "upstream-locked"):
            self.render()
        self.manifest.write_text('{"harness_owned": {}}')
        self.render()
        self.manifest.write_text('{"harness_owned": {"demo-summarize": {}}}')
        with self.assertRaisesRegex(self.api.JitSkillError, "upstream-locked"):
            self.jit.approve_promotion("demo", f"approve {candidate['dir_sha256']}")

    def test_promotion_requires_exact_approval_and_emits_only_r2_brief(self):
        candidate = self.candidate()
        approval = f"approve {candidate['dir_sha256']}"
        with self.assertRaises(self.api.JitSkillError):
            self.jit.approve_promotion("demo", approval)
        with self.assertRaises(self.api.JitSkillError):
            self.render(vault="../demo")
        self.render()
        before = self.manifest.read_bytes()
        for bad in (approval.upper(), approval + " ", "approve " + "0" * 64):
            with self.assertRaises(self.api.JitSkillError):
                self.jit.approve_promotion("demo", bad)
        self.jit = self.new_runner()
        brief = self.jit.approve_promotion("demo", approval)
        self.assertEqual((brief["risk_class"], brief["stage"]), ("R2", "PROMOTED"))
        self.assertEqual(brief["write_set"], [".agents/skills/demo-summarize/", ".agents/skills/manifest.json"])
        self.assertEqual(brief["protected_grant"]["paths"], brief["write_set"])
        self.assertIn("sync-skills.py --check", brief["evaluator"]["check"])
        self.assertIn("verify-installed", brief["evaluator"]["check"])
        self.assertNotIn(".git/", json.dumps(brief))
        self.assertEqual(self.manifest.read_bytes(), before)
        self.assertFalse((self.store / "demo-summarize").exists())

    def test_approved_stage_is_read_only_and_independent_of_author_scratch(self):
        script = self.shell_script()
        original = script.read_bytes()
        (script.parent / "empty").mkdir()
        candidate = self.candidate(clean_room_verified=True)
        self.render()
        approval = f"approve {candidate['dir_sha256']}"
        brief = self.jit.approve_promotion("demo", approval)
        source = self.repo / brief["source_dir"]
        self.assertEqual(source, self.monitor / "promotions" / candidate["dir_sha256"])
        self.assertEqual(self.jit.approve_promotion("demo", approval)["source_dir"], brief["source_dir"])
        script.write_bytes(b"changed after approval")
        self.assertEqual((source / "scripts/hello.sh").read_bytes(), original)
        for folder in (source, source / "scripts", source / "scripts/empty"):
            self.assertEqual(stat.S_IMODE(folder.stat().st_mode), 0o555)
        self.assertEqual(stat.S_IMODE((source / "scripts/hello.sh").stat().st_mode), 0o444)

        installed = self.store / "demo-summarize"
        shutil.copytree(source, installed)
        self.assertEqual(brief["executable_paths"], ["scripts/hello.sh"])
        with self.assertRaises(self.api.JitSkillError):
            self.api.verify_installed_skill(installed, brief["dir_sha256"])
        for path in brief["executable_paths"]:
            (installed / path).chmod(0o755)
        verify = [sys.executable, "-B", str(SCRIPT), "verify-installed", str(installed), brief["dir_sha256"]]
        self.assertEqual(subprocess.run(verify, capture_output=True, timeout=5).returncode, 0)
        (installed / "scripts").chmod(0o755)
        (installed / "scripts/empty").rmdir()
        with self.assertRaisesRegex(self.api.JitSkillError, "does not match"):
            self.api.verify_installed_skill(installed, brief["dir_sha256"])
        (installed / "scripts/empty").mkdir()
        (installed / "scripts/hello.sh").write_bytes(b"tampered")
        with self.assertRaisesRegex(self.api.JitSkillError, "does not match"):
            self.api.verify_installed_skill(installed, brief["dir_sha256"])
        self.assertEqual(subprocess.run(verify, capture_output=True, timeout=5).returncode, 1)

    def test_staging_refuses_scratch_change_after_approval_check(self):
        candidate = self.candidate()
        self.render()
        stage = self.jit.stage_promotion
        def tamper(*args):
            self.skill_file.write_text("Changed during approval")
            return stage(*args)
        with patch.object(self.jit, "stage_promotion", side_effect=tamper):
            with self.assertRaisesRegex(self.api.JitSkillError, "changed before staging"):
                self.jit.approve_promotion("demo", f"approve {candidate['dir_sha256']}")
        self.assertEqual(list((self.monitor / "promotions").iterdir()), [])

    def test_later_monitor_taint_requires_clean_room_before_promoting_old_candidate(self):
        candidate = self.candidate()
        self.render()
        (self.monitor / "leases-state.json").write_text(json.dumps({"taint_in": {"author": True}}))
        with self.assertRaises(self.api.JitSkillError):
            self.jit.approve_promotion("demo", f"approve {candidate['dir_sha256']}")
        self.candidate(clean_room_verified=True)
        brief = self.jit.approve_promotion("demo", f"approve {candidate['dir_sha256']}")
        self.assertEqual(brief["risk_class"], "R2")
        (self.monitor / "leases-state.json").unlink()
        with self.assertRaisesRegex(self.api.JitSkillError, "clean-room"):
            self.candidate()

    def test_directory_digest_is_independent_of_creation_order_but_detects_exec_bit(self):
        one, two = self.skill / "a.md", self.skill / "b.md"
        two.write_bytes(b"B")
        one.write_bytes(b"A")
        original = self.jit.snapshot()["dir_sha256"]
        one.unlink()
        two.unlink()
        one.write_bytes(b"A")
        two.write_bytes(b"B")
        self.assertEqual(self.jit.snapshot()["dir_sha256"], original)
        one.chmod(0o700)
        self.assertNotEqual(self.jit.snapshot()["dir_sha256"], original)
