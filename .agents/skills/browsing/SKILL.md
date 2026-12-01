---
name: browsing
description: >-
  Research web pages using the user's real browser through progressive enhancement (built-in harness browser tools, optional fail-open local browser helper, or user-guided flow), saving summaries to notes/ and sources to raw-kb/SOURCES.md. Use when the owner says "browsing", "buka browser", "riset di browser", or "cari di web pakai browser".
---

# browsing

## Purpose

Help the owner research web pages using a real browser on their machine (not only headless mode) and store findings cleanly as open plain-text files inside the vault. Operates safely across all 12 target harnesses (4 lay-user GUI apps and 8 CLI/ADE runtimes) via *Progressive Enhancement* without installing external software or browser extensions.

## Procedure

1. **Frame the research question and initial sources.** State what is being investigated, starting URLs or keywords, and the target information in 1–2 sentences before opening any page.
2. **Choose the browser path matching the active harness (ordered, fail-open):**
   - **Path 1 — Built-in harness browser or computer-use tool (primary when active).** Use the host app's native browser bridge to open URLs, read page contents, and follow relevant links directly.
   - **Path 2 — Owner-guided collaborative path (universal across all 12 harnesses, Python-free).** When the harness lacks an active browser tool or a page sits behind login, paywall, or CAPTCHA, guide the owner in two concrete steps:
     1. Provide the URL or search query so the owner opens it directly in their desktop browser.
     2. Ask the owner to paste relevant excerpts into chat or save the page/PDF into `raw-kb/user-provided/` for the agent to read.
   - **Path 3 — Optional fail-open local helper script (CLI with `python3` only).** When `python3` is available and Path 1 is inactive, optionally invoke `.agents/skills/browsing/scripts/browser_helper.py` (100% Python stdlib, zero installs):
     - Open a URL in the owner's default desktop browser (ask owner permission first):
       ```bash
       python3 .agents/skills/browsing/scripts/browser_helper.py open "https://example.tld"
       ```
     - List open tabs on a local Chrome DevTools Protocol port (`127.0.0.1:9222`) only if the owner intentionally enabled remote debugging:
       ```bash
       python3 .agents/skills/browsing/scripts/browser_helper.py cdp-tabs --port 9222
       ```
     - Fetch clean visible text from a public no-login page when allowed by the server:
       ```bash
       python3 .agents/skills/browsing/scripts/browser_helper.py fetch-text "https://example.tld"
       ```
     If `python3` is absent, CDP is inactive, or access is blocked, fall back cleanly to Path 2 without hard failure.
3. **Filter findings and separate facts from interpretation.** Summarize key facts answering the research question, preserve quotes and figures verbatim, and flag unverified points.
4. **Write two mandatory vault outputs:**
   - **Research summary note** at `notes/riset-YYYY-MM-DD--<topic>.md` with standard YAML frontmatter (`title`, `date`, `type: research-note`, `status: active`), containing the research question, key findings, takeaways, and source URLs with access dates.
   - **Source registry entry** in `raw-kb/SOURCES.md` recording page title, URL, access date, and access path (`harness-browser`, `user-assisted`, `cdp-user-browser`, or `public-fetch`).
5. **Verify output files** before reporting to the owner.

## Rules & Boundaries

- Never auto-install software, browser extensions, or external packages (`pip`, `npm`, `brew`).
- Never build or run ad-hoc OS screen/mouse automation outside built-in harness tools already enabled by the owner.
- Never perform sensitive browser actions without explicit step-level approval: entering passwords or auto-logging in, submitting payment/transaction forms, deleting account data, or posting content on the owner's behalf.
- Never attempt to bypass CAPTCHAs, anti-bot gates, or login walls; stop automated access and hand interaction to the owner in their own browser.
- Never copy or store session cookies, auth tokens, or credentials inside the vault.
- Keep all writes inside the vault (`notes/` and `raw-kb/SOURCES.md`) under `.agents/hooks/vault-boundary-guard.py`, with zero dependency on global directories or Obsidian as a runtime.
- Follow `anti-sycophancy` and `confidence`: never fabricate contents of pages that failed to load; report failed URLs and reasons honestly.

## Output & Verification

1. Research summary note saved at `notes/riset-YYYY-MM-DD--<topic>.md` and all source URLs registered in `raw-kb/SOURCES.md`.
2. Read back both files to verify titles, URLs, access dates, and findings match actually accessed pages (with zero leaked cookies or credentials).
3. Report declaratively in the owner's active language: note path in `notes/`, count of sources added to `raw-kb/SOURCES.md`, browser path used, and any page access blockers.
