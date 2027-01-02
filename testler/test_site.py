"""
İnternet sitesi (web/, Vercel) testleri: sayfalar, yönetici girişi, Excel ile ürün ve fiyat girişi,
yayımlama. Geçici SQLite veritabanıyla ve "internetteki kopya" kipinde (ENFLASYON_BULUT=1) çalışır;
proje dosyalarına yazılmaz, sitelere istek atılmaz.
"""
import io
from datetime import date
from pathlib import Path

import pandas as pd
import pytest
from sqlalchemy import insert, select

from enflasyon import veritabani as vt
from enflasyon import yetki
from enflasyon import yonetim as y
from enflasyon.katalog import ayarlari_oku, onbellek_temizle, urun_ili, urunleri_oku

PROJE = Path(__file__).resolve().parent.parent
SIFRE = "deneme-sifresi-123"
ONCEKI = date.fromordinal(date.today().toordinal() - 2)       # Excel'e yazılan geçmiş tarih


@pytest.fixture
def site(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from web import okur
    adres = f"sqlite:///{tmp_path / 'site.db'}"
    m = vt.baglan(adres)
    with m.begin() as b:                     # yayımlanmış bir hesaplama: İstanbul + tüm iller
        for il in ("istanbul", "tum"):
            for donem, deger in (("2026-W48", 100.0), ("2026-W49", 102.0)):
                for seviye, kod in (("genel", "GENEL"), ("alt_kategori", "market_gida"), ("grup", "Süt"),
                                    ("anket_kategorisi", "yemek")):
                    b.execute(insert(vt.endeks_degerleri).values(
                        hesaplama_id=1, il=il, seviye=seviye, kod=kod, donem=donem, endeks=deger, gozlem_sayisi=3,
                        hesaplama_zamani="2026-12-01T10:00:00+03:00", yontem_surumu="v2|raf_fiyati|test_dahil=0",
                        durum="baz" if donem == "2026-W48" else "hesaplandi"))
            # Aynı hesaplamada aylık endeks (dönem = ay): kira ve kırtasiye
            for donem, deger in (("2026-11", 100.0), ("2026-12", 101.5)):
                for seviye, kod in (("genel", "GENEL"), ("anket_kategorisi", "barinma"), ("alt_kategori", "kira"),
                                    ("grup", "Kira – Boğaziçi"), ("anket_kategorisi", "kirtasiye"),
                                    ("alt_kategori", "fotokopi"), ("grup", "Fotokopi")):
                    b.execute(insert(vt.endeks_degerleri).values(
                        hesaplama_id=1, il=il, seviye=seviye, kod=kod, donem=donem, endeks=deger, gozlem_sayisi=2,
                        hesaplama_zamani="2026-12-01T10:00:00+03:00", yontem_surumu="v3|raf_fiyati|test_dahil=0",
                        durum="baz" if donem == "2026-11" else "hesaplandi"))
    for ad, deger in {"ENFLASYON_DB_ADRES": adres, "ENFLASYON_OKUR_DB_ADRES": adres, "ENFLASYON_BULUT": "1",
                      "ENFLASYON_YONETICI_SIFRE_OZETI": yetki.ozet_uret(SIFRE)}.items():
        monkeypatch.setenv(ad, deger)
    monkeypatch.delenv("ENFLASYON_YONETICI_KAPALI", raising=False)
    from web.uygulama import _bildirim_sayisi
    _bildirim_sayisi.clear()
    okur.onbellegi_temizle()
    onbellek_temizle()
    from web.uygulama import app
    yield TestClient(app)
    okur.onbellegi_temizle()
    onbellek_temizle()


def _giris(c):
    r = c.post("/yonetici/giris", data={"sifre": SIFRE}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/yonetici/kilavuz"
    c.cookies.set("em_yonetici", r.cookies.get("em_yonetici"))
    return c


# --- Herkese açık sayfalar -------------------------------------------------------
@pytest.mark.parametrize("yol", ["/", "/?il=ankara", "/kira", "/disarida", "/market", "/market?il=izmir", "/kategoriler",
                                 "/barinma", "/kirtasiye", "/saglik", "/yemek", "/yemek?il=ankara", "/aylik", "/aylik-enflasyon", "/aylik-enflasyon?il=ankara", "/yontem", "/indir", "/indir/haftalik.csv"])
def test_okur_sayfalari_acilir(site, yol):
    r = site.get(yol)
    assert r.status_code == 200 and "Traceback" not in r.text


def test_genel_bakis_il_secici_ve_okunur_tarih(site):
    t = site.get("/").text
    for ad in ("Tüm iller", "İstanbul", "Ankara", "İzmir"):          # veri olmasa da her il seçilebilir
        assert f">{ad}</a>" in t
    assert "yalnız bu ilin verisi" not in t
    assert "102,00" in t and "30 Kas – 6 Ara 2026" in t and "23–29 Kasım 2026" in t
    assert "2026-W49" not in t.split("data-spec")[0]                  # metinde hafta kodu yok
    assert "Ankara için henüz yayımlanmış bir değer yok" in site.get("/?il=ankara").text


def test_eski_aylik_sekmesi_yeni_sayfaya_gider(site):
    assert 'href="/aylik"' not in site.get("/").text and "Aylık değişim" not in site.get("/").text
    r = site.get("/aylik?il=istanbul", follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "/aylik-enflasyon?il=istanbul"
    t = site.get("/aylik").text
    assert "Aralık 2026" in t and "Kasım 2026" in t


def test_aylik_enflasyon_haftalik_ve_aylik_birlesir(site):
    """Yemek +%2 (haftalık), barınma ve kırtasiye +%1,5 (aylık): tek rakam, paylarla."""
    w = ayarlari_oku(PROJE)["anket_kategorisi_agirliklari"]
    p = w["yemek"] + w["barinma"] + w["kirtasiye"]
    beklenen = (w["yemek"] * 2 + (w["barinma"] + w["kirtasiye"]) * 1.5) / p
    t = site.get("/aylik-enflasyon?il=istanbul").text
    assert f"▲ %{beklenen:.2f}".replace(".", ",") in t and "Aralık 2026" in t
    assert "Geçici rakam" in t and "Eksik veri: sağlık." in t       # sağlık verisi yok, ay bitmedi
    assert "hesaplanabilen bir ay yok" in site.get("/aylik-enflasyon?il=ankara").text


# --- Yönetici girişi -----------------------------------------------------------
def test_yonetici_sifre_ister(site):
    assert site.get("/yonetici/fiyat", follow_redirects=False).status_code == 303
    assert site.post("/yonetici/giris", data={"sifre": "yanlis-sifre"}).status_code == 401
    c = _giris(site)
    t = c.get("/yonetici/kilavuz").text
    assert "Kısa kullanma kılavuzu" in t and 'href="/yonetici/onay"' in t
    site.cookies.set("em_yonetici", "9999999999.sahte")
    assert site.get("/yonetici", follow_redirects=False).status_code == 303


def test_yonetici_kapaliysa_404(site, monkeypatch):
    monkeypatch.setenv("ENFLASYON_YONETICI_KAPALI", "1")
    assert site.get("/yonetici/giris").status_code == 404
    assert "Yönetici girişi" not in site.get("/").text


def test_oturum_cerezi():
    from web.oturum import cerez_gecerli, cerez_uret
    c = cerez_uret("ozet-a", simdi=1000)
    assert cerez_gecerli(c, "ozet-a", simdi=1001)
    assert not cerez_gecerli(c, "ozet-b", simdi=1001)                  # şifre değişti: oturum kapanır
    assert not cerez_gecerli(c, "ozet-a", simdi=1000 + 13 * 3600)       # süresi doldu


# --- Ürün ekleme (Excel) — sitede veritabanına yazılır -----------------------------
def _excel(df: pd.DataFrame) -> bytes:
    b = io.BytesIO()
    df.to_excel(b, index=False)
    return b.getvalue()


URUN_TABLOSU = pd.DataFrame([
    ["Ankara", "Migros (Kızılay)", "Pınar Süt 1 L", "Süt", "ml", "1000", "haftalık", "migros", "", ""],
    ["Ankara", "ODTÜ Kantini", "Çay (ince belli)", "Çay ve soğuk içecek", "porsiyon", "1", "haftalık", "", "12,5", ""],
], columns=y.SABLON_SUTUNLARI)


def test_excel_ile_urun_ekleme_veritabanina(site):
    c = _giris(site)
    r = c.post("/yonetici/urunler/excel", data={"ekleyen": "test"},
               files={"dosya": ("urunler.xlsx", _excel(URUN_TABLOSU), "application/octet-stream")})
    assert r.status_code == 200 and "2 ürün eklendi" in r.text, r.text[-2000:]
    katalog = {u["urun_id"]: u for u in urunleri_oku(PROJE, ayarlari_oku(PROJE))}
    sut = katalog["migros_kizilay__pinar_sut_1_l_ankara"]
    assert sut["il"] == "ankara" and sut["anket_kategorisi"] == "yemek" and sut["magaza"] == "migros"
    assert sut["_veritabaninda"] == "1" and sut["cekim_sikligi"] == "haftalik"
    assert katalog["odtu_kantini__cay_ince_belli_ankara"]["baz_fiyat_tl"] == "12.50"
    assert "migros_kizilay__pinar_sut_1_l_ankara" not in (PROJE / "config/katalog/market.csv").read_text(encoding="utf-8-sig")
    # Aynı tablo yeniden: kimlikler zaten var -> hiçbiri eklenmez
    r = c.post("/yonetici/urunler/excel", files={"dosya": ("urunler.xlsx", _excel(URUN_TABLOSU), "x")})
    assert "Hiçbir ürün eklenmedi" in r.text and "Satır 1" in r.text and "Satır 2" in r.text
    # Sitede eklenen ürün pasif yapılabilir
    r = c.post("/yonetici/urunler/aktiflik", data={"urun_id": "migros_kizilay__pinar_sut_1_l_ankara", "hedef": "pasif",
                                                     "neden": "deneme"})
    assert "pasif yapıldı" in r.text
    onbellek_temizle()
    katalog = {u["urun_id"]: u for u in urunleri_oku(PROJE, ayarlari_oku(PROJE))}
    assert katalog["migros_kizilay__pinar_sut_1_l_ankara"]["aktif"] == "hayır"


def test_hatali_satir_varsa_hicbiri_eklenmez(site):
    c = _giris(site)
    tablo = URUN_TABLOSU.copy()
    tablo.loc[1, "grup"] = "Olmayan grup"
    tablo.loc[0, "il"] = "Bursa"
    onbellek_temizle()
    once = {u["urun_id"] for u in urunleri_oku(PROJE, ayarlari_oku(PROJE))}
    r = c.post("/yonetici/urunler/excel", files={"dosya": ("u.xlsx", _excel(tablo), "x")})
    assert "Satır 1: Geçersiz il" in r.text and "Satır 2: &#39;Olmayan grup&#39; grubu tanımlı değil" in r.text
    onbellek_temizle()
    assert {u["urun_id"] for u in urunleri_oku(PROJE, ayarlari_oku(PROJE))} == once  # hiçbiri eklenmedi


def test_urun_sablonu_geri_yuklenebilir(site):
    c = _giris(site)
    sablon = c.get("/yonetici/urunler/sablon.xlsx").content
    satirlar = y.urun_tablosu_oku(sablon, "sablon.xlsx")
    assert len(satirlar) == 3 and satirlar[0]["il"] == "Ankara" and satirlar[2]["cekim_sikligi"] == "aylık"


def test_tek_urun_ekleme_sitede(site):
    c = _giris(site)
    r = c.post("/yonetici/urunler/ekle", data={"il": "izmir", "marka_isletme": "Ege Ü. Yemekhanesi",
                                               "urun": "Öğle yemeği", "grup": "Yemekhane", "birim_turu": "porsiyon",
                                               "birim_miktar": "1", "cekim_sikligi": "haftalik"})
    assert "Eklendi: ege_u_yemekhanesi__ogle_yemegi_izmir" in r.text


def test_grup_listesi_kategori_basliklariyla(site):
    """Ürün ekleme formunda gruplar kategori / alt kategori başlıkları altında; kırtasiye ve sağlık listede."""
    sayfa = _giris(site).get("/yonetici/urunler").text
    assert '<optgroup label="Kırtasiye › Yazı gereçleri"><option>Yazı gereçleri</option></optgroup>' in sayfa
    assert '<optgroup label="Kırtasiye › Fotokopi"><option>Fotokopi</option></optgroup>' in sayfa
    assert ('<optgroup label="Sağlık › Kişisel bakım"><option>Şampuan / diş macunu</option>'
            '<option>Ped / hijyen</option><option>Sabun</option></optgroup>') in sayfa
    assert ('<optgroup label="Sağlık › Temizlik"><option>Deterjan / tuvalet kağıdı</option>'
            '<option>Bulaşık deterjanı</option><option>Çamaşır suyu</option></optgroup>') in sayfa
    assert sayfa.index('label="Yemek › Dışarıda yeme-içme"') < sayfa.index('label="Yemek › Market gıda"')


def test_kirtasiye_ve_saglik_urunu_eklenir(site):
    """Yeni kırtasiye alt grubuna ve sağlık (ped) grubuna sitede ürün eklenebilir."""
    c = _giris(site)
    # Ped grubu market ürünü (katalogda market satırları var): mağaza seçilmeli
    for grup, urun, marka, magaza in (("Yazı gereçleri", "Kurşun kalem", "Deneme Kırtasiye", ""),
                                      ("Ped / hijyen", "Hijyenik ped (10'lu)", "BİM", "bim")):
        r = c.post("/yonetici/urunler/ekle", data={"il": "ankara", "marka_isletme": marka, "urun": urun,
                                                   "grup": grup, "birim_turu": "adet", "birim_miktar": "1",
                                                   "cekim_sikligi": "aylik", "magaza": magaza})
        assert "Eklendi:" in r.text, r.text[-400:]


# --- Fiyat girişi ---------------------------------------------------------------
def _ankara_urunleri(c):
    c.post("/yonetici/urunler/excel", files={"dosya": ("u.xlsx", _excel(URUN_TABLOSU), "x")})


def test_tek_fiyat_girisi_ve_kanit_veritabaninda(site):
    c = _giris(site)
    _ankara_urunleri(c)
    r = c.post("/yonetici/fiyat", data={"urun_id": "odtu_kantini__cay_ince_belli_ankara", "tarih": date.today().isoformat(),
                                        "raf": "13,00", "kisi": "Ayşe", "il": "ankara"},
               files={"belge": ("raf.jpg", b"\xff\xd8sahte-foto", "image/jpeg")})
    assert "Kaydedildi" in r.text, r.text[-1500:]
    with vt.baglan(vt.veritabani_adresi(PROJE, ayarlari_oku(PROJE))).connect() as b:
        g = b.execute(select(vt.fiyat_gozlemleri).where(
            vt.fiyat_gozlemleri.c.urun_id == "odtu_kantini__cay_ince_belli_ankara")
            .where(vt.fiyat_gozlemleri.c.veri_kaynagi == "manuel")).mappings().one()
        assert float(g["raf_fiyati"]) == 13.0 and g["belge"].startswith("db:belgeler/")
        assert b.execute(select(vt.belgeler.c.icerik)).scalar() == b"\xff\xd8sahte-foto"


def test_excel_ile_toplu_fiyat_girisi(site):
    c = _giris(site)
    _ankara_urunleri(c)
    sablon = pd.read_excel(io.BytesIO(c.get("/yonetici/fiyat/sablon.xlsx?il=ankara").content), dtype=object)
    assert set(sablon["ürün kodu"]) >= {"migros_kizilay__pinar_sut_1_l_ankara", "odtu_kantini__cay_ince_belli_ankara"}
    assert all(sablon["il"].isin(["Ankara", "Tüm iller"]))
    sablon.loc[sablon["ürün kodu"] == "migros_kizilay__pinar_sut_1_l_ankara", "ödenen fiyat"] = "42,50"
    sablon.loc[sablon["ürün kodu"] == "odtu_kantini__cay_ince_belli_ankara", ["ödenen fiyat", "tarih"]] = ["14", ONCEKI.strftime("%d.%m.%Y")]
    r = c.post("/yonetici/fiyat/toplu", data={"tarih": date.today().isoformat(), "kisi": "Ali",
                                              "baglanti": "https://ornek.com/fiyat", "il": "ankara"},
               files={"dosya": ("fiyat.xlsx", _excel(sablon), "x")})
    assert "2 fiyat kaydedildi" in r.text, r.text[-2500:]
    with vt.baglan(vt.veritabani_adresi(PROJE, ayarlari_oku(PROJE))).connect() as b:
        g = {r_["urun_id"]: r_ for r_ in b.execute(select(vt.fiyat_gozlemleri).where(
            vt.fiyat_gozlemleri.c.veri_kaynagi == "manuel")).mappings()}
    assert float(g["migros_kizilay__pinar_sut_1_l_ankara"]["raf_fiyati"]) == 42.5
    assert g["migros_kizilay__pinar_sut_1_l_ankara"]["durum"] == "gecerli"            # şablondaki "1000 ml" = katalog miktarı
    assert g["odtu_kantini__cay_ince_belli_ankara"]["gozlem_tarihi"] == ONCEKI.isoformat()
    assert g["migros_kizilay__pinar_sut_1_l_ankara"]["giren_kisi"] == "Ali"


def test_otomatik_urun_elle_girilebilir(site):
    """Otomatik çekilen ürünler de (Migros, Popeyes…) giriş ekranında ve şablondadır; çekim kaçırınca elle girilir."""
    c = _giris(site)
    otomatik = next(u for u in y.fiyat_girilebilecek_urunler(PROJE) if not u["elle"])
    uid, il = otomatik["urun_id"], urun_ili(otomatik)
    sayfa = c.get(f"/yonetici/fiyat?il={il}").text
    assert f'value="{uid}"' in sayfa and 'id="urun_ara"' in sayfa and 'id="urun_isletme"' in sayfa
    sablon = pd.read_excel(io.BytesIO(c.get(f"/yonetici/fiyat/sablon.xlsx?il={il}").content), dtype=object)
    assert sablon.set_index("ürün kodu").loc[uid, "toplama"] == "otomatik"
    assert "elle" in set(sablon["toplama"])
    sablon.loc[sablon["ürün kodu"] == uid, "ödenen fiyat"] = "50"
    r = c.post("/yonetici/fiyat/toplu", data={"tarih": date.today().isoformat(), "kisi": "Ali", "il": il,
                                              "baglanti": "https://ornek.com/fiyat"},
               files={"dosya": ("fiyat.xlsx", _excel(sablon), "x")})
    assert "1 fiyat kaydedildi" in r.text or "1/1" in r.text, r.text[-2500:]


def test_toplu_fiyat_hatali_satir_raporlanir(site):
    c = _giris(site)
    tablo = pd.DataFrame([["olmayan__urun", "", "", "", "", "", "", "10", "", "X", "kanıt", ""]],
                         columns=y.FIYAT_SABLON_SUTUNLARI)
    r = c.post("/yonetici/fiyat/toplu", data={"tarih": date.today().isoformat()},
               files={"dosya": ("f.xlsx", _excel(tablo), "x")})
    assert "0/1 satır kaydedildi" in r.text and "Katalogda böyle bir ürün yok" in r.text


# --- Eksik veri ve yayımlama --------------------------------------------------------
def test_eksik_veri_ve_yayimla(site):
    c = _giris(site)
    # Gerçek katalogdaki öteki Ankara ürünleri de "bugün eklendi" sayılsın (canlıda ilk çekimde
    # urunler tablosuna eklenme zamanıyla yazılırlar); test yalnız bu testin ürünlerine baksın.
    ayar = ayarlari_oku(PROJE)
    vt.katalogu_esitle(vt.proje_motoru(PROJE, ayar), urunleri_oku(PROJE, ayar))
    _ankara_urunleri(c)
    t = c.get("/yonetici/eksik?il=ankara&manuel=1").text
    assert "Pınar Süt 1 L" in t and "Bu hafta · " in t
    assert "Haftalara ve kategorilere göre" in t  # hafta × kategori tablosu
    t = c.get("/yonetici/eksik?il=ankara&kategori=yemek&grup=Süt").text
    assert "Pınar Süt 1 L" in t and "Çay (ince belli)" not in t
    t = c.get("/yonetici/eksik?il=ankara&kategori=yemek&grup=Çay ve soğuk içecek").text
    assert "Çay (ince belli)" in t and "Pınar Süt 1 L" not in t
    t = c.get("/yonetici/eksik?il=ankara&kategori=ulasim").text
    assert "Pınar Süt 1 L" not in t and "eksik veri yok" in t
    # Bugün eklenen ürün, eklenmeden önceki haftalarda eksik (ve toplam) sayılmaz
    from datetime import timedelta

    from enflasyon.endeks import hafta_kodu
    gecen = hafta_kodu(date.today() - timedelta(weeks=1))
    # (grup süzgeci: gerçek katalogdaki öteki Ankara ürünleri bu testin konusu değil)
    t = c.get(f"/yonetici/eksik?il=ankara&kategori=yemek&grup=Süt&hafta={gecen}").text
    assert "Pınar Süt 1 L" not in t and "eksik veri yok" in t
    assert "/ 2" not in t and "—</a>" in t  # o haftalarda izlenen ürün yok: hücreler "—"
    t = c.get("/yonetici/yayimla").text
    assert "Endeksi hesapla ve yayımla" in t
    r = c.post("/yonetici/yayimla")
    assert r.status_code == 200 and "Yayımlandı: hesaplama no 2" in r.text
    assert c.get("/yonetici/excel").status_code == 200


def test_sorun_bildir(site):
    assert site.post("/yonetici/bildirimler", data={"mesaj": "x", "bildiren": "y"},
                     follow_redirects=False).status_code == 303                       # giriş ister
    assert "Sorun bildir" not in site.get("/").text
    c = _giris(site)
    for yol in ("kilavuz", "fiyat", "urunler", "eksik", "onay", "bildirimler"):
        assert 'id="bildir-ac"' in c.get(f"/yonetici/{yol}").text
    r = c.post("/yonetici/bildirimler", data={"mesaj": " ", "bildiren": "Berat", "arka": "1"})
    assert r.status_code == 400 and r.json()["hata"] == "Sorunu yazın."
    assert c.post("/yonetici/bildirimler", data={"mesaj": "a", "bildiren": ""}).status_code == 400
    r = c.post("/yonetici/bildirimler", data={"mesaj": "<b>Ürün</b> yok", "bildiren": "Berat", "arka": "1",
                                              "adres": "/yonetici/eksik?il=ankara"})
    assert r.json() == {"tamam": True}
    c.post("/yonetici/bildirimler", data={"mesaj": "ikinci", "bildiren": "Elay", "adres": "https://kotu.example"})
    t = c.get("/yonetici/bildirimler").text
    assert "&lt;b&gt;Ürün&lt;/b&gt; yok" in t and 'href="/yonetici/eksik?il=ankara">Eksik veri</a>' in t
    assert "kotu.example" not in t and "Bildirimler (2)" in t
    t = c.post("/yonetici/bildirimler/durum", data={"bildirim_id": 1, "cozuldu": "1"}).text
    assert "Bildirimler (1)" in t and "Çözülenler (1)" in t
    assert "Bildirimler (2)" in c.post("/yonetici/bildirimler/durum", data={"bildirim_id": 1, "cozuldu": "0"}).text
    assert c.post("/yonetici/bildirimler/durum", data={"bildirim_id": 99, "cozuldu": "1"}).status_code == 400


def test_yemeksepeti_subesi_otomatik_cekime_girer(site):
    """Ürün Excel'indeki bağlantı bir Yemeksepeti şube sayfasıysa ürün otomatik çekilecek ürün olur
    ve haftalık çekimin sayfa listesine girer."""
    from enflasyon.cekim import sayfalari_olustur
    c = _giris(site)
    tablo = pd.DataFrame([["Ankara", "Deneme Burger", "Benim İkilim", "Burger", "porsiyon", "1", "haftalık",
                           "https://www.yemeksepeti.com/restaurant/zz9k/deneme-burger-zz9k", "Benim İkilim Menü"],
                          ["Ankara", "Deneme Tavuk", "Tavuk Menü", "Tavuk", "porsiyon", "1", "haftalık",
                           "https://tgoyemek.com/restoranlar/987654", ""]],
                         columns=["il", "işletme / market", "ürün", "grup", "birim", "miktar", "sıklık", "bağlantı",
                                  "menü adı"])
    r = c.post("/yonetici/urunler/excel", files={"dosya": ("u.xlsx", _excel(tablo), "x")})
    assert "2 ürün eklendi" in r.text, r.text[-1500:]
    onbellek_temizle()
    k = {u["urun_id"]: u for u in urunleri_oku(PROJE, ayarlari_oku(PROJE))}
    bk, pp = k["deneme_burger__benim_ikilim_ankara"], k["deneme_tavuk__tavuk_menu_ankara"]
    assert (bk["platform"], bk["sube_kodu"], bk["veri_girisi"], bk["menu_adi"]) == \
        ("yemeksepeti", "zz9k", "otomatik", "Benim İkilim Menü")
    assert (pp["platform"], pp["sube_kodu"], pp["menu_adi"]) == ("trendyol_go", "987654", "Tavuk Menü")
    assert {"yemeksepeti__zz9k", "trendyol_go__987654"} <= set(sayfalari_olustur([bk, pp]))


def test_barinma_sayfasi_aylik_endeksten(monkeypatch):
    """Barınma (yalnız kira) ayda bir toplanır: sayfası aylık endeksten çizilir (eksen: ay), haftalık
    endekste barınma yoktur."""
    from web import okur as w
    def satirlar(donemler, kodlar):
        return pd.DataFrame([{"il": "istanbul", "seviye": seviye, "kod": kod, "donem": h, "endeks": k,
                              "gozlem_sayisi": 1, "durum": "hesaplandi", "hesaplama_zamani": "2026-12-01T12:00"}
                             for h, k in donemler for seviye, kod in kodlar])
    haftalik = satirlar([("2026-W48", 100.0), ("2026-W49", 101.0)], [("genel", "GENEL"), ("anket_kategorisi", "yemek")])
    aylik = satirlar([("2026-11", 100.0), ("2026-12", 102.0)],
                     [("genel", "GENEL"), ("anket_kategorisi", "barinma"), ("alt_kategori", "kira"),
                      ("grup", "Kira – Boğaziçi")])
    monkeypatch.setattr(w, "_yayimlanan", lambda: (1, haftalik, aylik))
    monkeypatch.setattr(w, "_gruplar_csv", lambda: [
        {"grup": "Kira – Boğaziçi", "alt_kategori": "kira", "anket_kategorisi": "barinma"},
        {"grup": "Yurt (devlet)", "alt_kategori": "yurt", "anket_kategorisi": "barinma"}])
    s = w.kategoriler("istanbul", "barinma", [])
    assert s["aylik_kat"] and s["gruplar"] == ["Kira – Boğaziçi"] and s["aylik_altlar"] == []
    assert '"Ay"' in s["kategori_grafik"] and "Kas 2026" in s["kategori_grafik"]
    assert s["tablo"][0]["grup"] == "Kira – Boğaziçi" and s["son_donem"] == "Aralık 2026"


def test_genel_bakis_haftalik_ve_aylik_kartlar(site):
    """Haftalık kartlarda haftalık ve aylık (ay başından) değişim; barınma ve kırtasiye yalnız aylık, notlu."""
    t = site.get("/?il=istanbul").text
    assert "Haftalık endeks" in t and "bu hafta" in t and "bu ay (Aralık)" in t
    assert "Aylık endeks" in t and "Barınma" in t and "Kırtasiye" in t
    assert "Veriler aylık çekilir (kira)" in t and "Veriler aylık çekilir (ayın ilk ve son haftası)" in t
    assert "Aralık ayında toplam" in t


def test_tema_dugmesi_ve_sayi_basliklari(site):
    t = site.get("/aylik").text
    assert "temaDegistir()" in t and "[data-tema=koyu]" in t
    assert '<th class="s">aylık %</th>' in t and "Aylık" in t


def test_onay_bekleyenler_sayfasi(site):
    """Menüde bulunan adı belirsiz ürün listelenir; internetteki kopyada da onaylanabilir."""
    from decimal import Decimal
    c = _giris(site)
    adres = vt.veritabani_adresi(PROJE, ayarlari_oku(PROJE))
    m = vt.baglan(adres)
    vt.katalogu_esitle(m, urunleri_oku(PROJE, ayarlari_oku(PROJE)))
    uid = "starbucks__filtre_kahve_coffee_of_the_week_sicak"
    with m.begin() as b:
        gid = b.execute(insert(vt.fiyat_gozlemleri).values(
            urun_id=uid, gozlem_tarihi=date.today().isoformat(), donem="x", veri_kaynagi="otomatik",
            durum="kontrol_edilmeli", raf_fiyati=Decimal("190"), normal_fiyat=Decimal("190"), indirimli=0,
            bulunan_ad="Freshly Brewed Coffee - Coffee of The Week", eslesme_skoru=100,
            kayit_zamani=vt.simdi())).inserted_primary_key[0]
    t = c.get("/yonetici").text
    assert "/yonetici/onay" in t and "Onay bekleyenler" in t
    t = c.get("/yonetici/onay").text
    assert "Freshly Brewed Coffee - Coffee of The Week" in t and f'value="{gid}"' in t
    r = c.post("/yonetici/onay", data={"gozlem_id": str(gid), "kisi": "Ayşe"})
    assert r.status_code == 200 and "onaylandı" in r.text and "haftalık çekimin başında" in r.text
    assert "Onay bekleyen eşleşme yok" in r.text
    with m.connect() as b:
        g = vt.fiyat_gozlemleri
        assert b.execute(select(g.c.durum).where(g.c.gozlem_id == gid)).scalar() == "gecerli"
    assert "seçilmedi" in c.post("/yonetici/onay", data={}).text


def test_kenar_menusu_ve_kategori_sayfalari(site):
    t = site.get("/").text
    sira = [t.index(f'href="{y}') for y in ("/barinma", "/kirtasiye", "/saglik", "/yemek", "/aylik-enflasyon", "/indir", "/yontem")]
    assert sira == sorted(sira)                        # menü sırası; Yöntem en sonda
    assert 'href="/kira' not in t.split("</nav>")[0] and "Kategoriler ve gruplar" not in t
    t = site.get("/yemek?il=istanbul").text
    assert "<h1>Yemek</h1>" in t and 'href="/saglik?il=istanbul"' in t


def test_kategori_sayfasinda_her_ilde_ayni_alt_kategoriler(monkeypatch):
    """İstanbul'da verisi olan bir alt kategori Ankara'da yoksa da aynı renk/sırayla listelenir."""
    from web import okur as w
    satirlar = []
    for il, altlar in (("istanbul", ["disarida_yeme_icme", "market_gida"]), ("ankara", ["disarida_yeme_icme"])):
        for h in ("2026-W48", "2026-W49"):
            for seviye, kod in [("genel", "GENEL"), ("anket_kategorisi", "yemek"),
                                *[("alt_kategori", a) for a in altlar]]:
                satirlar.append({"il": il, "seviye": seviye, "kod": kod, "donem": h, "endeks": 100.0,
                                 "gozlem_sayisi": 1, "durum": "hesaplandi", "hesaplama_zamani": "2026-12-01T12:00"})
    df = pd.DataFrame(satirlar)
    monkeypatch.setattr(w, "yayimlanan", lambda: (1, df))
    ist, ank = w.kategoriler("istanbul", "yemek", []), w.kategoriler("ankara", "yemek", [])
    assert ist["veri_yok_altlar"] == [] and ank["veri_yok_altlar"] == ["Market gıda"]
    import json
    alan = lambda s: json.loads(s["kategori_grafik"])["layer"][0]["encoding"]["color"]["scale"]
    assert alan(ist) == alan(ank) and "Market gıda" in alan(ank)["domain"]
