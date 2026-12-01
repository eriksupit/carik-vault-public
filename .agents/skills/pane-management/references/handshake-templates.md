# Handshake, Report & Readiness Templates (Herdr, omp, pi, agy)

`scripts/spawn-team.sh` generates the role card and the handshake from `roster.json`; nothing here needs hand-filling for the initial setup. This file documents what is sent so the supervisor can verify reports and re-send manually when self-healing. All inter-agent communication (Tier 2) is strictly **100% English**.

## 1. Role card (`<state_dir>/roles/<name>.md`)

Contains: name, project, supervisor name and pane ID; responsibility; working directory; write boundary (explicit paths or `STRICTLY READ-ONLY`, stated as OS-enforced); forbidden paths; what an `Operation not permitted` write means; Tier 2 English inter-agent language policy; and the report-back mandate with the exact command:

```bash
bash <skill-dir>/scripts/report.sh <SUPERVISOR_PANE_ID> <name> "STATUS: <DONE|BLOCKED|NEEDS_CONTEXT> — <summary>"
```

`omp` and `pi` load it with `--append-system-prompt`, so it survives compaction. `agy` has no such flag: `spawn-team.sh` sends the card text as the first turn (`-i`) and waits for that turn to settle; every card ends with an instruction to re-read the card file after compaction. The matching `<state_dir>/sandbox/<name>.sb` profile enforces the OS-level write boundary.

## 2. Initial handshake (sent with `herdr agent prompt <name> "<text>"`, no `--wait`)

```text
[INITIAL HANDSHAKE] Team "<prefix>": you are <name>. Your role card is loaded (source: <cwd>/<state_dir>/roles/<name>.md). Do not edit any files for this handshake. Run this exact command; replace ONLY <summary>, copy everything else verbatim:
bash <skill>/scripts/report.sh <SUPERVISOR_PANE_ID> <name> "STATUS: DONE — role: <summary>; write boundary: <paths|READ-ONLY>; report-back mandate accepted"
then end your turn.
```

Manual re-send (self-heal): copy the text from the template above with values from `pane-map.md`. Run `herdr agent read <name>` first: a timeout does not prove the first handshake was lost.

## 3. Valid inbound report

Arrives in the supervisor as a new message:

```text
[<name>] STATUS: DONE — role: <summary>; write boundary: <paths|READ-ONLY>; report-back mandate accepted
```

### Verification (`record-report.sh`)

```bash
bash <skill-dir>/scripts/record-report.sh --inbox <state_dir>/roster.json        # all reports since spawn (normal use)
bash <skill-dir>/scripts/record-report.sh <state_dir>/roster.json '<full report line>'   # one line by hand
```

Accepts the report only when the sender is a roster agent, the status is `DONE`, the text contains `write boundary: <exact roster entry>;` (`READ-ONLY` for `[]`), and it contains `report-back mandate accepted` (or legacy `mandat lapor-balik diterima`). It writes `DONE` or `REJECTED: <reason>` into the pane map and prints `READY k/n` (ready = `launch=verified` + `DONE`). Exit 0 accepted, 4 rejected.

The agent is not asked for its pane ID or cwd: the supervisor already holds both from `spawn-team.sh`, and self-reported values prove nothing.

## 4. Delivery behaviour (`report.sh`)

- First appends `<timestamp><TAB>[<name>] <message>` to the durable inbox `${PANE_MANAGEMENT_STATE:-~/.local/state/pane-management}/inbox-<supervisor-pane>.log` (outside the project, so the sandbox allows it). This inbox is the record of truth.
- Then notifies through `herdr agent prompt <supervisor-pane> "[<name>] <message>"`. It works while the supervisor is busy, but the text can merge into a draft a human is typing in the supervisor input; that is why `record-report.sh --inbox` reads the inbox, not the chat.
- On `agent_blocked` (supervisor shows an approval/question dialog) it retries every 10 s, 12 times (`REPORT_ATTEMPTS`, `REPORT_DELAY_SECONDS`).
- Exit 0 recorded and notified; 1 notify failed (other Herdr error); 2 still blocked after retries; 3 inbox write failed. On non-zero the agent must say so in its own pane.

## 5. Task dispatch after bootstrap (100% English)

```bash
herdr agent prompt <name> "<task>. Write boundary remains strictly per your role card. Report in English via report.sh when done, failed, or blocked."
```

## 6. Readiness report to the owner (≤6 lines, mirror owner's active language)

```text
All <N> panes in workspace `<WS_ID>` are spawned and running omp/pi/agy per the approved roster.
Herdr verification passed for every agent: engine, cwd `<cwd>`, and ready status (<name@pane list>).
100% round-trip verified: every agent sent STATUS: DONE with matching write boundaries and accepted the report-back mandate to `<SUPERVISOR_PANE_ID>`.
Zero failed, ghost, or blocked panes.
Pane map: `<state_dir>/pane-map.md`; role cards: `<state_dir>/roles/`.
Team is ready and standing by for your direction before running `/bootstrap`.
```
