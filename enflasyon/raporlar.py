"""
Haftalık EKSİK VERİ RAPORU.

Seçilen hafta için fiyatı endekse girebilecek durumda OLMAYAN her aktif ürünü
listeler ve nedenini Türkçe açıklar. İki işe yarar:
  1) Otomatik çekimde neyin ters gittiğini görmek (bulunamadı, engellendi, ...).
  2) Gönüllüler için "bu hafta elle girilecek fiyatlar" kontrol listesi.

Aylık izlenen ürünler (kira …) o ay içinde geçerli bir fiyatı girilene kadar ayın HER haftasında
listelenir. "Ay içi" kategorilerin ürünleri (ayarlar → endeks.ay_ici_kategoriler; kırtasiye) yalnız
ayın İLK ve SON haftasında listelenir; sondan bir önceki haftada girilen fiyat da ay sonu sayılır.
"""
from __future__ import annotations

import csv
from collections import Counter
from datetime import date
from pathlib import Path

from sqlalchemy import select

from . import veritabani as vt
from .endeks import ayin_haftalari, hafta_ayi, hafta_baslangici, hafta_kodu
from .katalog import aktif_mi, ayarlari_oku, ilde_mi, urun_ili, urunleri_oku

NEDENLER = {
    "bulunamadi": "Sitede/menüde bulunamadı",
    "stokta_yok": "Stokta yok",
    "kapali": "Restoran kapalı, menü görünmüyor",
    "engellendi": "Site erişimi engelledi (bot koruması)",
    "kontrol_edilmeli": "Eşleşme ya da fiyat onay bekliyor (Onay bekleyenler sayfası)",
    "urun_degisti": "Ürün değişmiş (gramaj/boy) — katalog güncellenmeli",
    "hata": "Teknik hata (loglara bakın)",
    None: None,  # aşağıda veri girişine göre doldurulur
}


def _urunler_ve_gozlemler(proje: Path, test_dahil: bool, il: str | None) -> tuple[dict, list]:
    ayar = ayarlari_oku(proje)
    ay_ici = set((ayar.get("endeks") or {}).get("ay_ici_kategoriler") or [])
    otomatik_magaza = set(ayar.get("otomatik_cekilen_magazalar") or [])
    urunler = {u["urun_id"]: {**u, "_ay_ici": u["cekim_sikligi"] == "aylik" and u["anket_kategorisi"] in ay_ici,
                              "_otomatik_magaza": u["marka_isletme"] in otomatik_magaza}
               for u in urunleri_oku(proje, ayar) if aktif_mi(u) and ilde_mi(u, il)}
    g, c, k = vt.fiyat_gozlemleri, vt.sayfa_cekimleri, vt.calismalar
    with vt.proje_motoru(proje, ayar).connect() as bag:
        satirlar = bag.execute(
            select(g.c.urun_id, g.c.gozlem_tarihi, g.c.gozlem_id, g.c.durum, g.c.veri_kaynagi, g.c.notlar, k.c.tur)
            .join(c, g.c.cekim_id == c.c.cekim_id, isouter=True)
            .join(k, c.c.calisma_id == k.c.calisma_id, isouter=True)
            .where(g.c.gecersiz == 0)).mappings().all()
        eklenme = [*bag.execute(select(vt.urunler.c.urun_id, vt.urunler.c.eklenme_zamani)),
                   *bag.execute(select(vt.katalog_ekleri.c.urun_id, vt.katalog_ekleri.c.eklenme_zamani))]
    satirlar = [s for s in satirlar if s["urun_id"] in urunler and (s["tur"] != "test" or test_dahil)]
    # Ürünün izlenmeye başladığı gün: kataloğa eklendiği gün ya da (daha önceyse) ilk fiyat gözlemi.
    # Bu günden önceki haftalarda ürün ne eksik ne toplam sayılır. Bilinmiyorsa her hafta sayılır.
    baslangic: dict[str, str] = {}
    for uid, t in [*((u, (z or "")[:10]) for u, z in eklenme), *((s["urun_id"], s["gozlem_tarihi"]) for s in satirlar)]:
        if uid in urunler and t:
            baslangic[uid] = min(baslangic.get(uid, t), t)
    for uid, t in baslangic.items():
        urunler[uid] = {**urunler[uid], "_baslangic_haftasi": hafta_kodu(date.fromisoformat(t))}
    return urunler, satirlar


def izleniyor_mu(u: dict, hafta: str) -> bool:
    """Ürün o hafta izleniyor muydu (kataloğa eklenmeden önceki haftalar sayılmaz)?"""
    return (u.get("_baslangic_haftasi") or "") <= hafta


def manuel_mi(u: dict) -> bool:
    """Elle girilen ürün mü? İnternetten çekilen marketler (ayarlar → otomatik_cekilen_magazalar) hayır."""
    if u.get("_otomatik_magaza"):
        return False
    return u["platform"] == "manuel" or (u.get("veri_girisi") or "") == "manuel"


def listelenir_mi(u: dict, hafta: str) -> bool:
    """Ürün o haftanın eksik veri listesine girer mi? Haftalık ve aylık: her hafta (aylık ürün
    o ay fiyatı girilince eksik sayılmaz). Ay içi (kırtasiye): ayın ilk ve son haftası."""
    if not u.get("_ay_ici"):
        return True
    haftalar = ayin_haftalari(hafta_ayi(hafta))
    return hafta in (haftalar[0], haftalar[-1])


