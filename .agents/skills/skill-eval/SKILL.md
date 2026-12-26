---
name: skill-eval
description: >-
  Run baseline-first empirical evaluations for Carik factory and app-build skills using a Python-free manual baseline path plus an optional fail-open CLI/stdlib/agent-eval-loop track with SHA256SUMS, isolated omp runs, Track A/B grading, and Holm tiers. Use when the owner says "evaluasi skill", "uji skill", "skill-eval", or before iterating on any skill.
---

# skill-eval

## Purpose

Establish a reproducible, baseline-first standard operating procedure for evaluating Carik factory and `app-build` skills before promoting any new draft or revision. The primary path runs 100% Python-free using locked text copies, calibrated manual controls, before/after comparison, and descriptive-only reporting. An optional, fail-open automated CLI/Harbor track adds cryptographic `SHA256SUMS` freezes, isolated `omp` runs, automated code/LLM graders, Holm-Bonferroni policy tiers, and vault-local `work/verification/tools/agent-eval-loop/` integration while preserving the one-way sterility boundary toward `.agents/skills/CARIK-SKILLS-FORMAT.md` and the public Knowledge Work package.

## Procedure

1. **Classify the target skill and arm matrix (before drafting or editing).**
   - Assign exactly one primary evaluation track:
     - **Track A (Rule / Format / Deterministic):** skills governed by concrete structural, schema, path, label, status, or command rules (e.g., `id-prose` structural rules, `incident`, `debt`, `bootstrap`, `update-carik`, `markdown`, `canvas`, `show-visual`, `make-pdf`, `backup-drive`, `branch-scope`, `pane-management`, `skill-eval`).
     - **Track B (Creative / Interview / Judgment):** skills governed by conversational discipline, prose judgment, or multi-turn user guidance (e.g., `extract-taste`, `owner-persona`, `carik-guided-goal`, `create-carik-skill`, `grill-with-docs`, `notulen`, `plain-language`, `reframe-problem`, `sharpen-brief`, `recommend`).
   - Select the required arm matrix:
     - **New skill (`A / C`):** lock the Phase 0 suite and capture `arm_a_noskill` (`A`, neutral base prompt only) before drafting `SKILL.md`; draft the skill, then score `arm_c_candidate` (`C`) on the identical locked suite. Record `arm_b_original = N/A` and `candidate / original` cost ratio (`C/B`) `= N/A` (never fabricate a synthetic `B` baseline). After accepting v1, lock a snapshot copy (and commit/file SHA-256 when using CLI) as the future `arm_b_original` before any later iteration.
     - **Skill revision (`A / B / C`):** capture `arm_a_noskill` (`A`), `arm_b_original` (`B`, locked pre-edit `SKILL.md` snapshot), and `arm_c_candidate` (`C`, revised `SKILL.md`).
     - **Optional catalog interference (4-arm):** `none`, `only-target`, `batch-all`, and `batch-minus-target` when checking cross-skill trigger or rule collisions.

2. **Pass the Phase 0 Mandatory Readiness Gate (100% Python-free primary gate; blocks all skill edits).**
   Create `work/verification/<eval-slug>/suite/` and pass all four manual readiness checks before mutating any target `SKILL.md`:
   - **Locked baseline copies & provenance:** Author open-ended discriminating cases (never verdict-only ceiling prompts) and save locked copies of every case file, negative control, rubric, and (for revisions) the pre-edit `SKILL.md` under `work/verification/<eval-slug>/suite/`. When retesting `DEBT-0029` pilot cases, copy them from `.agents/sessions/2026-12-19--skills-eval-scratchpad.md` or `handoff/HANDOFF-skills-eval-disposition-2026-12-19-021500.md` into `suite/` because git-ignored session files do not travel in Git. Treat `suite/` as strictly read-only once baseline capture starts; any post-lock change invalidates earlier arm comparisons and requires a new versioned suite ID.
   - **Negative controls:** Include at least one negative control per targeted rule or behavior (clean input that must pass unchanged, out-of-scope trigger that must not fire the skill, or refusal boundary where sensitive values must never be echoed).
   - **Contamination guard:** Verify zero fixture text, expected answers, or test-specific keywords appear inside the target `SKILL.md` or shared prompt templates, and confirm `arm_a_noskill` contains zero target-skill instructions.
   - **Manually calibrated controls:** Before scoring live outputs, test the rubric and checks by hand against synthetic `good / empty / near-miss` examples (Track A) or positive and negative calibration pairs (Track B) to catch false negatives or ambiguous criteria. Record any check that cannot be executed or evaluated cleanly as an explicit error, never as a `0` score.

