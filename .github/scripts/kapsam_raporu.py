"""Test kapsamı raporu: coverage JSON çıktısını gruplara ayırır, Markdown tablosu yazar, alt sınırları denetler.

Kullanım:
    coverage run -m pytest && coverage json -o coverage.json
    python .github/scripts/kapsam_raporu.py coverage.json [--md rapor.md] [--esik sunucu=85 erisim=80 ...]

Çıkış kodu 1: bir grubun kapsamı verilen alt sınırın altında.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import PurePosixPath

INTERACTIVE = {"cockpit_ai/ui.py", "cockpit_ai/admin_gui.py", "cockpit_ai/admin.py", "gokvatan/sound.py",
               "gokvatan/kurulum/sihirbaz.py"}

GROUPS = [
    ("havacilik", "Havacılık hesapları (`avionics`)", lambda p: p.startswith("avionics/")),
    ("sunucu", "Merkezi sunucu (`cockpit_ai/server`)", lambda p: p.startswith("cockpit_ai/server/")),
    ("erisim", "Erişim ve kayıt çekirdeği (`cockpit_ai`)",
     lambda p: p.startswith("cockpit_ai/") and not p.startswith("cockpit_ai/server/") and p not in INTERACTIVE),
    ("uygulama", "Uygulama çekirdeği (`gokvatan`)",
     lambda p: p.startswith("gokvatan/") and not p.startswith("gokvatan/ui/") and p not in INTERACTIVE),
    ("arayuz", "Arayüz ve etkileşimli araçlar (Tkinter)",
     lambda p: p.startswith("gokvatan/ui/") or p in INTERACTIVE),
]


def _norm(path: str) -> str:
    return PurePosixPath(path.replace("\\", "/")).as_posix()


def _pct(cov: int, tot: int) -> float:
    return 100.0 * cov / tot if tot else 100.0


def summarize(data: dict) -> tuple[list[dict], list[dict]]:
    files = []
    for path, f in data["files"].items():
        s = f["summary"]
        files.append({"path": _norm(path), "stmts": s["num_statements"], "lines": s["covered_lines"],
                      "branches": s.get("num_branches", 0), "br_cov": s.get("covered_branches", 0)})
    groups = []
    for key, title, match in GROUPS:
        mine = [f for f in files if match(f["path"])]
        st = sum(f["stmts"] for f in mine)
        ln = sum(f["lines"] for f in mine)
        br = sum(f["branches"] for f in mine)
        bc = sum(f["br_cov"] for f in mine)
        groups.append({"key": key, "title": title, "files": len(mine), "stmts": st, "lines": ln, "branches": br,
                       "br_cov": bc, "line_pct": _pct(ln, st), "br_pct": _pct(bc, br), "pct": _pct(ln + bc, st + br)})
    for f in files:
        f["pct"] = _pct(f["lines"] + f["br_cov"], f["stmts"] + f["branches"])
    return groups, files


def markdown(groups: list[dict], files: list[dict]) -> str:
    out = ["| Grup | Dosya | Satır | Satır kapsamı | Dal | Dal kapsamı | Toplam |", "|---|---:|---:|---:|---:|---:|---:|"]
    for g in groups:
        out.append(f"| {g['title']} | {g['files']} | {g['stmts']} | %{g['line_pct']:.0f} | {g['branches']} | "
                   f"%{g['br_pct']:.0f} | **%{g['pct']:.0f}** |")
    core = [g for g in groups if g["key"] != "arayuz"]
    st = sum(g["stmts"] for g in core) + sum(g["branches"] for g in core)
    cv = sum(g["lines"] for g in core) + sum(g["br_cov"] for g in core)
    out.append(f"| Arayüz dışındaki tüm kod | {sum(g['files'] for g in core)} | {sum(g['stmts'] for g in core)} | "
               f"%{_pct(sum(g['lines'] for g in core), sum(g['stmts'] for g in core)):.0f} | "
               f"{sum(g['branches'] for g in core)} | "
               f"%{_pct(sum(g['br_cov'] for g in core), sum(g['branches'] for g in core)):.0f} | **%{_pct(cv, st):.0f}** |")
    out += ["", "| Modül | Satır | Dal | Toplam |", "|---|---:|---:|---:|"]
    for f in sorted((f for f in files if not GROUPS[4][2](f["path"]) and f["stmts"]), key=lambda f: f["pct"]):
        out.append(f"| `{f['path']}` | {f['stmts']} | {f['branches']} | %{f['pct']:.0f} |")
    return "\n".join(out) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("json")
    ap.add_argument("--md", help="Markdown tablosunu bu dosyaya yaz")
    ap.add_argument("--esik", nargs="*", default=[], help="grup=yüzde (ör. sunucu=85)")
    a = ap.parse_args(argv)
    with open(a.json, encoding="utf-8") as fh:
        groups, files = summarize(json.load(fh))
    text = markdown(groups, files)
    if a.md:
        with open(a.md, "w", encoding="utf-8") as fh:
            fh.write(text)
    sys.stdout.write(text)
    by_key = {g["key"]: g for g in groups}
    failed = []
    for item in a.esik:
        key, _, val = item.partition("=")
        g = by_key.get(key)
        if g is None:
            sys.exit(f"Bilinmeyen grup: {key} (gruplar: {', '.join(by_key)})")
        if g["pct"] < float(val):
            failed.append(f"{g['title']}: %{g['pct']:.1f} < %{float(val):.0f}")
    if failed:
        print("\nKAPSAM ALT SINIRIN ALTINDA:\n  " + "\n  ".join(failed))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
