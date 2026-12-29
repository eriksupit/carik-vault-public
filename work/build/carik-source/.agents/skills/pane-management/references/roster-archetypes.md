# Peer-Brains Roster Schema, Engine Rules & Boundary Reference

All Herdr CLI multi-pane runs operate under the **Peer-Brains `Session + Skills`** paradigm. Legacy `role`, `supervisor`, `agents`, and `# Role card` fields are rejected fail-closed by `brief-schema.py` and `spawn-team.sh`.

Every peer brain is defined by its neutral `id`, verified `skills[]` (which MUST include `"brave"`), `objective`, disjoint `write[]` lease, and `effects[]`. Optional `.agents/SOUL.md` presets may inspire `Session Brief` composition, but never override the explicit `skills[]` and `write[]` boundaries in `roster.json`.

## 1. Canonical Non-Coding Knowledge Work `roster.json` Schema

For extracted non-Git Knowledge Work vaults, set `"git_delivery": "none"` in `contract.json` and omit `"git"` from every brain's `effects[]`.

```json
{
  "prefix": "grant-rev",
  "state_dir": ".agents/sessions/runs/grant-rev/state",
  "monitor": {
    "write": [".agents/sessions/runs/grant-rev/state/"]
  },
  "write_envelope": ["work/concept/grant-review-dossier.md"],
  "max_expansions": 0,
  "enforcement_achieved": "tier1-sandbox",
  "budget": {
    "posts": 16,
    "max_rounds": 3,
    "max_wall_seconds": 1200
  },
  "brains": [
    {
      "id": "claim-checker",
      "engine": "omp",
      "model": "anthropic/claude-sonnet-5-5:medium",
      "skills": ["brave", "anti-sycophancy", "confidence"],
      "objective": "Verify every quantitative and source claim in work/drafts/grant-proposal.md against registered raw-kb/SOURCES.md files.",
      "write": [],
      "effects": []
    },
    {
      "id": "dossier-writer",
      "engine": "agy",
      "skills": ["brave", "markdown", "recommend"],
      "objective": "Synthesize verified findings into work/concept/grant-review-dossier.md with one concrete revision recommendation.",
      "write": ["work/concept/grant-review-dossier.md"],
      "effects": ["durable"]
    }
  ]
}
```

### Schema Rules

1. **Skill verification:** Every brain must declare a non-empty `skills[]` list of kebab-case skill names and MUST include `"brave"` (enforced fail-closed by `brief-schema.py`). Each name must exist in `.agents/skills/manifest.json` or in the roster's explicit `allowed_global_skills` list. Path-like strings and `EPHEMERAL` scratch skills are rejected.
2. **Disjoint writes & canonical `state_dir`:** No two brains (or `monitor.write`) may share or nest write paths. `state_dir` MUST equal `.agents/sessions/runs/<prefix>/state` and lie inside `monitor.write`. Never place `state_dir` or `monitor.write` under `.agents/memory/` (reserved strictly for durable fact `.md` files).
3. **Non-Git default & optional Git capability:** Non-Git Knowledge Work vaults use `git_delivery: "none"` and zero `"git"` effects (`brief-schema.py` rejects `git_delivery: "none"` whenever any brain declares `effects: ["git"]`). In Git-backed vaults where the owner explicitly authorizes Git operations, at most one brain per run may own `.git/` with `"write": [".git/"]` and `"effects": ["git"]`, and `sbpl-profile.sh --git-write 1` keeps `.git/config`, `.git/hooks`, `.git/info`, `.git/commondir`, and `.git/modules` OS-denied.
4. **Layout limits:** 1–8 brains total (`<= 4` per tab, `<= 2` tabs). Each `<prefix>-<id>` must match `^[a-z][a-z0-9_-]{0,31}$`.

## 2. Engine Choice (`omp`, `pi`, `agy`)

| | `omp` | `pi` | `agy` (Antigravity CLI) |
|---|---|---|---|
| Launch | `sandbox-exec -f <profile> omp …` | `sandbox-exec -f <profile> pi …` | `sandbox-exec -f <profile> agy <AGY_FLAGS> …` |
| Session Brief injection | `--append-system-prompt <brief.md>` | `--append-system-prompt <brief.md>` | `-i "<brief.md text>"` (first turn settled before handshake) |
| Model catalog | `omp models` (`provider/model[:effort]`) | `pi --list-models` | `agy models` (exact ID, default `gemini-4-hydrogen-medium`) |
| Herdr integration | `omp` | `pi` | `antigravity-cli` |

- **Gemini -> `agy`:** Every Gemini model (`gemini-*`) runs on `agy` (`spawn-team.sh --dry-run` rejects Gemini models on `omp`/`pi`).
- **Claude -> `omp`:** Every Claude model (`anthropic/claude-*`) runs on `omp`.
- **OpenAI -> `omp`/`pi`:** Always inspect `omp models` or `pi --list-models` before locking a model ID.
- **Optional Git-backed vaults (`effects: ["git"]`):** Prefer `omp` or `pi` for any git-owning brain (`agy` has no official `--no-sandbox` flag and relies on `--settings '{"enableTerminalSandbox":false}'` under the outer `sandbox-exec` profile).

## 3. Common Knowledge Work Compositions (`<= 4` brains in 1 visible tab)

- **Independent document red-team review (2 brains):** `claim-checker` (read-only, `skills: ["brave", "anti-sycophancy", "confidence"]`) + `dossier-writer` (disjoint `write: ["work/concept/review-dossier.md"]`, `skills: ["brave", "markdown", "recommend"]`).
- **Multi-source research synthesis & editorial check (3 brains):** `source-auditor` (read-only, `skills: ["brave", "anti-sycophancy", "confidence"]`) + `style-reviewer` (read-only, `skills: ["brave", "id-prose", "plain-language"]`) + `draft-author` (disjoint `write: ["work/drafts/policy-brief.md"]`, `skills: ["brave", "markdown", "id-prose"]`).

## 4. Hard Boundary Invariants

1. **One writer per path:** Enforced at `--dry-run`, spawn, and `audit-writes.sh`.
2. **Read-only brains never write vault work files:** `write: []` brains can write only to their own run directory `.agents/sessions/runs/<run>/<brain>/`.
3. **Monitor owns gates and state:** Only the out-of-sandbox Reference Monitor and skill scripts write `state_dir` and `monitor/ledger.jsonl`.
4. **Human sovereignty over canon:** Keep `raw-kb/` and `work/canon/` outside brain `write[]` leases; only the human owner approves promotion to `work/canon/`.
