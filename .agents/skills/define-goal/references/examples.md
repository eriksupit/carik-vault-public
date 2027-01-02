# Worked Goal Contracts

Five task shapes, each showing the request as it arrived, the trap in it, and the
sharpened contract. Read the sharpening, not just the result — the transformation is
the skill.

---

## 1. Code fix

**Request:** "Fix the login bug, it's flaky."

**Trap:** "flaky" and "fixed" are both unobservable. A loop scored against this
terminates the moment the symptom stops appearing once — which is exactly how flaky
bugs survive a fix.

```markdown
## Goal Contract

- **Objective:** Make the intermittent login failure stop reproducing under the known trigger.
- **Completion condition:** The documented reproduction (10 consecutive logins with an expired refresh token) produces zero 401s, AND a regression test covering that path passes in CI.
- **Evaluator:** `npm test -- auth/refresh && ./scripts/repro-login.sh`
- **Out of scope:** Session-timeout UX, refresh-token rotation policy, other auth endpoints.
- **Ultimate goal:** Users stay signed in across token expiry without forced re-login (inferred from the bug report; correct me if wrong).
```

**What sharpening did:** turned "flaky" into a count (10 consecutive), and added the
regression test — without it, "stops reproducing" is satisfiable by luck.
The user named no larger aim, so the agent inferred one from the bug report and
marked it as an inference instead of leaving the field open.

---

## 2. Vault artifact (evidence-bearing)

**Request:** "Create the research artifact for the foundation stage."

**Trap:** "create the artifact" names a deliverable but no acceptance bar. The work can end
with a file that exists and is worthless.

```markdown
## Goal Contract

- **Objective:** Write the foundation-stage research artifact, at the stage the workflow currently permits.
- **Completion condition:** The artifact exists at its canonical path under `work/`, carries every field the stage schema requires, every factual claim resolves to a registered raw-kb wikilink, and no field is left as a placeholder.
- **Evaluator:** Manual readback against the stage schema checklist and `raw-kb/SOURCES.md` (portable Knowledge Work check).
- **Out of scope:** Any downstream stage's artifact; amending the upstream artifact this one distills; sibling artifacts in the same stage.
- **Ultimate goal:** Complete the foundation stage's artifact set so the next stage's gate can open.
```

**What sharpening did:** named the schema as the evaluator and banned placeholders — the
two ways a "finished" artifact is usually not finished. `Out of scope` blocks the most
likely creep (starting the downstream stage while you are already in it).

---

## 3. Research question

**Request:** "Find out why the build is slow."

**Trap:** research tasks have no natural end. Without a condition, the loop ends when
the agent gets bored, and the finding arrives hedged.

```markdown
## Goal Contract

- **Objective:** Identify what accounts for the build-time regression.
- **Completion condition:** One named cause is identified, supported by a measurement showing its share of total build time, and confirmed by a control run where removing or disabling it moves the number.
- **Evaluator:** Side-by-side comparison of baseline and control build timings with the measured delta recorded (portable check).
- **Out of scope:** Implementing the fix; optimising anything not shown to be the cause.
- **Ultimate goal:** Bring CI build time back under its previous ceiling.
```

**What sharpening did:** required a control run. A cause that is merely plausible is the
default output of an unbounded investigation; a cause that moves a number when removed
is a finding.

---

## 4. Ambiguous request

**Request:** "Clean up the documentation."

**Trap:** two readings — reformat what exists, or rewrite it for accuracy — produce
completely different work, and both are defensible.

Step 5 applies: this is a user-only gap that changes the work materially, so ask once
before posting. Where a smaller ambiguity would allow it, state the assumption inside
the contract instead of blocking.

Resolved as "reformat only":

```markdown
## Goal Contract

- **Objective:** Bring the existing docs into a consistent format, without changing what they claim.
- **Completion condition:** Every file under `docs/` has valid frontmatter, one H1, and heading levels that descend without skipping. No prose claim is altered.
- **Evaluator:** `npm run lint:docs && git diff --stat`
- **Out of scope:** Correcting stale or wrong content; adding missing docs; restructuring the navigation.
- **Ultimate goal:** Keep `docs/` consistent enough that later edits need no reformatting pass (inferred from the request; correct me if wrong).
```

