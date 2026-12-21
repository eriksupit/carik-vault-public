#!/usr/bin/env python3
"""Flag sentence rhythm and lexical repetition for manual prose review."""

from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from pathlib import Path


STOPWORDS = {
    "ada", "agar", "akan", "atau", "bagi", "bahwa", "dalam", "dan", "dari",
    "dengan", "di", "ia", "ini", "itu", "juga", "karena", "ke", "ketika",
    "lalu", "maka", "melalui", "mereka", "namun", "oleh", "pada", "para",
    "pun", "saat", "salah", "satu", "sebagai", "sebelum", "sedangkan",
    "setelah", "serta", "tanpa", "telah", "tetapi", "tidak", "untuk", "yang",
}
WATCHED_NEARBY = {"sebuah", "suatu", "itu", "tersebut"}
BRIDGE_STOPWORDS = STOPWORDS | {
    "kita", "kami", "saya", "anda", "kamu", "dia",
    "bukan", "sudah", "belum", "masih", "bisa", "dapat", "harus", "hanya", "semua", "seluruh",
    "kerja", "cara", "orang", "hal",
}
ROOT_EXCLUSIONS = {"dapat"}
PREFIXES = ("meng", "peng", "meny", "peny", "mem", "pem", "men", "pen", "per", "ber", "ter", "di", "ke", "se")
SUFFIXES = ("kan", "an", "nya", "i")
WORD = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ0-9]+(?:[-–][A-Za-zÀ-ÖØ-öø-ÿ0-9]+)*")
SENTENCE = re.compile(r"[^.!?\n]+(?:[.!?](?=\s|$)|$)")
META_REPORT = re.compile(
    r"\b(?:dokumen|teks|tulisan|laporan|artikel|cerita|narasi|pembaca)\b[^.!?]{0,30}"
    r"\b(?:kembali|berakhir|dimulai|membuka|menutup|memperlihatkan|menunjukkan|"
    r"mengikuti|berpindah|melompat|melihat)\b|\bkilas balik\b",
    re.I,
)
NON_INDUCTIVE_OPENING = re.compile(
    r"^(?:pada\s+(?:tahun|tanggal|masa|zaman|\d)|"
    r"(?:setelah|sebelum|sebelumnya|setahun\s+sebelumnya|sementara|ketika)\b|"
    r"di\s+(?:era|masa|zaman)\b|"
    r"dalam\s+(?:era|masa|zaman|keadaan)\b|"
    r"(?:dokumen|teks|tulisan|laporan|artikel|cerita|narasi)\s+ini\s+(?:dimulai|bermula|membuka|mengisahkan))",
    re.I,
)
TRANSITION_OPENING = re.compile(
    r"^(?:namun|karena itu|akibatnya|sebaliknya|meski demikian|bahkan|padahal|masalahnya|alasannya|artinya|itu sebabnya|dari situ)\b",
    re.I,
)
CADENCE_ORDER = ("ekspresif", "pendek", "menengah", "panjang", "eksplanasi", "over-limit")


def sentence_cadence_class(word_count: int) -> str:
    """Classify sentence length under the 5-class Prose Cadence functional heuristics (advisory)."""
    if word_count <= 2:
        return "ekspresif"
    if word_count <= 5:
        return "pendek"
    if word_count <= 10:
        return "menengah"
    if word_count <= 15:
        return "panjang"
    if word_count <= 25:
        return "eksplanasi"
    return "over-limit"


def prose_body(text: str) -> str:
    if text.startswith("---\n"):
        _, _, text = text.partition("\n---\n")
    return "\n".join(line for line in text.splitlines() if not line.startswith("#"))


def narrative_body(text: str) -> str:
    if text.startswith("---\n"):
        _, _, text = text.partition("\n---\n")
    functional = ("status", "batas", "validasi")
    include = True
    kept: list[str] = []
    for line in text.splitlines():
        if line.startswith("## "):
            heading = line[3:].strip().casefold()
            include = not heading.startswith(functional)
            continue
        if include and not line.startswith("#"):
            kept.append(line)
    return "\n".join(kept)


