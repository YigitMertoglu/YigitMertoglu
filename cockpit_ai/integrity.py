"""Program bütünlüğü: kaynak dosyaların SHA-256 taban çizgisi.

Taban çizgisi (baseline) siber güvenlik sorumlusu tarafından onaylı bir
kurulumdan sonra alınır. Sonraki doğrulamalarda değişen, eklenen veya
silinen program dosyaları raporlanır — yetkisiz kod değişikliğini tespit
etmek için.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

from . import paths

PACKAGES = ("gokvatan", "cockpit_ai", "avionics")
ENTRY_FILES = ("main.py", "admin_app.py", "cockpit_bridge.py")
SUFFIXES = (".py", ".json")


def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def scan(root: Optional[Path] = None) -> dict[str, str]:
    root = root or paths.app_dir()
    out: dict[str, str] = {}
    for name in ENTRY_FILES:
        p = root / name
        if p.is_file():
            out[name] = _sha256(p)
    for pkg in PACKAGES:
        base = root / pkg
        if not base.is_dir():
            continue
        for p in sorted(base.rglob("*")):
            if p.is_file() and p.suffix in SUFFIXES and "__pycache__" not in p.parts:
                out[p.relative_to(root).as_posix()] = _sha256(p)
    return out


@dataclass
class IntegrityReport:
    baseline_ts: str = ""
    baseline_by: str = ""
    total: int = 0
    modified: list = field(default_factory=list)
    added: list = field(default_factory=list)
    removed: list = field(default_factory=list)

    @property
    def has_baseline(self) -> bool:
        return bool(self.baseline_ts)

    @property
    def ok(self) -> bool:
        return self.has_baseline and not (self.modified or self.added or self.removed)


def load_baseline(path: Optional[Path] = None) -> dict:
    try:
        return json.loads((path or paths.integrity_file()).read_text("utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def save_baseline(by: str, audit=None, root: Optional[Path] = None, path: Optional[Path] = None) -> int:
    files = scan(root)
    paths.write_json_atomic(path or paths.integrity_file(),
                            {"ts": datetime.now().isoformat(timespec="seconds"), "by": by, "files": files})
    if audit is not None:
        audit.write(by, "INTEGRITY_BASELINE", {"files": len(files)})
    return len(files)


def check(root: Optional[Path] = None, path: Optional[Path] = None, audit=None, by: str = "") -> IntegrityReport:
    base = load_baseline(path)
    cur = scan(root)
    if not base:
        return IntegrityReport(total=len(cur))
    old = base.get("files", {})
    rep = IntegrityReport(baseline_ts=base.get("ts", ""), baseline_by=base.get("by", ""), total=len(cur),
                          modified=sorted(k for k in cur if k in old and cur[k] != old[k]),
                          added=sorted(k for k in cur if k not in old),
                          removed=sorted(k for k in old if k not in cur))
    if audit is not None:
        audit.write(by or "system", "INTEGRITY_CHECK", {"ok": rep.ok, "modified": len(rep.modified),
                                                        "added": len(rep.added), "removed": len(rep.removed)})
    if base and not rep.ok:
        from . import notify
        files = (rep.modified + rep.added + rep.removed)[:15]
        notify.post("integrity", "program:" + ",".join(files[:5]), "Program bütünlüğü bozuldu",
                    f"Taban çizgisine göre {len(rep.modified)} değişmiş, {len(rep.added)} yeni, {len(rep.removed)} "
                    "silinmiş dosya:\n" + "\n".join(f"  {f}" for f in files), actor=by or "system")
    return rep
