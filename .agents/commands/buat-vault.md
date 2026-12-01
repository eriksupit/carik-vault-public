---
description: Generate a clean, standalone File-Over-App (FOA) derived Carik vault for deterministic software engineering (app-build profile).
---

# /buat-vault

Use `scripts/spawn_vault.py` to generate a sterile derived vault free of drafts or private data from the parent vault. The default profile is `app-build` (deterministic software engineering); select another profile with `--profile <name>` matching `profiles/<name>/profile.json`.

## Usage

```bash
# Default profile: app-build (equivalent to --profile app-build). Targets sit outside
# the vault, so direct writes require explicit owner authorization.
VAULT_ALLOW_EXTERNAL=<target-path> python3 scripts/spawn_vault.py --target <target-path> --project-name "<Project Name>"
# or:
python3 scripts/spawn_vault.py --target <target-path> --project-name "<Project Name>" --allow-external
```

Without `VAULT_ALLOW_EXTERNAL` or `--allow-external`, the script rejects both target directories and ZIP paths outside the vault, including paths outside the home directory such as `/tmp`.

### Archive Export Option (Without Writing to Target)
With `--archive-zip`, the vault is assembled in a private OS temporary staging directory that is deleted immediately after zipping, and only the ZIP file is written. Save the ZIP inside the vault (for example `work/archive/<project-name>.zip`) to avoid requiring external write authorization:

```bash
python3 scripts/spawn_vault.py --target /tmp/<project-name> --project-name "<Project Name>" --profile app-build --archive-zip work/archive/<project-name>.zip
```

The user can then move or extract the `.zip` archive into any desired directory.

$ARGUMENTS
