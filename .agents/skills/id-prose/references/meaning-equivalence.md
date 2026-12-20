# Meaning Equivalence, Diagnostic Taxonomy, AI-Tell Triage, and Fountain Authority

This reference defines the operational semantic contract (`D01`–`D04`, `D10`), unified prose diagnostics (`D11`), AI-tell triage (`#1`–`#31`), and Fountain screenplay action-line authority for `id-prose`. All Indonesian examples below are illustrative only, not live browsing excerpts.

## 1. Source-of-Truth Boundaries and Task Modes (`D01`, `D10`)

Before editing, separate three distinct layers:

1. **Source facts/events:** What the source actually establishes.
2. **Explicit editing instructions:** What the author explicitly asks to change.
3. **Comparable Indonesian usage:** Natural phrasing verified in comparable authentic contexts (`references/corpus-protocol.md`).

Record the source or instruction basis for every permitted content change. If source facts conflict with an editing instruction, surface the conflict explicitly (`NEEDS-CLARIFICATION`); never alter facts silently and never treat a model draft as evidence. Every retry returns to the same fixed baseline. If the owner revises the baseline mid-cycle, record the delta and recheck every dependent span.

| Task Mode (`D10`) | Fixed Baseline (`D01`) | Permitted Changes |
| --- | --- | --- |
| Edit / reconstruct | Original text, author intent, explicit author corrections | Split, merge, reorder, or recast clauses. Preserve meaning, responsibility, emphasis, and causal chain. |
| Draft from scratch | Brief, source material, verified facts | Discard ungrounded draft inventions. Never present missing data as fact. |
| Summarize | Required core points for the stated summary purpose | Drop permitted supporting detail. Never drop conditions, exceptions, or attribution that alter conclusions. |
| Register shift | Content, speech act, and target register | Change address terms and formality. Never turn advice into a command. |
| Fountain (action only) | Observable events, positions, movement sequence, actors | Edit action lines only. Freeze `DIALOGUE_BLOCKS` and markers verbatim. Never add internal thoughts. |
| `AUDIT` (read-only) | Supplied text | Report findings, fix directions, audit verdict, and inline `PROPOSED-CORPUS-ENTRY` notes in chat only. Zero file, corpus, or `session-log` writes. |

## 2. Statement-Level Meaning Mapping (`D02`)

Map propositions rather than word lists. Number each affected statement (including cross-sentence statements whose references shift) and record only relevant items from four dimensions (used as a checklist, not a mandatory bureaucratic form):

1. **Content:** actor, action, target/object, time, place, quantity, and event stage; distinguish per-unit from aggregate quantities.
2. **Scope:** exact spans governed by attribution, modality, negation, restriction, or condition (`menurut`, `mungkin`, `tidak`, `belum`, `hanya`, `jika`, `boleh`, `harus`, `sebaiknya`); separate certainty degree from event completion stage.
3. **Relations:** causal direction, temporal sequence, contrast, condition, exception, and pronoun-antecedent links across paragraphs.
4. **Nuance:** given vs. new information, contrasted focus, speech act, stance, addressee, politeness, and register cues.

Explicitly distinguish **unstated**, **not applicable**, and **uncertain interpretation**.

### Pronoun and Register Rules

- **Register hierarchy:** Follow explicit user register or binding project rule; otherwise choose formal or informal only when context clearly warrants it; use **semiformal-kolokial as both default and fallback** (including insufficient or conflicting cues). Professional does not imply academic.
- **Human third-person pronoun:** Prefer `dia` over `ia` in general prose outside direct quotations.
- **Ambiguous pronouns:** When a pronoun is ambiguous and the referent is certain from context, name the actor. Fix agent-introduced ambiguity against the baseline. Preserve deliberate source ambiguity. Ask the owner (`NEEDS-CLARIFICATION`) only when divergent readings change the deliverable and cannot be preserved safely.
- **Non-human referents:** Never map English *it* to Indonesian `dia`/`ia` for non-human systems, documents, or objects; use ellipsis, noun repetition, passive restructuring, natural demonstratives, or clitic `-nya`.

*Illustrative scope example (`D02`):* *"Menurut Rina, perusahaan mungkin menunda peluncuran karena hasil uji belum memenuhi standar."* — `P1`: company delays launch (`mungkin` scopes `P1` and does not establish whether the delay has occurred). `P2`: test results do not yet meet standard (`belum` scopes `P2` and does not guarantee future compliance). `P2` is cited as the reason for possible `P1`; do not detach `P2` as narrator-verified fact when attribution is bounded to Rina.

## 3. Bidirectional Counterfactual Equivalence Testing (`D03`–`D04`)

For every altered span:

