"""
Yönetim ekranının arkasındaki işlemlerin testleri.
Gerçek kataloğa ve veritabanına DOKUNMAZ: her test projenin geçici bir
kopyasında (config/ + boş veritabanı) çalışır.
"""
import shutil
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select

from enflasyon import veritabani as vt
from enflasyon import yonetim as y
from enflasyon.katalog import ayarlari_oku, urunleri_oku

PROJE = Path(__file__).resolve().parent.parent
BUGUN = date.today()


@pytest.fixture
def proje(tmp_path):
    shutil.copytree(PROJE / "config", tmp_path / "config")
    (tmp_path / "veri").mkdir()
    # örnek manuel ürünü aktif yap (katalogda pasif duruyor)
    y.aktiflik_degistir(tmp_path, "kampus_kantini__cay_ince_belli", True, "test")
    return tmp_path


def _gozlemler(proje, urun_id):
    with vt.proje_motoru(proje, ayarlari_oku(proje)).connect() as bag:
        g = vt.fiyat_gozlemleri
        return bag.execute(select(g).where(g.c.urun_id == urun_id).order_by(g.c.gozlem_id)).mappings().all()


def test_sayi_turkce_ondalik():
    assert y.sayi("12,50", "x") == Decimal("12.50")
    assert y.sayi("1.299,90 TL", "x") == Decimal("1299.90")
    with pytest.raises(y.GirisHatasi):
        y.sayi("on iki", "x")


def test_manuel_giris_kaydedilir(proje):
    r = y.manuel_gozlem_ekle(proje, "kampus_kantini__cay_ince_belli", BUGUN, "15,00",
                             giren_kisi="Ayşe", belge="foto.jpg")
    assert r["durum"] == "gecerli"
    g = [x for x in _gozlemler(proje, "kampus_kantini__cay_ince_belli") if x["veri_kaynagi"] == "manuel"][0]
    assert Decimal(str(g["raf_fiyati"])) == Decimal("15.00") and g["giren_kisi"] == "Ayşe"
    assert g["birim_fiyat_birimi"] == "TL/porsiyon" and g["indirimli"] == 0


@pytest.mark.parametrize("ek,mesaj", [
    ({"belge": ""}, "Kanıt zorunlu"),
    ({"giren_kisi": ""}, "Giren kişi"),
    ({"normal_fiyat": "10"}, "küçük olamaz"),
    ({"raf_fiyati": "0"}, "sıfırdan büyük"),
])
def test_manuel_giris_kontrolleri(proje, ek, mesaj):
    arg = dict(raf_fiyati="15", giren_kisi="Ayşe", belge="foto.jpg")
    arg.update(ek)
    with pytest.raises(y.GirisHatasi, match=mesaj):
        y.manuel_gozlem_ekle(proje, "kampus_kantini__cay_ince_belli", BUGUN, **arg)


def test_ileri_tarih_ve_pasif_urun_reddedilir(proje):
    with pytest.raises(y.GirisHatasi, match="ileri"):
        y.manuel_gozlem_ekle(proje, "kampus_kantini__cay_ince_belli", BUGUN + timedelta(days=1), "15",
                             giren_kisi="A", belge="b")
    with pytest.raises(y.GirisHatasi, match="pasif"):
        y.manuel_gozlem_ekle(proje, "kampus_kantini__su_0_5_l", BUGUN, "15", giren_kisi="A", belge="b")


def test_ayni_gun_ikinci_giris_ve_duzeltme(proje):
    u = "kampus_kantini__cay_ince_belli"
    y.manuel_gozlem_ekle(proje, u, BUGUN, "15", giren_kisi="A", belge="b")
    with pytest.raises(y.GirisHatasi, match="zaten"):
        y.manuel_gozlem_ekle(proje, u, BUGUN, "16", giren_kisi="A", belge="b")
    y.manuel_gozlem_ekle(proje, u, BUGUN, "16", giren_kisi="A", belge="b", uzerine_yaz=True)
    gecerli = [x for x in _gozlemler(proje, u) if x["veri_kaynagi"] == "manuel" and not x["gecersiz"]]
    assert len(gecerli) == 1 and Decimal(str(gecerli[0]["raf_fiyati"])) == Decimal("16.00")


