---
name: id-prose
description: >-
  Reconstruct AI-generated Indonesian prose contaminated by English calques, floating deictics, or inanimate subjects into natural Indonesian using writing-style/prose-writing-style.md and optional lint/fact_diff checks. Use when the owner says "rombak bahasa Indonesia", "bersihkan kalke", "tulis ulang lebih alami", or "konversi bahasa logis".
---

# id-prose

## Purpose

Reconstruct AI-generated Indonesian prose contaminated by English calques, floating spatial deictics, artificial inanimate subjects, or wordy syntax into natural, logical, fact-grounded Indonesian prose. Grounded in the single style guide `writing-style/prose-writing-style.md`, running fully via text reasoning with an optional fail-open linter and the sole hard language gate `fact_diff.py`.

## Procedure

1. **Read the project style anchor.** Open `writing-style/prose-writing-style.md` first when present so all reconstruction follows formal-simple Indonesian register, canonical S-P-O-K, and the ban on physical metaphors for abstract concepts.
2. **Zone and protect immutable elements.** Separate YAML frontmatter/tables (leave intact), verbatim quotes (freeze completely), established foreign working terms (`commit`, `output`, `download`, `branch`), and archival names/spellings before editing prose.
3. **Identify six primary Indonesian calque categories:**
   - Spatial calques & floating deixis (anchor to real physical locations).
   - Artificial inanimate subjects (lead with actor or container, except natural phenomena/gravity).
   - Unobserved narrator mind-reading (replace with observable facts).
   - Negative explanations & redundancy (collapse into one direct positive action).
   - Light verbs & chained nominalizations (`melakukan pengangkutan` → `mengangkut`).
   - Dislocated relative clauses & `-nya` antecedents (restore clear causal order and reference).
4. **Verify doubtful collocations against external evidence.** When a phrase feels like translated English and its naturalness is uncertain, check reputable Indonesian editorial sources (KBBI, Badan Bahasa, national media) if web search is available; if unattested or structurally awkward, simplify to a direct base verb.
5. **Reconstruct cohesively in one pass.** Rewrite whole paragraphs cleanly (not word-by-word patching) using proper Type-2 passive for Persona 1/2 (`Surat itu saya tulis`, never `Surat itu ditulis oleh saya`), without inventing fictional human actors and preserving every entity, number, date, and negation polarity.
6. **Cold read & optional verification (fail-open).** Re-read the output independently to catch residual calques or factual drift. When `python3` is available, run:
   ```bash
   python3 .agents/skills/id-prose/scripts/prose_language_lint.py <output-file>
   python3 .agents/skills/anti-translationese/scripts/fact_diff.py <original-file> <output-file>
   ```
   `prose_language_lint.py` is advisory (always exits 0); `fact_diff.py` is the sole deterministic gate on the language layer guaranteeing entity, number, date, and negation parity.

## Rules & Boundaries

- Use `id-prose` for full prose reconstruction; use `anti-translationese` for targeted sentence audits and repairs.
- Never invent new human actors or alter original facts, numbers, dates, or claim certainty.
- Preserve established foreign working terms familiar to the reader; never force artificial Indonesianizations.
- Only `fact_diff.py` acts as a blocking gate; phrase linters provide advisory signals for agent judgment.

## Output & Verification

1. Output text is free of English calques, artificial inanimate subjects, light verbs, and physical metaphors on abstract concepts per `writing-style/prose-writing-style.md`.
2. When Python is available, `fact_diff.py` exits `0` (factual and negation parity intact) and all `prose_language_lint.py` flags have been reviewed.
3. Deliver the revised text (or edited file path) alongside a concise summary of key changes and fact-check status.
