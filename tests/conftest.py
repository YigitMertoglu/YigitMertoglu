import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    """Her test kendi geçici GÖKVATAN veri klasörünü kullanır; gerçek kullanıcı verisine dokunulmaz."""
    monkeypatch.setenv("GOKVATAN_HOME", str(tmp_path / "gokvatan"))
    # Bilgisayar geneli istasyon ayarı (/etc/gokvatan, %ProgramData%) testleri etkilemesin
    monkeypatch.setenv("GOKVATAN_STATION_FILE", str(tmp_path / "makine" / "station.json"))
    yield tmp_path / "gokvatan"
    # Arka planda kuyruğa alınan bildirimler bir sonraki testin klasörüne yazmasın
    from cockpit_ai import notify
    notify.wait_idle()
    notify._recent_keys.clear()
