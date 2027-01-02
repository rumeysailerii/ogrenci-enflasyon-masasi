"""
Barınma / kira testleri: üniversite çevresindeki mahallelerin aylık kiralık ilan m² fiyatları.
Geçici proje kopyasında çalışır; siteye istek atılmaz.
"""
import math
import shutil
from pathlib import Path

import pytest
from sqlalchemy import insert

from enflasyon import veritabani as vt
from enflasyon.birimler import BIRIM_DONUSUM
from enflasyon.katalog import aktif_mi, ayarlari_oku, urunleri_oku

PROJE = Path(__file__).resolve().parent.parent
MARMARA = ["kira__marmara__kadikoy_goztepe_m2__endeksa", "kira__marmara__kadikoy_feneryolu_m2__endeksa",
           "kira__marmara__uskudar_unalan_m2__endeksa", "kira__marmara__atasehir_ornek_m2__endeksa",
           "kira__marmara__atasehir_esatpasa_m2__endeksa"]


def test_kira_mahalleleri_katalogda():
    katalog = {u["urun_id"]: u for u in urunleri_oku(PROJE, ayarlari_oku(PROJE))}
    for uid in MARMARA:
        u = katalog[uid]
        assert aktif_mi(u) and u["grup"] == "Kira – Marmara Göztepe" and u["cekim_sikligi"] == "aylik"
        assert u["birim_turu"] == "m2" and float(u["birim_miktar"]) == 1
    kira = [u for u in katalog.values() if u["grup"].startswith("Kira") and aktif_mi(u) and u["il"] == "istanbul"]
    assert len({u["grup"] for u in kira}) == 6          # İstanbul'da 6 kampüs çevresi
    assert not aktif_mi(katalog["sahibindex__istanbul_kiralik_m2"])
    assert BIRIM_DONUSUM["m2"][1] == "TL/m²"


def test_aylik_kira_endeksi(tmp_path):
    """Kasım -> Aralık, Marmara grubu: Göztepe ve Feneryolu +%5, diğer üçü sabit.
    Grup = exp((2·ln1,05)/5)·100 = 101,97 (Aralık); Kasım 100.
    Gözlem tarihi verinin ait olduğu aydır (kaynak bir ay sonra yayımlasa da)."""
    from enflasyon.endeks import calistir
    shutil.copytree(PROJE / "config", tmp_path / "config")
    (tmp_path / "veri").mkdir()
    ayar = ayarlari_oku(tmp_path)
    motor = vt.proje_motoru(tmp_path, ayar)
    vt.katalogu_esitle(motor, urunleri_oku(tmp_path, ayar))
    artan = set(MARMARA[:2])
    with motor.begin() as bag:
        for uid in MARMARA:
            for tarih, f in (("2026-11-15", 400.0), ("2026-12-15", 420.0 if uid in artan else 400.0)):
                bag.execute(insert(vt.fiyat_gozlemleri).values(
                    urun_id=uid, gozlem_tarihi=tarih, donem=tarih[:7], veri_kaynagi="manuel", durum="gecerli",
                    raf_fiyati=f, normal_fiyat=f, indirimli=0, miktar=1, birim="m2", giren_kisi="test",
                    belge="kanit.png", kayit_zamani=f"{tarih}T12:00:00+03:00"))
    s = calistir(tmp_path, kaydet=False)
    # Kira aylık endekste (dönem = ay); haftalık endekse girmez
    assert not any(r["kod"].startswith("Kira") for r in s["satirlar"])
    g = {r["donem"]: r["endeks"] for r in s["aylik_endeks"]
         if r["il"] == "istanbul" and r["seviye"] == "grup" and r["kod"] == "Kira – Marmara Göztepe"}
    assert g["2026-11"] == pytest.approx(100)
    assert g["2026-12"] == pytest.approx(100 * math.exp(2 * math.log(1.05) / 5), abs=1e-3)


def test_her_mahallenin_iki_kaynagi_var():
    """Her aktif mahallenin bir endeksa, bir de sahibinden satırı vardır (ayrı seriler); emlakjet satırları
    2 Ocak 2027'den beri pasif.
    Balmumcu ve Mimar Kemalettin ilan azlığından pasif; yerlerine Gayrettepe ve Kocamustafapaşa."""
    katalog = {u["urun_id"]: u for u in urunleri_oku(PROJE, ayarlari_oku(PROJE))}
    kira = [uid for uid, u in katalog.items() if uid.startswith("kira__") and aktif_mi(u)]
    assert not [uid for uid in kira if uid.endswith("_m2")]
    endeksa = {uid.removesuffix("__endeksa") for uid in kira if uid.endswith("__endeksa")}
    sahibinden = {uid.removesuffix("__sahibinden") for uid in kira if uid.endswith("__sahibinden")}
    assert len(endeksa) == 19 and endeksa == sahibinden
    assert not aktif_mi(katalog["kira__ytu_yildiz__besiktas_balmumcu_m2"])
    assert not aktif_mi(katalog["kira__iu_beyazit__fatih_mimar_kemalettin_m2"])
    for uid in endeksa:
        assert katalog[uid + "__endeksa"]["grup"] == katalog[uid + "__sahibinden"]["grup"]
