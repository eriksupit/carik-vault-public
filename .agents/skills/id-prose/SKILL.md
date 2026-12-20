---
name: id-prose
description: >-
  Audit and reconstruct Indonesian prose and Fountain action lines around meaning equivalence, privacy-safe authentic usage browsing, cumulative vault corpus notes, and AI-tell removal, defaulting to semiformal-kolokial Indonesian. Use when asked to "rombak bahasa Indonesia", "cek translationese", "perbaiki kalimat kaku", "ubah ke S-P-O-K", or "bersihkan kalke".
---

# id-prose

## Purpose

Audit, repair, and reconstruct Indonesian prose and Fountain screenplay action lines so writers express their intended meaning in natural, context-appropriate Indonesian without importing English structures, academic stiffness, AI-tell inflation, or silent meaning drift. Consolidates calque diagnosis, logical grounding, Fountain action-line transduction (with dialogue frozen), and AI-tell triage into one self-contained Carik skill with zero external runtime dependencies. Runs 100% Python-free as its primary workflow, consulting local references (`references/meaning-equivalence.md` and `references/corpus-protocol.md`), vault style guides, and optional Class B advisory helper scripts (`check_sentences.py`, `prose_language_lint.py`, `fact_diff.py`, and `scripts/prose_style_audit.py` when present).

## Procedure

1. **Frame the task and resolve active vault paths (Step 1).**
   - Resolve style guides strictly from the active vault root: flat `writing-style/` or nested `vault/writing-style/`. If both exist and authority is ambiguous, halt with `NEEDS-CLARIFICATION` and ask the owner rather than mixing them. Consult `prose-writing-style.md`, `anti-translationese-sastra-indonesia.md`, `prose-audit-checklist.md`, `universal-calques.txt` (project `universal-calques.txt` takes precedence over bundled `references/universal-calques.txt`, which serves only as a labeled supplement), and `.agents/Indonesian-Logic-Language.md` when present. Report missing or conflicting style files explicitly.
   - Resolve the vault-local cumulative corpus directory from the same active vault root: `notes/korpus-id-prose/` (or `vault/notes/korpus-id-prose/` in nested layouts).
   - Lock the task mode (`Edit / reconstruct`, `Draft from scratch`, `Summarize`, `Register shift`, `Fountain (action only)`, or `AUDIT (read-only)`), the fixed baseline (`D01`), audience, medium, protected spans (YAML frontmatter, headings, tables, code blocks, `[[wikilinks]]`, verbatim quotes, `DIALOGUE_BLOCKS`, numbers, dates, proper nouns, established foreign working terms), and target register.
   - Apply the register and pronoun hierarchy: follow an explicit user register or binding project rule; otherwise choose formal or informal only when context clearly warrants it; use **semiformal-kolokial as both default and fallback** (including insufficient or conflicting cues, governing over generic formal-only default text). When contextual cues conflict (for example, a formal addressee paired with a casual-tone hint), **semiformal-kolokial fallback governs**: accept a respectful, natural semiformal rewrite that preserves the speech act and conditional meaning without rejecting it as overly formal or reading unstated presuppositions into polite phrasing. Professional does not imply academic. Outside direct quotations, prefer `dia` over `ia` for humans. When a pronoun is ambiguous, name the actor if the referent is certain from context; otherwise preserve source ambiguity or ask (`NEEDS-CLARIFICATION`). If drafting from scratch, produce an initial grounded draft before Step 2.
