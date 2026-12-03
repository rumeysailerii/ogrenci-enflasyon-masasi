"""
İl bazında endeks testleri (İstanbul, Ankara, İzmir ayrı; "tüm iller" birlikte).
Geçici proje kopyasında ve geçici SQLite veritabanında çalışır; siteye istek atılmaz.
"""
import csv
import math
import shutil
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import insert, inspect, text

from enflasyon import veritabani as vt
from enflasyon.endeks import Dugum, hesapla, illeri_birlestir
from enflasyon.katalog import ayarlari_oku, kontrol_et, urunleri_oku

PROJE = Path(__file__).resolve().parent.parent
H = ["2026-W48", "2026-W49", "2026-W50", "2026-W51"]


# ---------------------------------------------------------------------------
# Yardımcılar
# ---------------------------------------------------------------------------
def _satir_ekle(proje: Path, dosya: str, satirlar: list[dict]) -> None:
    """Katalog dosyasına satır ekler (eksik sütunlar boş)."""
    yol = proje / dosya
    with yol.open(encoding="utf-8-sig", newline="") as f:
        r = csv.DictReader(f)
        alanlar, eski = list(r.fieldnames), list(r)
    with yol.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=alanlar, lineterminator="\n")
        w.writeheader()
        w.writerows(eski + [{a: s.get(a, "") for a in alanlar} for s in satirlar])


def _il_disi_satirlari_sil(proje: Path, dosya: str = "config/katalog/market.csv") -> None:
    """Kopyadaki gerçek Ankara/İzmir satırlarını çıkarır: test yalnız kendi eklediği satırlara baksın
    (2026-12-01'den itibaren gerçek katalogda Ankara/İzmir Migros ürünleri de var)."""
    yol = proje / dosya
    with yol.open(encoding="utf-8-sig", newline="") as f:
        r = csv.DictReader(f)
        alanlar, eski = list(r.fieldnames), list(r)
    with yol.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=alanlar, lineterminator="\n")
        w.writeheader()
        w.writerows(s for s in eski if s.get("il") not in ("ankara", "izmir"))


def _market(uid: str, il: str, magaza: str, aktif: str = "evet") -> dict:
    return {"urun_id": uid, "aktif": aktif, "il": il, "anket_kategorisi": "yemek", "grup": "Süt",
            "marka_isletme": magaza.upper(), "urun": "Pınar Süt 1 L", "birim_turu": "ml", "birim_miktar": "1000",
            "platform": "manuel", "magaza": magaza, "agirlik": "1", "cekim_sikligi": "haftalik",
            "veri_girisi": "manuel"}


def _burger(uid: str, il: str) -> dict:
    return {"urun_id": uid, "aktif": "evet", "il": il, "anket_kategorisi": "yemek", "grup": "Burger",
            "marka_isletme": "Burger X", "urun": uid, "birim_turu": "porsiyon", "birim_miktar": "1",
            "platform": "manuel", "agirlik": "1", "cekim_sikligi": "haftalik", "veri_girisi": "manuel"}


@pytest.fixture
def proje(tmp_path):
    shutil.copytree(PROJE / "config", tmp_path / "config")
    (tmp_path / "veri").mkdir()
    return tmp_path


def _gozlem(bag, uid: str, tarih: str, fiyat: float, birim: str = "porsiyon", miktar: float = 1) -> None:
    bag.execute(insert(vt.fiyat_gozlemleri).values(
        urun_id=uid, gozlem_tarihi=tarih, donem="", veri_kaynagi="manuel", durum="gecerli", raf_fiyati=fiyat,
        normal_fiyat=fiyat, indirimli=0, miktar=miktar, birim=birim, giren_kisi="test", belge="kanit.png",
        kayit_zamani=f"{tarih}T12:00:00+03:00"))


def seri(fiyatlar):
    return {h: (p, False) for h, p in zip(H, fiyatlar) if p is not None}


