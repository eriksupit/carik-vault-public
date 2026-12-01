---
name: deepseek-runner
description: >-
  Run vault governance hooks under DeepSeek Harness at turn and tool boundaries by invoking .agents/hooks/deepseek-adapter.py with a fail-open python3 guard. Use when running under DeepSeek Harness or when the owner says "jalankan hook deepseek", "cek deepseek runner", or "aktifkan adapter deepseek".
---

# deepseek-runner

## Purpose

Run vault governance hooks under DeepSeek Harness (DSH) at every turn and tool boundary, because DSH has no built-in hook launcher. The DeepSeek agent invokes `.agents/hooks/deepseek-adapter.py` explicitly with a fail-open `python3` guard so `## Goal Contract` enforcement and governance reminders stay active consistently.

## Procedure

1. **Use the standard launcher with the fail-open `python3` guard:**
   ```bash
   command -v python3 >/dev/null 2>&1 || exit 0; echo '<payload-json>' | python3 .agents/hooks/deepseek-adapter.py <mode>
   ```
   The `command -v python3 >/dev/null 2>&1 || exit 0` guard ensures hosts without `python3` skip hooks cleanly (exit 0) instead of failing with 127, while passing the adapter's exit code through unchanged when `python3` is present.
2. **Invoke the adapter at five lifecycle boundaries:**
   - **Turn start (`pre-prompt`):** pass `{"session_id","prompt"}`; read `injectSteps[].ephemeralMessage` and apply it in context (including posting `## Goal Contract` via `define-goal` before the first mutation).
   - **Before tool (`pre-tool`):** pass `{"session_id","tool_name","tool_input":{...}}` before `read`/`write`/`edit`/`bash`/`glob`/`grep`/`read_image`. If output contains `decision:"deny"`, **cancel the tool call** and follow the reason (e.g., post `## Goal Contract`, stay within vault boundaries, avoid broad Git staging).
   - **After write/edit (`post-tool`):** pass `{"session_id","tool_name","tool_input":{...}}` and apply any frontmatter reminder returned.
   - **Before ending turn (`stop`):** pass `{"session_id","last_assistant_message"}`. If `decision:"continue"`, resolve open incidents and re-check before closing the turn.
   - **On skill load (`record-skill`):** pass `{"session_id","skill"}` for lightweight telemetry.
3. **Prioritize two core gates:** (a) `goal-contract-gate.py` on `pre-tool` `write`/`edit` reading `$DSH_SESSION_JSONL`, and (b) `governance-reminder.py` on `pre-prompt`.

## Rules & Boundaries

- The adapter is **DeepSeek-keyed**: without `DSH_SESSION_ID`, `DSH_HOME`, or `DSH_SESSION_JSONL` in the environment, it exits silently so Claude Code, Codex, and Antigravity are unaffected.
- Always preserve `command -v python3 >/dev/null 2>&1 || exit 0` so activation parity and Python-free hosts stay safe.
- Because the agent invokes the adapter manually, treat invocation as advisory — never claim hard runtime enforcement; the underlying audit trace remains the host-written session log.
- Always obey real policy violations returned by the adapter (`decision:"deny"` or `continue`).

## Output & Verification

1. Confirm every mutating turn and tool boundary in DSH passed through `deepseek-adapter.py` with decisions applied.
2. To verify hook contracts locally when `python3` is available, run:
   ```bash
   python3 -m unittest discover -s .agents/hooks -p "test_*.py"
   ```
3. Report hook execution status or any `deny`/`continue` reason concisely when an action is held.
