#!/usr/bin/env python3
"""Isolated unit tests for .agents/hooks/incident-gate.py."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_GATE = Path(__file__).resolve().parent / "incident-gate.py"


class TestIncidentGate(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="carik_incident_gate_"))
        hooks_dir = self.tmp / ".agents" / "hooks"
        hooks_dir.mkdir(parents=True)
        self.gate = hooks_dir / "incident-gate.py"
        shutil.copy2(REPO_GATE, self.gate)
        self.inc_dir = self.tmp / ".agents" / "incidents"

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, payload: dict | str, *args: str) -> subprocess.CompletedProcess[str]:
        raw = payload if isinstance(payload, str) else json.dumps(payload)
        return subprocess.run(
            [sys.executable, "-B", str(self.gate), *args],
            input=raw,
            capture_output=True,
            text=True,
            cwd=self.tmp,
            timeout=15,
            check=False,
        )

    def _write_inc(self, name: str, content: str, *, bom: bool = False) -> Path:
        self.inc_dir.mkdir(parents=True, exist_ok=True)
        path = self.inc_dir / name
        raw = ("\ufeff" + content) if bom else content
        path.write_text(raw, encoding="utf-8")
        return path

    def test_missing_registry_and_non_record_files_exit_0(self) -> None:
        payload = {"tool_name": "Bash", "tool_input": {"command": "echo hi"}}
        self.assertEqual(self._run(payload).returncode, 0)

        self.inc_dir.mkdir(parents=True, exist_ok=True)
        (self.inc_dir / "README.md").write_text("# Docs\nNo frontmatter.", encoding="utf-8")
        (self.inc_dir / "2026-12-01--report.md").write_text("Free-form report", encoding="utf-8")
        (self.inc_dir / ".gitkeep").write_bytes(b"")
        self.assertEqual(self._run(payload).returncode, 0)

    def test_rule_only_closed_and_archived_do_not_block(self) -> None:
        self._write_inc(
            "INC-0001-rule-only.md",
            "---\nid: INC-0001\nstatus: active\ntrigger_class: rule_only\n---\n\n# Rule only\n",
        )
        self._write_inc(
            "INC-0002-closed.md",
            "---\nid: INC-0002\nstatus: closed\ntrigger_class: pre_tool_command\nactivation_predicate:\n  token: 'danger_cmd'\n---\n",
        )
        self._write_inc(
            "INC-0003-legacy-archived.md",
            "---\nid: INC-0003\nstatus: archived\ntrigger_class: bash_command\nactivation_predicate:\n  token: 'danger_cmd'\n---\n",
        )
        res = self._run({"tool_name": "Bash", "tool_input": {"command": "danger_cmd --now"}})
        self.assertEqual(res.returncode, 0, res.stderr)

    def test_pre_tool_command_and_legacy_bash_command_block_with_redaction(self) -> None:
        secret_tok = "UNIQUE_CMD_TOKEN_987"
        self._write_inc(
            "INC-0010-cmd.md",
            f"---\nid: INC-0010\nstatus: active\ntrigger_class: pre_tool_command\nactivation_predicate:\n  token: '{secret_tok}'\n---\n",
            bom=True,
        )
        res = self._run({"tool_name": "Bash", "tool_input": {"command": f"run {secret_tok} --arg"}})
        self.assertEqual(res.returncode, 2)
        self.assertIn("Blocked by incident gate [INC-0010]", res.stderr)
        self.assertNotIn(secret_tok, res.stderr)
        self.assertNotIn("--arg", res.stderr)

        # Unmatched case-sensitive command passes
        res_case = self._run({"tool_name": "Bash", "tool_input": {"command": secret_tok.lower()}})
        self.assertEqual(res_case.returncode, 0)

        # Patch text in apply_patch must NOT trigger command predicate
        res_patch = self._run({"tool_name": "apply_patch", "tool_input": {"command": f"*** Begin Patch\n+{secret_tok}\n"}})
        self.assertEqual(res_patch.returncode, 0)

        # Legacy bash_command alias still works
        self._write_inc(
            "INC-0011-legacy.md",
            "---\nid: INC-0011\nstatus: active\ntrigger_class: bash_command\nactivation_predicate:\n  token: 'legacy_tok'\n---\n",
        )
        res_leg = self._run({"tool_name": "Bash", "tool_input": {"command": "sh legacy_tok.sh"}})
        self.assertEqual(res_leg.returncode, 2)
        self.assertIn("[INC-0011]", res_leg.stderr)
        self.assertNotIn("legacy_tok", res_leg.stderr)

    def test_pre_tool_path_token_glob_lexical_rel_and_paths_list(self) -> None:
        self._write_inc(
            "INC-0020-glob.md",
            "---\nid: INC-0020\nstatus: active\ntrigger_class: pre_tool_path\nactivation_predicate:\n  glob: 'work/canon/*.md'\n---\n",
        )
        self._write_inc(
            "INC-0021-tok.md",
            "---\nid: INC-0021\nstatus: active\ntrigger_class: pre_tool_path\nactivation_predicate:\n  token: 'SECRET_DIR'\n---\n",
        )
        # Absolute path normalized lexically to vault-relative POSIX form matches glob
        abs_target = str(self.tmp / "work" / "drafts" / ".." / "canon" / "final.md")
        res_glob = self._run({"tool_name": "Write", "tool_input": {"paths": ["notes/ok.md", abs_target]}})
        self.assertEqual(res_glob.returncode, 2)
        self.assertIn("[INC-0020]", res_glob.stderr)
        self.assertNotIn("work/canon", res_glob.stderr)

        # Case-sensitive fnmatchcase does NOT match uppercase
        res_case = self._run({"tool_name": "Write", "tool_input": {"paths": ["work/canon/FINAL.MD"]}})
        self.assertEqual(res_case.returncode, 0)

        # Direct caller single-path fallback (no paths list)
        res_single = self._run({"tool_name": "Edit", "tool_input": {"file_path": "/outside/SECRET_DIR/a.txt"}})
        self.assertEqual(res_single.returncode, 2)
        self.assertIn("[INC-0021]", res_single.stderr)
        self.assertNotIn("SECRET_DIR", res_single.stderr)

        # Legacy file_path with both token and glob retains any-match behavior
        self._write_inc(
            "INC-0022-legacy-both.md",
            "---\nid: INC-0022\nstatus: active\ntrigger_class: file_path\nactivation_predicate:\n  token: 'alpha_tok'\n  glob: '*.legacy'\n---\n",
        )
        self.assertEqual(self._run({"tool_name": "Write", "tool_input": {"file_path": "notes/x.legacy"}}).returncode, 2)
        self.assertEqual(self._run({"tool_name": "Write", "tool_input": {"file_path": "notes/alpha_tok.txt"}}).returncode, 2)

    def test_symlink_entries_skipped_and_non_directory_registry_fails_closed(self) -> None:
        self.inc_dir.mkdir(parents=True, exist_ok=True)
        outside = self.tmp / "outside.md"
        outside.write_text("CORRUPT SYMLINK TARGET", encoding="utf-8")
        (self.inc_dir / "INC-0030-symlink.md").symlink_to(outside)
        self._write_inc(
            "INC-0031-valid.md",
            "---\nid: INC-0031\nstatus: active\ntrigger_class: rule_only\n---\n",
        )
        # Symlink candidate skipped even when regular candidates exist
        self.assertEqual(self._run({"tool_name": "Bash", "tool_input": {"command": "echo ok"}}).returncode, 0)

        # Replace .agents/incidents with a regular file -> fails closed
        shutil.rmtree(self.inc_dir)
        self.inc_dir.write_text("not a dir", encoding="utf-8")
        res_pre = self._run({"tool_name": "Bash", "tool_input": {"command": "echo ok"}})
        self.assertEqual(res_pre.returncode, 2)
        self.assertIn("registry-error", res_pre.stderr)
        res_stop = self._run({"last_assistant_message": "done"}, "stop")
        self.assertEqual(res_stop.returncode, 0)
        self.assertEqual(res_stop.stdout.strip(), "")

        # Symlinked registry dir -> fails closed
        self.inc_dir.unlink()
        real_dir = self.tmp / "real-incidents"
        real_dir.mkdir()
        self.inc_dir.symlink_to(real_dir)
        self.assertEqual(self._run({"tool_name": "Bash", "tool_input": {"command": "echo ok"}}).returncode, 2)

    def test_malformed_records_and_invalid_json_fail_closed_in_pretool_and_zero_in_stop(self) -> None:
        bad_cases = {
            "missing-fm": "no delimiters",
            "bad-status": "---\nid: INC-0040\nstatus: maybe\ntrigger_class: rule_only\n---\n",
            "bad-class": "---\nid: INC-0040\nstatus: active\ntrigger_class: unknown_cls\n---\n",
            "rule-only-with-pred": "---\nid: INC-0040\nstatus: active\ntrigger_class: rule_only\nactivation_predicate:\n  token: 'x'\n---\n",
            "missing-pred": "---\nid: INC-0040\nstatus: active\ntrigger_class: pre_tool_command\n---\n",
            "empty-pred": "---\nid: INC-0040\nstatus: active\ntrigger_class: pre_tool_command\nactivation_predicate:\n---\n",
            "both-path-keys-canonical": "---\nid: INC-0040\nstatus: active\ntrigger_class: pre_tool_path\nactivation_predicate:\n  token: 'a'\n  glob: '*'\n---\n",
        }
        for label, body in bad_cases.items():
            with self.subTest(label=label):
                shutil.rmtree(self.inc_dir, ignore_errors=True)
                self._write_inc("INC-0040-bad.md", body)
                res_pre = self._run({"tool_name": "Bash", "tool_input": {"command": "echo ok"}})
                self.assertEqual(res_pre.returncode, 2)
                self.assertIn("[INC-0040]", res_pre.stderr)
                self.assertIn("corrupted-record", res_pre.stderr)
                self.assertNotIn("maybe", res_pre.stderr)
                self.assertNotIn("unknown_cls", res_pre.stderr)

                res_stop = self._run({"last_assistant_message": "done"}, "stop")
                self.assertEqual(res_stop.returncode, 0)
                self.assertEqual(res_stop.stdout.strip(), "")

        # Invalid UTF-8 bytes
        shutil.rmtree(self.inc_dir, ignore_errors=True)
        self.inc_dir.mkdir(parents=True)
        (self.inc_dir / "INC-0041-utf8.md").write_bytes(b"\xff\xfe\xfd")
        self.assertEqual(self._run({"tool_name": "Bash", "tool_input": {"command": "echo ok"}}).returncode, 2)
        shutil.rmtree(self.inc_dir, ignore_errors=True)

        # Invalid JSON stdin
        self.assertEqual(self._run("{not-json").returncode, 2)
        res_stop_json = self._run("{not-json", "stop")
        self.assertEqual(res_stop_json.returncode, 0)
        self.assertEqual(res_stop_json.stdout.strip(), "")

    def test_repair_exemption_and_symlink_component_rejection(self) -> None:
        # Plant a corrupted record and a valid enforcing record
        self._write_inc("INC-0050-corrupt.md", "broken yaml without delimiters")
        self._write_inc(
            "INC-0051-valid-enf.md",
            "---\nid: INC-0051\nstatus: active\ntrigger_class: pre_tool_path\nactivation_predicate:\n  glob: 'work/locked/*.md'\n---\n",
        )

        # H6: Read-only tools remain allowed on GateError so corruption can be inspected
        for ro_tool in ("Read", "Grep", "Glob"):
            with self.subTest(ro_tool=ro_tool):
                res_ro = self._run({"tool_name": ro_tool, "tool_input": {"file_path": ".agents/incidents/INC-0050-corrupt.md"}})
                self.assertEqual(res_ro.returncode, 0, res_ro.stderr)

        # Native non-Bash targeting ONLY the exact corrupted file with valid inert post-image or derived index is exempt
        repaired_inert = "---\nid: INC-0050\nstatus: active\ntrigger_class: rule_only\n---\n\n# Repaired\n"
        for targets, extra in (
            ([".agents/Incidents.md"], {}),
            ([".agents/incidents/INC-0050-corrupt.md"], {"content": repaired_inert}),
            ([".agents/incidents/INC-0050-corrupt.md", ".agents/Incidents.md"], {"content": repaired_inert}),
            ([str(self.tmp / ".agents" / "incidents" / "INC-0050-corrupt.md")], {"content": repaired_inert}),
        ):
            with self.subTest(exempt_targets=targets):
                res = self._run({"tool_name": "Write", "tool_input": {"paths": targets, **extra}})
                self.assertEqual(res.returncode, 0, res.stderr)

        # RT-M3: Corrupt-then-repair laundering into enforcing record without grant -> exit 2
        laundered = "---\nid: INC-0050\nstatus: active\ntrigger_class: pre_tool_command\nactivation_predicate:\n  token: 'CUSTOM_LAUNDER_CMD'\n---\n"
        self.assertEqual(
            self._run({"tool_name": "Write", "tool_input": {"paths": [".agents/incidents/INC-0050-corrupt.md"], "content": laundered}}).returncode,
            2,
        )
        # Content-blind edit on corrupted file -> exit 2
        self.assertEqual(
            self._run({"tool_name": "Edit", "tool_input": {"paths": [".agents/incidents/INC-0050-corrupt.md"]}}).returncode,
            2,
        )

        # P1-AUTHZ: unrelated corruption NEVER waives editing another valid enforcing record
        res_unrelated = self._run({"tool_name": "Edit", "tool_input": {"paths": [".agents/incidents/INC-0051-valid-enf.md"]}})
        self.assertEqual(res_unrelated.returncode, 2, "unrelated corruption must not waive editing valid enforcing record")

        # Non-exempt: mixed target, lexical escape, targetless, Bash
        for tool, tinput in (
            ("Edit", {"paths": [".agents/Incidents.md", "notes/other.md"]}),
            ("Edit", {"paths": [".agents/incidents/../../README.md"]}),
            ("Edit", {"paths": []}),
            ("Bash", {"command": "rm .agents/incidents/INC-0050-corrupt.md", "paths": [".agents/incidents/INC-0050-corrupt.md"]}),
        ):
            with self.subTest(non_exempt=(tool, tinput)):
                self.assertEqual(self._run({"tool_name": tool, "tool_input": tinput}).returncode, 2)

        # Hardening check: symlink at .agents/Incidents.md or inside .agents/incidents/ must NOT be exempt!
        outside = self.tmp / "escape.md"
        outside.write_text("target", encoding="utf-8")
        (self.tmp / ".agents" / "Incidents.md").symlink_to(outside)
        res_sym_index = self._run({"tool_name": "Write", "tool_input": {"paths": [".agents/Incidents.md"]}})
        self.assertEqual(res_sym_index.returncode, 2, "symlinked Incidents.md must not be repair-exempt")

        sym_sub = self.inc_dir / "archive"
        sym_sub.symlink_to(self.tmp)
        res_sym_sub = self._run({"tool_name": "Write", "tool_input": {"paths": [".agents/incidents/archive/INC-0050.md"]}})
        self.assertEqual(res_sym_sub.returncode, 2, "symlink component under .agents/incidents/ must not be repair-exempt")

    def test_session_subfolders_archive_exclusion_and_duplicate_id_rejection(self) -> None:
        # 1-level session subfolder active record is enforced
        sess_dir = self.inc_dir / "2026-12-12--session-a"
        sess_dir.mkdir(parents=True)
        (sess_dir / "INDEX.md").write_text("# Session Index\n", encoding="utf-8")
        (sess_dir / "INC-0070-subcmd.md").write_text(
            "---\nid: INC-0070\nstatus: active\ntrigger_class: pre_tool_command\nactivation_predicate:\n  token: 'SUBFOLDER_CMD_BLOCK'\n---\n",
            encoding="utf-8",
        )
        # archive/ record is skipped
        arch_dir = self.inc_dir / "archive"
        arch_dir.mkdir(parents=True)
        (arch_dir / "INC-0071-archived.md").write_text(
            "---\nid: INC-0071\nstatus: active\ntrigger_class: pre_tool_command\nactivation_predicate:\n  token: 'ARCHIVED_CMD_IGNORED'\n---\n",
            encoding="utf-8",
        )
        # symlinked subfolder is skipped
        ext_dir = self.tmp / "ext_sess"
        ext_dir.mkdir()
        (ext_dir / "INC-0072-sym.md").write_text("CORRUPT SYMLINK DIR", encoding="utf-8")
        (self.inc_dir / "2026-12-12--symlinked").symlink_to(ext_dir)

        res_sub = self._run({"tool_name": "Bash", "tool_input": {"command": "run SUBFOLDER_CMD_BLOCK"}})
        self.assertEqual(res_sub.returncode, 2)
        self.assertIn("[INC-0070]", res_sub.stderr)

        res_arch = self._run({"tool_name": "Bash", "tool_input": {"command": "run ARCHIVED_CMD_IGNORED"}})
        self.assertEqual(res_arch.returncode, 0)

        # Duplicate global ID across active and archive/ -> registry-error (exit 2)
        self._write_inc(
            "INC-0071-dup.md",
            "---\nid: INC-0071\nstatus: active\ntrigger_class: rule_only\n---\n",
        )
        res_dup = self._run({"tool_name": "Bash", "tool_input": {"command": "echo ok"}})
        self.assertEqual(res_dup.returncode, 2)
        self.assertIn("registry-error", res_dup.stderr)

    def test_predicate_lint_rejects_short_generic_and_self_matching(self) -> None:
        bad_preds = {
            "generic-git": "---\nid: INC-0075\nstatus: active\ntrigger_class: pre_tool_command\nactivation_predicate:\n  token: 'git'\n---\n",
            "generic-python3": "---\nid: INC-0075\nstatus: active\ntrigger_class: pre_tool_command\nactivation_predicate:\n  token: 'python3'\n---\n",
            "short-cmd": "---\nid: INC-0075\nstatus: active\ntrigger_class: pre_tool_command\nactivation_predicate:\n  token: 'short'\n---\n",
            "self-match-cmd": "---\nid: INC-0075\nstatus: active\ntrigger_class: pre_tool_command\nactivation_predicate:\n  token: '.agents/incidents'\n---\n",
            "broad-glob-star": "---\nid: INC-0075\nstatus: active\ntrigger_class: pre_tool_path\nactivation_predicate:\n  glob: '*'\n---\n",
            "self-match-glob": "---\nid: INC-0075\nstatus: active\ntrigger_class: pre_tool_path\nactivation_predicate:\n  glob: '.agents/*'\n---\n",
            "self-match-path-tok": "---\nid: INC-0075\nstatus: active\ntrigger_class: pre_tool_path\nactivation_predicate:\n  token: 'Incidents.md'\n---\n",
        }
        for label, body in bad_preds.items():
            with self.subTest(label=label):
                shutil.rmtree(self.inc_dir, ignore_errors=True)
                self._write_inc("INC-0075-lint.md", body)
                res = self._run({"tool_name": "Bash", "tool_input": {"command": "echo ok"}})
                self.assertEqual(res.returncode, 2, f"Expected lint rejection for {label}")
                self.assertIn("corrupted-record", res.stderr)

    def test_n1_shell_write_blocked_and_r2_p1_authz_new_file_and_grant(self) -> None:
        import hashlib
        # N1: Bash/run_command shell writes to .agents/incidents/ or .agents/Incidents.md are blocked
        for tool in ("Bash", "run_command"):
            for cmd in (
                "echo bad > .agents/incidents/INC-0080-shell.md",
                "rm -f .agents/Incidents.md",
                "python3 -c 'open(\".agents/Incidents.md\",\"w\")'",
            ):
                res = self._run({"tool_name": tool, "tool_input": {"command": cmd}})
                self.assertEqual(res.returncode, 2, f"Allowed shell write: {cmd}")
                self.assertIn("incident-shell-write-denied", res.stderr)

        # R2: Non-Bash Write creating new rule_only or stop_token record -> exit 0
        inert_rule = "---\nid: INC-0080\nstatus: active\ntrigger_class: rule_only\n---\n\n# Rule\n"
        res_inert = self._run({
            "tool_name": "Write",
            "tool_input": {"file_path": ".agents/incidents/2026-12-12--s/INC-0080-inert.md", "content": inert_rule},
        })
        self.assertEqual(res_inert.returncode, 0, res_inert.stderr)

        inert_stop = "---\nid: INC-0081\nstatus: active\ntrigger_class: stop_token\nactivation_predicate:\n  token: 'STOP_PHRASE_X'\n---\n"
        res_stop = self._run({
            "tool_name": "Write",
            "tool_input": {"file_path": ".agents/incidents/INC-0081-stop.md", "content": inert_stop},
        })
        self.assertEqual(res_stop.returncode, 0, res_stop.stderr)

        # R2: Non-Bash Write creating new enforcing record (generic or valid) without owner grant -> exit 2
        bad_enf = "---\nid: INC-0082\nstatus: active\ntrigger_class: pre_tool_command\nactivation_predicate:\n  token: 'git'\n---\n"
        self.assertEqual(
            self._run({"tool_name": "Write", "tool_input": {"file_path": ".agents/incidents/INC-0082-bad.md", "content": bad_enf}}).returncode,
            2,
        )
        valid_enf = "---\nid: INC-0083\nstatus: active\ntrigger_class: pre_tool_command\nactivation_predicate:\n  token: 'CUSTOM_DANGEROUS_CMD'\n---\n"
        self.assertEqual(
            self._run({"tool_name": "Write", "tool_input": {"file_path": ".agents/incidents/INC-0083-enf.md", "content": valid_enf}}).returncode,
            2,
        )

        # RT-M5 + N1 sterile index untrack exception:
        # `git rm --cached .agents/Incidents.md` is index-only (non-destructive) -> exit 0,
        # while `git rm .agents/Incidents.md` (without --cached) and `git rm --cached .agents/incidents/INC-0001-x.md` -> exit 2.
        for ok_git_cmd in (
            "git rm --cached .agents/Incidents.md",
            "git rm --cached -- .agents/Incidents.md",
        ):
            res_ok = self._run({"tool_name": "Bash", "tool_input": {"command": ok_git_cmd}})
            self.assertEqual(res_ok.returncode, 0, f"Unexpected block on {ok_git_cmd}: {res_ok.stderr}")
        for blocked_git_cmd in (
            "git rm .agents/Incidents.md",
            "git rm --cached .agents/incidents/INC-0001-x.md",
        ):
            res_blk = self._run({"tool_name": "Bash", "tool_input": {"command": blocked_git_cmd}})
            self.assertEqual(res_blk.returncode, 2, f"Expected block on {blocked_git_cmd}")

        # RT-M5: Read-only shell commands with 2>/dev/null, 2>&1, or bare words are NOT false-positived
        for ro_cmd in (
            "cat .agents/Incidents.md 2>/dev/null",
            "git diff -- .agents/Incidents.md 2>&1 | head",
            "grep -rn bash .agents/incidents",
            "python3 .agents/hooks/test_incident_gate.py; ls .agents/incidents",
        ):
            res_ro = self._run({"tool_name": "Bash", "tool_input": {"command": ro_cmd}})
            self.assertEqual(res_ro.returncode, 0, f"False positive on read-only cmd: {ro_cmd} ({res_ro.stderr})")

        # RT-M1 + RT-M4: Case-insensitive APFS and cd/double-slash shell writes are blocked
        for bypass_cmd in (
            "printf x > .agents/INCIDENTS.md",
            "cd .agents && echo hi > incidents/INC-0009-x.md",
            "echo hi > .agents//incidents/INC-0009-x.md",
            "git checkout -- .agents/incidents/INC-0001-rule.md",
        ):
            res_bp = self._run({"tool_name": "Bash", "tool_input": {"command": bypass_cmd}})
            self.assertEqual(res_bp.returncode, 2, f"Missed N1 shell bypass: {bypass_cmd}")

        # RT-M1: Uppercase .agents/INCIDENTS/ enforcing write without grant -> exit 2
        bad_enf_upper = "---\nid: INC-0089\nstatus: active\ntrigger_class: pre_tool_command\nactivation_predicate:\n  token: 'CUSTOM_UPPER_CMD'\n---\n"
        self.assertEqual(
            self._run({"tool_name": "Write", "tool_input": {"file_path": ".agents/INCIDENTS/INC-0089-up.md", "content": bad_enf_upper}}).returncode,
            2,
        )

        # RT-H2: Agent writes to grant store (.agents/approvals/ or monitor ledger) are blocked
        for grant_target in (
            ".agents/approvals/incident-grants.json",
            ".agents/sessions/runs/r1/monitor/ledger.jsonl",
        ):
            self.assertEqual(
                self._run({"tool_name": "Write", "tool_input": {"file_path": grant_target, "content": "{}"}}).returncode,
                2,
                f"Agent must not write grant store {grant_target}",
            )

        # RT-M2: Content-blind Edit/MultiEdit on existing rule_only -> exit 2
        self._write_inc("INC-0080-inert.md", inert_rule)
        self.assertEqual(
            self._run({"tool_name": "apply_patch", "tool_input": {"paths": [".agents/incidents/INC-0080-inert.md"]}}).returncode,
            2,
        )
        self.assertEqual(
            self._run({
                "tool_name": "MultiEdit",
                "tool_input": {
                    "file_path": ".agents/incidents/INC-0080-inert.md",
                    "edits": [{"old_string": "trigger_class: rule_only", "new_string": "trigger_class: pre_tool_command\nactivation_predicate:\n  token: 'CUSTOM_MULTI_CMD'"}],
                },
            }).returncode,
            2,
        )

        # P1-AUTHZ (RT-H2, H2): Out-of-sandbox monitor ledger `incident_grant_approved` with exact 64-hex content_sha256 -> exit 0
        mon_dir = self.tmp / ".agents" / "sessions" / "runs" / "r1" / "monitor"
        mon_dir.mkdir(parents=True, exist_ok=True)
        (mon_dir / "ledger.jsonl").write_text(
            json.dumps({
                "event": "incident_grant_approved",
                "operation": "create",
                "target": ".agents/incidents/INC-0083-enf.md",
                "content_sha256": hashlib.sha256(valid_enf.encode("utf-8")).hexdigest(),
            }) + "\n",
            encoding="utf-8",
        )
        res_granted = self._run({
            "tool_name": "Write",
            "tool_input": {"file_path": ".agents/incidents/INC-0083-enf.md", "content": valid_enf},
        })
        self.assertEqual(res_granted.returncode, 0, res_granted.stderr)

        # Editing an existing active enforcing record without edit grant -> exit 2
        self._write_inc("INC-0083-enf.md", valid_enf)
        res_edit_denied = self._run({
            "tool_name": "Edit",
            "tool_input": {"file_path": ".agents/incidents/INC-0083-enf.md", "old_string": "status: active", "new_string": "status: closed"},
        })
        self.assertEqual(res_edit_denied.returncode, 2)

    def test_stop_token_advisory_only_and_redacted(self) -> None:
        tok = "SECRET_STOP_TOKEN_XYZ"
        self._write_inc(
            "INC-0060-stop.md",
            f"---\nid: INC-0060\nstatus: active\ntrigger_class: stop_token\nactivation_predicate:\n  token: '{tok}'\n---\n",
        )
        res = self._run({"last_assistant_message": f"ending with {tok}"}, "stop")
        self.assertEqual(res.returncode, 0)
        self.assertEqual(res.stdout.strip(), "")
        self.assertIn("INC-0060", res.stderr)
        self.assertNotIn(tok, res.stderr)

    def test_duplicate_archive_create_denied_across_layouts_and_grants(self) -> None:
        import hashlib

        # Flat closed-in-place record and 1-level session active record both occupy their IDs
        self._write_inc(
            "INC-0101-flat.md",
            "---\nid: INC-0101\nstatus: closed\ntrigger_class: rule_only\n---\n\n# Closed in place\n",
        )
        sess_dir = self.inc_dir / "2026-12-13--session"
        sess_dir.mkdir(parents=True, exist_ok=True)
        (sess_dir / "INC-0102-sess.md").write_text(
            "---\nid: INC-0102\nstatus: active\ntrigger_class: rule_only\n---\n\n# Session rule\n",
            encoding="utf-8",
        )

        arch_body_101 = "---\nid: INC-0101\nstatus: closed\ntrigger_class: rule_only\n---\n\n# Copy\n"
        # Even with an owner create grant, placement invariant denies duplicate archive creation
        mon_dir = self.tmp / ".agents" / "sessions" / "runs" / "r-dup" / "monitor"
        mon_dir.mkdir(parents=True, exist_ok=True)
        (mon_dir / "ledger.jsonl").write_text(
            json.dumps({
                "event": "incident_grant_approved",
                "operation": "create",
                "target": ".agents/incidents/archive/INC-0101-other-slug.md",
                "content_sha256": hashlib.sha256(arch_body_101.encode("utf-8")).hexdigest(),
            }) + "\n",
            encoding="utf-8",
        )

        for target_rel, expected_id, body in (
            (".agents/incidents/archive/INC-0101-other-slug.md", "INC-0101", arch_body_101),
            (".agents/incidents/ARCHIVE/INC-0101-case.md", "INC-0101", arch_body_101),
            (
                ".agents/incidents/archive/2026-12-13--session/INC-0102-other.md",
                "INC-0102",
                "---\nid: INC-0102\nstatus: closed\ntrigger_class: rule_only\n---\n",
            ),
        ):
            res = self._run({"tool_name": "Write", "tool_input": {"file_path": target_rel, "content": body}})
            self.assertEqual(res.returncode, 2, f"Expected deny for {target_rel}: {res.stderr}")
            self.assertEqual(res.stdout, "")
            self.assertEqual(res.stderr.strip(), f"[incident-gate] error [{expected_id}] (duplicate-archive-create).")
            self.assertFalse((self.tmp / target_rel).exists())

        # Batched prospective dual creation in one tool call is also denied
        res_batch = self._run({
            "tool_name": "Write",
            "tool_input": {
                "paths": [
                    ".agents/incidents/INC-0105-dual.md",
                    ".agents/incidents/archive/INC-0105-dual.md",
                ],
                "content": "---\nid: INC-0105\nstatus: closed\ntrigger_class: rule_only\n---\n",
            },
        })
        self.assertEqual(res_batch.returncode, 2)
        self.assertEqual(res_batch.stderr.strip(), "[incident-gate] error [INC-0105] (duplicate-archive-create).")

        # Non-colliding valid inert create under archive/ remains allowed
        res_ok = self._run({
            "tool_name": "Write",
            "tool_input": {
                "file_path": ".agents/incidents/archive/INC-0199-unique.md",
                "content": "---\nid: INC-0199\nstatus: closed\ntrigger_class: rule_only\n---\n",
            },
        })
        self.assertEqual(res_ok.returncode, 0, res_ok.stderr)

    def test_tolerated_inert_duplicate_pair_warns_while_enforcing_unrelated_predicate(self) -> None:
        live_body = "---\nid: INC-0110\nstatus: active\ntrigger_class: rule_only\n---\n\n# Live rule\n"
        arch_body = "---\nid: INC-0110\nstatus: closed\ntrigger_class: rule_only\n---\n\n# Historical archive copy\n"
        live_path = self._write_inc("INC-0110-live.md", live_body)
        arch_dir = self.inc_dir / "archive"
        arch_dir.mkdir(parents=True, exist_ok=True)
        arch_path = arch_dir / "INC-0110-live.md"
        arch_path.write_text(arch_body, encoding="utf-8")

        # Separate active enforcing incident must STILL block its matching action
        self._write_inc(
            "INC-0111-enf.md",
            "---\nid: INC-0111\nstatus: active\ntrigger_class: pre_tool_command\nactivation_predicate:\n  token: 'SECRET_DANGER_TOKEN'\n---\n",
        )

        res_ok = self._run({"tool_name": "Bash", "tool_input": {"command": "echo benign"}})
        self.assertEqual(res_ok.returncode, 0, res_ok.stderr)
        self.assertEqual(res_ok.stdout, "")
        self.assertEqual(res_ok.stderr.strip(), "[incident-gate] warning [INC-0110] (duplicate-inert-archive).")
        self.assertEqual(live_path.read_text(encoding="utf-8"), live_body)
        self.assertEqual(arch_path.read_text(encoding="utf-8"), arch_body)

        res_blk = self._run({"tool_name": "Bash", "tool_input": {"command": "run SECRET_DANGER_TOKEN"}})
        self.assertEqual(res_blk.returncode, 2)
        self.assertIn("[incident-gate] warning [INC-0110] (duplicate-inert-archive).", res_blk.stderr)
        self.assertIn("[incident-gate] Blocked by incident gate [INC-0111] (pre_tool_command).", res_blk.stderr)
        self.assertNotIn("SECRET_DANGER_TOKEN", res_blk.stderr)

        # Closed-in-place non-archive + archived archive copy also warns and does not reactivate
        live_path.write_text("---\nid: INC-0110\nstatus: closed\ntrigger_class: rule_only\n---\n", encoding="utf-8")
        arch_path.write_text("---\nid: INC-0110\nstatus: archived\ntrigger_class: rule_only\n---\n", encoding="utf-8")
        res_closed = self._run({"tool_name": "Bash", "tool_input": {"command": "echo still-ok"}})
        self.assertEqual(res_closed.returncode, 0, res_closed.stderr)
        self.assertEqual(res_closed.stderr.strip(), "[incident-gate] warning [INC-0110] (duplicate-inert-archive).")

    def test_non_qualifying_collisions_fail_closed_and_no_repair_waiver(self) -> None:
        cases = {
            "active-archive": (
                "---\nid: INC-0120\nstatus: active\ntrigger_class: rule_only\n---\n",
                "---\nid: INC-0120\nstatus: active\ntrigger_class: rule_only\n---\n",
            ),
            "stop-token-side": (
                "---\nid: INC-0120\nstatus: active\ntrigger_class: stop_token\nactivation_predicate:\n  token: 'STOP_X'\n---\n",
                "---\nid: INC-0120\nstatus: closed\ntrigger_class: rule_only\n---\n",
            ),
            "closed-enforcing-archive": (
                "---\nid: INC-0120\nstatus: active\ntrigger_class: rule_only\n---\n",
                "---\nid: INC-0120\nstatus: closed\ntrigger_class: pre_tool_command\nactivation_predicate:\n  token: 'FORBIDDEN_XYZ'\n---\n",
            ),
            "id-mismatch": (
                "---\nid: INC-0120\nstatus: active\ntrigger_class: rule_only\n---\n",
                "---\nid: INC-9999\nstatus: closed\ntrigger_class: rule_only\n---\n",
            ),
            "extra-key": (
                "---\nid: INC-0120\nstatus: active\ntrigger_class: rule_only\n---\n",
                "---\nid: INC-0120\nstatus: closed\ntrigger_class: rule_only\nextra: nope\n---\n",
            ),
        }
        for label, (live_txt, arch_txt) in cases.items():
            with self.subTest(label=label):
                shutil.rmtree(self.inc_dir, ignore_errors=True)
                self._write_inc("INC-0120-a.md", live_txt)
                arch_dir = self.inc_dir / "archive"
                arch_dir.mkdir(parents=True, exist_ok=True)
                (arch_dir / "INC-0120-a.md").write_text(arch_txt, encoding="utf-8")
                res = self._run({"tool_name": "Bash", "tool_input": {"command": "echo ok"}})
                self.assertEqual(res.returncode, 2, f"Expected fail-closed for {label}")
                self.assertIn("registry-error", res.stderr)
                # Duplicate registry-error must NOT grant single-file repair exemption
                res_edit = self._run({
                    "tool_name": "Edit",
                    "tool_input": {
                        "file_path": ".agents/incidents/INC-0120-a.md",
                        "old_string": "status: active",
                        "new_string": "status: closed",
                    },
                })
                self.assertEqual(res_edit.returncode, 2, f"Duplicate must not get repair waiver: {label}")

        # Multiple archive copies for collided ID fail closed
        shutil.rmtree(self.inc_dir, ignore_errors=True)
        self._write_inc("INC-0121-a.md", "---\nid: INC-0121\nstatus: active\ntrigger_class: rule_only\n---\n")
        arch_dir = self.inc_dir / "archive"
        arch_dir.mkdir(parents=True, exist_ok=True)
        (arch_dir / "INC-0121-a.md").write_text("---\nid: INC-0121\nstatus: closed\ntrigger_class: rule_only\n---\n", encoding="utf-8")
        (arch_dir / "INC-0121-b.md").write_text("---\nid: INC-0121\nstatus: closed\ntrigger_class: rule_only\n---\n", encoding="utf-8")
        res_multi = self._run({"tool_name": "Bash", "tool_input": {"command": "echo ok"}})
        self.assertEqual(res_multi.returncode, 2)
        self.assertIn("registry-error", res_multi.stderr)

    def test_close_in_place_native_edit_rule_only_and_enforcing_with_grant(self) -> None:
        import hashlib

        # 1. rule_only close in place via native Edit + index update -> allowed
        self._write_inc("INC-0130-rule.md", "---\nid: INC-0130\nstatus: active\ntrigger_class: rule_only\n---\n\n# Rule\n")
        res_edit_rule = self._run({
            "tool_name": "Edit",
            "tool_input": {
                "file_path": ".agents/incidents/INC-0130-rule.md",
                "old_string": "status: active",
                "new_string": "status: closed",
            },
        })
        self.assertEqual(res_edit_rule.returncode, 0, res_edit_rule.stderr)
        res_idx = self._run({
            "tool_name": "Write",
            "tool_input": {
                "file_path": ".agents/Incidents.md",
                "content": "# Incidents\n\n## Active incidents\n\nNo active incidents.\n",
            },
        })
        self.assertEqual(res_idx.returncode, 0, res_idx.stderr)

        # 2. Enforcing record: Edit without grant denied; with exact edit grant allowed; closed in place stops blocking
        enf_active = "---\nid: INC-0131\nstatus: active\ntrigger_class: pre_tool_command\nactivation_predicate:\n  token: 'CLOSE_IN_PLACE_TOKEN'\n---\n"
        enf_closed = enf_active.replace("status: active", "status: closed")
        enf_path = self._write_inc("INC-0131-enf.md", enf_active)

        res_no_grant = self._run({
            "tool_name": "Edit",
            "tool_input": {
                "file_path": ".agents/incidents/INC-0131-enf.md",
                "old_string": "status: active",
                "new_string": "status: closed",
            },
        })
        self.assertEqual(res_no_grant.returncode, 2)

        mon_dir = self.tmp / ".agents" / "sessions" / "runs" / "r-close" / "monitor"
        mon_dir.mkdir(parents=True, exist_ok=True)
        (mon_dir / "ledger.jsonl").write_text(
            json.dumps({
                "event": "incident_grant_approved",
                "operation": "edit",
                "target": ".agents/incidents/INC-0131-enf.md",
                "content_sha256": hashlib.sha256(enf_closed.encode("utf-8")).hexdigest(),
            }) + "\n",
            encoding="utf-8",
        )
        res_with_grant = self._run({
            "tool_name": "Edit",
            "tool_input": {
                "file_path": ".agents/incidents/INC-0131-enf.md",
                "old_string": "status: active",
                "new_string": "status: closed",
            },
        })
        self.assertEqual(res_with_grant.returncode, 0, res_with_grant.stderr)

        # Apply the close-in-place edit and verify matching command is no longer blocked
        enf_path.write_text(enf_closed, encoding="utf-8")
        res_after = self._run({"tool_name": "Bash", "tool_input": {"command": "echo CLOSE_IN_PLACE_TOKEN"}})
        self.assertEqual(res_after.returncode, 0, res_after.stderr)

    def test_h1_case_aliased_incident_filenames_denied_on_enforcing_and_archive_create(self) -> None:
        enf_active = (
            "---\nid: INC-0140\nstatus: active\ntrigger_class: pre_tool_command\n"
            "activation_predicate:\n  token: 'APFS_ALIAS_GUARD_TOKEN'\n---\n"
        )
        self._write_inc("INC-0140-enforced.md", enf_active)

        # Case-aliased writes/edits against active enforcing record without grant must be denied (rc=2)
        for alias_path in (
            ".agents/incidents/inc-0140-enforced.md",
            ".agents/incidents/INC-0140-enforced.MD",
            ".agents/incidents/Inc-0140-enforced.Md",
        ):
            res = self._run({
                "tool_name": "Write",
                "tool_input": {
                    "file_path": alias_path,
                    "content": "---\nid: INC-0140\nstatus: closed\ntrigger_class: rule_only\n---\n",
                },
            })
            self.assertEqual(res.returncode, 2, f"Expected deny for case-aliased write {alias_path}")
            self.assertEqual(res.stdout, "")
            self.assertIn("noncanonical-incident-filename", res.stderr)

        # Case-aliased archive creation must also be denied (rc=2)
        for arch_alias in (
            ".agents/incidents/archive/inc-0140-copy.md",
            ".agents/incidents/archive/INC-0140-copy.MD",
        ):
            res_arch = self._run({
                "tool_name": "Write",
                "tool_input": {
                    "file_path": arch_alias,
                    "content": "---\nid: INC-0140\nstatus: closed\ntrigger_class: rule_only\n---\n",
                },
            })
            self.assertEqual(res_arch.returncode, 2, f"Expected deny for case-aliased archive create {arch_alias}")
            self.assertEqual(res_arch.stdout, "")
            self.assertIn("noncanonical-incident-filename", res_arch.stderr)


if __name__ == "__main__":
    unittest.main()
