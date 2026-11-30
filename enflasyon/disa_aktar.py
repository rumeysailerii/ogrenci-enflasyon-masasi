"""
Excel dışa aktarımı: bütün sonuçlar tek bir .xlsx dosyasında.

Sayfalar
  Özet               hesaplama bilgisi, son haftanın genel ve kategori endeksleri
  Haftalık endeks    her düzey × hafta (endeks, durum, haftalık değişim)
  Aylık değişim      aylık ortalama endeks, aylık ve yıllık değişim
  Grup ort. fiyat    grup içinde mağaza ağırlıklı ortalama birim fiyat (TL/kg …)
  Ham fiyatlar       veritabanındaki bütün fiyat gözlemleri (ürün bilgisiyle)
  Eksik veri         seçilen haftanın eksik veri raporu
  Uyarılar           çözülmemiş uyarılar
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd
from sqlalchemy import select

from . import veritabani as vt
from .endeks import calistir, grup_ortalama_fiyatlari, hafta_kodu
from .katalog import ayarlari_oku, il_adi, urun_ili, urunleri_oku
from .raporlar import eksik_veri_raporu


def ham_fiyatlar(proje: Path) -> pd.DataFrame:
    ayar = ayarlari_oku(proje)
    g, c, k = vt.fiyat_gozlemleri, vt.sayfa_cekimleri, vt.calismalar
    with vt.proje_motoru(proje, ayar).connect() as bag:
        df = pd.DataFrame(bag.execute(
            select(g, k.c.tur.label("calisma_turu"))
            .join(c, g.c.cekim_id == c.c.cekim_id, isouter=True)
            .join(k, c.c.calisma_id == k.c.calisma_id, isouter=True)
            .order_by(g.c.gozlem_id)).mappings().all())
    if df.empty:
        return df
    katalog = pd.DataFrame([{**{k_: u.get(k_) for k_ in ("urun_id", "anket_kategorisi", "grup", "marka_isletme",
                                                        "urun", "platform", "magaza")}, "il": urun_ili(u)}
                            for u in urunleri_oku(proje, ayar)])
    df = df.merge(katalog, on="urun_id", how="left")
    ilk = ["gozlem_id", "gozlem_tarihi", "donem", "il", "anket_kategorisi", "grup", "marka_isletme", "urun",
           "urun_id", "platform", "magaza", "veri_kaynagi", "calisma_turu", "durum", "raf_fiyati",
           "normal_fiyat", "indirimli", "miktar", "birim", "birim_fiyat", "birim_fiyat_birimi"]
    return df[[c_ for c_ in ilk if c_ in df.columns] + [c_ for c_ in df.columns if c_ not in ilk]]


def uyarilar_tablosu(proje: Path) -> pd.DataFrame:
    ayar = ayarlari_oku(proje)
    u = vt.uyarilar
    with vt.proje_motoru(proje, ayar).connect() as bag:
        return pd.DataFrame(bag.execute(select(u).where(u.c.cozuldu == 0).order_by(u.c.uyari_id.desc()))
                            .mappings().all())


def excel_olustur(proje: Path, sonuc: dict | None = None, hedef: Path | None = None,
                  test_dahil: bool = False) -> Path:
    """sonuc: endeks.calistir() çıktısı. Verilmezse kaydetmeden yeniden hesaplanır."""
    ayar = ayarlari_oku(proje)
    if sonuc is None:
        sonuc = calistir(proje, test_dahil=test_dahil, kaydet=False)
    haftalar = sonuc["haftalar"]
    son = haftalar[-1] if haftalar else hafta_kodu(date.today())
    haftalik = pd.DataFrame(sonuc["satirlar"])
    aylik = pd.DataFrame(sonuc["aylik"])
    grup_fiyat = pd.DataFrame(grup_ortalama_fiyatlari(proje, sonuc["koklar"], sonuc["seriler"],
                                                       sonuc["urunler"], haftalar))
    ozet_bilgi = pd.DataFrame([
        ("Hesaplama no", sonuc.get("hesaplama_id", "kaydedilmemiş (yalnız görüntüleme)")),
        ("Yöntem sürümü", sonuc["surum"]),
        ("Oluşturma zamanı", vt.simdi()),
        ("Haftalar", f"{haftalar[0]} – {son}" if haftalar else "-"),
        ("İller", ", ".join(il_adi(ayar, il) for il in sonuc["koklar"]) or "-"),
        ("il = tum", "Tüm iller birlikte: illerin endekslerinin il ağırlıklarıyla zincirleme ortalaması"),
        ("Not", "Yöntem: docs/YONTEM.md. Test çekimleri yayımlanan endekse girmez. Her tabloda 'il' sütunu var."),
    ], columns=["Bilgi", "Değer"])
    son_hafta = haftalik[(haftalik["donem"] == son) & haftalik["seviye"].isin(
        ["genel", "anket_kategorisi", "alt_kategori"])] if not haftalik.empty else haftalik

    if hedef is None:
        from .endeks import _bulut
        klasor = proje / ayar["klasorler"]["raporlar"]
        if _bulut():      # internetteki kopyada proje klasörü salt okunur
            import tempfile
            klasor = Path(tempfile.gettempdir()) / "enflasyon_raporlar"
        hedef = klasor / f"enflasyon_masasi_{son}.xlsx"
    hedef.parent.mkdir(parents=True, exist_ok=True)
    with pd.ExcelWriter(hedef, engine="openpyxl") as yaz:
        ozet_bilgi.to_excel(yaz, sheet_name="Özet", index=False)
        son_hafta.to_excel(yaz, sheet_name="Özet", index=False, startrow=len(ozet_bilgi) + 2)
        for ad, df in [("Haftalık endeks", haftalik), ("Aylık değişim", aylik), ("Grup ort. fiyat", grup_fiyat),
                       ("Ham fiyatlar", ham_fiyatlar(proje)),
                       ("Eksik veri", pd.DataFrame(eksik_veri_raporu(proje, son, test_dahil))),
                       ("Uyarılar", uyarilar_tablosu(proje))]:
            (df if not df.empty else pd.DataFrame({"bilgi": ["kayıt yok"]})).to_excel(yaz, sheet_name=ad, index=False)
        for sayfa in yaz.book.worksheets:          # okunabilirlik: başlık sabit, sütun genişliği
            sayfa.freeze_panes = "A2"
            for sutun in sayfa.columns:
                uzunluk = max((len(str(h.value)) for h in sutun[:200] if h.value is not None), default=8)
                sayfa.column_dimensions[sutun[0].column_letter].width = min(max(10, uzunluk + 2), 60)
    return hedef
