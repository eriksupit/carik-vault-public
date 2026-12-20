#!/usr/bin/env python3
"""prose_language_lint — optional Class B frozen-phrase advisory linter for id-prose.

Supports both flat (`writing-style/`) and nested (`vault/writing-style/`) vault
layouts. Project `universal-calques.txt` takes precedence over the skill's
bundled `references/universal-calques.txt` (bundled copy acts only as a labeled
supplement). An optional `frasa-terlarang.txt` overlay (or `--rules=<path>`) may
add phrases and revoke phrases with `!allow <phrase>`. A per-line
`<!-- lint-ok: reason -->` marker exempts its own line and nothing else.

Class B under the Carik Charter: this script ALWAYS exits 0 on lint warnings,
clean runs, missing optional rule files, or dual-layout ambiguity advisories.
It exits nonzero (2) ONLY on real I/O, missing/unreadable target or explicit
rules/vault-root paths, or CLI invocation errors.

Usage:
  python3 -B prose_language_lint.py <file_to_lint> [--rules=<file>] [--vault-root=<dir>] [--style-dir=<dir>]
  python3 -B prose_language_lint.py --self-test
"""
from __future__ import annotations

import re
import sys
import tempfile
from pathlib import Path

LINT_SKIP = re.compile(r"<!--\s*lint-ok:\s*\S[^>]*-->")


