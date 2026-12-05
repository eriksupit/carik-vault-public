---
harness: chatgpt-desktop
surface: desktop-app
verified_date: 2026-12-05
official_docs:
  - https://help.openai.com/en/articles/9275200-using-the-chatgpt-macos-app
  - https://help.openai.com/en/articles/10003026-windows-app-release-notes
---

# Harness Card — ChatGPT Desktop App (macOS & Windows)

## Detection Signals
- **Surface:** ChatGPT Desktop GUI (macOS or Windows) connected to a local folder / local project. Note: ChatGPT web and mobile apps CANNOT open local disk folders directly.
- **Tool surface:** Local folder read/write inside the owner-permitted directory; no local hook runner and no arbitrary Python/terminal execution guaranteed.

## Official Capabilities & Carik Parity
- **Local folder access:** Supported only in the Desktop app after owner folder permission; web/mobile require manual uploads or cloud connectors.
- **Hooks:** **None.** All Carik safety boundaries (anti-prompt-injection, external-write permission, `PERSONA-PEMILIK.md`, `/incident`) operate strictly at the **Markdown text layer**.
- **Python / PDF tools:** Not guaranteed; 31 Carik text/memory skills run 100% Python-free.
- **Native subagents:** Not assumed available in standard Desktop chats.
- **Locally verified status:** Not yet device-verified in full (verify via 10-second connection test in `MULAI-DARI-SINI.md`).

## `.agents/SOUL.md` Routing
- Use **Python-free sequential role-switching** in one thread. Never claim hook blocking or native subagent delegation.
