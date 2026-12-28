"""Sürümlü kurulum ve fark güncellemesi (yalnızca Python standart kitaplığı).

Kurulum klasörü:

    <kök>/
      surumler/5.5.0/     program dosyaları ve manifest.json (dosya adı, SHA-256, boyut)
      surumler/5.4.0/     bir önceki sürüm: geri dönüş için saklanır; daha eskileri silinir
      venv/               Python sanal ortamı (sürümler arasında ortak; bağımlılık listesi değişmedikçe dokunulmaz)
      guncel.json         etkin sürüm: {"surum": "5.5.0", "klasor": "surumler/5.5.0", "onceki": "5.4.0", ...}
      baslat.pyw          başlatıcı: guncel.json'daki sürümü çalıştırır (kısayollar buna bağlanır)
      guncelleme.jsonl    kurulum ve güncelleme günlüğü

Disk ve indirme tasarrufu:
  * Yeni sürüm hazırlanırken içeriği (SHA-256) yerelde bulunan dosyalar indirilmez, kopyalanmaz: önceki sürümdeki
    dosyaya sabit bağlantı (hard link) verilir, diskte ikinci kez yer tutmaz. Yalnızca değişen dosyalar alınır.
  * Bağlanacak yerel dosyanın içeriği bağlamadan önce yeniden özetlenir; sonradan değişmiş bir dosya yeni sürüme
    taşınmaz, kaynaktan yeniden alınır (onarım).
  * İndirilen dosyalar doğrudan yeni sürüm klasörüne yazılır (ayrı indirme önbelleği yok); işlem yarıda kalırsa
    yarım klasör silinir.
  * Etkin sürüm ile bir önceki dışındaki sürümler silinir: kurulum, sürüm sayısıyla büyümez.
  * Bağımlılıklar (pip) yalnızca requirements.txt değiştiyse ve önbelleksiz (--no-cache-dir) kurulur.

Etkin sürüm, çalışan programa dokunulmadan değiştirilir (yeni klasör hazırlanır, guncel.json atomik olarak
yazılır): açık konsol eski sürümle çalışmayı sürdürür, program yeniden açıldığında yeni sürüm başlar.
"""
from __future__ import annotations

import compileall
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from cockpit_ai.client_guard import CLIENT_EXCLUDE, digest_of
from cockpit_ai.integrity import ENTRY_FILES, PACKAGES, SUFFIXES

VERSIONS_DIR = "surumler"
POINTER = "guncel.json"
LAUNCHER = "baslat.pyw"
LOG = "guncelleme.jsonl"
MANIFEST = "manifest.json"
LOCK = ".guncelleme.kilit"
PARTIAL = ".yarim"
LEGACY_APP = "app"                                 # 5.4 ve öncesinin tek klasörlü yerleşimi

EXTRA_FILES = ("requirements.txt",)
MAX_FILES = 5000
MAX_FILE_BYTES = 64 * 1024 * 1024
SPACE_MARGIN = 20 * 1024 * 1024                    # hazırlamadan önce istenen ek boş alan
KEEP_VERSIONS = 2                                  # etkin + bir önceki
LOG_MAX_BYTES = 256 * 1024
LOG_KEEP_LINES = 500
LOCK_STALE_S = 3600
_VERSION_RE = re.compile(r"^\d{1,3}\.\d{1,3}\.\d{1,3}$")
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")


class UpdateError(Exception):
    """Kurulum / güncelleme yapılamadı; etkin sürüm değişmedi."""


# ------------------------------------------------------------------ dosya listesi
def included(rel: str) -> bool:
    """Bir göreli yol istasyon programının parçası mı (manifeste girer mi)."""
    if not rel or rel.startswith(("/", "\\")) or "\\" in rel or ":" in rel:
        return False
    parts = rel.split("/")
    if any(p in ("", ".", "..") or p.startswith(".") for p in parts):
        return False
    if "__pycache__" in parts or rel.endswith((".pyc", ".pyo")):
        return False
    if rel.startswith(CLIENT_EXCLUDE):
        return False
    if len(parts) == 1:
        return rel in ENTRY_FILES or rel in EXTRA_FILES
    return parts[0] in PACKAGES


