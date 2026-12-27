"""
Yemeksepeti ayrıştırıcısı ve eşleştirme testleri.

Siteye gitmez: 2026-11-23'te kaydedilmiş 3 sayfayı (testler/veri/*.html.gz)
kullanır. Çalıştırmak için proje klasöründe:  python -m pytest testler -v
"""
import gzip
from decimal import Decimal
from pathlib import Path

import pytest

from enflasyon.birimler import birim_fiyat, metinden_miktarlar
from enflasyon.eslestirme import Eslestirici, normalize
from enflasyon.katalog import ayarlari_oku, kaynak_kimligi, urunleri_oku
from enflasyon.kaynaklar import adaptorleri_bul
from enflasyon.kaynaklar.temel import SayfaDurumu
from enflasyon.kaynaklar.yemeksepeti import engel_mi, html_coz

PROJE = Path(__file__).resolve().parent.parent
VERI = PROJE / "testler/veri"


def sayfa(ad):
    return html_coz(gzip.decompress((VERI / f"yemeksepeti_{ad}.html.gz").read_bytes()).decode("utf-8"))


@pytest.fixture(scope="module")
def ayar():
    return ayarlari_oku(PROJE)


@pytest.fixture(scope="module")
def katalog(ayar):
    return {u["urun_id"]: u for u in urunleri_oku(PROJE, ayar)}


def test_adaptor_kayitli():
    assert "yemeksepeti" in adaptorleri_bul()


def test_menu_ayristirma():
    s = sayfa("burger_king_mdh3")
    assert s.durum == SayfaDurumu.BASARILI and s.yontem == "api_json"
    assert len(s.ogeler) > 100
    ikilim = next(o for o in s.ogeler if o.ad == "Benim İkilim")
    assert ikilim.fiyat == Decimal("330.00") and ikilim.eski_fiyat is None
    assert s.sayfa_bilgisi["ad"] == "Burger King"


def test_indirim_ve_yuvarlama():
    s = sayfa("pizza_bulls_dxp7")
    o = next(o for o in s.ogeler if o.ad == "Küçük Boy Pizza + Kutu İçecek + Sos")
    # sitede 410.00000001008 olarak geliyor; 410.00'a yuvarlanmalı
    assert o.fiyat == Decimal("410.00") and o.eski_fiyat == Decimal("519.80")


def test_karakter_kodlamasi(monkeypatch, ayar):
    """Site charset bildirmediğinde Türkçe harfler bozulmamalı (canlı çekimde yakalanan hata)."""
    import requests
    from enflasyon.kaynaklar.temel import Sayfa
    from enflasyon.kaynaklar.yemeksepeti import YemeksepetiAdapter

    ham = gzip.decompress((VERI / "yemeksepeti_burger_king_mdh3.html.gz").read_bytes())

    def sahte_get(self, url, timeout=None):
        y = requests.Response()
        y.status_code, y._content = 200, ham
        y.headers["Content-Type"] = "text/html"  # charset YOK
        y.encoding = "ISO-8859-1"                # requests'in bu durumdaki varsayımı
        return y
    monkeypatch.setattr(requests.Session, "get", sahte_get)
    s = YemeksepetiAdapter(ayar).sayfa_cek(Sayfa("yemeksepeti__mdh3", "yemeksepeti", "https://x", "mdh3"))
    assert any(o.ad == "Benim İkilim" for o in s.ogeler)


def test_fiyat_degisimi_odenen_fiyatla(ayar):
    """Karar (2026-11-23): endekse ödenen fiyat girer. Pizza Bulls örneği:
    baz 369.90; liste fiyatı 519.80 (+%40.5) ama ödenen 410.00 (+%10.8)."""
    from enflasyon.cekim import fiyat_degisimi
    assert ayar["endeks"]["endekste_kullanilan_fiyat"] == "raf_fiyati"
    yeni = {"raf_fiyati": Decimal("410.00"), "normal_fiyat": Decimal("519.80")}
    onceki = {"raf_fiyati": Decimal("369.90"), "normal_fiyat": Decimal("369.90")}
    assert round(fiyat_degisimi(yeni, onceki, "raf_fiyati"), 1) == Decimal("10.8")
    assert round(fiyat_degisimi(yeni, onceki, "normal_fiyat"), 1) == Decimal("40.5")
    assert fiyat_degisimi(yeni, None, "raf_fiyati") is None


