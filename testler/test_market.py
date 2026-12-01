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
from enflasyon.kaynaklar.temel import MenuOgesi, Sayfa, SayfaDurumu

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


def test_migros_magaza_numarasi():
    assert migros.magaza_numarasi("https://www.migros.com.tr/pinar-sut-1-l-p-a7ffda?magaza=4214") == 4214
    assert migros.magaza_numarasi("https://www.migros.com.tr/pinar-sut-1-l-p-a7ffda") is None
    assert migros.urun_numarasi("https://www.migros.com.tr/pinar-sut-1-l-p-a7ffda?magaza=4214") == 0xa7ffda


class _SahteYanit:
    def __init__(self, kod, veri=None):
        self.status_code, self._veri, self.text = kod, veri, ""

    def json(self):
        return self._veri


def test_migros_magaza_oturumlari_karismaz(monkeypatch):
    """Her mağaza kendi oturumunda seçilir; mağazasız ürün varsayılan oturumda kalır."""
    secimler, istekler = [], []

    class SahteOturum:
        def __init__(self):
            self.headers, self.magaza = {}, None

        def post(self, url, json=None, **kw):
            self.magaza = json["serviceAreaObjectId"]
            secimler.append(self.magaza)
            return _SahteYanit(204)

        def get(self, url, **kw):
            istekler.append(self.magaza)
            return _SahteYanit(200, {"data": {"storeProductInfoDTO": {
                "name": "Pınar Süt 1 L", "regularPrice": 4000, "salePrice": 4000, "status": "IN_SALE",
                "storeId": self.magaza or 1}}})

    monkeypatch.setattr(migros.requests, "Session", SahteOturum)
    a = migros.MigrosAdapter({})
    url = "https://www.migros.com.tr/pinar-sut-1-l-p-a7ffda"
    s1 = a.sayfa_cek(Sayfa("migros__a", "migros", url + "?magaza=4214", None))
    s2 = a.sayfa_cek(Sayfa("migros__b", "migros", url, None))
    s3 = a.sayfa_cek(Sayfa("migros__c", "migros", url + "?magaza=4214", None))
    assert secimler == [4214]                     # mağaza bir kez seçildi
    assert istekler == [4214, None, 4214]         # İstanbul ürünü Ankara mağazasıyla karışmadı
    assert s1.sayfa_bilgisi["magaza_id"] == 4214 and s1.sayfa_bilgisi["secilen_teslim_noktasi"] == 4214
    assert s2.sayfa_bilgisi["magaza_id"] == 1 and "secilen_teslim_noktasi" not in s2.sayfa_bilgisi
    assert s3.durum == SayfaDurumu.BASARILI


def test_migros_magazada_yoksa_genel_fiyat_alinmaz(monkeypatch):
    """Seçili mağazada ürün yoksa sayfa yedeğinin (mağazadan bağımsız) fiyatı kullanılmaz."""
    sayfa_istendi = []

    class SahteOturum:
        def __init__(self):
            self.headers = {}

        def post(self, url, **kw):
            return _SahteYanit(204)

        def get(self, url, **kw):
            if "/rest/products/screens/" in url:
                return _SahteYanit(200, {"successful": False, "errorDetail": "Product not found"})
            sayfa_istendi.append(url)
            return _SahteYanit(200)

    monkeypatch.setattr(migros.requests, "Session", SahteOturum)
    s = migros.MigrosAdapter({}).sayfa_cek(
        Sayfa("migros__a", "migros", "https://www.migros.com.tr/pinar-sut-1-l-p-a7ffda?magaza=4214", None))
    assert s.durum == SayfaDurumu.SAYFA_YOK and "4214" in s.hata_mesaji and not sayfa_istendi


def _yedekli_oturum(stokta_olan: set, satilmayan: set = frozenset()):
    """Mağazaya göre stok durumu dönen sahte Migros oturumu; istenen mağazaları kaydeder."""
    istekler = []

    class SahteOturum:
        def __init__(self):
            self.headers, self.magaza = {}, None

        def post(self, url, json=None, **kw):
            self.magaza = json["serviceAreaObjectId"]
            return _SahteYanit(204)

        def get(self, url, **kw):
            istekler.append(self.magaza)
            if self.magaza in satilmayan:
                return _SahteYanit(200, {"successful": False, "errorDetail": "Product not found"})
            return _SahteYanit(200, {"data": {"storeProductInfoDTO": {
                "name": "Pınar Süt 1 L", "regularPrice": 8595, "salePrice": 8595,
                "status": "IN_SALE" if self.magaza in stokta_olan else "OUT_OF_STOCK",
                "storeId": self.magaza or 607}}})
    return SahteOturum, istekler


YEDEK_AYAR = {"cekim": {"migros_yedek_bekleme_sn": 0,
                        "migros_yedek_magazalar": {"varsayilan": [214, 3498], 4214: [89, 5119]}}}


def test_migros_stokta_yoksa_yakindaki_magazadan_ceker(monkeypatch):
    oturum, istekler = _yedekli_oturum(stokta_olan={3498})
    monkeypatch.setattr(migros.requests, "Session", oturum)
    s = migros.MigrosAdapter(YEDEK_AYAR).sayfa_cek(
        Sayfa("migros__a", "migros", "https://www.migros.com.tr/pinar-sut-1-l-p-a7ffda", None))
    assert istekler == [None, 214, 3498]          # varsayılan depo, sonra yedekler sırayla
    assert s.durum == SayfaDurumu.BASARILI and s.ogeler[0].stokta and s.ogeler[0].fiyat == Decimal("85.95")
    assert s.sayfa_bilgisi["yedek_teslim_noktasi"] == 3498 and s.sayfa_bilgisi["magaza_id"] == 3498
    assert "yedek mağaza 3498" in s.notlar


def test_migros_secili_magaza_satmiyorsa_yedege_gecer(monkeypatch):
    oturum, istekler = _yedekli_oturum(stokta_olan={89}, satilmayan={4214})
    monkeypatch.setattr(migros.requests, "Session", oturum)
    s = migros.MigrosAdapter(YEDEK_AYAR).sayfa_cek(
        Sayfa("migros__a", "migros", "https://www.migros.com.tr/pinar-sut-1-l-p-a7ffda?magaza=4214", None))
    assert istekler == [4214, 89] and s.ogeler[0].stokta
    assert s.sayfa_bilgisi["ilk_teslim_noktasi"] == 4214 and s.sayfa_bilgisi["yedek_teslim_noktasi"] == 89


def test_migros_yedeklerde_de_yoksa_ilk_sonuc_kalir(monkeypatch):
    oturum, istekler = _yedekli_oturum(stokta_olan=set())
    monkeypatch.setattr(migros.requests, "Session", oturum)
    s = migros.MigrosAdapter(YEDEK_AYAR).sayfa_cek(
        Sayfa("migros__a", "migros", "https://www.migros.com.tr/pinar-sut-1-l-p-a7ffda", None))
    assert istekler == [None, 214, 3498]
    assert not s.ogeler[0].stokta and "yedek_teslim_noktasi" not in s.sayfa_bilgisi


def test_migros_stoktaysa_yedek_denenmez(monkeypatch):
    oturum, istekler = _yedekli_oturum(stokta_olan={None})
    monkeypatch.setattr(migros.requests, "Session", oturum)
    s = migros.MigrosAdapter(YEDEK_AYAR).sayfa_cek(
        Sayfa("migros__a", "migros", "https://www.migros.com.tr/pinar-sut-1-l-p-a7ffda", None))
    assert istekler == [None] and s.ogeler[0].stokta