def _digest_member(rel: str) -> bool:
    """Program özetine (cockpit_ai.integrity.scan ile aynı kural) giren dosya."""
    if "/" not in rel:
        return rel in ENTRY_FILES
    return rel.split("/")[0] in PACKAGES and Path(rel).suffix in SUFFIXES


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def version_of(root: Path) -> str:
    """gokvatan/__init__.py içindeki __version__ (içe aktarmadan okunur)."""
    try:
        text = (root / "gokvatan" / "__init__.py").read_text("utf-8")
    except OSError:
        return ""
    m = re.search(r'^__version__\s*=\s*["\']([^"\']+)["\']', text, re.M)
    return m.group(1) if m else ""


def vtuple(v: str) -> tuple:
    try:
        return tuple(int(x) for x in v.split("."))
    except ValueError:
        return (0,)


@dataclass(frozen=True)
class Entry:
    sha256: str
    size: int


@dataclass
class Manifest:
    version: str
    files: dict[str, Entry]
    digest: str = ""

    def __post_init__(self):
        if not self.digest:
            self.digest = self.program_digest()

    def program_digest(self) -> str:
        return digest_of({k: e.sha256 for k, e in self.files.items() if _digest_member(k)})

    @property
    def total(self) -> int:
        return sum(e.size for e in self.files.values())

    def to_json(self) -> dict:
        return {"format": 1, "version": self.version, "digest": self.digest, "total": self.total,
                "files": [{"path": k, "sha256": e.sha256, "size": e.size} for k, e in sorted(self.files.items())]}

    @classmethod
    def from_json(cls, d: dict) -> "Manifest":
        """Dışarıdan gelen dosya listesini doğrular; uygun değilse UpdateError."""
        if not isinstance(d, dict):
            raise UpdateError("Dosya listesi okunamadı.")
        ver = str(d.get("version", ""))
        if not _VERSION_RE.match(ver):
            raise UpdateError(f"Dosya listesindeki sürüm geçersiz: {ver[:20]!r}")
        items = d.get("files")
        if not isinstance(items, list) or not items or len(items) > MAX_FILES:
            raise UpdateError("Dosya listesi boş veya çok büyük.")
        files: dict[str, Entry] = {}
        for it in items:
            if not isinstance(it, dict):
                raise UpdateError("Dosya listesinde geçersiz kayıt.")
            rel, sha, size = str(it.get("path", "")), str(it.get("sha256", "")).lower(), it.get("size")
            if not included(rel) or not _SHA_RE.match(sha) or not isinstance(size, int) \
                    or not 0 <= size <= MAX_FILE_BYTES or rel in files:
                raise UpdateError(f"Dosya listesinde geçersiz kayıt: {rel[:80]!r}")
            files[rel] = Entry(sha, size)
        for need in ("main.py", "gokvatan/__init__.py"):
            if need not in files:
                raise UpdateError(f"Dosya listesinde {need} yok.")
        m = cls(ver, files)
        declared = str(d.get("digest", "")).lower()
        if declared and declared != m.digest:
            raise UpdateError("Dosya listesinin program özeti dosyalarla uyuşmuyor.")
        return m


def scan(root: Path) -> dict[str, Entry]:
    """Bir klasördeki istasyon program dosyaları."""
    root = Path(root)
    out: dict[str, Entry] = {}
    for name in ENTRY_FILES + EXTRA_FILES:
        p = root / name
        if p.is_file():
            out[name] = Entry(sha256_file(p), p.stat().st_size)
    for pkg in PACKAGES:
        base = root / pkg
        if not base.is_dir():
            continue
        for p in sorted(base.rglob("*")):
            if p.is_file() and not p.is_symlink():
                rel = p.relative_to(root).as_posix()
                if included(rel):
                    out[rel] = Entry(sha256_file(p), p.stat().st_size)
    return out


def build_manifest(root: Path) -> Manifest:
    root = Path(root)
    files = scan(root)
    if "main.py" not in files or "gokvatan/__init__.py" not in files:
        raise UpdateError(f"{root} bir GÖKVATAN program klasörü değil.")
    return Manifest(version_of(root), files)


