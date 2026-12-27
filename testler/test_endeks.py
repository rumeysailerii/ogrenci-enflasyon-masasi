"""
Endeks hesabının testleri — her biri elle (hesap makinesiyle) doğrulanabilir küçük örnekler.
Veritabanına dokunmaz; enflasyon.endeks.hesapla doğrudan çağrılır.
"""
import math

import pytest

from enflasyon.endeks import (Dugum, aylik_ortalamalar, hafta_ayi, hafta_kodu, hafta_listesi, hesapla)
from datetime import date

H = ["2026-W48", "2026-W49", "2026-W50", "2026-W51"]


def agac(gruplar: dict[str, tuple[float, dict[str, float]]]) -> tuple[Dugum, dict[str, Dugum]]:
    """GENEL -> yemek -> market_gida -> gruplar"""
    kok = Dugum("GENEL", "genel")
    alt = kok.ekle(Dugum("yemek", "anket_kategorisi", 1)).ekle(Dugum("market_gida", "alt_kategori", 1))
    g = {}
    for ad, (w, urunler) in gruplar.items():
        g[ad] = alt.ekle(Dugum(ad, "grup", w, urunler=dict(urunler)))
    return kok, g


def seri(fiyatlar: list[float | None]) -> dict[str, tuple[float, bool]]:
    return {h: (p, False) for h, p in zip(H, fiyatlar) if p is not None}


def test_donem_yardimcilari():
    assert hafta_kodu(date(2026, 11, 23)) == "2026-W48"
    assert hafta_listesi("2026-W52", "2027-W01")[-1] == "2027-W01"
    assert hafta_ayi("2026-W48") == "2026-11"


def test_jevons_esit_agirlik():
    # iki ürün: biri iki katına çıktı, biri sabit -> sqrt(2) * 100 = 141.42
    kok, g = agac({"Makarna": (1, {"a": 1, "b": 1})})
    hesapla(kok, {"a": seri([10, 20]), "b": seri([5, 5])}, H[:2], H[0])
    assert g["Makarna"].deger["2026-W49"] == pytest.approx(100 * math.sqrt(2))
    assert kok.deger["2026-W49"] == pytest.approx(100 * math.sqrt(2))


def test_jevons_agirlikli():
    # ağırlık 0.75/0.25: exp(0.75 ln 2) * 100 = 168.18
    kok, g = agac({"Makarna": (1, {"a": 0.75, "b": 0.25})})
    hesapla(kok, {"a": seri([10, 20]), "b": seri([5, 5])}, H[:2], H[0])
    assert g["Makarna"].deger["2026-W49"] == pytest.approx(100 * 2 ** 0.75)


def test_zincirleme_dogrudan_ile_ayni():
    # sabit ürün listesinde zincirleme Jevons = baza doğrudan Jevons
    kok, g = agac({"G": (1, {"a": 0.6, "b": 0.4})})
    a, b = [10, 12, 9, 15], [4, 4.4, 5, 5.2]
    hesapla(kok, {"a": seri(a), "b": seri(b)}, H, H[0])
    dogrudan = 100 * (a[3] / a[0]) ** 0.6 * (b[3] / b[0]) ** 0.4
    assert g["G"].deger["2026-W51"] == pytest.approx(dogrudan)


def test_eksik_urun_tahminle_yurutulur():
    # b W49'da yok: fiyatı a'nın değişimiyle (+%10) 11 olarak tahmin edilir.
    # W50'de b 30 olarak geri gelir: 30 / 11 ile karşılaştırılır. Sonuç, baza doğrudan
    # Jevons karşılaştırmasıyla aynıdır: sqrt(1.1 * 3) * 100 = 181.66 (değişim kaybolmaz)
    kok, g = agac({"G": (1, {"a": 1, "b": 1})})
    hesapla(kok, {"a": seri([10, 11, 11, 11]), "b": seri([10, None, 30, 30])}, H, H[0])
    assert g["G"].deger["2026-W49"] == pytest.approx(110)
    assert g["G"].tahmin_sayisi["2026-W49"] == 1
    assert g["G"].deger["2026-W50"] == pytest.approx(100 * math.sqrt(1.1 * 3))
    assert g["G"].sayac["2026-W50"] == (2, 0)
    assert g["G"].deger["2026-W51"] == pytest.approx(100 * math.sqrt(1.1 * 3))


def test_uzun_sure_eksik_urun_hesaptan_cikar():
    # tahmin sınırı 1 hafta: b iki hafta eksik kalınca düşer; W51'de geri gelince yeniden başlar
    kok, g = agac({"G": (1, {"a": 1, "b": 1})})
    hesapla(kok, {"a": seri([10, 10, 10, 10]), "b": seri([10, None, None, 50])}, H, H[0], tahmin_siniri=1)
    assert g["G"].tahmin_sayisi["2026-W49"] == 1 and g["G"].tahmin_sayisi["2026-W50"] == 0
    assert g["G"].deger["2026-W51"] == pytest.approx(100)   # b'nin 50'si karşılaştırılmadı