1. Construct a plausible world where the **baseline is true** and the **candidate revision is false**.
2. Test the **reverse direction**: a plausible world where the **candidate revision is true** and the **baseline is false**.
3. For advice, requests, and directives, compare the concrete action expected of the reader.

Any unpermitted difference **rejects** the revision. Failing to find a counterexample does not by itself prove a pass; wording and idea ordering must still pass corpus comparison (`G4`).

*Illustrative primary example (`D03`–`D04`):* Scenario: there was no rejection before the committee approved the proposal two days later. *"Panitia tidak langsung menyetujui usulan itu"* is true in this scenario. *"Panitia menolak usulan itu"* is false because waiting without rejecting is not rejection. Conversely, *"Panitia menunda keputusan selama dua hari"* adds an unstated duration and is rejected if the baseline omits "two days" (the two-day scenario is a test probe, not content to insert).

| Case | Baseline -> Candidate (Illustrative) | Meaning Verdict and Reason |
| --- | --- | --- |
| Presupposition | *Berhenti merokok tahun lalu* -> *Tidak merokok tahun lalu* | **Reject.** Person may still have smoked early in the year. |
| Distribution | *Masing-masing dari tiga tim menguji dua modul* -> *Tiga tim menguji dua modul* | **Reject.** Per-team distribution lost; unique module count unstated. |
| Focus | *Bukan biaya, melainkan jadwal yang menghambat* -> *Bukan hanya biaya yang menghambat* | **Reject.** Second form falsely includes cost as a blocker. |
| Attribution | *Menurut polisi, api diduga berasal dari dapur* -> *Api berasal dari dapur* | **Reject.** Source attribution and hedging removed. |
| Deictic time | *Dia datang kemarin* -> *Dia datang pada 19 Desember* | **Reject** if reference date is unverified. |
| Definiteness | *Seorang petugas datang* -> *Petugas itu datang* | **Check context.** Do not presuppose prior reader familiarity. |
| Aspect/stage | *Tim sedang dalam proses menyusun laporan* -> *Tim sedang menyusun laporan* | **Accept (meaning only).** Ongoing stage preserved cleanly. |
| Register | *Bersama ini kami sampaikan bahwa pengajuan Saudara disetujui* -> *Pengajuan Anda disetujui* | **Accept** if summary + register shift requested and sender identity is non-mandatory. |
| Condition | *Bantuan tersedia jika syarat terpenuhi* -> *Bantuan tersedia* | **Reject.** Eligibility condition dropped. |
| No-change | Text already fits intent, register, and evidence -> unchanged | **Accept.** Never rewrite merely to show activity. |

## 4. Unified Indonesian Prose Diagnostics (`D11`)

### L1–L3 Calques and Architecture

- **L1 (lexical & collocation):** translated idioms (`pada akhir hari` -> `pada akhirnya`, `mengambil tempat` -> `berlangsung`), function-word chains (`dalam rangka untuk` -> `untuk`), aspect pleonasms (`sedang dalam proses` -> `sedang`), pragmatic/dubbing dialogue calques, false friends, self-coined abstract terms, and forced Indonesianizations (`keluaran`, `unduh`, `galat`, `peramban`, `pranala` — preserve established foreign working terms familiar to the reader).
- **L2 (syntax, valency & voice):** agentive passive `di- + oleh + P1/P2` -> Type-2 passive (`Surat itu saya tulis`), parasitic prepositions on transitive verbs (`membahas tentang` -> `membahas`), artificial abstract/inanimate subjects, chained nominalizations and light verbs (`melakukan pengangkutan` -> `mengangkut`), English cleft frames (`Apa yang membuat X penting adalah Y` -> `X penting karena Y`), and English academic-abstract templates (`[Aktor] menguji apakah [abstraksi] memengaruhi [abstraksi]`).
- **L3 (discourse, deixis & animacy):** mechanical transition grids (`Sementara itu`, `Di sisi lain`), floating spatial deictics, overused `sebuah`/`tersebut`, and `dia`/`ia` for non-human objects.
- **Paragraph architecture & rhythm:** Check 9-item paragraph flow (given-to-new progression, inductive concrete opening, explicit actor/action/object/cause/effect, non-redundant root forms, literal inter-paragraph bridge), 5-scale rhythm, aloud-to-colleague check (realigned to semiformal-kolokial default/fallback), and optional inline slot-lock scratchpad for complex spans. Genre/length targets (`<=20` narrative, `<=30` expository) are **advisory telemetry only** — never chop clean Indonesian hypotaxis (`yang`, `sehingga`, `sedangkan`) to satisfy a word cap.

### Logical Grounding and Substance Principles (Reasoning-Led)