def narrative_paragraphs(text: str) -> list[str]:
    return [paragraph.strip() for paragraph in re.split(r"\n\s*\n", narrative_body(text)) if paragraph.strip()]


def sentences(text: str) -> list[str]:
    protected = re.sub(r"\bdr\.", "dr<DOT>", prose_body(text), flags=re.I)
    return [part.replace("<DOT>", ".").strip() for part in SENTENCE.findall(protected) if part.strip()]


def words(sentence: str) -> list[str]:
    return [word.casefold() for word in WORD.findall(sentence)]


def content_words(sentence: str) -> list[str]:
    return [word for word in words(sentence) if len(word) > 3 and word not in STOPWORDS and not word.isdigit()]


def rough_stem(word: str) -> str:
    stem = word
    for prefix in PREFIXES:
        if stem.startswith(prefix) and len(stem) - len(prefix) >= 4:
            stem = stem[len(prefix):]
            break
    for suffix in SUFFIXES:
        if stem.endswith(suffix) and len(stem) - len(suffix) >= 4:
            stem = stem[:-len(suffix)]
            break
    return stem


def root_forms(sentence: str) -> dict[str, set[str]]:
    forms: dict[str, set[str]] = {}
    for word in content_words(sentence):
        root = rough_stem(word)
        if root not in ROOT_EXCLUSIONS:
            forms.setdefault(root, set()).add(word)
    return forms


def paragraph_terms(paragraph: str) -> set[str]:
    terms = set(content_words(paragraph))
    terms.update(root_forms(paragraph))
    return terms


def boundary_terms(sentence: str) -> set[str]:
    """Substantive lexical terms/stems for paragraph-boundary bridge checks (excludes generic pronouns/auxiliaries)."""
    filtered = [w for w in content_words(sentence) if w not in BRIDGE_STOPWORDS]
    terms = set(filtered)
    for word in filtered:
        root = rough_stem(word)
        if root not in ROOT_EXCLUSIONS and root not in BRIDGE_STOPWORDS:
            terms.add(root)
    return terms