def test_laspeyres_ust_duzey():
    # grup endeksleri 110 ve 100, ağırlık 0.6/0.4 -> 106
    kok, g = agac({"A": (0.6, {"a": 1}), "B": (0.4, {"b": 1})})
    hesapla(kok, {"a": seri([10, 11]), "b": seri([5, 5])}, H[:2], H[0])
    assert kok.deger["2026-W49"] == pytest.approx(106)


def test_eksik_grup_kardes_degisimiyle_yurutulur():
    # B grubunun W49'da hiç fiyatı yok -> A'nın değişimiyle (+10%) yürütülür; W50'de B geri gelir
    kok, g = agac({"A": (0.5, {"a": 1}), "B": (0.5, {"b": 1})})
    hesapla(kok, {"a": seri([10, 11, 11]), "b": seri([10, None, 12])}, H[:3], H[0])
    assert g["B"].durum["2026-W49"] == "yerine_konan"
    assert g["B"].deger["2026-W49"] == pytest.approx(110)
    assert kok.deger["2026-W49"] == pytest.approx(110)
    # W50: b'nin W49 fiyatı grubun yürütülen değişimiyle 11 tahmin edilmişti; gerçek fiyat 12
    # -> B = 110 * 12/11 = 120 (baza göre +%20; eksik haftadaki değişim kaybolmadı). Genel = 115
    assert g["B"].deger["2026-W50"] == pytest.approx(120)
    assert kok.deger["2026-W50"] == pytest.approx(115)


def test_sonradan_katilan_grup_sicrama_yapmaz():
    # B grubu W49'da katılıyor: üst düğümün o haftaki değeriyle (110) başlar, üst endeks değişmez
    kok, g = agac({"A": (0.5, {"a": 1}), "B": (0.5, {"b": 1})})
    hesapla(kok, {"a": seri([10, 11, 11]), "b": seri([None, 50, 60])}, H[:3], H[0])
    assert g["B"].durum["2026-W49"] == "yeni"
    assert g["B"].deger["2026-W49"] == pytest.approx(110)
    assert kok.deger["2026-W49"] == pytest.approx(110)
    # W50: A sabit (110), B +20% (132) -> ortalama 121
    assert g["B"].deger["2026-W50"] == pytest.approx(132)
    assert kok.deger["2026-W50"] == pytest.approx(121)


def test_tasinan_fiyat_sayilir():
    kok, g = agac({"G": (1, {"a": 1})})
    seriler = {"a": {"2026-W48": (10, False), "2026-W49": (10, True)}}
    hesapla(kok, seriler, H[:2], H[0])
    assert g["G"].sayac["2026-W49"] == (1, 1) and g["G"].deger["2026-W49"] == pytest.approx(100)


def test_baz_haftasinda_veri_yoksa_ilk_hafta_100():
    kok, g = agac({"G": (1, {"a": 1})})
    uyarilar = hesapla(kok, {"a": seri([None, 10, 11])}, H[:3], H[0])
    assert kok.deger["2026-W49"] == 100 and kok.deger["2026-W50"] == pytest.approx(110)
    assert any("Baz haftası" in u for u in uyarilar)


def test_aylik_ortalama():
    kok, g = agac({"G": (1, {"a": 1})})
    hesapla(kok, {"a": seri([10, 10, 12, 12])}, H, H[0])
    # W48 Kasım; W49-W51 Aralık (perşembe kuralı)
    ort = aylik_ortalamalar(kok)
    assert ort["2026-11"] == pytest.approx(100)
    assert ort["2026-12"] == pytest.approx((100 + 120 + 120) / 3)


