---
title: Raw KB Source Registry
date: 2026-11-23
updated: 2026-12-02
type: source-registry
status: active
tags:
  - raw-kb
  - provenance
  - sources
---

# Raw KB Source Registry

This file records every raw reference source stored under `raw-kb/user-provided/` (supplied by the owner) and `raw-kb/agent-acquired/` (discovered by the agent during authorized research).

## Source Entry Format

```yaml
source_id: <unique-id>
local_path: raw-kb/<user-provided|agent-acquired>/<filename>
provenance_class: <user-provided | agent-acquired>
ingest_method: <local-copy | attachment | user-url | direct-drop | agent-research>
original_creator_or_publisher: <author/publisher or unknown>
original_url_or_attachment_record: <URL or attachment note>
date_added: YYYY-MM-DD
file_format: <pdf | md | txt | html | ...>
rights_status: <user-declared | unknown | public | licensed>
derived_files: []
registration_status: registered
```

## Registered Sources

No sources registered yet.
