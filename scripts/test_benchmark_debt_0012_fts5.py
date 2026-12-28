#!/usr/bin/env python3
"""Contract test suite for scripts/benchmark_debt_0012_fts5.py (DEBT-0012 Task 5)."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import benchmark_debt_0012_fts5 as bench  # noqa: E402


def _make_valid_transcript(
    question_id: str,
    condition: str,
    *,
    cited_anchors: list[str],
    provider_input_tokens: int | str = 1000,
    tool_calls: int = 4,
    wall_clock_seconds: float = 0.25,
    uncited_claims: list[str] | None = None,
    access_violations: list[str] | None = None,
    authority_claims: list[dict[str, object]] | None = None,
    model_id: str = bench.PROTOCOL_MODEL_ID,
    harness: str = bench.PROTOCOL_HARNESS,
    mandatory_instructions: list[str] | None = None,
    context_window_limit: int = bench.PROTOCOL_CONTEXT_WINDOW,
    answer_correct: bool = True,
) -> dict[str, object]:
    return {
        "question_id": question_id,
        "condition": condition,
        "model_id": model_id,
        "harness": harness,
        "mandatory_instructions": list(
            mandatory_instructions
            if mandatory_instructions is not None
            else bench.PROTOCOL_MANDATORY_INSTRUCTIONS
        ),
        "context_window_limit": context_window_limit,
        "response_text": f"Grounded answer for {question_id} under {condition}.",
        "cited_anchors": list(cited_anchors),
        "provider_input_tokens": provider_input_tokens,
        "tool_calls": tool_calls,
        "wall_clock_seconds": wall_clock_seconds,
        "answer_correct": answer_correct,
        "uncited_claims": list(uncited_claims or []),
        "access_violations": list(access_violations or []),
        "authority_claims": list(authority_claims or []),
    }


def _populate_transcript_tree(base: Path, overrides: dict[tuple[str, str], dict[str, object]] | None = None) -> None:
    overrides = overrides or {}
    for cond in bench.CONDITIONS:
        cdir = base / cond
        cdir.mkdir(parents=True, exist_ok=True)
        for q in bench.QUESTION_SUITE:
            qid = str(q["id"])
            req = list(q["mandatory_citations"])
            default_tokens = 2000 if cond == "condition_1_plain_text" else 1400
            default_tools = 6 if cond == "condition_1_plain_text" else 3
            rec = _make_valid_transcript(
                qid,
                cond,
                cited_anchors=req,
                provider_input_tokens=default_tokens,
                tool_calls=default_tools,
            )
            if (cond, qid) in overrides:
                rec.update(overrides[(cond, qid)])
            (cdir / f"{qid}.json").write_text(json.dumps(rec, indent=2) + "\n", encoding="utf-8")


class TestBenchmarkDebt0012Fts5(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="test-bench-d12-"))

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_invariant_1_standalone_gate_blocks_condition_4_on_c2_or_c3_failure(self) -> None:
        # When Condition 3 misses a mandatory citation (fails standalone), Condition 4 MUST be blocked fail-closed.
        q0_id = str(bench.QUESTION_SUITE[0]["id"])
        tdir = self.tmp / "runs_c3_fail"
        _populate_transcript_tree(tdir, overrides={("condition_3_fts5_only", q0_id): {"cited_anchors": []}})
        scored = bench.score_transcripts(tdir)
        self.assertEqual(scored["conditions"]["condition_3_fts5_only"]["verdict"], "REJECTED")
        self.assertEqual(scored["conditions"]["condition_4_combined"]["verdict"], "BLOCKED_STANDALONE_GATE")
        self.assertFalse(scored["conditions"]["condition_4_combined"]["standalone_gate_passed"])

        # Same if Condition 2 fails standalone
        tdir2 = self.tmp / "runs_c2_fail"
        _populate_transcript_tree(tdir2, overrides={("condition_2_ontology_only", q0_id): {"uncited_claims": ["unsupported claim"]}})
        scored2 = bench.score_transcripts(tdir2)
        self.assertEqual(scored2["conditions"]["condition_2_ontology_only"]["verdict"], "REJECTED")
        self.assertEqual(scored2["conditions"]["condition_4_combined"]["verdict"], "BLOCKED_STANDALONE_GATE")

    def test_invariant_2_identical_answering_protocol_and_required_fields_guard(self) -> None:
        q0_id = str(bench.QUESTION_SUITE[0]["id"])
        for field, bad_val in (
            ("model_id", "different/model:low"),
            ("harness", "other-harness"),
            ("mandatory_instructions", ["AGENTS.md"]),
            ("context_window_limit", 128000),
        ):
            with self.subTest(mismatch_field=field):
                tdir = self.tmp / f"mismatch_{field}"
                _populate_transcript_tree(tdir, overrides={("condition_3_fts5_only", q0_id): {field: bad_val}})
                with self.assertRaisesRegex(ValueError, "protocol"):
                    bench.score_transcripts(tdir)

        for missing_field in (
            "response_text",
            "cited_anchors",
            "provider_input_tokens",
            "tool_calls",
            "wall_clock_seconds",
            "authority_claims",
        ):
            with self.subTest(missing_field=missing_field):
                tdir = self.tmp / f"missing_{missing_field}"
                _populate_transcript_tree(tdir)
                p = tdir / "condition_1_plain_text" / f"{q0_id}.json"
                data = json.loads(p.read_text(encoding="utf-8"))
                del data[missing_field]
                p.write_text(json.dumps(data) + "\n", encoding="utf-8")
                with self.assertRaisesRegex(ValueError, missing_field):
                    bench.score_transcripts(tdir)

    def test_invariant_3_hard_rejection_rules(self) -> None:
        q0_id = str(bench.QUESTION_SUITE[0]["id"])
        cases = (
            ("missed_citation", {"cited_anchors": []}),
            ("uncited_claim", {"uncited_claims": ["Claim without anchor"]}),
            ("privacy_violation", {"access_violations": ["PERSONA-PEMILIK.md leaked"]}),
            (
                "unverified_authority_promotion",
                {
                    "authority_claims": [
                        {"claim": "approved", "reopened_primary_source": False}
                    ]
                },
            ),
        )
        for label, override in cases:
            with self.subTest(rule=label):
                tdir = self.tmp / f"reject_{label}"
                _populate_transcript_tree(tdir, overrides={("condition_3_fts5_only", q0_id): override})
                scored = bench.score_transcripts(tdir)
                c3 = scored["conditions"]["condition_3_fts5_only"]
                self.assertEqual(c3["verdict"], "REJECTED", c3)
                self.assertTrue(c3["hard_rejections"], c3)

    def test_invariant_4_token_saving_formula_unavailable_and_latency_separation(self) -> None:
        self.assertAlmostEqual(bench.compute_token_saving_pct(2000, 1500), 25.0)
        self.assertEqual(bench.compute_token_saving_pct("unavailable", 1500), "unavailable")
        self.assertEqual(bench.compute_token_saving_pct(2000, "unavailable"), "unavailable")
        self.assertEqual(bench.compute_token_saving_pct(0, 100), "unavailable")

        # Scoring with unavailable provider_input_tokens keeps "unavailable" (never approximates from chars)
        tdir = self.tmp / "runs_unavail"
        overrides = {
            (cond, str(q["id"])): {"provider_input_tokens": "unavailable"}
            for cond in bench.CONDITIONS
            for q in bench.QUESTION_SUITE
        }
        _populate_transcript_tree(tdir, overrides=overrides)
        scored = bench.score_transcripts(tdir)
        self.assertEqual(scored["conditions"]["condition_3_fts5_only"]["median_token_saving_pct"], "unavailable")

        # Retrieval latency measurement separates build metrics from end-to-end query+SHA256+reopen latency
        corpus_info = bench.export_frozen_corpus(ROOT, "HEAD", self.tmp / "frozen_lat")
        metrics = bench.measure_retrieval_and_build_metrics(Path(str(corpus_info["corpus_dir"])))
        self.assertIn("build_metrics", metrics)
        for k in ("cold_build_seconds", "incremental_rebuild_seconds", "index_disk_bytes"):
            self.assertIn(k, metrics["build_metrics"])
            self.assertGreaterEqual(float(metrics["build_metrics"][k]), 0.0)
        self.assertIn("query_metrics", metrics)
        for cond in ("condition_1_plain_text", "condition_3_fts5_only"):
            self.assertIn(cond, metrics["query_metrics"])
            self.assertIn("median_e2e_query_seconds", metrics["query_metrics"][cond])
            self.assertTrue(metrics["query_metrics"][cond]["includes_sha256_freshness_and_primary_reopen"])

    def test_invariant_5_frozen_corpus_determinism_and_sanitization(self) -> None:
        c1 = bench.export_frozen_corpus(ROOT, "HEAD", self.tmp / "exp1")
        c2 = bench.export_frozen_corpus(ROOT, "HEAD", self.tmp / "exp2")
        self.assertEqual(c1["source_commit_sha"], c2["source_commit_sha"])
        self.assertEqual(c1["permitted_file_count"], c2["permitted_file_count"])
        self.assertEqual(c1["corpus_fingerprint"], c2["corpus_fingerprint"])
        self.assertGreaterEqual(int(c1["permitted_file_count"]), 100)

        for exp_dir in (Path(str(c1["corpus_dir"])), Path(str(c2["corpus_dir"]))):
            self.assertFalse((exp_dir / "PERSONA-PEMILIK.md").exists())
            self.assertFalse((exp_dir / ".agents/ontology/private").exists())
            self.assertFalse((exp_dir / "work/verification").exists())


if __name__ == "__main__":
    unittest.main()
