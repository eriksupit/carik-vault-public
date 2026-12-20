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


_MODE_ENV_VARS = ("CARIK_PEER_RUN", "CARIK_INCIDENT_GRANT_FILE")


class _GateBase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="carik_incident_gate_"))
        hooks_dir = self.tmp / ".agents" / "hooks"
        hooks_dir.mkdir(parents=True)
        self.gate = hooks_dir / "incident-gate.py"
        shutil.copy2(REPO_GATE, self.gate)
        self.inc_dir = self.tmp / ".agents" / "incidents"

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(
        self,
        payload: dict | str,
        *args: str,
        peer: str | None = None,
        env_extra: dict | None = None,
    ) -> subprocess.CompletedProcess[str]:
        """Run the gate in Solo mode by default; `peer="r1"` exports CARIK_PEER_RUN=r1."""
        raw = payload if isinstance(payload, str) else json.dumps(payload)
        env = {k: v for k, v in os.environ.items() if k not in _MODE_ENV_VARS}
        if peer is not None:
            env["CARIK_PEER_RUN"] = peer
        if env_extra:
            env.update(env_extra)
        return subprocess.run(
            [sys.executable, "-B", str(self.gate), *args],
            input=raw,
            capture_output=True,
            text=True,
            cwd=self.tmp,
            timeout=20,
            check=False,
            env=env,
        )

    def _write_inc(self, name: str, content: str, *, bom: bool = False) -> Path:
        self.inc_dir.mkdir(parents=True, exist_ok=True)
        path = self.inc_dir / name
        raw = ("\ufeff" + content) if bom else content
        path.write_text(raw, encoding="utf-8")
        return path



