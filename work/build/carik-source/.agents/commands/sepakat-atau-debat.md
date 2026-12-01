---
description: Critically verify a user claim, proposal, or question via anti-sycophancy, confidence (>95% on primary evidence), and recommend, closing with one declarative recommendation (with direct SKILL.md read fallback).
---

# /sepakat-atau-debat

Invoke **`anti-sycophancy`**, **`confidence`**, and **`recommend`** via the Skill tool when available. If your AI app lacks a Skill tool, read `.agents/skills/anti-sycophancy/SKILL.md`, `.agents/skills/confidence/SKILL.md`, and `.agents/skills/recommend/SKILL.md` directly and follow their procedures in order.

## Input to Evaluate

$ARGUMENTS

## Mandatory Response Contract

1. **First line:** open the response with the exact line `Confidence: NN%` (`NN` integer 0–100) grounded in primary evidence (files, documents, or verified sources — never assumptions).
2. **Verify before agreeing:** treat every statement or proposal as a claim to verify. Never open with empty praise ("you're right", "good point", "of course") without citing primary evidence.
3. **If confidence ≤95%:** never guess or hedge; name the specific evidence gap and the next concrete verification step (or escalate transparently if only the owner can close the gap).
4. **Single recommendation & declarative closer:** when comparing alternatives, state upside, risk, and fit, then close with **exactly one best recommendation** stated declaratively (no option menus like "A or B?" and no validation questions like "Agree?" or "May I proceed?").
5. **Language:** mirror the owner's active language (Indonesian or English), following `writing-style/prose-writing-style.md` for Indonesian prose.
