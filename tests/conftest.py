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
    return tmp_path / "gokvatan"
