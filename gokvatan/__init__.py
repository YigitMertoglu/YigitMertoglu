"""GÖKVATAN — Uçuş Operasyon ve Emniyet Karar Destek Sistemi.

Paket yapısı:
  config     : dizinler, kategori adları, kısıtlı sahalar, başlangıç verileri
  models     : Model / Flight / DataMgr / OperationLog
  ops        : simülasyon + trafik/yakıt/saha izleme (arayüzden bağımsız)
  reporting  : PDF uçuş operasyon raporu ve yazdırma
  mapdata    : çevrimdışı vektör harita (Natural Earth)
  sound      : uyarı tonları
  ui         : Tkinter operasyon konsolu
"""
__version__ = "4.1.0"
