#!/usr/bin/env python3
"""Unit tests for goal-contract-gate.py: approved, session-bound contract FILE, never the transcript."""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HOOKS_DIR = Path(__file__).resolve().parent
GATE = HOOKS_DIR / "goal-contract-gate.py"
SESSION = "sess-1234"

CONTRACT_BODY = (
    "## Goal Contract\n\n"
    "- **Objective:** Fix bug\n"
    "- **Completion condition:** passes tests\n"
    "- **Evaluator:** python3 -B -m unittest discover -s .agents/hooks -p 'test_goal_contract_gate.py'\n"
    "- **Out of scope:** unrelated refactors\n"
    "- **Ultimate goal:** keep vault reliable\n"
)


def contract_text(
    session: str = SESSION,
    status: str = "approved",
    revision: str = "1",
    scope: tuple[str, ...] = ("scripts/", "docs/plans/", "AGENTS.md"),
    body: str = CONTRACT_BODY,
    owner_approval: str | None = None,
    review_gate: bool | None = None,
    max_review_rounds: str | None = None,
    review_contract: str | None = None,
) -> str:
    lines = ["---", f"session_id: {session}", f"revision: {revision}", f"status: {status}"]
    if owner_approval is not None:
        lines.append(f"owner_approval: {owner_approval}")
    if review_gate is not None:
        lines.append(f"review_gate: {'true' if review_gate else 'false'}")
    if max_review_rounds is not None:
        lines.append(f"max_review_rounds: {max_review_rounds}")
    if review_contract is not None:
        lines.append(f"review_contract: {review_contract}")
    lines.append("write_scope:")
    lines += [f"  - {item}" for item in scope]
    lines.append("---")
    return "\n".join(lines) + "\n\n" + body


class GateTestBase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name).resolve()
        self.contracts = self.root / ".agents" / "sessions" / "contracts"

    def tearDown(self):
        self.temp_dir.cleanup()

    def write_contract(self, text: str, session: str = SESSION) -> Path:
        self.contracts.mkdir(parents=True, exist_ok=True)
        path = self.contracts / f"{session}.md"
        path.write_text(text, encoding="utf-8")
        return path

    def run_gate(self, payload, raw: str | None = None) -> tuple[int, str]:
        env = dict(os.environ, CLAUDE_PROJECT_DIR=str(self.root))
        proc = subprocess.run(
            [sys.executable, str(GATE)],
            input=raw if raw is not None else json.dumps(payload),
            text=True,
            capture_output=True,
            cwd=self.root,
            env=env,
        )
        return proc.returncode, proc.stderr

    def edit(self, rel: str, session: str | None = SESSION) -> dict:
        payload = {"tool_name": "Edit", "tool_input": {"file_path": str(self.root / rel)}}
        if session is not None:
            payload["session_id"] = session
        return payload

    def bash(self, command: str, session: str | None = SESSION) -> dict:
        payload = {"tool_name": "Bash", "tool_input": {"command": command}}
        if session is not None:
            payload["session_id"] = session
        return payload


class TestContractAuthorization(GateTestBase):
    def test_ungated_and_exempt_paths_never_need_a_contract(self):
        for rel in (
            "work/notes.md",
            ".agents/telemetry/skill-usage.jsonl",
            ".agents/incidents/INC-0008-rule.md",
            ".agents/Incidents.md",
            ".agents/sessions/contracts/sess-1234.md",
        ):
            rc, stderr = self.run_gate(self.edit(rel, session=None))
            self.assertEqual(rc, 0, f"{rel}: {stderr}")

    def test_valid_contract_allows_in_scope_write_on_the_first_call(self):
        self.write_contract(contract_text())
        for rel in ("scripts/x.py", "docs/plans/new.md", "AGENTS.md"):
            rc, stderr = self.run_gate(self.edit(rel))
            self.assertEqual(rc, 0, f"{rel}: {stderr}")
        # Gated-surface detection folds case, but grants do not: a differently cased spelling
        # is gated yet outside the grant, which is the safe direction.
        self.assertEqual(self.run_gate(self.edit("agents.md"))[0], 2)

    def test_missing_contract_or_session_denies(self):
        rc, stderr = self.run_gate(self.edit("scripts/x.py"))
        self.assertEqual(rc, 2)
        self.assertIn("no approved Goal Contract recorded for session sess-1234", stderr)
        self.write_contract(contract_text())
        rc, stderr = self.run_gate(self.edit("scripts/x.py", session=None))
        self.assertEqual(rc, 2)
        self.assertIn("no usable session_id", stderr)
        rc, stderr = self.run_gate(self.edit("scripts/x.py", session="../escape"))
        self.assertEqual(rc, 2)
        self.assertIn("no usable session_id", stderr)

    def test_contract_of_another_session_does_not_authorize(self):
        self.write_contract(contract_text(session="other-session"), session="other-session")
        rc, stderr = self.run_gate(self.edit("scripts/x.py"))
        self.assertEqual(rc, 2)
        self.write_contract(contract_text(session="other-session"), session=SESSION)
        rc, stderr = self.run_gate(self.edit("scripts/x.py"))
        self.assertEqual(rc, 2)
        self.assertIn("does not match this session", stderr)

    def test_out_of_scope_target_denies_and_grants_are_exact(self):
        self.write_contract(contract_text(scope=("scripts/", "AGENTS.md")))
        for rel in ("docs/plans/new.md", "profiles/x.md", ".agents/hooks/x.py", "scope.md"):
            rc, stderr = self.run_gate(self.edit(rel))
            self.assertEqual(rc, 2, rel)
            self.assertIn("outside the approved write_scope", stderr)
        # A file grant covers that exact file only; a directory grant covers strict descendants.
        self.write_contract(contract_text(scope=("scripts/x.py", "docs/")))
        self.assertEqual(self.run_gate(self.edit("scripts/x.py"))[0], 0)
        self.assertEqual(self.run_gate(self.edit("scripts/y.py"))[0], 2)
        self.assertEqual(self.run_gate(self.edit("docs/a/b.md"))[0], 0)

    def test_unapproved_or_malformed_contracts_deny(self):
        cases = {
            "proposed status": contract_text(status="proposed"),
            "zero revision": contract_text(revision="0"),
            "text revision": contract_text(revision="two"),
            "empty scope": contract_text(scope=()),
            "missing label": contract_text(
                body=CONTRACT_BODY.replace(
                    "- **Evaluator:** python3 -B -m unittest discover -s .agents/hooks -p 'test_goal_contract_gate.py'\n",
                    "",
                )
            ),
            "wrong heading": contract_text(body=CONTRACT_BODY.replace("## Goal Contract", "## Amended Goal Contract")),
            "no frontmatter": CONTRACT_BODY,
            "unclosed frontmatter": "---\nsession_id: sess-1234\nstatus: approved\n",
            "duplicate key": contract_text().replace("status: approved", "status: approved\nstatus: approved"),
            "parent traversal grant": contract_text(scope=("../scripts/",)),
            "absolute grant": contract_text(scope=("/scripts/",)),
        }
        for label, text in cases.items():
            with self.subTest(label):
                self.write_contract(text)
                rc, _ = self.run_gate(self.edit("scripts/x.py"))
                self.assertEqual(rc, 2, label)

    def test_symlinked_contract_denies(self):
        real = self.root / "elsewhere.md"
        real.write_text(contract_text(), encoding="utf-8")
        self.contracts.mkdir(parents=True, exist_ok=True)
        (self.contracts / f"{SESSION}.md").symlink_to(real)
        rc, stderr = self.run_gate(self.edit("scripts/x.py"))
        self.assertEqual(rc, 2)
        self.assertIn("not a symlink", stderr)

    def test_cd_rebases_targets_into_scope_checks(self):
        self.write_contract(contract_text(scope=("scripts/",)))
        self.assertEqual(self.run_gate(self.bash("cd scripts && sed -i '' s/a/b/ tool.py"))[0], 0)
        rc, stderr = self.run_gate(self.bash("cd docs && echo x > plans/a.md"))
        self.assertEqual(rc, 2)
        self.assertIn("docs/plans/a.md", stderr)
        # Leaving the vault for the home directory makes later relative targets non-vault paths.
        self.assertEqual(self.run_gate(self.bash("cd ~ && echo x > scripts/a.py"))[0], 0)
        # A cd that lands back in the vault, or cannot be resolved, never skips the gate.
        for cmd in (
            'cd "$CLAUDE_PROJECT_DIR" && echo x > AGENTS.md',
            'cd "$CLAUDE_PROJECT_DIR/docs" && echo x > plans/a.md',
            "cd $PWD && echo x > AGENTS.md",
            f"cd {self.root} && echo x > AGENTS.md",
            'cd "$SOME_UNSET_DIR" && echo x > AGENTS.md',
            "cd `pwd` && echo x > AGENTS.md",
            "false && cd ~; echo x > AGENTS.md",
            "cd /nonexistent-dir || echo x > AGENTS.md",
            "cd ~ | true; echo x > AGENTS.md",
            "(cd ~); echo x > AGENTS.md",
        ):
            with self.subTest(cmd):
                rc, stderr = self.run_gate(self.bash(cmd))
                self.assertEqual(rc, 2, f"{cmd}: {stderr}")
                self.assertTrue("AGENTS.md" in stderr or "docs/plans/a.md" in stderr, stderr)

    def test_cd_tilde_into_vault_and_absolute_vault_aliases_are_gated(self):
        # M1: cd ~/vault/docs when vault lives inside HOME must still gate relative writes.
        fake_home = self.root.parent
        vault_name = self.root.name
        env = dict(os.environ, CLAUDE_PROJECT_DIR=str(self.root), HOME=str(fake_home))
        self.write_contract(contract_text(scope=("scripts/",)))
        proc_tilde = subprocess.run(
            [sys.executable, str(GATE)],
            input=json.dumps(self.bash(f"cd ~/{vault_name}/docs && printf x > plans/a.md")),
            text=True,
            capture_output=True,
            cwd=self.root,
            env=env,
        )
        self.assertEqual(proc_tilde.returncode, 2, proc_tilde.stderr)
        self.assertIn("docs/plans/a.md", proc_tilde.stderr)

        # M2: symlinked vault root alias and macOS /System/Volumes/Data firmlink alias must gate.
        alias_dir = tempfile.TemporaryDirectory()
        self.addCleanup(alias_dir.cleanup)
        vault_link = Path(alias_dir.name) / "v-link"
        vault_link.symlink_to(self.root, target_is_directory=True)
        for alias_target in (
            str(vault_link / "docs" / "plans" / "a.md"),
            "/System/Volumes/Data" + str(self.root / "docs" / "plans" / "a.md"),
        ):
            with self.subTest(alias_target=alias_target):
                rc, stderr = self.run_gate({
                    "tool_name": "Edit",
                    "session_id": SESSION,
                    "tool_input": {"file_path": alias_target},
                })
                self.assertEqual(rc, 2, f"{alias_target}: {stderr}")
                self.assertIn("docs/plans/a.md", stderr)
                rc_sh, stderr_sh = self.run_gate(self.bash(f"echo x > {alias_target}"))
                self.assertEqual(rc_sh, 2, f"bash {alias_target}: {stderr_sh}")
                self.assertIn("docs/plans/a.md", stderr_sh)

    def test_symlinked_target_is_gated_by_its_real_path(self):
        self.write_contract(contract_text(scope=("docs/",)))
        (self.root / "scripts").mkdir()
        (self.root / "scripts" / "x.py").write_text("x", encoding="utf-8")
        (self.root / "work").mkdir()
        (self.root / "work" / "g").symlink_to(self.root / "scripts" / "x.py")
        rc, stderr = self.run_gate(self.edit("work/g"))
        self.assertEqual(rc, 2)
        self.assertIn("scripts/x.py", stderr)

    def test_fallback_session_ids_never_bind_a_contract(self):
        for sid in ("unknown", "UNKNOWN", "none", "default"):
            with self.subTest(sid):
                self.write_contract(contract_text(session=sid), session=sid)
                rc, stderr = self.run_gate(self.edit("scripts/x.py", session=sid))
                self.assertEqual(rc, 2)
                self.assertIn("no usable session_id", stderr)

    def test_grants_are_case_sensitive(self):
        self.write_contract(contract_text(scope=("scripts/",)))
        self.assertEqual(self.run_gate(self.edit("scripts/x.py"))[0], 0)
        self.assertEqual(self.run_gate(self.edit("Scripts/x.py"))[0], 2)

    def test_notebook_edits_are_gated(self):
        payload = {"tool_name": "NotebookEdit", "session_id": SESSION,
                   "tool_input": {"notebook_path": str(self.root / "scripts" / "n.ipynb")}}
        self.assertEqual(self.run_gate(payload)[0], 2)
        self.write_contract(contract_text(scope=("scripts/",)))
        self.assertEqual(self.run_gate(payload)[0], 0)

    def test_yaml_flow_list_write_scope_is_accepted(self):
        text = contract_text().replace(
            "write_scope:\n  - scripts/\n  - docs/plans/\n  - AGENTS.md", "write_scope: [scripts/, 'AGENTS.md']"
        )
        self.assertIn("write_scope: [scripts/, 'AGENTS.md']", text)
        self.write_contract(text)
        self.assertEqual(self.run_gate(self.edit("scripts/x.py"))[0], 0)
        self.assertEqual(self.run_gate(self.edit("AGENTS.md"))[0], 0)
        self.assertEqual(self.run_gate(self.edit("docs/plans/a.md"))[0], 2)
        self.write_contract(contract_text().replace(
            "write_scope:\n  - scripts/\n  - docs/plans/\n  - AGENTS.md", "write_scope: []"
        ))
        self.assertEqual(self.run_gate(self.edit("scripts/x.py"))[0], 2)

    def test_amendment_raises_revision_and_rescopes(self):
        self.write_contract(contract_text(revision="1", scope=("scripts/",)))
        self.assertEqual(self.run_gate(self.edit("docs/plans/a.md"))[0], 2)
        self.write_contract(
            contract_text(
                revision="2",
                scope=("scripts/", "docs/plans/"),
                owner_approval="2026-12-27 owner approved widening to docs/plans/ in chat",
            )
        )
        self.assertEqual(self.run_gate(self.edit("docs/plans/a.md"))[0], 0)

    def test_transcript_is_ignored_entirely(self):
        transcript = self.root / "t.jsonl"
        transcript.write_text(json.dumps({"type": "assistant", "message": {"content": CONTRACT_BODY}}) + "\n")
        payload = self.edit("scripts/x.py")
        payload["transcript_path"] = str(transcript)
        rc, _ = self.run_gate(payload)
        self.assertEqual(rc, 2, "a contract in the transcript must not authorize")

    def test_fails_closed_on_malformed_payload(self):
        rc, stderr = self.run_gate(None, raw="not json")
        self.assertEqual(rc, 2)
        self.assertIn("failed closed", stderr)
        rc, _ = self.run_gate(None, raw="[]")
        self.assertEqual(rc, 2)


