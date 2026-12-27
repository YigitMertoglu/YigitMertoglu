"""Sunucu yedeği: tutarlı, taşınabilir ve doğrulanabilir arşiv.

Arşiv (zip) içeriği:
  manifest.json        biçim, oluşturma zamanı, sürüm, kayıt sayıları, zincir başları, dosya özetleri (SHA-256)
  docs.json            belgeler (hesaplar, politika, bildirim kuralları; açık oturumlar hariç)
  stations.json        istasyonlar (yalnızca anahtar özetleri; geri yüklemede istasyon anahtarları değişmez)
  logs/<kayıt>.jsonl   kayıtlar, zincir alanlarıyla (prev / hash) özgün sırasında

Yedekte bulunmayanlar: personel jetonları (geri yüklemeden sonra herkes yeniden giriş yapar), açık
oturumlar ve e-posta sunucusu parolası (sunucunun config klasöründe; ayrıca yedeklenir).

Yedek veritabanı türünden bağımsızdır: SQLite'tan alınan yedek PostgreSQL'e geri yüklenebilir (veya tersi).
Kayıtlar yalnızca eklendiği için tutarlılık zincir başlarıyla sağlanır: önce her kaydın başı (sıra, özet)
okunur, sonra o sıraya kadar olan kayıtlar alınır; son kaydın özeti başla uyuşmazsa yedek reddedilir.

Hesap belgesinde PIN özetleri bulunur: yedek dosyası gizli tutulmalı ve şifreli ortamda saklanmalıdır.
"""
from __future__ import annotations

import hashlib
import json
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Union

from sqlalchemy import func, insert, select, update

from ..store import DOCS, GENESIS, LOGS, verify_rows
from .db import ServerDB, t_docs, t_heads, t_logs, t_stations

FORMAT = "gokvatan-sunucu-yedegi"
FORMAT_VERSION = 1
SKIP_DOCS = {"sessions"}          # açık oturumlar geri yüklemede anlamsız


class BackupError(Exception):
    pass


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def create_backup(db: ServerDB, target: Union[str, Path]) -> dict:
    """Yedeği target dosyasına yazar; özet bilgiyi (manifest) döndürür."""
    from gokvatan import __version__
    files: dict[str, bytes] = {}
    heads, counts = {}, {}
    with db.engine.connect() as c:
        for log in LOGS:
            row = c.execute(select(t_heads.c.seq, t_heads.c.hash).where(t_heads.c.log == log)).first()
            heads[log] = (int(row[0]), row[1]) if row else (0, GENESIS)
        docs = [dict(name=r.name, data=json.loads(r.data), version=int(r.version), updated=r.updated,
                     updated_by=r.updated_by)
                for r in c.execute(select(t_docs).order_by(t_docs.c.name)) if r.name not in SKIP_DOCS]
        stations = [dict(name=r.name, key_hash=r.key_hash, created=r.created, note=r.note)
                    for r in c.execute(select(t_stations).order_by(t_stations.c.name))]
        for log in LOGS:
            seq, head_hash = heads[log]
            lines, last, expect = [], GENESIS, 1
            for r in c.execute(select(t_logs.c.seq, t_logs.c.rec).where(t_logs.c.log == log, t_logs.c.seq <= seq)
                               .order_by(t_logs.c.seq)):
                if int(r.seq) != expect:
                    raise BackupError(f"'{log}' kaydında sıra boşluğu (#{expect}); önce --verify çalıştırın.")
                rec = json.loads(r.rec)
                last = rec.get("hash", "")
                lines.append(json.dumps(rec, ensure_ascii=False, sort_keys=True))
                expect += 1
            if len(lines) != seq or last != head_hash:
                raise BackupError(f"'{log}' kaydı zincir başıyla uyuşmuyor; önce --verify çalıştırın.")
            ok, bad, _n = verify_rows([json.loads(x) for x in lines])
            if not ok:
                raise BackupError(f"'{log}' zinciri {bad}. kayıtta bozuk; bozuk zincir yedeklenmez.")
            files[f"logs/{log}.jsonl"] = ("\n".join(lines) + ("\n" if lines else "")).encode("utf-8")
            counts[log] = len(lines)
    files["docs.json"] = json.dumps(docs, ensure_ascii=False, indent=1).encode("utf-8")
    files["stations.json"] = json.dumps(stations, ensure_ascii=False, indent=1).encode("utf-8")
    manifest = {"format": FORMAT, "format_version": FORMAT_VERSION, "created": datetime.now().isoformat(timespec="seconds"),
                "program_version": __version__, "source": db.backend, "counts": counts,
                "heads": {k: v[1] for k, v in heads.items()}, "docs": [d["name"] for d in docs],
                "stations": len(stations), "files": {name: _sha(data) for name, data in files.items()}}
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + ".tmp")
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=1))
        for name, data in files.items():
            z.writestr(name, data)
    try:
        tmp.chmod(0o600)                 # PIN özetleri içerir
    except OSError:
        pass
    tmp.replace(target)
    db.set_meta("last_backup", json.dumps({"ts": manifest["created"], "file": target.name,
                                            "records": sum(counts.values())}, ensure_ascii=False))
    return manifest