def test_engel_sayfasi_algilama():
    assert engel_mi(403, "")
    assert engel_mi(200, "<title>Access to this page has been denied</title>")
    assert not engel_mi(200, "<html>normal menü</html>")


def test_normalize():
    assert normalize("Burger King® Süper Ekonomik Menü") == "burger king super ekonomik menu"
    assert normalize("Caffè Latte") == "caffe latte"
    assert normalize("ÇIĞ KÖFTE") == "cig kofte"


def test_birim_fiyat():
    assert birim_fiyat(Decimal("120"), 100, "g") == (Decimal("1200.0000"), "TL/kg")
    assert birim_fiyat(Decimal("180"), 30, "adet") == (Decimal("6.0000"), "TL/adet")
    assert metinden_miktarlar("Çıtır Tavuk (200 gr.) + İçecek (1 L.)") == [(Decimal("200"), "g"), (Decimal("1000"), "ml")]


# (urun_id, beklenen menü adı, beklenen durum)
BEKLENEN = [
    ("burger_king__benim_ikilim", "Benim İkilim", "gecerli"),
    ("burger_king__super_ekonomik_menu", "Burger King® Süper Ekonomik Menü", "gecerli"),
    ("burger_king__patates_kizartmasi_orta", "Patates Kızartması (Orta)", "gecerli"),
    ("starbucks__americano_sicak", "Americano", "gecerli"),
    ("starbucks__americano_soguk", "Iced Americano", "gecerli"),
    ("starbucks__caffe_latte_soguk", "Buzlu Caffè Latte", "gecerli"),
    ("starbucks__caramel_latte_soguk", "Iced Caramel Latte", "gecerli"),
    ("starbucks__cold_brew_soguk", "Cold Brew", "gecerli"),
    ("pizza_bulls__orta_boy_sucuklu_pizza", "Orta Boy Sucuklu Pizza", "gecerli"),
]


@pytest.mark.parametrize("urun_id,beklenen_ad,beklenen_durum", BEKLENEN)
def test_eslestirme(ayar, katalog, urun_id, beklenen_ad, beklenen_durum):
    urun = katalog[urun_id]
    dosya = {"mdh3": "burger_king_mdh3", "aqfc": "starbucks_aqfc", "dxp7": "pizza_bulls_dxp7"}[urun["sube_kodu"]]
    sonuc = Eslestirici(ayar).eslestir(urun, sayfa(dosya).ogeler)
    assert sonuc.oge is not None, sonuc.adaylar
    assert sonuc.oge.ad == beklenen_ad
    assert sonuc.durum == beklenen_durum, (sonuc.skor, sonuc.aciklama)


def test_sicak_urun_soguk_secmez(ayar, katalog):
    urun = katalog["starbucks__caffe_latte_sicak"]
    sonuc = Eslestirici(ayar).eslestir(urun, sayfa("starbucks_aqfc").ogeler)
    assert sonuc.oge.ad == "Caffè Latte" and sonuc.oge.bolum == "Sıcak Kahveler"


def test_filtre_kahve_otomatik_kabul_edilmez(ayar, katalog):
    # "Coffee of the Week" menüde "Freshly Brewed Coffee - Coffee of The Week" olarak geçiyor:
    # aday olarak bulunmalı ama otomatik kabul edilmemeli (insan onayı gerekir)
    # onaydan önceki katalog satırı (onaydan sonra ürün koduyla birebir eşleşir)
    urun = dict(katalog["starbucks__filtre_kahve_coffee_of_the_week_sicak"],
                menu_adi="Filtre Kahve | Coffee of the Week", site_urun_kodu="")
    sonuc = Eslestirici(ayar).eslestir(urun, sayfa("starbucks_aqfc").ogeler)
    assert sonuc.durum in ("kontrol_edilmeli", "bulunamadi")
    assert any("Coffee of The Week" in a[1] for a in sonuc.adaylar)