2. **Map meaning and audit defects (Step 2).**
   - Follow `references/meaning-equivalence.md` to build a numbered statement-level map covering relevant Content, Scope (attribution, modality, negation, restriction, condition), Relations, and Nuance, distinguishing unstated, not applicable, and uncertain readings. Surface baseline-vs-instruction conflicts immediately rather than altering facts silently.
   - Diagnose L1–L3 calques, logical/animacy defects (6-tuple grounding, `ter-` container anchoring, Type-2 passive slots, reasoning-led Substance principles), dispositioned AI-tells (including adapted dangling-modifier padding `#3`, corpus-only clichés `#7`, framing colons `#14`), cross-paragraph progression, and Fountain action-only constraints (freezing `DIALOGUE_BLOCKS` verbatim).
   - **Read-only `AUDIT` termination branch:** In `AUDIT (read-only)` mode, perform only optional privacy-safe usage lookup (if web is available and safe abstraction is possible) plus the structural/meaning audit, then deliver paragraph findings, fix directions, inline `PROPOSED-CORPUS-ENTRY` notes, and one chat-only verdict (`AUDIT-PASS`, `AUDIT-NEEDS-WORK`, or `AUDIT-INCOMPLETE-NO-WEB` — including when web search is unavailable or safe privacy abstraction fails during audit). Perform zero file, corpus, or `session-log` writes, and **stop immediately without entering Steps 4–9**.
3. **Always browse fresh comparable authentic Indonesian usage (Step 3 — reconstruction modes only).**
   - Follow `references/corpus-protocol.md` every reconstruction cycle, even when the vault corpus is already populated (existing corpus entries and owner-supplied primary excerpts supplement but never replace Step 3 browsing).
   - Formulate privacy-safe queries from communicative function and generic domain phrasing only; never send private passages, names, identifiers, confidential excerpts, or Field 6 notes to search engines. In reconstruction modes, if safe abstraction is impossible or web search is unavailable, halt with `BLOCKED-EVIDENCE` (`BLOCKED-EVIDENCE` is reserved strictly for reconstruction, never `AUDIT`).
   - Read surrounding passages to verify referent class/domain, intent, audience, register, medium, region, and period. Exclude model-generated text, unattributed copies, machine translations, and content farms; count syndicated reprints as one source. Gather at least one fresh comparable source per substantive decision, and at least two independent sources plus actively sought contrary examples when contested, challenged in review, or overriding a default rule. On retries after a failed Step 6 review, search for how native writers express the missing semantic or discourse element rather than bare synonyms.
4. **Record corpus learning before rewriting (Step 4).**
   - Before Step 5, manually check for identical duplicates in `notes/korpus-id-prose/` (or `vault/notes/korpus-id-prose/`), append plain-text fields 1–5 (ID/query/date, bibliographic metadata, excerpt/context/referent/register, direct observation, interpretation/contrary examples/bounds) without mandatory hashes, and verify readback. Keep illustrative examples strictly separated from authentic usage records. Storage failure halts reconstruction (`BLOCKED-EVIDENCE`).
5. **Reconstruct cohesively against the fixed baseline (Step 5).**
   - Rewrite affected spans cohesively into natural Indonesian matching the locked register and verified corpus evidence, preserving every fixed-baseline fact, scope, relation, causal chain, attribution, and protected span. Write revised output to `<name>-edited.md` by default unless the owner explicitly requested overwriting the source file.
6. **Run blind/cold review and bidirectional counterfactuals (Step 6).**
   - Read the candidate revision before opening the Step 2 map (when an independent reviewer is available, supply only the revision and communicative context first; in solo runs, label the check explicitly as self-review).
   - Compare bidirectionally against the fixed baseline (lost vs. added meaning) and run two-direction counterfactual tests per `references/meaning-equivalence.md` (any unpermitted truth-value or directive difference rejects the revision). Verify cross-paragraph references, aloud-to-colleague naturalness, and document conclusions.
   - (Optional fail-open helpers when `python3` is available — all Class B advisory, exiting `0` on semantic/lexical/polarity/lint warnings; `fact_diff.py` and `prose_language_lint.py` exit nonzero only on real I/O or invocation errors, while `check_sentences.py` always exits `0`):
     ```bash
     python3 -B .agents/skills/id-prose/scripts/check_sentences.py <output-file> --genre <narrative|expository>
     python3 -B .agents/skills/id-prose/scripts/prose_language_lint.py <output-file>
     python3 -B .agents/skills/id-prose/scripts/fact_diff.py <original-file> <output-file>
     python3 -B scripts/prose_style_audit.py <output-file>
     ```
     Treat `fact_diff.py` strictly as an optional advisory detector (it cannot verify relational, scope, attribution, aspect, or semantic equivalence; primary equivalence verification is manual).
