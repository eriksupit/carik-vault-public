# Privacy-Safe Comparable Evidence, Vault Corpus Protocol, Gates, and Helper Boundaries

This reference defines the evidence, corpus, review, verdict, helper, and dual-layout contracts (`D05`–`D09`, `D12a`–`D12b`) for `id-prose`.

## 1. Privacy-Safe Browsing, Mandatory Oracle Triggers, and Source Quality (`D05`)

- **Privacy boundary:** Formulate external search queries strictly from communicative function and generic domain phrasing (e.g., how Indonesian writers report a deferred committee decision). **Never** submit raw private sentences, raw framing scratchpads, names, personal/project identifiers, confidential excerpts, identifying detail combinations, or corpus Field 6 notes to search engines. If a query cannot be abstracted safely without exposing private context, halt that search: emit `BLOCKED-EVIDENCE` in reconstruction modes, or `AUDIT-INCOMPLETE-NO-WEB` in read-only `AUDIT` mode (never `BLOCKED-EVIDENCE` in `AUDIT`).
- **Mandatory fresh Step 3 browsing:** Every reconstruction cycle performs fresh Step 3 comparisons, even when the vault corpus already contains entries. Existing corpus entries and owner-supplied primary excerpts supplement evidence but never exempt Step 3 browsing.
- **Mandatory browse-trigger spans (cannot be bypassed with a single safe term):** In every reconstruction cycle, send EVERY occurring span from these categories to Step 3 browsing:
  1. **Metaphorical motion verbs** applied to tools, systems, or abstracts (e.g., `datang ke AI`, `datang ke [alat/sistem]`, `masuk ke dalam [konsep]`).
  2. **Doubtful or novel collocations / modifier-noun pairs** that back-translate neatly into English.
  3. **L3 contrast openers and non-inductive purpose openers** (`Kenyataannya, ...`, `Untuk menjawabnya sejak awal, ...`) and discourse scaffolds.
  4. **Mid-sentence framing colons (`#14`)**, especially paired with abstract subjects.
  5. **Foreign working terms vs. Indonesian loanwords/calques** (checking what Indonesian practitioners actually write).
  6. **Any phrasing contested in review or overriding a default rule.**
- **Mandatory contrary search (*pencarian berarah tandingan*):** Never run confirmation-only searches that merely look for hits of your own draft string. Query **how native Indonesian writers express the same communicative function** (e.g., adopting/turning to a tool, introducing a sharp reality contrast, framing a central question) and actively compare competing native phrasings against the draft. Record contrary alternatives found (or `none found after function-based search`).
- **Anti-confirmation-bias role separation:** Record what independent native sources actually write for the communicative function (**Oracle Lookup**) *before* selecting target phrasing; keep the gate check separate in Step 6 (pass only candidate revision + corpus pairs to an independent reviewer when available; label explicitly as `self-review` in solo runs).
- **Indonesian source quality anchors (3 tiers):**
  - **Tier 1 (High-trust primary anchors):** Reputable edited Indonesian journalism/essays with named editors or bylines (e.g., *Kompas*, *Tempo*, *Tirto*, *Narasi*, *Magdalene*, *Mojok* for semiformal-kolokial), official language authorities (KBBI, Badan Bahasa / EYD V), published non-fiction/books by native Indonesian authors, and authentic unedited native practitioner discussions when colloquial register warrants it.
  - **Tier 2 (Secondary corroboration only — never sole oracle):** Corporate Indonesian blogs, press releases, or institutional pages; verify original Indonesian authorship rather than localized English marketing copy.
  - **Excluded (Zero evidentiary weight):** AI-generated SEO pages, machine-translated or localized English blogs, content farms, unattributed aggregators, and scraped copies; count syndicated reprints as one source. A calque attested only on localized blogs or SEO sites does **not** prove native usage.
- **Contextual comparability & referent-class discipline:** Read surrounding passages around every excerpt, not isolated n-grams. Match referent class/domain, communicative intent, audience, register, medium, region, and period. String attestation fails when the referent class differs (for example, *"kadar kemurnian"* attested for 99.99% gold bullion does not license *"kadar kemurnian"* for nickel ore, where Indonesian business journalism uses *"kadar nikel"*).

## 2. Binding vs. Default Rules, Evidence Thresholds, and Precedence (`D06`)

