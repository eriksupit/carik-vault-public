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
        # Plant both a corrupted record and a broad path predicate
        self._write_inc("INC-0050-corrupt.md", "broken yaml without delimiters")
        self._write_inc(
            "INC-0051-broad.md",
            "---\nid: INC-0051\nstatus: active\ntrigger_class: pre_tool_path\nactivation_predicate:\n  glob: '*'\n---\n",
        )

        # Native non-Bash targeting only .agents/Incidents.md or .agents/incidents/* is exempt
        for targets in (
            [".agents/Incidents.md"],
            [".agents/incidents/INC-0050-corrupt.md"],
            [".agents/incidents/archive/INC-0050-corrupt.md", ".agents/Incidents.md"],
            [str(self.tmp / ".agents" / "incidents" / "INC-0050-corrupt.md")],
        ):
            with self.subTest(exempt_targets=targets):
                res = self._run({"tool_name": "Edit", "tool_input": {"paths": targets}})
                self.assertEqual(res.returncode, 0, res.stderr)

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


if __name__ == "__main__":
    unittest.main()