def test_indirim_miktar_ve_buyuk_degisim(proje):
    u = "kampus_kantini__cay_ince_belli"
    y.manuel_gozlem_ekle(proje, u, BUGUN - timedelta(days=7), "15", giren_kisi="A", belge="b")
    # %100 artış -> kontrol edilmeli
    assert y.manuel_gozlem_ekle(proje, u, BUGUN, "30", giren_kisi="A", belge="b")["durum"] == "kontrol_edilmeli"
    # indirimli giriş
    r = y.manuel_gozlem_ekle(proje, u, BUGUN - timedelta(days=1), "14", normal_fiyat="15",
                             giren_kisi="A", belge="b")
    assert r["durum"] == "gecerli"
    # farklı miktar -> ürün değişti
    r = y.manuel_gozlem_ekle(proje, u, BUGUN - timedelta(days=2), "15", miktar="2", giren_kisi="A", belge="b")
    assert r["durum"] == "urun_degisti"


def test_csv_yukleme_turkce_excel(proje):
    metin = ("urun_id;gozlem_tarihi;raf_fiyati;normal_fiyat;indirimli;miktar;giren_kisi;belge;notlar\n"
             f"kampus_kantini__cay_ince_belli;{BUGUN};15,50;;hayır;;Ayşe;foto.jpg;\n"
             f"yok__boyle_urun;{BUGUN};10;;;;Ayşe;foto.jpg;\n"
             "kampus_kantini__cay_ince_belli;24.11.2026;15;;;;Ayşe;foto.jpg;\n")
    s = y.manuel_csv_yukle(proje, metin.encode("utf-8"))
    assert [r["sonuc"] for r in s] == ["gecerli", "HATA", "HATA"]


def test_belge_kaydi(proje):
    yol = y.belge_kaydet(proje, "fis.JPG", b"x", "kampus_kantini__cay_ince_belli", BUGUN)
    assert (proje / yol).read_bytes() == b"x" and yol.endswith(".jpg")
    with pytest.raises(y.GirisHatasi):
        y.belge_kaydet(proje, "virus.exe", b"x", "a__b", BUGUN)


def test_grup_agirliklari(proje):
    # market dışı grup: kantin çayı + su (ikisini de aktif yap)
    from testler.test_iller import _il_disi_satirlari_sil
    _il_disi_satirlari_sil(proje, "config/katalog/yeme_icme_manuel.csv")   # gruptaki Ankara/İzmir kafeleri
    y.aktiflik_degistir(proje, "kampus_kantini__su_0_5_l", True, "test")
    g = "Çay ve soğuk içecek"
    y.grup_agirliklarini_kaydet(proje, g, {"kampus_kantini__cay_ince_belli": "0,7", "kampus_kantini__su_0_5_l": "0.3"})
    ag = {u["urun_id"]: u["agirlik"] for u in y.grup_agirliklari(proje, g)}
    assert ag["kampus_kantini__cay_ince_belli"] == "0.7"
    with pytest.raises(y.GirisHatasi, match="toplamı"):
        y.grup_agirliklarini_kaydet(proje, g, {"kampus_kantini__cay_ince_belli": "0.7", "kampus_kantini__su_0_5_l": "0.4"})
    assert {u["urun_id"]: u["agirlik"] for u in y.grup_agirliklari(proje, g)}["kampus_kantini__su_0_5_l"] == "0.3"
    # market grubunda ürün bazında ağırlık girilemez
    with pytest.raises(y.GirisHatasi, match="market grubu"):
        y.grup_agirliklarini_kaydet(proje, "Makarna", {"migros__filiz_spagetti_500_g": "1"})


