# Authorship Framing, Red-Team Provocation, and Baseline Promotion (`D13`)

Lazy-loaded Layer 1 protocol for `id-prose`. **100% Python-free**, English instructions with illustrative Indonesian examples; runs strictly before `SKILL.md` Step 2 only when triggered below.

## 1. Trigger Scope, Invariants, and Context Hygiene (`D13`)

- **Lazy-load boundary (*Routing != permission*):** Load **only** for `Draft from scratch` or explicit owner-authorized `structural edit`. Never auto-load on `Edit / reconstruct` (without structural mandate), `Summarize`, `Register shift`, `Fountain (action only)`, or read-only `AUDIT` — even on mixed requests (those stay bound to `D01`–`D04`, `G1`–`G5`, frozen `DIALOGUE_BLOCKS`, and zero-write `AUDIT`). In `AUDIT`, report authorship, content, or wedge-word gaps diagnostically in chat only under `AUDIT-*` verdicts (never `NEEDS-CLARIFICATION` or `BLOCKED-EVIDENCE`).
- **Evidentiary boundary (*Extraction != evidence*):** Raw discussion notes, scratchpads, guesses, red-team objections, and ungrounded draft inventions **never** become `D01`, Step 3 search queries, or `notes/korpus-id-prose/` records.
- **Logical boundary (*Coherence != causation*):** Use wedge words (`karena`, `meskipun`, `sehingga` / `because`, `although`, `so`) strictly as **diagnostic probes** on a **material argumentative link the text requires or implies** (e.g., juxtaposition masquerading as an argument) where `D01` cannot establish it; never insert invented links, and always **preserve valid noncausal sequences** (temporal sequences like `"Rina masuk. Lalu ia duduk."`, Fountain beats, lists, elaborations). Outside `AUDIT`, flag missing required argumentative links as `NEEDS-CLARIFICATION`.
- **Targeted pre-read only:** Consult only `Preferensi Gaya (Akumulatif)` in `writing-style/prose-writing-style.md` (within bounded budgets) and topic-relevant facts from `.agents/Memory.md` / `.agents/memory/`. Never bulk-scan `.agents/Incidents.md` as author voice, and never copy or paraphrase `PERSONA-PEMILIK.md` into drafts, scratchpads, or shareable outputs.

## 2. Stage 1A — Owner Substance Extraction (Two Entry Paths)

Extract the human substance only the owner can supply via the lower-friction path:

- **Path A — Raw Owner Input:** Accept a raw voice-dictation transcript or rough author notes first; extract the 4 locks while preserving authentic phrasing and anecdotes, asking **only** for missing locks.
- **Path B — Focused 4-Lock Interview (max 4 locks; avoid interview fatigue):**
  1. **One arguable central claim:** One sentence near the opening someone could argue against (*claim*), not a broad *subject*.
     - *Subject:* `"Pengalaman memakai agen AI untuk menulis."`
     - *Claim:* `"Draf penuh dari agen AI sering terlihat rapi tetapi gagal dibaca sampai habis karena tidak membawa pengalaman spesifik penulisnya."`
  2. **One concrete target reader + context gap:** One specific reader (role/stage), what they know, stale beliefs/misconceptions to correct, and whether direct address (`Anda`/`kamu`) fits when no specific actor is named (replacing naive-reader-only assumptions in `Draft from scratch`).
  3. **Lived owner evidence:** Personal experience, own measurements/numbers, mistakes made, anecdotes, a change of mind, or beliefs the owner will defend publicly — never fabricated or padded with vague `"riset menunjukkan"` attributions.
  4. **Information span/density & narrative/essay structure:** Fit structure to genre — e.g., narrative arc (*Save the Cat* beats) for popular storytelling vs. argument arc for essays/opinions; never force one rigid formula across genres.
- **Scratchpad rule:** Log framing spanning `>= 3` turns or repeated revisions to `.agents/sessions/YYYY-MM-DD--<topic>-scratchpad.md` via `scratchpad`; skip for 1–2 turn framing.

