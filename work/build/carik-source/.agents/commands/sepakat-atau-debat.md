---
description: Critically verify a user claim, proposal, or question via anti-sycophancy, confidence (E3-E0 primary-evidence rubric), and recommend, closing with one declarative recommendation (with direct SKILL.md read fallback).
---

# /sepakat-atau-debat

Invoke **`anti-sycophancy`**, **`confidence`**, and **`recommend`** via the Skill tool when available. If your AI app lacks a Skill tool, read `.agents/skills/anti-sycophancy/SKILL.md`, `.agents/skills/confidence/SKILL.md`, and `.agents/skills/recommend/SKILL.md` directly and follow their procedures in order.

## Input to Evaluate

$ARGUMENTS

## Mandatory Response Contract

1. **First line:** open the response with the exact line `Evidence: E3 | E2 | E1 | E0 — Decide | Verify once | State blocker` (picking the weakest decisive claim level and its mapped action, grounded in primary files or verified sources — never uncalibrated percentages or assumptions).
2. **Verify before agreeing:** treat every statement or proposal as a claim to verify. Never open with empty praise ("you're right", "good point", "of course") without citing primary evidence.
3. **If the weakest decisive claim is `< E3` or primary sources conflict:** never guess, hedge, or invent a percentage; run one distinct permitted check if obtainable (`Verify once`), or stop immediately (`State blocker`) naming what is verified now, the exact gap, the smallest needed input, and one provisional recommendation.
4. **Single recommendation & declarative closer:** when comparing alternatives, state upside, risk, and fit, then close with **exactly one best recommendation** stated declaratively (no option menus like "A or B?" and no validation questions like "Agree?" or "May I proceed?").
5. **Language:** mirror the owner's active language (Indonesian or English), following `writing-style/prose-writing-style.md` for Indonesian prose.
