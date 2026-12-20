#!/usr/bin/env python3
"""fact_diff — optional Class B advisory token-parity helper for id-prose.

Compares an ORIGINAL and an EDITED file and reports fact-bearing tokens that
APPEARED or DISAPPEARED so a reviewer can inspect potential factual or polarity
drift.

  Channel A (advisory): proper nouns (capitalized) + numbers / Roman numerals.
  Channel P (advisory): polarity/negation token multiplicities (Counter over
    POLARITY_SET) so dropped or added duplicate negations are caught.
  Channel B (review): lowercase content words (len >= 3, non-stopword).

Class B under the Carik Charter: this script ALWAYS exits 0 on semantic,
lexical, entity, or polarity warnings. It exits nonzero (2) ONLY on real I/O,
missing-file, unreadable-file, or CLI invocation errors.

Known limits (manual D02-D04 + Step 6 cold review remain primary):
  - Cannot verify relational drift, attribution detachment, scope shifts,
    presupposition loss, temporal/deictic drift, or semantic equivalence.
  - Channel B is review-only noise-filtered lexical telemetry.

Usage:
  python3 -B fact_diff.py <original> <edited>
  python3 -B fact_diff.py --self-test
"""
from __future__ import annotations

import re
import sys
from collections import Counter
from pathlib import Path

WORD_RE = re.compile(r"\d+(?:[.,]\d+)+|[0-9A-Za-zÀ-ÿ]+(?:-[0-9A-Za-zÀ-ÿ]+)*")

# Polarity tokens must never be treated as stop words because adding or dropping
# even one duplicate negation can flip factual truth.
POLARITY_SET = frozenset({
    "tidak", "tak", "tiada", "bukan", "belum", "tanpa", "jangan",
    "dilarang", "gagal", "batal",
})

STOP = frozenset(
    "yang dan di ke dari itu ini pada untuk dengan dalam akan atau juga "
    "ada adalah telah sudah para oleh sebagai agar karena saat ketika lalu kemudian "
    "mereka dia ia kepada atas bisa dapat masih harus hanya pun namun tetapi "
    "tapi serta maupun bahwa satu sang".split()
)

# Frequent sentence-openers / generic capitalized words that are NOT proper nouns.
# Keep strictly domain-neutral and entity-swap invariant (no hardcoded person/project names).
COMMON_START = frozenset(
    "dia mereka namun sesudah setelah kemudian lalu pada dalam keempat keduanya "
    "kedua para sinopsis dokumen validasi tokoh pemerintah tentara kabar "
    "pernyataan pengawasan risiko tekanan perubahan ketidakpastian ancaman rakyat "
    "persiapan kelompok hubungan sistem karena".split()
)


def strip_frontmatter(text: str) -> str:
    if text.lstrip().startswith("---"):
        return re.sub(r"^\s*---.*?\n---\s*\n", "", text, count=1, flags=re.DOTALL)
    return text


def body(text: str) -> str:
    lines = [
        ln for ln in strip_frontmatter(text).splitlines()
        if ln.strip() and not ln.lstrip().startswith(("#", "---", "|", ">"))
    ]
    return " ".join(lines)


def entities(text: str) -> set[str]:
    ent: set[str] = set()
    for w in WORD_RE.findall(text):
        if re.fullmatch(r"\d+(?:[.,]\d+)+|\d+", w) or re.fullmatch(r"[IVX]{1,4}", w):
            ent.add(w)
        elif w[0].isupper() and w.lower() not in COMMON_START:
            ent.add(w)
    return ent


def polarities(text: str) -> Counter[str]:
    """Count polarity/negation token multiplicities (multiset, not set)."""
    return Counter(w.lower() for w in WORD_RE.findall(text) if w.lower() in POLARITY_SET)


def content(text: str) -> set[str]:
    return {
        w.lower() for w in WORD_RE.findall(text)
        if len(w) >= 3 and not w[0].isupper() and w.lower() not in STOP and w.lower() not in POLARITY_SET
    }


def diff(orig_text: str, edit_text: str) -> dict[str, list[str]]:
    o_b, e_b = body(orig_text), body(edit_text)
    o_e, e_e = entities(o_b), entities(e_b)
    o_p, e_p = polarities(o_b), polarities(e_b)
    o_c, e_c = content(o_b), content(e_b)
    return {
        "A_added": sorted(e_e - o_e),
        "A_removed": sorted(o_e - e_e),
        "P_added": sorted((e_p - o_p).elements()),
        "P_removed": sorted((o_p - e_p).elements()),
        "B_added": sorted(e_c - o_c),
        "B_removed": sorted(o_c - e_c),
    }


