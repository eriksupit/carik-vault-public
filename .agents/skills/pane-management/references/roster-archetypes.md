# Peer-Brains Roster Schema, Engine Rules & Boundary Reference

All Herdr CLI multi-pane runs operate under the **Peer-Brains `Session + Skills`** paradigm (`docs/design/2026-12-11-peer-brains-session-skills.md`). Legacy `role`, `supervisor`, `agents`, and `# Role card` fields are rejected fail-closed by `brief-schema.py` and `spawn-team.sh`.

Every peer brain is defined by its neutral `id`, verified `skills[]` (which MUST include `"brave"`), `objective`, disjoint `write[]` lease, and `effects[]`. Optional `.agents/SOUL.md` presets may inspire `Session Brief` composition, but never override the explicit `skills[]` and `write[]` boundaries in `roster.json`.

## 1. Canonical `roster.json` Schema

```json
{
  "prefix": "cvp-run",
  "state_dir": ".agents/sessions/runs/cvp-run/state",
  "monitor": {
    "write": [".agents/sessions/runs/cvp-run/state/"]
  },
  "allowed_global_skills": ["poteto-mode", "ponytail"],
  "write_envelope": ["work/research/**"],
  "max_expansions": 2,
  "enforcement_achieved": "tier1-sandbox",
  "budget": {
    "posts": 20,
    "max_rounds": 4,
    "max_wall_seconds": 1800
  },
  "brains": [
    {
      "id": "brain-a",
      "engine": "omp",
      "model": "anthropic/claude-opus-5-5:high",
      "skills": ["brave", "anti-sycophancy", "confidence", "poteto-mode", "ponytail"],
      "objective": "Verify primary files and challenge architecture assumptions.",
      "write": [],
      "effects": []
    },
    {
      "id": "brain-b",
      "engine": "omp",
      "model": "openai-codex/gpt-6.2-sol:high",
      "skills": ["brave", "debate", "anti-sycophancy", "poteto-mode", "ponytail"],
      "objective": "Run cross-model adversarial attack on security, hooks, and leak boundaries.",
      "write": [],
      "effects": []
    },
    {
      "id": "brain-git",
      "engine": "omp",
      "model": "anthropic/claude-sonnet-5-5:medium",
      "skills": ["brave", "branch-scope", "poteto-mode", "ponytail"],
      "objective": "Manage branch, explicit public staging, commit, push, and PR on owner approval.",
      "write": [".git/"],
      "effects": ["git"]
    }
  ]
}
```

### Schema Rules

1. **Skill verification:** Every brain must declare a non-empty `skills[]` list of kebab-case skill names and MUST include `"brave"` (enforced fail-closed by `brief-schema.py`). Each name must exist in `.agents/skills/manifest.json` or in the roster's explicit `allowed_global_skills` list. Path-like strings and `EPHEMERAL` scratch skills are rejected.
2. **Disjoint writes & canonical `state_dir`:** No two brains (or `monitor.write`) may share or nest write paths. `state_dir` MUST equal `.agents/sessions/runs/<prefix>/state` and lie inside `monitor.write`. Never place `state_dir` or `monitor.write` under `.agents/memory/` (reserved strictly for durable fact `.md` files).
3. **Git capability (`--git-write`):** At most one brain per run may own `.git/`. It must declare `"write": [".git/"]` and `"effects": ["git"]`. `sbpl-profile.sh --git-write 1` allowlists only safe git metadata paths while keeping `.git/config`, `.git/hooks`, `.git/info`, `.git/commondir`, and `.git/modules` OS-denied. Under `PM_SBPL_FLOOR=1`, `agy` and `--git-write 1` opt into `--allow-keychain-read 1`; see the honest macOS Seatbelt Keychain boundary in [pane-management SKILL.md](../SKILL.md) (Mach-service access to `com.apple.SecurityServer`/`securityd`/`secd` is not a per-item read-only ACL policy).
4. **Layout limits:** 1–8 brains total (`<= 4` per tab, `<= 2` tabs). Each `<prefix>-<id>` must match `^[a-z][a-z0-9_-]{0,31}$`.

## 2. Engine Choice (`omp`, `pi`, `agy`)

| | `omp` | `pi` | `agy` (Antigravity CLI) |
|---|---|---|---|
| Launch | `sandbox-exec -f <profile> omp …` | `sandbox-exec -f <profile> pi …` | `sandbox-exec -f <profile> agy <AGY_FLAGS> …` |
| Session Brief injection | `--append-system-prompt <brief.md>` | `--append-system-prompt <brief.md>` | `-i "<brief.md text>"` (first turn settled before handshake) |
| Model catalog | `omp models` (`provider/model[:effort]`) | `pi --list-models` | `agy models` (exact ID, default `gemini-4-hydrogen-medium`) |
| Herdr integration | `omp` | `pi` | `antigravity-cli` |

- **Git-owning brains (`effects: ["git"]`) -> recommend `omp` or `pi`:** `agy` has no official `--no-sandbox` CLI flag (`agy --help` offers only `--sandbox` and `--settings`) and relies on `--settings '{"enableTerminalSandbox":false}'` under the outer `sandbox-exec` profile. `spawn-team.sh --dry-run` warns when a git-owning brain uses `agy`, and live spawn verifies `.git` write access via an in-sandbox probe (`not_ready:git_write_denied` if denied).
- **Gemini -> `agy`:** Every Gemini model (`gemini-*`) runs on `agy` (`spawn-team.sh --dry-run` rejects Gemini models on `omp`/`pi`).
- **Claude -> `omp`:** Every Claude model (`anthropic/claude-*`) runs on `omp`.
- **OpenAI -> `omp`/`pi`:** Distinguish `openai-codex/*` (500K context, image input) from `openai-chatgpt/*` (128K context, no image input). Always inspect `omp models` before locking a model ID.

## 3. Common Peer-Brains Compositions (`<= 4` brains in 1 visible tab)

- **Cross-model adversarial review (2–3 brains):** `brain-a` (`omp` Anthropic, read-only, `skills: ["brave", "anti-sycophancy", "confidence"]`) + `brain-b` (`omp` OpenAI Codex, read-only, `skills: ["brave", "debate", "anti-sycophancy"]`) + optional `brain-impl` (disjoint durable `write[]`).
- **Implementation + PR delivery (3–4 brains):** `brain-a` (read-only analysis/verification) + `brain-b` (cross-model adversarial reviewer, read-only) + `brain-impl` (disjoint durable `write[]`) + `brain-git` (`write: [".git/"]`, `effects: ["git"]`, `skills: ["brave", "branch-scope"]`).

## 4. Hard Boundary Invariants

1. **One writer per path:** Enforced at `--dry-run`, spawn, and `audit-writes.sh`.
2. **Read-only brains never write repo files:** `write: []` brains can write only to their own run directory `.agents/sessions/runs/<run>/<brain>/`.
3. **Monitor owns gates and state:** Only the out-of-sandbox Reference Monitor and skill scripts write `state_dir` and `monitor/ledger.jsonl`.
4. **No legacy role cards or `report.sh`:** Every brain operates from its rendered `<state_dir>/briefs/<brain>.md` and publishes immutable JSON files to `.agents/sessions/runs/<run>/<brain>/posts/`.