def test_sayfa_gruplama(katalog):
    # Helvacı Ali'nin '#irmik-helvalari' adresi aynı sayfa sayılmalı
    helva = {kaynak_kimligi(u) for uid, u in katalog.items()
             if uid.startswith("helvaci_ali__") and (u.get("il") or "istanbul") == "istanbul"}
    assert helva == {"trendyol_go__430662"}
    # Aktif sayfa sayısı: ilk katalogda 38; 2026-11-23'te İstanbul dışındaki 3 TGO
    # şubesi pasif yapılıp yerine 2 İstanbul şubesi eklendi -> 37 (yalnız İstanbul şubeleri;
    # Ankara/İzmir şubeleri 2026-12-01'den itibaren aynı dosyaya eklendi)
    # Yerine ürün eklenince yeni satır yeme_icme_manuel.csv'ye yazılır (2026-12-27: Pasaport,
    # Simit Sarayı); sayfa otomatik çekilmeye devam ettiği için iki dosya birlikte sayılır.
    from enflasyon.katalog import aktif_mi
    kimlikler = {kaynak_kimligi(u) for u in katalog.values()
                 if u["_dosya"].endswith(("/yeme_icme.csv", "/yeme_icme_manuel.csv")) and u["platform"] != "manuel"
                 and aktif_mi(u) and (u.get("il") or "istanbul") == "istanbul"}
    assert len(kimlikler) == 37


def test_frappe_iced_ile_karismaz(ayar, katalog):
    """2026-11-23 Caffè Nero: 'Frappè Latte', 'Iced Latte' ile aynı sayılmamalı."""
    from enflasyon.kaynaklar.temel import MenuOgesi
    ogeler = [MenuOgesi(ad="Iced Latte", fiyat=Decimal("220"), bolum="Buzlu Kahveler"),
              MenuOgesi(ad="Frappè Latte", fiyat=Decimal("260"), bolum="Frappeler")]
    urun = dict(katalog["caffe_nero__iced_latte_soguk"], site_urun_kodu="")
    r = Eslestirici(ayar).eslestir(urun, ogeler)
    assert r.durum == "gecerli" and r.oge.ad == "Iced Latte"


def test_sube_bossa_yedek_subeden_ceker(monkeypatch):
    """Asıl şube sayfası boş (kapanmış) gelirse ayarlardaki yedek şube denenir."""
    import requests
    from enflasyon.kaynaklar.temel import Sayfa
    from enflasyon.kaynaklar.yemeksepeti import YemeksepetiAdapter

    dolu = gzip.decompress((VERI / "yemeksepeti_starbucks_aqfc.html.gz").read_bytes())
    istenen = []

    def sahte_get(self, url, timeout=None):
        istenen.append(url)
        y = requests.Response()
        y.status_code = 200
        y._content = dolu if "yedek2" in url else b"<html><body>bos</body></html>"
        if "yedek" not in url:  # asıl şube: gömülü veri var ama boş (restoran bilgisi ve menü yok)
            y._content = b'<html><script>apollo:{"initialState":{}}</script></html>'
        y.encoding = "utf-8"
        return y
    monkeypatch.setattr(requests.Session, "get", sahte_get)
    ayar = {"cekim": {"playwright_yedek": False, "yemeksepeti_yedek_bekleme_sn": 0,
                      "yemeksepeti_yedek_subeler": {"aqfc": ["https://ys/yedek1", "https://ys/yedek2"]}}}
    a = YemeksepetiAdapter(ayar)
    asil = a._sayfa_cek(Sayfa("yemeksepeti__aqfc", "yemeksepeti", "https://ys/restaurant/aqfc/x", "aqfc"))
    assert asil.durum == SayfaDurumu.SAYFA_YOK
    istenen.clear()
    s = a.sayfa_cek(Sayfa("yemeksepeti__aqfc", "yemeksepeti", "https://ys/restaurant/aqfc/x", "aqfc"))
    assert s.durum == SayfaDurumu.BASARILI and any(o.ad == "Americano" for o in s.ogeler)
    assert istenen == ["https://ys/restaurant/aqfc/x", "https://ys/yedek1", "https://ys/yedek2"]
    assert s.sayfa_bilgisi["yedek_sube_url"] == "https://ys/yedek2" and "yedek şube" in s.notlar


def test_yedek_subesi_olmayan_sayfa_degismez(monkeypatch):
    from enflasyon.kaynaklar.temel import Sayfa
    from enflasyon.kaynaklar.yemeksepeti import YemeksepetiAdapter
    a = YemeksepetiAdapter({"cekim": {"yemeksepeti_yedek_subeler": {"aqfc": ["https://ys/yedek1"]}}})
    assert a.yedek_subeler(Sayfa("yemeksepeti__mdh3", "yemeksepeti", "https://ys/restaurant/mdh3/x", "mdh3")) == []
    assert a.yedek_subeler(Sayfa("yemeksepeti__aqfc", "yemeksepeti",
                                 "https://www.yemeksepeti.com/restaurant/aqfc/starbucks-coffee-aqfc", None)) == ["https://ys/yedek1"]
