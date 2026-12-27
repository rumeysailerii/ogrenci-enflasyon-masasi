"""Birleşik aylık enflasyonun testleri: elle doğrulanabilir küçük örnekler."""
import pytest

from enflasyon.aylik_enflasyon import ay_degerleri, il_hesapla, illeri_birlestir

W = {"yemek": 0.5, "barinma": 0.5, "ulasim": 0}
KASIM, ARALIK, OCAK = "2026-11", "2026-12", "2027-01"


def seri(*degerler, kendi=True):
    return {ay: (v, kendi) for ay, v in zip((KASIM, ARALIK, OCAK), degerler)}


def test_ay_degeri_ayin_son_haftasidir():
    d = ay_degerleri({"2026-W48": (100, True), "2026-W49": (101, True), "2026-W52": (104, True)}, {ARALIK: (90, True)}, KASIM)
    assert d == {KASIM: (100, True), ARALIK: (104, True)}
    assert ay_degerleri({}, {ARALIK: (90, True)}, KASIM) == {ARALIK: (90, True)}


def test_ayin_ilk_haftasinda_baslayan_seri():
    # W49 aralığın ilk haftası: karşılaştırma ilk haftayla. W50'de başlayan serinin aralık değişimi yoktur.
    assert ay_degerleri({"2026-W49": (100, True), "2026-W52": (103, True)}, {}, KASIM)[KASIM] == (100, True)
    assert KASIM not in ay_degerleri({"2026-W50": (100, True), "2026-W52": (103, True)}, {}, KASIM)


def test_paylarla_birlestirme_ve_katki():
    # yemek +%4, kira +%2, paylar yarı yarıya -> %3; katkılar 2 + 1 puan. Payı 0 olan ulaşım girmez.
    a = il_hesapla({"yemek": seri(100, 104), "barinma": seri(100, 102), "ulasim": seri(100, 200)}, W, KASIM, ARALIK)[-1]
    assert a.degisim == pytest.approx(3) and a.kapsama == pytest.approx(1)
    assert a.kategoriler["yemek"]["katki"] == pytest.approx(2) and a.kategoriler["barinma"]["katki"] == pytest.approx(1)


def test_verisi_gelmeyen_kategori_sonra_gercek_duzeyine_doner():
    # Aralıkta kira yok: değişim yalnız yemekten (%4), kapsama %50. Ocakta kira 110: toplam (104 + 110) / 2 = 107.
    kira = {KASIM: (100, True), ARALIK: (100, False), OCAK: (110, True)}
    aylar = il_hesapla({"yemek": seri(100, 104, 104), "barinma": kira}, W, KASIM, OCAK)
    assert aylar[1].degisim == pytest.approx(4) and aylar[1].kapsama == pytest.approx(0.5)
    assert "barinma" not in aylar[1].kategoriler
    assert aylar[2].endeks == pytest.approx(107)


def test_iller_birlestirme():
    a = il_hesapla({"yemek": seri(100, 104), "barinma": seri(100, 102)}, W, KASIM, ARALIK)      # %3
    b = il_hesapla({"yemek": seri(100, 101)}, W, KASIM, ARALIK)                                  # %1, kira yok
    t = illeri_birlestir({"a": a, "b": b}, {"a": 0.5, "b": 0.5}, W)[-1]
    assert t.degisim == pytest.approx(2) and t.kapsama == pytest.approx(0.75)
    assert t.kategoriler["barinma"]["iller"] == ["a"]
    assert sum(k["katki"] for k in t.kategoriler.values()) == pytest.approx(t.degisim)
