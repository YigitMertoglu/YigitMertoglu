import os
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


def pytest_collection_modifyitems(config, items):
    """Arayüz testleri (tests/test_gui.py) yalnızca kendi süreçlerinde çalışır. Diğer testlerle aynı oturumda
    toplanırlarsa atlanır: kapanan pencerelerin Tk nesneleri sunucu testlerinin iş parçacıklarında toplanırsa süreç
    çökebilir (Tcl yorumlayıcısı yalnızca kendi iş parçacığında serbest bırakılabilir)."""
    if os.environ.get("GOKVATAN_GUI_TESTS") != "1":
        return
    gui = [i for i in items if i.path.name == "test_gui.py"]
    if gui and len(gui) != len(items):
        skip = pytest.mark.skip(reason="arayüz testleri ayrı süreçte çalışır: "
                                       "GOKVATAN_GUI_TESTS=1 python -m pytest tests/test_gui.py")
        for item in gui:
            item.add_marker(skip)