**What sharpening did:** the `git diff` evaluator makes the boundary between "reformat"
and "rewrite" mechanically checkable, so the agent cannot quietly slide from one into
the other.

---

## 5. Constrained Knowledge Work prose deliverable

**Request:** "Write a short client update in Indonesian under 250 words without promising any discount, based on the Q4 rate sheet."

**Trap:** "short", "under 250 words", and "without promising any discount" leave three
silent drift points: different counters disagree on Markdown syntax, "no discount" is
ambiguous between a literal no-mention ban and a semantic ban (such as `"tanpa diskon"`),
and unanchored figures can drift away from the registered source file.

```markdown
## Goal Contract

- **Objective:** Draft the Indonesian Q4 client pricing update at `work/drafts/2027-01-q4-client-update.md` using the registered Q4 rate sheet.
- **Completion condition:** The saved draft at `work/drafts/2027-01-q4-client-update.md` has `<= 250` words measured strictly by `body_plain_v1` via `check_sentences.py --count`, passes a no-mention literal ban on `diskon`, `potongan harga`, and `promo` in body text (including quoted negations), and cites the registered `raw-kb/SOURCES.md` `source_id` for every rate figure drawn from `raw-kb/user-provided/q4-rate-sheet.md` (with headings, tables, and blockquotes manually checked).
- **Evaluator:** Post-draft verification on the saved file using `check_sentences.py --count` (`rule=body_plain_v1`), `prose_language_lint.py --rules-only=<ban-list.txt>`, and manual readback against `raw-kb/user-provided/q4-rate-sheet.md` and `raw-kb/SOURCES.md` (portable Knowledge Work check).
- **Out of scope:** Designing new pricing tiers; editing `raw-kb/user-provided/q4-rate-sheet.md`; sending the message to clients.
- **Ultimate goal:** Keep client pricing communication accurate, concise, and free of unauthorized discount commitments.
```

**What sharpening did:** locked **one** authoritative counter (`body_plain_v1`), declared
a literal no-mention ban rather than leaving quoted negations ambiguous, and scoped
`raw-kb/SOURCES.md` `source_id` traceability directly to the registered source file
inside `Completion condition` without adding a 6th contract label.

---

## Pattern across all five

Each `Completion condition` names something that would be **visibly false** if the work
were incomplete: a count, an exit status, a schema, a resolving link, a moved number, a
clean diff.

That is the whole test. Write a condition whose failure is visible, and the loop knows
when to stop.

## Worked lifecycle after a three-step contract

Each block is a new chat message. Propose the first and wait. After approval, start reading. Verify the figures before comparing periods. When the comparison period is missing, show the blocker. Resume after the owner supplies it. Check the comparison before writing and verify the note before closing.

```text
### Adaptive TODO
Progress: 0/3 done
- [ ] Read the figures
- [ ] Compare the periods
- [ ] Write the note

### Adaptive TODO
Progress: 0/3 done
- [-] Read the figures
- [ ] Compare the periods
- [ ] Write the note

### Adaptive TODO
Progress: 1/3 done
- [x] Read the figures
- [-] Compare the periods
- [ ] Write the note

### Adaptive TODO
Progress: 1/3 done
- [x] Read the figures
- [!] Compare the periods (missing comparison period)
- [ ] Write the note

### Adaptive TODO
Progress: 1/3 done
- [x] Read the figures
- [-] Compare the periods
- [ ] Write the note

### Adaptive TODO
Progress: 2/3 done
- [x] Read the figures
- [x] Compare the periods
- [-] Write the note

### Adaptive TODO
Progress: 3/3 done
- [x] Read the figures
- [x] Compare the periods
- [x] Write the note
```

Mirror blocks two through seven when supported. Without a mirror, show exactly the same messages in chat.

Revision branch: after comparison, the owner suggests a chart. Propose four steps (read, compare, chart, write) to illustrate the change. Keep the approved list and mirror unchanged: hold the original at `2/3` pending explicit approval of the revised contract and list. Only after approval show `2/4` with the chart active and the note pending. Rejection keeps the original three steps.