def audit(text: str) -> list[tuple[str, int, str]]:
    # One tokenization pass, paragraph-aligned. Sentence numbers are derived from a
    # paragraph's position in that pass, never by searching a re-tokenized string in
    # a separately tokenized list: a paragraph that does not end in sentence-final
    # punctuation (a list introduction, a fence line, a table row) tokenizes
    # differently in isolation than it does inside the whole body, and the lookup
    # that assumed otherwise raised ValueError on any structural document.
    paragraphs = narrative_paragraphs(text)
    paragraph_sentences = [sentences(paragraph) for paragraph in paragraphs]
    paragraph_offsets: list[int] = []
    items: list[str] = []
    for group in paragraph_sentences:
        paragraph_offsets.append(len(items))
        items.extend(group)
    narrative_sequence = items
    narrative_items = set(narrative_sequence)
    findings: list[tuple[str, int, str]] = []
    for paragraph_index, group in enumerate(paragraph_sentences):
        if not group:
            continue
        opening = group[0]
        if NON_INDUCTIVE_OPENING.search(opening):
            number = paragraph_offsets[paragraph_index] + 1
            findings.append(("non-inductive-paragraph-opening", number, opening))
        if len(group) >= 2:
            heavy = sum(1 for sent in group if len(words(sent)) >= 11)
            if (len(group) >= 4 and heavy * 2 > len(group)) or (len(group) < 4 and heavy == len(group)):
                number = paragraph_offsets[paragraph_index] + 1
                findings.append(
                    (
                        "cadence-monotone-long",
                        number,
                        f"paragraph {paragraph_index + 1}: {heavy}/{len(group)} sentences panjang/eksplanasi (>=11 words) — review intra-paragraph cadence",
                    )
                )

    for paragraph_index in range(1, len(paragraphs)):
        prev_group = paragraph_sentences[paragraph_index - 1]
        group = paragraph_sentences[paragraph_index]
        if not prev_group or not group:
            continue
        # Compare boundary sentences (last sentence of P1 -> first sentence of P2)
        # so incidental shared words mid-paragraph cannot mask a missing boundary bridge.
        previous_tail = prev_group[-1]
        opening = group[0]
        if not boundary_terms(previous_tail) & boundary_terms(opening):
            if not TRANSITION_OPENING.search(opening):
                number = paragraph_offsets[paragraph_index] + 1
                findings.append(
                    ("weak-paragraph-bridge", number, f"paragraphs {paragraph_index}-{paragraph_index + 1}: {opening}")
                )
    for index, sentence in enumerate(items):
        number = index + 1
        word_count = len(words(sentence))
        cadence_class = sentence_cadence_class(word_count)
        if cadence_class == "ekspresif":
            findings.append(("micro-sentence-review", number, f"{word_count} words [ekspresif]: {sentence}"))
        elif cadence_class == "pendek":
            findings.append(("short-sentence", number, f"{word_count} words [pendek]: {sentence}"))
        elif cadence_class == "over-limit":
            findings.append(("long-sentence", number, f"{word_count} words [over-limit >=26]: {sentence}"))

        if sentence in narrative_items and META_REPORT.search(sentence):
            findings.append(("meta-reporting-language", number, sentence))

        repeated = sorted(word for word, count in Counter(content_words(sentence)).items() if count > 1)
        if repeated:
            findings.append(("within-sentence-repeat", number, f"{', '.join(repeated)}: {sentence}"))

        repeated_roots = sorted(
            root for root, forms in root_forms(sentence).items() if len(forms) > 1
        )
        if repeated_roots:
            findings.append(("within-sentence-root-repeat", number, f"{', '.join(repeated_roots)}: {sentence}"))

        if index == 0:
            continue
        previous = items[index - 1]
        current_opening = content_words(sentence)[:2]
        previous_opening = content_words(previous)[:2]
        if len(current_opening) == 2 and current_opening == previous_opening:
            findings.append(("repeated-opening", number, f"sentences {number - 1}-{number}: {' '.join(current_opening)}"))

        current_words = set(words(sentence))
        current_roots = root_forms(sentence)
        for previous_index in range(max(0, index - 2), index):
            earlier = items[previous_index]
            shared_content = sorted(set(content_words(sentence)) & set(content_words(earlier)))
            if shared_content:
                findings.append(
                    ("nearby-content-repeat", number, f"sentences {previous_index + 1}-{number}: {', '.join(shared_content)}")
                )

            watched = sorted(current_words & set(words(earlier)) & WATCHED_NEARBY)
            if watched:
                findings.append(
                    ("nearby-watchword-repeat", number, f"sentences {previous_index + 1}-{number}: {', '.join(watched)}")
                )

            earlier_roots = root_forms(earlier)
            root_variants = sorted(
                root
                for root in current_roots.keys() & earlier_roots.keys()
                if current_roots[root] != earlier_roots[root]
            )
            if root_variants:
                findings.append(
                    ("nearby-root-repeat", number, f"sentences {previous_index + 1}-{number}: {', '.join(root_variants)}")
                )
    return findings