7. **Loop check — ask *"sudah sempurna?"* (Step 7).**
   - List every concrete defect found in Step 6. If any fixable defect remains, return to **Step 3** (never jump directly to Step 5). Complete corpus Field 6 (vault-local selection rationale and review outcome) after review. If a repeated pass produces no new evidence and leaves the same defect unresolved, stop at most after three unsuccessful passes with `STALLED`, presenting one concrete decision, evidence, and recommendation. No retry count ever confers `PASS`.
8. **Evaluate five qualitative gates (Step 8).**
   - Verify all five gates qualitatively per `references/corpus-protocol.md` (`G1 Content`, `G2 Relations`, `G3 Intent`, `G4 Language`, `G5 Process`) under the qualitative criterion *"tepat nuansa dan makna sesuai korpus"* (no numerical score, no offline `PASS` exception). Assign one verdict: `PASS`, `REVISE`, `NEEDS-CLARIFICATION`, `BLOCKED-EVIDENCE`, or `STALLED`.
9. **Deliver final text or report unmet evidence gaps (Step 9).**
   - Deliver the final text only on `PASS`, accompanied by a compact trace (`span -> baseline -> corpus ID -> decision -> review result`, logging any default-rule overrides; place the trace outside the delivered text when text-only output was requested). On any non-`PASS` verdict, report the exact unmet gate, evidence gap, and recovery path. Record permanent owner style preferences in dated `Preferensi Gaya (Akumulatif)` only with explicit owner authorization; never mutate files during `AUDIT`.

## Rules & Boundaries

- Meaning equivalence and authentic context-matched Indonesian usage outrank sentence-length caps, mechanical blacklists, and numeric metrics; never pass a revision with an unpermitted meaning, scope, presupposition, distribution, focus, attribution, or condition shift.
- Never claim a reconstruction `PASS` offline or without fresh Step 3 browsing and Step 4 corpus readback; never equate an `AUDIT-*` verdict with a reconstruction `PASS`.
- Never leak private vault text, names, identifiers, or corpus Field 6 notes into external search queries or distributed packages; store corpus records strictly vault-locally under `notes/korpus-id-prose/` (or `vault/notes/korpus-id-prose/`).
- Never mutate `DIALOGUE_BLOCKS` in Fountain mode, never overwrite source files or local `writing-style/` rules without explicit owner authorization, and perform zero file, corpus, or `session-log` writes in `AUDIT` mode.
- Zero dependency on global directories, external hooks, Python, or the Obsidian desktop app; helper scripts are strictly optional Class B advisories (exit `0` on warnings).

## Output & Verification

1. **`AUDIT` mode (zero writes):** Chat-only paragraph findings, fix directions, inline `PROPOSED-CORPUS-ENTRY` notes, and one verdict (`AUDIT-PASS`, `AUDIT-NEEDS-WORK`, or `AUDIT-INCOMPLETE-NO-WEB`).
2. **Reconstruction modes (`PASS`):** Final text at `<name>-edited.md` (or owner-approved destination) plus compact trace (`span -> baseline -> corpus ID -> decision -> review result`), verified corpus entry (fields 1–6) under `notes/korpus-id-prose/` (or `vault/notes/korpus-id-prose/`), qualitative `G1`–`G5` confirmation, and optional Class B helper review notes when `python3` is available.
3. **Non-`PASS` states (`REVISE`, `NEEDS-CLARIFICATION`, `BLOCKED-EVIDENCE`, `STALLED`):** Explicit verdict, failing gate or blocker evidence, competing corpus examples when relevant, and one concrete recovery action without claiming completion.