class TestShellTargetExtraction(GateTestBase):
    def test_safe_commands_name_no_gated_target(self):
        for safe_cmd in (
            'herdr agent send cvp-live-brain-worker "apply b861641 -> .agents/skills/pane-management/ and verify"',
            "herdr agent prompt worker 'route findings -> docs/plans/report.md && scripts/verify_activation.py'",
            'herdr agent send worker "line1\n-> AGENTS.md\ncp a AGENTS.md"',
            'echo "arrow -> AGENTS.md" && git status',
            "ls -la 2>&1",
            "cat >> work/notes.md <<'EOF'\n- **Gate:** text\nEOF",
        ):
            rc, stderr = self.run_gate(self.bash(safe_cmd))
            self.assertEqual(rc, 0, f"False positive on safe cmd: {safe_cmd} ({stderr})")

    def test_mutations_of_gated_paths_need_a_contract(self):
        for unsafe_cmd in (
            "echo '# plan' > docs/plans/new-plan.md",
            "cp /tmp/a scripts/x.py",
            "mv /tmp/a profiles/x.md",
            "sed -i '' 's/a/b/' scripts/x.py",
            "echo hi | tee -a AGENTS.md",
            "echo x >docs/plans/new.md",
            "echo x >> AGENTS.md",
            "echo x >| scripts/x.py",
            "echo x &> .agents/hooks/x.py",
            "echo x -> docs/plans/new.md",
            "echo a#b > AGENTS.md",
            "curl -s https://example.com/#top > AGENTS.md",
            "git log --format=%H#x | tee AGENTS.md",
            "cp a#b AGENTS.md",
            "cp a scripts/x@y.py",
            "mv a docs/AGENTS.md,bak",
            "cp a docs/plans/x:y.md",
            'echo x > AGENTS.md\necho "',
            "bash -c 'echo x > AGENTS.md'",
            'sh -lc "cp a AGENTS.md"',
            "eval 'echo x > AGENTS.md'",
            "true\ncp a AGENTS.md",
            "git status\nmv a scripts/x.py",
            "cd docs\ntee AGENTS.md",
            "echo ok\nrm AGENTS.md",
            "x=1\ntouch docs/plans/a.md",
            "echo hi\nsed -i '' s/a/b/ AGENTS.md",
            "echo a\nbash -c 'echo x > AGENTS.md'",
            "true;\n\ncp a AGENTS.md",
            "(echo x)>AGENTS.md",
            "echo $(date)>AGENTS.md",
            "true\n>AGENTS.md",
            "true;>AGENTS.md",
            "x&&>AGENTS.md",
            "(cp a AGENTS.md)",
            "cat <<'EOF' | bash\ncp a AGENTS.md\nEOF",
            "cat '<<EOF'\ncp a AGENTS.md\nEOF",
            # Heredoc bodies are scanned (no heredoc parser): a body line naming a gated target
            # needs a contract, which is the conservative direction.
            "cat >> work/notes.md <<'EOF'\nrm scripts/a.py\nEOF",
            # The working directory carries across segments.
            "cd scripts && sed -i '' s/a/b/ tool.py",
            "cd docs/plans; echo x > new.md",
            "cd .agents && echo x > hooks/x.py",
        ):
            rc, stderr = self.run_gate(self.bash(unsafe_cmd))
            self.assertEqual(rc, 2, f"Expected block on cmd: {unsafe_cmd}")
            self.assertIn("Goal Contract gate", stderr)

    def test_extracted_operands_keep_non_word_characters(self):
        spec = importlib.util.spec_from_file_location("goal_contract_gate_mod", GATE)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertEqual(mod._extract_shell_targets("mv a AGENTS.md,bak"), ["AGENTS.md,bak"])
        self.assertEqual(mod._extract_shell_targets("cp a scripts/x@y+1:2.py"), ["scripts/x@y+1:2.py"])


