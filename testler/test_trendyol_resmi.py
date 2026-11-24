"""
Trendyol Go ve resmi site (Köfteci Yusuf) testleri — siteye GİTMEZ,
2026-11-23'te kaydedilmiş sayfaları kullanır.
"""
import gzip
import json
from decimal import Decimal
from pathlib import Path

import pytest

from enflasyon.birimler import metinden_miktarlar
from enflasyon.eslestirme import Eslestirici
from enflasyon.katalog import ayarlari_oku, urunleri_oku
from enflasyon.kaynaklar import adaptorleri_bul
from enflasyon.kaynaklar import resmi_site as rs
from enflasyon.kaynaklar import trendyol_go as tg
from enflasyon.kaynaklar.temel import SayfaDurumu

PROJE = Path(__file__).resolve().parent.parent
VERI = PROJE / "testler/veri"


def tgo(sube):
    return tg.html_coz(gzip.decompress((VERI / f"trendyol_go_{sube}.html.gz").read_bytes()).decode("utf-8"))


def ky():
    return rs.kofteci_yusuf_coz(json.loads(gzip.decompress((VERI / "kofteci_yusuf_api_menu.json.gz").read_bytes())))


@pytest.fixture(scope="module")
def ayar():
    return ayarlari_oku(PROJE)


@pytest.fixture(scope="module")
def katalog(ayar):
    return {u["urun_id"]: u for u in urunleri_oku(PROJE, ayar)}


def test_adaptorler_kayitli():
    a = adaptorleri_bul()
    assert {"yemeksepeti", "trendyol_go", "resmi_site"} <= set(a)


def test_tgo_ayristirma():
    s = tgo("483205")
    assert s.durum == SayfaDurumu.BASARILI and s.yontem == "rsc_json"
    assert len(s.ogeler) > 100
    o = next(o for o in s.ogeler if o.ad == "Ekonomix Menü")
    assert o.fiyat == Decimal("330.00") and o.eski_fiyat is None and o.site_urun_kodu == "312969"
    assert s.sayfa_bilgisi["semt"] == "50. Yıl"


def test_tgo_liste_fiyati():
    # marketPrice varsa üstü çizili fiyat olarak alınmalı
    o = next(o for o in tgo("135940").ogeler if o.ad == "Tavukburger® Menü")
    assert o.fiyat == Decimal("310.00") and o.eski_fiyat == Decimal("320.00")


def test_tgo_engel():
    assert tg.engel_mi(403, "")
    assert tg.engel_mi(200, "<title>Just a moment...</title>")
    assert not tg.engel_mi(200, 'self.__next_f.push([1,"x"]) Just a moment')


def test_kofteci_yusuf_ayristirma():
    s = ky()
    assert s.durum == SayfaDurumu.BASARILI and len(s.ogeler) > 100
    o = next(o for o in s.ogeler if o.ad == "Porsiyon Patates")
    assert o.fiyat == Decimal("90.00")


def test_cc_hacim_olarak_okunur():
    assert metinden_miktarlar("Cennet Çamuru Dondurmalı (100 cc)") == [(Decimal("100"), "ml")]


@pytest.mark.parametrize("urun_id,kaynak,beklenen_ad", [
    ("popeyes__ekonomix_menu", "483205", "Ekonomix Menü"),
    ("popeyes__super_ekonomik_menu", "135940", "Popeyes® Süper Ekonomik Menü"),
    ("popeyes__patates_kizartmasi_orta", "483205", "Patates Kızartması (Orta)"),
    ("durumle__citir_tavuk_durumle", "28045", "Çıtır Tavuk Dürümle"),
    ("kofteci_yusuf__tek_kofte_burger_menu_resmi_site", "ky", "Tek Köfte Burger Menü"),
    # katalogda "(200 g)" var, menüde gramaj yazmıyor -> gramaj karşılaştırmadan çıkarılır
    ("kofteci_yusuf__porsiyon_patates_200_g", "ky", "Porsiyon Patates"),
])
def test_eslestirme(ayar, katalog, urun_id, kaynak, beklenen_ad):
    ogeler = ky().ogeler if kaynak == "ky" else tgo(kaynak).ogeler
    r = Eslestirici(ayar).eslestir(katalog[urun_id], ogeler)
    assert r.oge is not None and r.oge.ad == beklenen_ad
    assert r.durum == "gecerli", (r.skor, r.aciklama)


def test_helvaci_ali_boy_belirsizligi_insana_sorulur(ayar, katalog):
    # Onaydan ÖNCEKİ katalog satırı: 100 cc ve 200 cc sürümleri çok benzer,
    # bu yüzden ad ile otomatik kabul edilmemeli
    urun = dict(katalog["helvaci_ali__dondurmali_cennet_camuru_100_g"],
                menu_adi="Dondurmalı Cennet Çamuru (100 g)", site_urun_kodu="")
    r = Eslestirici(ayar).eslestir(urun, tgo("430662").ogeler)
    assert r.durum == "kontrol_edilmeli"
    assert r.oge.ad == "Cennet Çamuru Dondurmalı (100 cc)"


def test_onaylanan_urun_kodla_eslesir(ayar, katalog):
    # Onaydan sonra katalogda site_urun_kodu var: kodla birebir eşleşir
    urun = katalog["helvaci_ali__dondurmali_cikolatali_irmik_helvasi_100_g"]
    assert urun["site_urun_kodu"]
    r = Eslestirici(ayar).eslestir(urun, tgo("430662").ogeler)
    assert r.durum == "gecerli" and r.yontem == "kod"
    assert r.oge.ad == "Çikolatalı İrmik Helvası Dondurmalı (100 cc)" and r.oge.fiyat == Decimal("290.00")


def test_marketfiyati_izin_yokken_istek_gondermez(ayar, monkeypatch):
    """Yazılı izin yokken adaptör ağa hiç çıkmamalı."""
    import requests
    from enflasyon.kaynaklar.marketfiyati import MarketFiyatiAdapter
    from enflasyon.kaynaklar.temel import Sayfa

    def yasak(*a, **k):
        raise AssertionError("izin yokken istek gönderildi")
    monkeypatch.setattr(requests.Session, "request", yasak)
    assert ayar["marketfiyati"]["yazili_izin"] is False
    s = MarketFiyatiAdapter(ayar).sayfa_cek(Sayfa("marketfiyati__x", "marketfiyati", "https://marketfiyati.org.tr", None))
    assert s.durum == SayfaDurumu.HATA and "izni yok" in s.hata_mesaji
