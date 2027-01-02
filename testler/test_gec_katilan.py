"""Ayın ilk iki haftasından sonra katılan ürün o ayın hesabına girmez."""
import pytest

from enflasyon.endeks import Dugum, gec_katilanlari_ertele, hesapla

H = [f"2026-W{n}" for n in range(49, 54)]          # Aralık 2026'nın beş haftası


def seri(ilk, *fiyatlar):
    return {h: (float(p), False) for h, p in zip(H[H.index(ilk):], fiyatlar)}


def test_gec_katilan_son_haftada_baslar():
    s = gec_katilanlari_ertele({"eski": seri(H[0], 1, 1, 1, 1, 1), "ikinci": seri(H[1], 2, 2, 2, 2),
                                "gec": seri(H[3], 3, 4), "son": seri(H[4], 5)})
    assert list(s["eski"]) == H and list(s["ikinci"]) == H[1:]
    assert s["gec"] == {H[4]: (4.0, False)} and s["son"] == {H[4]: (5.0, False)}


def test_ay_ortasinda_baslayan_il_ertelenmez():
    s = {"a": seri(H[2], 1, 1, 1), "b": seri(H[3], 1, 1)}
    assert gec_katilanlari_ertele(s) == s


def test_gecici_indirimde_katilan_grup_ayi_dusurmez():
    """Ped W52'de yarı fiyat, W53'te eski fiyatında; fiyatı sabit sabun W52'de katılır -> ay değişimi 0."""
    def kur():
        ped, sabun = Dugum("ped", "grup", urunler={"p": 1.0}), Dugum("sabun", "grup", urunler={"s": 1.0})
        kok = Dugum("GENEL", "genel", cocuklar=[ped, sabun])
        ped.ust = sabun.ust = kok
        return kok
    fiyat = {"p": seri(H[0], 100, 100, 100, 50, 100), "s": seri(H[3], 54.5, 54.5)}
    eski, yeni = kur(), kur()
    hesapla(eski, fiyat, H, H[0])
    hesapla(yeni, gec_katilanlari_ertele(fiyat), H, H[0])
    assert eski.deger[H[4]] == pytest.approx(75)
    assert yeni.deger[H[4]] == pytest.approx(100)