3. **Run the primary manual evaluation (100% Python-free, zero CLI or checkout required).**
   - Capture raw text outputs for every required arm (`A` before drafting and `C` after drafting for new skills; `A`, `B`, `C` for revisions) into `work/verification/<eval-slug>/trials/` using clean, uncontaminated contexts. Never run `arm_a_noskill` inside a Herdr peer pane: every Herdr peer brain loads `brave` by contract (`.agents/skills/pane-management/SKILL.md`), which contaminates no-skill baselines.
   - Compare before and after text directly by track without scripts:
     - **Track A (manual):** Check concrete structural, format, path, label, status, forbidden-token, and negative-control rules against the locked rubric, and manually inspect every failing case before blaming the skill (separating genuine skill misses from rubric false negatives).
     - **Track B (manual):** Check behavioral invariants by hand (single question per turn, no premature draft before recap approval, zero unguided option menus, zero secret echoing even in refusals), perform blind arm-anonymized reordered comparative review anchored by human review, and log any rubric-missed defects separately without retroactively re-scoring earlier trials.
   - Measure output length cost ratios (`C/A`, plus `C/B` for revisions or `C/B = N/A` for new skills) from the captured text outputs to expose quality-neutral verbosity inflation.
   - Write `work/verification/<eval-slug>/report.md` with raw before/after comparisons, calibrated control notes, manual miss audit, length ratios, `tool_mode: text-manual`, and an explicit **exploratory / descriptive-only** label (never claim statistical significance from manual runs).

4. **(Optional fail-open) Automated CLI / Python / Harbor evaluation track.**
   Skip this step cleanly and complete the evaluation via Steps 1–3 whenever `python3`, `omp`, or local evaluation tools are unavailable. Never auto-clone, `git pull`, or install third-party software without explicit owner authorization:
   - **Cryptographic freeze & automated `--self-test`:** Write `work/verification/<eval-slug>/suite/SHA256SUMS` covering every case file, fixture, rubric, and grader script before any skill edit, and re-verify before and after every arm run (`0` drift). Calibrate automated Track A code validators via `--self-test` on `good / empty / near-miss` synthetic controls (minimum `6 good / 6 empty / 6 near-miss`), and calibrate Track B LLM graders on positive and negative calibration pairs. **Any unrunnable grader is recorded under `errors`, never as a `0` score.**
   - **Runtime selection (vault-local `agent-eval-loop` or Python stdlib fallback):** Check whether `work/verification/tools/agent-eval-loop/` exists and verify `git -C work/verification/tools/agent-eval-loop rev-parse --short HEAD` equals `c1c2d56`. When absent or mismatched (default in spawned `app-build` children), fail open to Python stdlib (`hashlib`, `json`, `math.comb`, `subprocess`, `tempfile`) with zero external dependencies.
     - *Native container-free layout (`c1c2d56` verified):* Use `work/verification/tools/agent-eval-loop/skills/start/template/bin/` (`freeze.py`, `check_task.py`, `summarize.py`, `check_trajectory.py`, `check_candidate.py`), emitting run `result.json` plus per-trial `result.json`, `verifier/reward.json`, `verifier/feedback.json` (required by `check_task --results`), `verifier/errors.json`, and optional `agent/trajectory.json`. Keep `runner_id` identical across matched before/after pairs and change `runner_id` whenever execution or grading changes.
     - *Optional containerized Harbor path:* Run a provider-key preflight first (`harbor-provider-preflight.txt`) and report `BLOCKED` if required keys are absent. Set `[metadata.relai].agent_neutral = true` on Harbor task configs so `summarize.py` does not misclassify nop/oracle trials as runtime failures. Account for `podman-compose 1.6.0` lacking `cp` (Harbor falls back to a tar stream).
   - **Isolated `omp` runner & provenance (`run-manifest.json`):** Execute every automated `omp` trial from a fresh empty temporary `cwd` (`tempfile.TemporaryDirectory`, never the vault root or any folder containing `AGENTS.md` or `.agents/`):
     ```text
     omp -p --no-session --no-tools --no-skills --no-context-files \
       --model <model-id> --system-prompt <arm-prompt-text> <user-prompt>
     ```
     If a shared first-line format directive is used across arms, keep it byte-identical, pin `shared_format_directive_sha256`, record it as a protocol version change, and never compare runs with it directly against runs without it. Write `work/verification/<eval-slug>/run-manifest.json` capturing: `suite_id`, `suite_sha256sums`, `track`, `runner_id`, `command_flags`, `cwd_mode`, `model`, `n_trials`, `pre_registered_family_m`, `arm_skill_source`, `arm_skill_sha256`, `arm_system_prompt_sha256`, `arm_system_prompt_chars`, `shared_format_directive_sha256`, `tool_mode` (`agent-eval-loop@c1c2d56` | `stdlib-fallback` | `text-manual`), and `errors`. Explicitly disclose both isolation residuals in `report.md`: (a) whether tool absence was *enforced-by-flag* (`--no-tools`) or *trace-observed* (`agent/trajectory.json`), and (b) whether `--system-prompt` replace-vs-extend semantics were verified by a versioned probe or disclosed as unverified-but-identical across arms.
   - **Automated Track A/B grading & pre-registered Holm-Bonferroni policy tiers:** Run Track A code validators (with manual inspection of every failing trial) or Track B code structural invariants plus blind dual LLM graders (reordered arm-anonymized items, mandatory per-failure rationales, manual audit of disagreements, human review anchor, separate rubric-missed defect log). Pre-register family size `m` before running trials (`m = cases * pairwise_arm_comparisons` or `m = 1` for one primary aggregate endpoint) and apply Holm-Bonferroni step-down correction using two-sided Fisher's exact test (`alpha = 0.05`) under these policy tiers (with exact first-step feasibility maxima `floor(0.05 * C(2n, n) / 2)`):
     - `n < 6` (e.g., `n = 5`, `p_min = 0.007937`, exact first-step max `6`): **exploratory / descriptive-only**; per-case significance claims are forbidden.
     - `n >= 6` (`p_min = 0.002165`, exact first-step max `23`): policy tier for `m <= 12`.
     - `n >= 7` (`p_min = 0.000583`, exact first-step max `85`): policy tier for `m <= 36`.
     - `n >= 8` (`p_min = 0.000155`, exact first-step max `321`): policy tier for `m > 36`.
     Treat pooled pass rates across repeated trials of the same cases as **strictly descriptive**; naive pooled Fisher significance is forbidden without a cluster-aware analysis (such as a case-level paired test or cluster bootstrap). Report median and mean answer-cost ratios (`C/A`, plus `C/B` or `N/A`) alongside pass rates.