class TestIncidentGate(_GateBase):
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
            "check-missing-check-key": "---\nid: INC-0040\nstatus: active\ntrigger_class: pre_tool_check\nactivation_predicate:\n  on_tool: 'Write'\n---\n",
            "check-bad-id-traversal": "---\nid: INC-0040\nstatus: active\ntrigger_class: pre_tool_check\nactivation_predicate:\n  check: '../x'\n---\n",
            "check-bad-id-uppercase-slash": "---\nid: INC-0040\nstatus: active\ntrigger_class: pre_tool_check\nactivation_predicate:\n  check: 'Scripts/A'\n---\n",
            "check-bad-id-too-short": "---\nid: INC-0040\nstatus: active\ntrigger_class: pre_tool_check\nactivation_predicate:\n  check: 'ab'\n---\n",
            "check-bad-id-dot": "---\nid: INC-0040\nstatus: active\ntrigger_class: pre_tool_check\nactivation_predicate:\n  check: 'a.py'\n---\n",
            "check-unknown-on-tool": "---\nid: INC-0040\nstatus: active\ntrigger_class: pre_tool_check\nactivation_predicate:\n  check: 'good-check'\n  on_tool: 'Write|Teleport'\n---\n",
            "check-on-tool-bash": "---\nid: INC-0040\nstatus: active\ntrigger_class: pre_tool_check\nactivation_predicate:\n  check: 'good-check'\n  on_tool: 'Bash'\n---\n",
            "check-on-tool-empty-token": "---\nid: INC-0040\nstatus: active\ntrigger_class: pre_tool_check\nactivation_predicate:\n  check: 'good-check'\n  on_tool: 'Write||Edit'\n---\n",
            "check-extra-key": "---\nid: INC-0040\nstatus: active\ntrigger_class: pre_tool_check\nactivation_predicate:\n  check: 'good-check'\n  token: 'whatever'\n---\n",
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

        # RT-M3: Corrupt-then-repair laundering into an enforcing record.
        # Peer mode (CARIK_PEER_RUN set): needs a ledger grant -> exit 2 without one.
        # Solo: a lint-valid post-image is allowed without grant -> exit 0; an invalid one stays denied.
        laundered = "---\nid: INC-0050\nstatus: active\ntrigger_class: pre_tool_command\nactivation_predicate:\n  token: 'CUSTOM_LAUNDER_CMD'\n---\n"
        laundered_call = {"tool_name": "Write", "tool_input": {"paths": [".agents/incidents/INC-0050-corrupt.md"], "content": laundered}}
        self.assertEqual(self._run(laundered_call, peer="r1").returncode, 2)
        self.assertEqual(self._run(laundered_call).returncode, 0)
        laundered_bad = laundered.replace("CUSTOM_LAUNDER_CMD", "git")
        self.assertEqual(
            self._run({"tool_name": "Write", "tool_input": {"paths": [".agents/incidents/INC-0050-corrupt.md"], "content": laundered_bad}}).returncode,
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

        # pre_tool_check creation lint (Solo and peer): the check file must already exist as a
        # regular non-symlink file under .agents/hooks/checks/, and the id must match the regex.
        shutil.rmtree(self.inc_dir, ignore_errors=True)
        checks_dir = self.tmp / ".agents" / "hooks" / "checks"
        checks_dir.mkdir(parents=True, exist_ok=True)
        (checks_dir / "real-check.py").write_text("import sys\nsys.exit(0)\n", encoding="utf-8")
        (self.tmp / "elsewhere.py").write_text("import sys\nsys.exit(0)\n", encoding="utf-8")
        (checks_dir / "linked-check.py").symlink_to(self.tmp / "elsewhere.py")

        def check_rec(check_id: str) -> str:
            return (
                "---\nid: INC-0076\nstatus: active\ntrigger_class: pre_tool_check\n"
                f"activation_predicate:\n  check: '{check_id}'\n---\n"
            )

        def create(check_id: str, **kw) -> int:
            return self._run(
                {"tool_name": "Write", "tool_input": {"file_path": ".agents/incidents/INC-0076-chk.md", "content": check_rec(check_id)}},
                **kw,
            ).returncode

        self.assertEqual(create("real-check"), 0)
        for label, cid in (("nonexistent", "missing-check"), ("symlinked", "linked-check"), ("traversal", "../real-check"), ("bad-id", "Real_Check")):
            with self.subTest(check_lint=label):
                self.assertEqual(create(cid), 2, f"Solo creation lint must reject {label}")
                self.assertEqual(create(cid, peer="r1"), 2)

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
        self.assertEqual(
            self._run({"tool_name": "Write", "tool_input": {"file_path": ".agents/incidents/INC-0082-bad.md", "content": bad_enf}}, peer="r1").returncode,
            2,
        )
        valid_enf = "---\nid: INC-0083\nstatus: active\ntrigger_class: pre_tool_command\nactivation_predicate:\n  token: 'CUSTOM_DANGEROUS_CMD'\n---\n"
        valid_enf_call = {"tool_name": "Write", "tool_input": {"file_path": ".agents/incidents/INC-0083-enf.md", "content": valid_enf}}
        # Peer mode (CARIK_PEER_RUN set) without ledger grant -> 2; Solo lint-gated creation -> 0.
        res_peer_denied = self._run(valid_enf_call, peer="r1")
        self.assertEqual(res_peer_denied.returncode, 2)
        self.assertIn("incident-policy-denied", res_peer_denied.stderr)
        self.assertEqual(self._run(valid_enf_call).returncode, 0)
        self.assertEqual(self._run(valid_enf_call, env_extra={"CARIK_PEER_RUN": "   "}).returncode, 0, "blank CARIK_PEER_RUN is Solo")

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

        # RT-M1: Uppercase .agents/INCIDENTS/ enforcing write -> exit 2 in Solo and in peer mode
        bad_enf_upper = "---\nid: INC-0089\nstatus: active\ntrigger_class: pre_tool_command\nactivation_predicate:\n  token: 'CUSTOM_UPPER_CMD'\n---\n"
        upper_call = {"tool_name": "Write", "tool_input": {"file_path": ".agents/INCIDENTS/INC-0089-up.md", "content": bad_enf_upper}}
        self.assertEqual(self._run(upper_call).returncode, 2)
        self.assertEqual(self._run(upper_call, peer="r1").returncode, 2)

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
        def multi_edit(token: str) -> dict:
            return {
                "tool_name": "MultiEdit",
                "tool_input": {
                    "file_path": ".agents/incidents/INC-0080-inert.md",
                    "edits": [{"old_string": "trigger_class: rule_only", "new_string": f"trigger_class: pre_tool_command\nactivation_predicate:\n  token: '{token}'"}],
                },
            }

        # rule_only -> enforcing via MultiEdit: peer mode needs a grant (2); Solo is lint-gated (valid 0, generic 2).
        self.assertEqual(self._run(multi_edit("CUSTOM_MULTI_CMD"), peer="r1").returncode, 2)
        self.assertEqual(self._run(multi_edit("CUSTOM_MULTI_CMD")).returncode, 0)
        self.assertEqual(self._run(multi_edit("git")).returncode, 2)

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
        res_granted = self._run(valid_enf_call, peer="r1")
        self.assertEqual(res_granted.returncode, 0, res_granted.stderr)

        # Peer mode: editing an existing active enforcing record without an edit grant -> exit 2 (Solo -> 0)
        self._write_inc("INC-0083-enf.md", valid_enf)
        edit_call = {
            "tool_name": "Edit",
            "tool_input": {"file_path": ".agents/incidents/INC-0083-enf.md", "old_string": "status: active", "new_string": "status: closed"},
        }
        self.assertEqual(self._run(edit_call, peer="r1").returncode, 2)
        self.assertEqual(self._run(edit_call).returncode, 0)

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

        close_call = {
            "tool_name": "Edit",
            "tool_input": {
                "file_path": ".agents/incidents/INC-0131-enf.md",
                "old_string": "status: active",
                "new_string": "status: closed",
            },
        }
        # Peer mode without grant -> 2; Solo native edit closes without grant -> 0.
        self.assertEqual(self._run(close_call, peer="r1").returncode, 2)
        res_solo_close = self._run(close_call)
        self.assertEqual(res_solo_close.returncode, 0, res_solo_close.stderr)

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
        res_with_grant = self._run(close_call, peer="r-close")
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


FRONTMATTER_CHECK = """\
import json
import sys

data = json.load(sys.stdin)
sys.stderr.write("SECRET_CHECK_STDERR_MUST_NOT_LEAK")
sys.stdout.write("SECRET_CHECK_STDOUT_MUST_NOT_LEAK")
for rel in data["paths"]:
    if rel.startswith("docs/design/") and rel.endswith(".md"):
        post = data["post_image"]
        if not (isinstance(post, str) and post.startswith("---\\n")):
            sys.exit(1)
sys.exit(0)
"""

ALWAYS_FAIL_CHECK = "import sys\nsys.exit(1)\n"
SLEEP_CHECK = "import time\ntime.sleep(10)\n"


class TestIncidentSelfHealing(_GateBase):
    """D6 scenarios S1-S3 plus the D1 peer-mode matrix and D2 check boundaries."""

    def _write_check(self, name: str, body: str) -> Path:
        checks = self.tmp / ".agents" / "hooks" / "checks"
        checks.mkdir(parents=True, exist_ok=True)
        path = checks / f"{name}.py"
        path.write_text(body, encoding="utf-8")
        return path

    def _check_record(self, inc_id: str, slug: str, check: str, on_tool: str | None = None, status: str = "active") -> str:
        pred = f"  check: '{check}'\n" + (f"  on_tool: '{on_tool}'\n" if on_tool else "")
        text = (
            f"---\nid: {inc_id}\nstatus: {status}\ntrigger_class: pre_tool_check\n"
            f"activation_predicate:\n{pred}---\n"
        )
        self._write_inc(f"{inc_id}-{slug}.md", text)
        return text

    @staticmethod
    def _write_call(rel: str, content: str, tool: str = "Write") -> dict:
        return {"tool_name": tool, "tool_input": {"file_path": rel, "content": content}}

    # ---- S1 / S2: Solo creation of enforcing records, then fail-then-pass ----

    def test_s1_pre_tool_command_solo_create_then_fail_then_pass(self) -> None:
        record = (
            "---\nid: INC-0100\nstatus: active\ntrigger_class: pre_tool_command\n"
            "activation_predicate:\n  token: 'git push --force'\n---\n"
        )
        created = self._run(self._write_call(".agents/incidents/INC-0100-no-force-push.md", record))
        self.assertEqual(created.returncode, 0, created.stderr)
        self._write_inc("INC-0100-no-force-push.md", record)

        fail = self._run({"tool_name": "Bash", "tool_input": {"command": "git push --force origin main"}})
        self.assertEqual(fail.returncode, 2)
        self.assertEqual(fail.stderr, "[incident-gate] Blocked by incident gate [INC-0100] (pre_tool_command).\n")
        self.assertNotIn("origin main", fail.stderr)

        ok = self._run({"tool_name": "Bash", "tool_input": {"command": "git push origin main"}})
        self.assertEqual((ok.returncode, ok.stderr), (0, ""))

    def test_s2_pre_tool_path_solo_create_then_fail_then_pass(self) -> None:
        record = (
            "---\nid: INC-0101\nstatus: active\ntrigger_class: pre_tool_path\n"
            "activation_predicate:\n  glob: 'work/build/*.zip'\n---\n"
        )
        created = self._run(self._write_call(".agents/incidents/INC-0101-no-hand-edit-release-zip.md", record))
        self.assertEqual(created.returncode, 0, created.stderr)
        self._write_inc("INC-0101-no-hand-edit-release-zip.md", record)

        fail = self._run(self._write_call("work/build/carik-vault-release.zip", "x"))
        self.assertEqual(fail.returncode, 2)
        self.assertEqual(fail.stderr, "[incident-gate] Blocked by incident gate [INC-0101] (pre_tool_path).\n")

        ok = self._run(self._write_call("work/build/notes.md", "x"))
        self.assertEqual((ok.returncode, ok.stderr), (0, ""))

    # ---- S3: pre_tool_check ----

    def test_s3_pre_tool_check_solo_create_fail_then_pass_with_redacted_output(self) -> None:
        # The check file is authored through the native tool (Solo: filename-regex gated).
        check_call = self._write_call(".agents/hooks/checks/frontmatter-valid.py", FRONTMATTER_CHECK)
        self.assertEqual(self._run(check_call).returncode, 0)
        self._write_check("frontmatter-valid", FRONTMATTER_CHECK)

        record_text = (
            "---\nid: INC-0102\nstatus: active\ntrigger_class: pre_tool_check\n"
            "activation_predicate:\n  check: 'frontmatter-valid'\n  on_tool: 'Write|Edit'\n---\n"
        )
        created = self._run(self._write_call(".agents/incidents/INC-0102-design-doc-needs-frontmatter.md", record_text))
        self.assertEqual(created.returncode, 0, created.stderr)
        self._write_inc("INC-0102-design-doc-needs-frontmatter.md", record_text)

        fail = self._run(self._write_call("docs/design/x.md", "# no frontmatter\n"))
        self.assertEqual(fail.returncode, 2)
        self.assertEqual(fail.stderr, "[incident-gate] Blocked by incident gate [INC-0102] (pre_tool_check).\n")
        self.assertEqual(fail.stdout, "")
        self.assertNotIn("SECRET_CHECK", fail.stderr + fail.stdout)

        ok = self._run(self._write_call("docs/design/x.md", "---\ntitle: x\n---\n# x\n"))
        self.assertEqual((ok.returncode, ok.stderr, ok.stdout), (0, "", ""))

        # Unrelated paths are not judged by this check.
        self.assertEqual(self._run(self._write_call("notes/y.md", "# anything\n")).returncode, 0)

    def test_s3_read_only_bash_and_on_tool_filter_never_run_check(self) -> None:
        marker = self.tmp / "ran.marker"
        self._write_check(
            "marker-check",
            f"import pathlib, sys\npathlib.Path({str(marker)!r}).open('a').write('x')\nsys.exit(1)\n",
        )
        self._check_record("INC-0103", "marker", "marker-check", on_tool="Write")

        for call in (
            {"tool_name": "Read", "tool_input": {"file_path": "docs/design/x.md"}},
            {"tool_name": "Grep", "tool_input": {"path": "docs/design/x.md"}},
            {"tool_name": "Bash", "tool_input": {"command": "echo docs/design/x.md"}},
            {"tool_name": "Edit", "tool_input": {"file_path": "docs/design/x.md", "old_string": "a", "new_string": "b"}},
        ):
            with self.subTest(tool=call["tool_name"]):
                res = self._run(call)
                self.assertEqual(res.returncode, 0, res.stderr)
        self.assertFalse(marker.exists(), "check must not run for read-only, Bash, or filtered-out tools")

        blocked = self._run(self._write_call("docs/design/x.md", "x"))
        self.assertEqual(blocked.returncode, 2)
        self.assertTrue(marker.exists())

    def test_s3_sleeping_check_times_out_to_block_within_budget(self) -> None:
        import time

        self._write_check("sleepy-check", SLEEP_CHECK)
        self._check_record("INC-0104", "sleepy", "sleepy-check")
        started = time.monotonic()
        res = self._run(self._write_call("docs/design/x.md", "x"))
        elapsed = time.monotonic() - started
        self.assertEqual(res.returncode, 2)
        self.assertEqual(res.stderr, "[incident-gate] Blocked by incident gate [INC-0104] (pre_tool_check).\n")
        self.assertLess(elapsed, 9.0, "5s per-check timeout must cut the 10s sleeper")

    def test_s3_symlinked_swapped_or_deleted_check_fails_closed_as_check_unavailable(self) -> None:
        check_path = self._write_check("swap-check", "import sys\nsys.exit(0)\n")
        self._check_record("INC-0105", "swap", "swap-check")
        call = self._write_call("docs/design/x.md", "x")
        self.assertEqual(self._run(call).returncode, 0)

        # (a) file replaced by a symlink to an always-passing script outside checks/
        outside = self.tmp / "outside.py"
        outside.write_text("import sys\nsys.exit(0)\n", encoding="utf-8")
        check_path.unlink()
        check_path.symlink_to(outside)
        res = self._run(call)
        self.assertEqual(res.returncode, 2)
        self.assertEqual(res.stderr, "[incident-gate] error [INC-0105] (check-unavailable).\n")

        # (b) deleted
        check_path.unlink()
        res = self._run(call)
        self.assertEqual((res.returncode, res.stderr), (2, "[incident-gate] error [INC-0105] (check-unavailable).\n"))

        # (c) checks/ directory replaced by a symlink
        real_dir = self.tmp / ".agents" / "hooks" / "checks"
        real_dir.rmdir()
        elsewhere = self.tmp / "other-checks"
        elsewhere.mkdir()
        (elsewhere / "swap-check.py").write_text("import sys\nsys.exit(0)\n", encoding="utf-8")
        real_dir.symlink_to(elsewhere)
        res = self._run(call)
        self.assertEqual((res.returncode, res.stderr), (2, "[incident-gate] error [INC-0105] (check-unavailable).\n"))

    def test_s3_maintenance_paths_exempt_from_failing_check(self) -> None:
        self._write_check("always-fail", ALWAYS_FAIL_CHECK)
        self._check_record("INC-0106", "always-fail", "always-fail")

        blocked = self._run(self._write_call("docs/design/x.md", "x"))
        self.assertEqual(blocked.returncode, 2)

        rule_only = "---\nid: INC-0107\nstatus: active\ntrigger_class: rule_only\n---\n\n# Rule\n"
        for call in (
            self._write_call(".agents/incidents/INC-0107-rule.md", rule_only),
            self._write_call(".agents/Incidents.md", "# Incidents\n"),
            self._write_call(".agents/hooks/checks/always-fail.py", "import sys\nsys.exit(0)\n"),
        ):
            with self.subTest(target=call["tool_input"]["file_path"]):
                res = self._run(call)
                self.assertEqual(res.returncode, 0, res.stderr)

        # A call that mixes a maintenance path with a normal path is still judged.
        mixed = self._run({"tool_name": "Write", "tool_input": {"paths": [".agents/Incidents.md", "docs/design/x.md"], "content": "x"}})
        self.assertEqual(mixed.returncode, 2)

    def test_s3_close_in_place_stops_check_even_after_check_file_deleted(self) -> None:
        check_path = self._write_check("closing-check", ALWAYS_FAIL_CHECK)
        active = self._check_record("INC-0108", "closing", "closing-check")
        self.assertEqual(self._run(self._write_call("docs/design/x.md", "x")).returncode, 2)

        check_path.unlink()
        close_call = {
            "tool_name": "Edit",
            "tool_input": {
                "file_path": ".agents/incidents/INC-0108-closing.md",
                "old_string": "status: active",
                "new_string": "status: closed",
            },
        }
        res = self._run(close_call)
        self.assertEqual(res.returncode, 0, res.stderr)
        self._write_inc("INC-0108-closing.md", active.replace("status: active", "status: closed"))
        self.assertEqual(self._run(self._write_call("docs/design/x.md", "x")).returncode, 0)

    def test_checks_run_in_ascending_id_order_and_first_failure_wins(self) -> None:
        self._write_check("fail-late", ALWAYS_FAIL_CHECK)
        self._write_check("fail-early", ALWAYS_FAIL_CHECK)
        self._check_record("INC-0120", "late", "fail-late")
        self._check_record("INC-0110", "early", "fail-early")
        res = self._run(self._write_call("docs/design/x.md", "x"))
        self.assertEqual(res.stderr, "[incident-gate] Blocked by incident gate [INC-0110] (pre_tool_check).\n")

    # ---- D1 peer-mode matrix ----

    def test_peer_mode_matrix_for_check_records_and_check_files(self) -> None:
        import hashlib

        self._write_check("frontmatter-valid", FRONTMATTER_CHECK)
        record = (
            "---\nid: INC-0130\nstatus: active\ntrigger_class: pre_tool_check\n"
            "activation_predicate:\n  check: 'frontmatter-valid'\n---\n"
        )
        record_call = self._write_call(".agents/incidents/INC-0130-peer.md", record)
        denied = self._run(record_call, peer="r1")
        self.assertEqual(denied.returncode, 2)
        self.assertEqual(denied.stderr, "[incident-gate] Blocked by incident gate (incident-policy-denied).\n")
        self.assertEqual(self._run(record_call).returncode, 0)

        # Check files: peer needs a ledger grant bound to operation + target + sha256, Solo does not.
        new_check = "import sys\nsys.exit(0)\n"
        check_call = self._write_call(".agents/hooks/checks/new-check.py", new_check)
        self.assertEqual(self._run(check_call, peer="r1").returncode, 2)
        self.assertEqual(self._run(check_call).returncode, 0)

        def grant(op: str, target: str, text: str) -> None:
            mon = self.tmp / ".agents" / "sessions" / "runs" / "r1" / "monitor"
            mon.mkdir(parents=True, exist_ok=True)
            with (mon / "ledger.jsonl").open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({
                    "event": "incident_grant_approved",
                    "operation": op,
                    "target": target,
                    "content_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                }) + "\n")

        grant("create", ".agents/incidents/INC-0130-peer.md", record)
        self.assertEqual(self._run(record_call, peer="r1").returncode, 0)
        # A grant for different content does not authorize the check file.
        grant("create", ".agents/hooks/checks/new-check.py", "different")
        self.assertEqual(self._run(check_call, peer="r1").returncode, 2)
        grant("create", ".agents/hooks/checks/new-check.py", new_check)
        self.assertEqual(self._run(check_call, peer="r1").returncode, 0)

        # Editing an existing check in peer mode needs an `edit` grant.
        self._write_check("new-check", new_check)
        edit_call = {
            "tool_name": "Edit",
            "tool_input": {"file_path": ".agents/hooks/checks/new-check.py", "old_string": "exit(0)", "new_string": "exit(3)"},
        }
        self.assertEqual(self._run(edit_call, peer="r1").returncode, 2)
        grant("edit", ".agents/hooks/checks/new-check.py", "import sys\nsys.exit(3)\n")
        self.assertEqual(self._run(edit_call, peer="r1").returncode, 0)

        # Grant store stays unwritable in both modes (RT-H2).
        store = self._write_call(".agents/sessions/runs/r1/monitor/ledger.jsonl", "{}")
        self.assertEqual(self._run(store).returncode, 2)
        self.assertEqual(self._run(store, peer="r1").returncode, 2)

    def test_checks_dir_native_write_protection_and_shell_ban(self) -> None:
        ok_body = "import sys\nsys.exit(0)\n"
        for rel in (
            ".agents/hooks/checks/frontmatter-valid.py",
            ".agents/hooks/checks/.gitkeep",
            str(self.tmp / ".agents" / "hooks" / "checks" / "abc.py"),
        ):
            with self.subTest(allowed=rel):
                res = self._run(self._write_call(rel, ok_body))
                self.assertEqual(res.returncode, 0, res.stderr)

        for rel in (
            ".agents/hooks/checks/Bad_Name.py",
            ".agents/hooks/checks/ab.py",
            ".agents/hooks/checks/abc.txt",
            ".agents/hooks/checks/sub/abc.py",
            ".agents/hooks/checks/-abc.py",
            ".agents/hooks/CHECKS/abc.py",
            ".agents/Hooks/checks/abc.py",
        ):
            with self.subTest(denied=rel):
                res = self._run(self._write_call(rel, ok_body))
                self.assertEqual(res.returncode, 2)
                self.assertIn("incident-policy-denied", res.stderr)

        # Mixed calls: every checks-area path is validated; ordinary paths continue to the normal gate.
        bad_mixed = self._run({"tool_name": "Write", "tool_input": {"paths": [".agents/hooks/checks/Bad_Name.py", "notes/a.md"], "content": ok_body}})
        self.assertEqual(bad_mixed.returncode, 2)
        good_mixed = self._run({"tool_name": "Write", "tool_input": {"paths": [".agents/hooks/checks/abc.py", "notes/a.md"], "content": ok_body}})
        self.assertEqual(good_mixed.returncode, 0, good_mixed.stderr)

        for tool in ("Bash", "run_command"):
            for cmd in (
                "echo 'import sys' > .agents/hooks/checks/abc.py",
                "cp /tmp/x.py .agents/hooks/checks/abc.py",
                "cd .agents/hooks && tee checks/abc.py",
                "sed -i s/a/b/ .agents//hooks/checks/abc.py",
            ):
                with self.subTest(tool=tool, cmd=cmd):
                    res = self._run({"tool_name": tool, "tool_input": {"command": cmd}})
                    self.assertEqual(res.returncode, 2)
                    self.assertIn("incident-shell-write-denied", res.stderr)
        # Reading is never blocked.
        self.assertEqual(self._run({"tool_name": "Bash", "tool_input": {"command": "cat .agents/hooks/checks/abc.py"}}).returncode, 0)
        self.assertEqual(self._run({"tool_name": "Read", "tool_input": {"file_path": ".agents/hooks/checks/abc.py"}}).returncode, 0)

        # Symlinked checks directory or symlinked target is never writable.
        checks = self.tmp / ".agents" / "hooks" / "checks"
        elsewhere = self.tmp / "elsewhere"
        elsewhere.mkdir()
        checks.parent.mkdir(parents=True, exist_ok=True)
        if checks.exists():
            shutil.rmtree(checks)
        checks.symlink_to(elsewhere)
        res = self._run(self._write_call(".agents/hooks/checks/abc.py", ok_body))
        self.assertEqual(res.returncode, 2)

    def test_pre_tool_path_predicate_cannot_target_checks_dir(self) -> None:
        for glob in (
            ".agents/hooks/checks/*",
            ".agents/hooks/*/example-check.py",
            ".agents/hooks/checks/frontmatter-valid.py",
            "*/checks/*.py",
        ):
            with self.subTest(glob=glob):
                shutil.rmtree(self.inc_dir, ignore_errors=True)
                self._write_inc(
                    "INC-0140-self-lock.md",
                    "---\nid: INC-0140\nstatus: active\ntrigger_class: pre_tool_path\n"
                    f"activation_predicate:\n  glob: '{glob}'\n---\n",
                )
                res = self._run({"tool_name": "Bash", "tool_input": {"command": "echo ok"}})
                self.assertEqual(res.returncode, 2)
                self.assertIn("corrupted-record", res.stderr)

    def test_command_predicate_cannot_reference_checks_dir(self) -> None:
        for token in ("cat .agents/hooks/checks/frontmatter-valid.py", ".agents/hooks/checks/other-name.py"):
            with self.subTest(token=token):
                shutil.rmtree(self.inc_dir, ignore_errors=True)
                self._write_inc(
                    "INC-0141-cmd-lock.md",
                    "---\nid: INC-0141\nstatus: active\ntrigger_class: pre_tool_command\n"
                    f"activation_predicate:\n  token: '{token}'\n---\n",
                )
                res = self._run({"tool_name": "Bash", "tool_input": {"command": "echo ok"}})
                self.assertEqual(res.returncode, 2)
                self.assertIn("corrupted-record", res.stderr)

    def test_path_predicate_never_locks_out_authorized_check_repair_but_still_guards_mixed_paths(self) -> None:
        self._write_inc(
            "INC-0142-name-token.md",
            "---\nid: INC-0142\nstatus: active\ntrigger_class: pre_tool_path\n"
            "activation_predicate:\n  token: 'special-check.py'\n---\n",
        )
        body = "import sys\nsys.exit(0)\n"
        repaired = self._run(self._write_call(".agents/hooks/checks/special-check.py", body))
        self.assertEqual(repaired.returncode, 0, repaired.stderr)
        elsewhere = self._run(self._write_call("notes/special-check.py", body))
        self.assertEqual(elsewhere.returncode, 2)
        mixed = self._run({"tool_name": "Write", "tool_input": {"paths": [".agents/hooks/checks/abc.py", "notes/special-check.py"], "content": body}})
        self.assertEqual(mixed.returncode, 2, "mixed call still runs the normal path predicates")

    # ---- stdin contract: projection, no leaks, caps ----

    def _dump_check(self) -> Path:
        dump = self.tmp / "dump.json"
        self._write_check(
            "dump-check",
            "import json, os, sys, pathlib\n"
            "raw = sys.stdin.read()\n"
            f"pathlib.Path({str(dump)!r}).write_text(json.dumps({{'stdin': raw, 'env': dict(os.environ), 'cwd': os.getcwd(), 'flags': [sys.flags.isolated, sys.flags.dont_write_bytecode]}}))\n"
            "sys.exit(0)\n",
        )
        self._check_record("INC-0150", "dump", "dump-check")
        return dump

    def test_edit_post_image_projection_and_stdin_shape(self) -> None:
        dump = self._dump_check()
        target = self.tmp / "docs" / "design" / "x.md"
        target.parent.mkdir(parents=True)
        target.write_text("---\ntitle: old\n---\n# body\n", encoding="utf-8")

        res = self._run({
            "tool_name": "Edit",
            "tool_input": {"file_path": str(target), "old_string": "title: old", "new_string": "title: new"},
        })
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(dump.read_text(encoding="utf-8"))
        stdin = json.loads(data["stdin"])
        self.assertEqual(set(stdin), {"check", "tool_name", "paths", "post_image"})
        self.assertEqual(stdin["check"], "dump-check")
        self.assertEqual(stdin["tool_name"], "Edit")
        self.assertEqual(stdin["paths"], ["docs/design/x.md"], "lexical vault-relative, never absolute")
        self.assertEqual(stdin["post_image"], "---\ntitle: new\n---\n# body\n")
        self.assertNotIn(str(self.tmp), data["stdin"])
        self.assertEqual(Path(data["cwd"]).resolve(), self.tmp.resolve())
        self.assertEqual(data["flags"], [1, 1], "check must run with -I -B")

        # Content-blind edit (old_string absent) -> post_image null, check still runs.
        res = self._run({
            "tool_name": "Edit",
            "tool_input": {"file_path": "docs/design/x.md", "old_string": "does-not-exist", "new_string": "z"},
        })
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIsNone(json.loads(json.loads(dump.read_text(encoding="utf-8"))["stdin"])["post_image"])

        # > 1 MiB post-image is capped to null.
        big = "a" * (1024 * 1024 + 1)
        res = self._run(self._write_call("docs/design/big.md", big))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIsNone(json.loads(json.loads(dump.read_text(encoding="utf-8"))["stdin"])["post_image"])

    def test_check_never_sees_raw_command_or_environment_secrets(self) -> None:
        dump = self._dump_check()
        secret = "TOP_SECRET_ENV_VALUE_123"
        res = self._run(
            self._write_call("docs/design/x.md", "x"),
            env_extra={"MY_API_TOKEN": secret, "HOME": "/tmp/fake-home"},
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(dump.read_text(encoding="utf-8"))
        self.assertNotIn(secret, json.dumps(data))
        self.assertNotIn("MY_API_TOKEN", data["env"])
        self.assertNotIn("HOME", data["env"])
        self.assertEqual(data["env"].get("PATH"), "/usr/bin:/bin")

        # Bash is excluded from pre_tool_check: the raw command never reaches a check.
        dump.unlink()
        cmd_secret = "echo SUPER_SECRET_COMMAND_TEXT"
        res = self._run({"tool_name": "Bash", "tool_input": {"command": cmd_secret}})
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertFalse(dump.exists())

    # ---- aggregate deadline (in-process, injected clock) ----

    def test_aggregate_deadline_blocks_remaining_checks_fail_closed(self) -> None:
        import contextlib
        import importlib.util
        import io
        import types
        from unittest import mock

        spec = importlib.util.spec_from_file_location("incident_gate_under_test", self.gate)
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertEqual(mod.CHECK_TIMEOUT_SECONDS, 5.0)
        self.assertEqual(mod.CHECK_AGGREGATE_BUDGET_SECONDS, 15.0)

        marker_one, marker_two = self.tmp / "one.marker", self.tmp / "two.marker"
        for name, marker in (("agg-one", marker_one), ("agg-two", marker_two)):
            self._write_check(name, f"import pathlib, sys\npathlib.Path({str(marker)!r}).write_text('x')\nsys.exit(0)\n")
        self._check_record("INC-0160", "one", "agg-one")
        self._check_record("INC-0161", "two", "agg-two")
        incidents = mod.load_incidents()

        ticks = iter([0.0, 1.0, 16.0, 16.0, 16.0])
        fake_time = types.SimpleNamespace(monotonic=lambda: next(ticks))
        stderr = io.StringIO()
        with mock.patch.object(mod, "time", fake_time), contextlib.redirect_stderr(stderr):
            with self.assertRaises(SystemExit) as ctx:
                mod.handle_pre_tool("", ["docs/design/x.md"], incidents, "Write", {"file_path": "docs/design/x.md", "content": "x"})
        self.assertEqual(ctx.exception.code, 2)
        self.assertEqual(stderr.getvalue(), "[incident-gate] Blocked by incident gate [INC-0161] (pre_tool_check).\n")
        self.assertTrue(marker_one.exists(), "first check ran inside the budget")
        self.assertFalse(marker_two.exists(), "second check must not run after the deadline")

    def _post_image_sent(self, call: dict, **kw):
        dump = self.tmp / "dump.json"
        if dump.exists():
            dump.unlink()
        res = self._run(call, **kw)
        self.assertEqual(res.returncode, 0, res.stderr)
        return json.loads(json.loads(dump.read_text(encoding="utf-8"))["stdin"])["post_image"]

    def test_post_image_honors_replace_all_and_ignores_misleading_content_for_edits(self) -> None:
        self._dump_check()
        target = self.tmp / "docs" / "design" / "x.md"
        target.parent.mkdir(parents=True)
        target.write_text("a b a b a\n", encoding="utf-8")
        rel = "docs/design/x.md"

        def edit(**ti) -> dict:
            return {"tool_name": "Edit", "tool_input": {"file_path": rel, **ti}}

        self.assertEqual(self._post_image_sent(edit(old_string="a", new_string="Z", replace_all=True)), "Z b Z b Z\n")
        self.assertEqual(self._post_image_sent(edit(old_string="a", new_string="Z", replaceAll=True)), "Z b Z b Z\n")
        self.assertEqual(self._post_image_sent(edit(old_string="a", new_string="Z", AllowMultiple=True)), "Z b Z b Z\n")
        # Ambiguous (non-unique old string without replace_all) is not guessable -> null.
        self.assertIsNone(self._post_image_sent(edit(old_string="a", new_string="Z")))
        self.assertEqual(self._post_image_sent(edit(old_string="a b", new_string="Q", replace_all=False, content="x")), None)
        # Adapters may forward replacement text as `content` on an Edit: it is never the post-image.
        target.write_text("only once\n", encoding="utf-8")
        self.assertEqual(
            self._post_image_sent(edit(old_string="once", new_string="twice", content="twice")),
            "only twice\n",
        )
        self.assertEqual(self._post_image_sent(edit(content="bogus whole file")), None)
        # MultiEdit with per-edit replace_all.
        target.write_text("x y x\n", encoding="utf-8")
        multi = {"tool_name": "MultiEdit", "tool_input": {"file_path": rel, "edits": [
            {"old_string": "x", "new_string": "1", "replace_all": True},
            {"old_string": "y", "new_string": "2"},
        ]}}
        self.assertEqual(self._post_image_sent(multi), "1 2 1\n")
        # apply_patch: only an adapter-computed exact post_image is trusted; `content` never is.
        patch_call = {"tool_name": "apply_patch", "tool_input": {"file_path": rel, "content": "approximate", "post_image": "exact\n"}}
        self.assertEqual(self._post_image_sent(patch_call), "exact\n")
        patch_call["tool_input"].pop("post_image")
        self.assertIsNone(self._post_image_sent(patch_call))

    def test_oversized_existing_file_is_not_read_for_post_image(self) -> None:
        import importlib.util

        spec = importlib.util.spec_from_file_location("ig_size", self.gate)
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        big = self.tmp / "big.md"
        big.write_bytes(b"a" * (1024 * 1024 + 1))
        self.assertIsNone(mod._read_text_bounded(big))
        self.assertIsNone(
            mod._project_incident_post_image(big, {"old_string": "a", "new_string": "b"}, "Edit"),
        )
        small = self.tmp / "small.md"
        small.write_text("abc", encoding="utf-8")
        self.assertEqual(mod._read_text_bounded(small), "abc")
        link = self.tmp / "link.md"
        link.symlink_to(small)
        self.assertIsNone(mod._read_text_bounded(link), "symlinks are never followed")

    def test_post_image_computed_once_for_many_checks(self) -> None:
        import contextlib
        import importlib.util
        import io
        from unittest import mock

        spec = importlib.util.spec_from_file_location("ig_once", self.gate)
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        for n in range(3):
            self._write_check(f"pass-check-{n}", "import sys\nsys.exit(0)\n")
            self._check_record(f"INC-017{n}", f"pass-{n}", f"pass-check-{n}")
        incidents = mod.load_incidents()
        real = mod._project_incident_post_image
        with mock.patch.object(mod, "_project_incident_post_image", side_effect=real) as spy:
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as ctx:
                mod.handle_pre_tool("", ["docs/design/x.md"], incidents, "Write", {"file_path": "docs/design/x.md", "content": "x"})
        self.assertEqual(ctx.exception.code, 0)
        self.assertEqual(spy.call_count, 1)

    def test_check_runs_from_private_snapshot_not_the_mutable_pathname(self) -> None:
        import contextlib
        import importlib.util
        import io
        from unittest import mock

        spec = importlib.util.spec_from_file_location("ig_snap", self.gate)
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        original = "import sys\nsys.exit(0)\n"
        path = self._write_check("snap-check", original)
        self._check_record("INC-0180", "snap", "snap-check")
        incidents = mod.load_incidents()
        seen: dict = {}
        real_run = mod.subprocess.run

        def tamper_then_run(cmd, **kw):
            path.write_text("import sys\nsys.exit(1)\n", encoding="utf-8")  # swap after verification
            seen["script"] = cmd[-1]
            seen["bytes"] = Path(cmd[-1]).read_bytes()
            seen["mode"] = Path(cmd[-1]).parent.stat().st_mode & 0o777
            return real_run(cmd, **kw)

        with mock.patch.object(mod.subprocess, "run", side_effect=tamper_then_run):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as ctx:
                mod.handle_pre_tool("", ["docs/design/x.md"], incidents, "Write", {"file_path": "docs/design/x.md", "content": "x"})
        self.assertEqual(ctx.exception.code, 0, "the verified bytes ran, not the tampered file")
        self.assertEqual(seen["bytes"].decode("utf-8"), original)
        self.assertNotEqual(Path(seen["script"]).resolve(), path.resolve())
        self.assertEqual(seen["mode"], 0o700)
        self.assertFalse(Path(seen["script"]).exists(), "private snapshot is removed afterwards")
        # Oversized checks are unavailable (bounded read).
        (self.tmp / ".agents" / "hooks" / "checks" / "huge-check.py").write_bytes(b"#" * (256 * 1024 + 1))
        self.assertIsNone(mod._read_check_bytes("huge-check"))

    def test_aggregate_deadline_enforced_before_first_and_between_checks(self) -> None:
        import contextlib
        import importlib.util
        import io
        import types
        from unittest import mock

        spec = importlib.util.spec_from_file_location("ig_deadline", self.gate)
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        marker = self.tmp / "ran.marker"
        self._write_check("dl-one", f"import pathlib, sys\npathlib.Path({str(marker)!r}).open('a').write('x')\nsys.exit(0)\n")
        self._check_record("INC-0190", "one", "dl-one")
        incidents = mod.load_incidents()
        call = ("", ["docs/design/x.md"], incidents, "Write", {"file_path": "docs/design/x.md", "content": "x"})

        # Time already spent (e.g. post-image projection) exhausted the budget before the first check starts.
        ticks = iter([0.0, 15.5, 15.5, 15.5])
        with mock.patch.object(mod, "time", types.SimpleNamespace(monotonic=lambda: next(ticks))):
            err = io.StringIO()
            with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as ctx:
                mod.handle_pre_tool(*call)
        self.assertEqual(ctx.exception.code, 2)
        self.assertEqual(err.getvalue(), "[incident-gate] Blocked by incident gate [INC-0190] (pre_tool_check).\n")
        self.assertFalse(marker.exists())

        # Remaining budget is passed through as the subprocess timeout (min(5, remaining)).
        captured: dict = {}
        real_run = mod.subprocess.run

        def spy(cmd, **kw):
            captured["timeout"] = kw["timeout"]
            return real_run(cmd, **kw)

        ticks = iter([0.0, 12.0, 12.0, 12.0])
        with mock.patch.object(mod, "time", types.SimpleNamespace(monotonic=lambda: next(ticks))), mock.patch.object(mod.subprocess, "run", side_effect=spy):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as ctx:
                mod.handle_pre_tool(*call)
        self.assertEqual(ctx.exception.code, 0)
        self.assertEqual(captured["timeout"], 3.0)

    def _load_gate_module(self, name: str):
        import importlib.util

        spec = importlib.util.spec_from_file_location(name, self.gate)
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_append_projection_for_checks_and_protected_records(self) -> None:
        self._dump_check()
        target = self.tmp / "docs" / "design" / "x.md"
        target.parent.mkdir(parents=True)
        target.write_text("head\n", encoding="utf-8")
        call = {"tool_name": "Write", "tool_input": {"file_path": "docs/design/x.md", "content": "tail\n", "append": True}}
        self.assertEqual(self._post_image_sent(call), "head\ntail\n")
        call["tool_input"].pop("append")
        call["tool_input"]["Append"] = True
        self.assertEqual(self._post_image_sent(call), "head\ntail\n")
        # Absent file: append == content.
        new_call = {"tool_name": "Write", "tool_input": {"file_path": "docs/design/new.md", "content": "only\n", "append": True}}
        self.assertEqual(self._post_image_sent(new_call), "only\n")
        # Combined size over the cap -> null.
        target.write_text("a" * (1024 * 1024 - 2), encoding="utf-8")
        call["tool_input"]["content"] = "xyz"
        self.assertIsNone(self._post_image_sent(call))

        # Protected record: appending an enforcing predicate to a rule_only record is judged on the
        # combined text, not on the appended fragment alone.
        rule = "---\nid: INC-0195\nstatus: active\ntrigger_class: rule_only\n---\n\n# Rule\n"
        self._write_inc("INC-0195-append.md", rule)
        append_call = {"tool_name": "Write", "tool_input": {
            "file_path": ".agents/incidents/INC-0195-append.md", "content": "\nMore text.\n", "append": True}}
        self.assertEqual(self._run(append_call).returncode, 0)
        fragment_as_record = "---\nid: INC-0195\nstatus: active\ntrigger_class: pre_tool_command\nactivation_predicate:\n  token: 'git'\n---\n"
        broken = {"tool_name": "Write", "tool_input": {
            "file_path": ".agents/incidents/INC-0195-append.md", "content": fragment_as_record, "append": True}}
        res = self._run(broken)
        self.assertEqual(res.returncode, 0, "rule_only head keeps the combined record inert and valid")
        mod = self._load_gate_module("ig_append")
        projected = mod._project_incident_post_image(self.inc_dir / "INC-0195-append.md", broken["tool_input"], "Write")
        self.assertEqual(projected, rule + fragment_as_record)

    def test_oversize_replace_all_expansion_rejected_before_allocation(self) -> None:
        mod = self._load_gate_module("ig_expand")
        target = self.tmp / "grow.md"
        target.write_text("a" * 1000, encoding="utf-8")
        self.assertIsNone(
            mod._project_incident_post_image(target, {"old_string": "a", "new_string": "b" * 2000, "replace_all": True}, "Edit"),
        )
        import tracemalloc

        source = "a" * 100_000  # replace_all would expand this to 10,000,000 characters
        tracemalloc.start()
        try:
            result = mod._apply_one_edit(source, "a", "b" * 100, True)
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        self.assertIsNone(result)
        self.assertLess(peak, 1024 * 1024, "the expanded string must never be allocated")
        self.assertEqual(mod._apply_one_edit("aXa", "a", "bb", True), "bbXbb")
        # Sequential MultiEdit growth is also capped.
        edits = {"edits": [{"old_string": "a", "new_string": "aa", "replace_all": True}] * 11}
        self.assertIsNone(mod._project_incident_post_image(target, edits, "MultiEdit"))

    def test_check_read_uses_pinned_directory_walk(self) -> None:
        mod = self._load_gate_module("ig_dirfd")
        self._write_check("walk-check", "import sys\nsys.exit(0)\n")
        self.assertIsNotNone(mod._read_check_bytes("walk-check"))
        # Parent directory replaced by a symlink: `.agents/hooks` -> elsewhere (with a valid checks/ inside).
        other_root = self.tmp / "other-root"
        real_hooks = other_root / "real-hooks"
        (real_hooks / "checks").mkdir(parents=True)
        (real_hooks / "checks" / "walk-check.py").write_text("import sys\nsys.exit(0)\n", encoding="utf-8")
        (other_root / ".agents").mkdir()
        (other_root / ".agents" / "hooks").symlink_to(real_hooks)
        mod.ROOT = other_root
        self.assertIsNone(mod._read_check_bytes("walk-check"))
        # `.agents` itself a symlink.
        other2 = self.tmp / "other2"
        (other2 / "real-agents" / "hooks" / "checks").mkdir(parents=True)
        (other2 / "real-agents" / "hooks" / "checks" / "walk-check.py").write_text("x = 1\n", encoding="utf-8")
        (other2 / ".agents").symlink_to(other2 / "real-agents")
        mod.ROOT = other2
        self.assertIsNone(mod._read_check_bytes("walk-check"))
        # Leaf is a FIFO (not a regular file) -> unavailable without blocking.
        os.mkfifo(self.tmp / ".agents" / "hooks" / "checks" / "fifo-check.py")
        mod.ROOT = self.tmp.resolve()
        self.assertIsNone(mod._read_check_bytes("fifo-check"))

    def test_symlinked_hooks_parent_blocks_as_check_unavailable_end_to_end(self) -> None:
        # Run a gate whose vault has `.agents/hooks/checks` reachable only through a symlinked parent.
        self._write_check("parent-check", "import sys\nsys.exit(0)\n")
        self._check_record("INC-0196", "parent", "parent-check")
        checks = self.tmp / ".agents" / "hooks" / "checks"
        moved = self.tmp / "moved-checks-parent"
        moved.mkdir()
        checks.rename(moved / "checks")
        (self.tmp / ".agents" / "hooks" / "checks").symlink_to(moved / "checks")
        res = self._run(self._write_call("docs/design/x.md", "x"))
        self.assertEqual((res.returncode, res.stderr), (2, "[incident-gate] error [INC-0196] (check-unavailable).\n"))

    def test_dormant_when_no_records(self) -> None:
        res = self._run(self._write_call("docs/design/x.md", "x"))
        self.assertEqual((res.returncode, res.stderr), (0, ""))


if __name__ == "__main__":
    unittest.main()
