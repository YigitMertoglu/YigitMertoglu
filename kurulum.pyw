"""GÖKVATAN kurulum sihirbazı. Windows'ta KURULUM.cmd, Linux'ta kurulum.sh bunu yönetici yetkisiyle açar."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from gokvatan.kurulum.sihirbaz import main  # noqa: E402

main()
