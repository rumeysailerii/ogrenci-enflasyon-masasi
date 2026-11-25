"""
Birim fiyat hesaplama (Kural 1: birim fiyat esas alınır).

Örnek: 500 g makarna 45 TL  ->  45 / 0,5 kg = 90 TL/kg
        100 g çiğ köfte 120 TL -> 1200 TL/kg
        30'lu yumurta 180 TL   -> 6 TL/adet
        1 porsiyon menü 330 TL -> 330 TL/porsiyon
"""
from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal

# birim_turu -> (çarpan, birim fiyat etiketi)
# g ve ml'de 1000 ile çarpıp miktara bölünce TL/kg ve TL/L elde edilir.
BIRIM_DONUSUM: dict[str, tuple[Decimal, str]] = {
    "g": (Decimal(1000), "TL/kg"),
    "ml": (Decimal(1000), "TL/L"),
    "adet": (Decimal(1), "TL/adet"),
    "porsiyon": (Decimal(1), "TL/porsiyon"),
    "kwh": (Decimal(1), "TL/kWh"),
    "m3": (Decimal(1), "TL/m3"),
    "m2": (Decimal(1), "TL/m²"),   # kira: aylık kiralık ilan m² fiyatı
}


def tl(deger) -> Decimal | None:
    """Sayıyı 2 basamaklı TL'ye yuvarlar.
    Siteler bazen 1130.00000003712 gibi değerler gönderiyor; bunu 1130.00 yapar."""
    if deger is None:
        return None
    return Decimal(str(deger)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def birim_fiyat(fiyat: Decimal | None, miktar, birim_turu: str) -> tuple[Decimal | None, str]:
    """(birim fiyat, etiket) döndürür. Fiyat yoksa (None, etiket)."""
    carpan, etiket = BIRIM_DONUSUM[birim_turu]
    if fiyat is None or not miktar:
        return None, etiket
    deger = Decimal(fiyat) * carpan / Decimal(str(miktar))
    return deger.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP), etiket


# Metindeki gramaj/hacim: "100 g", "200 gr.", "1,5 kg", "330 ml", "33 cl", "1 L", "0.5 lt"
_MIKTAR_DESENI = re.compile(
    r"(\d+(?:[.,]\d+)?)\s*(kg|gr|g|ml|cc|cl|lt|l)(?![a-zçğıöşü])",
    re.IGNORECASE,
)
# birimi g veya ml'ye çevirme çarpanları (cc = santimetreküp = ml)
_CEVIR = {"kg": ("g", 1000), "gr": ("g", 1), "g": ("g", 1),
          "ml": ("ml", 1), "cc": ("ml", 1), "cl": ("ml", 10), "lt": ("ml", 1000), "l": ("ml", 1000)}


def metinden_miktarlar(metin: str) -> list[tuple[Decimal, str]]:
    """Metinde geçen tüm gramaj/hacimleri [(100, 'g'), (330, 'ml')] olarak döndürür."""
    sonuc = []
    for sayi, birim in _MIKTAR_DESENI.findall(metin or ""):
        hedef, carpan = _CEVIR[birim.lower()]
        sonuc.append((Decimal(sayi.replace(",", ".")) * carpan, hedef))
    return sonuc