- **6-tuple grounding:** Keep actor, action, object, origin/destination (when spatial/transfer), cause, and consequence traceable without inventing fictional human actors.
- **`ter-` container anchoring & exceptions:** Anchor passive/accidental states to real actors or physical containers; respect legitimate force-majeure and somatic/natural-phenomenon subjects.
- **Substance / physical metaphors on non-physical things:** Apply via reasoning as default rules (no blocking regexes): avoid process nouns (`pe-...-an`) "walking", non-physical entities "standing" (`berdiri` except idiom `berdiri sendiri`), inanimate objects "carrying" (`memikul`/`dipikul`), and non-monetary `harga`/`ongkos`/`biaya` (except idiom `harga diri`).
- **Historical-register exemption:** Period diction is exempt only inside verbatim quotes, `DIALOGUE_BLOCKS`, or primary-source-cited spans; never license ungrounded narrator archaism.

## 5. AI-Tell Triage (`#1`–`#31` Dispositioned for Indonesian Prose)

| Disposition | Pattern IDs | Indonesian Prose Rule |
| --- | --- | --- |
| **Keep / Adapt** | `#1`, `#2`, `#4`–`#6`, `#9`–`#12`, `#15`–`#16`, `#18`, `#20`–`#27`, `#30`–`#31` | Cut inflated significance (`#1`), media/notability name-dropping (`#2`), promotional brochure tone (`#4`), vague attributions (`#5`), formulaic future-prospects (`#6`), strawman negative parallelisms `"bukan sekadar X, melainkan Y"` (`#9` — flag **only** when the denied X is a strawman nobody asserted, and run a `D03` focus counterfactual check before cutting so genuine exclusive contrasts like `"bukan biaya, melainkan jadwal"` are never corrupted), forced rule-of-three (`#10`), synonym cycling (`#11`), false `"dari X hingga Y"` ranges (`#12`), boldface clutter (`#15`), bold headers restating their line (`#16`), decorative emojis (`#18`), chatbot/cutoff artifacts (`#20`–`#21`), praise openers (`#22`), filler (`#23`), stacked hedging (`#24`), generic positive conclusions (`#25`), abstract metaphor jargon (`#26`), feeling-over-mechanism boilerplate (`#27`), adverb bloat (`#30`), and pretentious synonyms over plain words (`#31`). Any "adding voice/soul" (opinions, first-person) is gated strictly by the locked target register. |
| **Adapt** | `#3`, `#7`, `#14` | **`#3` (Adapt):** Recast English trailing `-ing` participial analysis to Indonesian dangling modifiers and empty trailing participial/relative padding (`...yang menyoroti...`, `...sehingga memastikan...`, `...yang mencerminkan...`) that add no concrete fact. **`#7` (Adapt):** Never import an English AI-buzzword list mechanically; flag Indonesian inflated clichés only when backed by context-matched corpus evidence. **`#14` (Adapt):** Flag redundant mid-sentence framing colons used as crutch connectors while preserving valid Indonesian list and explanation colons. |
| **Reject** | `#8`, `#13`, `#17`, `#19`, `#28`, `#29` | Do **not** apply English-specific bans that conflict with authentic Indonesian: English copula-avoidance framing (`#8`), em-dash ban (`#13`, conflicts with standard Indonesian *tanda pisah*), English Title Case (`#17`), curly-quote rule (`#19`), mechanical one-idea-per-sentence splitting (`#28`, conflicts with native Indonesian hypotaxis), and blanket active-voice preference (`#29`, conflicts with native `di-`/Type-2 passive). |

## 6. Fountain Screenplay Authority (Action Lines Only)

Because `writing-style/prose-writing-style.md` excludes screenplays, this section serves as the Fountain action-line style authority alongside any explicit project screenplay guide:

1. **Strict `DIALOGUE_BLOCKS` firewall:** Freeze character cues, dialogue lines, dialect, sociolect, code-switching, parentheticals, and Fountain markers verbatim. Never normalize or rewrite dialogue during action-line edits.
2. **4-step cinematic transduction (action lines only):** Reduce prose to observable physical events -> lock actor, physical position, and movement sequence -> eliminate narrator mind-reading, internal thoughts, and unfilmable abstractions -> render concise, visual Indonesian action beats.
3. **Advisory-only pacing heuristics:** Action block sizing (Courier 3-line / `<=180` chars), parenthetical length (`<=5` words), and exposition flags (`>40` words) are **advisory only** and must never mutate locked dialogue or distort observable beat clarity.
4. **Conditional screenplay safeguards:** Apply 4 Pilar Martabat, Initial Voice Seed stop-and-ask (never invent character voice if a voice seed is missing — halt with `NEEDS-CLARIFICATION`), Dual-Tier Mute Test, and `FIKSI LOGIS` epistemic tracking **only** on Fountain/screenplay tasks when the project provides the corresponding character or epistemic assets.
