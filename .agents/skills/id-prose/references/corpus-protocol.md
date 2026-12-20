# Privacy-Safe Comparable Evidence, Vault Corpus Protocol, Gates, and Helper Boundaries

This reference defines the evidence, corpus, review, verdict, helper, and dual-layout contracts (`D05`–`D09`, `D12a`–`D12b`) for `id-prose`.

## 1. Privacy-Safe Browsing and Contextual Comparability (`D05`)

- **Privacy boundary:** Formulate external search queries strictly from communicative function and generic domain phrasing (e.g., how Indonesian writers report a deferred committee decision). **Never** submit raw private sentences, names, personal/project identifiers, confidential excerpts, identifying detail combinations, or corpus Field 6 notes to search engines. If a query cannot be abstracted safely without exposing private context, halt that search: emit `BLOCKED-EVIDENCE` in reconstruction modes, or `AUDIT-INCOMPLETE-NO-WEB` in read-only `AUDIT` mode (never `BLOCKED-EVIDENCE` in `AUDIT`).
- **Mandatory fresh Step 3 browsing:** Every reconstruction cycle performs fresh Step 3 comparisons, even when the vault corpus already contains entries. Existing corpus entries and owner-supplied primary excerpts supplement evidence but never exempt Step 3 browsing.
- **Contextual comparability:** Read surrounding passages around every excerpt, not isolated n-grams. Match referent class/domain, communicative intent, audience, register, medium, region, and period. Exclude model-generated text, unattributed copies, machine translations, and content farms; count syndicated reprints as a single source.
- **Referent-class discipline:** String attestation fails when the referent class differs (for example, *"kadar kemurnian"* attested for 99.99% gold bullion does not license *"kadar kemurnian"* for nickel ore, where Indonesian business journalism uses *"kadar nikel"*).
- **Non-exclusive source examples:** Reputable Indonesian editorial media, KBBI, and Badan Bahasa are helpful examples, not an exclusive allowlist; authentic, register-matched Indonesian colloquial sources qualify when the target register warrants them.

## 2. Binding vs. Default Rules, Evidence Thresholds, and Precedence (`D06`)

- **Binding project rules:** Explicit user instruction for the current task, dated owner entries in `Preferensi Gaya (Akumulatif)`, `ATURAN-LOKAL.md`, or an explicit project brief.
- **Default rules:** Generic shipped `writing-style/` guidelines and calque lists. Context-matched independent corpus evidence may override a default rule for a specific span (for example, natural *"rapat berjalan lancar"*); every such override must be logged explicitly in the delivery trace.
- **Register conflict rule:** When generic shipped `prose-writing-style.md` formal-only wording disagrees with the semiformal-kolokial default/fallback rule, **semiformal-kolokial governs** unless overridden by an explicit user request or a binding project rule.
- **Evidence thresholds:**
  - Baseline substantive decision: **at least one fresh comparable source** from the current cycle's Step 3 search (one passage may justify multiple decisions when the rationale is explicit).
  - Contested, review-challenged, or default-rule-overriding choice: gather **at least two independent sources** and actively seek contrary examples. The absence of contrary examples is **not** a block (nor does it alone confer a pass).
- **Four-level conflict precedence:**
  1. Verified baseline facts and explicit author mandate.
  2. Binding project rules (if two binding rules conflict, halt with `NEEDS-CLARIFICATION`).
  3. Context-matched independent usage evidence (contextual fit and quality beat hit count).
  4. Default rules.
- **Tie-breaker and material conflict:** If two forms are equally supported and semantically/stylistically equivalent, keep the author's wording. If material conflict affects meaning or register, report competing examples and do not pass.

## 3. Vault-Local Corpus Schema (`D06`, `D12b`)

Store cumulative usage evidence in plain-text Markdown under `notes/korpus-id-prose/` relative to the active vault root (`vault/notes/korpus-id-prose/` in nested layouts). The workflow is 100% Python-free with zero mandatory hashes.

### Six Required Fields

Write **Fields 1–5 before Step 5 rewriting** and verify readback (storage failure halts reconstruction with `BLOCKED-EVIDENCE`). Complete **Field 6 after Step 6 review**.

1. **Record ID, safe query, access date:** e.g. `KRP-2026-12-20-001`, abstracted query string, `YYYY-MM-DD`.
2. **Source metadata:** Author/publisher, title, URL, publication date (if available).
3. **Excerpt and context:** Short authentic excerpt, surrounding context, referent/domain, register.
4. **Direct observation:** Literal phrasing, structure, or collocation observed in the source.
5. **Interpretation and bounds:** Usage takeaway, contrary examples found (or `none found`), and applicability bounds.
6. **Target-span rationale and review outcome (strictly vault-local):** Why this source supports or rejects the target span and what Step 6 review found. **Privacy of Field 6:** Because Field 6 may reference private target-span text, it stays strictly vault-local under `notes/korpus-id-prose/` (or `vault/notes/korpus-id-prose/`), is excluded from distributed packages, and must **never** enter external search queries.

### Corpus Hygiene

- Perform a manual duplicate check before appending to avoid identical repeat records, while retaining distinct observations from separate cycles.
- Keep illustrative design/teaching examples strictly separated from authentic browsed usage records.

