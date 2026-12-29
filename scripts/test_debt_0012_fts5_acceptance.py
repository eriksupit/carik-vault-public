#!/usr/bin/env python3
"""Reproducible acceptance suite TC-I1 through TC-I9 for DEBT-0012 optional SQLite FTS5 index.

All fixtures are self-contained inside temporary directories so clean git-archive
clones pass with 0 skipped tests across Python 3.14.4 and /usr/bin/python3 3.9.6.
"""

from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import fts5_index  # noqa: E402
import ontology_check  # noqa: E402


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _init_git_vault(root: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    _write(
        root / ".gitignore",
        ".DS_Store\n.env\nPERSONA-PEMILIK.md\n/.agents/ontology/private/\n/.agents/index/\n",
    )


def _load_public_updater():
    # Use the standalone public updater (or factory updater if standalone absent in a sparse tree)
    candidates = (
        ROOT / ".agents/skills/update-carik/scripts/update_carik.py",
        ROOT / "work/build/carik-source/.agents/skills/update-carik/scripts/update_carik.py",
    )
    for path in candidates:
        if path.is_file():
            spec = importlib.util.spec_from_file_location("debt_0012_update_carik", path)
            assert spec is not None and spec.loader is not None
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod
    raise RuntimeError("No update_carik.py available")


def _compute_public_release_digest(release_dir: Path, meta: dict[str, object]) -> str:
    # Compatible with public update_carik.py release digest verification
    files: list[list[str]] = []
    upstream_owned = list(meta["upstream_owned_paths"])  # type: ignore[arg-type]
    seed_files = list(meta.get("seed_files", []))  # type: ignore[arg-type]
    seen: set[str] = set()
    for rule in upstream_owned + seed_files:
        if rule == ".agents/carik-release.json":
            continue
        p = release_dir / rule.rstrip("/")
        if rule.endswith("/"):
            if not p.is_dir():
                continue
            for item in sorted(p.rglob("*")):
                if not item.is_file():
                    continue
                rel = item.relative_to(release_dir).as_posix()
                if rel in seen:
                    continue
                seen.add(rel)
                mode = "755" if rel.endswith((".sh", ".py")) else "644"
                files.append([rel, hashlib.sha256(item.read_bytes()).hexdigest(), mode])
        else:
            if not p.is_file() or rule in seen:
                continue
            seen.add(rule)
            mode = "755" if rule.endswith((".sh", ".py")) else "644"
            files.append([rule, hashlib.sha256(p.read_bytes()).hexdigest(), mode])
    policy = {
        k: meta[k]
        for k in (
            "schema_version",
            "release_version",
            "profile",
            "upstream_skills",
            "retired_skills",
            "seed_files",
            "upstream_owned_paths",
            "protected_user_paths",
        )
        if k in meta
    }
    raw = json.dumps({"policy": policy, "files": sorted(files)}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class TestDebt0012Fts5Acceptance(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="test-debt-0012-acc-"))

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_tc_i1_absent_fts5_and_non_python_plain_text_fallback(self) -> None:
        vault = self.tmp / "tc_i1"
        vault.mkdir()
        _write(vault / "notes/plain.md", "Unannotated note mentioning platypus_signal_01.\n")
        _write(
            vault / ".agents/ontology/workspace/domain/items.yaml",
            (
                "schema_version: 1\ndomain: domain\nscope: ws\nentities:\n"
                "  - id: ws:domain:concept:platypus\n"
                "    kind: concept\n"
                "    name: Platypus Signal\n"
                "    definition: Ontology record for platypus_signal_01.\n"
                "    provenance: owner_statement\n"
                '    review_status: "proposed"\n'
                "    anchors:\n"
                '      - path: "notes/plain.md"\n'
                "        doc_root: true\n"
            ),
        )

        # Positive proof: simulated missing FTS5 falls back cleanly with zero .sqlite created
        with mock.patch.object(fts5_index, "probe_fts5_support", return_value=(False, "no fts5 compiled")):
            res = fts5_index.query_index(vault, "platypus_signal_01", auto_rebuild=True)
            build_ref = fts5_index.build_index(vault)
        self.assertEqual(build_ref["status"], "refused")
        self.assertEqual(res["backend"], "plain_text_fallback")
        hit_paths = {h["path"] for h in res["hits"]}
        self.assertEqual(hit_paths, {"notes/plain.md", ".agents/ontology/workspace/domain/items.yaml"})
        self.assertEqual(list(vault.rglob("*.sqlite*")), [])

        # Non-Python plain-text parity via native grep (or rg)
        tool = shutil.which("rg") or shutil.which("grep")
        self.assertIsNotNone(tool, "Host must have rg or grep for non-Python parity check")
        assert tool is not None
        cmd = [tool, "-l", "--hidden", "platypus_signal_01", str(vault)] if Path(tool).name == "rg" else [tool, "-rl", "platypus_signal_01", str(vault)]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        cli_paths = {Path(line.strip()).relative_to(vault).as_posix() for line in proc.stdout.splitlines() if line.strip()}
        self.assertEqual(cli_paths, hit_paths)

    def test_tc_i2_same_mtime_changed_and_identical_length_edits(self) -> None:
        vault = self.tmp / "tc_i2"
        vault.mkdir()
        note = _write(vault / "notes/fresh.md", "Baseline alpha_word_111 in note.\n")
        self.assertEqual(fts5_index.build_index(vault)["status"], "rebuilt")
        self.assertTrue(fts5_index.verify_freshness(vault)["fresh"])

        # Case (a): changed byte length with restored exact (atime_ns, mtime_ns)
        st = note.stat()
        note.write_text("Extended beta_word_222222222222 in note.\n", encoding="utf-8")
        os.utime(note, ns=(st.st_atime_ns, st.st_mtime_ns))
        fresh_a = fts5_index.verify_freshness(vault)
        self.assertFalse(fresh_a["fresh"])
        self.assertIn("sha256", str(fresh_a["reason"]).lower())
        q_a_stale = fts5_index.query_index(vault, "alpha_word_111", auto_rebuild=False)
        self.assertEqual(q_a_stale["backend"], "plain_text_fallback")
        self.assertEqual(q_a_stale["hits"], [])
        q_a_live = fts5_index.query_index(vault, "beta_word_222222222222", auto_rebuild=True)
        self.assertEqual(q_a_live["backend"], "sqlite_fts5")
        self.assertEqual([h["path"] for h in q_a_live["hits"]], ["notes/fresh.md"])

        # Case (b): identical byte length with restored exact (atime_ns, mtime_ns)
        st2 = note.stat()
        old_text = note.read_text(encoding="utf-8")
        new_text = "Extended gama_word_333333333333 in note.\n"
        self.assertEqual(len(old_text.encode("utf-8")), len(new_text.encode("utf-8")))
        note.write_text(new_text, encoding="utf-8")
        os.utime(note, ns=(st2.st_atime_ns, st2.st_mtime_ns))
        self.assertEqual(note.stat().st_mtime_ns, st2.st_mtime_ns)
        self.assertEqual(note.stat().st_size, st2.st_size)

        fresh_b = fts5_index.verify_freshness(vault)
        self.assertFalse(fresh_b["fresh"])
        self.assertIn("sha256", str(fresh_b["reason"]).lower())
        q_b_old = fts5_index.query_index(vault, "beta_word_222222222222", auto_rebuild=False)
        self.assertEqual(q_b_old["backend"], "plain_text_fallback")
        self.assertEqual(q_b_old["hits"], [])
        q_b_new = fts5_index.query_index(vault, "gama_word_333333333333", auto_rebuild=True)
        self.assertEqual(q_b_new["backend"], "sqlite_fts5")
        self.assertEqual([h["path"] for h in q_b_new["hits"]], ["notes/fresh.md"])

    def test_tc_i3_renames_and_moves_zero_ghost_hits(self) -> None:
        vault = self.tmp / "tc_i3"
        vault.mkdir()
        old_p = _write(vault / "notes/old-topic.md", "# Topic\n\nDistinctive rename_token_77.\n")
        self.assertEqual(fts5_index.build_index(vault)["status"], "rebuilt")

        new_p = vault / "notes/new-topic.md"
        old_p.rename(new_p)
        fresh = fts5_index.verify_freshness(vault)
        self.assertFalse(fresh["fresh"])
        self.assertIn("corpus_fingerprint", str(fresh["reason"]))

        upd = fts5_index.build_index(vault)
        self.assertIn(upd["status"], ("updated", "rebuilt"))
        q = fts5_index.query_index(vault, "rename_token_77")
        self.assertEqual(q["backend"], "sqlite_fts5")
        self.assertEqual([h["path"] for h in q["hits"]], ["notes/new-topic.md"])
        self.assertFalse(any(h["path"] == "notes/old-topic.md" for h in q["hits"]))

    def test_tc_i4_deletions_purge_rows_and_raw_bytes_one_way_only(self) -> None:
        vault = self.tmp / "tc_i4"
        vault.mkdir()
        _write(vault / "notes/keep.md", "Keep this baseline note.\n")
        victim = _write(vault / "notes/ephemeral.md", "Ephemeral secret_deleted_phrase_9988.\n")
        self.assertEqual(fts5_index.build_index(vault)["status"], "rebuilt")

        db = vault / ".agents/index/vault-fts5.sqlite"
        self.assertIn(b"secret_deleted_phrase_9988", db.read_bytes())

        victim.unlink()
        self.assertFalse(fts5_index.verify_freshness(vault)["fresh"])
        res = fts5_index.build_index(vault)
        self.assertEqual(res["status"], "rebuilt")
        self.assertEqual(res["mode"], "full_rebuild")

        q = fts5_index.query_index(vault, "secret_deleted_phrase_9988")
        self.assertEqual(q["backend"], "sqlite_fts5")
        self.assertEqual(q["hits"], [])
        self.assertNotIn(b"secret_deleted_phrase_9988", db.read_bytes())
        self.assertFalse(victim.exists(), "One-way flow violated: deleted Markdown must never be recreated")

    def test_tc_i5_interrupted_rebuilds_and_corrupt_index_recovery(self) -> None:
        vault = self.tmp / "tc_i5"
        vault.mkdir()
        src_note = _write(vault / "notes/durable.md", "# Durable\n\nRecovery canary_durability_55.\n")
        src_bytes = src_note.read_bytes()
        self.assertEqual(fts5_index.build_index(vault)["status"], "rebuilt")
        clean_hits = fts5_index.query_index(vault, "canary_durability_55")["hits"]

        db = vault / ".agents/index/vault-fts5.sqlite"

        # (a) Truncated/corrupt vault-fts5.sqlite
        db.write_bytes(b"corrupted-not-sqlite")
        q_corrupt = fts5_index.query_index(vault, "canary_durability_55", auto_rebuild=False)
        self.assertEqual(q_corrupt["backend"], "plain_text_fallback")
        self.assertEqual([h["path"] for h in q_corrupt["hits"]], ["notes/durable.md"])

        # (b) Rebuild, then force passages.id vs passage_fts.rowid mismatch
        self.assertEqual(fts5_index.build_index(vault)["status"], "rebuilt")
        with contextlib.closing(sqlite3.connect(str(db))) as conn:
            conn.execute("DELETE FROM passage_fts")
            conn.commit()
        fresh_mis = fts5_index.verify_freshness(vault)
        self.assertFalse(fresh_mis["fresh"])
        self.assertIn("rowid", str(fresh_mis["reason"]))

        # (c) Orphaned temp DB from simulated crash
        orphan = vault / ".agents/index/vault-fts5.sqlite.tmp.99999"
        orphan.write_bytes(b"half-written-tmp")
        rec = fts5_index.build_index(vault)
        self.assertEqual(rec["status"], "rebuilt")
        self.assertFalse(orphan.exists(), "Orphan .tmp.* must be swept under lock")

        recovered_hits = fts5_index.query_index(vault, "canary_durability_55")["hits"]
        self.assertEqual(
            [(h["path"], h["anchor"], h["domain"]) for h in recovered_hits],
            [(h["path"], h["anchor"], h["domain"]) for h in clean_hits],
        )
        self.assertEqual(src_note.read_bytes(), src_bytes)

    def test_tc_i6_workspace_id_collisions_across_vaults_and_intra_vault_duplicates(self) -> None:
        vault_a = self.tmp / "vault_a"
        vault_b = self.tmp / "vault_b"
        vault_a.mkdir()
        vault_b.mkdir()

        _write(vault_a / "notes/decision.md", "Vault A unique_choice_alpha.\n")
        _write(vault_b / "notes/decision.md", "Vault B unique_choice_beta.\n")
        ws_yaml = (
            "schema_version: 1\ndomain: skills\nscope: ws\nentities:\n"
            "  - id: ws:skills:skill:custom-review\n"
            "    kind: skill\n"
            "    name: Custom Review\n"
            "    definition: {defn}\n"
            "    provenance: owner_statement\n"
            '    review_status: "proposed"\n'
            "    anchors:\n"
            '      - path: "notes/decision.md"\n'
            "        doc_root: true\n"
        )
        _write(vault_a / ".agents/ontology/workspace/skills/custom.yaml", ws_yaml.format(defn="Vault A review"))
        _write(vault_b / ".agents/ontology/workspace/skills/custom.yaml", ws_yaml.format(defn="Vault B review"))

        fts5_index.build_index(vault_a)
        fts5_index.build_index(vault_b)

        # Copy Vault A's DB into Vault B -> must fail vault_id verification
        shutil.copyfile(
            vault_a / ".agents/index/vault-fts5.sqlite",
            vault_b / ".agents/index/vault-fts5.sqlite",
        )
        fresh_b = fts5_index.verify_freshness(vault_b)
        self.assertFalse(fresh_b["fresh"])
        self.assertEqual(fresh_b["reason"], "vault_id_mismatch")

        q_b_alpha = fts5_index.query_index(vault_b, "unique_choice_alpha", auto_rebuild=False)
        self.assertEqual(q_b_alpha["backend"], "plain_text_fallback")
        self.assertEqual(q_b_alpha["hits"], [])
        q_b_beta = fts5_index.query_index(vault_b, "unique_choice_beta", auto_rebuild=True)
        self.assertEqual(q_b_beta["backend"], "sqlite_fts5")
        self.assertEqual([h["path"] for h in q_b_beta["hits"]], ["notes/decision.md"])

        # Intra-vault duplicate ws: IDs across two files stay separately indexed, while ontology_check flags DUPLICATE_ID
        _write(vault_b / ".agents/ontology/workspace/skills/custom_dup.yaml", ws_yaml.format(defn="Vault B duplicate_review_dup"))
        fts5_index.build_index(vault_b)
        q_dup = fts5_index.query_index(vault_b, "ws:skills:skill:custom-review")
        self.assertEqual(q_dup["backend"], "sqlite_fts5")
        dup_paths = {h["path"] for h in q_dup["hits"]}
        self.assertEqual(
            dup_paths,
            {
                ".agents/ontology/workspace/skills/custom.yaml",
                ".agents/ontology/workspace/skills/custom_dup.yaml",
            },
        )
        findings = ontology_check.check_ontology(vault_b, mode="child")
        self.assertTrue(any(f.code == "DUPLICATE_ID" for f in findings), findings)

    def test_tc_i7_owner_isolation_opt_in_revocation_and_lstat_spy_purge(self) -> None:
        vault = self.tmp / "tc_i7"
        vault.mkdir()
        _init_git_vault(vault)
        _write(vault / "notes/public_note.md", "Standard retrieval sharedword_idf benchmark note.\n")
        _write(vault / "notes/other_note.md", "Another standard note discussing sharedword_idf design.\n")
        _write(
            vault / "raw-kb/SOURCES.md",
            (
                "# Sources\n\n### SRC-NARROW\n```yaml\n"
                "source_id: SRC-NARROW\n"
                "local_path: raw-kb/user-provided/narrowable.md\n"
                "registration_status: registered\n"
                "```\n"
            ),
        )
        _write(vault / "raw-kb/user-provided/narrowable.md", "Narrowable standard CANARY_NARROW_STD_88.\n")
        _write(vault / "PERSONA-PEMILIK.md", "# Persona\n\nCANARY_PERSONA_SECRET_101 sharedword_idf.\n")
        priv_yaml = _write(
            vault / ".agents/ontology/private/owner.yaml",
            (
                "schema_version: 1\ndomain: owner\nscope: owner\nentities:\n"
                "  - id: owner:owner:preference:concise\n"
                "    kind: preference\n"
                "    name: Concise Output\n"
                "    definition: CANARY_PRIVATE_OWNER_202 sharedword_idf.\n"
                "    provenance: owner_statement\n"
                '    review_status: "approved"\n'
                "    anchors:\n"
                '      - path: "PERSONA-PEMILIK.md"\n'
                "        doc_root: true\n"
            ),
        )
        idx_dir = vault / ".agents/index"

        # Sub-check (1): Default off
        self.assertEqual(fts5_index.build_index(vault, access_scope="standard")["status"], "rebuilt")
        self.assertEqual(list(idx_dir.glob("owner-private-*")), [])
        std_db = idx_dir / "vault-fts5.sqlite"
        self.assertNotIn(b"CANARY_PERSONA_SECRET_101", std_db.read_bytes())
        self.assertNotIn(b"CANARY_PRIVATE_OWNER_202", std_db.read_bytes())
        for canary in ("CANARY_PERSONA_SECRET_101", "CANARY_PRIVATE_OWNER_202"):
            self.assertEqual(fts5_index.query_index(vault, canary, access_scope="standard")["hits"], [])
            self.assertEqual(fts5_index.query_index(vault, canary, access_scope="owner_private")["hits"], [])

        baseline_std = fts5_index.query_index(vault, "sharedword_idf", access_scope="standard")
        baseline_scores = [(h["path"], h["bm25"]) for h in baseline_std["hits"]]

        # Sub-check (2): Opt-in enabled with verified non-negated .gitignore
        opt_on = fts5_index.set_owner_private_opt_in(vault, True)
        self.assertTrue(opt_on["owner_private_index"], opt_on)
        self.assertEqual(fts5_index.build_index(vault, access_scope="owner_private")["status"], "rebuilt")

        priv_db = idx_dir / "owner-private-fts5.sqlite"
        priv_paths = idx_dir / "owner-private-paths.json"
        self.assertTrue(priv_db.is_file())
        self.assertTrue(priv_paths.is_file())
        # PERSONA-PEMILIK.md permanently excluded from ALL indexes
        self.assertNotIn(b"CANARY_PERSONA_SECRET_101", std_db.read_bytes())
        self.assertNotIn(b"CANARY_PERSONA_SECRET_101", priv_db.read_bytes())
        self.assertEqual(fts5_index.query_index(vault, "CANARY_PERSONA_SECRET_101", access_scope="owner_private")["hits"], [])
        # owner-private-paths.json contains paths only, zero canary content
        self.assertNotIn(b"CANARY_PRIVATE_OWNER_202", priv_paths.read_bytes())
        self.assertEqual(json.loads(priv_paths.read_text(encoding="utf-8")), [".agents/ontology/private/owner.yaml"])
        # Private canary visible ONLY in owner_private, never in standard, never shifts standard bm25, authorized == "no"
        q_priv = fts5_index.query_index(vault, "CANARY_PRIVATE_OWNER_202", access_scope="owner_private")
        self.assertEqual(q_priv["backend"], "sqlite_fts5")
        self.assertEqual(len(q_priv["hits"]), 1)
        self.assertEqual(q_priv["hits"][0]["authorized"], "no")
        self.assertEqual(fts5_index.query_index(vault, "CANARY_PRIVATE_OWNER_202", access_scope="standard")["hits"], [])
        after_std = fts5_index.query_index(vault, "sharedword_idf", access_scope="standard")
        self.assertEqual([(h["path"], h["bm25"]) for h in after_std["hits"]], baseline_scores)

        # Sub-check (3): Opt-in revoked AND standard scope narrowed
        opt_off = fts5_index.set_owner_private_opt_in(vault, False)
        self.assertFalse(opt_off["owner_private_index"])
        self.assertEqual(list(idx_dir.glob("owner-private-*")), [])
        # Narrow standard scope by marking SRC-NARROW unregistered
        _write(
            vault / "raw-kb/SOURCES.md",
            (
                "# Sources\n\n### SRC-NARROW\n```yaml\n"
                "source_id: SRC-NARROW\n"
                "local_path: raw-kb/user-provided/narrowable.md\n"
                "registration_status: unregistered\n"
                "```\n"
            ),
        )
        b_narrow = fts5_index.build_index(vault, access_scope="standard")
        self.assertEqual(b_narrow["status"], "rebuilt")
        self.assertEqual(b_narrow["mode"], "full_rebuild")
        for fpath in idx_dir.iterdir():
            if fpath.is_file():
                raw = fpath.read_bytes()
                self.assertNotIn(b"CANARY_PRIVATE_OWNER_202", raw, fpath.name)
                self.assertNotIn(b"CANARY_NARROW_STD_88", raw, fpath.name)
        self.assertEqual(fts5_index.query_index(vault, "CANARY_NARROW_STD_88", access_scope="standard")["hits"], [])
        self.assertEqual(fts5_index.query_index(vault, "CANARY_PRIVATE_OWNER_202", access_scope="owner_private")["hits"], [])

        # Sub-check (4): Re-enable opt-in, build private DB, delete owner.yaml while opt-in stays True,
        # then run ONE standard query with sqlite3.connect spy proving private DB is NEVER opened yet purged.
        self.assertTrue(fts5_index.set_owner_private_opt_in(vault, True)["owner_private_index"])
        self.assertEqual(fts5_index.build_index(vault, access_scope="owner_private")["status"], "rebuilt")
        self.assertTrue(priv_db.is_file())
        priv_yaml.unlink()

        real_connect = sqlite3.connect
        opened_targets: list[str] = []

        def spy_connect(target, *args, **kwargs):
            opened_targets.append(str(target))
            return real_connect(target, *args, **kwargs)

        with mock.patch.object(sqlite3, "connect", side_effect=spy_connect):
            q_std_purge = fts5_index.query_index(vault, "sharedword_idf", access_scope="standard")
        self.assertEqual(q_std_purge["backend"], "sqlite_fts5")
        self.assertFalse(
            any("owner-private-fts5.sqlite" in t for t in opened_targets),
            f"Standard query must NEVER open owner-private-fts5.sqlite; opened={opened_targets}",
        )
        self.assertEqual(list(idx_dir.glob("owner-private-*")), [])
        for fpath in idx_dir.iterdir():
            if fpath.is_file():
                self.assertNotIn(b"CANARY_PRIVATE_OWNER_202", fpath.read_bytes())

    def test_tc_i8_update_carik_preserves_index_and_custom_workspace_records(self) -> None:
        updater = _load_public_updater()
        child = self.tmp / "tc_i8_child"
        release = self.tmp / "tc_i8_release"
        child.mkdir()
        release.mkdir()

        # Build minimal v0.9.13 child with upstream skill, retired target, custom note, custom skill, and ws link
        _write(child / ".agents/skills/alpha/SKILL.md", "---\nname: alpha\n---\n# alpha\n\nUpstream v1 wording.\n")
        _write(child / ".agents/skills/legacy-skill/SKILL.md", "---\nname: legacy-skill\n---\n# legacy-skill\n\nActive in v1.\n")
        _write(child / ".agents/skills/custom-local/SKILL.md", "---\nname: custom-local\n---\n# custom-local\n\nCustom local_skill_token.\n")
        _write(child / "notes/custom-note.md", "# Custom Note\n\nOwner custom_note_token.\n")
        sys_skills_v1 = (
            "schema_version: 1\ndomain: skills\nscope: sys\nentities:\n"
            "  - id: sys:skills:skill:alpha\n"
            "    kind: skill\n"
            "    name: alpha\n"
            "    provenance: owner_statement\n"
            '    review_status: "proposed"\n'
            "    anchors:\n"
            '      - path: ".agents/skills/alpha/SKILL.md"\n'
            '        heading: "alpha"\n'
            "  - id: sys:skills:skill:legacy-skill\n"
            "    kind: skill\n"
            "    name: legacy-skill\n"
            "    provenance: owner_statement\n"
            '    review_status: "proposed"\n'
            "    anchors:\n"
            '      - path: ".agents/skills/legacy-skill/SKILL.md"\n'
            '        heading: "legacy-skill"\n'
        )
        _write(child / ".agents/ontology/system/skills/catalog.yaml", sys_skills_v1)
        ws_link_text = (
            "schema_version: 1\ndomain: skills\nscope: ws\nlinks:\n"
            "  - id: ws:skills:link:custom-uses-legacy\n"
            "    relation: references\n"
            "    from: sys:skills:skill:alpha\n"
            "    to: sys:skills:skill:legacy-skill\n"
            "    provenance: owner_statement\n"
            '    review_status: "proposed"\n'
            "    evidence:\n"
            '      - path: "notes/custom-note.md"\n'
            '        heading: "Custom Note"\n'
        )
        ws_link_path = _write(child / ".agents/ontology/workspace/skills/custom_links.yaml", ws_link_text)

        base_owned = [".agents/skills/alpha/", ".agents/skills/legacy-skill/", ".agents/ontology/system/", ".agents/carik-release.json"]
        child_meta: dict[str, object] = {
            "schema_version": 1,
            "release_version": "0.9.13",
            "profile": "public",
            "upstream_skills": ["alpha", "legacy-skill"],
            "retired_skills": [],
            "seed_files": [],
            "upstream_owned_paths": base_owned,
            "protected_user_paths": list(updater.DEFAULT_PROTECTED_USER_PATHS),
        }
        child_meta["release_digest"] = _compute_public_release_digest(child, child_meta)
        _write(child / ".agents/carik-release.json", json.dumps(child_meta, indent=2) + "\n")

        # Build initial index before update
        self.assertEqual(fts5_index.build_index(child)["status"], "rebuilt")
        idx_db = child / ".agents/index/vault-fts5.sqlite"
        self.assertTrue(idx_db.is_file())
        pre_update_idx_bytes = idx_db.read_bytes()

        # Build v1.0.0 release modifying alpha and retiring legacy-skill
        _write(release / ".agents/skills/alpha/SKILL.md", "---\nname: alpha\n---\n# alpha\n\nUpstream v2 updated_upstream_token.\n")
        sys_skills_v2 = (
            "schema_version: 1\ndomain: skills\nscope: sys\nentities:\n"
            "  - id: sys:skills:skill:alpha\n"
            "    kind: skill\n"
            "    name: alpha\n"
            "    provenance: owner_statement\n"
            '    review_status: "proposed"\n'
            "    anchors:\n"
            '      - path: ".agents/skills/alpha/SKILL.md"\n'
            '        heading: "alpha"\n'
            "  - id: sys:skills:skill:legacy-skill\n"
            "    kind: skill\n"
            "    name: legacy-skill\n"
            "    provenance: owner_statement\n"
            '    review_status: "retired"\n'
            '    replaced_by: "sys:skills:skill:alpha"\n'
            "    anchors:\n"
            '      - path: ".agents/skills/alpha/SKILL.md"\n'
            '        heading: "alpha"\n'
        )
        _write(release / ".agents/ontology/system/skills/catalog.yaml", sys_skills_v2)
        rel_meta: dict[str, object] = {
            "schema_version": 1,
            "release_version": "1.0.0",
            "profile": "public",
            "upstream_skills": ["alpha"],
            "retired_skills": ["legacy-skill"],
            "seed_files": [],
            "upstream_owned_paths": [".agents/skills/alpha/", ".agents/ontology/system/", ".agents/carik-release.json"],
            "protected_user_paths": list(updater.DEFAULT_PROTECTED_USER_PATHS),
        }
        rel_meta["release_digest"] = _compute_public_release_digest(release, rel_meta)
        _write(release / ".agents/carik-release.json", json.dumps(rel_meta, indent=2) + "\n")

        preview = updater.run_update(child, release, False, None, False)
        self.assertEqual(preview["status"], "dry-run", preview)
        applied = updater.run_update(child, release, False, None, True, plan_digest=preview["plan_digest"])
        self.assertEqual(applied["status"], "applied", applied)

        # .agents/index/ and custom workspace files remain untouched by update-carik
        self.assertEqual(idx_db.read_bytes(), pre_update_idx_bytes)
        self.assertEqual(ws_link_path.read_text(encoding="utf-8"), ws_link_text)
        self.assertIn("local_skill_token", (child / ".agents/skills/custom-local/SKILL.md").read_text(encoding="utf-8"))
        self.assertIn("custom_note_token", (child / "notes/custom-note.md").read_text(encoding="utf-8"))

        # Next retrieval detects upstream hash change and reindexes cleanly alongside custom passages
        self.assertFalse(fts5_index.verify_freshness(child)["fresh"])
        q_up = fts5_index.query_index(child, "updated_upstream_token", auto_rebuild=True)
        self.assertEqual(q_up["backend"], "sqlite_fts5")
        self.assertEqual([h["path"] for h in q_up["hits"]], [".agents/skills/alpha/SKILL.md"])
        q_cust = fts5_index.query_index(child, "custom_note_token")
        self.assertEqual([h["path"] for h in q_cust["hits"]], ["notes/custom-note.md"])

        # ontology_check still flags RETIRED_REFERENCE without mutating workspace files
        findings = ontology_check.check_ontology(child, mode="child")
        self.assertTrue(any(f.code == "RETIRED_REFERENCE" for f in findings), findings)
        self.assertEqual(ws_link_path.read_text(encoding="utf-8"), ws_link_text)

    def test_tc_i9_unannotated_text_non_authority_and_empty_exhaustive_safety(self) -> None:
        vault = self.tmp / "tc_i9"
        vault.mkdir()
        _write(vault / "notes/plain-unannotated.md", "Plain note discussing confidence skill usage in daily drafts.\n")
        _write(vault / "CARIK-CHARTER.md", "# Charter\n\n## File-Over-App\n\nConfidence rule charter text.\n")
        _write(
            vault / ".agents/ontology/system/governance/rules.yaml",
            (
                "schema_version: 1\ndomain: governance\nscope: sys\nentities:\n"
                "  - id: sys:governance:rule:proposed-confidence\n"
                "    kind: rule\n"
                "    name: Proposed Confidence Hint\n"
                "    definition: Proposed confidence skill guidance.\n"
                "    provenance: agent_inference\n"
                '    review_status: "proposed"\n'
                "    anchors:\n"
                '      - path: "CARIK-CHARTER.md"\n'
                '        heading: "File-Over-App"\n'
                "    approval_evidence: []\n"
            ),
        )
        self.assertEqual(fts5_index.build_index(vault)["status"], "rebuilt")

        q = fts5_index.query_index(vault, "confidence")
        self.assertEqual(q["backend"], "sqlite_fts5")
        self.assertFalse(q["absence_proven"])
        self.assertFalse(q["exhaustive_complete"])
        paths = {h["path"] for h in q["hits"]}
        self.assertIn("notes/plain-unannotated.md", paths)
        for hit in q["hits"]:
            self.assertEqual(hit["evidence_tier"], "E2")
            self.assertIs(hit["requires_primary_reopen"], True)
            self.assertEqual(hit["authorized"], "no")
            self.assertEqual(hit["available_now"], "unknown")
            self.assertNotIn("review_status", hit)

        q_empty = fts5_index.query_index(vault, "nonexistent_zebra_term_000")
        self.assertEqual(q_empty["backend"], "sqlite_fts5")
        self.assertEqual(q_empty["hits"], [])
        self.assertFalse(q_empty["absence_proven"])
        self.assertFalse(q_empty["exhaustive_complete"])


if __name__ == "__main__":
    unittest.main()