def self_test() -> int:
    sample = (
        "Cerita kembali ke 1944. Sudiro menggerakkan jaringan, lalu jaringan itu menggerakkan rakyat. "
        "Jaringan Barisan Pelopor menggerakkan rakyat menuju Ikada. "
        "Mendesak."
    )
    labels = {label for label, _, _ in audit(sample)}
    expected = {
        "meta-reporting-language",
        "within-sentence-repeat",
        "nearby-content-repeat",
        "micro-sentence-review",
    }
    if not expected <= labels:
        print(f"SELF-TEST FAILED: missing {sorted(expected - labels)}")
        return 2
    functional = "## Batas Penggunaan\n\nKilas balik hanya menjelaskan fakta organisasi."
    if any(label == "meta-reporting-language" for label, _, _ in audit(functional)):
        print("SELF-TEST FAILED: functional section produced a meta-reporting finding")
        return 2
    weak_openings = (
        "Pada 1944, jaringan itu mulai bekerja.",
        "Di era ini, organisasi menghadapi tekanan.",
        "Cerita ini dimulai ketika Jepang kalah.",
        "Setelah kembali, mereka merumuskan Proklamasi.",
    )
    for opening in weak_openings:
        sample_opening = f"## Sinopsis\n\n{opening}"
        if not any(
            label == "non-inductive-paragraph-opening" for label, _, _ in audit(sample_opening)
        ):
            print(f"SELF-TEST FAILED: non-inductive opening was not detected: {opening}")
            return 2
    strong_opening = "## Sinopsis\n\nSyahrir membawa kabar dari radio luar negeri."
    if any(label == "non-inductive-paragraph-opening" for label, _, _ in audit(strong_opening)):
        print("SELF-TEST FAILED: inductive opening produced a finding")
        return 2
    nearby_repeat = "Sebuah keputusan dibuat. Rakyat menunggu. Sebuah jaringan bergerak."
    if not any(label == "nearby-watchword-repeat" for label, _, _ in audit(nearby_repeat)):
        print("SELF-TEST FAILED: nearby watchword repetition was not detected")
        return 2
    root_repeat = "Pemimpin mengambil keputusan. Rakyat menunggu keputusan itu diputuskan."
    if not any(label.endswith("root-repeat") for label, _, _ in audit(root_repeat)):
        print("SELF-TEST FAILED: inflected root repetition was not detected")
        return 2
    weak_bridge = "## Sinopsis\n\nSyahrir pulang.\n\nBarisan Pelopor dibentuk."
    if not any(label == "weak-paragraph-bridge" for label, _, _ in audit(weak_bridge)):
        print("SELF-TEST FAILED: weak paragraph bridge was not detected")
        return 2
    linked_bridge = "## Sinopsis\n\nSyahrir mendesak kemerdekaan.\n\nNamun, keputusan politik belum cukup."
    if any(label == "weak-paragraph-bridge" for label, _, _ in audit(linked_bridge)):
        print("SELF-TEST FAILED: explicit paragraph bridge produced a finding")
        return 2
    # IDP-DEBT-01: 5-class functional boundaries + monotone-long intra-paragraph cadence
    expected_classes = [
        (1, "ekspresif"), (2, "ekspresif"),
        (3, "pendek"), (5, "pendek"),
        (6, "menengah"), (10, "menengah"),
        (11, "panjang"), (15, "panjang"),
        (16, "eksplanasi"), (25, "eksplanasi"),
        (26, "over-limit"),
    ]
    for count, cls in expected_classes:
        if sentence_cadence_class(count) != cls:
            print(f"SELF-TEST FAILED: cadence class mismatch for {count}: got {sentence_cadence_class(count)}, expected {cls}")
            return 2
    monotone_long = (
        "## Draf\n\n"
        "Pengalaman itu sering membuat tim menghabiskan waktu tambahan untuk memeriksa ulang setiap paragraf dari mesin secara menyeluruh. "
        "Ketika hasil awal tidak sesuai konteks kerja mereka, penulis akhirnya mengulang seluruh instruksi dari awal dengan penuh kelelahan."
    )
    if not any(label == "cadence-monotone-long" for label, _, _ in audit(monotone_long)):
        print("SELF-TEST FAILED: 2-sentence all-eksplanasi paragraph did not flag cadence-monotone-long")
        return 2
    # IDP-DEBT-07: shared pronouns ('kita'), generic nouns ('kerja'/'cara'), and mid-P2 words ('manusia')
    # must NOT mask missing P1-tail -> P2-head bridges (owner fixtures F02 & F03 + disconnected negative).
    f02_bridge = (
        "## Draf\n\n"
        "Anda tidak sendirian. Staf dan pimpinan pun mengalaminya. Mahir coding belum tentu berarti paham cara kerja AI. "
        "Ini bukan soal kepandaian user. Kita semua, termasuk yang mahir coding, perlu belajar menyesuaikan cara kerja saat memakai Large Language Model (LLM).\n\n"
        "Saat rapat, kita sering tidak menjelaskan seluruh tujuan karena mengira rekan kerja sudah tahu latar belakangnya. "
        "Mereka bisa menangkap maksud kita atau bertanya kalau belum paham. AI bukan manusia."
    )
    if not any(label == "weak-paragraph-bridge" for label, _, _ in audit(f02_bridge)):
        print("SELF-TEST FAILED: F02 original P1->P2 missing bridge was masked (e.g., by generic 'kerja')")
        return 2
    f03_bridge = (
        "## Draf\n\n"
        "Anda tidak sendirian. Staf dan pimpinan pun mengalaminya. Bahkan, yang mahir coding pun belum tentu berarti paham cara kerja AI. "
        "Ini bukan soal kepandaian user, tapi tentang beradaptasi dengan teknologi baru. "
        "Kita perlu belajar menyesuaikan cara kerja saat memakai Large Language Model (LLM), karena yang dihadapi bukan manusia, melainkan mesin.\n\n"
        "Saat rapat, kita sering tidak menjelaskan seluruh tujuan karena mengira rekan kerja sudah tahu latar belakangnya. "
        "Mereka bisa menangkap maksud kita atau bertanya kalau belum paham. AI bukan manusia."
    )
    if not any(label == "weak-paragraph-bridge" for label, _, _ in audit(f03_bridge)):
        print("SELF-TEST FAILED: F03 revised P1->P2 missing bridge was masked (e.g., by generic 'kerja')")
        return 2
    disconnected_generic = (
        "## Draf\n\n"
        "Tim produk menyusun cara kerja baru.\n\n"
        "Rekan kerja di gudang memindahkan rak besi sejak pagi."
    )
    if not any(label == "weak-paragraph-bridge" for label, _, _ in audit(disconnected_generic)):
        print("SELF-TEST FAILED: disconnected paragraphs sharing only generic 'kerja' did not flag weak-paragraph-bridge")
        return 2
    direct_boundary_bridge = (
        "## Draf\n\n"
        "Kita perlu belajar menyesuaikan cara kerja saat memakai Large Language Model (LLM), karena yang dihadapi bukan manusia, melainkan mesin.\n\n"
        "Kebiasaan berbicara dengan manusia itu ikut terbawa saat kita memberi perintah kepada mesin."
    )
    if any(label == "weak-paragraph-bridge" for label, _, _ in audit(direct_boundary_bridge)):
        print("SELF-TEST FAILED: direct boundary bridge produced false weak-paragraph-bridge")
        return 2
    print("SELF-TEST PASSED")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", nargs="?", type=Path)
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        return self_test()
    if args.path is None:
        parser.error("path is required unless --self-test is used")

    if not args.path.is_file():
        print(f"ERROR: file not found: {args.path}", file=sys.stderr)
        return 1

    text = args.path.read_text(encoding="utf-8")
    findings = audit(text)
    all_sents = [sent for par in narrative_paragraphs(text) for sent in sentences(par)]
    cadence_counts = Counter(sentence_cadence_class(len(words(s))) for s in all_sents)
    ordered_cadence = {k: cadence_counts[k] for k in CADENCE_ORDER if k in cadence_counts}
    for label, number, detail in findings:
        print(f"{args.path}: sentence {number}: [{label}] {detail}")
    print(f"CADENCE (5-class advisory): sentences={len(all_sents)}, classes={ordered_cadence}")
    if findings:
        print(f"ADVISORY (Class B): {len(findings)} style observation(s) for human review (non-blocking).")
        print("REPAIR ORDER (Advisory): delete -> restructure -> reference or ellipsis -> precise synonym -> justified canonical repetition")
    else:
        print("Prose style check passed: no repetitive or meta patterns detected.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
