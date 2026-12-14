---
name: id-prose
description: >-
  Audit and reconstruct Indonesian prose contaminated by English calques, awkward syntax, floating deictics, or forced translations using writing-style/prose-writing-style.md and optional fail-open scripts. Use when the owner says "rombak bahasa Indonesia", "cek kalimat kaku", "bersihkan kalke", or "ubah ke S-P-O-K".
---

# id-prose

## Purpose

Audit and reconstruct Indonesian prose contaminated by English calques, stiff syntax, floating spatial deictics, inanimate artificial subjects, `dia/ia` pronouns for non-human objects, or forced Indonesianizations into natural, direct formal-simple Indonesian prose. Grounded in `writing-style/prose-writing-style.md`, this skill runs 100% Python-free with optional fail-open helper scripts.

## Procedure

1. **Read the style guide and select mode.** Open `writing-style/prose-writing-style.md` first when present. Choose mode per the owner's request:
   - **AUDIT (report only):** report calque/stiffness findings and concrete fix directions without editing files.
   - **EDIT / RECONSTRUCT:** write revised prose to `<name>-edited.md` by default (never overwrite the source file unless explicitly instructed) while keeping YAML frontmatter, headings, tables, code blocks, `[[wikilinks]]`, verbatim quotes, numbers, dates, and proper nouns intact.
2. **Audit three layers of Indonesian prose defects:**
   - **Layer L1 (lexical & collocation):** translated idioms (`pada akhir hari` → `pada akhirnya`, `mengambil tempat` → `berlangsung`), function-word chains (`dalam rangka untuk` → `untuk`), aspect pleonasms (`sedang dalam proses` → `sedang`), and forced Indonesianizations (`keluaran` → `output`, `unduh` → `download`, `galat` → `error`, `peramban` → `browser`, `pranala` → `link`).
   - **Layer L2 (syntax & voice):** passive `di- + oleh + Persona 1/2` → Type-2 passive (`Surat itu saya tulis`), redundant prepositions on transitive verbs (`membahas tentang` → `membahas`), artificial inanimate subjects (except natural phenomena/gravity), light-verb/nominalization chains (`melakukan pembayaran` → `membayar`), and English cleft clauses (`Apa yang membuat X penting adalah Y` → `X penting karena Y`).
   - **Layer L3 (discourse, deixis & animacy):** floating spatial deictics (anchor to physical location), repetitive mechanical transitions (`Sementara itu`, `Di sisi lain`), mechanical `a/the` translations (`sebuah`, `tersebut`), and `dia/ia` for non-human systems/objects (replace with ellipsis, noun repetition, or natural `-nya`).
3. **Rebuild cohesively in one pass (EDIT mode).** Restructure paragraphs into natural S-P-O-K, Type-2 passive, or topic-comment order that sounds natural when spoken to a colleague, without inventing fictional human actors or altering original facts or claim certainty. When a collocation is uncertain and web search is available, verify against authoritative Indonesian references (KBBI, Badan Bahasa, reputable national media).
4. **Optional fail-open checks (only when `python3` is available):**
   ```bash
   python3 .agents/skills/id-prose/scripts/check_sentences.py <output-file> --genre <narrative|expository>
   python3 .agents/skills/id-prose/scripts/prose_language_lint.py <output-file>
   python3 .agents/skills/id-prose/scripts/fact_diff.py <original-file> <output-file>
   ```
   `check_sentences.py` and `prose_language_lint.py` are advisory (always exit 0); `fact_diff.py` is the sole hard gate verifying entity, number, date, and negation-polarity parity. Skip these commands only when `python3` is absent (and verify factual parity manually); when `python3` runs `fact_diff.py` and returns nonzero, fix the drift before finalizing.

## Rules & Boundaries

- Meaning and causal clarity always outrank sentence-length metrics; never chop clear long sentences artificially.
- Never use literary affectation, bureaucratic machine-speak (`telah dilakukan penyesuaian`), or physical metaphors on abstract concepts (Substance rule in `writing-style/prose-writing-style.md`).
- Preserve established foreign working terms familiar to the reader; never invent facts, entities, or numbers.
- Helper scripts are skipped only when `python3` is absent; when `python3` is present, never ignore a nonzero `fact_diff.py` failure.

## Output & Verification

1. AUDIT mode: paragraph-by-paragraph L1–L3 findings, verdict (`pass` or `needs-work`), and concise fix directions without mutating files.
2. EDIT mode: output free of calques and forced Indonesianizations, with all entities, numbers, dates, and negations matching the original (`fact_diff.py` exit 0 when Python is available).
3. Deliver the revised text and a concise summary of key changes in the owner's active language.