- **Binding project rules:** Explicit user instruction for the current task, dated owner entries in `Preferensi Gaya (Akumulatif)`, `ATURAN-LOKAL.md`, or an explicit project brief.
- **Default rules:** Generic shipped `writing-style/` guidelines and calque lists. Context-matched independent corpus evidence may override a default rule for a specific span (for example, natural *"rapat berjalan lancar"*); every such override must be logged explicitly in the delivery trace.
- **Register conflict rule:** When generic shipped `prose-writing-style.md` formal-only wording disagrees with the semiformal-kolokial default/fallback rule, **semiformal-kolokial governs** unless overridden by an explicit user request or a binding project rule.
- **Evidence thresholds:**
  - Baseline substantive decision: **at least one fresh Tier 1 comparable source** from the current cycle's Step 3 function-based search (one passage may justify multiple decisions when the rationale is explicit).
  - Mandatory-trigger span, contested choice, review-challenged wording, or default-rule override: gather **at least two independent Tier 1 sources** and actively perform a contrary search. The absence of contrary examples after a function-based search is **not** a block (nor does it alone confer a pass).
- **Four-level conflict precedence:**
  1. Verified baseline facts and explicit author mandate.
  2. Binding project rules (if two binding rules conflict, halt with `NEEDS-CLARIFICATION`).
  3. Context-matched independent usage evidence (contextual fit and quality beat hit count).
  4. Default rules.
- **Tie-breaker and material conflict:** If two forms are equally supported and semantically/stylistically equivalent, keep the author's wording. If material conflict affects meaning or register, report competing examples and do not pass.

## 3. Vault-Local Corpus Schema & Bounded-Context Layered Learning (`D06`, `D12b`)

Store cumulative usage evidence in plain-text Markdown under `notes/korpus-id-prose/` relative to the active vault root (`vault/notes/korpus-id-prose/` in nested layouts). The workflow is **100% Python-free** with zero mandatory hashes.

### Six Required Fields & Reusable Pattern Pair Format

Write **Fields 1–5 before Step 5 rewriting** into the matching category file (`notes/korpus-id-prose/<category>.md`), update `notes/korpus-id-prose/INDEX.md` if needed, and verify readback (storage failure halts reconstruction with `BLOCKED-EVIDENCE`). Complete **Field 6 after Step 6 review**.

1. **Record ID, safe query, access date:** e.g. `KRP-2026-12-21-001`, abstracted function-based query string, `YYYY-MM-DD`.
2. **Source metadata & quality tier:** Author/publisher, title, URL, publication date (if available), and quality tier (`Tier 1` / `Tier 2 corroboration`).
3. **Excerpt and context:** Short authentic excerpt, surrounding context, referent/domain, and register.
4. **Direct observation & reusable pair (`Rejected -> Accepted`):**
   - `Rejected (pola ditolak):` exact calque or awkward pattern found in the draft.
   - `Accepted (pola asli terverifikasi):` natural Indonesian alternative attested in the authentic source.
   - `Context & Register:` communicative function, referent class, and target register.
5. **Interpretation, contrary search & bounds (`Rationale & Bounds`):** Why native usage prefers the accepted form, contrary alternatives found (or `none found after function-based search`), and explicit bounds where this swap does **not** apply.
6. **Target-span rationale and review outcome (strictly vault-local):** Why this source supports or rejects the target span and what Step 6 review found. **Privacy of Field 6:** Because Field 6 may reference private target-span text, it stays strictly vault-local under `notes/korpus-id-prose/` (or `vault/notes/korpus-id-prose/`), is excluded from distributed packages, and must **never** enter external search queries.

### Three-Layer Bounded-Context Learning (Count + Size Budgets, Zero Context Rot)

Route owner corrections and recurring prose lessons across three bounded layers so the vault learns immediately without bloating always-read prompts or mutating upstream `SKILL.md` unapproved:

1. **Layer 1 — Deterministic offload (`0` prompt tokens unless matched):** Frozen lexical calques and repeated banned phrases go into `writing-style/universal-calques.txt` or `writing-style/frasa-terlarang.txt` (with owner authorization), where `prose_language_lint.py` scans them outside the prompt context.
2. **Layer 2 — Categorized corpus + compact `INDEX.md` (`lazy lookup` with count and character budgets):**
   - `notes/korpus-id-prose/INDEX.md`: max **8 categories**, max **15 summary rows**, **<= 220 characters per summary row**, and **<= 4,000 characters total** for the index file.
   - Category files (`notes/korpus-id-prose/<category>.md`): each `KRP-*` entry **<= 1,200 characters** (bounded authentic excerpt **<= 250 characters**).
   - **Bounded-excerpt retrieval:** When opening a matching category file during Step 1 or Step 3, never load an unbounded history verbatim; inspect headings/pairs and pull at most the **5 most relevant or newest entries (<= 6,000 characters read per session)**.