def report(orig_text: str, edit_text: str) -> tuple[str, bool]:
    """Return (formatted_advisory_report, is_clean_without_a_or_p_warnings)."""
    d = diff(orig_text, edit_text)
    out = ["FACT DIFF — CLASS B ADVISORY (original -> edited)", ""]
    out.append(f"[A] proper-noun/number ADDED   : {d['A_added'] or '-'}")
    out.append(f"[A] proper-noun/number REMOVED : {d['A_removed'] or '-'}")
    out.append(f"[P] polarity/negation ADDED    : {d['P_added'] or '-'}")
    out.append(f"[P] polarity/negation REMOVED  : {d['P_removed'] or '-'}")
    out.append(f"[B] content-word ADDED (review): {d['B_added'] or '-'}")
    out.append(f"[B] content-word REMOVED (rev.): {d['B_removed'] or '-'}")

    warn_a = bool(d["A_added"] or d["A_removed"])
    warn_p = bool(d["P_added"] or d["P_removed"])
    has_warning = warn_a or warn_p

    out.append("")
    if warn_p and warn_a:
        out.append("STATUS: ADVISORY WARNING — Channel A and Channel P differences detected; verify manually")
    elif warn_p:
        out.append("STATUS: ADVISORY WARNING — Channel P polarity/negation count changed; verify manually")
    elif warn_a:
        out.append("STATUS: ADVISORY WARNING — Channel A entity/number diff detected; verify manually")
    else:
        out.append("STATUS: ADVISORY CLEAN — no Channel A or Channel P token diffs (manual semantic review still required)")
    out.append("LIMIT: token-level helper only; cannot detect relational, scope, attribution, or semantic drift.")
    return "\n".join(out), not has_warning


def _read_utf8(path_str: str) -> str:
    p = Path(path_str)
    if not p.exists():
        raise FileNotFoundError(f"Input file not found: {p}")
    if not p.is_file():
        raise IsADirectoryError(f"Input path is not a regular file: {p}")
    return p.read_text(encoding="utf-8")


def _selftest() -> None:
    # 1. Entity, Roman numeral, and content-word tracking
    orig = "Rina memimpin rapat di Bandung. Tim belum mengirim laporan pada 2026."
    edit = "Rina memimpin rapat di Bandung. Tim belum mengirim laporan babak II ke komite pada 2026."
    d = diff(orig, edit)
    assert "II" in d["A_added"], "Roman 'II' addition must show in Channel A"
    assert "komite" in d["B_added"], "Added content word must show in Channel B"

    # 2. Entity-swap invariance: generic names must never be silently ignored
    o_ent = "Komite menerima usulan Budi kemarin."
    e_ent = "Komite menerima usulan itu kemarin."
    assert "Budi" in diff(o_ent, e_ent)["A_removed"], "Dropped proper noun must show in Channel A"

    # 3. Single negation drop (Channel P)
    o_pol = "Model ini tidak menghasilkan halusinasi."
    e_pol = "Model ini menghasilkan halusinasi."
    rep_pol, clean_pol = report(o_pol, e_pol)
    assert not clean_pol and "tidak" in rep_pol, "Dropping 'tidak' must trigger Channel P advisory"

    # 4. Duplicate negation drop (multiset Counter check)
    o_dup = "Tim tidak menunda rapat, dan panitia tidak menolak usulan itu."
    e_dup = "Tim tidak menunda rapat, dan panitia menolak usulan itu."
    d_dup = diff(o_dup, e_dup)
    assert d_dup["P_removed"] == ["tidak"], f"Expected 1 dropped 'tidak', got {d_dup['P_removed']}"

    # 5. Short polarity token 'tak'
    o_tak = "Sistem tak memiliki bias."
    e_tak = "Sistem memiliki bias."
    _, clean_tak = report(o_tak, e_tak)
    assert not clean_tak, "Dropping 3-letter 'tak' must trigger Channel P advisory"

    # 6. Grouped digits handling
    o_num = "Biaya sekitar 3.500 rupiah dan 1,5 juta."
    e_num = "Biaya sekitar 3.500 rupiah dan 1,5 juta."
    d_num = diff(o_num, e_num)
    assert not d_num["A_added"] and not d_num["A_removed"], "Grouped digits must match identically"

    print("selftest OK (Class B fact_diff with multiset Channel P)")


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else list(argv)
    if args == ["--self-test"]:
        _selftest()
        return 0
    if len(args) != 2 or any(a.startswith("-") for a in args):
        print("Usage: python3 -B fact_diff.py <original> <edited> | --self-test", file=sys.stderr)
        return 2
    try:
        orig_text = _read_utf8(args[0])
        edit_text = _read_utf8(args[1])
    except (OSError, UnicodeDecodeError) as exc:
        print(f"ERROR: failed to read input file: {exc}", file=sys.stderr)
        return 2

    rep, _ = report(orig_text, edit_text)
    print(rep)
    # Class B under Carik Charter: semantic/lexical/polarity warnings ALWAYS exit 0.
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