def _parse_phrase_lines(path: Path) -> list[str]:
    phrases: list[str] = []
    with open(path, "r", encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if line and not line.startswith("#"):
                phrases.append(line)
    return phrases


def resolve_style_dir(
    skill_root: Path,
    target_file: Path | None = None,
    explicit_vault_root: Path | None = None,
) -> tuple[Path | None, str | None]:
    """Resolve active style directory (flat `writing-style/` or nested `vault/writing-style/`).

    Probes the vault root (nearest ancestor holding `.agents/`, or the parent of a
    `vault/` directory when both `<parent>/writing-style/` and `<parent>/vault/writing-style/`
    exist) before selecting either layout, so targets nested inside `vault/` still detect
    dual-layout ambiguity.

    Returns (style_dir, ambiguity_message).
    """
    candidates: list[Path] = []
    if explicit_vault_root is not None:
        candidates.append(explicit_vault_root.resolve())
    else:
        if target_file is not None:
            cur = target_file.resolve().parent
            ancestors = [cur, *cur.parents]
            # 1. Prefer the canonical vault root (nearest ancestor with `.agents/`).
            for anc in ancestors:
                if (anc / ".agents").is_dir():
                    candidates.append(anc)
                    break
            # 2. Check any ancestor that holds BOTH flat and nested style layouts (e.g., `both/vault/doc.md`).
            for anc in ancestors:
                if (anc / "writing-style").is_dir() and (anc / "vault" / "writing-style").is_dir():
                    candidates.append(anc)
                    break
            # 3. Otherwise fall back to the nearest ancestor with either style layout.
            for anc in ancestors:
                if (anc / "writing-style").is_dir() or (anc / "vault" / "writing-style").is_dir():
                    candidates.append(anc)
                    break
        # Standard installed fallback: <vault>/.agents/skills/id-prose
        if len(skill_root.parents) >= 3:
            candidates.append(skill_root.parents[2])

    seen: set[Path] = set()
    for root in candidates:
        if root in seen:
            continue
        seen.add(root)
        flat = root / "writing-style"
        nested = root / "vault" / "writing-style"
        has_flat = flat.is_dir()
        has_nested = nested.is_dir()
        if has_flat and has_nested:
            return None, (
                f"ADVISORY: ambiguous style layout under {root} — both "
                f"{flat} and {nested} exist; refusing to mix style directories. "
                "Specify --style-dir=<dir> explicitly."
            )
        if has_flat:
            return flat, None
        if has_nested:
            return nested, None
    return None, None


def load_rules(
    skill_root: Path,
    target_file: Path | None = None,
    custom_rules_path: str | None = None,
    explicit_vault_root: str | None = None,
    explicit_style_dir: str | None = None,
) -> tuple[list[tuple[str, str, re.Pattern[str]]], str | None]:
    """Load phrase rules with project `universal-calques.txt` precedence over bundled supplement."""
    vault_root_path: Path | None = None
    if explicit_vault_root is not None:
        vault_root_path = Path(explicit_vault_root)
        if not vault_root_path.exists() or not vault_root_path.is_dir():
            raise FileNotFoundError(f"Vault root directory not found: {vault_root_path}")

    style_dir: Path | None = None
    ambiguity_msg: str | None = None
    if explicit_style_dir is not None:
        style_dir = Path(explicit_style_dir)
        if not style_dir.exists() or not style_dir.is_dir():
            raise FileNotFoundError(f"Style directory not found: {style_dir}")
    else:
        # Resolve style_dir independently of --rules so project universal-calques.txt
        # still takes precedence over bundled references/universal-calques.txt.
        style_dir, ambiguity_msg = resolve_style_dir(skill_root, target_file, vault_root_path)
        if ambiguity_msg is not None:
            return [], ambiguity_msg

    banned_patterns: list[tuple[str, str, re.Pattern[str]]] = []
    seen_casefold: set[str] = set()

    # 1. Project universal-calques.txt takes precedence when present.
    if style_dir is not None:
        project_calques = style_dir / "universal-calques.txt"
        if project_calques.is_file():
            for phrase in _parse_phrase_lines(project_calques):
                key = phrase.casefold()
                if key not in seen_casefold:
                    seen_casefold.add(key)
                    banned_patterns.append(
                        ("PROJECT-CALQUE", key, re.compile(rf"\b{re.escape(phrase)}\b", re.IGNORECASE))
                    )

    # 2. Bundled skill references/universal-calques.txt serves strictly as a labeled supplement.
    bundled_calques = skill_root / "references" / "universal-calques.txt"
    if bundled_calques.is_file():
        for phrase in _parse_phrase_lines(bundled_calques):
            key = phrase.casefold()
            if key not in seen_casefold:
                seen_casefold.add(key)
                banned_patterns.append(
                    ("BUNDLED-SUPPLEMENT", key, re.compile(rf"\b{re.escape(phrase)}\b", re.IGNORECASE))
                )

    # 3. Optional project overlay (frasa-terlarang.txt or explicit --rules).
    overlay_file: Path | None = None
    if custom_rules_path is not None:
        overlay_file = Path(custom_rules_path)
        if not overlay_file.is_file():
            raise FileNotFoundError(f"Custom rules file not found: {overlay_file}")
    elif style_dir is not None:
        candidate_overlay = style_dir / "frasa-terlarang.txt"
        if candidate_overlay.is_file():
            overlay_file = candidate_overlay

    if overlay_file is not None:
        for line in _parse_phrase_lines(overlay_file):
            if line.startswith("!allow "):
                allowed_key = line[7:].strip().casefold()
                banned_patterns = [p for p in banned_patterns if p[1] != allowed_key]
                seen_casefold.discard(allowed_key)
            else:
                key = line.casefold()
                if key not in seen_casefold:
                    seen_casefold.add(key)
                    banned_patterns.append(
                        ("PROJECT-DENY", key, re.compile(rf"\b{re.escape(line)}\b", re.IGNORECASE))
                    )

    return banned_patterns, None


def lint_file(target_path: Path, patterns: list[tuple[str, str, re.Pattern[str]]]) -> int:
    violations: list[tuple[int, str, str, str]] = []
    in_code_fence = False

    with open(target_path, "r", encoding="utf-8") as f:
        for idx, line in enumerate(f, start=1):
            stripped = line.strip()
            if stripped.startswith("```"):
                in_code_fence = not in_code_fence
                continue
            if in_code_fence:
                continue
            if LINT_SKIP.search(line):
                continue
            for tier, _key, pattern in patterns:
                match = pattern.search(line)
                if match:
                    violations.append((idx, tier, match.group(0), stripped))

    if violations:
        print(f"ADVISORY: {target_path} has {len(violations)} frozen-phrase finding(s):")
        for line_num, tier, matched, raw_line in violations:
            print(f'  [{tier}] Line {line_num}: "{matched}" in -> {raw_line}')
        print(
            "  Each finding is a question, not a command. Override with "
            "<!-- lint-ok: reason --> on the line, or revise the phrase."
        )
    else:
        print(f"CLEAN: {target_path} ({len(patterns)} frozen-phrase rules loaded).")
    return 0


def _selftest() -> None:
    skill_root = Path(__file__).resolve().parent.parent
    with tempfile.TemporaryDirectory(prefix="idprose-lint-self-") as td:
        root = Path(td)
        # Nested vault/writing-style lookup
        nv = root / "nested"
        (nv / "vault" / "writing-style").mkdir(parents=True)
        (nv / "vault" / "writing-style" / "universal-calques.txt").write_text(
            "membuat keputusan\nfrasa proyek khusus\n", encoding="utf-8"
        )
        (nv / "vault" / "writing-style" / "frasa-terlarang.txt").write_text(
            "!allow buku besar\nfrasa larangan proyek\n", encoding="utf-8"
        )
        doc = nv / "vault" / "doc.md"
        doc.write_text("Tim memakai frasa proyek khusus dan frasa larangan proyek.\n", encoding="utf-8")
        patterns, amb = load_rules(skill_root, target_file=doc)
        assert amb is None
        tiers = {k: t for t, k, _ in patterns}
        assert tiers.get("membuat keputusan") == "PROJECT-CALQUE"
        assert tiers.get("frasa proyek khusus") == "PROJECT-CALQUE"
        assert tiers.get("frasa larangan proyek") == "PROJECT-DENY"
        assert "buku besar" not in tiers

        # Ambiguous dual layout check
        both = root / "both"
        (both / "writing-style").mkdir(parents=True)
        (both / "vault" / "writing-style").mkdir(parents=True)
        doc2 = both / "doc.md"
        doc2.write_text("Isi contoh.\n", encoding="utf-8")
        p2, amb2 = load_rules(skill_root, target_file=doc2)
        assert p2 == [] and amb2 is not None and "ambiguous style layout" in amb2
    print("selftest OK (Class B prose_language_lint with flat/nested lookup)")


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else list(argv)
    if args == ["--self-test"]:
        _selftest()
        return 0
    if not args:
        print(
            "Usage: python3 -B prose_language_lint.py <file_to_lint> [--rules=<file>] [--vault-root=<dir>] | --self-test",
            file=sys.stderr,
        )
        return 2

    target_arg: str | None = None
    custom_rules: str | None = None
    vault_root_arg: str | None = None
    style_dir_arg: str | None = None
    for arg in args:
        if arg.startswith("--rules="):
            custom_rules = arg.split("=", 1)[1]
        elif arg.startswith("--vault-root="):
            vault_root_arg = arg.split("=", 1)[1]
        elif arg.startswith("--style-dir="):
            style_dir_arg = arg.split("=", 1)[1]
        elif arg.startswith("-"):
            print(f"ERROR: unknown option: {arg}", file=sys.stderr)
            return 2
        elif target_arg is None:
            target_arg = arg
        else:
            print(f"ERROR: unexpected positional argument: {arg}", file=sys.stderr)
            return 2

    if target_arg is None:
        print("ERROR: missing target file argument.", file=sys.stderr)
        return 2

    target_file = Path(target_arg)
    if not target_file.exists():
        print(f"ERROR: target file not found: {target_file}", file=sys.stderr)
        return 2
    if not target_file.is_file():
        print(f"ERROR: target path is not a regular file: {target_file}", file=sys.stderr)
        return 2

    skill_root = Path(__file__).resolve().parent.parent
    try:
        patterns, ambiguity_msg = load_rules(
            skill_root,
            target_file=target_file,
            custom_rules_path=custom_rules,
            explicit_vault_root=vault_root_arg,
            explicit_style_dir=style_dir_arg,
        )
    except (OSError, UnicodeDecodeError) as exc:
        print(f"ERROR: failed to load lint rules: {exc}", file=sys.stderr)
        return 2

    if ambiguity_msg is not None:
        print(ambiguity_msg, file=sys.stderr)
        return 0

    if not patterns:
        print(
            "ADVISORY: zero phrase rules loaded — no universal-calques.txt or overlay found, "
            "so this run checked nothing.",
            file=sys.stderr,
        )
        return 0

    try:
        return lint_file(target_file, patterns)
    except (OSError, UnicodeDecodeError) as exc:
        print(f"ERROR: failed to read target file: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
