"""Yolcu hakları hesaplayıcı — SHY-YOLCU (Hava Yoluyla Seyahat Eden Yolcuların Hakları Yönetmeliği) özeti.

Bu modül yer hizmetleri personeline karar desteği verir; değerler yönetmeliğin
sadeleştirilmiş özetidir. Uygulamadan önce güncel metin SHGM'den doğrulanmalıdır.
"""
from __future__ import annotations

from dataclasses import dataclass, field

EVENTS = ("Rötar", "İptal", "Uçağa alınmama")


@dataclass
class RightsResult:
    distance_band: str
    care_due: bool
    care_threshold_h: float
    refund_right: bool
    compensation_eur: int
    total_eur: int
    obligations: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def distance_band(distance_km: float, domestic: bool) -> tuple[str, float, int]:
    """(bant adı, ikram eşiği saat, iptal/uçağa alınmama tazminatı €)."""
    if domestic:
        return "İç hat", 2.0, 100
    if distance_km <= 1500:
        return "Dış hat ≤1500 km", 2.0, 250
    if distance_km <= 3500:
        return "Dış hat 1500–3500 km", 3.0, 400
    return "Dış hat >3500 km", 4.0, 600


def assess(event: str, distance_km: float, domestic: bool, delay_min: int, passengers: int = 1,
           extraordinary: bool = False, rerouted_arrival_delay_min: int = 0) -> RightsResult:
    band, care_h, comp = distance_band(distance_km, domestic)
    delay_h = max(0, delay_min) / 60
    obligations: list[str] = []
    notes: list[str] = []

    care_due = delay_h >= care_h or event in ("İptal", "Uçağa alınmama")
    if care_due:
        obligations.append("Bekleme süresiyle orantılı yiyecek ve içecek ikramı")
        obligations.append("Ücretsiz iletişim imkânı (iki telefon görüşmesi, e-posta vb.)")
    if delay_h >= 5:
        obligations.append("Gerekiyorsa otel konaklaması ve otel–havalimanı transferi")
    refund_right = delay_h >= 5 or event in ("İptal", "Uçağa alınmama")
    if refund_right:
        obligations.append("Yolcunun tercihine göre bilet bedelinin 7 gün içinde iadesi veya alternatif uçuş")

    compensation = 0
    if event in ("İptal", "Uçağa alınmama"):
        compensation = comp
        if event == "İptal" and extraordinary:
            compensation = 0
            notes.append("Olağanüstü hal (hava, ATC kısıtı, güvenlik vb.) belgelenirse iptal tazminatı "
                         "ödenmez; ikram ve iade yükümlülükleri devam eder.")
        elif 0 < rerouted_arrival_delay_min <= care_h * 60:
            compensation = comp // 2
            notes.append("Alternatif uçuşla varış gecikmesi eşik altında: tazminat %50 indirimli.")
    else:
        notes.append("Rötarda yönetmelik ikram ve iade hakkı öngörür; tazminat iptal ve uçağa alınmama "
                     "durumları içindir.")
    notes.append("Yolculara hakları yazılı olarak bildirilmeli ve işlem operasyon kaydına işlenmelidir.")
    pax = max(1, int(passengers))
    return RightsResult(band, care_due, care_h, refund_right, compensation, compensation * pax, obligations, notes)