# ------------------------------------------------------------------ yardımcılar
def human(n: float) -> str:
    for unit in ("bayt", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "bayt" else f"{n:.1f} {unit}".replace(".", ",")
        n /= 1024
    return str(n)


def write_json_atomic(path: Path, data) -> None:
    tmp = path.with_name(path.name + ".yeni")
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def _rmtree(p: Path) -> Optional[str]:
    """Klasörü siler; kullanımdaysa (Windows) hata metnini döner, bir sonraki temizlikte yeniden denenir."""
    def onerr(func, path, _exc):
        try:
            os.chmod(path, stat.S_IWRITE)
            func(path)
        except OSError:
            raise
    try:
        if sys.version_info >= (3, 12):
            shutil.rmtree(p, onexc=onerr)
        else:                                                  # pragma: no cover - 3.11
            shutil.rmtree(p, onerror=onerr)
        return None
    except OSError as ex:
        return f"{p.name}: {ex.strerror or ex}"


ProgressFn = Callable[[str], None]
FetchFn = Callable[[str, Entry], bytes]


@dataclass
class StageResult:
    name: str
    path: Path
    linked: int = 0
    copied: int = 0
    fetched: int = 0
    fetched_bytes: int = 0
    repaired: int = 0
    reused: bool = False


@dataclass
class UpdateResult:
    status: str                                   # installed | updated | current | older | rolled_back
    from_version: str = ""
    to_version: str = ""
    files: int = 0
    total_bytes: int = 0
    linked: int = 0
    copied: int = 0
    fetched: int = 0
    fetched_bytes: int = 0
    repaired: int = 0
    requirements_changed: bool = False
    pruned: list = field(default_factory=list)
    prune_errors: list = field(default_factory=list)
    seconds: float = 0.0

    def summary(self) -> str:
        if self.status == "current":
            return f"Program güncel ({self.to_version}); dosya alınmadı."
        if self.status == "older":
            return (f"Kaynaktaki sürüm ({self.to_version}) kurulu sürümden ({self.from_version}) eski; "
                    "değişiklik yapılmadı.")
        head = {"installed": f"{self.to_version} kuruldu",
                "updated": f"{self.from_version} -> {self.to_version} güncellendi"}.get(self.status, self.status)
        if self.from_version == self.to_version and self.status == "updated":
            head = f"{self.to_version} onarıldı / eşitlendi"
        parts = [f"{head}: {self.files} dosya ({human(self.total_bytes)})",
                 f"alınan {self.fetched + self.copied} dosya ({human(self.fetched_bytes)})",
                 f"değişmeyen {self.linked} dosya yeniden kullanıldı"]
        if self.repaired:
            parts.append(f"{self.repaired} yerel dosya bozuk bulunup yeniden alındı")
        if self.pruned:
            parts.append("silinen eski sürüm: " + ", ".join(self.pruned))
        return "; ".join(parts) + "."


# ------------------------------------------------------------------ kurulum klasörü
class Install:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.versions_dir = self.root / VERSIONS_DIR
        self.pointer = self.root / POINTER

    # -------------------------------------------------- durum
    def current(self) -> dict:
        try:
            d = json.loads(self.pointer.read_text("utf-8"))
            return d if isinstance(d, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}

    def _dir_of(self, name: str) -> Optional[Path]:
        if not name or "/" in name or "\\" in name or name.startswith("."):
            return None
        p = self.versions_dir / name
        return p if (p / MANIFEST).is_file() else None

    def current_name(self) -> str:
        cur = self.current()
        klasor = str(cur.get("klasor", ""))
        name = klasor.split("/", 1)[1] if klasor.startswith(VERSIONS_DIR + "/") else ""
        return name if self._dir_of(name) else ""

    def current_dir(self) -> Optional[Path]:
        return self._dir_of(self.current_name())

    def manifest_of(self, name: str) -> Optional[Manifest]:
        d = self._dir_of(name)
        if d is None:
            return None
        try:
            return Manifest.from_json(json.loads((d / MANIFEST).read_text("utf-8")))
        except (OSError, json.JSONDecodeError, UpdateError):
            return None

    def current_manifest(self) -> Optional[Manifest]:
        return self.manifest_of(self.current_name())

    def versions(self) -> list[str]:
        if not self.versions_dir.is_dir():
            return []
        out = [p.name for p in self.versions_dir.iterdir() if p.is_dir() and self._dir_of(p.name)]
        return sorted(out, key=lambda n: vtuple(n.split("-")[0]))

    def usage(self) -> tuple[int, int]:
        """(mantıksal, fiziksel) bayt: sabit bağlantılı dosya fiziksel toplama bir kez girer."""
        logical = physical = 0
        seen = set()
        base = self.versions_dir
        if not base.is_dir():
            return 0, 0
        for dirpath, _dirs, files in os.walk(base):
            for f in files:
                try:
                    st = os.stat(os.path.join(dirpath, f))
                except OSError:
                    continue
                logical += st.st_size
                key = (st.st_dev, st.st_ino)
                if st.st_ino == 0 or key not in seen:
                    seen.add(key)
                    physical += st.st_size
        return logical, physical

    # -------------------------------------------------- kilit ve günlük
    def _lock(self):
        self.root.mkdir(parents=True, exist_ok=True)
        lock = self.root / LOCK
        try:
            if lock.exists() and time.time() - lock.stat().st_mtime > LOCK_STALE_S:
                lock.unlink()
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            raise UpdateError("Başka bir kurulum / güncelleme işlemi sürüyor.") from None
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        return lock

    def log(self, event: dict) -> None:
        """Kurulum günlüğü (guncelleme.jsonl). Büyüyünce yalnızca son kayıtlar tutulur (günlük disk doldurmaz)."""
        event = {"zaman": time.strftime("%Y-%m-%dT%H:%M:%S"), **event}
        path = self.root / LOG
        try:
            if path.exists() and path.stat().st_size > LOG_MAX_BYTES:
                keep = path.read_text("utf-8", errors="replace").splitlines()[-LOG_KEEP_LINES:]
                tmp = path.with_name(path.name + ".tmp")
                tmp.write_text("\n".join(keep) + "\n", "utf-8", newline="\n")
                os.replace(tmp, path)
            with open(path, "a", encoding="utf-8", newline="\n") as fh:
                fh.write(json.dumps(event, ensure_ascii=False) + "\n")
        except OSError:
            pass

    def history(self, n: int = 20) -> list[dict]:
        try:
            lines = (self.root / LOG).read_text("utf-8").splitlines()[-n:]
        except OSError:
            return []
        out = []
        for ln in lines:
            try:
                out.append(json.loads(ln))
            except json.JSONDecodeError:
                continue
        return out

    # -------------------------------------------------- hazırlama
    def _local_index(self) -> dict[str, list[tuple[str, Path]]]:
        """sha -> [(göreli yol, yerel dosya)]: mevcut sürümler ve eski tek klasörlü kurulum."""
        idx: dict[str, list[tuple[str, Path]]] = {}
        for name in self.versions():
            m = self.manifest_of(name)
            if m is None:
                continue
            base = self.versions_dir / name
            for rel, e in m.files.items():
                idx.setdefault(e.sha256, []).append((rel, base / rel))
        legacy = self.root / LEGACY_APP
        if legacy.is_dir() and (legacy / "main.py").is_file():
            for rel, e in scan(legacy).items():
                idx.setdefault(e.sha256, []).append((rel, legacy / rel))
        return idx

    def _pick_name(self, m: Manifest) -> str:
        """Yeni sürümün klasör adı. Etkin sürümün klasörü hiçbir zaman yerinde değiştirilmez: aynı sürüm numarası
        yeniden hazırlanacaksa (onarım / eşitleme) içerik özetiyle ayrı bir ad alır."""
        name = m.version
        if name == self.current_name():
            same = self.manifest_of(name)
            if same is None or same.digest != m.digest or not self._verify(self.versions_dir / name, m):
                name = f"{m.version}-{m.digest[:8]}"
        return name

    def stage(self, m: Manifest, fetch: FetchFn, progress: ProgressFn = lambda s: None) -> StageResult:
        self.versions_dir.mkdir(parents=True, exist_ok=True)
        for p in self.versions_dir.iterdir():                 # önceki yarım kalmış hazırlıklar
            if p.name.endswith(PARTIAL):
                _rmtree(p)
        name = self._pick_name(m)
        final = self.versions_dir / name
        existing = self.manifest_of(name)
        if existing is not None and existing.digest == m.digest and self._verify(final, m):
            return StageResult(name, final, reused=True)
        idx = self._local_index()
        need = sum(e.size for e in m.files.values() if e.sha256 not in idx)
        free = shutil.disk_usage(self.versions_dir).free
        if free < need + SPACE_MARGIN:
            raise UpdateError(f"Yetersiz disk alanı: {human(need + SPACE_MARGIN)} gerekli, {human(free)} boş.")
        tmp = self.versions_dir / f".{name}{PARTIAL}"
        tmp.mkdir()
        res = StageResult(name, final)
        verified: dict[Path, bool] = {}
        try:
            total = len(m.files)
            for i, (rel, e) in enumerate(sorted(m.files.items()), 1):
                dst = tmp / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                src = None
                cands = idx.get(e.sha256, [])
                for src_rel, cand in cands:
                    ok = verified.get(cand)
                    if ok is None:
                        try:
                            ok = cand.is_file() and cand.stat().st_size == e.size and sha256_file(cand) == e.sha256
                        except OSError:
                            ok = False
                        verified[cand] = ok
                    if ok:
                        src = (src_rel, cand)
                        break
                if src is None and cands:
                    res.repaired += 1                      # yerelde vardı ama içeriği değişmiş: kaynaktan alınır
                if src is not None:
                    try:
                        os.link(src[1], dst)
                        res.linked += 1
                        if src[0] == rel and rel.endswith(".py"):
                            self._link_pyc(src[1], dst)
                    except OSError:
                        shutil.copyfile(src[1], dst)
                        res.copied += 1
                else:
                    data = fetch(rel, e)
                    if len(data) != e.size or hashlib.sha256(data).hexdigest() != e.sha256:
                        raise UpdateError(f"{rel}: alınan dosya beklenen özetle uyuşmuyor.")
                    with open(dst, "wb") as fh:
                        fh.write(data)
                    res.fetched += 1
                    res.fetched_bytes += e.size
                if i % 25 == 0 or i == total:
                    progress(f"Dosyalar hazırlanıyor: {i}/{total}")
            write_json_atomic(tmp / MANIFEST, m.to_json())
            if not self._verify(tmp, m):
                raise UpdateError("Hazırlanan sürümün program özeti dosya listesiyle uyuşmuyor.")
            if os.name != "nt":
                self._posix_modes(tmp)
            if final.exists():
                err = _rmtree(final)
                if err:
                    raise UpdateError(f"Eski {name} klasörü silinemedi ({err}).")
            os.replace(tmp, final)
        except BaseException:
            _rmtree(tmp)
            raise
        return res

    @staticmethod
    def _link_pyc(src_py: Path, dst_py: Path) -> None:
        cache = src_py.parent / "__pycache__"
        if not cache.is_dir():
            return
        for pyc in cache.glob(src_py.stem + ".*.pyc"):
            if pyc.name.split(".")[0] != src_py.stem:
                continue
            out = dst_py.parent / "__pycache__"
            out.mkdir(exist_ok=True)
            try:
                os.link(pyc, out / pyc.name)
            except OSError:
                pass

    @staticmethod
    def _verify(d: Optional[Path], m: Manifest) -> bool:
        """Klasördeki dosyalar dosya listesiyle birebir aynı mı (içerik özetiyle; fazla dosya da uyumsuzluktur)."""
        if d is None or not d.is_dir():
            return False
        got = scan(d)
        return set(got) == set(m.files) and Manifest(m.version, got).digest == m.digest and \
            all(got[k].sha256 == m.files[k].sha256 for k in m.files)

    @staticmethod
    def _posix_modes(d: Path) -> None:
        for dirpath, dirs, files in os.walk(d):
            os.chmod(dirpath, 0o755)
            for f in files:
                os.chmod(os.path.join(dirpath, f), 0o644)

    # -------------------------------------------------- etkinleştirme, geri alma, temizlik
    def activate(self, name: str) -> None:
        if self._dir_of(name) is None:
            raise UpdateError(f"Sürüm klasörü yok: {name}")
        cur = self.current_name()
        m = self.manifest_of(name)
        data = {"surum": m.version if m else name, "klasor": f"{VERSIONS_DIR}/{name}",
                "onceki": cur if cur and cur != name else str(self.current().get("onceki", "")),
                "ozet": m.digest if m else "", "zaman": time.strftime("%Y-%m-%dT%H:%M:%S")}
        if data["onceki"] == name:
            data["onceki"] = ""
        write_json_atomic(self.pointer, data)

    def rollback(self) -> UpdateResult:
        cur = self.current()
        prev = str(cur.get("onceki", ""))
        if not prev or self._dir_of(prev) is None:
            raise UpdateError("Geri dönülecek önceki sürüm yok.")
        name = self.current_name()
        lock = self._lock()
        try:
            self.activate(prev)                               # önceki = şimdiki etkin sürüm
        finally:
            lock.unlink(missing_ok=True)
        m_from, m_to = self.manifest_of(name), self.manifest_of(prev)
        res = UpdateResult("rolled_back", m_from.version if m_from else name, m_to.version if m_to else prev)
        self.log({"islem": "geri_al", "eski": res.from_version, "yeni": res.to_version})
        return res

    def prune(self, keep: int = KEEP_VERSIONS) -> tuple[list[str], list[str]]:
        """Etkin ve önceki sürüm dışındakileri siler. (silinenler, silinemeyenler)"""
        cur = self.current()
        protect = {self.current_name(), str(cur.get("onceki", ""))} if keep > 1 else {self.current_name()}
        removed, errors = [], []
        if self.versions_dir.is_dir():
            for p in sorted(self.versions_dir.iterdir()):
                if not p.is_dir() or p.name in protect:
                    continue
                err = _rmtree(p)
                if err:
                    errors.append(err)
                elif not p.name.endswith(PARTIAL):
                    removed.append(p.name)
        legacy = self.root / LEGACY_APP
        if legacy.is_dir() and self.current_name():
            err = _rmtree(legacy)
            if err:
                errors.append(err)
            else:
                removed.append(LEGACY_APP)
        return removed, errors

    def write_launcher(self) -> Path:
        p = self.root / LAUNCHER
        try:
            if p.read_text("utf-8") == LAUNCHER_TEXT:
                return p
        except (OSError, UnicodeDecodeError):
            pass
        tmp = p.with_name(p.name + ".yeni")
        tmp.write_text(LAUNCHER_TEXT, encoding="utf-8", newline="\n")
        os.replace(tmp, p)
        return p

    # -------------------------------------------------- bütün işlem
    def update(self, source, *, allow_older: bool = False, pip: Optional[Callable[[Path], None]] = None,
               compile_pyc: bool = True, progress: ProgressFn = lambda s: None) -> UpdateResult:
        """Kaynaktaki sürümü kurar / günceller. pip: requirements.txt değiştiyse çağrılır (yeni dosyanın yolu)."""
        t0 = time.time()
        lock = self._lock()
        try:
            progress("Dosya listesi alınıyor")
            remote = source.manifest()
            cur = self.current_manifest()
            res = UpdateResult("installed" if cur is None else "updated", cur.version if cur else "",
                               remote.version, len(remote.files), remote.total)
            if cur is not None and cur.digest == remote.digest and self._verify(self.current_dir(), remote):
                res.status = "current"
                self.write_launcher()
                self.log({"islem": "denetim", "kaynak": getattr(source, "label", ""), "sonuc": "guncel",
                          "yeni": remote.version})
                return res
            if cur is not None and vtuple(remote.version) < vtuple(cur.version) and not allow_older:
                res.status = "older"
                self.log({"islem": "denetim", "kaynak": getattr(source, "label", ""), "sonuc": "eski_surum",
                          "eski": cur.version, "yeni": remote.version})
                return res
            st = self.stage(remote, source.fetch, progress)
            res.linked, res.copied, res.fetched = st.linked, st.copied, st.fetched
            res.fetched_bytes, res.repaired = st.fetched_bytes, st.repaired
            old_req = cur.files.get("requirements.txt") if cur else None
            new_req = remote.files.get("requirements.txt")
            res.requirements_changed = bool(new_req) and (old_req is None or old_req.sha256 != new_req.sha256)
            if res.requirements_changed and pip is not None:
                progress("Bağımlılıklar kuruluyor")
                try:
                    pip(st.path / "requirements.txt")
                except UpdateError:
                    if not st.reused and st.name != self.current_name():
                        _rmtree(st.path)
                    raise
            if compile_pyc:
                progress("Python dosyaları derleniyor")
                compileall.compile_dir(str(st.path), quiet=1, workers=1)
            progress("Yeni sürüm etkinleştiriliyor")
            self.activate(st.name)
            self.write_launcher()
            res.pruned, res.prune_errors = self.prune()
            res.seconds = time.time() - t0
            self.log({"islem": "kurulum" if res.status == "installed" else "guncelleme",
                      "kaynak": getattr(source, "label", ""), "eski": res.from_version, "yeni": res.to_version,
                      "ozet": remote.digest, "dosya": res.files, "alinan": res.fetched + res.copied,
                      "alinan_bayt": res.fetched_bytes, "baglanan": res.linked, "onarilan": res.repaired,
                      "silinen": res.pruned, "silinemeyen": res.prune_errors})
            return res
        except UpdateError as ex:
            self.log({"islem": "hata", "kaynak": getattr(source, "label", ""), "hata": str(ex)})
            raise
        finally:
            lock.unlink(missing_ok=True)


def pip_installer(python: Optional[str] = None, timeout: int = 900) -> Callable[[Path], None]:
    """requirements.txt değiştiğinde sanal ortama bağımlılıkları önbelleksiz kurar."""
    def run(req: Path) -> None:
        cmd = [python or sys.executable, "-m", "pip", "install", "--quiet", "--no-cache-dir",
               "--disable-pip-version-check", "-r", str(req)]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired) as ex:
            raise UpdateError(f"Bağımlılıklar kurulamadı: {ex}") from None
        if r.returncode != 0:
            tail = (r.stderr or r.stdout).strip().splitlines()[-3:]
            raise UpdateError("Bağımlılıklar kurulamadı (paket deposuna erişim?): " + " | ".join(tail))
    return run


