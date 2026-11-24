"""
Migros ve ŞOK adaptör testleri — siteye GİTMEZ, 2026-11-23'te kaydedilmiş
yanıtları kullanır.
"""
import gzip
import json
from decimal import Decimal
from pathlib import Path

import pytest

from enflasyon.eslestirme import Eslestirici
from enflasyon.katalog import ayarlari_oku, urunleri_oku
from enflasyon.kaynaklar import adaptorleri_bul, migros, sok
from enflasyon.kaynaklar.temel import MenuOgesi, SayfaDurumu

PROJE = Path(__file__).resolve().parent.parent
VERI = PROJE / "testler/veri"


def _oku(ad):
    return gzip.decompress((VERI / ad).read_bytes())


@pytest.fixture(scope="module")
def ayar():
    return ayarlari_oku(PROJE)


@pytest.fixture(scope="module")
def katalog(ayar):
    return {u["urun_id"]: u for u in urunleri_oku(PROJE, ayar)}


def test_adaptorler_kayitli():
    assert {"migros", "sok"} <= set(adaptorleri_bul())


def test_migros_urun_numarasi():
    assert migros.urun_numarasi("https://www.migros.com.tr/filiz-spaghetti-makarna-500-g-p-4cc1d4") == 5030356
    assert migros.urun_numarasi("https://www.migros.com.tr/makarna-c-2780") is None


def test_migros_api():
    s = migros.api_coz(json.loads(_oku("migros_api_5030356.json.gz")))
    assert s.durum == SayfaDurumu.BASARILI
    o = s.ogeler[0]
    assert o.fiyat == Decimal("28.25") and o.eski_fiyat is None and o.stokta
    assert o.site_urun_kodu == "05030356" and o.aciklama == "Net Miktar: 500"


def test_migros_indirim_ve_money_ayrimi():
    """salePrice < regularPrice -> indirimli; loyaltyPrice (Money kart) fiyata katılmaz."""
    veri = {"data": {"storeProductInfoDTO": {"name": "X 500 G", "regularPrice": 4000, "salePrice": 3500,
                                             "loyaltyPrice": 3000, "status": "IN_SALE", "saleable": True}}}
    o = migros.api_coz(veri).ogeler[0]
    assert o.fiyat == Decimal("35.00") and o.eski_fiyat == Decimal("40.00")


def test_migros_sayfa_yedegi():
    s = migros.ld_json_coz(_oku("migros_urun_4cc1d4.html.gz").decode("utf-8"))
    assert s.ogeler[0].fiyat == Decimal("28.25")


def test_sok_sayfa():
    s = sok.html_coz(_oku("sok_urun_4845.html.gz").decode("utf-8"))
    assert s.durum == SayfaDurumu.BASARILI
    o = s.ogeler[0]
    assert o.ad == "Filiz Makarna Spaghetti 500 g" and o.fiyat == Decimal("36.50") and o.stokta
    assert o.site_urun_kodu == "4845"


@pytest.mark.parametrize("urun_id,dosya", [
    ("migros__filiz_spagetti_500_g", "migros"),
    ("sok__filiz_spagetti_500_g", "sok"),
])
def test_market_eslestirme(ayar, katalog, urun_id, dosya):
    ogeler = (migros.api_coz(json.loads(_oku("migros_api_5030356.json.gz"))) if dosya == "migros"
              else sok.html_coz(_oku("sok_urun_4845.html.gz").decode("utf-8"))).ogeler
    r = Eslestirici(ayar).eslestir(katalog[urun_id], ogeler)
    assert r.durum == "gecerli" and r.yontem == "kod"


def test_kucuk_paket_yakalanir(ayar, katalog):
    """Sitede net miktar 450 g olursa ürün 'urun_degisti' olmalı (shrinkflation)."""
    oge = MenuOgesi(ad="Filiz Spagetti (Çubuk) Makarna 500 G", fiyat=Decimal("28.25"),
                    aciklama="Net Miktar: 450", site_urun_kodu="05030356")
    r = Eslestirici(ayar).eslestir(katalog["migros__filiz_spagetti_500_g"], [oge])
    assert r.durum == "urun_degisti"