def test_magaza_tablosu_ve_turetilen_agirliklar(proje):
    from enflasyon.agirliklar import kapsama_orani, urun_agirliklari
    tablo = {s["grup"]: s for s in y.magaza_tablosu(proje)}
    assert tablo["Makarna"]["bim"] == 0.35 and tablo["Ekmek"]["sok"] == 0.37
    ag = urun_agirliklari(proje)
    # Makarna: ŞOK %25 (1 ürün), Migros %5 (1 ürün)
    assert ag["sok__filiz_spagetti_500_g"] == Decimal("0.25")
    assert ag["migros__filiz_spagetti_500_g"] == Decimal("0.05")
    # katalogda BİM ve A101 için manuel satır var -> katalog kapsaması %100;
    # otomatik çekilen yalnızca ŞOK (%25) + Migros (%5)
    assert kapsama_orani(proje)["Makarna"] == Decimal("1.000")
    assert kapsama_orani(proje, sadece_otomatik=True)["Makarna"] == Decimal("0.300")
    # yüzde ile kaydetme
    satirlar = y.magaza_tablosu(proje)
    for s in satirlar:
        if s["grup"] == "Makarna":
            s.update(bim=30, a101=30, sok=30, migros=10, carrefoursa=0)
    y.magaza_tablosunu_kaydet(proje, satirlar)
    assert urun_agirliklari(proje)["migros__filiz_spagetti_500_g"] == Decimal("0.1")
    # toplamı %100 olmayan satır reddedilir, dosya değişmez
    for s in satirlar:
        if s["grup"] == "Makarna":
            s.update(bim=50)
    with pytest.raises(y.GirisHatasi, match="%100"):
        y.magaza_tablosunu_kaydet(proje, satirlar)
    assert {s["grup"]: s for s in y.magaza_tablosu(proje)}["Makarna"]["bim"] == 0.30
    # olmayan grup ve varsayılan satırın silinmesi reddedilir
    with pytest.raises(y.GirisHatasi, match="grup yok"):
        y.magaza_tablosunu_kaydet(proje, y.magaza_tablosu(proje) + [{"grup": "Uydurma", "bim": 1}])
    with pytest.raises(y.GirisHatasi, match="silinemez"):
        y.magaza_tablosunu_kaydet(proje, [s for s in y.magaza_tablosu(proje) if s["grup"] != "(varsayılan)"])


def test_market_urununde_magaza_zorunlu(proje):
    from enflasyon.katalog import kontrol_et
    p = proje / "config/katalog/market.csv"
    p.write_text(p.read_text(encoding="utf-8-sig").replace(",migros,migros,", ",migros,,"), encoding="utf-8-sig")
    assert any("magaza" in str(b) and b.seviye == "HATA" for b in kontrol_et(proje, sessiz=True))


def test_kategori_agirliklari_yorumlar_korunur(proje):
    anket, alt = y.kategori_agirliklari(proje)
    anket["yemek"], anket["barinma"] = anket["barinma"], anket["yemek"]  # toplam değişmez
    y.kategori_agirliklarini_kaydet(proje, anket, alt)
    metin = (proje / "config/ayarlar.yaml").read_text(encoding="utf-8")
    assert "# Bu dosyayı herhangi bir metin düzenleyiciyle" in metin
    assert y.kategori_agirliklari(proje)[0]["yemek"] == anket["yemek"]
    anket["yemek"] = 0.9
    with pytest.raises(y.GirisHatasi, match="toplamı"):
        y.kategori_agirliklarini_kaydet(proje, anket, alt)


