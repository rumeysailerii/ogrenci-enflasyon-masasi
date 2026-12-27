"""
Eşleşme onay akışı (Kural 2: "kaydı işaretleyip bana bildir").

1) python -m enflasyon onay-listesi
   Son çalışmada "kontrol_edilmeli" çıkan ürünler için bir CSV üretir:
   menüde bulunan ad, fiyat, ürün kodu ve neden kontrol gerektiği.
   Ekipten biri 'onay' sütununa  evet / hayır  yazar.

2) python -m enflasyon onayla veri/raporlar/eslesme_onay_<...>.csv
   'evet' yazılan satırlar için katalogdaki
       menu_adi        -> menüdeki tam ad
       site_urun_kodu  -> sitenin ürün kodu
   güncellenir. Bundan sonra ürün kodla birebir eşleşir (skor 100).
   Ardından ham veriyi yeniden işlemek için:  python -m enflasyon yeniden-isle ...
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

from sqlalchemy import func, select

from . import veritabani as vt
from .katalog import ayarlari_oku

ONAY_SUTUNLARI = ["urun_id", "onay", "oneri", "mevcut_menu_adi", "onerilen_menu_adi", "site_urun_kodu",
                  "bulunan_bolum", "odenen_fiyat", "liste_fiyati", "onceki_fiyat", "skor", "neden", "ham_dosya"]


def onay_listesi(proje: Path, calisma_id: int | None = None) -> Path | None:
    ayar = ayarlari_oku(proje)
    motor = vt.proje_motoru(proje, ayar)
    g, c, u = vt.fiyat_gozlemleri, vt.sayfa_cekimleri, vt.urunler
    with motor.connect() as bag:
        if calisma_id is None:
            calisma_id = bag.execute(select(func.max(c.c.calisma_id))).scalar()
        satirlar = bag.execute(
            select(g, c.c.ham_dosya, u.c.menu_adi)
            .join(c, g.c.cekim_id == c.c.cekim_id).join(u, g.c.urun_id == u.c.urun_id)
            .where((c.c.calisma_id == calisma_id) & (g.c.durum == "kontrol_edilmeli") & (g.c.gecersiz == 0))
        ).mappings().all()
        cikti = []
        for s in satirlar:
            kod = None
            if s["ham_dosya"] and s["bulunan_ad"]:
                ham = json.loads((proje / s["ham_dosya"]).read_text(encoding="utf-8"))
                kod = next((o["site_urun_kodu"] for o in ham["ogeler"]
                            if o["ad"] == s["bulunan_ad"] and o.get("bolum") == s["bulunan_bolum"]), None)
            onceki = vt.son_gecerli_gozlem(bag, s["urun_id"])
            cikti.append({
                "urun_id": s["urun_id"], "onay": "", "oneri": "",
                "mevcut_menu_adi": s["menu_adi"], "onerilen_menu_adi": s["bulunan_ad"], "site_urun_kodu": kod,
                "bulunan_bolum": s["bulunan_bolum"], "odenen_fiyat": s["raf_fiyati"],
                "liste_fiyati": s["normal_fiyat"], "onceki_fiyat": onceki["raf_fiyati"] if onceki else None,
                "skor": s["eslesme_skoru"], "neden": (s["notlar"] or "").strip(), "ham_dosya": s["ham_dosya"],
            })
    if not cikti:
        return None
    yol = proje / ayar["klasorler"]["raporlar"] / f"eslesme_onay_calisma{calisma_id}.csv"
    with yol.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=ONAY_SUTUNLARI)
        w.writeheader()
        w.writerows(cikti)
    return yol


def onayla(proje: Path, onay_dosyasi: Path) -> list[str]:
    """'onay' sütunu evet olan satırları kataloğa işler. Değişiklik listesini döndürür."""
    with onay_dosyasi.open(encoding="utf-8-sig", newline="") as f:
        onaylar = {r["urun_id"]: r for r in csv.DictReader(f)
                   if r["onay"].strip().lower() in ("evet", "e", "yes")}
    return kataloga_isle(proje, onaylar)


def islenecek_kod(satir: dict, yeni_ad: str, yeni_kod: str | None) -> str:
    """Onayda kataloğa yazılacak site ürün kodu. Yeni kod bilinmiyorsa (internetteki kopyada ham çekim
    dosyası yoktur) ve menü adı aynı kaldıysa eski kod korunur; ad değiştiyse eski kod başka bir
    ürünü gösterebileceği için boşaltılır."""
    if yeni_kod:
        return yeni_kod
    return (satir.get("site_urun_kodu") or "") if (satir.get("menu_adi") or "") == yeni_ad else ""


def kataloga_isle(proje: Path, onaylar: dict[str, dict]) -> list[str]:
    """{urun_id: {"onerilen_menu_adi": ..., "site_urun_kodu": ...}} sözlüğündeki
    onayları katalog dosyalarına yazar (komut satırı ve yönetim ekranı ortak kullanır)."""
    ayar = ayarlari_oku(proje)
    degisiklikler = []
    for dosya in ayar["katalog_dosyalari"]:
        yol = proje / dosya
        if not yol.exists():
            continue
        with yol.open(encoding="utf-8-sig", newline="") as f:
            okuyucu = csv.DictReader(f)
            alanlar = list(okuyucu.fieldnames)
            satirlar = list(okuyucu)
        if not any(s["urun_id"] in onaylar for s in satirlar):
            continue
        if "site_urun_kodu" not in alanlar:
            alanlar.append("site_urun_kodu")  # isteğe bağlı sütunu ilk kez ekle
        for s in satirlar:
            o = onaylar.get(s["urun_id"])
            if not o:
                continue
            eski = s.get("menu_adi")
            s["site_urun_kodu"] = islenecek_kod(s, o["onerilen_menu_adi"], o["site_urun_kodu"])
            s["menu_adi"] = o["onerilen_menu_adi"]
            degisiklikler.append(f"{s['urun_id']}: menu_adi '{eski}' -> '{s['menu_adi']}', "
                                 f"site_urun_kodu={s['site_urun_kodu']}")
        # utf-8-sig: Excel'in Türkçe karakterleri doğru göstermesi için dosya başı işareti (BOM) korunur
        with yol.open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=alanlar, lineterminator="\n")
            w.writeheader()
            w.writerows(satirlar)
    return degisiklikler