def _il_agaci(urunler: dict[str, float]) -> tuple[Dugum, Dugum]:
    kok = Dugum("GENEL", "genel")
    g = (kok.ekle(Dugum("yemek", "anket_kategorisi", 1)).ekle(Dugum("disarida_yeme_icme", "alt_kategori", 1))
         .ekle(Dugum("Burger", "grup", 1, urunler=dict(urunler))))
    return kok, g


# ---------------------------------------------------------------------------
# Katalog
# ---------------------------------------------------------------------------
def test_katalogdaki_butun_urunlerin_ili_var():
    ayar = ayarlari_oku(PROJE)
    katalog = urunleri_oku(PROJE, ayar)
    assert all(u.get("il") in {"istanbul", "ankara", "izmir", "tum"} for u in katalog)
    il = {u["urun_id"]: u["il"] for u in katalog}
    assert il["sahibindex__ankara_kiralik_m2"] == "ankara" and il["sahibindex__izmir_kiralik_m2"] == "izmir"
    assert il["spotify__premium_ogrenci"] == "tum"
    assert not [b for b in kontrol_et(PROJE, sessiz=True) if b.seviye == "HATA"]


def test_il_bos_ya_da_bilinmiyorsa_hata(proje):
    _satir_ekle(proje, "config/katalog/yeme_icme_manuel.csv",
                [_burger("x__bos_il", ""), _burger("x__bursa", "bursa")])
    hatalar = [str(b) for b in kontrol_et(proje, sessiz=True) if b.seviye == "HATA"]
    assert any("il boş ya da bilinmiyor ('')" in h for h in hatalar)
    assert any("'bursa'" in h for h in hatalar)


def test_grup_ici_agirlik_toplami_her_ilde_ayri_kontrol_edilir(proje):
    # İstanbul'da 0,6 + 0,4 = 1 ✓; Ankara'da 0,6 + 0,4 = 1 ✓ (birlikte 2 olsa da hata yok)
    # Kopyadaki gerçek Ankara/İzmir Burger ürünlerini çıkar: toplamı yalnız testin satırları belirlesin
    for yol in (proje / "config/katalog").glob("*.csv"):
        with yol.open(encoding="utf-8-sig", newline="") as f:
            r = csv.DictReader(f)
            alanlar, eski = r.fieldnames, list(r)
        if not alanlar or "grup" not in alanlar:
            continue
        kalan = [s for s in eski if not (s.get("grup") == "Burger" and s.get("il") in ("ankara", "izmir"))]
        if len(kalan) != len(eski):
            with yol.open("w", encoding="utf-8-sig", newline="") as f:
                w = csv.DictWriter(f, fieldnames=alanlar, lineterminator="\n")
                w.writeheader()
                w.writerows(kalan)
    satirlar =[{**_burger(f"x__{il}_{i}", il), "agirlik": w}
                for il in ("ankara", "izmir") for i, w in ((1, "0.6"), (2, "0.4"))]
    _satir_ekle(proje, "config/katalog/yeme_icme_manuel.csv", satirlar)
    assert not [b for b in kontrol_et(proje, sessiz=True) if b.seviye == "HATA" and "Burger" in str(b)]
    _satir_ekle(proje, "config/katalog/yeme_icme_manuel.csv", [{**_burger("x__ankara_3", "ankara"), "agirlik": "0.5"}])
    hatalar = [str(b) for b in kontrol_et(proje, sessiz=True) if b.seviye == "HATA"]
    assert any("Ankara · grup 'Burger'" in h for h in hatalar)
    assert not any("İzmir · grup 'Burger'" in h for h in hatalar)