def test_urun_ekle_ve_geri_alma(proje):
    simit = {"marka_isletme": "Kampüs Simitçisi", "urun": "Susamlı Simit", "il": "istanbul",
             "anket_kategorisi": "yemek", "grup": "Fırın/kahvaltı", "birim_turu": "adet", "birim_miktar": "1",
             "cekim_sikligi": "haftalik"}
    uid = y.urun_ekle(proje, "config/katalog/yeme_icme_manuel.csv", simit)
    assert uid == "kampus_simitcisi__susamli_simit"
    assert any(u["urun_id"] == uid for u in y.manuel_girilecek_urunler(proje))
    with pytest.raises(y.GirisHatasi, match="zaten var"):
        y.urun_ekle(proje, "config/katalog/yeme_icme_manuel.csv", simit)
    # Aynı ürün Ankara'da: kimliğin sonuna il eklenir, çakışmaz; katalogda ili ankara
    uid_ank = y.urun_ekle(proje, "config/katalog/yeme_icme_manuel.csv", {**simit, "il": "ankara"})
    assert uid_ank == "kampus_simitcisi__susamli_simit_ankara"
    assert {u["urun_id"]: u["il"] for u in urunleri_oku(proje, ayarlari_oku(proje))}[uid_ank] == "ankara"
    with pytest.raises(y.GirisHatasi, match="il"):
        y.urun_ekle(proje, "config/katalog/yeme_icme_manuel.csv", {**simit, "il": "", "urun": "Simit 2"})
    with pytest.raises(y.GirisHatasi, match="Geçersiz il"):
        y.urun_ekle(proje, "config/katalog/yeme_icme_manuel.csv", {**simit, "il": "bursa", "urun": "Simit 3"})
    # gruplar.csv'de olmayan grup -> katalog kontrolü hata verir, dosya eski haline döner
    with pytest.raises(y.GirisHatasi, match="kontrolü hata"):
        y.urun_ekle(proje, "config/katalog/yeme_icme_manuel.csv", {
            "marka_isletme": "X", "urun": "Y", "il": "istanbul", "anket_kategorisi": "yemek",
            "grup": "Olmayan Grup", "birim_turu": "adet", "birim_miktar": "1", "cekim_sikligi": "haftalik"})
    assert not any(u["urun_id"] == "x__y" for u in urunleri_oku(proje, ayarlari_oku(proje)))


# ---------------------------------------------------------------------------
# İnternetteki (Vercel) yönetici kopyası: ENFLASYON_BULUT=1
# ---------------------------------------------------------------------------
def test_bulut_modunda_kanit_veritabanina_kaydedilir(proje, monkeypatch):
    monkeypatch.setenv(y.BULUT_DEGISKENI, "1")
    icerik = b"\xff\xd8\xff sahte jpeg"
    belge = y.belge_kaydet(proje, "fis.JPG", icerik, "kampus_kantini__cay_ince_belli", BUGUN)
    assert belge.startswith(y.DB_BELGE_ONEKI)
    assert not (proje / "veri/belgeler").exists()          # diske hiçbir şey yazılmadı
    ad, geri = y.belge_getir(proje, belge)
    assert geri == icerik and ad == "kampus_kantini__cay_ince_belli.jpg"
    r = y.manuel_gozlem_ekle(proje, "kampus_kantini__cay_ince_belli", BUGUN, "15,50", giren_kisi="test",
                             belge=belge)
    assert r["durum"] in ("gecerli", "kontrol_edilmeli")
    assert y.son_manuel_girisler(proje)[0]["belge"] == belge


def test_bilgisayarda_kanit_diske_yazilir(proje, monkeypatch):
    monkeypatch.delenv(y.BULUT_DEGISKENI, raising=False)
    assert not y.bulut_modu(proje)
    assert y.belge_kaydet(proje, "fis.png", b"x", "a__b", BUGUN).startswith("veri/belgeler/")


def test_buyuk_kanit_reddedilir(proje):
    with pytest.raises(y.GirisHatasi, match="10 MB"):
        y.belge_kaydet(proje, "fis.jpg", b"x" * (y.BELGE_EN_BUYUK + 1), "a__b", BUGUN)


def test_belge_getir_bilinmeyen_belge(proje):
    assert y.belge_getir(proje, "veri/belgeler/x.jpg") is None
    assert y.belge_getir(proje, "db:belgeler/abc") is None
    assert y.belge_getir(proje, "db:belgeler/999") is None