## 3. Stage 1B — Pre-Draft Red-Team Provocation (1–2 Short Rounds, Tiered)

Run **4 audit lenses** on the outline in 1–2 concise rounds before full drafting:

1. **Copy-paste fluff test (*content problem* vs. *writing problem*):** Run and report **independently of Lens 3**. Flag any section pasteable unchanged into someone else's article explicitly as a **content problem** (not a wording/style problem), even when a wedge-word gap also appears. If predominantly generic fluff without lived owner evidence, halt with `NEEDS-CLARIFICATION` (content gap) instead of polishing fluff.
2. **Claim vs. subject unity:** Flag drift away from the single central claim into generic background.
3. **Wedge-word probe:** Probe adjacent claims with `karena`, `meskipun`, or `sehingga` **only** when a material argumentative link is required or implied (e.g., `"Benchmark-nya sudah jenuh. Modelnya tetap gagal di produksi."`). Preserve valid noncausal sequences (temporal, Fountain beats, lists, elaborations) and never insert invented links; flag `NEEDS-CLARIFICATION` (outside `AUDIT`) if absent from `D01`.
4. **Stance & strongest counter-argument:** Reject safe both-sides hedging (*playing both sides*). Always emit an **explicit owner-facing strongest-objection line** naming the strongest concrete counter-argument or edge case where the claim breaks, asking the owner to rebut with evidence, disclose honest bias/uncertainty, or explicitly concede (*cede the point*) — **mandatory even when the owner's notes already state a clear stance**.

**Tiered execution (owner-authorized delegation only; mandate restricted strictly to argument logic and originality — never sterilizing authentic voice or quips):** **Tier 1:** verified, owner-authorized Herdr `os-sandbox` peer brains; **Tier 2:** verified, owner-authorized native subagents (`advisory`); **Tier 3:** sequential `role-switching` (`enforcement_achieved = honor`, `new chat` boundaries), never claiming independent review.

## 4. Stage 1C — Clean Two-Layer Baseline Promotion & Macro Checks

- **`Draft from scratch` only:** Promote finalized owner facts, lived evidence, rebuttals/concessions, and chosen structure (stripped of dead ends/rejected ideas) into one clean **Owner-Approved Baseline (`v1`)** (e.g., `work/<topic>-brief.md` or an approved Baseline block) and produce an initial grounded draft before `SKILL.md` Step 2. Raw scratchpads **never** serve directly as `D01`.
- **Explicit `structural edit` (`Edit / reconstruct`):** Retain **original `D01`** (original text + author intent + individually owner-approved deltas); the `v1`/`v2` plan is a **structural overlay only**, never replacing `D01`. Map and snapshot the **original text** at Step 2, and apply the first rewrite **only at Step 5** after Steps 3–4.

### Two-Layer Baseline Discipline (No Autonomous Self-Heal)

- **Factual & lived-experience layer:** Immutable once locked unless explicitly amended by the owner (record delta and recheck dependent spans).
- **Structural/ordering layer:** Versioned (`v1 -> v2`). Radical reorganization (moving paragraphs, cutting prideful fluff, unearthing the buried core sentence) requires explicit owner approval — never silent agent self-healing of `D01`.

### Three Macro Checks Before Locking the Initial Draft

1. **Flow prediction & anti-heading-list check:** Opening invites the second sentence (scene, fact, number, claim, or leading question — not a definition or intent announcement); each paragraph answers the prior question or sets up the next even without headings.
2. **Concrete callback ending:** Stop when complete by returning to one concrete point; reject laundry-list recaps and forced clever/quotable closing lines.
3. **Defensive vs. honest hedging:** Cut timid/insecure hedging with owner approval; keep genuine epistemic uncertainty (`mungkin`, `saya kira`) so prose stays human.

## 5. Explicit Non-Dependency on Third-Party AI Detectors

Never require or depend on external commercial AI-detection services (e.g., Pangram). Verify originality and lived voice locally and Python-free via Stage 1B and `SKILL.md` Step 6 cold review (including anti-over-smoothing).