# ---------------------------------------------------------------------------
# Ağırlıklar
# ---------------------------------------------------------------------------
def test_market_agirliklari_il_bazinda(proje):
    from enflasyon.agirliklar import kapsama_orani, urun_agirliklari
    _il_disi_satirlari_sil(proje)
    ist_once = urun_agirliklari(proje, "istanbul")
    # Ankara'da ŞOK'ta iki süt: ŞOK'un payı (%25) ikiye bölünür; İstanbul etkilenmez
    _satir_ekle(proje, "config/katalog/market.csv",
                [_market("sok__sut_a_ankara", "ankara", "sok"), _market("sok__sut_b_ankara", "ankara", "sok")])
    ist = urun_agirliklari(proje, "istanbul")
    ank = urun_agirliklari(proje, "ankara")
    assert ist == ist_once
    assert "sok__sut_a_ankara" not in ist and "sok__mis_bakraclik_sut_tam_yagli_1_l" not in ank
    assert ank["sok__sut_a_ankara"] == Decimal("0.125")
    # Ankara'da Süt için yalnız ŞOK var: kapsama %25
    assert kapsama_orani(proje, il="ankara")["Süt"] == Decimal("0.250")
    # il verilmezse her ürün kendi ilindeki ağırlığıyla döner
    hepsi = urun_agirliklari(proje)
    assert hepsi["sok__sut_a_ankara"] == Decimal("0.125")
    assert hepsi["sok__mis_bakraclik_sut_tam_yagli_1_l"] == ist["sok__mis_bakraclik_sut_tam_yagli_1_l"]


def test_tum_iller_urunu_her_ilin_agacina_girer(proje):
    from enflasyon.endeks import agac_kur
    _satir_ekle(proje, "config/katalog/yeme_icme_manuel.csv", [_burger("x__her_yerde", "tum"),
                                                                _burger("x__ankarada", "ankara")])
    _, ist = agac_kur(proje, "istanbul")
    _, ank = agac_kur(proje, "ankara")
    _, izm = agac_kur(proje, "izmir")
    assert "x__her_yerde" in ist and "x__her_yerde" in ank and "x__her_yerde" in izm
    assert "x__ankarada" in ank and "x__ankarada" not in ist and "x__ankarada" not in izm
    assert "burger_king__benim_ikilim" in ist and "burger_king__benim_ikilim" not in ank


# ---------------------------------------------------------------------------
# Tüm iller serisi (elle doğrulanabilir)
# ---------------------------------------------------------------------------
def test_tum_iller_agirlikli_ortalama():
    # İstanbul +%10, Ankara sabit; ağırlıklar 0,6 / 0,4 -> tüm iller 0,6·110 + 0,4·100 = 106
    ist, _ = _il_agaci({"a": 1})
    ank, _ = _il_agaci({"b": 1})
    hesapla(ist, {"a": seri([10, 11])}, H[:2], H[0])
    hesapla(ank, {"b": seri([10, 10])}, H[:2], H[0])
    tum = illeri_birlestir({"istanbul": ist, "ankara": ank}, {"istanbul": 0.6, "ankara": 0.4}, H[:2])
    assert tum.deger["2026-W48"] == pytest.approx(100) and tum.durum["2026-W48"] == "baz"
    assert tum.deger["2026-W49"] == pytest.approx(106)
    grup = next(d for d in tum.tum() if d.seviye == "grup")
    assert grup.kod == "Burger" and grup.deger["2026-W49"] == pytest.approx(106)
    assert grup.sayac["2026-W49"] == (2, 0)          # iki ilin ürün sayıları toplanır


def test_sonradan_katilan_il_sicrama_yaratmaz():
    # İstanbul: 100 -> 110 -> 110 -> 121. Ankara ilk kez W50'de (100 ile başlar), W51'de +%20.
    # W50: Ankara'nın W49 değeri yok -> bağ yalnız İstanbul'dan: 110 (sıçrama yok)
    # W51: bağ = (0,5·121 + 0,5·120) / (0,5·110 + 0,5·100) = 241/210
    ist, _ = _il_agaci({"a": 1})
    ank, _ = _il_agaci({"b": 1})
    hesapla(ist, {"a": seri([10, 11, 11, 12.1])}, H, H[0])
    hesapla(ank, {"b": seri([None, None, 5, 6])}, H, H[0])
    assert ank.deger["2026-W50"] == pytest.approx(100) and ank.deger["2026-W51"] == pytest.approx(120)
    tum = illeri_birlestir({"istanbul": ist, "ankara": ank}, {"istanbul": 0.5, "ankara": 0.5}, H)
    assert tum.deger["2026-W50"] == pytest.approx(110)
    assert tum.deger["2026-W51"] == pytest.approx(110 * 241 / 210)


