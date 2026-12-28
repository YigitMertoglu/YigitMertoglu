"""İzlenebilirlik denetimi (docs/IZLENEBILIRLIK.md, docs/TEHDIT_MODELI.md).

- Belgelerde geçen her `tests/dosya.py::test_adi` başvurusu gerçek bir test fonksiyonudur.
- Belgelerde geçen her dosya ve kurulum betiği vardır.
- tests/ altındaki her test, izlenebilirlik tablosunda en az bir gereksinime bağlıdır.
- Gereksinim numaraları tekildir; her gereksinimin en az bir doğrulaması vardır.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TRACE = ROOT / "docs" / "IZLENEBILIRLIK.md"
DOCS = [TRACE, ROOT / "docs" / "TEHDIT_MODELI.md"]

REF = re.compile(r"tests/(test_\w+\.py)::(test_\w+)")
SCRIPT = re.compile(r"`([\w.-]+-kurulum\.(?:ps1|sh))`")
PATH = re.compile(r"`((?:avionics|cockpit_ai|gokvatan|deploy|tests|docs|\.github)/[\w./-]+\."
                  r"(?:py|sh|ps1|yml|service|md|iss)|Dockerfile|docker-compose\.yml|\.gitattributes)`")
ROW = re.compile(r"^\| *([A-Z]{2,4}-\d{2}) *\|(.*)$", re.M)


def _tests_in(path: Path) -> set[str]:
    tree = ast.parse(path.read_text("utf-8"), filename=str(path))
    return {n.name for n in tree.body
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test_")}


def _all_tests() -> dict[str, set[str]]:
    return {p.name: _tests_in(p) for p in sorted((ROOT / "tests").glob("test_*.py"))}


def test_references_point_to_existing_files_and_tests():
    tests = _all_tests()
    missing = []
    for doc in DOCS:
        text = doc.read_text("utf-8")
        for fname, name in REF.findall(text):
            if name not in tests.get(fname, set()):
                missing.append(f"{doc.name}: tests/{fname}::{name} yok")
        for script in SCRIPT.findall(text):
            if not (ROOT / ".github" / "scripts" / script).is_file():
                missing.append(f"{doc.name}: .github/scripts/{script} yok")
        for rel in PATH.findall(text):
            if not (ROOT / rel).exists():
                missing.append(f"{doc.name}: {rel} yok")
    assert not missing, "\n".join(missing)


def test_every_test_is_traced():
    traced = set(REF.findall(TRACE.read_text("utf-8")))
    untraced = [f"tests/{fname}::{name}" for fname, names in _all_tests().items()
                for name in sorted(names) if (fname, name) not in traced]
    assert not untraced, ("Gereksinime bağlanmamış testler; docs/IZLENEBILIRLIK.md tablosuna ekleyin:\n"
                          + "\n".join(untraced))


def test_requirements_are_unique_and_verified():
    rows = ROW.findall(TRACE.read_text("utf-8"))
    assert len(rows) >= 50
    ids = [rid for rid, _ in rows]
    dupes = sorted({i for i in ids if ids.count(i) > 1})
    assert not dupes, f"Yinelenen gereksinim numaraları: {dupes}"
    unverified = [rid for rid, rest in rows if not REF.search(rest) and "CI:" not in rest]
    assert not unverified, f"Doğrulaması olmayan gereksinimler: {unverified}"