def test_uctan_uca_veritabani(tmp_path):
    """Geçici proje: baz fiyatlar + bir sonraki hafta iki Burger King ürünü.
    Benim İkilim +%10, Süper Ekonomik sabit -> Burger grubu exp((ln1.1 + 0)/2) = %4,88 artış.
    Diğer dışarıda yeme gruplarında W49 verisi yok -> Burger'in değişimiyle yürütülür,
    yani bütün endeks 104,88 olur."""
    import shutil
    from pathlib import Path
    from sqlalchemy import insert
    from enflasyon import veritabani as vt
    from enflasyon.endeks import calistir
    from enflasyon.katalog import ayarlari_oku, urunleri_oku
    proje = Path(__file__).resolve().parent.parent
    shutil.copytree(proje / "config", tmp_path / "config")
    (tmp_path / "veri").mkdir()
    ayar = ayarlari_oku(tmp_path)
    motor = vt.proje_motoru(tmp_path, ayar)
    katalog = urunleri_oku(tmp_path, ayar)
    vt.katalogu_esitle(motor, katalog)
    vt.baz_fiyatlari_yukle(motor, katalog)
    with motor.begin() as bag:
        for uid, fiyat in [("burger_king__benim_ikilim", 363), ("burger_king__super_ekonomik_menu", 330)]:
            bag.execute(insert(vt.fiyat_gozlemleri).values(
                urun_id=uid, gozlem_tarihi="2026-12-01", donem="2026-W49", veri_kaynagi="otomatik",
                durum="gecerli", raf_fiyati=fiyat, normal_fiyat=fiyat, indirimli=0, miktar=1,
                birim="porsiyon", kayit_zamani="2026-12-01T12:00:00+03:00"))
    s = calistir(tmp_path)
    # yalnız İstanbul (2026-12-02: İzmir kırtasiye ürünleri de baz fiyatlı; "tüm iller" serisi farklı)
    son = {(r["seviye"], r["kod"]): r for r in s["satirlar"]
           if r["donem"] == "2026-W49" and r.get("il", "istanbul") == "istanbul"}
    beklenen = 100 * math.exp(math.log(1.1) / 2)
    assert son[("grup", "Burger")]["endeks"] == pytest.approx(beklenen, abs=1e-3)
    assert son[("grup", "Pizza")]["durum"] == "yerine_konan"
    assert son[("genel", "GENEL")]["endeks"] == pytest.approx(beklenen, abs=1e-3)
    assert son[("genel", "GENEL")]["haftalik_degisim_yuzde"] == pytest.approx(4.88, abs=0.01)
    assert (tmp_path / "veri/raporlar" / f"endeks_{s['hesaplama_id']}_haftalik.csv").exists()


def test_tasima_acikken_endeks_asagi_cekilir():
    """Taşımanın etkisini gösterir: 2 üründen biri eksikken taşınırsa 'değişmedi' sayılır."""
    kok1, g1 = agac({"G": (1, {"a": 1, "b": 1})})
    hesapla(kok1, {"a": seri([10, 11]), "b": seri([10])}, H[:2], H[0])            # taşıma yok
    kok2, g2 = agac({"G": (1, {"a": 1, "b": 1})})
    hesapla(kok2, {"a": seri([10, 11]), "b": {"2026-W48": (10, False), "2026-W49": (10, True)}}, H[:2], H[0])
    assert g1["G"].deger["2026-W49"] == pytest.approx(110)                       # yalnız a: +%10
    assert g2["G"].deger["2026-W49"] == pytest.approx(100 * math.sqrt(1.1))      # b taşındı: +%4,88


def test_sifir_fiyat_eksik_sayilir():
    # a W49'da 0 TL görünüyor (site hatası): çökmez; a eksik sayılır, b'nin değişimiyle (+%10)
    # tahmin edilir. W50'de a gerçek fiyatıyla (11) döner -> a'nın gerçek değişimi de %10.
    kok, g = agac({"G": (1, {"a": 1, "b": 1})})
    uyarilar = hesapla(kok, {"a": seri([10, 0.0, 11]), "b": seri([5, 5.5, 5.5])}, H[:3], H[0])
    assert g["G"].deger["2026-W49"] == pytest.approx(110)
    assert g["G"].deger["2026-W50"] == pytest.approx(110)
    assert any("eksik sayıldı" in u for u in uyarilar)


def test_yeni_urun_magaza_payini_kucultmez():
    """Bir markete ürün eklemek o haftanın endeksini değiştirmez: pay yalnız eski ürünlere bölünür."""
    # BİM %50 (fiyat yarıya iniyor), A101 %50 (sabit) -> her iki durumda da 100 * 0.5 ** 0.5 = 70.71
    fiyat = {"bim1": seri([10, 5]), "a1": seri([10, 10]), "a2": seri([None, 7]), "a3": seri([None, 9])}
    for a101 in (["a1"], ["a1", "a2", "a3"]):
        kok, g = agac({"Ped": (1, {"bim1": 0.5, **{u: 0.5 / len(a101) for u in a101}})})
        g["Ped"].paylar.update({"bim1": ("bim", 0.5), **{u: ("a101", 0.5) for u in a101}})
        hesapla(kok, fiyat, H[:2], H[0])
        assert g["Ped"].deger["2026-W49"] == pytest.approx(100 * 0.5 ** 0.5)


def test_eklenen_urun_sonraki_hafta_paya_katilir():
    """Yeni ürün ikinci haftasından itibaren mağazanın payını eski ürünlerle bölüşür."""
    kok, g = agac({"Ped": (1, {"bim1": 0.5, "a1": 0.25, "a2": 0.25})})
    g["Ped"].paylar.update({"bim1": ("bim", 0.5), "a1": ("a101", 0.5), "a2": ("a101", 0.5)})
    hesapla(kok, {"bim1": seri([10, 10, 10]), "a1": seri([10, 10, 10]), "a2": seri([None, 8, 16])}, H[:3], H[0])
    assert g["Ped"].deger["2026-W49"] == pytest.approx(100)
    assert g["Ped"].deger["2026-W50"] == pytest.approx(100 * 2 ** 0.25)