def test_agirligi_sifir_olan_il_katilmaz():
    ist, _ = _il_agaci({"a": 1})
    ank, _ = _il_agaci({"b": 1})
    hesapla(ist, {"a": seri([10, 11])}, H[:2], H[0])
    hesapla(ank, {"b": seri([10, 20])}, H[:2], H[0])
    tum = illeri_birlestir({"istanbul": ist, "ankara": ank}, {"istanbul": 1, "ankara": 0}, H[:2])
    assert tum.deger["2026-W49"] == pytest.approx(110)


# ---------------------------------------------------------------------------
# Uçtan uca: veritabanından il bazında hesap ve kayıt
# ---------------------------------------------------------------------------
def test_calistir_il_bazinda_kaydeder(proje):
    from enflasyon.endeks import calistir
    for dosya in ayarlari_oku(proje)["katalog_dosyalari"]:   # gerçek katalogdaki Ankara/İzmir satırları
        _il_disi_satirlari_sil(proje, dosya)
    _satir_ekle(proje, "config/katalog/yeme_icme_manuel.csv",
                [_burger("burger_x__ankara_1", "ankara"), _burger("burger_x__ankara_2", "ankara")])
    ayar = ayarlari_oku(proje)
    motor = vt.proje_motoru(proje, ayar)
    katalog = urunleri_oku(proje, ayar)
    vt.katalogu_esitle(motor, katalog)
    vt.baz_fiyatlari_yukle(motor, katalog)
    with motor.begin() as bag:
        # İstanbul: test_endeks'teki örnek (Burger King +%10 ve sabit)
        for uid, fiyat in [("burger_king__benim_ikilim", 363), ("burger_king__super_ekonomik_menu", 330)]:
            _gozlem(bag, uid, "2026-12-01", fiyat)
        # Ankara: ölçüm W48'de başlıyor; W49'da biri +%20, biri sabit
        for uid, f48, f49 in [("burger_x__ankara_1", 200, 240), ("burger_x__ankara_2", 300, 300)]:
            _gozlem(bag, uid, "2026-11-24", f48)
            _gozlem(bag, uid, "2026-12-01", f49)
    s = calistir(proje)
    son = {(r["il"], r["seviye"], r["kod"]): r for r in s["satirlar"] if r["donem"] == "2026-W49"}
    ist = 100 * math.exp(math.log(1.1) / 2)
    ank = 100 * math.exp(math.log(1.2) / 2)
    assert son[("istanbul", "grup", "Burger")]["endeks"] == pytest.approx(ist, abs=1e-3)      # Ankara karışmaz
    assert son[("ankara", "grup", "Burger")]["endeks"] == pytest.approx(ank, abs=1e-3)
    assert son[("ankara", "genel", "GENEL")]["endeks"] == pytest.approx(ank, abs=1e-3)
    # Tüm iller: il ağırlıkları 0,34 / 0,33 (İzmir'in ürünü yok, hesaba girmez)
    beklenen = (0.34 * ist + 0.33 * ank) / (0.34 + 0.33)
    assert son[("tum", "grup", "Burger")]["endeks"] == pytest.approx(beklenen, abs=1e-3)
    assert not any(r["il"] == "izmir" for r in s["satirlar"])
    assert set(s["koklar"]) == {"istanbul", "ankara"}
    # Veritabanında her il ayrı satır
    with motor.connect() as bag:
        iller_db = {r[0] for r in bag.execute(text(
            f"select distinct il from endeks_degerleri where hesaplama_id = {s['hesaplama_id']}"))}
    assert iller_db == {"istanbul", "ankara", "tum"}
    # Grup ortalama fiyatı il bazında
    from enflasyon.endeks import grup_ortalama_fiyatlari
    gf = grup_ortalama_fiyatlari(proje, s["koklar"], s["seriler"], s["urunler"], s["haftalar"])
    ank_burger = [r for r in gf if r["il"] == "ankara" and r["grup"] == "Burger" and r["donem"] == "2026-W49"]
    assert ank_burger[0]["ortalama_birim_fiyat"] == pytest.approx(270)


