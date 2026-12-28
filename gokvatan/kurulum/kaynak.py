"""Güncelleme kaynakları.

  FolderSource : bir klasördeki sürüm (yeni sürümün açılmış zip'i, USB bellek, ağ paylaşımı)
  ServerSource : merkezi GÖKVATAN sunucusu. Sunucu kendi kurulumundaki istasyon program dosyalarını dağıtır
                 (GET /v2/update/manifest, GET /v2/update/file/<sha256>); istek istasyon anahtarıyla yapılır, TLS
                 kök sertifikası istasyon ayarındakidir. Sunucunun kendi program özeti istemci denetiminde her zaman
                 onaylı olduğundan, sunucudan güncellenen istasyon onaylı sürüme geçmiş olur.

Her iki kaynakta da alınan dosya, dosya listesindeki SHA-256 ve boyutla doğrulanmadan kullanılmaz (motor.stage).
"""
from __future__ import annotations

import gzip
import json
import ssl
import urllib.error
import urllib.request
import zlib
from pathlib import Path
from typing import Optional

from .motor import MAX_FILE_BYTES, Entry, Manifest, UpdateError, build_manifest

MAX_MANIFEST_BYTES = 2 * 1024 * 1024
USER_AGENT = "GOKVATAN-guncelleme"


class FolderSource:
    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self.label = f"klasör {self.folder}"
        self._m: Optional[Manifest] = None

    def manifest(self) -> Manifest:
        if self._m is None:
            self._m = build_manifest(self.folder)
        return self._m

    def fetch(self, rel: str, e: Entry) -> bytes:
        p = self.folder / rel
        try:
            if p.stat().st_size != e.size:
                raise UpdateError(f"{rel}: kaynak klasördeki dosya değişmiş.")
            return p.read_bytes()
        except OSError as ex:
            raise UpdateError(f"{rel} okunamadı: {ex.strerror or ex}") from None


class ServerSource:
    def __init__(self, url: str, key: str, ca: str = "", timeout: float = 20.0):
        if not url.startswith(("http://", "https://")):
            raise UpdateError("Sunucu adresi http:// veya https:// ile başlamalı.")
        if not key:
            raise UpdateError("İstasyon anahtarı yok: istasyon merkezi sunucuya bağlı kurulmamış.")
        self.url = url.rstrip("/")
        self.key = key
        self.timeout = timeout
        self.label = f"sunucu {self.url}"
        self._ctx = ssl.create_default_context(cafile=ca or None) if self.url.startswith("https://") else None

    @classmethod
    def from_station_file(cls, path: Optional[Path] = None) -> "ServerSource":
        """Bilgisayar geneli istasyon ayarından (kurulum betiğinin yazdığı station.json)."""
        from cockpit_ai.paths import machine_station_file
        p = Path(path) if path else machine_station_file()
        try:
            cfg = json.loads(p.read_text("utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            raise UpdateError(f"İstasyon ayarı okunamadı: {p}") from None
        if cfg.get("mode") != "server":
            raise UpdateError("İstasyon merkezi sunucuya bağlı değil (bağımsız kurulum); güncelleme klasörden yapılır.")
        return cls(str(cfg.get("url", "")), str(cfg.get("key", "")), str(cfg.get("ca", "") or ""))

    def _get(self, path: str, limit: int) -> bytes:
        req = urllib.request.Request(self.url + path, headers={"X-Station-Key": self.key, "User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout, context=self._ctx) as r:
                data = r.read(limit + 1)
        except urllib.error.HTTPError as ex:
            try:
                msg = json.loads(ex.read(4096).decode("utf-8")).get("error", "")
            except (ValueError, OSError):
                msg = ""
            if ex.code == 404 and not msg:
                msg = "Sunucu güncelleme dağıtmıyor (eski sunucu sürümü veya GOKVATAN_UPDATE=off)."
            raise UpdateError(f"Sunucu {ex.code}: {msg or ex.reason}") from None
        except (urllib.error.URLError, OSError, TimeoutError) as ex:
            raise UpdateError(f"Sunucuya ulaşılamıyor: {getattr(ex, 'reason', ex)}") from None
        if len(data) > limit:
            raise UpdateError("Sunucu yanıtı beklenenden büyük.")
        return data

    def manifest(self) -> Manifest:
        raw = self._get("/v2/update/manifest", MAX_MANIFEST_BYTES)
        try:
            d = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise UpdateError("Sunucudan gelen dosya listesi okunamadı.") from None
        return Manifest.from_json(d)

    def fetch(self, rel: str, e: Entry) -> bytes:
        raw = self._get(f"/v2/update/file/{e.sha256}?gz=1", min(e.size + 65536, MAX_FILE_BYTES) + 1024)
        try:
            d = zlib.decompressobj(wbits=31)                      # gzip; sıkıştırma bombasına karşı sınırlı açılır
            data = d.decompress(raw, e.size + 1)
        except zlib.error:
            raise UpdateError(f"{rel}: sunucudan gelen veri açılamadı.") from None
        if len(data) > e.size:
            raise UpdateError(f"{rel}: sunucudan gelen dosya beklenenden büyük.")
        return data


def gzip_bytes(data: bytes) -> bytes:
    return gzip.compress(data, compresslevel=6, mtime=0)