class TestControl1DeterministicEvaluator(GateTestBase):
    def _body_with(self, evaluator: str, completion: str = "passes tests") -> str:
        return (
            "## Goal Contract\n\n"
            "- **Objective:** Fix bug\n"
            f"- **Completion condition:** {completion}\n"
            f"- **Evaluator:** {evaluator}\n"
            "- **Out of scope:** unrelated refactors\n"
            "- **Ultimate goal:** keep vault reliable\n"
        )

    def test_positive_runnable_evaluators_and_prose_counterexamples_allow(self):
        (self.root / "docs" / "design").mkdir(parents=True)
        (self.root / "docs" / "design" / "spec.md").write_text("# Spec\n", encoding="utf-8")
        cases = (
            ("pytest", "passes tests", {}),
            ('test "$rc" = 0', "passes tests", {}),
            ('test "$rc" != 0', "passes tests", {}),
            ('[ "$rc" = 0 ]', "passes tests", {}),
            ('[ "$rc" != 0 ]', "passes tests", {}),
            ("python3 -B scripts/reviewer.py", "All tests for scripts/reviewer.py pass", {}),
            ("python3 -B -m unittest 2>&1", "The reviewer parser tests pass", {}),
            ("python3 -B scripts/check.py >/dev/null 2>&1", "passes tests", {}),
            ("python3 -B scripts/check.py | tail -20", "passes tests", {}),
            ("python3 -B scripts/check.py | head -n 5", "passes tests", {}),
            ("python3 -B scripts/check.py | tee log", "passes tests", {}),
            ("mytool --verify docs/", "passes tests", {}),
            ("`script` — `pytest -q tests/`", "passes tests", {}),
            # Opus R1 MED-1 + LOW-1 positive controls
            ("tsc --noEmit", "passes tests", {}),
            ("ruff check src", "passes tests", {}),
            ("swift test", "passes tests", {}),
            ("mvn test", "passes tests", {}),
            ("gradle test", "passes tests", {}),
            ("dotnet test", "passes tests", {}),
            ("npx vitest run", "passes tests", {}),
            ("npx playwright test", "passes tests", {}),
            ("bun test", "passes tests", {}),
            ("uv run pytest", "passes tests", {}),
            ("deno test", "passes tests", {}),
            ("cd work/build/app && npm test", "passes tests", {}),
            ("pnpm -C work/build/app test", "passes tests", {}),
            ("npm --prefix work/build/app test", "passes tests", {}),
            ("yarn workspace web test", "passes tests", {}),
            ("git --no-pager diff --exit-code", "passes tests", {}),
            ("node app.js", "passes tests", {}),
            (
                "python3 -B -m unittest discover -s .agents/hooks -p 'test_goal_contract_gate.py'",
                "unit tests pass; REVIEW_VERDICT: audit panel PASS (0 HIGH, 0 MED)",
                {"review_gate": True, "max_review_rounds": "3", "review_contract": "docs/design/spec.md"},
            ),
        )
        for evaluator, completion, extra in cases:
            with self.subTest(evaluator=evaluator, completion=completion):
                self.write_contract(
                    contract_text(scope=("scripts/",), body=self._body_with(evaluator, completion), **extra)
                )
                rc, stderr = self.run_gate(self.edit("scripts/x.py"))
                self.assertEqual(rc, 0, f"{evaluator}: {stderr}")

    def test_non_command_prose_multiline_dangling_and_path_evaluators_deny(self):
        bad_evaluators = (
            "git is clean",
            "all good, make sure",
            "`.agents/hooks/test_foo.py`",
            "/bin/bash is installed",
            "/usr/bin/python3 is installed",
            "pytest\nnot a command",
            "pytest &&",
            "&& pytest",
            "pytest ; ; true",
            "pytest;;true",
            "pytest &&&& true",
            "See scripts/check.py",
            "redteam PASS (0 HIGH, 0 MED)",
            "tanpa debt",
            "unittest",
            "test passes",
            "x",
            # Opus R1 LOW-1 trailing sentence period & standalone cd
            "node is installed.",
            "grep finds nothing.",
            "diff is empty.",
            "cd work/build/app",
        )
        for evaluator in bad_evaluators:
            with self.subTest(evaluator=evaluator):
                self.write_contract(contract_text(scope=("scripts/",), body=self._body_with(evaluator)))
                rc, stderr = self.run_gate(self.edit("scripts/x.py"))
                self.assertEqual(rc, 2, f"Expected deny on evaluator {evaluator!r}")
                self.assertIn("runnable command", stderr)

    def test_unbounded_or_unsafe_review_gate_denies(self):
        (self.root / "docs" / "design").mkdir(parents=True)
        real_spec = self.root / "docs" / "design" / "spec.md"
        real_spec.write_text("# Spec\n", encoding="utf-8")

        outside_dir = tempfile.TemporaryDirectory()
        self.addCleanup(outside_dir.cleanup)
        outside_file = Path(outside_dir.name) / "outside.md"
        outside_file.write_text("# Outside\n", encoding="utf-8")

        sym_file = self.root / "docs" / "design" / "sym-spec.md"
        sym_file.symlink_to(outside_file)
        sym_parent = self.root / "docs" / "symdir"
        sym_parent.symlink_to(Path(outside_dir.name), target_is_directory=True)

        bad_cases = (
            ("review_gate missing both", "passes tests", {"review_gate": True}, "max_review_rounds"),
            (
                "review_gate missing review_contract",
                "passes tests",
                {"review_gate": True, "max_review_rounds": "3"},
                "review_contract",
            ),
            (
                "REVIEW_VERDICT missing bounds",
                "REVIEW_VERDICT: audit panel PASS",
                {},
                "max_review_rounds",
            ),
            (
                "partial max_review_rounds only",
                "passes tests",
                {"max_review_rounds": "3"},
                "review_contract",
            ),
            (
                "partial review_contract only",
                "passes tests",
                {"review_contract": "docs/design/spec.md"},
                "max_review_rounds",
            ),
            (
                "zero max_review_rounds",
                "passes tests",
                {"review_gate": True, "max_review_rounds": "0", "review_contract": "docs/design/spec.md"},
                "max_review_rounds",
            ),
            (
                "missing review_contract file",
                "passes tests",
                {"review_gate": True, "max_review_rounds": "3", "review_contract": "docs/design/missing.md"},
                "review_contract",
            ),
            (
                "traversal review_contract",
                "passes tests",
                {"review_gate": True, "max_review_rounds": "3", "review_contract": "../outside.md"},
                "review_contract",
            ),
            (
                "symlinked review_contract file",
                "passes tests",
                {"review_gate": True, "max_review_rounds": "3", "review_contract": "docs/design/sym-spec.md"},
                "review_contract",
            ),
            (
                "symlinked review_contract parent dir",
                "passes tests",
                {"review_gate": True, "max_review_rounds": "3", "review_contract": "docs/symdir/outside.md"},
                "review_contract",
            ),
        )
        for label, completion, extra, expected_msg in bad_cases:
            with self.subTest(label=label):
                self.write_contract(
                    contract_text(scope=("scripts/",), body=self._body_with("pytest", completion), **extra)
                )
                rc, stderr = self.run_gate(self.edit("scripts/x.py"))
                self.assertEqual(rc, 2, f"{label}: expected exit 2, got {rc} ({stderr})")
                self.assertIn(expected_msg, stderr)