def test_eksik_veri_raporu_il_filtresi(proje):
    from enflasyon.raporlar import eksik_veri_raporu
    _satir_ekle(proje, "config/katalog/yeme_icme_manuel.csv", [_burger("burger_x__ankara_1", "ankara")])
    rapor = eksik_veri_raporu(proje, "2026-W49", il="ankara")
    assert {r["il"] for r in rapor} <= {"ankara", "tum"} and any(r["urun_id"] == "burger_x__ankara_1" for r in rapor)
    assert all(r["il"] != "ankara" for r in eksik_veri_raporu(proje, "2026-W49", il="istanbul"))


# ---------------------------------------------------------------------------
# Veritabanı geçişi: il ayrımından önce oluşturulmuş tablo
# ---------------------------------------------------------------------------
ESKI_TABLO = """CREATE TABLE endeks_degerleri (
    hesaplama_id INTEGER NOT NULL, seviye TEXT NOT NULL, kod TEXT NOT NULL, donem TEXT NOT NULL,
    endeks NUMERIC(12, 4), gozlem_sayisi INTEGER, tasinan_sayisi INTEGER, hesaplama_zamani TEXT NOT NULL,
    yontem_surumu TEXT, durum TEXT, PRIMARY KEY (hesaplama_id, seviye, kod, donem))"""


def _eski_veritabani(yol: Path) -> str:
    import sqlite3
    b = sqlite3.connect(yol)
    b.execute(ESKI_TABLO)
    b.execute("insert into endeks_degerleri values (1, 'genel', 'GENEL', '2026-W48', 100, 5, 0, "
              "'2026-12-01T10:00:00+03:00', 'v1|raf_fiyati|test_dahil=0', 'baz')")
    b.commit()
    b.close()
    return f"sqlite:///{yol}"


def test_eski_okur_veritabani_il_sutunu_olmadan_okunur(tmp_path, monkeypatch):
    """Okur bağlantısı tabloyu değiştiremez; tablo henüz güncellenmediyse değerler İstanbul sayılır."""
    from web.grafik import yayimlanan_hesaplama
    adres = _eski_veritabani(tmp_path / "eski.db")
    monkeypatch.setenv(vt.OKUR_ORTAM_DEGISKENI, adres)
    hid, df = yayimlanan_hesaplama(vt.salt_okunur_motor(tmp_path, {"veritabani": {"adres": "x"}}))
    assert hid == 1 and list(df["il"]) == ["istanbul"]


def test_eski_tablo_il_sutunuyla_guncellenir(tmp_path):
    adres = _eski_veritabani(tmp_path / "eski.db")
    motor = vt.baglan(adres)
    denetci = inspect(motor)
    assert "il" in {c["name"] for c in denetci.get_columns("endeks_degerleri")}
    assert denetci.get_pk_constraint("endeks_degerleri")["constrained_columns"] == [
        "hesaplama_id", "il", "seviye", "kod", "donem"]
    with motor.begin() as bag:
        assert bag.execute(text("select il, endeks from endeks_degerleri")).all() == [("istanbul", 100)]
        # Aynı hesaplama/düzey/hafta için başka il artık eklenebilir
        bag.execute(insert(vt.endeks_degerleri).values(
            hesaplama_id=1, il="ankara", seviye="genel", kod="GENEL", donem="2026-W48", endeks=100,
            hesaplama_zamani="2026-12-01T10:00:00+03:00", yontem_surumu="v2|raf_fiyati|test_dahil=0"))
    vt._MOTORLAR.clear()
    vt.baglan(adres)                     # ikinci bağlantıda geçiş tekrar çalışmaz, veri korunur
    with vt.baglan(adres).connect() as bag:
        assert bag.execute(text("select count(*) from endeks_degerleri")).scalar() == 2
