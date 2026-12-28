# Session Brief, Handshake & Flat 2-Way File-Post Templates

`scripts/brief-schema.py --render-briefs` and `scripts/spawn-team.sh` generate every Session Brief and initial handshake automatically from `roster.json` (and the approved `contract.json` when supplied). All inter-brain communication is strictly **100% English**.

## 1. Generated Session Brief (`<state_dir>/briefs/<brain>.md` + `.json`)

Each brain receives a machine-checked `.json` brief and a Markdown `.md` brief containing:
- Peer brain identity (`<prefix>-<id>`) and `run_id`.
- Goal Contract fields (`Brain Objective`, `Run Objective`, `Completion condition`, `Evaluator`, `Out of scope`, `Ultimate goal`).
- Mandatory verified `Scoped Skills` list (with prohibition on auto-loading `EPHEMERAL` scratch skills).
- Working directory, monitor-derived `risk_class` (`R0`–`R3`), OS-enforced `write_set` boundary, own writable run dir `.agents/sessions/runs/<run>/<brain>/`, and optional `advisory_inputs` / `forbidden` paths.
- Run `budget` (`posts`, `max_rounds`, `max_wall_seconds`) and flat 2-way file-post instructions.

`omp` and `pi` load `<brain>.md` via `--append-system-prompt`. `agy` receives it as the initial `-i` turn and re-reads the brief path after compaction.

## 2. Initial Handshake (`PM_DENY_HERDR_SOCK=1`, default)

```text
[INITIAL HANDSHAKE] Run "<prefix>": you are peer brain <name>. Your Session Brief is loaded (source: <cwd>/<state_dir>/briefs/<name>.md).
Publish a new .json file by atomic rename into .agents/sessions/runs/<prefix>/<name>/posts/ containing status READY, position_change true, and an English body confirming your scoped skills (<skills>), write boundary (<write_boundary>), and file-post reporting. Do not edit any other files for this handshake. End your turn after publishing.
```

## 3. Flat 2-Way File Post Format (`.agents/sessions/runs/<run>/<brain>/posts/<seq>-<slug>.json`)

```json
{
  "status": "READY",
  "target": "monitor",
  "position_change": true,
  "body": "Scoped skills loaded (anti-sycophancy, confidence); write boundary READ-ONLY; file-post reporting active."
}
```

Minimal post schema (P8):
- **`status`** (`READY` | `DONE` | `BLOCKED` | `NEEDS_CONTEXT`): lifecycle status of the post.
- **`body`**: English summary (multiline strings with `\n` and `\t` are allowed).
- **`target`** (optional): `"monitor"` or a peer brain name (omit or set `"monitor"` for blind initial turns).
- **`verdict`** (optional): `PASS` | `FAIL` (for evaluator/audit posts; every `HIGH`/`MED` finding must satisfy the `E3` Reproducer Gate and shared Check Matrix in [Deterministic Redteam Evaluation Baseline](redteam-baseline.md)).
- **`position_change`** (optional boolean) and **`new_evidence`** (optional existing repo-relative path): required on direct peer challenges/replies (max 1 exchange per pair).
- **Atomic rename with a new filename:** always write to a `.tmp` file in the same `posts/` directory and atomically rename to a fresh `<seq>-<slug>.json` filename; a rejected filename stays rejected.
- **Unknown top-level fields:** `doorbell-broker.py` emits a non-blocking `WARNING` line naming unknown fields without rejecting the post.
- **Terminal states:** validated by `closure-gate.py` (`DONE`, `BLOCKED`, `ABANDONED`) after monitor-observed process exit.

## 4. Readiness Report to the Owner (mirror owner's active language)

Report concisely:
1. Approved `Goal Contract` `sha256` digest and `ROSTER OK` summary.
2. Launched brains, engines, models, verified `skills[]`, and `pane-map.md` / `briefs/` paths.
3. Confirmed `READY` JSON posts observed in `.agents/sessions/runs/<run>/<brain>/posts/` via `doorbell-broker.py`.
