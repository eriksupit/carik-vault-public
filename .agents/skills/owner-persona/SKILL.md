---
name: owner-persona
description: >-
  Create, update, or delete the optional root PERSONA-PEMILIK.md profile via a
  privacy-first, one-question-per-turn interview (100% Python-free). Use on
  /owner-persona or when the owner says "isi persona pemilik", "ubah persona
  pemilik", "hapus persona pemilik", "set up owner persona", or "delete owner
  persona".
---

# owner-persona

## Purpose

Serve as the sole procedural source of truth for creating, updating, and deleting the optional root `PERSONA-PEMILIK.md` profile in a single-owner personal Carik vault. Use this skill whenever the owner invokes `/owner-persona` or explicitly asks to set up, edit, or delete their owner persona profile. Startup reading and session-wide safety boundaries remain in `AGENTS.md`; this skill owns the interactive lifecycle.

## Procedure

1. **Stage 1 — Mode selection and `.gitignore` prerequisite.**
   - Identify whether the owner wants to **create**, **update**, or **delete** `PERSONA-PEMILIK.md`.
   - For **create** and **update**, read `.gitignore` at the vault root (the folder containing `AGENTS.md`) as plain text and verify that both exact non-comment lines `PERSONA-PEMILIK.md` and `backup-*.zip` are present.
   - If `.gitignore` is unreadable or either line is missing, stop create or update immediately without reading or writing `PERSONA-PEMILIK.md`, and explain to the owner that create and update are unavailable until `.gitignore` contains both lines. Never edit `.gitignore` yourself.
   - Explicit owner-requested **delete** bypasses the `.gitignore` prerequisite and proceeds directly to Stage 6 without reading the contents of `PERSONA-PEMILIK.md`.

2. **Stage 2 — Active-recording deferral (create and update).**
   - Never enable `.agents/hooks/interview_session_hook.py` or log persona setup turns into session files.
   - Check `.agents/sessions/active.json` if it exists. If its status is `initializing`, `active`, `closing`, `faulted`, or `conflict`, or if turn recording is active and cannot be stopped safely, defer the interview without modifying any session files and explain why to the owner.

3. **Stage 3 — Git ignore proof before first write (create in Git vaults).**
   - Check whether `.git` exists at the vault root.
   - If `.git` exists and a terminal is available, run `git check-ignore -v -- PERSONA-PEMILIK.md work/archive/backup-vault-contoh.zip` from the vault root and verify both paths match non-negated patterns (patterns not starting with `!`).
   - If `.git` exists and no terminal is available, report that the check has not run, ask the owner to run that exact command from the vault root, and wait for pasted output proving both paths are ignored by non-negated patterns before writing.
   - If neither the agent nor the owner can run the check in a Git vault, do not create `PERSONA-PEMILIK.md`.

4. **Stage 4 — Create flow.**
   - Before asking the first question, display the verbatim privacy notice matching the owner's active language under Tier 3:
     - English: `If you use an online AI service, the contents of this note are sent to the app provider when the agent reads it at the start of each session. The provider may retain it. Do not include confidential data.`
     - Indonesian: `Jika Anda memakai layanan AI online, isi catatan ini dikirim ke penyedia aplikasi saat agen membacanya pada awal setiap sesi. Penyedia dapat menyimpannya. Jangan masukkan data rahasia.`
   - Ask **one optional question per turn** so the owner can skip any item:
     1. Preferred name (`Preferred Name` / `Panggilan`, e.g., `"Rani"`).
     2. Work context (`Work Context` / `Latar kegiatan`, e.g., `"mengajar matematika"`).
     3. Learning focus (`Learning Focus` / `Pengetahuan awal`, e.g., `"baru belajar anggaran"`).
   - Reject any sensitive answer (passwords, PINs, ID numbers, account or card numbers, API keys) immediately without quoting or saving it.
   - Present the proposed summary to the owner and wait for explicit approval before writing.
   - Before writing, confirm `PERSONA-PEMILIK.md` is not a symlink.
   - Write only the owner-approved summary to `PERSONA-PEMILIK.md` at the vault root as UTF-8 Markdown of at most 1024 bytes (1 KiB), including YAML frontmatter with `type: owner-persona` and only the three profile sections (`Preferred Name`, `Work Context`, `Learning Focus`).

5. **Stage 5 — Update flow.**
   - Before any content read, enforce bounded-read metadata verification (`ls -l PERSONA-PEMILIK.md` or non-following `stat`) to confirm `PERSONA-PEMILIK.md` is a regular file, is not a symlink, is non-empty, and is at most 1024 bytes. Refuse to edit symlinks or invalid targets.
   - Non-terminal GUI fallback: if the host app cannot check metadata without reading file contents, do not auto-read the existing `PERSONA-PEMILIK.md`; ask the owner for the new values directly or obtain explicit confirmation for a safe in-place replacement.
   - Ask which field to change, reject sensitive values immediately without quoting or saving them, show the revised summary for explicit owner approval, and overwrite `PERSONA-PEMILIK.md` directly in place (`<= 1024` bytes UTF-8, YAML frontmatter with `type: owner-persona`, three sections only) without creating copies or archives.

6. **Stage 6 — Delete flow.**
   - Explicit owner-requested deletion is permitted even if `.gitignore` lines are missing, without reading the contents of `PERSONA-PEMILIK.md`.
   - Require explicit owner confirmation before deleting.
   - Verify `PERSONA-PEMILIK.md` exists and is not a symlink, then delete it directly in place without creating copies or archives.
   - State plainly that deleting the file does not remove its contents from prior backups or AI provider history.

## Rules & Boundaries

- Never copy or paraphrase profile contents into `.agents/Context.md`, `.agents/Lessons.md`, `.agents/Memory.md`, `.agents/memory/`, `handoff/`, scratchpads, archives, recaps, knowledge indexes, external app memory mirrors, or shareable outputs.
- Never modify `.gitignore` to make any check pass.
- Never follow symlinks when inspecting, writing, updating, or deleting `PERSONA-PEMILIK.md`.
- Never write a `PERSONA-PEMILIK.md` larger than 1024 bytes (1 KiB) UTF-8 or with extra sections beyond the three profile sections.
- Never depend on Python, Obsidian as a runtime, auto-installed tools, or global directories.
- Restrict use strictly to single-owner personal vaults; shared copies of the vault must exclude `PERSONA-PEMILIK.md` and `backup-*.zip`.

## Output & Verification

1. **Create or update deliverable:** A single root `PERSONA-PEMILIK.md` file containing only the owner-approved summary (`<= 1024` bytes UTF-8, YAML frontmatter `type: owner-persona`, three sections only).
2. **Delete deliverable:** Root `PERSONA-PEMILIK.md` removed in place with zero backup copies or archives created, accompanied by the plain backup/provider retention disclaimer.
3. **Mandatory verification before claiming completion:**
   - For **create** or **update**: verify `PERSONA-PEMILIK.md` is a regular file (not a symlink), valid UTF-8 text, size `<= 1024` bytes, contains `type: owner-persona` frontmatter and only the three sections, contains zero sensitive values, and (on first write in a Git vault) has verified `git check-ignore -v` proof for both `PERSONA-PEMILIK.md` and `work/archive/backup-vault-contoh.zip`.
   - For **delete**: verify `PERSONA-PEMILIK.md` no longer exists and no archive or copy was created.
   - For **all modes**: verify zero persona content leaked into `.agents/Context.md`, `.agents/Lessons.md`, `.agents/Memory.md`, `.agents/memory/`, `handoff/`, or `notes/`.
