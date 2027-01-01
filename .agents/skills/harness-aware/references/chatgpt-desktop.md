---
harness: chatgpt-desktop
surface: desktop-app
verified_date: 2026-12-17
official_docs:
  - https://help.openai.com/en/articles/9275200-using-the-chatgpt-macos-app
  - https://help.openai.com/en/articles/10003026-windows-app-release-notes
---

# Harness Card — ChatGPT Desktop App & ChatGPT Work (macOS & Windows)

ChatGPT Work's observed `$` picker did not show Project skills. Skill Installer can list files but installs beyond this vault (`owner-action` only). Never run it during fit. Open the vault root in Codex Desktop for native `$guided-goal` → Project, or read `.agents/skills/guided-goal/SKILL.md` directly in Work. Neither folder access nor manual reading proves autocomplete.

## Detection Signals
- **Surface:** ChatGPT Desktop GUI (macOS or Windows) connected to a local folder / local project, or **ChatGPT Work** when the live `collaboration` tool surface is exposed. Note: ChatGPT web and mobile apps CANNOT open local disk folders directly; do not conflate ChatGPT Work with Codex CLI (`references/codex-cli.md`).
- **Tool surface:**
  - **Standard ChatGPT Desktop:** Local folder read/write inside the owner-permitted directory; no local hook runner, no guaranteed terminal/Python execution, and no `collaboration` subagent surface.
  - **ChatGPT Work (`collaboration` surface):** Exposes `spawn_agent`, `list_agents`, `send_message`, `followup_task`, `wait_agent`, and `interrupt_agent`; still has no local hook runner and no inferred write-tool or per-path controls.

## Official Capabilities & Carik Parity
- **Local folder access:** Supported only in the Desktop app after owner folder permission; web/mobile require manual uploads or cloud connectors.
- **Hooks:** **None** in either standard ChatGPT Desktop or ChatGPT Work. All Carik safety boundaries (anti-prompt-injection, external-write permission, `PERSONA-PEMILIK.md`, `/incident`) operate strictly at the **Markdown text layer**.
- **Python / PDF tools:** Use text by default. Verify shell, Python and PDF tools separately. Python provides no hook runner in Desktop or Work. Collaboration lifecycle tools do not establish enforcement. Native Windows is text-only; assess WSL separately.
- **Native subagents:** Unavailable in standard ChatGPT Desktop chats. Available in ChatGPT Work **only** when the full `collaboration` surface is verified live (`write_envelope = advisory`, `enforcement_achieved = honor`, single active writer on shared state).
- **Locally verified status:** Not yet device-verified in full (verify via 10-second connection test in `MULAI-DARI-SINI.md`).

## `.agents/SOUL.md` Routing
- **Standard ChatGPT Desktop (or missing `collaboration` surface):** Use **Python-free sequential role-switching** in one thread (`enforcement_achieved = honor`). Never claim hook blocking or native subagent delegation.
- **ChatGPT Work (live `collaboration` surface verified):** Execute small tasks Solo; route to Tier 2 native subagents only when the owner explicitly requests a team and the project's local skill catalog and `SKILL.md` file provide an installed Tier 2 workflow (`write_envelope = advisory`, `enforcement_achieved = honor`). Otherwise stay Solo or degrade honestly to Tier 3 sequential role-switching.