def _sayilan_haftalar(hafta: str) -> set[str]:
    """Ay içi ürünlerde (kırtasiye) hangi haftaların fiyatı o haftanınki sayılır? Ayın son haftasında
    bir önceki hafta da kabul edilir (ör. 24 Aralık girişi Aralık'ın ay sonu fiyatıdır)."""
    haftalar = ayin_haftalari(hafta_ayi(hafta))
    return {hafta, haftalar[-2]} if hafta == haftalar[-1] else {hafta}


def _rapor(urunler: dict, satirlar: list, hafta: str) -> list[dict]:
    ay = hafta_ayi(hafta)
    ay_ici_haftalar = _sayilan_haftalar(hafta)
    bu_donem: dict[str, list] = {}
    son_gecerli: dict[str, str] = {}
    for s in satirlar:
        t = date.fromisoformat(s["gozlem_tarihi"])
        if s["durum"] == "gecerli" and s["veri_kaynagi"] != "baz" and hafta_kodu(t) <= hafta:  # geçmiş hafta seçilince sonraki fiyatlar sayılmaz
            son_gecerli[s["urun_id"]] = max(son_gecerli.get(s["urun_id"], ""), s["gozlem_tarihi"])
        u = urunler[s["urun_id"]]
        aylik = u["cekim_sikligi"] == "aylik" and not u.get("_ay_ici")      # ay içi ürün: o haftanın fiyatı aranır
        if (aylik and f"{t.year}-{t.month:02d}" == ay) or (not aylik and hafta_kodu(t) in (ay_ici_haftalar if u.get("_ay_ici") else {hafta})):
            bu_donem.setdefault(s["urun_id"], []).append(s)

    rapor = []
    urunler = {uid: u for uid, u in urunler.items() if izleniyor_mu(u, hafta) and listelenir_mi(u, hafta)}
    for uid, u in sorted(urunler.items(), key=lambda x: (urun_ili(x[1]), x[1]["anket_kategorisi"], x[1]["grup"], x[0])):
        gozlemler = [s for s in bu_donem.get(uid, []) if s["veri_kaynagi"] != "baz"]
        if any(s["durum"] == "gecerli" for s in gozlemler):
            continue
        manuel = manuel_mi(u)
        if gozlemler:
            son = max(gozlemler, key=lambda s: (s["gozlem_tarihi"], s["gozlem_id"]))
            durum, neden = son["durum"], NEDENLER.get(son["durum"]) or son["durum"]
            ayrinti = (son["notlar"] or "")[:200]
        else:
            durum = "gozlem_yok"
            neden = ("Manuel giriş bekleniyor" if manuel else "Bu dönem çekilmedi (çekim çalışmadı ya da atlandı)")
            ayrinti = ""
        sonuncu = son_gecerli.get(uid)
        hafta_once = None
        if sonuncu:
            hafta_once = (hafta_baslangici(hafta) - hafta_baslangici(hafta_kodu(date.fromisoformat(sonuncu)))).days // 7
        rapor.append({
            "donem": ay if u["cekim_sikligi"] == "aylik" and not u.get("_ay_ici") else hafta,
            "il": urun_ili(u), "urun_id": uid, "anket_kategorisi": u["anket_kategorisi"], "grup": u["grup"],
            "isletme_magaza": u["marka_isletme"], "urun": u["urun"], "platform": u["platform"],
            "veri_girisi": "manuel" if manuel else "otomatik", "durum": durum, "neden": neden,
            "ayrinti": ayrinti, "son_gecerli_fiyat_tarihi": sonuncu or "",
            "kac_haftadir_eksik": hafta_once if hafta_once is not None else "",
            "kaynak_url": u.get("kaynak_url") or "",
        })
    return rapor


def eksik_veri_raporu(proje: Path, hafta: str | None = None, test_dahil: bool = False,
                      il: str | None = None) -> list[dict]:
    """il verilirse yalnız o ilin ürünleri (ve her ilde geçerli 'tum' ürünleri)."""
    urunler, satirlar = _urunler_ve_gozlemler(proje, test_dahil, il)
    return _rapor(urunler, satirlar, hafta or hafta_kodu(date.today()))


def eksik_veri_haftalari(proje: Path, haftalar: list[str], test_dahil: bool = False,
                         il: str | None = None) -> tuple[list[dict], dict[str, list[dict]]]:
    """Birden çok haftanın eksik veri raporu, veritabanı bir kez okunarak.
    Döner: (aktif ürünler [urun_id, anket_kategorisi, grup, veri_girisi, baslangic_haftasi, _ay_ici], {hafta: rapor})."""
    urunler, satirlar = _urunler_ve_gozlemler(proje, test_dahil, il)
    ozet_urunler = [{"urun_id": uid, "anket_kategorisi": u["anket_kategorisi"], "grup": u["grup"],
                     "veri_girisi": "manuel" if manuel_mi(u) else "otomatik",
                     "baslangic_haftasi": u.get("_baslangic_haftasi") or "", "_ay_ici": u.get("_ay_ici")} for uid, u in urunler.items()]
    return ozet_urunler, {h: _rapor(urunler, satirlar, h) for h in haftalar}


def ozet(rapor: list[dict]) -> dict[str, int]:
    return dict(Counter(r["neden"] for r in rapor).most_common())


def rapor_yaz(proje: Path, rapor: list[dict], hafta: str) -> Path | None:
    if not rapor:
        return None
    ayar = ayarlari_oku(proje)
    klasor = proje / ayar["klasorler"]["raporlar"]
    klasor.mkdir(parents=True, exist_ok=True)
    yol = klasor / f"eksik_veri_{hafta}.csv"
    with yol.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rapor[0].keys()))
        w.writeheader()
        w.writerows(rapor)
    return yol
