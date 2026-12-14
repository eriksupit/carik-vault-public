---
name: id-prose
description: >-
  Audit and reconstruct Indonesian prose with English calques, stiff syntax, floating deictics, or inanimate subjects using writing-style/prose-writing-style.md and optional lint/fact_diff checks. Use when the owner says "rombak bahasa Indonesia", "cek translationese", "perbaiki kalimat kaku", "ubah ke S-P-O-K", or "bersihkan kalke".
---

# id-prose

## Purpose

Audit, repair, and reconstruct Indonesian prose contaminated by English calques, stiff nominalizations, floating spatial deictics, artificial inanimate subjects, `dia/ia` pronouns for non-human objects, overly literary register, or forced Indonesianizations into natural, logical, fact-grounded formal-simple Indonesian. Also handles triggers `"audisi bahasa Indonesia"`, `"tulis ulang lebih alami"`, and `"konversi bahasa logis"`. Grounded in `writing-style/prose-writing-style.md`, running fully via text reasoning with optional advisory helpers (`check_sentences.py`, `prose_language_lint.py`) and the sole hard language parity gate `fact_diff.py`.

## Procedure

1. **Read the style guide and select mode.** Open `writing-style/prose-writing-style.md` first when present so every audit or rewrite follows formal-simple Indonesian register, canonical S-P-O-K, and the ban on physical metaphors for abstract concepts. Choose mode per the owner's request:
   - **AUDIT (read-only):** report meaning and L1–L3 findings by paragraph, concise fix directions, and a `pass`/`needs-work` verdict without mutating files.
   - **EDIT / RECONSTRUCT:** write revised prose to `<name>-edited.md` by default (never overwrite the source file without explicit owner instruction), preserving YAML frontmatter, headings, tables, code blocks, `[[wikilinks]]`, verbatim quotes, established foreign working terms (`output`, `input`, `download`, `upload`, `error`, `browser`, `link`, `commit`, `branch`), archival spellings, names, numbers, dates, causal order, and negation polarity.
2. **Run optional surface telemetry (advisory, fail-open when `python3` is absent).** When `python3` is available, inspect surface signals with:
   ```bash
   python3 .agents/skills/id-prose/scripts/check_sentences.py <file> --genre <narrative|expository>
   ```
   `check_sentences.py` always exits `0`; every flag (sentence length, repeated openers, forced terms) is a question for agent judgment, never a blind command.
3. **Audit three calque layers and six reconstruction checks (agent-led):**
   - **Layer L1 (lexical & phrasing):** translated idioms (`pada akhir hari` → `pada akhirnya`, `mengambil tempat` → `berlangsung`), function-word chains (`dalam rangka untuk` → `untuk`), aspect pleonasms (`sedang dalam proses` → `sedang`), and forced Indonesianizations (`keluaran`, `unduh`, `galat`, `peramban`, `pranala`).
   - **Layer L2 (syntax & voice):** passive `di- + oleh + Persona 1/2` → Type-2 passive (`Surat itu saya tulis`), redundant prepositions on transitive verbs (`membahas tentang` → `membahas`), artificial inanimate subjects (lead with actor or container, except natural phenomena/gravity), light verbs and chained nominalizations (`melakukan pengangkutan` → `mengangkut`), and English cleft clauses (`Apa yang membuat X penting adalah Y` → `X penting karena Y`).
   - **Layer L3 (discourse, deixis & animacy):** floating spatial deictics (anchor to real physical locations), repetitive mechanical transitions (`Sementara itu`, `Di sisi lain`), mechanical `a/the` articles (`sebuah`, `tersebut`), and `dia/ia` for non-human systems/objects (replace with ellipsis, noun repetition, or natural `-nya`).
   - **Additional reconstruction checks:** replace unobserved narrator mind-reading with observable facts; collapse negative explanations and redundancy into one direct positive action; repair dislocated relative clauses and `-nya` antecedents to restore clear causal order.
4. **Verify doubtful collocations against external evidence.** When a phrase feels like translated English and its naturalness is uncertain, check reputable Indonesian references (KBBI, Badan Bahasa, national editorial media) if web search is available; if unattested or structurally awkward, simplify to a direct base verb.
5. **Reconstruct cohesively in one pass (EDIT / RECONSTRUCT mode).** Rewrite whole paragraphs cleanly (not word-by-word patching) in clear formal-simple Indonesian that sounds natural when spoken to a colleague, using canonical S-P-O-K, Type-2 passive, or natural topic-comment order without inventing fictional human actors or altering facts, numbers, dates, or negation polarity.
6. **Cold read & dual verification.** Re-read the output independently to catch residual calques or relational drift. When `python3` is available, run:
   ```bash
   python3 .agents/skills/id-prose/scripts/check_sentences.py <output-file> --genre <narrative|expository>
   python3 .agents/skills/id-prose/scripts/prose_language_lint.py <output-file>
   python3 .agents/skills/id-prose/scripts/fact_diff.py <original-file> <output-file>
   ```
   `check_sentences.py` and `prose_language_lint.py` are advisory (always exit `0`). `fact_diff.py` is the sole hard language parity gate (Channel A entities/numbers/Roman numerals and Channel P negation polarity): skip it only when `python3` is absent (performing manual fact comparison instead); when `python3` runs it and returns nonzero, resolve the drift before finalizing. Log any durable new prose lesson via `session-log`.

## Rules & Boundaries

- Meaning and causal clarity always outrank sentence-length metrics; never chop clear long sentences artificially.
- Never invent fictional human actors or alter original facts, entities, numbers, dates, claim certainty, or negation polarity.
- Never introduce literary affectation, bureaucratic machine-speak (`telah dilakukan perubahan`), physical metaphors on abstract concepts, or forced Indonesianizations into working prose; preserve established foreign working terms.
- Never overwrite the source file without explicit instruction, and never edit files outside the requested target text; `fact_diff.py` is the sole blocking gate on the language layer.

## Output & Verification

1. **AUDIT mode:** paragraph-by-paragraph L1–L3 and meaning findings, verdict (`pass` or `needs-work`), and concise repair directions without mutating files.
2. **EDIT / RECONSTRUCT mode:** output written safely to `<name>-edited.md` (unless source overwrite was explicitly requested), free of English calques, artificial inanimate subjects, light verbs, and forced Indonesianizations per `writing-style/prose-writing-style.md`.
3. When `python3` is available, `fact_diff.py` exits `0` (or manual factual parity is verified when `python3` is absent) and all `check_sentences.py` / `prose_language_lint.py` flags have been reviewed; report key changes (`original excerpt → issue → fix`) and fact-check status concisely.
