"""GÖKVATAN — Uçuş Operasyon ve Emniyet Karar Destek Sistemi.

Başlatma:  python main.py
           python main.py --istasyon   (istasyon / merkezi sunucu bağlantı ayarı)
           python main.py --client-digest (bu kurulumun program özeti; sunucuda onaylamak için)
           python main.py --animasyonsuz (açılış animasyonu olmadan)
Gereksinimler: pip install -r requirements.txt  (pillow, reportlab; pygame opsiyonel)

Uygulama kodu gokvatan/ paketindedir:
  gokvatan/ui/mainwindow.py  ana operasyon konsolu
  gokvatan/ui/scope.py       vektör harita ve iz gösterimi
  gokvatan/ops.py            simülasyon, trafik / yakıt / saha izleme
  avionics/                  havacılık hesap çekirdeği
  cockpit_ai/                personel girişi, yetki, denetim kaydı, asistan
"""
from __future__ import annotations

import sys
import traceback


def main() -> None:
    try:
        if "--client-digest" in sys.argv[1:]:
            from cockpit_ai.client_guard import client_info, describe
            from cockpit_ai.paths import utf8_stdio
            utf8_stdio()
            from gokvatan import __version__
            info = client_info()
            print(f"Sürüm          : {__version__}\nProgram özeti  : {info['digest'] or 'hesaplanamadı'}")
            for code in info["signs"]:
                print(f"Kurcalama işareti: {describe(code)}")
            for code in info["hardening"]:
                print(f"Sıkılaştırma   : {describe(code)}")
            return None
        if "--istasyon" in sys.argv[1:]:
            from gokvatan.ui.station import standalone
            return standalone()
        from gokvatan.ui.mainwindow import main as run
        run()
    except Exception as ex:  # beklenmeyen hata — kullanıcıya pencereyle bildir
        traceback.print_exc()
        try:
            import tkinter as tk
            import tkinter.messagebox as mb
            root = tk.Tk()
            root.withdraw()
            mb.showerror("GÖKVATAN — beklenmeyen hata",
                         f"Uygulama bir hatayla karşılaştı ve kapatılacak.\n\n{type(ex).__name__}: {ex}\n\n"
                         "Hata ayrıntıları konsola yazıldı; lütfen sistem yöneticisine iletin.")
        except Exception:
            print(f"GÖKVATAN HATA: {ex}", file=sys.stderr)
        raise


if __name__ == "__main__":
    main()