## Rules & Boundaries

- Conform strictly to `.agents/skills/CARIK-SKILLS-FORMAT.md` as a one-way format specification (`0` `agents/openai.yaml` files, `0` global directory dependencies, Python-free primary procedure). Never add references to `skill-eval`, `agent-eval-loop`, or `relai` inside `.agents/skills/CARIK-SKILLS-FORMAT.md`, `.agents/skills/create-carik-skill/SKILL.md`, or any public participant package file.
- Never edit a target skill before Phase 0 (locked baseline suite copies, negative controls, contamination guard, and calibrated controls — plus `SHA256SUMS` and automated grader `--self-test` when using the optional automated track) passes and baseline arms are captured.
- Never silently score an unrunnable check or grader as `0`; record it as an error and halt promotion until repaired.
- Never run `arm_a_noskill` inside a Herdr peer pane (which loads `brave`), and never claim statistical significance from manual runs, from automated runs at `n < 6`, or from naive pooled Fisher p-values across correlated case repeats.
- Never auto-clone, `git pull`, or install third-party evaluation software without explicit owner authorization (`AGENTS.md`).
- Never bundle `work/verification/tools/agent-eval-loop/` or `work/verification/` run outputs into Git or into the public participant ZIP.
- Enforce `anti-sycophancy`, `brave`, and `confidence` (`E3` primary-evidence rubric; observed pass rates and Holm statistics remain strictly descriptive unless calibrated) before recommending `KEEP`, `IMPROVE`, `MERGE`, `RETIRE`, or `REBUILD`.

## Output & Verification

1. **Primary manual deliverables & checks (100% Python-free, always required):**
   - Locked baseline folder `work/verification/<eval-slug>/suite/` containing the unmodified cases, negative controls, rubric, and (for revisions) pre-edit `SKILL.md` snapshot.
   - Calibrated control check notes (`good/empty/near-miss` or Track B positive/negative pairs) with zero unrunnable errors.
   - Raw arm outputs under `work/verification/<eval-slug>/trials/` and `work/verification/<eval-slug>/report.md` documenting before/after text comparison, manual miss audit, answer-cost ratios (`C/A`, `C/B` or `N/A`), separate rubric-missed defect log (if Track B), `tool_mode: text-manual`, and explicit `exploratory / descriptive-only` labeling.
   - Verify by direct file readback that `suite/` was untouched across arms and every claim in `report.md` traces directly to raw trial files.
2. **Additional deliverables & checks when the optional automated CLI/Harbor track is used:**
   - Re-verify `suite/SHA256SUMS` matches before and after all arm runs (`0` drift).
   - Confirm automated grader `--self-test` passed with zero unrunnable errors and `errors` is empty in `run-manifest.json` (plus `verifier/errors.json` empty and `check_task.py --results` passing against `verifier/feedback.json` when using native `agent-eval-loop@c1c2d56`).
   - Confirm `report.md` records Holm-corrected verdicts (or exploratory/descriptive-only label), isolation-residual disclosures, and median/mean answer-cost ratios traced directly to raw trial logs.
