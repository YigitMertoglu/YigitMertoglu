"""Kurulum ve fark güncellemesi.

  motor    : sürümlü kurulum klasörü, dosya listesi (manifest), yalnızca değişen dosyaların alınması, sürüm geçişi,
             geri alma ve eski sürümlerin temizlenmesi (yalnızca Python standart kitaplığı)
  kaynak   : güncelleme kaynakları: klasör (USB, ağ paylaşımı, yeni sürümün açılmış zip'i) ve merkezi sunucu
  sihirbaz : Tkinter kurulum sihirbazı (İleri / Geri / Son)

Komut satırı: python -m gokvatan.kurulum {kur, guncelle, geri-al, durum, manifest}
"""
