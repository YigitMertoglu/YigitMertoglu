"""İstasyonlara güncelleme dağıtımı.

Sunucu, kendi kurulumundaki istasyon program dosyalarını dağıtır (sunucu kodu, cockpit_ai/server, dağıtılmaz):

  GET /v2/update/manifest        dosya listesi: sürüm, program özeti, her dosyanın SHA-256 özeti ve boyutu
  GET /v2/update/file/<sha256>   dosya içeriği; ?gz=1 ile gzip sıkıştırılmış

İstasyon yalnızca kendisinde olmayan (içeriği değişmiş) dosyaları ister. İstekler istasyon anahtarı ister; dosya,
dosya listesinde olmayan bir özetle istenemez (yol verilemez). Sunucu yükseltildiğinde istasyonlar bir sonraki
güncelleme denetiminde aynı sürüme geçer; sunucunun kendi program özeti istemci denetiminde her zaman onaylı olduğundan
güncellenen istasyon onaylı sürümdedir.

Ortam değişkeni: GOKVATAN_UPDATE=off  dağıtımı kapatır (istasyonlar klasörden güncellenir).
"""
from __future__ import annotations

import hashlib
import os
import threading
from pathlib import Path
from typing import Optional

from .. import paths


class UpdateFeed:
    def __init__(self, root: Optional[Path] = None, enabled: Optional[bool] = None):
        self.root = Path(root) if root else paths.app_dir()
        if enabled is None:
            enabled = os.environ.get("GOKVATAN_UPDATE", "on").strip().lower() not in ("off", "0", "kapali", "no")
        self.enabled = enabled
        self._lock = threading.Lock()
        self._manifest = None
        self._paths: dict[str, Path] = {}
        self.error = ""

    def _load(self, force: bool = False):
        with self._lock:
            if self._manifest is not None and not force:
                return self._manifest
            from gokvatan.kurulum.motor import UpdateError, build_manifest
            try:
                m = build_manifest(self.root)
            except UpdateError as ex:
                self.error = str(ex)
                self._manifest, self._paths = None, {}
                return None
            self._manifest = m
            self._paths = {e.sha256: self.root / rel for rel, e in m.files.items()}
            self.error = ""
            return m

    def manifest(self) -> Optional[dict]:
        m = self._load()
        return m.to_json() if m is not None else None

    def summary(self) -> str:
        if not self.enabled:
            return "kapalı (GOKVATAN_UPDATE=off)"
        m = self._load()
        if m is None:
            return f"dağıtılamıyor: {self.error}"
        return f"açık: {m.version}, {len(m.files)} dosya, program özeti {m.digest[:12]}"

    def file(self, sha: str) -> Optional[bytes]:
        sha = sha.lower()
        if len(sha) != 64 or any(c not in "0123456789abcdef" for c in sha):
            return None
        if self._load() is None:
            return None
        for attempt in (0, 1):
            p = self._paths.get(sha)
            if p is None:
                return None
            try:
                data = p.read_bytes()
            except OSError:
                data = b""
            if hashlib.sha256(data).hexdigest() == sha:
                return data
            if attempt == 0:                     # sunucu dosyaları değişmiş (yükseltme): liste yeniden hesaplanır
                self._load(force=True)
        return None
