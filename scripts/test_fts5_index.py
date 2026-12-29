#!/usr/bin/env python3
"""Behavioral unit tests for factory-only optional SQLite FTS5 indexer (DEBT-0012)."""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import fts5_index  # noqa: E402


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _init_git_vault(root: Path, *, ignore_index: bool = True, ignore_private: bool = True) -> None:
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    lines = [".DS_Store", ".env"]
    if ignore_private:
        lines.extend(["PERSONA-PEMILIK.md", "/.agents/ontology/private/"])
    if ignore_index:
        lines.append("/.agents/index/")
    _write(root / ".gitignore", "\n".join(lines) + "\n")


class TestFts5IndexUnit(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="test-fts5-unit-"))
        self.vault = self.tmp / "vault"
        self.vault.mkdir(parents=True, exist_ok=True)
        _write(self.vault / "CARIK-CHARTER.md", "# Charter\n\n## File-Over-App\n\nPlain text holds sole authority.\n")
        _write(self.vault / "notes/unannotated.md", "Pure unannotated note about quokka retrieval without frontmatter.\n")

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_probe_fts5_and_plain_text_fallback(self) -> None:
        ok, detail = fts5_index.probe_fts5_support("unicode61")
        self.assertTrue(ok, detail)
        self.assertEqual(fts5_index.FTS5_TOKENIZER, "unicode61")

        with mock.patch.object(fts5_index, "probe_fts5_support", return_value=(False, "fts5 missing")):
            res = fts5_index.query_index(self.vault, "quokka", auto_rebuild=True)
        self.assertEqual(res["backend"], "plain_text_fallback")
        self.assertIn("fts5", str(res["fallback_reason"]).lower())
        self.assertFalse((self.vault / ".agents/index/vault-fts5.sqlite").exists())
        self.assertTrue(any(h["path"] == "notes/unannotated.md" for h in res["hits"]), res)
        self.assertFalse(res["absence_proven"])
        self.assertFalse(res["exhaustive_complete"])

    def test_d1_eight_domain_precedence_exclusions_and_sources_gate(self) -> None:
        _write(self.vault / ".agents/skills/harness-aware/references/codex.md", "# Codex\n\nHarness card token_h1.\n")
        _write(self.vault / ".agents/skills/brave/SKILL.md", "---\nname: brave\n---\n# brave\n\nSkill token_s1.\n")
        _write(self.vault / "notes/meeting-minutes/2026-12-29-gov.md", "# Meeting\n\nGovernance token_g1.\n")
        _write(self.vault / ".agents/Memory.md", "# Memory\n\nMemory token_m1.\n")
        _write(self.vault / "SCOPE.md", "# Scope\n\nProject token_p1.\n")
        _write(self.vault / "work/research/brief.md", "# Brief\n\nResearch token_r1.\n")
        _write(self.vault / "work/drafts/chapter1.md", "# Chapter 1\n\nDomain token_d1.\n")
        _write(
            self.vault / "raw-kb/SOURCES.md",
            (
                "# Sources\n\n"
                "### SRC-1\n```yaml\n"
                "source_id: SRC-1\n"
                "local_path: raw-kb/user-provided/registered.md\n"
                "registration_status: registered\n"
                "```\n\n"
                "### SRC-2\n```yaml\n"
                "source_id: SRC-2\n"
                "local_path: raw-kb/agent-acquired/explicit-unreg.md\n"
                "registration_status: unregistered\n"
                "```\n"
            ),
        )
        _write(self.vault / "raw-kb/user-provided/registered.md", "Registered research payload token_reg.\n")
        _write(self.vault / "raw-kb/user-provided/unregistered.md", "Unregistered secret payload token_unreg.\n")
        _write(self.vault / "raw-kb/agent-acquired/explicit-unreg.md", "Explicitly unregistered token_expunreg.\n")
        _write(self.vault / "work/assets/generated-media/scene.md", "# Scene\n\nRetained provenance note token_gmed.\n")
        (self.vault / "work/assets/generated-media/clip.bin").write_bytes(b"\x00\x01\x02binary")
        (self.vault / "generated_images").mkdir(parents=True, exist_ok=True)
        (self.vault / "generated_images/out.png").write_bytes(b"\x89PNG\r\n")
        _write(self.vault / ".env", "API_KEY=secret_env_token\n")
        _write(self.vault / "work/build/carik-source/README.md", "Staged build token_wb.\n")
        _write(self.vault / ".agents/archive/old.md", "Archived token_arch.\n")
        _write(self.vault / ".agents/sessions/run.md", "Session token_sess.\n")
        _write(self.vault / "Persona-Pemilik.md", "Private persona canary_persona_999.\n")
        _write(self.vault / ".agents/ontology/private/owner.yaml", "schema_version: 1\ndomain: owner\nscope: owner\nentities: []\n")

        outside = self.tmp / "outside.md"
        _write(outside, "Outside vault secret token_escape.\n")
        (self.vault / "notes/escape.md").symlink_to(outside)

        permitted = fts5_index.enumerate_permitted_files(self.vault, access_scope="standard")
        by_path = {entry["path"]: entry for entry in permitted}

        self.assertEqual(by_path[".agents/skills/harness-aware/references/codex.md"]["domain"], "harness")
        self.assertEqual(by_path[".agents/skills/brave/SKILL.md"]["domain"], "skills")
        self.assertEqual(by_path["notes/meeting-minutes/2026-12-29-gov.md"]["domain"], "governance")
        self.assertEqual(by_path[".agents/Memory.md"]["domain"], "memory")
        self.assertEqual(by_path["SCOPE.md"]["domain"], "project")
        self.assertEqual(by_path["work/research/brief.md"]["domain"], "research")
        self.assertEqual(by_path["raw-kb/user-provided/registered.md"]["domain"], "research")
        self.assertEqual(by_path["work/drafts/chapter1.md"]["domain"], "domain")
        self.assertEqual(by_path["notes/unannotated.md"]["domain"], "domain")
        self.assertEqual(by_path["work/assets/generated-media/scene.md"]["domain"], "domain")

        for excluded in (
            "raw-kb/user-provided/unregistered.md",
            "raw-kb/agent-acquired/explicit-unreg.md",
            "work/assets/generated-media/clip.bin",
            "generated_images/out.png",
            ".env",
            "work/build/carik-source/README.md",
            ".agents/archive/old.md",
            ".agents/sessions/run.md",
            "Persona-Pemilik.md",
            ".agents/ontology/private/owner.yaml",
            "notes/escape.md",
        ):
            self.assertNotIn(excluded, by_path, f"Excluded path leaked into permitted set: {excluded}")

        build = fts5_index.build_index(self.vault, access_scope="standard")
        self.assertEqual(build["status"], "rebuilt", build)
        db = self.vault / ".agents/index/vault-fts5.sqlite"
        with contextlib.closing(sqlite3.connect(str(db))) as conn:
            row = conn.execute(
                "SELECT kind, status, date FROM documents WHERE path = ?",
                ("notes/unannotated.md",),
            ).fetchone()
            self.assertEqual(row, (None, None, None))

    def test_d2_four_base_tables_tokenizer_and_deterministic_segmentation(self) -> None:
        _write(
            self.vault / "notes/structured.md",
            (
                "Preamble before first heading.\n\n"
                "# Parent A\n\n"
                "## Details\n\n"
                "```markdown\n# Fake heading inside fence\n```\n"
                "Alpha detail text.\n\n"
                "## Details\n\n"
                "Duplicate sibling detail text.\n\n"
                "# Parent B\n\n"
                "## Details\n\n"
                "Beta detail text.\n"
            ),
        )
        big_para = ("Paragraph wordblock " * 2000) + "\n\n"
        _write(self.vault / "notes/big_unheaded.md", big_para * 3)
        _write(
            self.vault / ".agents/ontology/workspace/memory/facts.yaml",
            (
                "schema_version: 1\n"
                "domain: memory\n"
                "scope: ws\n"
                "entities:\n"
                "  - id: ws:memory:fact:f1\n"
                "    kind: fact\n"
                "    name: First Fact\n"
                "    definition: Unique ontologyterm_xyz.\n"
                "    provenance: owner_statement\n"
                '    review_status: "proposed"\n'
                "    anchors:\n"
                '      - path: "notes/unannotated.md"\n'
                "        doc_root: true\n"
            ),
        )
        _write(
            self.vault / ".agents/skills/manifest.json",
            json.dumps({"schema_version": 1, "harness_owned": {"brave": {"profiles": ["app-build"]}}}, indent=2) + "\n",
        )

        res = fts5_index.build_index(self.vault)
        self.assertEqual(res["status"], "rebuilt", res)
        db = self.vault / ".agents/index/vault-fts5.sqlite"
        with contextlib.closing(sqlite3.connect(str(db))) as conn:
            base_tables = {
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' "
                    "AND name NOT LIKE 'sqlite_%' AND name NOT LIKE 'passage_fts_%'"
                ).fetchall()
            }
            self.assertEqual(base_tables, {"meta", "documents", "passages", "passage_fts"})
            self.assertNotIn("entities", base_tables)
            self.assertNotIn("relationships", base_tables)
            tok = conn.execute("SELECT fts5_tokenizer FROM meta WHERE id = 1").fetchone()[0]
            self.assertEqual(tok, "unicode61")

            passages = conn.execute(
                "SELECT p.ordinal, p.anchor, f.heading, f.body "
                "FROM passages p JOIN documents d ON p.document_id = d.id "
                "JOIN passage_fts f ON f.rowid = p.id "
                "WHERE d.path = 'notes/structured.md' ORDER BY p.ordinal ASC"
            ).fetchall()
            self.assertEqual(json.loads(passages[0][1]), {"doc_root": True})
            headings = [p[2] for p in passages]
            self.assertNotIn("Fake heading inside fence", headings)
            detail_anchors = [json.loads(p[1]) for p in passages if p[2] == "Details"]
            self.assertEqual(len(detail_anchors), 3)
            self.assertTrue(any(a.get("needs_line_bounded_reopen") is True for a in detail_anchors))
            self.assertTrue(any("heading_path" in a for a in detail_anchors))

            big_count = conn.execute(
                "SELECT COUNT(*) FROM passages p JOIN documents d ON p.document_id = d.id "
                "WHERE d.path = 'notes/big_unheaded.md'"
            ).fetchone()[0]
            self.assertGreaterEqual(big_count, 2)

            ont_anchors = [
                json.loads(r[0])
                for r in conn.execute(
                    "SELECT p.anchor FROM passages p JOIN documents d ON p.document_id = d.id "
                    "WHERE d.path = '.agents/ontology/workspace/memory/facts.yaml'"
                ).fetchall()
            ]
            self.assertTrue(any(a.get("record_id") == "ws:memory:fact:f1" for a in ont_anchors))

            conn.execute("UPDATE meta SET fts5_tokenizer = 'porter' WHERE id = 1")
            conn.commit()

        fresh = fts5_index.verify_freshness(self.vault)
        self.assertFalse(fresh["fresh"])
        self.assertIn("tokenizer", str(fresh["reason"]).lower())

    def test_d3_gitignore_and_cloud_sync_guards(self) -> None:
        git_vault = self.tmp / "git-no-ignore"
        git_vault.mkdir()
        _init_git_vault(git_vault, ignore_index=False)
        _write(git_vault / "notes/a.md", "Cloud guard alpha.\n")
        before_gi = (git_vault / ".gitignore").read_bytes()

        build = fts5_index.build_index(git_vault)
        self.assertEqual(build["status"], "refused")
        self.assertFalse((git_vault / ".agents/index").exists())
        self.assertEqual((git_vault / ".gitignore").read_bytes(), before_gi)

        q = fts5_index.query_index(git_vault, "alpha", auto_rebuild=True)
        self.assertEqual(q["backend"], "plain_text_fallback")
        self.assertTrue(any(h["path"] == "notes/a.md" for h in q["hits"]))

        for marker in fts5_index.CLOUD_SYNC_MARKERS:
            synced = self.tmp / marker / "carik-vault"
            synced.mkdir(parents=True, exist_ok=True)
            _write(synced / "notes/s.md", "Synced marker term.\n")
            safety = fts5_index.check_storage_safety(synced)
            self.assertFalse(safety["safe"], marker)
            b = fts5_index.build_index(synced)
            self.assertEqual(b["status"], "refused", marker)
            self.assertFalse((synced / ".agents/index").exists(), marker)

        synced_ok = self.tmp / "Dropbox" / "vault-ext"
        synced_ok.mkdir(parents=True, exist_ok=True)
        _write(synced_ok / "notes/ext.md", "External authorized cacheterm.\n")
        ext_dir = self.tmp / "local-cache"
        ext_dir.mkdir(parents=True, exist_ok=True)

        # Without VAULT_ALLOW_EXTERNAL or .agents/allow-external -> refused
        self.assertFalse(fts5_index.check_storage_safety(synced_ok, external_cache_dir=ext_dir)["safe"])

        # Sensitive home dir must stay rejected even if authorized
        fake_home = self.tmp / "fakehome"
        sens_dir = fake_home / ".ssh" / "carik-idx"
        sens_dir.mkdir(parents=True, exist_ok=True)
        with mock.patch.dict(os.environ, {"HOME": str(fake_home), "VAULT_ALLOW_EXTERNAL": str(sens_dir)}):
            self.assertFalse(fts5_index.check_storage_safety(synced_ok, external_cache_dir=sens_dir)["safe"])

        # Authorized safe external dir -> allowed
        with mock.patch.dict(os.environ, {"VAULT_ALLOW_EXTERNAL": str(ext_dir)}):
            b_ext = fts5_index.build_index(synced_ok, external_cache_dir=ext_dir)
            self.assertEqual(b_ext["status"], "rebuilt", b_ext)
            q_ext = fts5_index.query_index(synced_ok, "cacheterm", external_cache_dir=ext_dir)
            self.assertEqual(q_ext["backend"], "sqlite_fts5")
            self.assertTrue(any(h["path"] == "notes/ext.md" for h in q_ext["hits"]))

    def test_d4_sha256_freshness_toctou_lock_delete_rebuild_and_vault_id(self) -> None:
        note = _write(self.vault / "notes/mut.md", "Initial banana phrase.\n")
        b = fts5_index.build_index(self.vault)
        self.assertEqual(b["status"], "rebuilt", b)

        db = self.vault / ".agents/index/vault-fts5.sqlite"
        with contextlib.closing(sqlite3.connect(str(db))) as conn:
            jm = conn.execute("PRAGMA journal_mode").fetchone()[0]
            self.assertEqual(jm.lower(), "delete")
        self.assertFalse((self.vault / ".agents/index/vault-fts5.sqlite-wal").exists())
        self.assertFalse((self.vault / ".agents/index/vault-fts5.sqlite-shm").exists())

        # Same-mtime, identical-length edit
        st = note.stat()
        note.write_text("Initial papaya phrase.\n", encoding="utf-8")
        os.utime(note, ns=(st.st_atime_ns, st.st_mtime_ns))
        fresh = fts5_index.verify_freshness(self.vault)
        self.assertFalse(fresh["fresh"])
        q = fts5_index.query_index(self.vault, "papaya", auto_rebuild=False)
        self.assertEqual(q["backend"], "plain_text_fallback")
        self.assertTrue(any(h["path"] == "notes/mut.md" for h in q["hits"]))

        # Rebuild then verify single-file standard edit uses incremental update mode
        inc_b = fts5_index.build_index(self.vault)
        self.assertEqual(inc_b["status"], "updated", inc_b)
        self.assertEqual(inc_b["mode"], "incremental", inc_b)
        orig_sha = fts5_index._sha256_file
        call_count = {"n": 0}

        def mutate_on_toctou(path: Path) -> str:
            if path.name == "mut.md":
                call_count["n"] += 1
                if call_count["n"] >= 2:
                    path.write_text("Mutated durian phrase.\n", encoding="utf-8")
            return orig_sha(path)

        with mock.patch.object(fts5_index, "_sha256_file", side_effect=mutate_on_toctou):
            q_toctou = fts5_index.query_index(self.vault, "papaya", auto_rebuild=False)
        self.assertEqual(q_toctou["backend"], "plain_text_fallback")
        self.assertIn("toctou", str(q_toctou["fallback_reason"]).lower())
        self.assertEqual(q_toctou["hits"], [])

        # Non-rename deletion triggers full atomic rebuild with zero lingering deleted bytes
        secret_del = _write(self.vault / "notes/temp_delete.md", "UniqueDeletionCanary774411.\n")
        fts5_index.build_index(self.vault)
        self.assertIn(b"UniqueDeletionCanary774411", db.read_bytes())
        secret_del.unlink()
        b_del = fts5_index.build_index(self.vault)
        self.assertEqual(b_del["status"], "rebuilt")
        self.assertNotIn(b"UniqueDeletionCanary774411", db.read_bytes())

        # Held lock -> reader falls back immediately and second writer exits cleanly
        import fcntl

        lock_path = self.vault / ".agents/index/.index.lock"
        with open(lock_path, "a+") as fh:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            try:
                q_locked = fts5_index.query_index(self.vault, "durian", auto_rebuild=False)
                self.assertEqual(q_locked["backend"], "plain_text_fallback")
                self.assertIn("lock", str(q_locked["fallback_reason"]).lower())
                b_locked = fts5_index.build_index(self.vault)
                self.assertEqual(b_locked["status"], "locked")
            finally:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)

        # Firmlink normalization in compute_vault_id
        with mock.patch.object(os.path, "realpath", side_effect=["/System/Volumes/Data/Users/demo/v", "/Users/demo/v"]):
            self.assertEqual(fts5_index.compute_vault_id(Path("/a")), fts5_index.compute_vault_id(Path("/b")))

    def test_d5_owner_private_isolation_and_lstat_purge(self) -> None:
        _init_git_vault(self.vault, ignore_index=True, ignore_private=True)
        _write(self.vault / "PERSONA-PEMILIK.md", "Persona secret CANARY_PERSONA_NEVER.\n")
        priv = _write(
            self.vault / ".agents/ontology/private/owner.yaml",
            (
                "schema_version: 1\n"
                "domain: owner\n"
                "scope: owner\n"
                "entities:\n"
                "  - id: owner:owner:preference:tone\n"
                "    kind: preference\n"
                "    name: Tone Preference\n"
                "    definition: CANARY_PRIVATE_PREF_42.\n"
                "    provenance: owner_statement\n"
                '    review_status: "approved"\n'
                "    anchors:\n"
                '      - path: "PERSONA-PEMILIK.md"\n'
                "        doc_root: true\n"
            ),
        )

        # Default standard build: no owner-private files, zero canary bytes
        fts5_index.build_index(self.vault, access_scope="standard")
        idx_dir = self.vault / ".agents/index"
        self.assertEqual(list(idx_dir.glob("owner-private-*")), [])
        std_bytes = (idx_dir / "vault-fts5.sqlite").read_bytes()
        self.assertNotIn(b"CANARY_PERSONA_NEVER", std_bytes)
        self.assertNotIn(b"CANARY_PRIVATE_PREF_42", std_bytes)

        # Enable opt-in and build owner_private
        opt = fts5_index.set_owner_private_opt_in(self.vault, True)
        self.assertTrue(opt["owner_private_index"])
        b_priv = fts5_index.build_index(self.vault, access_scope="owner_private")
        self.assertEqual(b_priv["status"], "rebuilt", b_priv)
        priv_db = idx_dir / "owner-private-fts5.sqlite"
        priv_paths = idx_dir / "owner-private-paths.json"
        self.assertTrue(priv_db.is_file())
        self.assertTrue(priv_paths.is_file())
        self.assertEqual(stat.S_IMODE(priv_db.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(priv_paths.stat().st_mode), 0o600)
        self.assertNotIn(b"CANARY_PERSONA_NEVER", priv_db.read_bytes())
        self.assertNotIn(b"CANARY_PRIVATE_PREF_42", priv_paths.read_bytes())
        self.assertEqual(json.loads(priv_paths.read_text(encoding="utf-8")), [".agents/ontology/private/owner.yaml"])

        # Delete owner.yaml while opt-in stays True -> standard query purges WITHOUT opening private DB
        priv.unlink()
        real_connect = sqlite3.connect
        opened_targets: list[str] = []

        def spy_connect(target, *args, **kwargs):
            opened_targets.append(str(target))
            return real_connect(target, *args, **kwargs)

        with mock.patch.object(sqlite3, "connect", side_effect=spy_connect):
            q_std = fts5_index.query_index(self.vault, "quokka", access_scope="standard")
        self.assertEqual(q_std["backend"], "sqlite_fts5")
        self.assertFalse(any("owner-private-fts5.sqlite" in t for t in opened_targets), opened_targets)
        self.assertEqual(list(idx_dir.glob("owner-private-*")), [])

    def test_d6_e2_pointer_routing_and_cli_subcommands(self) -> None:
        fts5_index.build_index(self.vault)
        q = fts5_index.query_index(self.vault, "quokka")
        self.assertEqual(q["backend"], "sqlite_fts5")
        self.assertFalse(q["absence_proven"])
        self.assertFalse(q["exhaustive_complete"])
        self.assertEqual(len(q["hits"]), 1)
        hit = q["hits"][0]
        self.assertEqual(hit["path"], "notes/unannotated.md")
        self.assertEqual(hit["evidence_tier"], "E2")
        self.assertIs(hit["requires_primary_reopen"], True)
        self.assertEqual(hit["authorized"], "no")
        self.assertEqual(hit["available_now"], "unknown")

        for cmd in (
            ["probe", "--vault", str(self.vault), "--json"],
            ["status", "--vault", str(self.vault), "--json"],
            ["build", "--vault", str(self.vault), "--json"],
            ["query", "--vault", str(self.vault), "--query", "quokka", "--json"],
            ["opt-in", "--vault", str(self.vault), "--disable", "--json"],
        ):
            proc = subprocess.run(
                [sys.executable, "-B", str(SCRIPTS_DIR / "fts5_index.py"), *cmd],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, f"{cmd}: {proc.stdout} {proc.stderr}")
            parsed = json.loads(proc.stdout)
            self.assertIsInstance(parsed, dict)

    def test_r2_high1_sqlite_uri_encoding_hash_and_question_path(self) -> None:
        parent = self.tmp / "uri-parent"
        parent.mkdir()
        special_vault = parent / "vault#q?test"
        special_vault.mkdir()
        _write(special_vault / "notes/uri.md", "Unique uri_special_token_901 inside hash-question path.\n")

        b = fts5_index.build_index(special_vault)
        self.assertEqual(b["status"], "rebuilt", b)
        q = fts5_index.query_index(special_vault, "uri_special_token_901", auto_rebuild=False)
        self.assertEqual(q["backend"], "sqlite_fts5", q)
        self.assertEqual([h["path"] for h in q["hits"]], ["notes/uri.md"])
        # Ensure SQLite URI parsing created zero stray sibling files outside special_vault
        self.assertEqual([p.name for p in parent.iterdir()], ["vault#q?test"])

    def test_r2_med1_in_vault_symlink_to_unregistered_raw_kb_excluded(self) -> None:
        vault = self.tmp / "med1-symlink-vault"
        vault.mkdir()
        _init_git_vault(vault, ignore_index=True, ignore_private=True)
        _write(vault / "raw-kb/SOURCES.md", "# Sources\n\nNo registered sources.\n")
        unreg = _write(vault / "raw-kb/user-provided/unreg.md", "Secret CANARY_UNREG_SYMLINK_771 payload.\n")
        _write(vault / "notes/legit.md", "Legit baseline note.\n")
        (vault / "notes/link.md").symlink_to(unreg)

        permitted_paths = {e["path"] for e in fts5_index.enumerate_permitted_files(vault, access_scope="standard")}
        self.assertNotIn("notes/link.md", permitted_paths)
        self.assertNotIn("raw-kb/user-provided/unreg.md", permitted_paths)

        b = fts5_index.build_index(vault)
        self.assertEqual(b["status"], "rebuilt", b)
        q = fts5_index.query_index(vault, "CANARY_UNREG_SYMLINK_771")
        self.assertEqual(q["hits"], [])
        db = vault / ".agents/index/vault-fts5.sqlite"
        self.assertNotIn(b"CANARY_UNREG_SYMLINK_771", db.read_bytes())

    def test_r2_low1_nested_persona_pemilik_excluded(self) -> None:
        _write(self.vault / "notes/Persona-Pemilik.md", "Nested CANARY_NESTED_PERSONA_552 secret.\n")
        permitted_paths = {e["path"] for e in fts5_index.enumerate_permitted_files(self.vault, access_scope="standard")}
        self.assertNotIn("notes/Persona-Pemilik.md", permitted_paths)
        b = fts5_index.build_index(self.vault)
        self.assertEqual(b["status"], "rebuilt", b)
        self.assertEqual(fts5_index.query_index(self.vault, "CANARY_NESTED_PERSONA_552")["hits"], [])
        self.assertNotIn(b"CANARY_NESTED_PERSONA_552", (self.vault / ".agents/index/vault-fts5.sqlite").read_bytes())

    def test_r2_low7_incidents_archive_excluded(self) -> None:
        _write(self.vault / ".agents/incidents/archive/INC-0001.md", "# Archived Incident\n\nCANARY_INCIDENT_ARCHIVE_883.\n")
        _write(self.vault / ".agents/incidents/INC-0002.md", "# Active Incident\n\nActive incident token_inc_active.\n")
        permitted_paths = {e["path"] for e in fts5_index.enumerate_permitted_files(self.vault, access_scope="standard")}
        self.assertNotIn(".agents/incidents/archive/INC-0001.md", permitted_paths)
        self.assertIn(".agents/incidents/INC-0002.md", permitted_paths)
        b = fts5_index.build_index(self.vault)
        self.assertEqual(b["status"], "rebuilt", b)
        self.assertEqual(fts5_index.query_index(self.vault, "CANARY_INCIDENT_ARCHIVE_883")["hits"], [])
        self.assertNotIn(b"CANARY_INCIDENT_ARCHIVE_883", (self.vault / ".agents/index/vault-fts5.sqlite").read_bytes())


if __name__ == "__main__":
    unittest.main()