## 4. Cold Review, Five Qualitative Gates, and Verdicts (`D07`–`D09`)

### Step 6 Blind/Cold Review & Step 7 Loop

- Read the candidate revision before opening the Step 2 statement map.
- When an independent reviewer is available, pass only the revision and communicative context first so the reviewer states what the text actually says before inspecting the baseline. In solo runs, label the check explicitly as `self-review`.
- Compare bidirectionally (lost vs. added meaning), run `references/meaning-equivalence.md` counterfactual probes, and verify cross-paragraph references and conclusions.
- Step 7 asks *"sudah sempurna?"*. Record specific defects. Any fixable defect returns to **Step 3** (never straight to Step 5). On retry, search for how native writers express the missing semantic or discourse element rather than bare synonyms.
- Cap futile loops: if repeated Step 7 -> Step 3 passes produce no new evidence and leave the same defect unresolved, stop at most after **three unsuccessful passes** (`STALLED`) and present one concrete decision, evidence, and recommendation. No retry count ever confers `PASS`.

### Five Qualitative Step 8 Gates (`D08`)

Pass requires **all five gates** to hold qualitatively (*"tepat nuansa dan makna sesuai korpus"* — no numerical score, no offline `PASS` exception, and missing evidence never counts as pass):

| Gate | Required Evidence |
| --- | --- |
| `G1 · Content` | Every task-required proposition traces to the fixed baseline; zero ungrounded new claims. |
| `G2 · Relations` | Scope, causality, conditions, sequence, references, and exceptions remain valid. |
| `G3 · Intent` | Speech act, certainty, stance, and focus preserved unless explicitly requested to change. |
| `G4 · Language` | Fresh context-matched corpus evidence supports diction and idea ordering; no unresolved material conflict. |
| `G5 · Process` | Browse -> corpus -> rewrite -> review order evidenced; privacy rules and protected spans respected. |

### Reconstruction Verdict States (`D09`)

- `PASS`: All five gates (`G1`–`G5`) hold. No offline exception.
- `REVISE`: One or more fixable defects -> return to Step 3.
- `NEEDS-CLARIFICATION`: Requires an owner-only decision (conflicting baseline facts, outcome-altering ambiguous intent, conflicting binding project rules, missing Fountain character voice seed, or ambiguous dual flat/nested style layout).
- `BLOCKED-EVIDENCE`: Web search unavailable, insufficient comparable evidence, safe privacy abstraction impossible, or corpus write/readback failed.
- `STALLED`: Repeated Step 7 -> Step 3 pass yields no new evidence for the same defect (hard stop at most after 3 unsuccessful passes).

### `AUDIT` Mode Contract (Read-Only, `D09`)

`AUDIT` is a read-only mode that **terminates after optional privacy-safe lookup + structural/meaning audit + chat-only verdict without entering Steps 4–9**. Never emit `BLOCKED-EVIDENCE` in `AUDIT` mode (`BLOCKED-EVIDENCE` is reserved strictly for reconstruction modes):

- Emit paragraph findings, fix directions, inline `PROPOSED-CORPUS-ENTRY` notes, and one audit verdict in chat only:
  - `AUDIT-PASS`: No material defects found within audited scope.
  - `AUDIT-NEEDS-WORK`: Concrete meaning, calque, register, or AI-tell defects found.
  - `AUDIT-INCOMPLETE-NO-WEB`: Structural/meaning audit completed, but external usage checks could not run (including when web search is unavailable or safe `D05` privacy abstraction fails during audit).
- Perform **zero** file, corpus, or `session-log` writes, and do not proceed to Steps 4–9.
- Apply the same `D05` privacy abstraction rule if performing optional browsing during audit.
- Never equate any `AUDIT-*` verdict with a reconstruction `PASS`.

## 5. Helper Script Boundaries and Dual-Layout Resolution (`D12a`–`D12b`)

- **Class B optional advisory helpers:** `fact_diff.py`, `prose_language_lint.py`, and `check_sentences.py` are strictly optional and fail-open when `python3` is absent. All semantic, lexical, polarity, and lint warnings exit `0`; `fact_diff.py` and `prose_language_lint.py` exit nonzero only on real I/O, missing-file, or invocation errors (`check_sentences.py` always exits `0`).
- **Known limits of `fact_diff.py`:** `fact_diff.py` compares proper nouns/numbers/Roman numerals (Channel A), polarity/negation token multiplicities (Channel P), and lowercase content words (Channel B, review-only). It **cannot** verify relational drift, attribution detachment, scope shifts, presupposition loss, or semantic equivalence; manual `D02`–`D04` and Step 6 cold review remain primary.
- **Dual-layout resolution:** Resolve style guides (`writing-style/` flat or `vault/writing-style/` nested) and vault corpus (`notes/korpus-id-prose/` flat or `vault/notes/korpus-id-prose/` nested) from the active vault root. If both flat and nested style directories exist and authority is ambiguous, halt with `NEEDS-CLARIFICATION` rather than mixing them. Project `universal-calques.txt` takes precedence over bundled `references/universal-calques.txt` (labeled supplement). Never overwrite local style files without explicit owner authorization.