def install_root_of(app_dir: Path) -> Optional[Path]:
    """Sürüm klasöründen çalışan programın kurulum kökü (sürümlü kurulum değilse None)."""
    app_dir = Path(app_dir).resolve()
    if app_dir.parent.name == VERSIONS_DIR:
        return app_dir.parent.parent
    return None


def staged_version(app_dir: Path, running: str) -> str:
    """Çalışan programdan daha yeni bir sürüm etkinleştirilmişse onun numarası (yeniden açınca başlar)."""
    root = install_root_of(app_dir)
    if root is None:
        return ""
    cur = Install(root).current()
    ver = str(cur.get("surum", ""))
    if ver and vtuple(ver) > vtuple(running) and Path(str(cur.get("klasor", ""))).name != Path(app_dir).name:
        return ver
    return ""


LAUNCHER_TEXT = '''"""GÖKVATAN başlatıcısı (kurulum programı yazar; elle değiştirmeyin).

guncel.json'da gösterilen sürüm klasöründeki programı çalıştırır. Güncelleme yeni sürümü ayrı bir klasöre
hazırlayıp guncel.json'u değiştirir; açık program etkilenmez, bir sonraki açılışta yeni sürüm başlar.

  baslat.pyw [program bağımsız değişkenleri]
  baslat.pyw --yonetim                    yönetim uygulaması (admin_app.py)
  baslat.pyw --kurulum guncelle ...       kurulum / güncelleme komutları (python -m gokvatan.kurulum)
"""
import json
import os
import runpy
import sys

KOK = os.path.dirname(os.path.abspath(__file__))


def _hata(metin):
    try:
        import tkinter
        from tkinter import messagebox
        r = tkinter.Tk()
        r.withdraw()
        messagebox.showerror("GÖKVATAN", metin)
        r.destroy()
    except Exception:
        pass
    if sys.stderr is not None:                     # pythonw: hata akışı yoktur
        try:
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass
        try:
            sys.stderr.write(metin + "\\n")
        except (OSError, UnicodeError):
            pass
    raise SystemExit(2)


def main():
    try:
        with open(os.path.join(KOK, "guncel.json"), encoding="utf-8") as fh:
            klasor = json.load(fh)["klasor"]
    except (OSError, ValueError, KeyError):
        _hata("Etkin sürüm bilgisi (guncel.json) okunamadı. Kurulumu yeniden çalıştırın.")
    surumler = os.path.join(KOK, "surumler")
    app = os.path.normpath(os.path.join(KOK, klasor))
    if os.path.dirname(app) != surumler or not os.path.isfile(os.path.join(app, "main.py")):
        _hata("Etkin sürüm klasörü bulunamadı: " + klasor)
    args = sys.argv[1:]
    sys.path[:] = [app] + [p for p in sys.path if os.path.normcase(os.path.abspath(p or ".")) != os.path.normcase(KOK)]
    if args[:1] == ["--kurulum"]:
        sys.argv = ["gokvatan.kurulum"] + args[1:]
        runpy.run_module("gokvatan.kurulum", run_name="__main__", alter_sys=True)
        return
    giris = "main.py"
    if args[:1] == ["--yonetim"]:
        giris, args = "admin_app.py", args[1:]
    yol = os.path.join(app, giris)
    sys.argv = [yol] + args
    runpy.run_path(yol, run_name="__main__")


main()
'''
