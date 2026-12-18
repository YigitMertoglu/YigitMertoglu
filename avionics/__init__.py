"""
GÖKVATAN Avionics Çekirdeği
===========================

Arayüzden bağımsız, yalnızca Python standart kütüphanesi kullanan,
birim testleriyle doğrulanmış havacılık hesap modülleri.

Modüller
--------
geo          : Büyük daire (great-circle) geometrisi, çapraz-iz mesafesi
airspace     : Kapalı saha / NOTAM hacimleri, rota-saha kesişimi (segment bazlı)
conflict     : STCA / TCAS-II benzeri yakınlaşma (CPA, tau) ve çözüm tavsiyesi
fuel         : ICAO Annex 6 yakıt planı ve uçuş içi minimum yakıt izleme
weather      : METAR çözümleme, uçuş kategorisi, pist rüzgar bileşenleri
airports     : Türkiye meydanları (ICAO/IATA, rakım, pistler)
routing      : Havacılık rotalayıcısı (A*, kapalı saha + kuş koridoru + rüzgar)
diversion    : Acil durumda en uygun alternatif meydan sıralaması
birdstrike   : Mevsim/irtifa/saat/koridor tabanlı kuş çarpması risk modeli
fatigue      : EASA ORO.FTL.205 tabanlı ekip görev süresi (FDP) hesabı
health       : Motor trend izleme (EGT marjı, titreşim anomalisi, kalan çevrim)
sim          : Gerçekçi kinematik uçuş simülasyonu (tırmanış/seyir/alçalma)

UYARI: Bu yazılım eğitim / karar destek amaçlıdır. Gerçek operasyonda
AIP Türkiye, NOTAM, onaylı uçuş planlama sistemleri ve üretici
dokümanları esas alınmalıdır.
"""

__version__ = "4.0.0"
