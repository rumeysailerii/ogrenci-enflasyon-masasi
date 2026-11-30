"""
Ürün ağırlıklarının hesaplanması (Kural 3: mağaza ağırlıkları).

İKİ TÜR GRUP VAR
1) Market grupları (Makarna, Süt, Ekmek …): Ağırlık config/magaza_agirliklari.csv
   tablosundan gelir. Bir ürünün ağırlığı:

        ürün ağırlığı = marketin gruptaki payı / o marketteki aktif ürün sayısı

   Örnek (Makarna: BİM %35, A101 %35, ŞOK %25, Migros %5):
     - ŞOK'ta tek ürün (Filiz 500 g)          -> 0,25
     - Migros'ta iki ürün (Filiz + Barilla)    -> her biri 0,025
   Tabloda olmayan market grupları "(varsayılan)" satırını kullanır.

2) Diğer gruplar (Burger, Kahve, Kira …): Katalogdaki 'agirlik' sütunu.
   Gruptaki aktif ürünlerin ağırlıkları hepsi eşitse (ör. hepsi 1) eşit ağırlık.

İLLER
Ağırlıklar HER İL İÇİN AYRI hesaplanır: bir ilin grubu, o ilin ürünleri ile her
ilde geçerli ('tum') ürünlerden oluşur. Ör. Ankara'da ŞOK'ta tek süt varsa ŞOK'un
payının tamamı o ürüne gider; İstanbul'daki ŞOK sütleri sayıya katılmaz.

GÖZLENEMEYEN MARKETLER
Bir haftada bir marketin fiyatı yoksa (ör. BİM'in online sitesi yok), o
marketin payı endeks hesabında gözlenen marketlere ORANSAL dağıtılır; yani
"gözlenmeyen marketin fiyatı, gözlenenlerle aynı oranda değişti" varsayılır.
Bu varsayım yöntem notunda açıkça yazılı ve 'kapsama' oranı her dönem
raporlanır (kapsama_orani fonksiyonu). Hesabın kendisi Adım 4'te (endeks.py).
"""
from __future__ import annotations

from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

from .katalog import (EVET_HAYIR, MAGAZALAR, TUM_ILLER, VARSAYILAN_GRUP, ayarlari_oku, ilde_mi, iller,
                      magaza_tablosu_oku, market_gruplari_bul, urun_ili, urunleri_oku)


def _aktif(u: dict) -> bool:
    return bool(EVET_HAYIR.get((u.get("aktif") or "").lower()))


def urun_agirliklari(proje: Path, il: str | None = None) -> dict[str, Decimal]:
    """{urun_id: grup içindeki ağırlık} — yalnızca aktif ürünler.

    il verilirse o ilin endeksindeki ağırlıklar (o ilin ürünleri + 'tum' ürünleri).
    il verilmezse her ürün KENDİ ilindeki ağırlığıyla döner ('tum' ürünleri için
    ayarlardaki ilk il esas alınır; yalnız görüntüleme amaçlı)."""
    ayar = ayarlari_oku(proje)
    if il is None:
        kendi_ili = urun_ili_bul(proje, ayar)
        ilk = next(iter(iller(ayar)))
        sonuc: dict[str, Decimal] = {}
        for kod in iller(ayar):
            for uid, w in urun_agirliklari(proje, kod).items():
                if kendi_ili[uid] == kod or (kendi_ili[uid] == TUM_ILLER and kod == ilk):
                    sonuc[uid] = w
        return sonuc
    urunler = [u for u in urunleri_oku(proje, ayar) if _aktif(u)]
    tablo, _ = magaza_tablosu_oku(proje, ayar)
    market = market_gruplari_bul(urunler, tablo)
    urunler = [u for u in urunler if ilde_mi(u, il)]

    grup_urunleri: dict[str, list[dict]] = defaultdict(list)
    for u in urunler:
        grup_urunleri[u["grup"]].append(u)

    sonuc: dict[str, Decimal] = {}
    for grup, liste in grup_urunleri.items():
        if grup in market:
            paylar = tablo.get(grup) or tablo.get(VARSAYILAN_GRUP) or {}
            sayac = Counter(u.get("magaza") for u in liste)
            for u in liste:
                pay = Decimal(str(paylar.get(u.get("magaza"), 0)))
                sonuc[u["urun_id"]] = (pay / sayac[u.get("magaza")]).quantize(Decimal("0.000001"))
        else:
            degerler = [Decimal(u["agirlik"]) for u in liste]
            if len(set(degerler)) == 1:  # hepsi eşit -> eşit ağırlık
                for u in liste:
                    sonuc[u["urun_id"]] = (Decimal(1) / len(liste)).quantize(Decimal("0.000001"))
            else:
                for u, d in zip(liste, degerler):
                    sonuc[u["urun_id"]] = d
    return sonuc


def urun_ili_bul(proje: Path, ayar: dict) -> dict[str, str]:
    return {u["urun_id"]: urun_ili(u) for u in urunleri_oku(proje, ayar)}


def kapsama_orani(proje: Path, gozlenen_urunler: set[str] | None = None,
                  sadece_otomatik: bool = False, il: str | None = None) -> dict[str, Decimal]:
    """Market gruplarında ağırlığın yüzde kaçının gerçekten gözlendiği.
    gozlenen_urunler verilmezse 'katalogda aktif ürünü olan marketler' esas alınır;
    sadece_otomatik=True ise yalnızca otomatik çekilen ürünler sayılır (manuel giriş
    yapılmazsa endeksin dayanacağı kısım). il verilirse yalnız o ilin ürünleri."""
    ayar = ayarlari_oku(proje)
    urunler = [u for u in urunleri_oku(proje, ayar) if _aktif(u) and ilde_mi(u, il)]
    if sadece_otomatik:
        urunler = [u for u in urunler if u["platform"] != "manuel" and (u.get("veri_girisi") or "") != "manuel"]
    tablo, _ = magaza_tablosu_oku(proje, ayar)
    sonuc = {}
    for grup in sorted(market_gruplari_bul(urunler, tablo)):
        paylar = tablo.get(grup) or tablo.get(VARSAYILAN_GRUP) or {}
        magazalar = {u.get("magaza") for u in urunler if u["grup"] == grup
                     and (gozlenen_urunler is None or u["urun_id"] in gozlenen_urunler)}
        sonuc[grup] = Decimal(str(sum(paylar.get(m, 0) for m in MAGAZALAR if m in magazalar))).quantize(Decimal("0.001"))
    return sonuc
