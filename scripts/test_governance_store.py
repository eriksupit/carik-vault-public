#!/usr/bin/env python3
"""Executable contract for the governance continuity store."""

from __future__ import annotations

import hashlib
import re
import shutil
import subprocess
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path


SCRIPT = Path(__file__).with_name("governance_store.py")
HANDOFF_PROMPT_RE = re.compile(r"^INITIAL-PROMPT-([A-Za-z0-9][A-Za-z0-9._-]*)\.txt$")
HANDOFF_FILE_RE = re.compile(r"^HANDOFF-([A-Za-z0-9][A-Za-z0-9._-]*)\.md$")
ROOT = SCRIPT.parents[1]
INITIALIZER = ROOT / "scripts/spawn_vault.py"
# A Carik vault bundles no `bootstrap` skill; it runs the user-global copy, which is the
# resolver closure-procedure and handoff invoke. Prefer a vault-local copy when present.
RESOLVER = next(
    (p for p in (ROOT / ".agents/skills/bootstrap/scripts/resolve_handoff.py",
                 Path.home() / ".agents/skills/bootstrap/scripts/resolve_handoff.py") if p.is_file()),
    ROOT / ".agents/skills/bootstrap/scripts/resolve_handoff.py",
)
HANDOFF_GOAL = """## Goal

- **Session Goal:** Repair the package contract.
- **Ultimate Goal:** Preserve reliable continuity.
- **Linkage:** The session goal advances the ultimate goal.
"""
HANDOFF_FRONTMATTER = """---
title: Test Handoff
date: 2026-08-10
updated: 2026-08-10
type: handoff
status: active
tags:
  - handoff
  - test
---
"""
ARCHIVE_INDEX = """---
title: Archived Handoff Pairs
date: 2026-08-11
updated: 2026-08-11
type: documentation
status: active
tags:
  - test
---

# Archived Handoff Pairs

## Arsip

"""
BASE = """---
title: {title}
date: 2026-08-11
updated: 2026-08-11
type: {kind}
status: active
tags:
  - test
---

"""


class StoreTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / ".agents/memory").mkdir(parents=True)
        (self.root / ".agents/Context.md").write_text(BASE.format(title="Context", kind="context") + "# Context\n", encoding="utf-8")
        (self.root / ".agents/Lessons.md").write_text(BASE.format(title="Lessons", kind="lessons") + "# Lessons\n", encoding="utf-8")
        (self.root / ".agents/Memory.md").write_text(BASE.format(title="Memory", kind="memory") + "# Memory\n\n## Active facts\n", encoding="utf-8")
        self.cli("refresh-memory")

    def tearDown(self) -> None:
        self.temp.cleanup()

    def cli(self, *args: str, ok: bool = True) -> subprocess.CompletedProcess[str]:
        result = subprocess.run(["python3", str(SCRIPT), *args, "--root", str(self.root)], text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
        return result

    def fact(self, slug: str, *, fact_id: str | None = None, status: str = "active", key: str = "policy", supersedes: str = "", superseded_by: str = "") -> Path:
        path = self.root / ".agents/memory" / f"{slug}.md"
        extra = f"fact_id: {fact_id or slug}\nscope: core\nstage: all\nfact_key: {key}\neffective: 2026-08-11\nsource:\n  - .agents/Context.md\nsupersedes: [{supersedes}]\nsuperseded_by: {superseded_by}\n"
        text = BASE.format(title=slug, kind="memory-fact").replace("status: active\n", f"status: {status}\n" + extra) + f"# {slug}\n\nDescription for {slug}.\n"
        path.write_text(text, encoding="utf-8")
        return path

    def set_memory_updated(self, value: str) -> str:
        path = self.root / ".agents/Memory.md"
        before = path.read_text(encoding="utf-8")
        after = re.sub(r"^updated: .*$", f"updated: {value}", before, count=1, flags=re.M)
        changed = [pair for pair in zip(before.splitlines(), after.splitlines()) if pair[0] != pair[1]]
        self.assertEqual(len(changed), 1, f"expected exactly one changed line, got {changed}")
        path.write_text(after, encoding="utf-8")
        return after

    def memory_updated(self) -> str:
        match = re.search(r"^updated: (.+)$", (self.root / ".agents/Memory.md").read_text(encoding="utf-8"), re.M)
        assert match is not None
        return match.group(1).strip()

    def test_check_passes_when_only_the_stored_date_is_old(self) -> None:
        self.fact("current")
        self.cli("refresh-memory")
        self.set_memory_updated("2020-01-01")
        self.cli("check")

    def test_refresh_preserves_stored_date_when_facts_unchanged(self) -> None:
        self.fact("current")
        self.cli("refresh-memory")
        before = self.set_memory_updated("2020-01-01").encode("utf-8")
        self.cli("refresh-memory")
        self.assertEqual(before, (self.root / ".agents/Memory.md").read_bytes())
        self.assertEqual("2020-01-01", self.memory_updated())

    def test_refresh_stamps_today_when_the_fact_list_changes(self) -> None:
        self.fact("current")
        self.cli("refresh-memory")
        self.set_memory_updated("2020-01-01")
        self.fact("second", key="other")
        self.cli("refresh-memory")
        today = date.today()
        recent = {today.isoformat(), (today - timedelta(days=1)).isoformat()}
        self.assertIn(self.memory_updated(), recent)
        self.cli("check")

    def test_refresh_is_deterministic_and_check_is_read_only(self) -> None:
        self.fact("current")
        self.cli("refresh-memory")
        first = (self.root / ".agents/Memory.md").read_bytes()
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        self.cli("refresh-memory")
        self.cli("check")
        self.assertEqual(first, (self.root / ".agents/Memory.md").read_bytes())
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()})

    def test_conflict_and_bad_lineage_fail(self) -> None:
        self.fact("one", key="same")
        self.fact("two", key="same")
        self.assertIn("ACTIVE_SLOT_CONFLICT", self.cli("check", ok=False).stdout)
        (self.root / ".agents/memory/two.md").unlink()
        self.fact("old", status="superseded", key="old", superseded_by="missing")
        self.assertIn("DANGLING_SUCCESSOR", self.cli("check", ok=False).stdout)

    def test_duplicate_id_and_cycle_fail(self) -> None:
        self.fact("one", fact_id="duplicate", key="one")
        self.fact("two", fact_id="duplicate", key="two")
        self.assertIn("DUPLICATE_FACT_ID", self.cli("check", ok=False).stdout)
        for path in (self.root / ".agents/memory").glob("*.md"):
            path.unlink()
        self.fact("one", status="superseded", key="one", supersedes="two", superseded_by="two")
        self.fact("two", status="superseded", key="two", supersedes="one", superseded_by="one")
        self.assertIn("SUPERSESSION_CYCLE", self.cli("check", ok=False).stdout)

    def test_valid_supersession_refreshes_only_active_fact(self) -> None:
        self.fact("old", status="superseded", key="policy", superseded_by="new")
        self.fact("new", key="policy", supersedes="old")
        self.cli("refresh-memory")
        memory = (self.root / ".agents/Memory.md").read_text(encoding="utf-8")
        self.assertIn("[[memory/new|new]]", memory)
        self.assertNotIn("memory/old", memory)
        self.cli("check")

    def test_rotation_is_lossless_and_retains_thirty(self) -> None:
        self.cli("refresh-memory")
        context = self.root / ".agents/Context.md"
        entries = "".join(f"\n## 2026-08-11 — Entry {n:03d}\n\nBody {n}.\n" for n in range(105))
        context.write_text(BASE.format(title="Context", kind="context") + "# Context\n" + entries, encoding="utf-8")
        lessons_before = (self.root / ".agents/Lessons.md").read_bytes()
        self.cli("rotate-anchors", "--timestamp", "20260811T120000")
        archive = self.root / ".agents/archive/context/Context.20260811T120000.md"
        self.assertTrue(archive.is_file())
        self.assertEqual(30, (self.root / ".agents/Context.md").read_text().count("\n## 2026-"))
        self.assertEqual(75, archive.read_text().count("\n## 2026-"))
        self.assertEqual(lessons_before, (self.root / ".agents/Lessons.md").read_bytes())
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        self.assertIn(digest, (self.root / ".agents/Context.md").read_text())
        self.cli("check")
        archive.write_text(archive.read_text() + "tamper", encoding="utf-8")
        self.assertIn("ARCHIVE_CHECKSUM_MISMATCH", self.cli("check", ok=False).stdout)

    def test_oversized_unrotatable_window_fails_without_mutation(self) -> None:
        context = self.root / ".agents/Context.md"
        entries = "".join(f"\n## 2026-08-11 — Huge {n}\n\n" + ("x" * 2300) for n in range(31))
        context.write_text(context.read_text() + entries, encoding="utf-8")
        before = context.read_bytes()
        self.assertIn("OVERSIZED_ACTIVE_WINDOW", self.cli("rotate-anchors", ok=False).stdout)
        self.assertEqual(before, context.read_bytes())
        self.assertFalse((self.root / ".agents/archive/context").exists())

    def test_check_rejects_anchor_without_frontmatter_or_fields(self) -> None:
        self.cli("refresh-memory")
        lessons = self.root / ".agents/Lessons.md"
        lessons.write_text("# Broken anchor\n## [2026-11-18] Test\nMissing frontmatter\n", encoding="utf-8")
        self.assertIn("INVALID_FRONTMATTER", self.cli("check", ok=False).stdout)
        lessons.write_text("---\ntitle: Lessons\n---\n# Lessons\n", encoding="utf-8")
        self.assertIn("MISSING_ANCHOR_FIELD", self.cli("check", ok=False).stdout)

    def test_initializer_projects_sterile_store(self) -> None:
        source = self.root / "source"
        shutil.copytree(ROOT, source, ignore=shutil.ignore_patterns(".git", ".worktrees", "sessions"))
        target = self.root / "generated"
        result = subprocess.run(
            [
                "python3", str(source / INITIALIZER.relative_to(ROOT)),
                "--source", str(source), "--target", str(target),
                "--project-name", "Sterile", "--profile", "app-build",
                "--allow-external",
            ],
            text=True, capture_output=True, timeout=30,
        )
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertTrue((target / "scripts/governance_store.py").is_file())
        self.assertTrue((target / "docs/design/README.md").is_file())
        self.assertEqual(["README.md"], [p.name for p in (target / "docs/design").iterdir()])
        self.assertEqual([], list((target / ".agents/memory").glob("*.md")))


DESIGN_BASE = """---
title: {title}
date: 2026-08-11
updated: 2026-08-11
type: design
status: {status}
tags:
  - test
---

# {title}
"""
PLAN_BASE = """---
title: {title}
date: 2026-08-11
updated: 2026-08-11
type: implementation-plan
status: {status}
tags:
  - test
---

# {title}

**Approved design:** [{title}](../design/{design_name}.md)
"""


class ArchiveDocsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / ".agents/memory").mkdir(parents=True)
        (self.root / ".agents/Context.md").write_text(BASE.format(title="Context", kind="context") + "# Context\n", encoding="utf-8")
        (self.root / ".agents/Lessons.md").write_text(BASE.format(title="Lessons", kind="lessons") + "# Lessons\n", encoding="utf-8")
        (self.root / ".agents/Memory.md").write_text(BASE.format(title="Memory", kind="memory") + "# Memory\n\n## Active facts\n", encoding="utf-8")
        self.cli("refresh-memory")
        (self.root / "docs/design").mkdir(parents=True)
        (self.root / "docs/plans").mkdir(parents=True)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def cli(self, *args: str, ok: bool = True) -> subprocess.CompletedProcess[str]:
        result = subprocess.run(["python3", str(SCRIPT), *args, "--root", str(self.root)], text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
        return result

    def write_pair(self, design_name: str, plan_name: str, *, design_status: str = "approved", plan_status: str = "completed") -> tuple[Path, Path]:
        design = self.root / "docs/design" / f"{design_name}.md"
        plan = self.root / "docs/plans" / f"{plan_name}.md"
        design.write_text(DESIGN_BASE.format(title=design_name, status=design_status), encoding="utf-8")
        plan.write_text(PLAN_BASE.format(title=plan_name, status=plan_status, design_name=design_name), encoding="utf-8")
        return design, plan

    def fact_citing(self, slug: str, design_source: str, plan_source: str) -> Path:
        path = self.root / ".agents/memory" / f"{slug}.md"
        text = f"""---
title: {slug}
date: 2026-08-11
updated: 2026-08-11
type: memory-fact
status: active
tags:
  - test
fact_id: {slug}
scope: core
stage: all
fact_key: {slug}
effective: 2026-08-11
source:
  - {design_source}
  - {plan_source}
supersedes: []
superseded_by:
---

# {slug}

Description.
"""
        path.write_text(text, encoding="utf-8")
        return path

    def test_eligible_pair_is_archived_with_rewritten_links(self) -> None:
        self.write_pair("2026-08-11-alpha", "2026-08-11-alpha-implementation")
        self.cli("archive-docs")
        self.assertFalse((self.root / "docs/design/2026-08-11-alpha.md").exists())
        self.assertFalse((self.root / "docs/plans/2026-08-11-alpha-implementation.md").exists())
        design_archived = self.root / "docs/design/archived/2026-08-11-alpha.md"
        plan_archived = self.root / "docs/plans/archived/2026-08-11-alpha-implementation.md"
        self.assertTrue(design_archived.is_file())
        self.assertTrue(plan_archived.is_file())
        self.assertIn("](../../design/archived/2026-08-11-alpha.md)", plan_archived.read_text(encoding="utf-8"))
        design_index = (self.root / "docs/design/archived/README.md").read_text(encoding="utf-8")
        plan_index = (self.root / "docs/plans/archived/README.md").read_text(encoding="utf-8")
        self.assertIn("2026-08-11-alpha-implementation", design_index)
        self.assertIn(hashlib.sha256(design_archived.read_bytes()).hexdigest(), design_index)
        self.assertIn(hashlib.sha256(plan_archived.read_bytes()).hexdigest(), plan_index)

    def test_ineligible_pairs_left_untouched(self) -> None:
        self.write_pair("2026-08-11-beta", "2026-08-11-beta-implementation", plan_status="review")
        self.write_pair("2026-08-11-gamma", "2026-08-11-gamma-implementation", design_status="review")
        self.cli("archive-docs")
        self.assertTrue((self.root / "docs/design/2026-08-11-beta.md").exists())
        self.assertTrue((self.root / "docs/plans/2026-08-11-beta-implementation.md").exists())
        self.assertTrue((self.root / "docs/design/2026-08-11-gamma.md").exists())
        self.assertTrue((self.root / "docs/plans/2026-08-11-gamma-implementation.md").exists())

    def test_idempotent_second_run(self) -> None:
        self.write_pair("2026-08-11-delta", "2026-08-11-delta-implementation")
        self.cli("archive-docs")
        index_after_first = (self.root / "docs/design/archived/README.md").read_bytes()
        self.cli("archive-docs")
        self.assertEqual(index_after_first, (self.root / "docs/design/archived/README.md").read_bytes())

    def test_exclusion_set_ships_empty(self) -> None:
        # The harness is domain-neutral: the escape hatch exists for consumers, but this
        # repository must never carry a consumer's document stem. Guards against a future
        # re-sync from a derived harness silently reintroducing one.
        namespace: dict = {}
        exec(  # noqa: S102 - reading a constant without importing the module's __main__ path
            next(
                line for line in SCRIPT.read_text(encoding="utf-8").splitlines()
                if line.startswith("DOC_ARCHIVE_EXCLUDED_STEMS")
            ),
            namespace,
        )
        self.assertEqual(set(), namespace["DOC_ARCHIVE_EXCLUDED_STEMS"])

    def test_pointer_resolves_design_with_unrelated_slug(self) -> None:
        # This harness pairs plans and designs whose slugs differ entirely, so the
        # explicit pointer — not stem derivation — must drive resolution.
        design = self.root / "docs/design/2026-08-11-canonical-sync-and-validation.md"
        plan = self.root / "docs/plans/2026-08-11-store-remediation-implementation-plan.md"
        design.write_text(DESIGN_BASE.format(title="canonical-sync", status="approved"), encoding="utf-8")
        plan.write_text(
            PLAN_BASE.format(title="store-remediation", status="completed", design_name="ignored")
            .replace(
                "**Approved design:** [store-remediation](../design/ignored.md)",
                "**Approved Design:** `docs/design/2026-08-11-canonical-sync-and-validation.md`",
            ),
            encoding="utf-8",
        )
        self.cli("archive-docs")
        self.assertFalse(plan.exists())
        self.assertFalse(design.exists())
        self.assertTrue((self.root / "docs/plans/archived" / plan.name).is_file())
        self.assertTrue((self.root / "docs/design/archived" / design.name).is_file())

    def test_unresolved_design_raises(self) -> None:
        plan = self.root / "docs/plans/2026-08-11-orphan-implementation.md"
        plan.write_text(PLAN_BASE.format(title="orphan", status="completed", design_name="does-not-exist"), encoding="utf-8")
        result = self.cli("archive-docs", ok=False)
        self.assertIn("UNRESOLVED_DESIGN_PAIR", result.stdout)

    def test_fact_citing_archived_pair_still_validates(self) -> None:
        self.write_pair("2026-08-11-epsilon", "2026-08-11-epsilon-implementation")
        self.fact_citing("epsilon-fact", "docs/design/2026-08-11-epsilon.md", "docs/plans/2026-08-11-epsilon-implementation.md")
        self.cli("archive-docs")
        self.cli("refresh-memory")
        self.cli("check")

    def test_fact_citing_missing_source_still_fails(self) -> None:
        self.fact_citing("zeta-fact", "docs/design/2026-08-11-does-not-exist.md", "docs/plans/2026-08-11-also-missing-implementation.md")
        result = self.cli("check", ok=False)
        self.assertIn("MISSING_SOURCE", result.stdout)

    def test_archive_index_rotates_past_threshold(self) -> None:
        design_rows = "\n".join(f"- `old-plan-{n:03d}` — archived 2026-08-11 — DESIGN SHA-256 `{'0' * 64}`" for n in range(101))
        (self.root / "docs/design/archived").mkdir(parents=True)
        (self.root / "docs/design/archived/README.md").write_text(ARCHIVE_INDEX + design_rows + "\n", encoding="utf-8")
        self.write_pair("2026-08-11-theta", "2026-08-11-theta-implementation")
        self.cli("archive-docs", "--timestamp", "20260811T200000")
        sub_index = self.root / "docs/design/archived/index-20260811T200000.md"
        self.assertTrue(sub_index.is_file())
        index = (self.root / "docs/design/archived/README.md").read_text(encoding="utf-8")
        self.assertEqual(29, index.count("- `old-plan-"))
        self.assertIn("2026-08-11-theta-implementation", index)


class RetentionTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / ".agents/memory").mkdir(parents=True)
        (self.root / ".agents/Context.md").write_text(BASE.format(title="Context", kind="context") + "# Context\n", encoding="utf-8")
        (self.root / ".agents/Lessons.md").write_text(BASE.format(title="Lessons", kind="lessons") + "# Lessons\n", encoding="utf-8")
        (self.root / ".agents/Memory.md").write_text(BASE.format(title="Memory", kind="memory") + "# Memory\n\n## Active facts\n", encoding="utf-8")
        self.cli("refresh-memory")
        (self.root / "handoff/archived").mkdir(parents=True)
        (self.root / "docs/design/archived").mkdir(parents=True)
        (self.root / "docs/plans/archived").mkdir(parents=True)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def cli(self, *args: str, ok: bool = True) -> subprocess.CompletedProcess[str]:
        result = subprocess.run(["python3", str(SCRIPT), *args, "--root", str(self.root)], text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
        return result

    def make_handoff_pairs(self, n: int, prefix: str = "2026-01-01") -> None:
        for i in range(n):
            suffix = f"project-{prefix}-{i:06d}"
            (self.root / f"handoff/archived/HANDOFF-{suffix}.md").write_text(HANDOFF_FRONTMATTER + "\n" + HANDOFF_GOAL, encoding="utf-8")
            (self.root / f"handoff/archived/INITIAL-PROMPT-{suffix}.txt").write_text(f"Paired handoff: handoff/HANDOFF-{suffix}.md\n\n{HANDOFF_GOAL}", encoding="utf-8")

    def make_design_docs(self, n: int, prefix: str = "2026-01-01") -> None:
        for i in range(n):
            name = f"{prefix}-doc-{i:03d}"
            (self.root / f"docs/design/archived/{name}.md").write_text(DESIGN_BASE.format(title=name, status="approved"), encoding="utf-8")

    def test_dormant_at_real_current_volumes(self) -> None:
        self.make_handoff_pairs(16)
        self.make_design_docs(10)
        result = self.cli("check-retention")
        self.assertEqual("OK check-retention", result.stdout.strip())

    def test_compaction_eligible_above_threshold(self) -> None:
        self.make_handoff_pairs(60)
        result = self.cli("check-retention")
        self.assertIn("RETENTION handoff compact eligible=40", result.stdout)

    def test_compact_archive_writes_log_and_deletes_raw(self) -> None:
        self.make_handoff_pairs(60)
        self.cli("compact-archive", "--location", "handoff")
        remaining = [p for p in (self.root / "handoff/archived").iterdir() if p.is_file() and (HANDOFF_PROMPT_RE.fullmatch(p.name) or HANDOFF_FILE_RE.fullmatch(p.name))]
        self.assertEqual(40, len(remaining))  # 20 pairs = 40 files
        log = (self.root / "handoff/archived/COMPACTION-LOG.md").read_text(encoding="utf-8")
        self.assertEqual(40, log.count("— SHA-256 `"))
        self.assertIn("2026-01-01-000000", log)  # oldest of the 40 compacted (indices 0-39)
        self.assertNotIn("2026-01-01-000059", log)  # newest of the 20 retained raw (indices 40-59), never logged
        self.assertIn("2026-01-01-000059", "".join(p.name for p in (self.root / "handoff/archived").iterdir()))

    def test_compact_archive_idempotent(self) -> None:
        self.make_handoff_pairs(60)
        self.cli("compact-archive", "--location", "handoff")
        log_after_first = (self.root / "handoff/archived/COMPACTION-LOG.md").read_bytes()
        self.cli("compact-archive", "--location", "handoff")
        self.assertEqual(log_after_first, (self.root / "handoff/archived/COMPACTION-LOG.md").read_bytes())

    def test_compact_archive_below_threshold_is_noop(self) -> None:
        self.make_handoff_pairs(16)
        self.cli("compact-archive", "--location", "handoff")
        self.assertFalse((self.root / "handoff/archived/COMPACTION-LOG.md").exists())

    def test_prune_archive_dormant_under_total_threshold(self) -> None:
        self.make_handoff_pairs(60)
        self.cli("compact-archive", "--location", "handoff")
        log_before = (self.root / "handoff/archived/COMPACTION-LOG.md").read_bytes()
        self.cli("prune-archive", "--location", "handoff")
        self.assertEqual(log_before, (self.root / "handoff/archived/COMPACTION-LOG.md").read_bytes())

    def test_invalid_location_rejected_by_cli(self) -> None:
        self.make_handoff_pairs(1)
        result = self.cli("compact-archive", "--location", "bogus", ok=False)
        self.assertNotEqual(0, result.returncode)

    def test_missing_location_flag_rejected(self) -> None:
        self.make_handoff_pairs(1)
        result = self.cli("compact-archive", ok=False)
        self.assertIn("--location is required", result.stdout)


@unittest.skipUnless(RESOLVER.is_file(), "bootstrap resolve_handoff.py not installed")
class ArchiveHandoffTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / ".agents/memory").mkdir(parents=True)
        (self.root / ".agents/Context.md").write_text(BASE.format(title="Context", kind="context") + "# Context\n", encoding="utf-8")
        (self.root / ".agents/Lessons.md").write_text(BASE.format(title="Lessons", kind="lessons") + "# Lessons\n", encoding="utf-8")
        (self.root / ".agents/Memory.md").write_text(BASE.format(title="Memory", kind="memory") + "# Memory\n\n## Active facts\n", encoding="utf-8")
        self.cli("refresh-memory")
        resolver_dir = self.root / ".agents/skills/bootstrap/scripts"
        resolver_dir.mkdir(parents=True)
        shutil.copy(RESOLVER, resolver_dir / "resolve_handoff.py")
        (self.root / "handoff").mkdir()
        (self.root / "handoff/archived").mkdir()
        (self.root / "handoff/archived/README.md").write_text(ARCHIVE_INDEX, encoding="utf-8")

    def tearDown(self) -> None:
        self.temp.cleanup()

    def cli(self, *args: str, ok: bool = True) -> subprocess.CompletedProcess[str]:
        result = subprocess.run(["python3", str(SCRIPT), *args, "--root", str(self.root)], text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
        return result

    def write_pair(self, suffix: str, *, status: str = "active", priority: str | None = None) -> tuple[Path, Path]:
        initial = self.root / "handoff" / f"INITIAL-PROMPT-{suffix}.txt"
        handoff = self.root / "handoff" / f"HANDOFF-{suffix}.md"
        initial.write_text(f"Paired handoff: handoff/HANDOFF-{suffix}.md\n\n{HANDOFF_GOAL}", encoding="utf-8")
        fm = HANDOFF_FRONTMATTER.replace("status: active", f"status: {status}", 1)
        if priority is not None:
            fm = fm.replace(f"status: {status}\n", f"status: {status}\npriority: {priority}\n", 1)
        handoff.write_text(fm + "\n" + HANDOFF_GOAL, encoding="utf-8")
        return initial, handoff

    def test_noop_with_single_pair(self) -> None:
        self.write_pair("project-2026-08-10-090000")
        self.cli("archive-handoff")
        self.assertEqual(2, len([p for p in (self.root / "handoff").iterdir() if p.is_file()]))
        self.assertEqual([], list((self.root / "handoff/archived").glob("HANDOFF-*.md")))

    def test_archives_all_but_the_newest_pair(self) -> None:
        self.write_pair("project-2026-08-10-090000")
        self.write_pair("project-2026-08-10-100000")
        self.write_pair("project-2026-08-11-184500")
        self.cli("archive-handoff")

        top_level = [p.name for p in (self.root / "handoff").iterdir() if p.is_file()]
        self.assertEqual({"INITIAL-PROMPT-project-2026-08-11-184500.txt", "HANDOFF-project-2026-08-11-184500.md"}, set(top_level))

        archived = [p.name for p in (self.root / "handoff/archived").iterdir() if p.is_file() and p.name != "README.md"]
        self.assertEqual(
            {
                "INITIAL-PROMPT-project-2026-08-10-090000.txt", "HANDOFF-project-2026-08-10-090000.md",
                "INITIAL-PROMPT-project-2026-08-10-100000.txt", "HANDOFF-project-2026-08-10-100000.md",
            },
            set(archived),
        )

        index = (self.root / "handoff/archived/README.md").read_text(encoding="utf-8")
        self.assertIn("project-2026-08-10-090000", index)
        self.assertIn("project-2026-08-10-100000", index)
        for path in (self.root / "handoff/archived").glob("HANDOFF-*.md"):
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            self.assertIn(digest, index)
        for path in (self.root / "handoff/archived").glob("INITIAL-PROMPT-*.txt"):
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            self.assertIn(digest, index)

    def test_idempotent_second_run_is_a_noop(self) -> None:
        self.write_pair("project-2026-08-10-090000")
        self.write_pair("project-2026-08-11-184500")
        self.cli("archive-handoff")
        index_after_first = (self.root / "handoff/archived/README.md").read_bytes()
        self.cli("archive-handoff")
        self.assertEqual(index_after_first, (self.root / "handoff/archived/README.md").read_bytes())

    def test_resolver_still_resolves_after_archiving(self) -> None:
        self.write_pair("project-2026-08-10-090000")
        self.write_pair("project-2026-08-11-184500")
        self.cli("archive-handoff")
        result = subprocess.run(
            ["python3", str(self.root / ".agents/skills/bootstrap/scripts/resolve_handoff.py"), "--root", str(self.root)],
            text=True, capture_output=True, timeout=10,
        )
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        import json
        data = json.loads(result.stdout)
        self.assertTrue(data["initial_prompt"].endswith("project-2026-08-11-184500.txt"))
        self.assertTrue(data["goal_match"])

    def test_archive_index_rotates_past_threshold(self) -> None:
        rows = "\n".join(f"- `old-{n:03d}` — archived 2026-08-11 — HANDOFF SHA-256 `{'0' * 64}`; INITIAL-PROMPT SHA-256 `{'0' * 64}`" for n in range(101))
        (self.root / "handoff/archived/README.md").write_text(ARCHIVE_INDEX + rows + "\n", encoding="utf-8")
        self.write_pair("project-2026-08-10-090000")
        self.write_pair("project-2026-08-11-184500")
        self.cli("archive-handoff", "--timestamp", "20260811T190000")
        sub_index = self.root / "handoff/archived/index-20260811T190000.md"
        self.assertTrue(sub_index.is_file())
        index = (self.root / "handoff/archived/README.md").read_text(encoding="utf-8")
        self.assertEqual(29, index.count("- `old-"))
        self.assertIn("project-2026-08-10-090000", index)

    def test_unpaired_handoff_fails_closed(self) -> None:
        initial, handoff = self.write_pair("project-2026-08-10-090000")
        self.write_pair("project-2026-08-11-184500")
        handoff.unlink()
        self.assertIn("UNPAIRED_HANDOFF", self.cli("archive-handoff", ok=False).stdout)

    def test_archive_retains_active_and_queued_and_archives_terminal_and_superseded(self) -> None:
        self.write_pair("2026-08-11--top", status="active", priority="high")
        self.write_pair("2026-08-11--backlog", status="queued", priority="normal")
        self.write_pair("2026-08-10--old-active", status="active", priority="normal")
        self.write_pair("2026-08-11--done", status="completed")
        self.write_pair("2026-08-11--old", status="superseded")
        self.write_pair("2026-08-11--arch", status="archived")

        self.cli("archive-handoff")

        top_level = {p.name for p in (self.root / "handoff").iterdir() if p.is_file()}
        self.assertEqual(
            {
                "INITIAL-PROMPT-2026-08-11--top.txt",
                "HANDOFF-2026-08-11--top.md",
                "INITIAL-PROMPT-2026-08-11--backlog.txt",
                "HANDOFF-2026-08-11--backlog.md",
            },
            top_level,
        )
        archived = {p.name for p in (self.root / "handoff/archived").iterdir() if p.is_file() and p.name != "README.md"}
        self.assertEqual(
            {
                "INITIAL-PROMPT-2026-08-10--old-active.txt",
                "HANDOFF-2026-08-10--old-active.md",
                "INITIAL-PROMPT-2026-08-11--done.txt",
                "HANDOFF-2026-08-11--done.md",
                "INITIAL-PROMPT-2026-08-11--old.txt",
                "HANDOFF-2026-08-11--old.md",
                "INITIAL-PROMPT-2026-08-11--arch.txt",
                "HANDOFF-2026-08-11--arch.md",
            },
            archived,
        )

    def test_archive_drains_all_when_zero_actionable_pairs_remain(self) -> None:
        self.write_pair("2026-08-11--done-a", status="completed")
        self.write_pair("2026-08-11--done-b", status="superseded")

        self.cli("archive-handoff")

        top_level = [p.name for p in (self.root / "handoff").iterdir() if p.is_file()]
        self.assertEqual([], top_level)
        archived = {p.name for p in (self.root / "handoff/archived").iterdir() if p.is_file() and p.name != "README.md"}
        self.assertEqual(
            {
                "INITIAL-PROMPT-2026-08-11--done-a.txt",
                "HANDOFF-2026-08-11--done-a.md",
                "INITIAL-PROMPT-2026-08-11--done-b.txt",
                "HANDOFF-2026-08-11--done-b.md",
            },
            archived,
        )
        # Second run on drained directory is an idempotent no-op
        self.cli("archive-handoff")


class IncidentsStoreTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / ".agents" / "incidents").mkdir(parents=True)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def cli(self, *args: str, ok: bool = True) -> subprocess.CompletedProcess[str]:
        result = subprocess.run(["python3", str(SCRIPT), *args, "--root", str(self.root)], text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
        return result

    def _record(self, rec_id: str, title: str, *, status: str = "active", tclass: str = "rule_only", pred: str = "") -> str:
        pred_block = f"activation_predicate:\n  {pred}\n" if pred else ""
        return (
            f"---\nid: {rec_id}\nstatus: {status}\ntrigger_class: {tclass}\n{pred_block}---\n\n"
            f"# {title}\n\n## WHEN\n\nWhen condition holds.\n\n## DO\n\nDo the right action.\n\n## VERIFY\n\nCheck the output.\n"
        )

    def test_empty_refresh_and_check_incidents(self) -> None:
        self.assertIn("MISSING_INCIDENTS_INDEX", self.cli("check-incidents", ok=False).stdout)
        self.cli("refresh-incidents")
        expected = "# Incidents\n\n## Active incidents\n\nNo active incidents.\n"
        self.assertEqual((self.root / ".agents/Incidents.md").read_text(encoding="utf-8"), expected)
        self.cli("check-incidents")

    def test_active_archive_drift_refresh_idempotence_and_nonmutation(self) -> None:
        active = self.root / ".agents/incidents/INC-0002-confirm-target.md"
        active.write_text(self._record("INC-0002", "Confirm the review target"), encoding="utf-8")
        arch_dir = self.root / ".agents/incidents/archive"
        arch_dir.mkdir(parents=True)
        closed = arch_dir / "INC-0001-old-rule.md"
        closed.write_text(self._record("INC-0001", "Old closed rule", status="closed"), encoding="utf-8")

        active_before = active.read_bytes()
        closed_before = closed.read_bytes()

        self.cli("refresh-incidents")
        index_path = self.root / ".agents/Incidents.md"
        first = index_path.read_bytes()
        self.assertEqual(
            first.decode("utf-8"),
            "# Incidents\n\n## Active incidents\n\n- [INC-0002](incidents/INC-0002-confirm-target.md) Confirm the review target\n",
        )
        self.cli("check-incidents")
        self.cli("refresh-incidents")
        self.assertEqual(first, index_path.read_bytes())
        self.assertEqual(active_before, active.read_bytes())
        self.assertEqual(closed_before, closed.read_bytes())

        # Deliberate drift detected, then repaired
        index_path.write_text("# Incidents\n\n## Active incidents\n\nNo active incidents.\n", encoding="utf-8")
        self.assertIn("STALE_INCIDENTS_INDEX", self.cli("check-incidents", ok=False).stdout)
        self.cli("refresh-incidents")
        self.cli("check-incidents")

    def test_duplicate_id_and_invalid_record_fail(self) -> None:
        (self.root / ".agents/incidents/INC-0001-one.md").write_text(self._record("INC-0001", "One"), encoding="utf-8")
        # Two non-archive files with the same ID must always fail closed with DUPLICATE_INCIDENT_ID
        (self.root / ".agents/incidents/INC-0001-dup.md").write_text(self._record("INC-0001", "Dup"), encoding="utf-8")
        self.assertIn("DUPLICATE_INCIDENT_ID", self.cli("check-incidents", ok=False).stdout)
        (self.root / ".agents/incidents/INC-0001-dup.md").unlink()
        (self.root / ".agents/incidents/INC-0002-bad.md").write_text("---\nid: INC-0002\nstatus: active\ntrigger_class: rule_only\n---\n# Missing sections\n", encoding="utf-8")
        self.assertIn("INVALID_INCIDENT_BODY", self.cli("check-incidents", ok=False).stdout)


class DebtAdvisoryCheckTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / ".agents/memory").mkdir(parents=True)
        (self.root / ".agents/Context.md").write_text(BASE.format(title="Context", kind="context") + "# Context\n", encoding="utf-8")
        (self.root / ".agents/Lessons.md").write_text(BASE.format(title="Lessons", kind="lessons") + "# Lessons\n", encoding="utf-8")
        (self.root / ".agents/Memory.md").write_text(BASE.format(title="Memory", kind="memory") + "# Memory\n\n## Active facts\n", encoding="utf-8")
        self.cli("refresh-memory")

    def tearDown(self) -> None:
        self.temp.cleanup()

    def cli(self, *args: str, ok: bool = True) -> subprocess.CompletedProcess[str]:
        result = subprocess.run(["python3", str(SCRIPT), *args, "--root", str(self.root)], text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
        return result

    def test_absent_and_valid_debt_ledger_produce_no_warnings(self) -> None:
        res_absent = self.cli("check")
        self.assertNotIn("WARN DEBT", res_absent.stdout)

        valid_debt = (
            "---\n"
            "title: Engineering Debt\n"
            "date: 2026-12-13\n"
            "updated: 2026-12-13\n"
            "type: debt-ledger\n"
            "status: active\n"
            "tags: [governance, debt]\n"
            "---\n\n"
            "# Engineering Debt\n\n"
            "## DEBT-0001\n"
            "- status: open\n"
            "- origin: owner-deferred\n"
            "- summary: Defer non-critical refactor.\n"
            "- unblock_condition: Downstream vaults adopt PR #16.\n"
            "- source_evidence: [Context.md](Context.md)\n"
            "- resolved_by: none\n\n"
            "## DEBT-0002\n"
            "- status: resolved\n"
            "- origin: redteam-low\n"
            "- summary: Tighten parser check.\n"
            "- unblock_condition: Next hardening PR.\n"
            "- source_evidence: [Context.md](Context.md)\n"
            "- resolved_by: Fixed in [Context.md](Context.md)\n"
        )
        (self.root / ".agents/Debt.md").write_text(valid_debt, encoding="utf-8")
        res_valid = self.cli("check")
        self.assertNotIn("WARN DEBT", res_valid.stdout)
        self.assertIn("OK check", res_valid.stdout)

    def test_invalid_debt_warns_advisory_without_failing_check(self) -> None:
        bad_debt = (
            "---\n"
            "title: Engineering Debt\n"
            "date: 2026-12-13\n"
            "updated: 2026-12-13\n"
            "type: debt-ledger\n"
            "status: active\n"
            "tags: [governance, debt]\n"
            "---\n\n"
            "# Engineering Debt\n\n"
            "## DEBT-0001\n"
            "- status: bogus\n"
            "- origin: owner-deferred\n"
            "- summary: Bad status.\n"
            "- unblock_condition: Some gate.\n"
            "- source_evidence: [Context.md](Context.md)\n"
            "- resolved_by: should-be-none\n\n"
            "## DEBT-0001\n"
            "- status: resolved\n"
            "- origin: agent-finding\n"
            "- summary: Duplicate ID and missing resolved_by.\n"
            "- unblock_condition: Some gate.\n"
            "- source_evidence: [Context.md](Context.md)\n"
            "- resolved_by: none\n"
        )
        debt_path = self.root / ".agents/Debt.md"
        debt_path.write_text(bad_debt, encoding="utf-8")
        before_bytes = debt_path.read_bytes()

        res = self.cli("check", ok=True)
        self.assertIn("OK check", res.stdout)
        self.assertIn("WARN DEBT .agents/Debt.md:", res.stdout)
        self.assertIn("invalid status", res.stdout)
        self.assertIn("duplicate debt id DEBT-0001", res.stdout)
        self.assertIn("requires non-empty resolved_by evidence", res.stdout)
        self.assertEqual(debt_path.read_bytes(), before_bytes, "advisory check must not rewrite Debt.md")

        # Existing anchor errors still fail with exit 1
        (self.root / ".agents/Lessons.md").write_text("# Broken\n", encoding="utf-8")
        res_fail = self.cli("check", ok=False)
        self.assertIn("INVALID_FRONTMATTER", res_fail.stdout)

    def test_malformed_debt_tags_frontmatter_warns_without_crashing(self) -> None:
        for tags_block in (
            "tags: [governance, debt]\n  - extra\n",
            "tags: debt\n  - extra\n",
        ):
            with self.subTest(tags_block=tags_block):
                bad = (
                    "---\n"
                    "title: Engineering Debt\n"
                    "date: 2026-12-13\n"
                    "updated: 2026-12-13\n"
                    "type: debt-ledger\n"
                    "status: active\n"
                    f"{tags_block}"
                    "---\n\n"
                    "# Engineering Debt\n"
                )
                (self.root / ".agents/Debt.md").write_text(bad, encoding="utf-8")
                res = self.cli("check", ok=True)
                self.assertIn("WARN DEBT .agents/Debt.md:1 invalid frontmatter", res.stdout)
                self.assertIn("OK check", res.stdout)


class WaveAT1IncidentAndLockTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / ".agents/memory").mkdir(parents=True)
        (self.root / ".agents/Context.md").write_text(BASE.format(title="Context", kind="context") + "# Context\n", encoding="utf-8")
        (self.root / ".agents/Lessons.md").write_text(BASE.format(title="Lessons", kind="lessons") + "# Lessons\n", encoding="utf-8")
        (self.root / ".agents/Memory.md").write_text(BASE.format(title="Memory", kind="memory") + "# Memory\n\n## Active facts\n", encoding="utf-8")
        self.cli("refresh-memory")
        # Remove lock file created by setup refresh-memory so read-only tests verify zero lock creation
        (self.root / ".agents/.governance.lock").unlink(missing_ok=True)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def cli(self, *args: str, ok: bool = True) -> subprocess.CompletedProcess[str]:
        result = subprocess.run(["python3", "-B", str(SCRIPT), *args, "--root", str(self.root)], text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
        return result

    def _incident(self, inc_id: str, title: str, *, status: str = "active", occurrence: str = "") -> str:
        occ_line = f"\nOccurrence: {occurrence}\n" if occurrence else "\n"
        return (
            "---\n"
            f"id: {inc_id}\n"
            f"status: {status}\n"
            "trigger_class: rule_only\n"
            "---\n\n"
            f"# {title}\n\n"
            "## WHEN\n\n"
            f"A recurring mistake occurs.{occ_line}\n"
            "## DO\n\n"
            "Follow the ordered recording path.\n\n"
            "## VERIFY\n\n"
            "Confirm record, index, and pointer match.\n"
        )

    def test_readonly_commands_never_create_lock_and_symlink_lock_fails_closed(self) -> None:
        lock_path = self.root / ".agents/.governance.lock"
        self.assertFalse(lock_path.exists())
        self.cli("check")
        self.cli("check-retention")
        self.cli("archive-debt", "--dry-run")
        self.assertFalse(lock_path.exists(), "read-only commands must never create .governance.lock")

        # Symlinked lock must fail closed on mutating command
        decoy = self.root / "decoy.lock"
        decoy.write_text("", encoding="utf-8")
        lock_path.symlink_to(decoy)
        res = self.cli("refresh-memory", ok=False)
        self.assertIn("SYMLINK_FORBIDDEN", res.stdout)

    def test_publish_no_clobber_crash_recovery_divergent_and_stale_parent(self) -> None:
        import sys
        sys.path.insert(0, str(SCRIPT.parent))
        import governance_store as gs

        arch = self.root / ".agents/archive/test-item.md"
        payload = "immutable content\n"
        # Simulate crash after os.link before os.unlink of a stale temp file
        arch.parent.mkdir(parents=True, exist_ok=True)
        stale_tmp = arch.parent / ".test-item.md.tmp.99999.deadbeef"
        stale_tmp.write_text(payload, encoding="utf-8")
        import os
        os.link(stale_tmp, arch)

        # Retry with identical bytes succeeds idempotently without touching stale_tmp or clobbering
        digest, created = gs.publish_no_clobber(arch, payload, root=self.root)
        self.assertFalse(created)
        self.assertEqual(digest, hashlib.sha256(payload.encode("utf-8")).hexdigest())
        self.assertTrue(stale_tmp.exists(), "must never unlink unowned stale temp files")

        # Divergent bytes fail closed with ARCHIVE_COLLISION
        with self.assertRaises(gs.StoreError) as ctx:
            gs.publish_no_clobber(arch, "different content\n", root=self.root)
        self.assertEqual(ctx.exception.code, "ARCHIVE_COLLISION")
        self.assertEqual(arch.read_text(encoding="utf-8"), payload)

        # Stale parent snapshot triggers CONCURRENT_MODIFICATION
        parent = self.root / ".agents/Lessons.md"
        snap = gs._snapshot_file(parent, root=self.root)
        parent.write_text(parent.read_text(encoding="utf-8") + "\n## [2026-12-16 10:00] Concurrent\n- Lesson: x\n", encoding="utf-8")
        with self.assertRaises(gs.StoreError) as ctx2:
            gs.atomic_write(parent, "overwrite\n", expected_snapshot=snap, check_snapshot=True, root=self.root)
        self.assertEqual(ctx2.exception.code, "CONCURRENT_MODIFICATION")

    def test_one_level_session_subdir_index_and_canonical_lessons_pointer(self) -> None:
        inc_dir = self.root / ".agents/incidents"
        sess_dir = inc_dir / "2026-12-16--wave-a"
        sess_dir.mkdir(parents=True)
        (inc_dir / "INC-0001-flat-rule.md").write_text(
            self._incident("INC-0001", "Flat rule", occurrence="2026-12-16 session-1"),
            encoding="utf-8",
        )
        (sess_dir / "INC-0002-session-rule.md").write_text(
            self._incident("INC-0002", "Session rule", occurrence="2026-12-16 session-1"),
            encoding="utf-8",
        )
        self.cli("refresh-incidents")
        root_idx = (self.root / ".agents/Incidents.md").read_text(encoding="utf-8")
        self.assertIn("- [INC-0001](incidents/INC-0001-flat-rule.md) Flat rule", root_idx)
        self.assertIn("- [INC-0002](incidents/2026-12-16--wave-a/INC-0002-session-rule.md) Session rule", root_idx)
        sess_idx = (sess_dir / "INDEX.md").read_text(encoding="utf-8")
        self.assertIn("- [INC-0002](INC-0002-session-rule.md) Session rule", sess_idx)

        # Missing canonical Lessons.md pointers flagged for occurrence-tagged incidents
        res_missing = self.cli("check-incidents")
        self.assertIn("WARN LESSONS_MISSING_INCIDENT_POINTER", res_missing.stdout)
        self.assertIn("INC-0001", res_missing.stdout)
        self.assertIn("INC-0002", res_missing.stdout)

        # Add canonical pointers + historical prose mentioning INC-9999 (exempt)
        lessons = self.root / ".agents/Lessons.md"
        lessons.write_text(
            lessons.read_text(encoding="utf-8")
            + "\n## [2026-12-16 10:00] Flat rule pointer\n"
            + "- Lesson [INC-0001](incidents/INC-0001-flat-rule.md): Follow flat rule.\n"
            + "- Why: Verified.\n\n"
            + "## [2026-12-16 10:01] Session rule pointer\n"
            + "- Lesson [INC-0002](incidents/2026-12-16--wave-a/INC-0002-session-rule.md): Follow session rule.\n"
            + "- Why: Verified.\n\n"
            + "## [2026-12-16 10:02] Historical prose note\n"
            + "- Lesson: Mentioning INC-9999 in prose is exempt from pointer checks.\n"
            + "- Why: Legacy compatibility.\n",
            encoding="utf-8",
        )
        res_clean = self.cli("check-incidents")
        self.assertNotIn("WARN LESSONS_", res_clean.stdout)
        res_check = self.cli("check")
        self.assertNotIn("WARN LESSONS_", res_check.stdout)

        # Stale session INDEX.md fails check-incidents
        (sess_dir / "INDEX.md").write_text("# stale\n", encoding="utf-8")
        self.assertIn("STALE_SESSION_INCIDENTS_INDEX", self.cli("check-incidents", ok=False).stdout)
        self.cli("refresh-incidents")

        # Duplicate pointer across Lessons.md and archive/lessons/ with ../../incidents/ rebasing
        arch_lessons = self.root / ".agents/archive/lessons"
        arch_lessons.mkdir(parents=True)
        (arch_lessons / "Lessons.20261216T000000.md").write_text(
            BASE.format(title="Lessons Archive", kind="lessons-archive")
            + "# Lessons Archive\n\n## [2026-12-16 09:00] Old copy\n"
            + "- Lesson [INC-0001](../../incidents/INC-0001-flat-rule.md): Duplicate pointer.\n"
            + "- Lesson [INC-0009](../../incidents/INC-0009-missing.md): Dangling pointer.\n",
            encoding="utf-8",
        )
        res_dup = self.cli("check-incidents")
        self.assertIn("WARN LESSONS_DUPLICATE_INCIDENT_POINTER INC-0001", res_dup.stdout)
        self.assertIn("WARN LESSONS_DANGLING_INCIDENT_POINTER", res_dup.stdout)
        self.assertIn("INC-0009", res_dup.stdout)

    def test_concurrent_lock_serializes_mutations(self) -> None:
        import concurrent.futures
        import sys
        sys.path.insert(0, str(SCRIPT.parent))
        import governance_store as gs

        events: list[str] = []

        def worker(tag: str) -> None:
            with gs.governance_lock(self.root):
                events.append(f"enter-{tag}")
                import time
                time.sleep(0.05)
                events.append(f"exit-{tag}")

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(worker, "a")
            f2 = pool.submit(worker, "b")
            f1.result()
            f2.result()

        # Serialized: either a completes before b enters, or b completes before a enters
        self.assertIn(events, (["enter-a", "exit-a", "enter-b", "exit-b"], ["enter-b", "exit-b", "enter-a", "exit-a"]))

    def test_recurrence_lines_accepted_and_never_counted_as_duplicate_occurrence(self) -> None:
        inc_dir = self.root / ".agents/incidents"
        inc_dir.mkdir(parents=True)

        def record(inc_id: str, title: str, when_lines: str) -> str:
            return (
                f"---\nid: {inc_id}\nstatus: active\ntrigger_class: rule_only\n---\n\n# {title}\n\n"
                f"## WHEN\n\nA recurring mistake occurs.\n{when_lines}\n## DO\n\nD\n\n## VERIFY\n\nV\n"
            )

        # One Occurrence: plus N Recurrence: lines is accepted; shared Recurrence: values never collide.
        (inc_dir / "INC-0001-first.md").write_text(
            record(
                "INC-0001",
                "First",
                "Occurrence: 2026-12-16 s1\nRecurrence: 2026-12-17 s2\nRecurrence: 2026-12-18 s3\n",
            ),
            encoding="utf-8",
        )
        (inc_dir / "INC-0002-second.md").write_text(
            record("INC-0002", "Second", "Occurrence: 2026-12-16 s9\nRecurrence: 2026-12-17 s2\n"),
            encoding="utf-8",
        )
        # Zero Recurrence: lines stays valid.
        (inc_dir / "INC-0003-third.md").write_text(
            record("INC-0003", "Third", "Occurrence: 2026-12-16 s10\n"),
            encoding="utf-8",
        )
        self.cli("refresh-incidents")
        res_ok = self.cli("check-incidents")
        self.assertNotIn("INCIDENT_DUPLICATE_OCCURRENCE", res_ok.stdout)
        self.assertNotIn("RECURRENCE_REF", res_ok.stdout)

        # Two Occurrence: lines still fail closed.
        (inc_dir / "INC-0004-two-occ.md").write_text(
            record("INC-0004", "Two occ", "Occurrence: 2026-12-16 a\nOccurrence: 2026-12-17 b\nRecurrence: 2026-12-18 c\n"),
            encoding="utf-8",
        )
        self.assertIn("AMBIGUOUS_OCCURRENCE_REF", self.cli("check-incidents", ok=False).stdout)
        (inc_dir / "INC-0004-two-occ.md").unlink()

        # An empty Recurrence: value fails closed and never captures the next line.
        (inc_dir / "INC-0004-empty-rec.md").write_text(
            record("INC-0004", "Empty rec", "Occurrence: 2026-12-16 a\nRecurrence:\nOrdinary prose line.\n"),
            encoding="utf-8",
        )
        self.assertIn("INVALID_RECURRENCE_REF", self.cli("check-incidents", ok=False).stdout)

    def test_duplicate_recurrence_value_within_one_record_fails_closed(self) -> None:
        inc_dir = self.root / ".agents/incidents"
        inc_dir.mkdir(parents=True)

        def record(when_lines: str) -> str:
            return (
                "---\nid: INC-0001\nstatus: active\ntrigger_class: rule_only\n---\n\n# Dup rec\n\n"
                f"## WHEN\n\nA recurring mistake occurs.\n{when_lines}\n## DO\n\nD\n\n## VERIFY\n\nV\n"
            )

        target = inc_dir / "INC-0001-dup-rec.md"
        # Distinct Recurrence: values stay allowed.
        target.write_text(
            record("Occurrence: 2026-12-16 s1\nRecurrence: 2026-12-17 s2\nRecurrence: 2026-12-17 s3\n"),
            encoding="utf-8",
        )
        self.cli("refresh-incidents")
        self.assertNotIn("RECURRENCE_REF", self.cli("check-incidents").stdout)

        # The same value twice (equal after stripping surrounding whitespace) fails closed.
        target.write_text(
            record("Occurrence: 2026-12-16 s1\nRecurrence: 2026-12-17 s2\nRecurrence:   2026-12-17 s2  \n"),
            encoding="utf-8",
        )
        self.assertIn("DUPLICATE_RECURRENCE_REF", self.cli("check-incidents", ok=False).stdout)


class WaveAT2DebtArchiveTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / ".agents/memory").mkdir(parents=True)
        (self.root / ".agents/Context.md").write_text(BASE.format(title="Context", kind="context") + "# Context\n", encoding="utf-8")
        (self.root / ".agents/Lessons.md").write_text(BASE.format(title="Lessons", kind="lessons") + "# Lessons\n", encoding="utf-8")
        (self.root / ".agents/Memory.md").write_text(BASE.format(title="Memory", kind="memory") + "# Memory\n\n## Active facts\n", encoding="utf-8")
        (self.root / "handoff/archived").mkdir(parents=True)
        (self.root / "handoff/archived/HANDOFF-legacy.md").write_text("# Legacy Handoff\n", encoding="utf-8")
        (self.root / "docs/design").mkdir(parents=True)
        (self.root / "docs/design/sample.md").write_text("# Sample Design\n", encoding="utf-8")
        self.cli("refresh-memory")
        (self.root / ".agents/.governance.lock").unlink(missing_ok=True)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def cli(self, *args: str, ok: bool = True) -> subprocess.CompletedProcess[str]:
        result = subprocess.run(["python3", "-B", str(SCRIPT), *args, "--root", str(self.root)], text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
        return result

    def _ledger(self, blocks: list[str]) -> str:
        return (
            "---\n"
            "title: Engineering Debt\n"
            "date: 2026-12-13\n"
            "updated: 2026-12-16\n"
            "type: debt-ledger\n"
            "status: active\n"
            "tags: [governance, debt]\n"
            "---\n\n"
            "# Engineering Debt\n\n"
            + "\n\n".join(blocks)
            + "\n"
        )

    def test_absent_ledger_is_sterile_noop_without_lock(self) -> None:
        self.cli("archive-debt")
        self.cli("archive-debt", "--dry-run")
        self.assertFalse((self.root / ".agents/.governance.lock").exists())
        self.assertFalse((self.root / ".agents/archive/debt").exists())

    def test_archive_debt_dry_run_and_execute_with_link_rebasing_and_monotonic_id(self) -> None:
        import sys
        sys.path.insert(0, str(SCRIPT.parent))
        import governance_store as gs

        ledger_text = self._ledger([
            "## DEBT-0001\n"
            "- status: resolved\n"
            "- origin: owner-deferred\n"
            "- summary: First resolved item.\n"
            "- unblock_condition: Merge PR.\n"
            "- source_evidence: [HANDOFF-legacy.md](../handoff/HANDOFF-legacy.md); [Context.md](Context.md); [PR #1](https://example.org/pr/1); [DEBT-0002](Debt.md#debt-0002)\n"
            "- resolved_by: [sample.md](../docs/design/sample.md); [DEBT-0003](#debt-0003)",
            "## DEBT-0002\n"
            "- status: open\n"
            "- origin: owner-deferred\n"
            "- summary: Active open item.\n"
            "- unblock_condition: Pending gate.\n"
            "- source_evidence: [Context.md](Context.md)\n"
            "- resolved_by: none",
            "## DEBT-0003\n"
            "- status: dropped\n"
            "- origin: redteam-low\n"
            "- summary: Dropped item.\n"
            "- unblock_condition: Owner decision.\n"
            "- source_evidence: [Context.md](Context.md)\n"
            "- resolved_by: Dropped per [Context.md](Context.md)",
            "## DEBT-0005\n"
            "- status: unblocked\n"
            "- origin: agent-finding\n"
            "- summary: Unblocked item with gap at 0004.\n"
            "- unblock_condition: Ready.\n"
            "- source_evidence: [Context.md](Context.md)\n"
            "- resolved_by: none",
        ])
        debt_path = self.root / ".agents/Debt.md"
        debt_path.write_text(ledger_text, encoding="utf-8")
        before_bytes = debt_path.read_bytes()

        # Dry-run: zero mutation, zero lock
        dry = self.cli("archive-debt", "--dry-run")
        self.assertIn("DEBT-0001", dry.stdout)
        self.assertIn("DEBT-0003", dry.stdout)
        self.assertEqual(debt_path.read_bytes(), before_bytes)
        self.assertFalse((self.root / ".agents/.governance.lock").exists())
        self.assertFalse((self.root / ".agents/archive/debt").exists())

        # Execute archive
        self.cli("archive-debt")
        active_text = debt_path.read_text(encoding="utf-8")
        self.assertNotIn("## DEBT-0001", active_text)
        self.assertNotIn("## DEBT-0003", active_text)
        self.assertNotIn("## Arsip", active_text)
        self.assertIn("## DEBT-0002", active_text)
        self.assertIn("## DEBT-0005", active_text)

        arch1 = (self.root / ".agents/archive/debt/DEBT-0001.md").read_text(encoding="utf-8")
        self.assertIn("type: debt-archive", arch1)
        self.assertIn("../../../handoff/archived/HANDOFF-legacy.md", arch1)
        self.assertIn("(archived from `../handoff/HANDOFF-legacy.md`)", arch1)
        self.assertIn("https://example.org/pr/1", arch1)
        self.assertIn("../../Context.md", arch1)
        self.assertIn("INDEX.md#debt-0002", arch1)
        self.assertIn("./DEBT-0003.md#debt-0003", arch1)
        idx_text = (self.root / ".agents/archive/debt/INDEX.md").read_text(encoding="utf-8")
        self.assertIn('<a id="debt-0002"></a>[DEBT-0002](../../Debt.md#debt-0002) (active)', idx_text)
        self.assertIn('<a id="debt-0001"></a>[DEBT-0001](DEBT-0001.md#debt-0001) (archived)', idx_text)
        self.assertIn("../../../docs/design/sample.md", arch1)

        # Check passes with zero WARN DEBT
        res_check = self.cli("check")
        self.assertNotIn("WARN DEBT", res_check.stdout)

        # Monotonic ID scan exceeds both active (0005) and archived (0003) without gap reuse (0004 skipped)
        self.assertEqual(gs.next_debt_id(self.root), "DEBT-0006")

        # Archive-only history (active Debt.md removed): next_debt_id still exceeds max archived ID (0003 -> 0004)
        debt_path.unlink()
        self.assertEqual(gs.next_debt_id(self.root), "DEBT-0004")

    def test_debt_guards_exhaustion_duplicate_nonterminal_and_missing_handoff(self) -> None:
        import sys
        sys.path.insert(0, str(SCRIPT.parent))
        import governance_store as gs

        # 9999 exhaustion fails closed
        debt_path = self.root / ".agents/Debt.md"
        debt_path.write_text(
            self._ledger([
                "## DEBT-9999\n- status: open\n- origin: owner-deferred\n- summary: Max.\n- unblock_condition: Done.\n- source_evidence: [Context.md](Context.md)\n- resolved_by: none"
            ]),
            encoding="utf-8",
        )
        with self.assertRaises(gs.StoreError) as ctx:
            gs.next_debt_id(self.root)
        self.assertEqual(ctx.exception.code, "DEBT_ID_EXHAUSTED")

        # Missing archived handoff target fails closed
        debt_path.write_text(
            self._ledger([
                "## DEBT-0001\n- status: resolved\n- origin: owner-deferred\n- summary: Missing handoff.\n- unblock_condition: Done.\n- source_evidence: [missing](../handoff/HANDOFF-nonexistent.md)\n- resolved_by: [Context.md](Context.md)"
            ]),
            encoding="utf-8",
        )
        res_miss = self.cli("archive-debt", ok=False)
        self.assertIn("UNRESOLVED_ARCHIVE_LINK", res_miss.stdout)

        # Non-terminal record in archive triggers advisory warning and next_debt_id fail-closed
        arch_dir = self.root / ".agents/archive/debt"
        arch_dir.mkdir(parents=True)
        (arch_dir / "DEBT-0010.md").write_text(
            "---\ntitle: DEBT-0010 Archive\ndate: 2026-12-16\nupdated: 2026-12-16\ntype: debt-archive\nstatus: active\ntags: [debt]\n---\n\n# DEBT-0010\n\n"
            "## DEBT-0010\n- status: open\n- origin: owner-deferred\n- summary: Bad.\n- unblock_condition: Gate.\n- source_evidence: [Context.md](Context.md)\n- resolved_by: none\n",
            encoding="utf-8",
        )
        debt_path.write_text(
            self._ledger([
                "## DEBT-0010\n- status: open\n- origin: owner-deferred\n- summary: Dup.\n- unblock_condition: Gate.\n- source_evidence: [Context.md](Context.md)\n- resolved_by: none"
            ]),
            encoding="utf-8",
        )
        res_warn = self.cli("check", ok=True)
        self.assertIn("non-terminal status 'open'", res_warn.stdout)
        self.assertIn("duplicate debt id DEBT-0010", res_warn.stdout)
        with self.assertRaises(gs.StoreError) as ctx2:
            gs.next_debt_id(self.root)
        self.assertEqual(ctx2.exception.code, "NON_TERMINAL_ARCHIVED_DEBT")


class WaveAT3AnchorLengthAndTrimTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / ".agents/memory").mkdir(parents=True)
        (self.root / ".agents/Context.md").write_text(BASE.format(title="Context", kind="context") + "# Context\n", encoding="utf-8")
        (self.root / ".agents/Lessons.md").write_text(BASE.format(title="Lessons", kind="lessons") + "# Lessons\n", encoding="utf-8")
        (self.root / ".agents/Memory.md").write_text(BASE.format(title="Memory", kind="memory") + "# Memory\n\n## Active facts\n", encoding="utf-8")
        self.cli("refresh-memory")

    def tearDown(self) -> None:
        self.temp.cleanup()

    def cli(self, *args: str, ok: bool = True) -> subprocess.CompletedProcess[str]:
        result = subprocess.run(["python3", "-B", str(SCRIPT), *args, "--root", str(self.root)], text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
        return result

    def test_entry_length_check_fences_crlf_strict_and_post_arsip_recovery(self) -> None:
        ctx_path = self.root / ".agents/Context.md"
        # 4-line compliant entry passes strict check
        ctx_path.write_text(
            BASE.format(title="Context", kind="context")
            + "# Context\n\n"
            + "## [2026-12-16 10:00] Compliant\n"
            + "- What happened: A\n"
            + "- Result: B\n"
            + "- Current position: C\n",
            encoding="utf-8",
        )
        res_ok = self.cli("check", "--strict-entry-length")
        self.assertNotIn("WARN ANCHOR_", res_ok.stdout)

        # Oversized with CRLF, code fence, duplicate headings, manual ## Arsip row, and stranded post-Arsip entry
        ctx_path.write_bytes(
            (
                BASE.format(title="Context", kind="context")
                + "# Context\n\n"
                + "## [2026-12-16 10:00] Duplicate Heading\r\n"
                + "- Line 1\r\n"
                + "```\r\n"
                + "code\r\n"
                + "```\r\n\r\n"
                + "## [2026-12-16 10:00] Duplicate Heading\r\n"
                + "- Line A\r\n"
                + "- Line B\r\n"
                + "- Line C\r\n"
                + "- Line D\r\n\r\n"
                + "## Arsip\r\n\r\n"
                + "- Manual archive note (no sha256)\r\n\r\n"
                + "## [2026-12-16 11:00] Stranded after Arsip\r\n"
                + "- What happened: Appended at EOF.\r\n"
                + "- Result: Stranded.\r\n"
                + "- Current position: Recovered.\r\n"
            ).encode("utf-8")
        )
        res_warn = self.cli("check", ok=True)
        self.assertIn("WARN ANCHOR_ENTRY_LENGTH .agents/Context.md:", res_warn.stdout)
        self.assertIn("WARN ANCHOR_MISPLACED_AFTER_ARSIP .agents/Context.md:", res_warn.stdout)
        self.cli("check", "--strict-entry-length", ok=False)

        # Lossless trim-oversized archives verbatim originals before condensing + recovers stranded entry + preserves manual row
        self.cli("rotate-anchors", "--trim-oversized", "--timestamp", "20261216T120000")
        after = ctx_path.read_text(encoding="utf-8")
        self.assertIn("- Manual archive note (no sha256)", after)
        self.assertIn("## [2026-12-16 11:00] Stranded after Arsip", after)
        self.assertLess(after.index("## [2026-12-16 11:00] Stranded after Arsip"), after.index("## Arsip"))
        # Unique disambiguated slugs for duplicate headings
        self.assertIn("(archive/context/Context.20261216T120000.md#2026-12-16-1000-duplicate-heading)", after)
        self.assertIn("(archive/context/Context.20261216T120000.md#2026-12-16-1000-duplicate-heading-2)", after)

        arch = self.root / ".agents/archive/context/Context.20261216T120000.md"
        self.assertTrue(arch.is_file())
        arch_text = arch.read_text(encoding="utf-8")
        self.assertIn("```\ncode\n```", arch_text)
        self.assertIn("- Line D", arch_text)

        # Strict check now passes cleanly, and second rerun is idempotent no-op
        self.cli("check", "--strict-entry-length", ok=True)
        before_rerun = ctx_path.read_bytes()
        self.cli("rotate-anchors", "--trim-oversized", "--timestamp", "20261216T120001")
        self.assertEqual(ctx_path.read_bytes(), before_rerun)
        self.assertFalse((self.root / ".agents/archive/context/Context.20261216T120001.md").exists())

    def test_normal_rotation_losslessly_archives_oversized_retained_and_fails_if_still_over_64k(self) -> None:
        lessons_path = self.root / ".agents/Lessons.md"
        entries = []
        for i in range(105):
            if i == 104:
                entries.append(
                    f"## [2026-12-16 10:{i:02d}] Big retained\n- L1\n- L2\n- L3\n- L4\n- L5\n"
                )
            else:
                entries.append(f"## [2026-12-16 09:{i:02d}] Entry {i}\n- Lesson: rule {i}\n- Why: proof {i}\n")
        lessons_path.write_text(BASE.format(title="Lessons", kind="lessons") + "# Lessons\n\n" + "\n".join(entries), encoding="utf-8")

        self.cli("rotate-anchors", "--timestamp", "20261216T130000")
        self.cli("check", "--strict-entry-length", ok=True)
        arch = (self.root / ".agents/archive/lessons/Lessons.20261216T130000.md").read_text(encoding="utf-8")
        self.assertIn("- L5", arch, "normal rotate_one must losslessly archive oversized retained entry before condensing")

        # Retained <=30 entries still >64 KiB must fail without mutating parent or creating archive
        huge_entries = [f"## [2026-12-16 10:{i:02d}] Huge {i}\n- Lesson: {'x' * 4000}\n- Why: big\n" for i in range(25)]
        lessons_path.write_text(BASE.format(title="Lessons", kind="lessons") + "# Lessons\n\n" + "\n".join(huge_entries), encoding="utf-8")
        before_huge = lessons_path.read_bytes()
        res_fail = self.cli("rotate-anchors", "--trim-oversized", "--timestamp", "20261216T140000", ok=False)
        self.assertIn("OVERSIZED_ACTIVE_WINDOW", res_fail.stdout)
        self.assertEqual(lessons_path.read_bytes(), before_huge)
        self.assertFalse((self.root / ".agents/archive/lessons/Lessons.20261216T140000.md").exists())


class WaveAT4MemoryAndRetentionHygieneTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / ".agents/memory").mkdir(parents=True)
        (self.root / ".agents/memory/.gitkeep").write_text("", encoding="utf-8")
        (self.root / ".agents/Context.md").write_text(BASE.format(title="Context", kind="context") + "# Context\n", encoding="utf-8")
        (self.root / ".agents/Lessons.md").write_text(BASE.format(title="Lessons", kind="lessons") + "# Lessons\n", encoding="utf-8")
        (self.root / ".agents/Memory.md").write_text(BASE.format(title="Memory", kind="memory") + "# Memory\n\n## Active facts\n", encoding="utf-8")
        self.cli("refresh-memory")
        (self.root / ".agents/.governance.lock").unlink(missing_ok=True)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def cli(self, *args: str, ok: bool = True) -> subprocess.CompletedProcess[str]:
        result = subprocess.run(["python3", "-B", str(SCRIPT), *args, "--root", str(self.root)], text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
        return result

    def test_memory_non_fact_subdir_warning(self) -> None:
        res_clean = self.cli("check")
        self.assertNotIn("WARN MEMORY_NON_FACT_SUBDIR", res_clean.stdout)

        (self.root / ".agents/memory/stray-run").mkdir()
        (self.root / ".agents/memory/notes.txt").write_text("stray\n", encoding="utf-8")
        res_warn = self.cli("check")
        self.assertIn("WARN MEMORY_NON_FACT_SUBDIR .agents/memory/stray-run", res_warn.stdout)
        self.assertIn("WARN MEMORY_NON_FACT_SUBDIR .agents/memory/notes.txt", res_warn.stdout)

    def test_retention_hygiene_thresholds_pins_style_css_flags_and_zero_mutation(self) -> None:
        import os

        # Runtime roots must never be accepted by destructive compact-archive
        for bad_loc in ("runs", "previews", "pane-runs", "sessions/runs"):
            res = subprocess.run(
                ["python3", "-B", str(SCRIPT), "compact-archive", "--location", bad_loc, "--root", str(self.root)],
                text=True, capture_output=True, timeout=10,
            )
            self.assertEqual(res.returncode, 2)

        # 1. Completed runs: 10 is dormant; 11 triggers review-cleanup for oldest 1; active/pinned/symlink/invalid excluded
        runs = self.root / ".agents/sessions/runs"
        for i in range(10):
            flag = runs / f"run-{i:02d}" / "monitor" / "terminal.flag"
            flag.parent.mkdir(parents=True)
            flag.write_text("DONE\n", encoding="utf-8")
            os.utime(flag, (1700000000 + i * 10, 1700000000 + i * 10))
        # Active run without terminal.flag + pinned completed run + symlink flag + invalid flags + symlink monitor dir
        (runs / "run-active" / "monitor").mkdir(parents=True)
        pinned_flag = runs / "run-pinned" / "monitor" / "terminal.flag"
        pinned_flag.parent.mkdir(parents=True)
        pinned_flag.write_text("DONE\n", encoding="utf-8")
        (runs / "run-pinned" / "PINNED").write_text("keep\n", encoding="utf-8")
        sym_flag_dir = runs / "run-symflag" / "monitor"
        sym_flag_dir.mkdir(parents=True)
        (sym_flag_dir / "terminal.flag").symlink_to(runs / "run-00/monitor/terminal.flag")
        for bad_name, bad_body in (("run-empty", ""), ("run-json", "{}\n"), ("run-bogus", "not-a-state\n"), ("run-padded", "  DONE\n\n")):
            bf = runs / bad_name / "monitor" / "terminal.flag"
            bf.parent.mkdir(parents=True)
            bf.write_text(bad_body, encoding="utf-8")
        sym_mon_run = runs / "run-symmon"
        sym_mon_run.mkdir(parents=True)
        (sym_mon_run / "monitor").symlink_to(runs / "run-00/monitor")

        res_10 = self.cli("check-retention")
        self.assertEqual(res_10.stdout.strip(), "OK check-retention")

        flag10 = runs / "run-10" / "monitor" / "terminal.flag"
        flag10.parent.mkdir(parents=True)
        flag10.write_text("BLOCKED\n", encoding="utf-8")
        os.utime(flag10, (1700000500, 1700000500))
        res_11 = self.cli("check-retention")
        self.assertIn("RETENTION_HYGIENE sessions/runs review-cleanup eligible=1 oldest=[run-00]", res_11.stdout)

        # 2. Previews: 30 HTML + style.css + pinned HTML is dormant; 31st HTML triggers review-cleanup
        previews = self.root / ".agents/previews"
        previews.mkdir(parents=True)
        (previews / "style.css").write_text("body{}\n", encoding="utf-8")
        (previews / "PINNED").write_text("pinned.html\n", encoding="utf-8")
        (previews / "pinned.html").write_text("<h1>pinned</h1>\n", encoding="utf-8")
        for i in range(30):
            f = previews / f"p-{i:02d}.html"
            f.write_text(f"<h1>{i}</h1>\n", encoding="utf-8")
            os.utime(f, (1700000000 + i * 10, 1700000000 + i * 10))
        res_p30 = self.cli("check-retention")
        self.assertNotIn("RETENTION_HYGIENE previews", res_p30.stdout)

        f30 = previews / "p-30.html"
        f30.write_text("<h1>30</h1>\n", encoding="utf-8")
        os.utime(f30, (1700000900, 1700000900))
        res_p31 = self.cli("check-retention")
        self.assertIn("RETENTION_HYGIENE previews review-cleanup eligible=1 oldest=[p-00.html]", res_p31.stdout)
        self.assertNotIn("style.css", res_p31.stdout)
        self.assertNotIn("pinned.html", res_p31.stdout)

        # 3. Legacy pane-runs: affirmative zero-reference evidence required; active/locked/unverifiable/no-metadata excluded
        pr = self.root / ".agents/pane-runs"
        (pr / "run-active").mkdir(parents=True)  # active ref in sessions/runs/run-active
        (pr / "locked-legacy").mkdir(parents=True)
        (pr / "locked-legacy/.spawn.lock").mkdir()
        (pr / "unverifiable-legacy").mkdir(parents=True)
        (pr / "unverifiable-legacy/roster.json").write_text("{corrupt json", encoding="utf-8")
        (pr / "empty-unknown").mkdir(parents=True)  # no metadata => unknown => ineligible
        (pr / "empty-cwd").mkdir(parents=True)
        (pr / "empty-cwd/run.env").write_text("CWD=\n", encoding="utf-8")  # MED 5: empty CWD= => unverifiable
        (pr / "dup-runid").mkdir(parents=True)
        (pr / "dup-runid/run.env").write_text("CWD=/project\nRUN_ID=old\nRUN_ID=run-active\n", encoding="utf-8")  # MED 5: duplicate RUN_ID= => unverifiable
        (pr / "header-only-map").mkdir(parents=True)
        (pr / "header-only-map/pane-map.md").write_text("| Brain |\n|---|\n", encoding="utf-8")  # MED 5: header-only => unverifiable
        (pr / "incomplete-row-map").mkdir(parents=True)
        (pr / "incomplete-row-map/pane-map.md").write_text("| Brain | Pane |\n| --- | --- |\n| old |\n", encoding="utf-8")  # MED 5: incomplete row => unverifiable
        (pr / "mixed-trunc-map-1").mkdir(parents=True)
        (pr / "mixed-trunc-map-1/pane-map.md").write_text("| Brain | Pane |\n| --- | --- |\n| old | 1 |\n| run-active-worker\n", encoding="utf-8")  # MED 5: valid row must not mask truncated row
        (pr / "mixed-trunc-map-2").mkdir(parents=True)
        (pr / "mixed-trunc-map-2/pane-map.md").write_text("| Brain | Pane |\n| --- | --- |\n| old | 1 |\n| run-active-worker | 2\n", encoding="utf-8")  # MED 5: missing trailing pipe must be held
        (pr / "old-legacy").mkdir(parents=True)
        (pr / "old-legacy/roster.json").write_text('{"prefix": "old-legacy", "brains": [{"id": "worker"}]}\n', encoding="utf-8")
        res_pr = self.cli("check-retention")
        self.assertIn("RETENTION_HYGIENE pane-runs review-retire eligible=1 oldest=[old-legacy]", res_pr.stdout)
        self.assertNotIn("run-active", res_pr.stdout)
        self.assertNotIn("locked-legacy", res_pr.stdout)
        self.assertNotIn("unverifiable-legacy", res_pr.stdout)
        self.assertNotIn("empty-unknown", res_pr.stdout)
        self.assertNotIn("empty-cwd", res_pr.stdout)
        self.assertNotIn("dup-runid", res_pr.stdout)
        self.assertNotIn("header-only-map", res_pr.stdout)
        self.assertNotIn("incomplete-row-map", res_pr.stdout)
        self.assertNotIn("mixed-trunc-map-1", res_pr.stdout)
        self.assertNotIn("mixed-trunc-map-2", res_pr.stdout)

        # Zero mutation & zero lock file created by check-retention
        self.assertFalse((self.root / ".agents/.governance.lock").exists())
        self.assertTrue((runs / "run-00").is_dir())
        self.assertTrue((previews / "p-00.html").is_file())
        self.assertTrue((pr / "old-legacy").is_dir())


class Gate4R2HardeningTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / ".agents/memory").mkdir(parents=True)
        (self.root / ".agents/Context.md").write_text(BASE.format(title="Context", kind="context") + "# Context\n", encoding="utf-8")
        (self.root / ".agents/Lessons.md").write_text(BASE.format(title="Lessons", kind="lessons") + "# Lessons\n", encoding="utf-8")
        (self.root / ".agents/Memory.md").write_text(BASE.format(title="Memory", kind="memory") + "# Memory\n\n## Active facts\n", encoding="utf-8")
        self.cli("refresh-memory")

    def tearDown(self) -> None:
        self.temp.cleanup()

    def cli(self, *args: str, ok: bool = True) -> subprocess.CompletedProcess[str]:
        result = subprocess.run(["python3", "-B", str(SCRIPT), *args, "--root", str(self.root)], text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
        return result

    def _gs(self):
        import sys
        if str(SCRIPT.parent) not in sys.path:
            sys.path.insert(0, str(SCRIPT.parent))
        import governance_store as gs
        return gs

    def test_high1_interleaving_under_lock_preserves_concurrent_debt_addition(self) -> None:
        import threading, time
        gs = self._gs()
        debt_path = self.root / ".agents/Debt.md"
        initial = (
            "---\ntitle: Engineering Debt\ndate: 2026-12-13\nupdated: 2026-12-16\ntype: debt-ledger\nstatus: active\ntags: [governance, debt]\ncustom_key: keep-me\n---\n\n"
            "# Engineering Debt\n\nCustom preamble note.\n\n"
            "## DEBT-0001\n- status: resolved\n- origin: owner-deferred\n- summary: Done.\n- unblock_condition: Merged.\n- source_evidence: [Context.md](Context.md)\n- resolved_by: [Context.md](Context.md)\n\n"
            "## DEBT-0013\n- status: open\n- origin: owner-deferred\n- summary: Old open.\n- unblock_condition: Gate.\n- source_evidence: [Context.md](Context.md)\n- resolved_by: none\n"
        )
        debt_path.write_text(initial, encoding="utf-8")

        archived_result: list[str] = []
        with gs.governance_lock(self.root):
            t = threading.Thread(target=lambda: archived_result.extend(gs.command_archive_debt(self.root)))
            t.start()
            time.sleep(0.05)
            # Concurrent writer replaces DEBT-0013 with DEBT-0014 while holding lock
            updated = initial.replace("## DEBT-0013", "## DEBT-0014")
            debt_path.write_text(updated, encoding="utf-8")
        t.join(timeout=5)
        self.assertEqual(archived_result, ["DEBT-0001"])
        final_text = debt_path.read_text(encoding="utf-8")
        self.assertIn("## DEBT-0014", final_text, "archive-debt must read post-lock ledger and preserve DEBT-0014")
        self.assertNotIn("## DEBT-0013", final_text)
        self.assertIn("custom_key: keep-me", final_text, "MED 3: unrecognized frontmatter must be preserved")
        self.assertIn("Custom preamble note.", final_text, "MED 3: custom preamble must be preserved")

    def test_high2_interrupted_debt_archive_resumes_later_day_and_never_deletes_after_replace(self) -> None:
        gs = self._gs()
        debt_path = self.root / ".agents/Debt.md"
        debt_path.write_text(
            "---\ntitle: Engineering Debt\ndate: 2026-12-13\nupdated: 2026-12-16\ntype: debt-ledger\nstatus: active\ntags: [governance, debt]\n---\n\n"
            "# Engineering Debt\n\n"
            "## DEBT-0001\n- status: resolved\n- origin: owner-deferred\n- summary: Done.\n- unblock_condition: Merged.\n- source_evidence: [Context.md](Context.md)\n- resolved_by: [Context.md](Context.md)\n",
            encoding="utf-8",
        )
        # Pre-seed an identical archive from an earlier day (simulating crash after os.link before Debt.md replace)
        arch_dir = self.root / ".agents/archive/debt"
        arch_dir.mkdir(parents=True)
        arch1 = arch_dir / "DEBT-0001.md"
        arch1.write_text(
            "---\ntitle: DEBT-0001 Archive\ndate: 2026-12-15\nupdated: 2026-12-15\ntype: debt-archive\nstatus: active\ntags:\n  - governance\n  - debt\n  - archive\n---\n\n"
            "# DEBT-0001\n\n## DEBT-0001\n- status: resolved\n- origin: owner-deferred\n- summary: Done.\n- unblock_condition: Merged.\n- source_evidence: [Context.md](../../Context.md)\n- resolved_by: [Context.md](../../Context.md)\n",
            encoding="utf-8",
        )
        # next_debt_id still rejects duplicate active+archive
        with self.assertRaises(gs.StoreError) as ctx:
            gs.next_debt_id(self.root)
        self.assertEqual(ctx.exception.code, "DUPLICATE_DEBT_ID")

        # command_archive_debt resumes identical overlap cleanly even on a later day!
        archived = gs.command_archive_debt(self.root)
        self.assertEqual(archived, ["DEBT-0001"])
        self.assertNotIn("## DEBT-0001", debt_path.read_text(encoding="utf-8"))
        self.assertIn("date: 2026-12-15", arch1.read_text(encoding="utf-8"))

        # Divergent overlap still blocks fail-closed
        debt_path.write_text(
            "---\ntitle: Engineering Debt\ndate: 2026-12-13\nupdated: 2026-12-16\ntype: debt-ledger\nstatus: active\ntags: [governance, debt]\n---\n\n"
            "# Engineering Debt\n\n"
            "## DEBT-0001\n- status: resolved\n- origin: owner-deferred\n- summary: DIFFERENT.\n- unblock_condition: Merged.\n- source_evidence: [Context.md](Context.md)\n- resolved_by: [Context.md](Context.md)\n",
            encoding="utf-8",
        )
        with self.assertRaises(gs.StoreError) as ctx2:
            gs.command_archive_debt(self.root)
        self.assertEqual(ctx2.exception.code, "ARCHIVE_COLLISION")

    def test_high3_and_med4_fenced_headings_multiline_footer_blanks_and_unique_slugs(self) -> None:
        gs = self._gs()
        ctx_path = self.root / ".agents/Context.md"
        ctx_path.write_text(
            BASE.format(title="Context", kind="context")
            + "# Context\n\n"
            + "## Alpha\n- L1\n```\n## Arsip\ninside fence\n```\n\n"
            + "## Alpha\n- B1\n- B2\n- B3\n- B4\n\n"
            + "## Alpha-2\n- C1\n- C2\n- C3\n- C4\n\n"
            + "## 日本語\n- J1\n- J2\n- J3\n- J4\n\n"
            + "## Arsip Notes\n- Legitimate entry with Arsip prefix\n\n- Preserved blank in <=4-line entry\n\n"
            + "## Arsip\n\nManual multiline note line 1\nManual multiline note line 2\n- Manual row\n",
            encoding="utf-8",
        )
        # Verify parser does NOT split on fenced ## Arsip or ## Arsip Notes
        _, entries, arsip_block, misplaced = gs.split_anchor_full(ctx_path.read_text(encoding="utf-8"))
        self.assertEqual(len(entries), 5)
        self.assertEqual(misplaced, [])
        self.assertIn("Manual multiline note line 2", arsip_block)

        self.cli("rotate-anchors", "--trim-oversized", "--timestamp", "20261216T150000")
        after = ctx_path.read_text(encoding="utf-8")
        # Multiline footer preserved verbatim
        self.assertIn("Manual multiline note line 1\nManual multiline note line 2", after)
        # <=4-line entry with internal blank preserved verbatim
        self.assertIn("- Legitimate entry with Arsip prefix\n\n- Preserved blank in <=4-line entry", after)
        # No unclosed code fences in condensed Context.md
        self.assertEqual(after.count("```") % 2, 0)
        # Every condensed link destination exists as an explicit <a id="..."></a> target in the archive!
        arch_text = (self.root / ".agents/archive/context/Context.20261216T150000.md").read_text(encoding="utf-8")
        links = re.findall(r"\[archive\]\((archive/context/Context\.20261216T150000\.md#([^)]+))\)", after)
        self.assertEqual(len(links), 4)
        slugs = [slug for _, slug in links]
        self.assertEqual(len(slugs), len(set(slugs)), f"slugs must be globally unique: {slugs}")
        for _, slug in links:
            self.assertIn(f'<a id="{slug}"></a>', arch_text)
        self.cli("check", "--strict-entry-length", ok=True)

    def test_high4_no_fcntl_fails_closed_unless_override(self) -> None:
        import os
        from unittest.mock import patch
        gs = self._gs()
        with patch.object(gs, "fcntl", None):
            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop("CARIK_GOVERNANCE_EXCLUSIVE_OWNER", None)
                with self.assertRaises(gs.StoreError) as ctx:
                    with gs.governance_lock(self.root):
                        pass
                self.assertEqual(ctx.exception.code, "LOCK_UNSUPPORTED")
            # Explicit exclusive-owner override succeeds
            with gs.governance_lock(self.root, allow_unlocked=True):
                pass

    def test_med1_and_med2_inert_duplicate_and_strict_lessons_pointers(self) -> None:
        inc_dir = self.root / ".agents/incidents"
        arch_dir = inc_dir / "archive"
        sess_a = inc_dir / "2026-12-16--sess-a"
        arch_dir.mkdir(parents=True)
        sess_a.mkdir(parents=True)
        rec = (
            "---\nid: INC-0001\nstatus: active\ntrigger_class: rule_only\n---\n\n"
            "# Tolerated inert\n\n## WHEN\n\nSituation.\nOccurrence: 2026-12-16 s1\n\n## DO\n\nAct.\n\n## VERIFY\n\nCheck.\n"
        )
        arch_rec = rec.replace("status: active", "status: archived")
        (sess_a / "INC-0001-inert.md").write_text(rec, encoding="utf-8")
        (arch_dir / "INC-0001-inert.md").write_text(arch_rec, encoding="utf-8")

        # Narrow inert duplicate warns without failing refresh or check
        res_ref = self.cli("refresh-incidents", ok=True)
        self.assertIn("WARN INCIDENT_DUPLICATE_INERT_ARCHIVE INC-0001", res_ref.stdout)
        res_chk = self.cli("check-incidents", ok=True)
        self.assertIn("WARN INCIDENT_DUPLICATE_INERT_ARCHIVE INC-0001", res_chk.stdout)
        self.assertIn("WARN LESSONS_MISSING_INCIDENT_POINTER", res_chk.stdout)

        # Wrong-session pointer must be flagged as dangling!
        (self.root / ".agents/Lessons.md").write_text(
            BASE.format(title="Lessons", kind="lessons")
            + "# Lessons\n\n## [2026-12-16 10:00] Wrong session\n"
            + "- Lesson [INC-0001](incidents/2026-12-16--wrong/INC-0001-inert.md): Bad path.\n",
            encoding="utf-8",
        )
        res_wrong = self.cli("check-incidents", ok=True)
        self.assertIn("WARN LESSONS_DANGLING_INCIDENT_POINTER", res_wrong.stdout)

        # Exact session pointer passes clean
        (self.root / ".agents/Lessons.md").write_text(
            BASE.format(title="Lessons", kind="lessons")
            + "# Lessons\n\n## [2026-12-16 10:00] Right session\n"
            + "- Lesson [INC-0001](incidents/2026-12-16--sess-a/INC-0001-inert.md): Good path.\n",
            encoding="utf-8",
        )
        res_right = self.cli("check-incidents", ok=True)
        self.assertNotIn("WARN LESSONS_", res_right.stdout)

    def test_med3_fragment_verification_and_sequential_debt_archives(self) -> None:
        (self.root / "AGENTS.md").write_text("# Agents\n\n## Valid Section\n", encoding="utf-8")
        debt_path = self.root / ".agents/Debt.md"
        # Missing fragment fails closed
        debt_path.write_text(
            "---\ntitle: Engineering Debt\ndate: 2026-12-13\nupdated: 2026-12-16\ntype: debt-ledger\nstatus: active\ntags: [governance, debt]\n---\n\n"
            "# Engineering Debt\n\n"
            "## DEBT-0001\n- status: resolved\n- origin: owner-deferred\n- summary: Bad frag.\n- unblock_condition: Done.\n- source_evidence: [AGENTS](../AGENTS.md#missing-fragment)\n- resolved_by: [Context.md](Context.md)\n",
            encoding="utf-8",
        )
        self.assertIn("UNRESOLVED_ARCHIVE_FRAGMENT", self.cli("archive-debt", ok=False).stdout)

        # Sequential archive: archive DEBT-0001 first, then resolve & archive DEBT-0002 citing DEBT-0001
        debt_path.write_text(
            "---\ntitle: Engineering Debt\ndate: 2026-12-13\nupdated: 2026-12-16\ntype: debt-ledger\nstatus: active\ntags: [governance, debt]\n---\n\n"
            "# Engineering Debt\n\n"
            "## DEBT-0001\n- status: resolved\n- origin: owner-deferred\n- summary: First.\n- unblock_condition: Done.\n- source_evidence: [AGENTS](../AGENTS.md#valid-section)\n- resolved_by: [Context.md](Context.md)\n\n"
            "## DEBT-0002\n- status: open\n- origin: owner-deferred\n- summary: Second.\n- unblock_condition: Done.\n- source_evidence: [DEBT-0001](Debt.md#debt-0001)\n- resolved_by: none\n",
            encoding="utf-8",
        )
        self.cli("archive-debt")
        # Now resolve DEBT-0002 and archive it in a second run
        t2 = debt_path.read_text(encoding="utf-8").replace("- status: open", "- status: resolved").replace("- resolved_by: none", "- resolved_by: [Context.md](Context.md)")
        debt_path.write_text(t2, encoding="utf-8")
        self.cli("archive-debt")
        arch2 = (self.root / ".agents/archive/debt/DEBT-0002.md").read_text(encoding="utf-8")
        self.assertIn("DEBT-0001.md#debt-0001", arch2)

    def test_second_anchor_failure_leaves_no_partial_lessons_archive(self) -> None:
        # Context rotates cleanly while Lessons has <=30 entries >64 KiB and fails without partial archive
        ctx_entries = [f"## [2026-12-16 09:{i:02d}] C{i}\n- What happened: a\n- Result: b\n- Current position: c\n" for i in range(105)]
        (self.root / ".agents/Context.md").write_text(BASE.format(title="Context", kind="context") + "# Context\n\n" + "\n".join(ctx_entries), encoding="utf-8")
        huge_lessons = [f"## [2026-12-16 10:{i:02d}] L{i}\n- Lesson: {'z' * 4000}\n- Why: big\n" for i in range(25)]
        lessons_path = self.root / ".agents/Lessons.md"
        lessons_path.write_text(BASE.format(title="Lessons", kind="lessons") + "# Lessons\n\n" + "\n".join(huge_lessons), encoding="utf-8")
        before_lessons = lessons_path.read_bytes()
        res = self.cli("rotate-anchors", "--timestamp", "20261216T160000", ok=False)
        self.assertIn("OVERSIZED_ACTIVE_WINDOW", res.stdout)
        self.assertEqual(lessons_path.read_bytes(), before_lessons)
        self.assertFalse((self.root / ".agents/archive/lessons/Lessons.20261216T160000.md").exists())

    def test_gate4_r3_high2_fault_injection_unreadable_parent_retains_archive(self) -> None:
        from unittest.mock import patch
        gs = self._gs()
        ctx_path = self.root / ".agents/Context.md"
        ctx_path.write_text(
            BASE.format(title="Context", kind="context")
            + "# Context\n\n## [2026-12-16 10:00] Oversized\n- What happened: A\n- Result: B\n- Extra: C\n- Current position: KEEP-THIS-POSITION\n",
            encoding="utf-8",
        )
        # Fault injection: atomic_write succeeds on disk, then raises KeyboardInterrupt; parent readback fails with OSError
        real_atomic = gs.atomic_write
        real_read_bytes = Path.read_bytes
        inject_read_err = {"active": False}

        def fault_after_replace(*args, **kwargs):
            real_atomic(*args, **kwargs)
            inject_read_err["active"] = True
            raise KeyboardInterrupt("simulated interrupt right after replace")

        def fault_read_bytes(p_self):
            if inject_read_err["active"] and p_self == ctx_path:
                raise OSError("simulated unreadable parent readback")
            return real_read_bytes(p_self)

        with patch.object(gs, "atomic_write", side_effect=fault_after_replace), patch.object(Path, "read_bytes", fault_read_bytes):
            with self.assertRaises(KeyboardInterrupt):
                gs.rotate_one(self.root, "Context", "20261216T170000", trim_oversized=True)
        inject_read_err["active"] = False

        arch = self.root / ".agents/archive/context/Context.20261216T170000.md"
        self.assertTrue(arch.is_file(), "HIGH 2: archive MUST be retained when parent replace already committed")
        # MED 4: Verify Current position was preserved over Result in condensed Context.md!
        condensed = ctx_path.read_text(encoding="utf-8")
        self.assertIn("- Current position: KEEP-THIS-POSITION", condensed)

    def test_gate4_r3_med1_med2_med3_whitelist_occurrence_and_durable_cross_debt(self) -> None:
        # MED 1: extra frontmatter key on inert duplicate member must fail closed with DUPLICATE_INCIDENT_ID
        inc_dir = self.root / ".agents/incidents"
        arch_dir = inc_dir / "archive"
        arch_dir.mkdir(parents=True)
        (inc_dir / "INC-0001-a.md").write_text(
            "---\nid: INC-0001\nstatus: active\ntrigger_class: rule_only\nextra_key: forbidden\n---\n\n# A\n\n## WHEN\n\nW\n\n## DO\n\nD\n\n## VERIFY\n\nV\n",
            encoding="utf-8",
        )
        (arch_dir / "INC-0001-a.md").write_text(
            "---\nid: INC-0001\nstatus: archived\ntrigger_class: rule_only\n---\n\n# A\n\n## WHEN\n\nW\n\n## DO\n\nD\n\n## VERIFY\n\nV\n",
            encoding="utf-8",
        )
        self.assertIn("DUPLICATE_INCIDENT_ID", self.cli("check-incidents", ok=False).stdout)
        (arch_dir / "INC-0001-a.md").unlink()

        # MED 2: two same-day events ('2026-12-16 A' vs '2026-12-16 B') must NOT collide as duplicate occurrences!
        (inc_dir / "INC-0001-a.md").write_text(
            "---\nid: INC-0001\nstatus: active\ntrigger_class: rule_only\n---\n\n# A\n\n## WHEN\n\nW\nOccurrence: 2026-12-16 A\n\n## DO\n\nD\n\n## VERIFY\n\nV\n",
            encoding="utf-8",
        )
        (inc_dir / "INC-0002-b.md").write_text(
            "---\nid: INC-0002\nstatus: active\ntrigger_class: rule_only\n---\n\n# B\n\n## WHEN\n\nW\nOccurrence: 2026-12-16 B\n\n## DO\n\nD\n\n## VERIFY\n\nV\n",
            encoding="utf-8",
        )
        (self.root / ".agents/Lessons.md").write_text(
            BASE.format(title="Lessons", kind="lessons")
            + "# Lessons\n\n## [2026-12-16 10:00] A\n- Lesson [INC-0001](incidents/INC-0001-a.md): A.\n"
            + "\n## [2026-12-16 10:01] B\n- Lesson [INC-0002](incidents/INC-0002-b.md): B.\n",
            encoding="utf-8",
        )
        self.cli("refresh-incidents")
        res_occ = self.cli("check-incidents")
        self.assertNotIn("WARN INCIDENT_DUPLICATE_OCCURRENCE", res_occ.stdout)

        # LOW: Empty Occurrence: followed by prose must NOT capture next line; must fail closed with INVALID_OCCURRENCE_REF
        (inc_dir / "INC-0003-empty-occ.md").write_text(
            "---\nid: INC-0003\nstatus: active\ntrigger_class: rule_only\n---\n\n# Empty Occ\n\n## WHEN\n\nOccurrence:\nOrdinary prose line.\n\n## DO\n\nD\n\n## VERIFY\n\nV\n",
            encoding="utf-8",
        )
        self.assertIn("INVALID_OCCURRENCE_REF", self.cli("check-incidents", ok=False).stdout)
        (inc_dir / "INC-0003-empty-occ.md").unlink()

        # MED 3: Durable literal cross-debt links via .agents/archive/debt/INDEX.md in BOTH directions before AND after sequential archival
        debt_path = self.root / ".agents/Debt.md"
        debt_path.write_text(
            "---\ntitle: Engineering Debt\ndate: 2026-12-13\nupdated: 2026-12-16\ntype: debt-ledger\nstatus: active\ntags: [governance, debt]\n---\n\n"
            "# Engineering Debt\n\n"
            "## DEBT-0001\n- status: resolved\n- origin: owner-deferred\n- summary: First.\n- unblock_condition: Done.\n- source_evidence: [DEBT-0002](Debt.md#debt-0002)\n- resolved_by: [Context.md](Context.md)\n\n"
            "## DEBT-0002\n- status: open\n- origin: owner-deferred\n- summary: Second.\n- unblock_condition: Done.\n- source_evidence: [DEBT-0001](Debt.md#debt-0001)\n- resolved_by: none\n",
            encoding="utf-8",
        )
        self.cli("archive-debt")
        self.assertNotIn("WARN DEBT", self.cli("check").stdout)
        # Verify literal stored path + fragment in BOTH directions BEFORE DEBT-0002 moves:
        arch1_path = self.root / ".agents/archive/debt/DEBT-0001.md"
        idx_path = self.root / ".agents/archive/debt/INDEX.md"
        arch1_before = arch1_path.read_text(encoding="utf-8")
        self.assertIn("[DEBT-0002](INDEX.md#debt-0002)", arch1_before)
        self.assertIn('<a id="debt-0002"></a>[DEBT-0002](../../Debt.md#debt-0002) (active)', idx_path.read_text(encoding="utf-8"))
        self.assertIn("debt-0002", self._gs()._markdown_heading_slugs(idx_path))
        self.assertIn("debt-0002", self._gs()._markdown_heading_slugs(debt_path))
        self.assertIn("[DEBT-0001](archive/debt/DEBT-0001.md#debt-0001)", debt_path.read_text(encoding="utf-8"))
        self.assertIn("debt-0001", self._gs()._markdown_heading_slugs(arch1_path))

        # Now resolve and archive DEBT-0002, injecting OSError BETWEEN INDEX.md and Debt.md replacements (MED 3)
        from unittest.mock import patch
        gs = self._gs()
        debt_path.write_text(
            debt_path.read_text(encoding="utf-8").replace("- status: open", "- status: resolved").replace("- resolved_by: none", "- resolved_by: [Context.md](Context.md)"),
            encoding="utf-8",
        )
        real_atomic = gs.atomic_write

        def fail_on_ledger_only(target_path, *args, **kwargs):
            if Path(target_path) == debt_path:
                raise OSError("simulated failure between INDEX.md and Debt.md replacements")
            return real_atomic(target_path, *args, **kwargs)

        with patch.object(gs, "atomic_write", side_effect=fail_on_ledger_only):
            with self.assertRaises(OSError):
                gs.command_archive_debt(self.root)

        # DEBT-0002.md MUST be retained because INDEX.md already committed (no dangling INDEX.md link!), and retry completes cleanly
        arch2_path = self.root / ".agents/archive/debt/DEBT-0002.md"
        self.assertTrue(arch2_path.is_file(), "MED 3: published archive must be retained once INDEX.md committed")
        self.assertNotIn("unresolved cross-debt link", self.cli("check").stdout)
        self.cli("archive-debt")
        self.assertNotIn("WARN DEBT", self.cli("check").stdout)
        self.assertEqual(arch1_path.read_text(encoding="utf-8"), arch1_before, "immutable DEBT-0001.md must not be mutated")
        self.assertIn('<a id="debt-0002"></a>[DEBT-0002](DEBT-0002.md#debt-0002) (archived)', idx_path.read_text(encoding="utf-8"))
        self.assertIn("debt-0002", gs._markdown_heading_slugs(arch2_path))
        self.assertIn("DEBT-0001.md#debt-0001", arch2_path.read_text(encoding="utf-8"))

        # MED 3: check_debt_advisory must warn on broken or single-field corrupted INDEX.md link destinations
        orig_idx = idx_path.read_text(encoding="utf-8")
        idx_path.write_text(orig_idx + '- <a id="debt-0099"></a>[DEBT-0099](DEBT-0099.md#debt-0099) (archived)\n', encoding="utf-8")
        self.assertIn("unresolved cross-debt link 'DEBT-0099.md#debt-0099'", self.cli("check").stdout)
        idx_path.write_text(orig_idx.replace("DEBT-0002.md#debt-0002", "DEBT-0099.md#debt-0002"), encoding="utf-8")
        self.assertIn("mismatched INDEX.md target 'DEBT-0099.md#debt-0002'", self.cli("check").stdout)
        idx_path.write_text(orig_idx.replace("DEBT-0002.md#debt-0002", "DEBT-0002.md#debt-0099"), encoding="utf-8")
        self.assertIn("mismatched INDEX.md target 'DEBT-0002.md#debt-0099'", self.cli("check").stdout)
        idx_path.write_text(orig_idx, encoding="utf-8")


if __name__ == "__main__":
    unittest.main()