3. **Layer 3 — Strict count + size caps & consolidation -> owner-approved `SKILL.md` upgrade:**
   - Keep `Preferensi Gaya (Akumulatif)` in `writing-style/prose-writing-style.md` at **<= 12 active entries**, **<= 450 characters per entry**, and **<= 5,500 characters aggregate** for the section.
   - Merge corrections that share one underlying linguistic principle into a single general rule plus categorized examples instead of appending duplicates.
   - **Pre-read & pre-append overflow handling (including GUI-only / Python-free mode):**
     - *Pre-read:* Before reading `Preferensi Gaya (Akumulatif)`, `INDEX.md`, or a category file into context, check whether the file/section exceeds its count or character budget (visually by approximate length in GUI-only sessions). If oversized, read only headings and the most relevant/recent bounded excerpts rather than dumping the full file into context.
     - *Pre-append:* Before appending a new entry, check whether adding it would exceed the count, per-entry character budget, or aggregate character budget. **Never silently delete or truncate owner-owned files.** Instead: (a) tighten the new draft entry to fit its per-entry budget first, (b) offload frozen lexical phrases to Layer 1 (`universal-calques.txt` / `frasa-terlarang.txt`), or (c) propose an owner-approved consolidation/archive pass (archiving superseded raw records to a dated archive note) and, when recurring `/incident` or saturated caps expose a structural gap, propose one **owner-approved, regression-tested `SKILL.md` upgrade** (keeping prose quality judgments outside blocking hooks).

### Corpus Hygiene

- Perform a manual duplicate check before appending to avoid identical repeat records, while retaining distinct observations from separate cycles.
- Keep illustrative design/teaching examples strictly separated from authentic browsed usage records; never fabricate web-browsed citations.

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
- `NEEDS-CLARIFICATION`: Requires an owner-only decision (conflicting baseline facts, outcome-altering ambiguous intent, conflicting binding project rules, missing Fountain character voice seed, ambiguous dual flat/nested style layout, generic content gap in `Draft from scratch` Stage 1B where the outline is predominantly copy-paste fluff without lived owner evidence, or wedge-word argumentative gap where adjacent statements require or imply a material argumentative link that `D01` cannot establish — never triggered on valid noncausal temporal/Fountain/list/elaboration sequences, and never emitted in `AUDIT`).
- `BLOCKED-EVIDENCE`: Web search unavailable, insufficient comparable evidence, safe privacy abstraction impossible, or corpus write/readback failed.
- `STALLED`: Repeated Step 7 -> Step 3 pass yields no new evidence for the same defect (hard stop at most after 3 unsuccessful passes).

### `AUDIT` Mode Contract (Read-Only, `D09`)

`AUDIT` is a read-only mode whose precedence applies from Step 1 and **terminates after optional privacy-safe lookup + structural/meaning audit + chat-only verdict without entering Steps 4–9**. Never emit `NEEDS-CLARIFICATION` or `BLOCKED-EVIDENCE` in `AUDIT` mode (including on ambiguous dual flat/nested style roots: never mix roots; report the ambiguity and any content or wedge-word gaps diagnostically in chat under `AUDIT-NEEDS-WORK`, retaining `AUDIT-INCOMPLETE-NO-WEB` strictly for unavailable or unsafe usage checks):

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
- **Dual-layout resolution:** Resolve style guides (`writing-style/` flat or `vault/writing-style/` nested) and vault corpus (`notes/korpus-id-prose/` flat or `vault/notes/korpus-id-prose/` nested) from the active vault root. If both flat and nested style directories exist and authority is ambiguous, never mix them: in `AUDIT (read-only)` mode report the ambiguity in chat under `AUDIT-NEEDS-WORK` (retaining `AUDIT-INCOMPLETE-NO-WEB` strictly for unavailable/unsafe usage checks), and in reconstruction modes halt with `NEEDS-CLARIFICATION`. Project `universal-calques.txt` takes precedence over bundled `references/universal-calques.txt` (labeled supplement). Never overwrite local style files without explicit owner authorization.