def test_bulut_modunda_dosya_degistiren_islemler_durur(proje, monkeypatch):
    once = {p: p.read_bytes() for p in (proje / "config").rglob("*") if p.is_file()}
    monkeypatch.setenv(y.BULUT_DEGISKENI, "1")
    islemler = [
        lambda: y.magaza_tablosunu_kaydet(proje, y.magaza_tablosu(proje)),
        lambda: y.kategori_agirliklarini_kaydet(proje, *y.kategori_agirliklari(proje)),
        lambda: y.aktiflik_degistir(proje, "kampus_kantini__cay_ince_belli", False, "test"),
    ]
    for islem in islemler:
        with pytest.raises(y.GirisHatasi, match="internetteki kopyada"):
            islem()
    sonra = {p: p.read_bytes() for p in (proje / "config").rglob("*") if p.is_file()}
    assert once == sonra


def test_kanit_tablosu_okur_kullanicisina_kapali():
    # okur kullanıcısına yalnızca endeks_degerleri açılır (db/okur_kullanici.sql); belgeler orada yok
    sql = (PROJE / "db/okur_kullanici.sql").read_text(encoding="utf-8").lower()
    assert "belgeler" not in sql


# --- Onay bekleyen eşleşmeler ------------------------------------------------------
ONAY_URUNU = "starbucks__filtre_kahve_coffee_of_the_week_sicak"


def _bekleyen_gozlem_ekle(proje, urun_id=ONAY_URUNU, bulunan="Freshly Brewed Coffee - Coffee of The Week",
                          fiyat="190.00"):
    """Kataloğu veritabanına yansıtır ve ürüne 'kontrol_edilmeli' bir otomatik gözlem ekler."""
    from sqlalchemy import insert
    ayar = ayarlari_oku(proje)
    motor = vt.proje_motoru(proje, ayar)
    vt.katalogu_esitle(motor, urunleri_oku(proje, ayar))
    with motor.begin() as bag:
        return bag.execute(insert(vt.fiyat_gozlemleri).values(
            urun_id=urun_id, gozlem_tarihi=BUGUN.isoformat(), donem="x", veri_kaynagi="otomatik",
            durum="kontrol_edilmeli", raf_fiyati=Decimal(fiyat), normal_fiyat=Decimal(fiyat), indirimli=0,
            birim_fiyat=Decimal(fiyat), birim_fiyat_birimi="TL/porsiyon", bulunan_ad=bulunan, eslesme_skoru=100,
            notlar="belirsiz", kayit_zamani=vt.simdi())).inserted_primary_key[0]


def _katalogdaki_menu_adi(proje, urun_id=ONAY_URUNU):
    from enflasyon.katalog import onbellek_temizle
    onbellek_temizle()
    return next(u["menu_adi"] for u in urunleri_oku(proje, ayarlari_oku(proje)) if u["urun_id"] == urun_id)


def test_onay_bekleyen_listelenir_ve_onaylaninca_endekse_girer(proje):
    gid = _bekleyen_gozlem_ekle(proje)
    bekleyen = {r["gozlem_id"]: r for r in y.onay_bekleyenler(proje)}
    r = bekleyen[gid]
    assert r["onaylanabilir"] and r["bulunan_ad"] == "Freshly Brewed Coffee - Coffee of The Week" and r["il"] == "istanbul"
    mesajlar = y.eslesmeleri_onayla(proje, [gid], "Ayşe")
    g = next(x for x in _gozlemler(proje, ONAY_URUNU) if x["gozlem_id"] == gid)
    assert g["durum"] == "gecerli" and "eşleşme onaylandı: Ayşe" in g["notlar"]
    assert _katalogdaki_menu_adi(proje) == "Freshly Brewed Coffee - Coffee of The Week"  # yerelde kataloğa hemen işlenir
    assert gid not in {x["gozlem_id"] for x in y.onay_bekleyenler(proje)}
    assert any("onaylandı" in m for m in mesajlar)
    with pytest.raises(y.GirisHatasi, match="artık onay beklemiyor"):
        y.eslesmeleri_onayla(proje, [gid])


