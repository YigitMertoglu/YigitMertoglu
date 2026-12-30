"""Ortak veri klasörleri — main.py ile aynı mantık.

GOKVATAN_HOME ortam değişkeni verilirse tüm veriler oraya yazılır
(test ve taşınabilir kurulum için)."""
from __future__ import annotations

import os
import sys
from pathlib import Path

IS_WINDOWS = sys.platform.startswith("win")


def data_root() -> Path:
    env = os.environ.get("GOKVATAN_HOME")
    if env:
        return Path(env)
    if IS_WINDOWS:
        docs = Path.home() / "Documents"
        return (docs if docs.exists() else Path.home()) / "GOKVATAN"
    return Path.home() / "GOKVATAN"


def config_dir() -> Path:
    p = data_root() / "config"
    p.mkdir(parents=True, exist_ok=True)
    return p


def log_dir() -> Path:
    p = data_root() / "loglar"
    p.mkdir(parents=True, exist_ok=True)
    return p


def app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def accounts_file() -> Path:
    return config_dir() / "accounts.json"


def audit_file() -> Path:
    return log_dir() / "cockpit_audit.jsonl"


def live_state_file() -> Path:
    return config_dir() / "live_state.json"


def bridge_token_file() -> Path:
    return config_dir() / "bridge_token.txt"


def flights_candidates() -> list[Path]:
    """main.py, uygulama klasörü yazılabilirse oraya, değilse kullanıcı klasörüne yazar."""
    return [app_dir() / "config" / "flights.json", config_dir() / "flights.json"]


def comms_file() -> Path:
    return log_dir() / "gorusme_kayitlari.jsonl"


def sessions_file() -> Path:
    return config_dir() / "sessions.json"


def policy_file() -> Path:
    return config_dir() / "security_policy.json"


def firewall_file() -> Path:
    return config_dir() / "bridge_firewall.json"


def integrity_file() -> Path:
    return config_dir() / "integrity_baseline.json"


def write_json_atomic(path: Path, data) -> None:
    """Yarım dosya bırakmayan JSON yazımı; dosya yalnızca sahibine okunur."""
    import json
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
    os.replace(tmp, path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def oplog_file() -> Path:
    return log_dir() / "operasyon_kayitlari.jsonl"


def handover_file() -> Path:
    return log_dir() / "vardiya_devirleri.jsonl"


def sms_file() -> Path:
    return log_dir() / "emniyet_yonetimi.jsonl"


def notam_file() -> Path:
    return log_dir() / "notam_kayitlari.jsonl"


def notam_inbox() -> Path:
    """AIS'ten gelen NOTAM metin dosyalarının bırakıldığı klasör (otomatik içe aktarılır)."""
    return data_root() / "notam_gelen"


def station_file() -> Path:
    return config_dir() / "station.json"


def machine_station_file() -> Path:
    """Bilgisayar geneli istasyon ayarı (kurulum betiği yazar; kullanıcılar değiştiremez).
    Windows: %ProgramData%\\GOKVATAN\\station.json, Linux: /etc/gokvatan/station.json."""
    env = os.environ.get("GOKVATAN_STATION_FILE")
    if env:
        return Path(env)
    if IS_WINDOWS:
        return Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "GOKVATAN" / "station.json"
    return Path("/etc/gokvatan/station.json")


def traffic_file() -> Path:
    """Trafik kaynağı ayarı (simülasyon / ADS-B alıcısı / kayıttan oynatma)."""
    return config_dir() / "trafik.json"


def machine_traffic_file() -> Path:
    """Bilgisayar geneli trafik kaynağı ayarı: bilgisayar geneli istasyon ayarıyla aynı klasörde. Varsa kullanıcı
    ayarına üstün gelir ve uygulamadan değiştirilemez."""
    return machine_station_file().parent / "trafik.json"


def schedule_file() -> Path:
    """Uçuş tarifesi kaynağı ayarı (kapalı / dosya / servis). Servis anahtarı içerebilir: istasyona özeldir."""
    return config_dir() / "tarife.json"


def machine_schedule_file() -> Path:
    """Bilgisayar geneli tarife kaynağı ayarı: varsa kullanıcı ayarına üstün gelir, uygulamadan değiştirilemez."""
    return machine_station_file().parent / "tarife.json"


def schedule_cache_file() -> Path:
    """Son alınan tarife: kaynak kesikken program yeniden açılırsa son bilinen tarife (uyarıyla) gösterilir."""
    return data_root() / "tarife_onbellek.json"


def surveillance_dir() -> Path:
    """Gözetim verisi kayıtları (kayıttan oynatma ve doğrulama için)."""
    p = data_root() / "gozetim_kayitlari"
    p.mkdir(parents=True, exist_ok=True)
    return p


def station_cache_dir() -> Path:
    p = data_root() / "istasyon_onbellek"
    p.mkdir(parents=True, exist_ok=True)
    return p


def server_dir() -> Path:
    p = data_root() / "sunucu"
    p.mkdir(parents=True, exist_ok=True)
    return p


def notify_rules_file() -> Path:
    return config_dir() / "bildirim_kurallari.json"


def notify_file() -> Path:
    return log_dir() / "bildirimler.jsonl"


def smtp_file() -> Path:
    """E-posta sunucusu ayarı (parola içerir): istasyona özeldir, merkezi sunucuya gönderilmez."""
    return config_dir() / "eposta_sunucusu.json"


def file_signature(path: Path):
    """Dosyanın değişip değişmediğini anlamak için imza: (değişiklik zamanı ns, boyut, dosya kimliği). Yalnızca
    zaman yetmez: Windows'ta zaman çözünürlüğü kaba olabilir ve aynı anda yapılan iki kayıt ayırt edilemez;
    atomik kayıt (geçici dosya + yer değiştirme) dosya kimliğini değiştirir. Dosya yoksa None."""
    try:
        st = Path(path).stat()
    except OSError:
        return None
    return st.st_mtime_ns, st.st_size, st.st_ino


def utf8_stdio() -> None:
    """Komut satırı çıktısını UTF-8'e çevirir. Windows'ta çıktı dosyaya / boruya yönlendirildiğinde (hizmet
    günlüğü, kurulum betiği) Python yerel kod sayfasını (cp1252) kullanır; 'ş', 'ğ', 'ı' yazılamaz ve program
    çöker. -E ile başlatıldığında PYTHONIOENCODING de okunmadığı için bu burada yapılır."""
    import sys
    for stream in (sys.stdout, sys.stderr):
        try:
            if stream is not None and (stream.encoding or "").lower().replace("-", "") != "utf8":
                stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass
