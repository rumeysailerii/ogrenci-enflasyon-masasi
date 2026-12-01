"""
Komut satırı. Proje klasöründeyken:

  python -m enflasyon kontrol
      Katalog ve ayarları kontrol eder.

  python -m enflasyon cek --platform yemeksepeti --sadece mdh3 aqfc dxp7 --tur test
      Yalnızca bu üç Yemeksepeti şubesini çeker (deneme).

  python -m enflasyon cek --platform yemeksepeti --siklik haftalik
      Haftalık Yemeksepeti çekimi.

  python -m enflasyon cek ... --gorunur
      Playwright yedeği gerekirse tarayıcı penceresi açık çalışır.

  python -m enflasyon yeniden-isle veri/ham/2026-11-23/*.json
      Ham veriyi siteye gitmeden yeniden eşleştirir.
"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

PROJE = Path(__file__).resolve().parent.parent


def _gunluk_ayarla(proje: Path) -> None:
    (proje / "veri/loglar").mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(message)s",
        datefmt="%H:%M:%S",
        handlers=[logging.StreamHandler(sys.stdout),
                  logging.FileHandler(proje / "veri/loglar/cekim.log", encoding="utf-8")],
    )


def _ozet_yazdir(ozet: list[dict]) -> None:
    print()
    print(f"{'urun_id':55} {'durum':17} {'skor':>5} {'fiyat':>9} {'önceki':>9} {'%':>6}  bulunan ad")
    for s in ozet:
        print(f"{s['urun_id'][:55]:55} {s['durum']:17} {str(s.get('skor') or ''):>5} "
              f"{str(s.get('endeks_fiyati') or s.get('normal_fiyat') or ''):>9} {str(s.get('onceki_fiyat') or ''):>9} "
              f"{str(s.get('degisim_yuzde') if s.get('degisim_yuzde') is not None else ''):>6}  "
              f"{s.get('bulunan_ad') or ''}{' [İNDİRİMLİ, liste fiyatı ' + str(s.get('normal_fiyat')) + ']' if s.get('indirimli') else ''}")
    from collections import Counter
    print("\nDurumlar:", dict(Counter(s["durum"] for s in ozet)))


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m enflasyon", description="Öğrenci Enflasyon Masası")
    alt = p.add_subparsers(dest="komut", required=True)
    alt.add_parser("kontrol", help="katalog ve ayarları kontrol et")
    c = alt.add_parser("cek", help="fiyatları çek")
    c.add_argument("--platform", help="ör. yemeksepeti")
    c.add_argument("--sadece", nargs="*", help="şube kodları veya kaynak kimlikleri, ör. mdh3 aqfc")
    c.add_argument("--sinir", type=int, help="en fazla bu kadar sayfa")
    c.add_argument("--siklik", choices=["haftalik", "aylik"])
    c.add_argument("--tur", default="haftalik", choices=["haftalik", "aylik", "test"],
                   help="'test' çalışmaları endekse girmez")
    c.add_argument("--gorunur", action="store_true", help="tarayıcıyı görünür çalıştır (headless kapalı)")
    y = alt.add_parser("yeniden-isle", help="ham JSON'ları yeniden eşleştir")
    y.add_argument("dosyalar", nargs="+", type=Path)
    ol = alt.add_parser("onay-listesi", help="kontrol gerektiren eşleşmeler için onay CSV'si üret")
    ol.add_argument("--calisma", type=int, help="çalışma numarası (varsayılan: son çalışma)")
    on = alt.add_parser("onayla", help="onay CSV'sindeki 'evet' satırlarını kataloğa işle")
    on.add_argument("dosya", type=Path)
    e = alt.add_parser("endeks", help="fiyat endeksini hesapla ve kaydet")
    e.add_argument("--test-dahil", action="store_true",
                   help="'test' olarak işaretli çekimleri de kullan (yalnızca deneme için; yayımlanmaz)")
    e.add_argument("--liste-fiyati", action="store_true",
                   help="ödenen fiyat yerine liste (üstü çizili) fiyatla yan seri hesapla")
    e.add_argument("--kaydetme", action="store_true", help="sonucu veritabanına ve rapora yazma, yalnızca göster")
    ev = alt.add_parser("eksik-veri", help="haftanın eksik veri raporunu yaz")
    ev.add_argument("--hafta", help="ör. 2026-W49 (varsayılan: bu hafta)")
    ev.add_argument("--test-dahil", action="store_true")
    da = alt.add_parser("disa-aktar", help="bütün sonuçları Excel'e aktar")
    da.add_argument("--test-dahil", action="store_true")
    hf = alt.add_parser("haftalik", help="zamanlayıcının çalıştırdığı iş: çekim + endeks + raporlar + Excel")
    hf.add_argument("--test", action="store_true", help="çekimleri 'test' olarak işaretle (yayımlanmaz)")
    vd = alt.add_parser("veritabani-durum", help="hangi veritabanına bağlanıldığını ve tablo satır sayılarını göster")
    vt_ = alt.add_parser("veritabani-tasi", help="yerel SQLite verisini Supabase'e (ENFLASYON_DB_ADRES) kopyala")
    vt_.add_argument("--uzerine", action="store_true", help="hedefte veri varsa SİLİP yeniden kopyala")
    alt.add_parser("yonetici-sifresi", help="yönetici ekranının şifresini belirle/değiştir (.env'e özeti yazılır)")
    alt.add_parser("urunleri-dosyaya-tasi", help="sitede eklenen ürünleri katalog CSV'lerine yaz")
    a = p.parse_args(argv)

    if a.komut == "urunleri-dosyaya-tasi":
        from .yonetim import veritabanindaki_urunleri_dosyalara_tasi
        tasinan = veritabanindaki_urunleri_dosyalara_tasi(PROJE)
        print(f"{len(tasinan)} ürün katalog dosyalarına yazıldı.", *tasinan, sep="\n  ")
        return 0

    if a.komut == "yonetici-sifresi":
        from getpass import getpass
        from .yetki import EN_KISA, ozet_uret, ozeti_kaydet
        s1 = getpass(f"Yeni yönetici şifresi (en az {EN_KISA} karakter, ekranda görünmez): ")
        s2 = getpass("Tekrar: ")
        if s1 != s2:
            print("Şifreler aynı değil; hiçbir şey değişmedi.")
            return 1
        try:
            ozet = ozet_uret(s1)
        except ValueError as e:
            print(e)
            return 1
        print("Kaydedildi:", ozeti_kaydet(PROJE, ozet), "(yalnızca özet; şifrenin kendisi yazılmadı)")
        return 0

    if a.komut == "veritabani-durum":
        from sqlalchemy import func, select
        from . import veritabani as vtm
        from .katalog import ayarlari_oku
        ayar = ayarlari_oku(PROJE)
        adres = vtm.veritabani_adresi(PROJE, ayar)
        print("Veritabanı:", vtm.adres_gizli(adres))
        motor = vtm.proje_motoru(PROJE, ayar)
        with motor.connect() as bag:
            for t in vtm.meta.sorted_tables:
                print(f"  {t.name:28} {bag.execute(select(func.count()).select_from(t)).scalar():>7}")
        return 0
    if a.komut == "veritabani-tasi":
        from .tasima import tasi
        sonuc = tasi(PROJE, uzerine=a.uzerine)
        tamam = all(k == h for k, h in sonuc.values())
        for t, (k, h) in sonuc.items():
            print(f"  {t:28} yerel {k:>6}  ->  hedef {h:>6}  {'✓' if k == h else 'FARKLI!'}")
        print("Taşıma tamam." if tamam else "UYARI: satır sayıları tutmuyor!")
        return 0 if tamam else 1

    if a.komut == "eksik-veri":
        from .endeks import hafta_kodu
        from .raporlar import eksik_veri_raporu, ozet, rapor_yaz
        from datetime import date as _date
        hafta = a.hafta or hafta_kodu(_date.today())
        rapor = eksik_veri_raporu(PROJE, hafta, a.test_dahil)
        print(f"{hafta}: {len(rapor)} ürünün geçerli fiyatı yok")
        for neden, n in ozet(rapor).items():
            print(f"  {n:4}  {neden}")
        yol = rapor_yaz(PROJE, rapor, hafta)
        if yol:
            print("Rapor:", yol)
        return 0
    if a.komut == "disa-aktar":
        from .disa_aktar import excel_olustur
        print("Excel:", excel_olustur(PROJE, test_dahil=a.test_dahil))
        return 0
    if a.komut == "haftalik":
        _gunluk_ayarla(PROJE)
        from .haftalik import calistir as haftalik_calistir
        s = haftalik_calistir(PROJE, test=a.test)
        print(f"\n===== HAFTALIK ÖZET ({s['hafta']}) =====")
        for ad, (durum, ayrinti) in s["adimlar"].items():
            print(f"{ad:24} {durum:8} {ayrinti}")
        return 1 if any(d == "HATA" for d, _ in s["adimlar"].values()) else 0

    if a.komut == "endeks":
        from .endeks import calistir
        s = calistir(PROJE, test_dahil=a.test_dahil, fiyat_alani="normal_fiyat" if a.liste_fiyati else None,
                     kaydet=not a.kaydetme)
        print(f"Yöntem: {s['surum']}   Haftalar: {s['haftalar'][0]} – {s['haftalar'][-1]}")
        son = s["haftalar"][-1]
        from .katalog import ayarlari_oku, il_adi
        ayar = ayarlari_oku(PROJE)
        for il in dict.fromkeys(r["il"] for r in s["satirlar"]):
            print(f"\n=== {il_adi(ayar, il)} ===")
            print(f"{'düzey':18} {'kod':28} {'endeks':>9} {'haftalık %':>11}  durum")
            for r in s["satirlar"]:
                if r["il"] == il and r["donem"] == son and r["seviye"] in ("genel", "anket_kategorisi", "alt_kategori"):
                    hd = r["haftalik_degisim_yuzde"]
                    print(f"{r['seviye']:18} {r['kod']:28} {r['endeks']:9.2f} {'' if hd is None else f'{hd:+.2f}':>11}  {r['durum']}")
            gruplar = [r for r in s["satirlar"] if r["il"] == il and r["donem"] == son and r["seviye"] == "grup"]
            print(f"{len(gruplar)} grup hesaplandı; durumlar:",
                  {d: sum(1 for r in gruplar if r["durum"] == d) for d in sorted({r['durum'] for r in gruplar})})
        for u in s["uyarilar"]:
            print("UYARI:", u)
        if "hesaplama_id" in s:
            print(f"\nKaydedildi: hesaplama no {s['hesaplama_id']}, raporlar {s['rapor_klasoru']}")
        return 0

    if a.komut == "onay-listesi":
        from .onay import onay_listesi
        yol = onay_listesi(PROJE, a.calisma)
        print(f"Onay listesi: {yol}" if yol else "Kontrol gerektiren eşleşme yok.")
        return 0
    if a.komut == "onayla":
        from .onay import onayla
        for d in onayla(PROJE, a.dosya.resolve()):
            print(d)
        print("Şimdi `python -m enflasyon kontrol` ve gerekirse `yeniden-isle` çalıştırın.")
        return 0

    if a.komut == "kontrol":
        from .katalog import ana
        return ana()

    _gunluk_ayarla(PROJE)
    if a.komut == "cek":
        from .cekim import calistir
        ozet = calistir(PROJE, platform=a.platform, sadece=a.sadece, sinir=a.sinir, siklik=a.siklik,
                        tur=a.tur, gorunur=True if a.gorunur else None)
        _ozet_yazdir(ozet)
    elif a.komut == "yeniden-isle":
        from .cekim import yeniden_isle
        _ozet_yazdir(yeniden_isle(PROJE, [d.resolve() for d in a.dosyalar]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