def test_onay_internette_dosyaya_dokunmaz_bilgisayarda_islenir(proje, monkeypatch):
    gid = _bekleyen_gozlem_ekle(proje)
    once = _katalogdaki_menu_adi(proje)
    dosyalar = {p: p.read_bytes() for p in (proje / "config").rglob("*") if p.is_file()}
    monkeypatch.setenv(y.BULUT_DEGISKENI, "1")
    mesajlar = y.eslesmeleri_onayla(proje, [gid])
    assert any("haftalık çekimin başında" in m for m in mesajlar)
    assert {p: p.read_bytes() for p in (proje / "config").rglob("*") if p.is_file()} == dosyalar
    g = next(x for x in _gozlemler(proje, ONAY_URUNU) if x["gozlem_id"] == gid)
    assert g["durum"] == "gecerli"                       # fiyat internette de hemen endekse girer
    assert _katalogdaki_menu_adi(proje) == once
    monkeypatch.delenv(y.BULUT_DEGISKENI)
    y.bekleyen_onaylari_kataloga_isle(proje)            # bilgisayardaki haftalık çekimin başında
    assert _katalogdaki_menu_adi(proje) == "Freshly Brewed Coffee - Coffee of The Week"
    with vt.proje_motoru(proje, ayarlari_oku(proje)).connect() as bag:
        assert bag.execute(select(vt.eslesme_onaylari.c.kataloga_islendi)).scalars().all() == [1]


def _katalog_kodu_yaz(proje, kod, urun_id=ONAY_URUNU):
    import csv
    for yol in (proje / "config/katalog").glob("*.csv"):
        with yol.open(encoding="utf-8-sig", newline="") as f:
            okuyucu = csv.DictReader(f)
            alanlar, satirlar = list(okuyucu.fieldnames), list(okuyucu)
        if not any(s["urun_id"] == urun_id for s in satirlar):
            continue
        for s in satirlar:
            if s["urun_id"] == urun_id:
                s["site_urun_kodu"] = kod
        with yol.open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=alanlar + [a for a in ["site_urun_kodu"] if a not in alanlar],
                               lineterminator="\n")
            w.writeheader()
            w.writerows(satirlar)


def _katalogdaki_kod(proje, urun_id=ONAY_URUNU):
    from enflasyon.katalog import onbellek_temizle
    onbellek_temizle()
    return next(u.get("site_urun_kodu") or "" for u in urunleri_oku(proje, ayarlari_oku(proje))
                if u["urun_id"] == urun_id)


@pytest.mark.parametrize("ad_ayni, beklenen", [(True, "ESKI-1"), (False, "")])
def test_onayda_kod_bilinmiyorsa_ad_ayniysa_eski_kod_korunur(proje, monkeypatch, ad_ayni, beklenen):
    _katalog_kodu_yaz(proje, "ESKI-1")
    assert _katalogdaki_kod(proje) == "ESKI-1"
    ad = _katalogdaki_menu_adi(proje) if ad_ayni else "Bambaşka Bir Kahve"
    gid = _bekleyen_gozlem_ekle(proje, bulunan=ad)
    monkeypatch.setenv(y.BULUT_DEGISKENI, "1")
    y.eslesmeleri_onayla(proje, [gid])
    monkeypatch.delenv(y.BULUT_DEGISKENI)
    y.bekleyen_onaylari_kataloga_isle(proje)
    assert _katalogdaki_menu_adi(proje) == ad and _katalogdaki_kod(proje) == beklenen


