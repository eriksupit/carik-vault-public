---
name: anti-translationese
description: >-
  Audit and repair Indonesian sentences that read like translated English using writing-style/prose-writing-style.md and optional check_sentences.py plus fact_diff.py checks. Use when the owner says "cek translationese", "perbaiki kalimat kaku", "ubah ke S-P-O-K", or "audisi bahasa Indonesia".
---

# anti-translationese

## Purpose

Audit and repair existing Indonesian sentences or paragraphs that read like translated English — fixing stiff nominalizations, overly literary register, `dia/ia` pronouns for inanimate objects, and forced Indonesianizations of established technical terms. Preserves original meaning, causal logic, and facts per `writing-style/prose-writing-style.md`.

## Procedure

1. **Read the style guide and choose mode.** Open `writing-style/prose-writing-style.md` first. Select mode per the owner's request:
   - **AUDIT (report only):** diagnose findings and concrete repair directions without editing files.
   - **EDIT (safe repair):** write revised prose to `<name>-edited.md` (never overwrite the source file unless explicitly instructed) while preserving YAML frontmatter, headings, code blocks, `[[wikilinks]]`, numbers, and proper nouns.
2. **Run optional surface telemetry (fail-open).** When `python3` is available, run the advisory checker:
   ```bash
   python3 .agents/skills/anti-translationese/scripts/check_sentences.py <file> --genre <narrative|expository>
   ```
   The script always exits `0`; every flag (sentence length, repeated openers, forced terms) is a question for agent judgment, never a blind command.
3. **Audit meaning and three calque layers (agent-led):**
   - **Layer L1 (lexical & phrasing):** translated idioms (`pada akhir hari` → `pada akhirnya`, `mengambil tempat` → `berlangsung`), function-word chains (`dalam rangka untuk` → `untuk`), aspect pleonasms (`sedang dalam proses` → `sedang`).
   - **Layer L2 (syntax & voice):** passive `di- + oleh + Persona 1/2` → Type-2 passive (`sudah saya susun`), redundant prepositions on transitive verbs (`membahas tentang` → `membahas`), artificial agentive abstract subjects, chained nominalizations, and English cleft clauses (`Apa yang membuat X penting adalah Y` → `X penting karena Y`).
   - **Layer L3 (discourse & animacy):** repetitive mechanical transitions (`Sementara itu`, `Di sisi lain`), mechanical `a/the` translations (`sebuah`, `tersebut`), and `dia/ia` for non-human systems/objects (replace with ellipsis, noun repetition, or natural `-nya`).
4. **Repair in one cohesive pass (EDIT mode).** Use clear formal-simple Indonesian that sounds natural when spoken to a colleague, arrange clauses into canonical S-P-O-K, Type-2 passive, or natural topic-comment order, and preserve established foreign working terms (`output`, `input`, `download`, `upload`, `error`, `browser`, `link`, `commit`, `branch`).
5. **Run dual verification (optional fail-open).** When `python3` is available, re-run `check_sentences.py` and the factual parity gate:
   ```bash
   python3 .agents/skills/anti-translationese/scripts/fact_diff.py <original-file> <edited-file>
   ```
   Confirm `fact_diff.py` exits `0` (all entities, numbers, dates, and negations match). Log any durable new prose lesson via `session-log`.

## Rules & Boundaries

- Meaning and causal clarity always outrank sentence-length metrics; never chop clear long sentences artificially.
- Never introduce literary affectation, bureaucratic machine-speak (`telah dilakukan perubahan`), or forced Indonesianizations (`keluaran`, `unduh`, `galat`, `peramban`, `pranala`) into working prose.
- For full prose reconstruction with web-attested collocation checks, delegate to `id-prose`.
- Never edit files outside the requested target text; `fact_diff.py` is the sole hard gate on the language layer.

## Output & Verification

1. AUDIT mode: paragraph-by-paragraph L1–L3 and meaning findings, verdict (`pass` or `needs-work`), and concise repair directions without mutating files.
2. EDIT mode: output file written safely, `fact_diff.py` exits `0` (when Python is available), and key changes (`original excerpt → issue → fix`) reported concisely.
3. All established working terms and original facts remain intact with zero meaning drift.