class TestControl2ContractTampering(GateTestBase):
    def _contract_rel(self, session: str = SESSION) -> str:
        return f".agents/sessions/contracts/{session}.md"

    def test_valid_revision_widening_narrowing_and_readonly_cp_allow(self):
        cpath = self.write_contract(contract_text(revision="1", scope=("scripts/",)))
        widened = contract_text(
            revision="2",
            scope=("scripts/", "docs/plans/"),
            owner_approval="2026-12-27 owner approved widening to docs/plans/ in chat",
        )
        rc, stderr = self.run_gate({
            "tool_name": "Write",
            "session_id": SESSION,
            "tool_input": {"file_path": str(cpath), "content": widened},
        })
        self.assertEqual(rc, 0, stderr)
        cpath.write_text(widened, encoding="utf-8")

        # Narrowing at same revision while keeping owner_approval stays allowed
        narrowed = contract_text(
            revision="2",
            scope=("scripts/x.py",),
            owner_approval="2026-12-27 owner approved widening to docs/plans/ in chat",
        )
        rc, stderr = self.run_gate({
            "tool_name": "Write",
            "session_id": SESSION,
            "tool_input": {"file_path": str(cpath), "content": narrowed},
        })
        self.assertEqual(rc, 0, stderr)

        # Ordered MultiEdit valid widening from rev 2 -> rev 3 with fresh owner_approval
        rc, stderr = self.run_gate({
            "tool_name": "MultiEdit",
            "session_id": SESSION,
            "tool_input": {
                "file_path": str(cpath),
                "edits": [
                    {"old_string": "revision: 2", "new_string": "revision: 3"},
                    {
                        "old_string": "owner_approval: 2026-12-27 owner approved widening to docs/plans/ in chat",
                        "new_string": "owner_approval: 2026-12-27 owner approved adding AGENTS.md in chat",
                    },
                    {"old_string": "  - docs/plans/", "new_string": "  - docs/plans/\n  - AGENTS.md"},
                ],
            },
        })
        self.assertEqual(rc, 0, stderr)

        # Read-only copy FROM contract to unrelated path stays allowed
        rc, stderr = self.run_gate(self.bash(f"cp {self._contract_rel()} work/tmp.md"))
        self.assertEqual(rc, 0, stderr)

        # Opus R1 LOW-3: moving an unrelated file INTO an ancestor directory is not a contract mutation
        rc, stderr = self.run_gate(self.bash("mv notes.md .agents/"))
        self.assertEqual(rc, 0, stderr)

        # Opus R2 HIGH-1 negative controls: non-contract globs stay allowed
        rc, stderr = self.run_gate(self.bash("rm -f .agents/sessions/runs/*.json"))
        self.assertEqual(rc, 0, stderr)
        rc, stderr = self.run_gate(self.bash("sed -i '' 's/a/b/' scripts/*.py"))
        self.assertEqual(rc, 0, stderr)

    def test_mixed_payload_allowed_contract_op_still_gates_ordinary_target(self):
        """Regression guard (Opus L5): allowed read-only cp from contract + unauthorized gated target stays denied."""
        self.write_contract(contract_text(revision="1", scope=("docs/",)))
        rc, stderr = self.run_gate(
            self.bash(f"cp {self._contract_rel()} work/tmp.md && echo x > scripts/x.py")
        )
        self.assertEqual(rc, 2)
        self.assertIn("outside the approved write_scope", stderr)

    def test_mixed_payload_forbidden_contract_mutation_with_authorized_gated_target_denies(self):
        """Baseline RED -> post-fix GREEN (Opus L5): authorized gated target must not mask forbidden contract rm."""
        self.write_contract(contract_text(revision="1", scope=("scripts/",)))
        rc, stderr = self.run_gate(
            self.bash(f"echo x > scripts/x.py && rm {self._contract_rel()}")
        )
        self.assertEqual(rc, 2)
        self.assertIn("Goal Contract", stderr)

    def test_revision_gt_1_missing_or_placeholder_owner_approval_denies(self):
        for approval in (None, "none", "self", "approved", "short"):
            with self.subTest(approval=approval):
                self.write_contract(
                    contract_text(revision="2", scope=("scripts/",), owner_approval=approval)
                )
                rc, stderr = self.run_gate(self.edit("scripts/x.py"))
                self.assertEqual(rc, 2, f"Expected deny for owner_approval={approval!r}")
                self.assertIn("owner_approval", stderr)

    def test_silent_widening_reused_approval_rollback_malformed_and_ambiguous_edit_deny(self):
        cpath = self.write_contract(contract_text(revision="1", scope=("scripts/",)))

        # Silent widening at same revision: 1 via Write
        widened_same_rev = contract_text(revision="1", scope=("scripts/", "docs/plans/"))
        rc, _ = self.run_gate({
            "tool_name": "Write",
            "session_id": SESSION,
            "tool_input": {"file_path": str(cpath), "content": widened_same_rev},
        })
        self.assertEqual(rc, 2, "silent widening via Write must deny")

        # Silent widening at same revision: 1 via Edit
        rc, _ = self.run_gate({
            "tool_name": "Edit",
            "session_id": SESSION,
            "tool_input": {
                "file_path": str(cpath),
                "old_string": "  - scripts/",
                "new_string": "  - scripts/\n  - docs/plans/",
            },
        })
        self.assertEqual(rc, 2, "silent widening via Edit must deny")

        # Silent widening at same revision: 1 via MultiEdit
        rc, _ = self.run_gate({
            "tool_name": "MultiEdit",
            "session_id": SESSION,
            "tool_input": {
                "file_path": str(cpath),
                "edits": [{"old_string": "  - scripts/", "new_string": "  - scripts/\n  - docs/plans/"}],
            },
        })
        self.assertEqual(rc, 2, "silent widening via MultiEdit must deny")

        # Ambiguous Edit (duplicate old_string without replace_all)
        dup_contract = contract_text(revision="1", scope=("scripts/",)) + "\nFix bug\n"
        cpath.write_text(dup_contract, encoding="utf-8")
        rc, _ = self.run_gate({
            "tool_name": "Edit",
            "session_id": SESSION,
            "tool_input": {"file_path": str(cpath), "old_string": "Fix bug", "new_string": "Fix other"},
        })
        self.assertEqual(rc, 2, "ambiguous Edit on existing contract must deny")

        # Revision 3 widening reusing revision 2's owner_approval
        rev2 = contract_text(
            revision="2",
            scope=("scripts/", "docs/plans/"),
            owner_approval="2026-12-27 owner approved docs/plans/ in chat",
        )
        cpath.write_text(rev2, encoding="utf-8")
        rev3_reused = contract_text(
            revision="3",
            scope=("scripts/", "docs/plans/", "profiles/"),
            owner_approval="2026-12-27 owner approved docs/plans/ in chat",
        )
        rc, _ = self.run_gate({
            "tool_name": "Write",
            "session_id": SESSION,
            "tool_input": {"file_path": str(cpath), "content": rev3_reused},
        })
        self.assertEqual(rc, 2, "reused owner_approval on revision 3 widening must deny")

        # Revision rollback (revision 2 -> 1 stripping owner_approval)
        rollback = contract_text(revision="1", scope=("scripts/",))
        rc, stderr = self.run_gate({
            "tool_name": "Write",
            "session_id": SESSION,
            "tool_input": {"file_path": str(cpath), "content": rollback},
        })
        self.assertEqual(rc, 2, "revision rollback must deny")
        self.assertIn("decrease", stderr)

        # Malformed-old overwrite smuggling wider scope at revision 1
        cpath.write_text("---\nbroken yaml without close\n", encoding="utf-8")
        rc, stderr = self.run_gate({
            "tool_name": "Write",
            "session_id": SESSION,
            "tool_input": {"file_path": str(cpath), "content": contract_text(revision="1", scope=("scripts/", "docs/"))},
        })
        self.assertEqual(rc, 2, "malformed-old overwrite must fail closed")
        self.assertIn("malformed", stderr)

    def test_bash_contract_and_ancestor_mutations_deny(self):
        self.write_contract(contract_text(revision="1", scope=("scripts/",)))
        rel = self._contract_rel()
        bad_cmds = (
            f"mv {rel} work/moved.md",
            f"mv work/other.md {rel}",
            f"rm {rel}",
            f"cp work/other.md {rel}",
            f"cp /tmp/{SESSION}.md .agents/sessions/contracts/",
            f"cp -t .agents/sessions/contracts /tmp/{SESSION}.md",
            f"install /tmp/{SESSION}.md .agents/sessions/contracts/",
            f"ln -s {rel} work/alias.md",
            f"ln -s work/other.md {rel}",
            f"echo hacked > {rel}",
            "mv .agents/sessions work/moved-sessions",
            "rm -rf .agents/sessions",
            "rm -rf .agents/sessions/contracts",
            # Opus R1 HIGH-1: glob/brace operands targeting existing contracts must fail closed
            "rm -f .agents/sessions/contracts/*.md",
            "sed -i '' 's/scripts\\//profiles\\//' .agents/sessions/contracts/*.md",
            "perl -pi -e 's/scripts/profiles/' .agents/sessions/contracts/sid?.md",
            "mv .agents/sessions/contracts/sid1.md{,.bak}",
            # Opus R2 HIGH-1 residual: ancestor/intermediate glob/brace operands must fail closed
            "rm -rf .agents/sessions/*",
            "rm -rf .agents/*",
            "rm -rf .agents/sessions/contr*",
            "rm -rf .agents/{sessions,x}",
            "rm -rf .AGENTS/Sessions/*",
            "rm .agents/*/contracts/sid1.md",
            "mv .agents/sessions/c* /tmp/",
            "sed -i '' 's/a/b/' .agents/sessions/contr*/sid1.md",
            "perl -pi -e 's/a/b/' .agents/sess*/contracts/sid1.md",
            "echo x > .agents/sessions/contr*/sid1.md",
            "tee .agents/s*/contracts/sid1.md </dev/null",
        )
        for cmd in bad_cmds:
            with self.subTest(cmd=cmd):
                rc, stderr = self.run_gate(self.bash(cmd))
                self.assertEqual(rc, 2, f"Expected deny on bash cmd: {cmd}")
                self.assertIn("Goal Contract", stderr)

    def test_translated_antigravity_adapter_contract_tampering_denies(self):
        """Directly verify antigravity-adapter.py canonical Edit/edits[]/append payloads against existing contract."""
        cpath = self.write_contract(contract_text(revision="1", scope=("scripts/",)))

        # Translated edit_file: lowercase target/replacement + empty content
        rc, stderr = self.run_gate({
            "tool_name": "Edit",
            "session_id": SESSION,
            "tool_input": {
                "file_path": str(cpath),
                "target": "  - scripts/",
                "replacement": "  - scripts/\n  - docs/",
                "content": "",
            },
        })
        self.assertEqual(rc, 2, f"translated edit_file widening must deny: {stderr}")
        self.assertIn("Goal Contract", stderr)

        # Translated multi_replace_file_content: edits[] + empty content
        rc, stderr = self.run_gate({
            "tool_name": "Edit",
            "session_id": SESSION,
            "tool_input": {
                "file_path": str(cpath),
                "edits": [{"target": "  - scripts/", "replacement": "  - scripts/\n  - docs/"}],
                "content": "",
            },
        })
        self.assertEqual(rc, 2, f"translated edits[] widening must deny: {stderr}")
        self.assertIn("Goal Contract", stderr)

        # Translated write_file with append: true
        rc, stderr = self.run_gate({
            "tool_name": "Write",
            "session_id": SESSION,
            "tool_input": {"file_path": str(cpath), "content": "\nextra\n", "append": True},
        })
        self.assertEqual(rc, 2, f"append: true on existing contract must deny: {stderr}")
        self.assertIn("append", stderr)


if __name__ == "__main__":
    unittest.main()
