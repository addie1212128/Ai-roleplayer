"""Check LANTERN's menu translations against the English source.

static/i18n/source.json holds every interface string in English (id -> English). Each
translation, static/i18n/<lang>.json, maps the English string to its translation. A
translation must keep each string's placeholders: {#} a number (same count), {0} {1}
words put in as they are, {t0} words translated too.

    python scripts/i18n_check.py                 every catalog: coverage + placeholders
    python scripts/i18n_check.py es --missing    list what Spanish doesn't cover yet
    python scripts/i18n_check.py --parts SRC_DIR OUT_DIR
                                                 translator parts (id -> text), file by file

Exits non-zero on a broken placeholder, an empty translation or (for --parts) a missing id.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
I18N = ROOT / "static" / "i18n"
SLOT = re.compile(r"\{t?\d\}|\{#\}")


def slots(s: str) -> list:
    return sorted(SLOT.findall(s))


def check_pair(en: str, tx, where: str, errors: list) -> None:
    if not isinstance(tx, str) or not tx.strip():
        errors.append(f"{where}: empty translation for {en!r}")
        return
    if slots(en) != slots(tx):
        errors.append(f"{where}: placeholders differ: {en!r} -> {tx!r}")


def source() -> dict:
    data = json.loads((I18N / "source.json").read_text(encoding="utf-8"))
    return {k: v for k, v in data.items() if not k.startswith("_")}


def check_catalog(code: str, show_missing: bool = False) -> tuple:
    src = set(source().values())
    cat = json.loads((I18N / f"{code}.json").read_text(encoding="utf-8"))
    errors: list = []
    for en, tx in cat.items():
        if en.startswith("_"):
            continue
        check_pair(en, tx, code, errors)
    missing = sorted(src - set(cat))
    if show_missing:
        for en in missing:
            print(f"  missing: {en}")
    return errors, len(src) - len(missing), len(src)


def check_parts(src_dir: Path, out_dir: Path) -> list:
    errors: list = []
    for sp in sorted(src_dir.glob("part-*.json")):
        op = out_dir / sp.name
        if not op.exists():
            errors.append(f"{op.name}: not written yet")
            continue
        try:
            out = json.loads(op.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            errors.append(f"{op.name}: not valid JSON ({e})")
            continue
        src = json.loads(sp.read_text(encoding="utf-8"))
        for k, en in src.items():
            if k not in out:
                errors.append(f"{op.name}: missing id {k} ({en!r})")
            else:
                check_pair(en, out[k], f"{op.name} {k}", errors)
        for k in set(out) - set(src):
            errors.append(f"{op.name}: unknown id {k}")
    return errors


def main(argv: list) -> int:
    if argv[:1] == ["--parts"] and len(argv) == 3:
        errors = check_parts(Path(argv[1]), Path(argv[2]))
        for e in errors[:200]:
            print(e)
        print("OK" if not errors else f"{len(errors)} problem(s)")
        return 1 if errors else 0
    codes = [a for a in argv if not a.startswith("-")] or sorted(
        p.stem for p in I18N.glob("*.json") if p.stem != "source")
    bad = 0
    for code in codes:
        errors, have, total = check_catalog(code, "--missing" in argv)
        for e in errors[:50]:
            print(e)
        print(f"{code}: {have}/{total} strings translated, {len(errors)} problem(s)")
        bad += len(errors)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