def read_backup(source: Union[str, Path]) -> tuple[dict, dict[str, bytes]]:
    """Arşivi okur ve bütünlüğünü denetler (dosya özetleri, zincirler, zincir başları)."""
    try:
        with zipfile.ZipFile(source) as z:
            manifest = json.loads(z.read("manifest.json"))
            files = {n: z.read(n) for n in z.namelist() if n != "manifest.json"}
    except (OSError, KeyError, zipfile.BadZipFile, ValueError) as ex:
        raise BackupError(f"Yedek dosyası okunamadı: {ex}") from None
    if manifest.get("format") != FORMAT:
        raise BackupError("Bu dosya bir GÖKVATAN sunucu yedeği değil.")
    if int(manifest.get("format_version", 0)) > FORMAT_VERSION:
        raise BackupError("Yedek daha yeni bir sürümle alınmış; programı güncelleyin.")
    expected = manifest.get("files") or {}
    if set(expected) != set(files):
        raise BackupError("Yedekte eksik veya fazladan dosya var.")
    for name, data in files.items():
        if _sha(data) != expected[name]:
            raise BackupError(f"Yedek dosyası bozulmuş veya değiştirilmiş: {name}")
    for log in LOGS:
        rows = _rows(files, log)
        ok, bad, _n = verify_rows(rows)
        if not ok:
            raise BackupError(f"Yedekteki '{log}' zinciri {bad}. kayıtta bozuk.")
        last = rows[-1]["hash"] if rows else GENESIS
        if last != manifest.get("heads", {}).get(log, GENESIS) or len(rows) != manifest.get("counts", {}).get(log, 0):
            raise BackupError(f"Yedekteki '{log}' kaydı özetle uyuşmuyor.")
    return manifest, files


def _rows(files: dict[str, bytes], log: str) -> list[dict]:
    raw = files.get(f"logs/{log}.jsonl", b"").decode("utf-8")
    return [json.loads(line) for line in raw.splitlines() if line.strip()]


def restore_backup(db: ServerDB, source: Union[str, Path]) -> dict:
    """Yedeği BOŞ veritabanına geri yükler (dolu veritabanının üzerine yazılmaz)."""
    manifest, files = read_backup(source)
    with db.engine.connect() as c:
        used = sum(int(c.execute(select(func.count()).select_from(t)).scalar() or 0) for t in (t_docs, t_logs, t_stations))
    if used:
        raise BackupError("Hedef veritabanı boş değil. Geri yükleme yalnızca yeni (boş) bir veritabanına yapılır.")
    docs = json.loads(files["docs.json"])
    stations = json.loads(files["stations.json"])
    for log in LOGS:
        db._ensure_head(log)
    with db._wlock, db.engine.begin() as c:
        for d in docs:
            if d["name"] in DOCS and d["name"] not in SKIP_DOCS:
                c.execute(insert(t_docs).values(name=d["name"], data=json.dumps(d["data"], ensure_ascii=False),
                                                version=int(d["version"]), updated=d.get("updated"),
                                                updated_by=d.get("updated_by")))
        for s in stations:
            c.execute(insert(t_stations).values(name=s["name"], key_hash=s["key_hash"], created=s.get("created"),
                                                note=(s.get("note") or "")[:200]))
        for log in LOGS:
            rows = _rows(files, log)
            for i, rec in enumerate(rows, start=1):
                c.execute(insert(t_logs).values(
                    log=log, seq=i, ts=str(rec.get("ts") or rec.get("timestamp") or "")[:32],
                    event=str(rec.get("event") or rec.get("action") or "")[:80],
                    actor=str(rec.get("actor") or "")[:40], by_user=str(rec.get("by") or "")[:40],
                    station=str(rec.get("station") or "")[:40], rec=json.dumps(rec, ensure_ascii=False)))
            c.execute(update(t_heads).where(t_heads.c.log == log).values(
                seq=len(rows), hash=rows[-1]["hash"] if rows else GENESIS))
    return manifest


def describe(manifest: dict) -> str:
    counts = manifest.get("counts", {})
    lines = [f"Yedek      : {manifest.get('created', '?')}  (program {manifest.get('program_version', '?')}, "
             f"kaynak {manifest.get('source', '?')})",
             f"Belgeler   : {', '.join(manifest.get('docs', [])) or '—'}",
             f"İstasyonlar: {manifest.get('stations', 0)}"]
    lines += [f"  {log:<10} {counts.get(log, 0):>7} kayıt" for log in LOGS]
    return "\n".join(lines)


def check_file(path: Union[str, Path]) -> str:
    """Yedeği geri yüklemeden denetler (dosya özetleri ve zincirler)."""
    manifest, _ = read_backup(path)
    return describe(manifest)


__all__ = ["create_backup", "restore_backup", "read_backup", "check_file", "describe", "BackupError"]