def test_internetten_onayin_kodu_bilgisayarda_ham_dosyadan_bulunur(proje, monkeypatch):
    import json
    from sqlalchemy import insert, update
    _katalog_kodu_yaz(proje, "ESKI-1")
    gid = _bekleyen_gozlem_ekle(proje)
    ham = "veri/ham/test_onay.json"
    with vt.proje_motoru(proje, ayarlari_oku(proje)).begin() as bag:
        c = vt.sayfa_cekimleri
        zorunlu = {k.name: (0 if k.type.python_type is int else "x") for k in c.columns
                   if not k.nullable and not k.primary_key and k.default is None}
        cid = bag.execute(insert(c).values(**{**zorunlu, "ham_dosya": ham})).inserted_primary_key[0]
        bag.execute(update(vt.fiyat_gozlemleri).where(vt.fiyat_gozlemleri.c.gozlem_id == gid)
                    .values(cekim_id=cid, bulunan_bolum="Kahveler"))
    monkeypatch.setenv(y.BULUT_DEGISKENI, "1")
    y.eslesmeleri_onayla(proje, [gid])                  # internette ham dosya yok -> kod boş kaydedilir
    monkeypatch.delenv(y.BULUT_DEGISKENI)
    (proje / ham).parent.mkdir(parents=True, exist_ok=True)
    (proje / ham).write_text(json.dumps({"ogeler": [
        {"ad": "Freshly Brewed Coffee - Coffee of The Week", "bolum": "Kahveler", "site_urun_kodu": "YENI-2"}]}),
        encoding="utf-8")
    y.bekleyen_onaylari_kataloga_isle(proje)
    assert _katalogdaki_kod(proje) == "YENI-2"


def test_menude_ad_bulunamayan_satir_onaylanamaz(proje):
    gid = _bekleyen_gozlem_ekle(proje, bulunan=None)
    assert not next(r for r in y.onay_bekleyenler(proje) if r["gozlem_id"] == gid)["onaylanabilir"]
    with pytest.raises(y.GirisHatasi, match="onaylanamaz"):
        y.eslesmeleri_onayla(proje, [gid])


def test_elle_onerilen_muadil_onay_bekleyenlerde(proje):
    """Tarayıcıdan okunurken önerilen muadil (veri_kaynagi 'manuel', kontrol_edilmeli) listelenir ve onaylanabilir."""
    from sqlalchemy import insert, update
    gid = _bekleyen_gozlem_ekle(proje)
    with vt.proje_motoru(proje, ayarlari_oku(proje)).begin() as bag:
        bag.execute(update(vt.fiyat_gozlemleri).where(vt.fiyat_gozlemleri.c.gozlem_id == gid).values(veri_kaynagi="manuel"))
    assert gid in {r["gozlem_id"] for r in y.onay_bekleyenler(proje)}
    y.eslesmeleri_onayla(proje, [gid])
    assert next(x for x in _gozlemler(proje, ONAY_URUNU) if x["gozlem_id"] == gid)["durum"] == "gecerli"


def test_buyuk_degisimli_elle_giris_onaylanabilir_ve_katalogu_degistirmez(proje):
    """Elle girilen fiyat büyük değişim yüzünden 'kontrol_edilmeli' olunca bulunan adı boştur;
    yine de onaylanabilir (katalogdaki ad kullanılır) ve onay kataloğu değiştirmez."""
    from sqlalchemy import update
    gid = _bekleyen_gozlem_ekle(proje, bulunan=None)
    with vt.proje_motoru(proje, ayarlari_oku(proje)).begin() as bag:
        bag.execute(update(vt.fiyat_gozlemleri).where(vt.fiyat_gozlemleri.c.gozlem_id == gid).values(veri_kaynagi="manuel"))
    once = _katalogdaki_menu_adi(proje)
    r = next(r for r in y.onay_bekleyenler(proje) if r["gozlem_id"] == gid)
    assert r["onaylanabilir"] and r["bulunan_ad"] == r["aranan"]
    y.eslesmeleri_onayla(proje, [gid], "Ayşe")
    assert next(x for x in _gozlemler(proje, ONAY_URUNU) if x["gozlem_id"] == gid)["durum"] == "gecerli"
    assert _katalogdaki_menu_adi(proje) == once
    with vt.proje_motoru(proje, ayarlari_oku(proje)).connect() as bag:
        assert bag.execute(select(vt.eslesme_onaylari)).first() is None     # kataloğa işlenecek onay yok
