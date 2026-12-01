"""
Menüde bulunan ürünleri katalogdaki ürünlerle eşleştirme.

Adımlar (her katalog ürünü için):
  1. Katalogda site_urun_kodu varsa önce onunla birebir ara (en güvenilir yol).
  2. Yoksa sıcak/soğuk filtresini uygula (kahveler için).
  3. Kalan menü öğelerini `menu_adi` ile karşılaştırıp 0-100 arası skor ver.
     Skor, adların harf harf benzerliğidir (rapidfuzz). "Latte" ile
     "Salted Caramel Latte" gibi biri diğerini İÇEREN adlara yüksek puan
     vermeyen, bilerek KATI bir ölçü seçtik: yanlış ürünü kabul etmektense
     "kontrol edilmeli" demek daha iyidir.
  4. Skora göre durum: kabul / kontrol_edilmeli / bulunamadi.
  5. Gramaj kontrolü: menü adında gramaj geçiyor ve katalogdakiyle aynı
     değilse "urun_degisti" (fiyat değişimi sayılmaz).
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from decimal import Decimal

from rapidfuzz import fuzz

from .birimler import metinden_miktarlar
from .kaynaklar.temel import MenuOgesi


def normalize(metin: str) -> str:
    """Karşılaştırma için sadeleştirir:
    'Burger King® Süper Ekonomik Menü' -> 'burger king super ekonomik menu'."""
    metin = (metin or "").replace("ı", "i").replace("İ", "i")
    # aksanları at: ç->c, ş->s, è->e ...
    metin = unicodedata.normalize("NFKD", metin)
    metin = "".join(h for h in metin if not unicodedata.combining(h))
    metin = metin.lower()
    metin = re.sub(r"[^a-z0-9]+", " ", metin)
    return " ".join(metin.split())


_URUN_TURU_KELIMELERI = {"frappe", "frappuccino"}
_MIKTAR_IFADESI =re.compile(r"\d+(?:[.,]\d+)?\s*(?:kg|gr|g|ml|cc|cl|lt|l)\b\.?", re.IGNORECASE)


def _kelimeleri_cikar(metin: str, kelimeler: list[str]) -> str:
    for k in kelimeler:
        metin = re.sub(rf"\b{re.escape(k)}\b", " ", metin)
    return " ".join(metin.split())


@dataclass
class EslesmeSonucu:
    durum: str                      # gecerli | kontrol_edilmeli | bulunamadi | urun_degisti | stokta_yok
    oge: MenuOgesi | None = None    # seçilen menü öğesi
    skor: float = 0.0
    yontem: str = "ad"              # "kod" (site_urun_kodu ile) | "ad" (bulanık eşleştirme)
    aciklama: str = ""
    adaylar: list[tuple[float, str, str | None]] = field(default_factory=list)  # (skor, ad, fiyat) en iyi 3


class Eslestirici:
    def __init__(self, ayarlar: dict):
        e = ayarlar.get("eslestirme", {})
        self.kabul = float(e.get("kabul_skoru", 90))
        self.kontrol = float(e.get("kontrol_skoru", 75))
        # en iyi iki aday arasındaki fark bundan azsa "belirsiz" sayılır
        self.belirsizlik_farki = float(e.get("belirsizlik_farki", 5))
        self.soguk_kelimeler = [normalize(k) for k in e.get("soguk_anahtar_kelimeler", [])]
        self.soguk_bolumler = [normalize(k) for k in e.get("soguk_bolum_kelimeleri", [])]

    # ---- sıcak / soğuk -------------------------------------------------------
    def soguk_mu(self, oge: MenuOgesi) -> bool:
        ad = normalize(oge.ad)
        if any(re.search(rf"\b{re.escape(k)}\b", ad) for k in self.soguk_kelimeler):
            return True
        bolum = normalize(oge.bolum or "")
        return any(k in bolum for k in self.soguk_bolumler)

    # ---- skor ----------------------------------------------------------------
    def _sade(self, metin: str, marka: str) -> str:
        """Normalize + marka adını ve sıcak/soğuk kelimelerini çıkar.
        Böylece 'Iced Caffè Latte' ile 'Caffè Latte' (soğuk) aynı görünür."""
        s = normalize(metin)
        marka_n = normalize(marka)
        if marka_n:
            s = s.replace(marka_n, " ")
        # "Frappe/Frappuccino" soğuk içecek olduğunu gösterir ama aynı zamanda ürün türüdür:
        # silinirse "Frappè Latte" ile "Iced Latte" aynı görünür. Bu yüzden yalnızca
        # sıcaklık sıfatları (iced, buzlu, soğuk, cold) silinir.
        silinecek = [k for k in self.soguk_kelimeler if k not in _URUN_TURU_KELIMELERI]
        return _kelimeleri_cikar(s, silinecek)

    def skor(self, menu_adi: str, aday_ad: str, marka: str) -> float:
        """menu_adi ' | ' ile ayrılmış alternatifler içerebilir; en yüksek skor alınır."""
        aday = self._sade(aday_ad, marka)
        # Katalogdaki adda gramaj var ama menüdeki adda yoksa (ör. "Porsiyon Patates (200 g)"
        # -> "Porsiyon Patates"), gramajı karşılaştırmadan çıkar. Gramaj ayrıca kontrol edilir.
        adayda_miktar_var = bool(metinden_miktarlar(aday_ad))
        en_iyi = 0.0
        for alt in menu_adi.split("|"):
            if not adayda_miktar_var:
                alt = _MIKTAR_IFADESI.sub(" ", alt)
            hedef = self._sade(alt, marka)
            if not hedef or not aday:
                continue
            en_iyi = max(en_iyi, fuzz.ratio(hedef, aday), fuzz.token_sort_ratio(hedef, aday))
            # "Coffee of the Week" -> "Freshly Brewed Coffee - Coffee of The Week" gibi
            # aranan adın TÜM kelimeleri menü adında geçiyorsa bu bir ipucudur, ama
            # "Orta Boy Pizza" -> "Orta Boy Sucuklu Pizza" de böyle görünür. Bu yüzden
            # bu tür eşleşme hiçbir zaman otomatik kabul edilmez, en fazla
            # "kontrol_edilmeli" olur (skor kabul eşiğinin 1 altında kesilir).
            if len(hedef.split()) >= 2:
                en_iyi = max(en_iyi, min(fuzz.token_set_ratio(hedef, aday), self.kabul - 1))
        return round(en_iyi, 1)

    # ---- ana fonksiyon --------------------------------------------------------
    def eslestir(self, urun: dict, ogeler: list[MenuOgesi]) -> EslesmeSonucu:
        # 1) Ürün kodu ile birebir eşleşme
        kod = (urun.get("site_urun_kodu") or "").strip()
        if kod:
            for o in ogeler:
                if o.site_urun_kodu == kod:
                    return self._son_kontroller(urun, EslesmeSonucu("gecerli", o, 100.0, "kod"))
            # kod artık menüde yok -> ada göre denemeye devam et ama not düş
        # 2) Sıcak/soğuk filtresi
        sicaklik = (urun.get("sicaklik") or "").strip()
        adaylar = ogeler
        if sicaklik == "soguk":
            adaylar = [o for o in ogeler if self.soguk_mu(o)]
        elif sicaklik == "sicak":
            adaylar = [o for o in ogeler if not self.soguk_mu(o)]

        # 3) Skorla ve sırala
        menu_adi = urun.get("menu_adi") or urun["urun"]
        puanli = sorted(
            ((self.skor(menu_adi, o.ad, urun.get("marka_isletme", "")), o) for o in adaylar),
            key=lambda x: x[0], reverse=True,
        )
        ilk3 = [(s, o.ad, str(o.fiyat) if o.fiyat is not None else None) for s, o in puanli[:3]]
        if not puanli or puanli[0][0] < self.kontrol:
            return EslesmeSonucu("bulunamadi", None, puanli[0][0] if puanli else 0.0,
                                 aciklama="menüde yeterince benzer ad yok", adaylar=ilk3)

        en_iyi_skor, en_iyi = puanli[0]
        sonuc = EslesmeSonucu("gecerli" if en_iyi_skor >= self.kabul else "kontrol_edilmeli",
                              en_iyi, en_iyi_skor, "ad", adaylar=ilk3)
        if kod:
            sonuc.aciklama = "katalogdaki site_urun_kodu menüde bulunamadı, ada göre eşleştirildi; "
            sonuc.durum = "kontrol_edilmeli"

        # 4) Belirsizlik: aynı skora yakın BAŞKA bir ürün var mı?
        #    (Aynı ad + aynı fiyat iki bölümde tekrar ediyorsa sorun değil, ör. "Dönemsel Ürünler")
        for s, o in puanli[1:]:
            if en_iyi_skor - s > self.belirsizlik_farki:
                break
            ayni_urun = normalize(o.ad) == normalize(en_iyi.ad) and o.fiyat == en_iyi.fiyat
            if not ayni_urun:
                sonuc.durum = "kontrol_edilmeli"
                sonuc.aciklama += f"belirsiz: '{o.ad}' de çok benzer (skor {s}); "
                break
        return self._son_kontroller(urun, sonuc)

    def _son_kontroller(self, urun: dict, sonuc: EslesmeSonucu) -> EslesmeSonucu:
        o = sonuc.oge
        if o is None:
            return sonuc
        # 5) Gramaj kontrolü — yalnızca katalogda g/ml ile tanımlı ürünlerde
        if urun["birim_turu"] in ("g", "ml"):
            katalog_miktar = Decimal(str(urun["birim_miktar"]))
            menudeki = [m for m, b in metinden_miktarlar(o.ad) if b == urun["birim_turu"]]
            if menudeki and katalog_miktar not in menudeki:
                sonuc.durum = "urun_degisti"
                sonuc.aciklama += (f"menü adında {menudeki[0]} {urun['birim_turu']} yazıyor, "
                                   f"katalogda {katalog_miktar}; fiyat değişimi sayılmayacak; ")
            # Market sitelerinin verdiği "Net Miktar" (ör. Migros) — küçülen paket kontrolü
            net = re.search(r"Net Miktar:\s*([\d.,]+)", o.aciklama or "")
            if net and Decimal(net.group(1).replace(",", ".")) != katalog_miktar:
                sonuc.durum = "urun_degisti"
                sonuc.aciklama += (f"sitedeki net miktar {net.group(1)} {urun['birim_turu']}, katalogda "
                                   f"{katalog_miktar}; paket küçülmüş/değişmiş olabilir, fiyat değişimi sayılmayacak; ")
        # Stok
        if not o.stokta and sonuc.durum == "gecerli":
            sonuc.durum = "stokta_yok"
        return sonuc
