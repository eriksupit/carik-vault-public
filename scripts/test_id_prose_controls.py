#!/usr/bin/env python3
"""Dual-runtime (Python 3.9+ stdlib) behavioral tests for v1.3.1 id-prose control scripts."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHECK_SENTENCES = ROOT / ".agents/skills/id-prose/scripts/check_sentences.py"
PROSE_LINT = ROOT / ".agents/skills/id-prose/scripts/prose_language_lint.py"
FACT_DIFF = ROOT / ".agents/skills/id-prose/scripts/fact_diff.py"


def _run_script(
    script: Path,
    args: list[str],
    stdin_bytes: bytes | None = None,
) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [sys.executable, "-B", str(script), *args],
        input=stdin_bytes,
        capture_output=True,
        timeout=30,
        check=False,
    )


class CheckSentencesCountTests(unittest.TestCase):
    def _count_json(self, text: str, leading_flag: bool = False) -> dict[str, object]:
        args = ["--count", "--json", "-"] if leading_flag else ["-", "--count", "--json"]
        proc = _run_script(CHECK_SENTENCES, args, stdin_bytes=text.encode("utf-8"))
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", errors="replace"))
        return json.loads(proc.stdout.decode("utf-8"))

    def test_verified_fixture_plain_and_json_leading_and_trailing(self) -> None:
        fixture = "Harga Rp175.000 untuk klien PT Maju Jaya pada 5 Januari 2026. Diskon 10 persen."
        expected_line = "COUNT: words=14 chars_with_spaces=79 chars_without_spaces=66 rule=body_plain_v1"
        expected_json = {
            "mode": "count",
            "exit_code": 0,
            "rule": "body_plain_v1",
            "words": 14,
            "chars_with_spaces": 79,
            "chars_without_spaces": 66,
        }
        for args in (["-", "--count"], ["--count", "-"]):
            proc = _run_script(CHECK_SENTENCES, args, stdin_bytes=fixture.encode("utf-8"))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stdout.decode("utf-8").strip(), expected_line)

        with tempfile.TemporaryDirectory() as td:
            doc = Path(td) / "draft.md"
            doc.write_text(fixture, encoding="utf-8")
            for args in ([str(doc), "--count", "--json"], ["--count", str(doc), "--json"]):
                proc = _run_script(CHECK_SENTENCES, args)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(json.loads(proc.stdout.decode("utf-8")), expected_json)

    def test_frontmatter_lf_crlf_empty_with_hr_and_unclosed(self) -> None:
        lf_doc = "---\ntitle: Laporan\ntags: [a, b]\n---\nSatu dua tiga.\n"
        crlf_doc = "---\r\ntitle: Laporan\r\ntags: [a, b]\r\n---\r\nSatu dua tiga.\r\n"
        self.assertEqual(self._count_json(lf_doc)["words"], 3)
        self.assertEqual(self._count_json(crlf_doc)["words"], 3)
        self.assertEqual(self._count_json(lf_doc), self._count_json(crlf_doc))

        empty_fm_hr = "---\n---\nHalo dunia.\n---\nTetap dihitung.\n"
        self.assertEqual(self._count_json(empty_fm_hr)["words"], 4)

        unclosed = "---\ntitle: Belum tutup\nIsi tetap aman.\n"
        self.assertEqual(self._count_json(unclosed)["words"], 6)

    def test_fenced_code_inline_code_shielding_and_html_comments(self) -> None:
        fenced = (
            "Awal.\n"
            "```python\n"
            "# <!-- bukan komentar nyata\n"
            "x = 1\n"
            "```\n"
            "Tengah tetap ada.\n"
            "~~~\n"
            "tutup -->\n"
            "~~~\n"
            "Akhir.\n"
        )
        self.assertEqual(self._count_json(fenced)["words"], 5)

        inline_shield = (
            "Gunakan `<!--` di awal\n"
            "teks tengah tetap hidup\n"
            "dan `-->` di akhir.\n"
            "Komentar tersembunyi <!-- lint-ok: alasan panjang\nmulti baris --> selesai."
        )
        res = self._count_json(inline_shield)
        # Tokens with alnum: Gunakan, di, awal, teks, tengah, tetap, hidup, dan, di, akhir., Komentar, tersembunyi, selesai. = 13
        self.assertEqual(res["words"], 13)

    def test_links_images_wikilinks_refdefs_and_block_structures(self) -> None:
        doc = (
            "# Judul Utama ##\n\n"
            "> Kutipan **penting** dan _miring_ serta ~~coret~~.\n"
            "> - [x] Tugas `kode_10` terus-menerus\n"
            "1. Lihat [tautan resmi](https://example.com/a_(b) \"Judul\") dan ![gambar jelas](https://example.com/p.png).\n"
            "- Bandingkan [[Catatan Dasar|catatan ini]] dengan [[Lampiran]].\n\n"
            "| Kolom | Nilai |\n"
            "| :--- | ---: |\n"
            "| Harga | Rp150.000 |\n"
            "| Diskon | 10% |\n"
            "| Status | tidak/belum |\n\n"
            "---\n\n"
            "Pemisah - / saja.\n\n"
            "[ref1]: https://example.com/referensi\n"
        )
        res = self._count_json(doc)
        # Expected words:
        # Judul(1) Utama(2) Kutipan(3) penting(4) dan(5) miring(6) serta(7) coret.(8)
        # Tugas(9) kode_10(10) terus-menerus(11)
        # Lihat(12) tautan(13) resmi(14) dan(15) gambar(16) jelas.(17)
        # Bandingkan(18) catatan(19) ini(20) dengan(21) Lampiran.(22)
        # Kolom(23) Nilai(24) Harga(25) Rp150.000(26) Diskon(27) 10%(28) Status(29) tidak/belum(30)
        # Pemisah(31) saja.(32) -> standalone '-' and '/' count as 0
        self.assertEqual(res["words"], 32)
        self.assertNotIn("https://", json.dumps(res))

    def test_empty_whitespace_frontmatter_only_and_unicode_codepoints(self) -> None:
        for empty_text in ("", "   \n\t\r\n", "---\ntitle: Kosong\n---\n   \n"):
            res = self._count_json(empty_text)
            self.assertEqual(res["words"], 0)
            self.assertEqual(res["chars_with_spaces"], 0)
            self.assertEqual(res["chars_without_spaces"], 0)

        # Unicode scalar code points: café with combining acute (e + \u0301 = 2 code points)
        combined = "cafe\u0301"
        res_u = self._count_json(combined)
        self.assertEqual(res_u["words"], 1)
        self.assertEqual(res_u["chars_with_spaces"], 5)
        self.assertEqual(res_u["chars_without_spaces"], 5)

    def test_default_cadence_mode_unchanged(self) -> None:
        proc = _run_script(
            CHECK_SENTENCES,
            ["-", "--genre=expository"],
            stdin_bytes="Sistem memproses data. Latensi turun drastis.\n".encode("utf-8"),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = proc.stdout.decode("utf-8")
        self.assertIn("METRICS:", out)
        self.assertIn("STATUS:", out)
        self.assertNotIn("COUNT:", out)

    def test_cli_and_io_errors_exit_2(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ok_file = root / "ok.md"
            ok_file.write_text("Halo dunia.\n", encoding="utf-8")
            bad_utf8 = root / "bad.bin"
            bad_utf8.write_bytes(b"\xff\xfe")
            nul_file = root / "nul.md"
            nul_file.write_bytes(b"halo\x00dunia")

            error_cases = [
                (["--unknown", "-"], b"Halo."),
                (["--count", "--genre", "narrative", "-"], b"Halo."),
                (["--count", "--genre=expository", "-"], b"Halo."),
                (["-", "--genre"], b"Halo."),
                (["-", "--genre", "poetry"], b"Halo."),
                (["-", "--genre=poetry"], b"Halo."),
                ([str(ok_file), str(ok_file), "--count"], None),
                (["--self-test", "--count"], None),
                (["--count"], None),
                ([str(root / "missing.md"), "--count"], None),
                ([str(root), "--count"], None),
                ([str(bad_utf8), "--count"], None),
                ([str(nul_file), "--count"], None),
                (["-", "--count"], b"\xff\xfe"),
                (["-", "--count"], b"a\x00b"),
            ]
            for args, stdin_data in error_cases:
                with self.subTest(args=args, stdin=stdin_data is not None):
                    proc = _run_script(CHECK_SENTENCES, args, stdin_bytes=stdin_data)
                    self.assertEqual(proc.returncode, 2, (args, proc.stdout, proc.stderr))
                    self.assertIn("ERROR:", proc.stderr.decode("utf-8", errors="replace"))


class ProseLanguageLintRulesOnlyTests(unittest.TestCase):
    def test_rules_only_isolation_dual_layout_and_frontmatter_line_numbers(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # Create dual-layout vault (both writing-style/ and vault/writing-style/) with calques and frasa-terlarang
            (root / "writing-style").mkdir()
            (root / "vault" / "writing-style").mkdir(parents=True)
            (root / "writing-style" / "universal-calques.txt").write_text("datang ke AI\n", encoding="utf-8")
            (root / "writing-style" / "frasa-terlarang.txt").write_text("rahasia lama\n", encoding="utf-8")

            ban = root / "task-ban.txt"
            ban.write_text("# Komentar\n\ndiskon\npotongan harga\n", encoding="utf-8")

            lf_doc = root / "lf.md"
            lf_doc.write_text(
                "---\n"
                "title: Promo diskon\n"
                "tags: [potongan harga]\n"
                "---\n"
                "Banyak orang datang ke AI membawa rahasia lama.\n"
                "Tawarkan diskon dan diskon lagi plus potongan   harga di sini.\n"
                "```markdown\n"
                "diskon di blok kode diabaikan\n"
                "```\n"
                "Ada diskon di sini <!-- lint-ok: kutipan contoh -->\n",
                encoding="utf-8",
            )
            for args in ([str(lf_doc), f"--rules-only={ban}"], [f"--rules-only={ban}", str(lf_doc)]):
                proc = _run_script(PROSE_LINT, args)
                self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", errors="replace"))
                out = proc.stdout.decode("utf-8")
                self.assertNotIn("datang ke AI", out)
                self.assertNotIn("rahasia lama", out)
                self.assertNotIn("Line 2:", out)
                self.assertNotIn("Line 3:", out)
                self.assertNotIn("Line 8:", out)
                self.assertNotIn("Line 10:", out)
                self.assertEqual(out.count("[TASK-DENY] Line 6:"), 3, out)
                self.assertIn("NOTE (--rules-only literal matcher):", out)

            crlf_doc = root / "crlf.md"
            crlf_doc.write_bytes(lf_doc.read_text(encoding="utf-8").replace("\n", "\r\n").encode("utf-8"))
            proc_crlf = _run_script(PROSE_LINT, [str(crlf_doc), f"--rules-only={ban}"])
            self.assertEqual(proc_crlf.returncode, 0, proc_crlf.stderr)
            out_crlf = proc_crlf.stdout.decode("utf-8")
            self.assertEqual(out_crlf.count("[TASK-DENY] Line 6:"), 3, out_crlf)

    def test_empty_leading_frontmatter_with_hr_unclosed_and_empty_body(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ban = root / "ban.txt"
            ban.write_text("diskon\n", encoding="utf-8")

            empty_fm_hr = "---\n---\nAda diskon awal.\n---\nAda diskon akhir.\n"
            proc = _run_script(PROSE_LINT, ["-", f"--rules-only={ban}"], stdin_bytes=empty_fm_hr.encode("utf-8"))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            out = proc.stdout.decode("utf-8")
            self.assertIn("[TASK-DENY] Line 3:", out)
            self.assertIn("[TASK-DENY] Line 5:", out)

            unclosed = "---\njudul diskon\nisi biasa\n"
            proc_unc = _run_script(PROSE_LINT, ["-", f"--rules-only={ban}"], stdin_bytes=unclosed.encode("utf-8"))
            self.assertEqual(proc_unc.returncode, 0, proc_unc.stderr)
            self.assertIn("[TASK-DENY] Line 2:", proc_unc.stdout.decode("utf-8"))

            fm_only = "---\ntitle: diskon\n---\n   \n\t\n"
            proc_empty = _run_script(PROSE_LINT, ["-", f"--rules-only={ban}"], stdin_bytes=fm_only.encode("utf-8"))
            self.assertEqual(proc_empty.returncode, 0, proc_empty.stderr)
            self.assertIn("NO_INPUT / EMPTY:", proc_empty.stdout.decode("utf-8"))

    def test_rules_only_zero_phrases_and_error_paths(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            doc = root / "doc.md"
            doc.write_text("Teks aman.\n", encoding="utf-8")
            empty_rules = root / "empty.txt"
            empty_rules.write_text("# hanya komentar\n\n", encoding="utf-8")
            allow_rules = root / "allow.txt"
            allow_rules.write_text("!allow diskon\n", encoding="utf-8")
            good_rules = root / "good.txt"
            good_rules.write_text("diskon\n", encoding="utf-8")
            bad_utf8 = root / "bad.txt"
            bad_utf8.write_bytes(b"\xff\xfe")
            nul_rules = root / "nul.txt"
            nul_rules.write_bytes(b"diskon\x00x\n")

            proc_zero = _run_script(PROSE_LINT, [str(doc), f"--rules-only={empty_rules}"])
            self.assertEqual(proc_zero.returncode, 0, proc_zero.stderr)
            self.assertIn("ADVISORY: zero task phrases loaded", proc_zero.stderr.decode("utf-8"))

            error_cases = [
                [str(doc), f"--rules-only={allow_rules}"],
                [str(doc), f"--rules-only={good_rules}", f"--rules={good_rules}"],
                [str(doc), f"--rules-only={good_rules}", f"--vault-root={root}"],
                [str(doc), f"--rules-only={good_rules}", f"--style-dir={root}"],
                [str(doc), "--rules-only="],
                [str(doc), f"--rules-only={root / 'missing.txt'}"],
                [str(doc), f"--rules-only={root}"],
                [str(doc), f"--rules-only={bad_utf8}"],
                [str(doc), f"--rules-only={nul_rules}"],
            ]
            for args in error_cases:
                with self.subTest(args=args):
                    proc = _run_script(PROSE_LINT, args)
                    self.assertEqual(proc.returncode, 2, (args, proc.stdout, proc.stderr))
                    self.assertIn("ERROR:", proc.stderr.decode("utf-8", errors="replace"))

    def test_existing_rules_flag_backward_compatible(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            overlay = root / "overlay.txt"
            overlay.write_text("kata khusus\n", encoding="utf-8")
            proc = _run_script(
                PROSE_LINT,
                ["-", f"--rules={overlay}"],
                stdin_bytes="Banyak orang datang ke AI dengan kata khusus.\n".encode("utf-8"),
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            out = proc.stdout.decode("utf-8")
            self.assertIn("datang ke AI", out)
            self.assertIn("[PROJECT-DENY]", out)


class FactDiffNonRegressionTests(unittest.TestCase):
    def test_fact_diff_selftest_passes(self) -> None:
        proc = _run_script(FACT_DIFF, ["--self-test"])
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", errors="replace"))
        self.assertIn("selftest OK", proc.stdout.decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
