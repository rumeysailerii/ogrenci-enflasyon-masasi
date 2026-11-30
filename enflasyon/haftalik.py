"""
HAFTALIK İŞ: zamanlayıcının (launchd / cron) çağırdığı tek komut.

    python -m enflasyon haftalik

Sırasıyla:
  1) Haftalık ürünlerin fiyatlarını çeker (bütün otomatik kaynaklar, kibar tempoda).
  2) Bu ay henüz yapılmadıysa aylık ürünleri çeker.
  3) Endeksi hesaplar ve kaydeder (yeni hesaplama numarasıyla).
  4) Eksik veri raporunu yazar (gönüllüler için manuel giriş listesi dahil).
  5) Bütün sonuçları Excel'e aktarır.
Bir adım hata verirse sonraki adımlar yine denenir; özet en sonda yazdırılır.
"""
from __future__ import annotations

import logging
import traceback
from datetime import date
from pathlib import Path

from sqlalchemy import select

from . import veritabani as vt
from .katalog import aktif_mi, ayarlari_oku, urunleri_oku

log = logging.getLogger(__name__)


def _bu_ay_aylik_cekim_var_mi(proje: Path, ayar: dict) -> bool:
    k = vt.calismalar
    ay = date.today().strftime("%Y-%m")
    with vt.proje_motoru(proje, ayar).connect() as bag:
        return bag.execute(select(k.c.calisma_id).where(
            (k.c.tur == "aylik") & (k.c.baslangic.like(f"{ay}%")))).first() is not None


def calistir(proje: Path, test: bool = False) -> dict:
    from .cekim import calistir as cek
    from .disa_aktar import excel_olustur
    from .endeks import calistir as endeks_hesapla, hafta_kodu
    from .raporlar import eksik_veri_raporu, ozet, rapor_yaz

    ayar = ayarlari_oku(proje)
    tur = "test" if test else "haftalik"
    hafta = hafta_kodu(date.today())
    sonuc: dict = {"hafta": hafta, "adimlar": {}}

    def adim(ad: str, is_):
        log.info("=== %s ===", ad)
        try:
            sonuc["adimlar"][ad] = ("tamam", is_())
        except SystemExit as e:          # ör. katalog hatası
            sonuc["adimlar"][ad] = ("HATA", str(e))
            log.error("%s: %s", ad, e)
        except Exception as e:            # bir adımın hatası diğerlerini durdurmasın
            sonuc["adimlar"][ad] = ("HATA", f"{e}")
            log.error("%s başarısız:\n%s", ad, traceback.format_exc())

    def haftalik_cekim():
        ozet_ = cek(proje, siklik="haftalik", tur=tur)
        return {d: sum(1 for s in ozet_ if s["durum"] == d) for d in sorted({s["durum"] for s in ozet_})}
    adim("1. haftalık çekim", haftalik_cekim)

    otomatik_aylik = any(aktif_mi(u) and u["cekim_sikligi"] == "aylik" and u["platform"] != "manuel"
                         for u in urunleri_oku(proje, ayar))
    if otomatik_aylik and (test or not _bu_ay_aylik_cekim_var_mi(proje, ayar)):
        adim("2. aylık çekim", lambda: len(cek(proje, siklik="aylik", tur="test" if test else "aylik")))
    else:
        sonuc["adimlar"]["2. aylık çekim"] = ("atlandı", "otomatik aylık ürün yok ya da bu ay yapıldı")

    endeks_sonucu: dict = {}

    def endeks():
        endeks_sonucu.update(endeks_hesapla(proje, test_dahil=test))
        # Her ilin ve tüm illerin son haftadaki genel endeksi
        son_genel = {}
        for r in endeks_sonucu["satirlar"]:
            if r["seviye"] == "genel":
                son_genel[r["il"]] = r
        return {"hesaplama_no": endeks_sonucu.get("hesaplama_id"),
                "genel": {il: r["endeks"] for il, r in son_genel.items()},
                "haftalik_degisim": {il: r["haftalik_degisim_yuzde"] for il, r in son_genel.items()}}
    adim("3. endeks", endeks)

    def eksik():
        rapor = eksik_veri_raporu(proje, hafta, test_dahil=test)
        yol = rapor_yaz(proje, rapor, hafta)
        return {"eksik_urun": len(rapor), "nedenler": ozet(rapor), "dosya": str(yol) if yol else None}
    adim("4. eksik veri raporu", eksik)

    adim("5. Excel", lambda: str(excel_olustur(proje, endeks_sonucu or None, test_dahil=test)))
    return sonuc
