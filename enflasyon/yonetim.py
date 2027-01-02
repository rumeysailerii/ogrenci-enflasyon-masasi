"""
Yönetim işlemleri: ekibin kod ya da dosya düzenlemeden yaptığı her şey.

Bu modüldeki fonksiyonları hem sitedeki yönetici paneli (web/uygulama.py) hem de testler
kullanır. Kural: Her değişiklik kaydedilmeden ÖNCE kontrol edilir; kayıttan
sonra katalog kontrolü (katalog.kontrol_et) hata verirse değişiklik GERİ ALINIR.
Yani ekrandan yanlış bir şey girilse bile katalog bozulmaz.

İçindekiler
  * manuel_gozlem_ekle / manuel_csv_yukle / belge_kaydet  -> elle fiyat girişi
  * grup_agirliklari / grup_agirliklarini_kaydet          -> mağaza (ürün) ağırlıkları
  * kategori_agirliklari / kategori_agirliklarini_kaydet  -> anket ve alt kategori ağırlıkları
  * onay_bekleyenler / eslesmeleri_onayla                 -> "kontrol edilmeli" eşleşmeler
  * urun_ekle / aktiflik_degistir                          -> katalog
"""
from __future__ import annotations

import csv
import io
import json
import re
import shutil
import tempfile
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from sqlalchemy import and_, func, insert, select, update

from . import veritabani as vt
from .birimler import BIRIM_DONUSUM, birim_fiyat, tl
from .katalog import (ANKET_KATEGORILERI, BIRIM_TURLERI, EVET_HAYIR, SIKLIKLAR, TUM_ILLER, aktif_mi,
                      ayarlari_oku, iller, katalog_oku, kontrol_et, urunleri_oku)

TOLERANS = Decimal("0.001")
BELGE_UZANTILARI = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".pdf"}
BELGE_EN_BUYUK = 10 * 1024 * 1024          # 10 MB
BULUT_DEGISKENI = "ENFLASYON_BULUT"
DB_BELGE_ONEKI = "db:belgeler/"


def bulut_modu(proje: Path | None = None) -> bool:
    """İnternetteki (Vercel) kopya mı? Orada disk kalıcı değildir: katalog ve
    ağırlık dosyalarına yazılmaz, kanıt dosyaları veritabanına kaydedilir."""
    import os
    deger = os.environ.get(BULUT_DEGISKENI) or (vt.env_dosyasi_oku(proje).get(BULUT_DEGISKENI, "") if proje else "")
    return deger.strip().lower() in ("1", "evet", "true", "yes")


def _dosya_degisikligi_izni(proje: Path) -> None:
    """İnternetteki kopyada katalog/ağırlık DOSYALARINI değiştiren işlemleri durdurur."""
    if bulut_modu(proje):
        raise GirisHatasi("Bu değişiklik internetteki kopyada yapılamaz: katalog ve ağırlık dosyaları "
                          "orada kalıcı değildir. Bilgisayarda yapıp GitHub'a gönderin.")


class GirisHatasi(ValueError):
    """Kullanıcıya gösterilecek, anlaşılır hata mesajı."""


# ---------------------------------------------------------------------------
# Yardımcılar
# ---------------------------------------------------------------------------
def sayi(deger, alan: str) -> Decimal:
    """'12,50' ya da '12.50' -> Decimal. Türkçe ondalık virgülünü kabul eder."""
    if isinstance(deger, (int, float, Decimal)):
        return Decimal(str(deger))
    metin = str(deger or "").strip().replace(" ", "").replace("₺", "").replace("TL", "")
    if "," in metin and "." in metin:          # 1.299,50
        metin = metin.replace(".", "").replace(",", ".")
    else:
        metin = metin.replace(",", ".")
    try:
        return Decimal(metin)
    except InvalidOperation:
        raise GirisHatasi(f"{alan} sayı olmalı: '{deger}'") from None


def _dosya_oku(yol: Path) -> tuple[list[str], list[dict]]:
    with yol.open(encoding="utf-8-sig", newline="") as f:
        r = csv.DictReader(f)
        return list(r.fieldnames), list(r)


def _dosya_yaz(yol: Path, alanlar: list[str], satirlar: list[dict]) -> None:
    with yol.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=alanlar, lineterminator="\n", extrasaction="ignore")
        w.writeheader()
        w.writerows(satirlar)


def _guvenli_yaz(proje: Path, yazilacaklar: dict[Path, tuple[list[str], list[dict]]]) -> None:
    """Dosyaları yazar, katalog kontrolünü çalıştırır; HATA varsa eski hallerine döndürür."""
    _dosya_degisikligi_izni(proje)
    yedek = Path(tempfile.mkdtemp(prefix="katalog_yedek_"))
    try:
        for yol in yazilacaklar:
            if yol.exists():
                shutil.copy2(yol, yedek / yol.name)
        for yol, (alanlar, satirlar) in yazilacaklar.items():
            _dosya_yaz(yol, alanlar, satirlar)
        hatalar = [str(b) for b in kontrol_et(proje, sessiz=True) if b.seviye == "HATA"]
        if hatalar:
            for yol in yazilacaklar:
                if (yedek / yol.name).exists():
                    shutil.copy2(yedek / yol.name, yol)
            raise GirisHatasi("Değişiklik kaydedilmedi, katalog kontrolü hata verdi:\n" + "\n".join(hatalar))
    finally:
        shutil.rmtree(yedek, ignore_errors=True)


def _motor(proje: Path, ayar: dict):
    return vt.proje_motoru(proje, ayar)


# ---------------------------------------------------------------------------
# 1) MANUEL FİYAT GİRİŞİ
# ---------------------------------------------------------------------------
def manuel_girilecek_urunler(proje: Path) -> list[dict]:
    """Elle fiyat girilmesi gereken aktif ürünler: veri_girisi=manuel olanlar ve
    otomatik çekicisi olmayan / izni olmayan platformlardaki ürünler (ör. A101, BİM)."""
    from .kaynaklar import adaptorleri_bul
    ayar = ayarlari_oku(proje)
    otomatik = set(adaptorleri_bul())
    if not (ayar.get("marketfiyati") or {}).get("yazili_izin"):
        otomatik.discard("marketfiyati")
    return [u for u in urunleri_oku(proje, ayar) if aktif_mi(u) and
            ((u.get("veri_girisi") or "") == "manuel" or u["platform"] not in otomatik)]


def fiyat_girilebilecek_urunler(proje: Path) -> list[dict]:
    """Fiyat girişi ekranında ve Excel şablonunda listelenen ürünler: BÜTÜN aktif ürünler. Otomatik
    çekilenler de listededir; çekim kaçırırsa (şube kapalı, sayfa hatası) fiyatları elle girilebilsin."""
    elle = {u["urun_id"] for u in manuel_girilecek_urunler(proje)}
    return [{**u, "elle": u["urun_id"] in elle} for u in urunleri_oku(proje, ayarlari_oku(proje)) if aktif_mi(u)]


def belge_kaydet(proje: Path, dosya_adi: str, icerik: bytes, urun_id: str, tarih: date) -> str:
    """Kanıt dosyasını (fiyat fotoğrafı, PDF tarife) kaydeder ve gözleme yazılacak yeri döndürür.
    Bilgisayarda: veri/belgeler/<tarih>/ altına. İnternetteki kopyada: veritabanındaki
    'belgeler' tablosuna ("db:belgeler/<no>")."""
    uzanti = Path(dosya_adi).suffix.lower()
    if uzanti not in BELGE_UZANTILARI:
        raise GirisHatasi(f"Belge türü desteklenmiyor ({uzanti}). İzin verilenler: {', '.join(sorted(BELGE_UZANTILARI))}")
    if len(icerik) > BELGE_EN_BUYUK:
        raise GirisHatasi("Belge 10 MB'tan büyük; fotoğrafı küçültüp yeniden yükleyin.")
    if bulut_modu(proje):
        from datetime import datetime
        with _motor(proje, ayarlari_oku(proje)).begin() as bag:
            bid = bag.execute(insert(vt.belgeler).values(
                urun_id=urun_id, gozlem_tarihi=tarih.isoformat(), dosya_adi=f"{urun_id}{uzanti}",
                icerik=icerik, boyut=len(icerik), kayit_zamani=datetime.now().isoformat(timespec="seconds"),
            ).returning(vt.belgeler.c.belge_id)).scalar_one()
        return f"{DB_BELGE_ONEKI}{bid}"
    klasor = proje / "veri/belgeler" / tarih.isoformat()
    klasor.mkdir(parents=True, exist_ok=True)
    n = len(list(klasor.glob(f"{urun_id}__*"))) + 1
    hedef = klasor / f"{urun_id}__{n}{uzanti}"
    hedef.write_bytes(icerik)
    return str(hedef.relative_to(proje))


def manuel_gozlem_ekle(proje: Path, urun_id: str, gozlem_tarihi: date, raf_fiyati,
                       normal_fiyat=None, miktar=None, giren_kisi: str = "", belge: str = "",
                       notlar: str = "", uzerine_yaz: bool = False) -> dict:
    """Elle girilen bir fiyatı otomatik gözlemlerle AYNI biçimde veritabanına yazar.
    Döndürür: {"gozlem_id", "durum", "mesajlar": [...]}"""
    ayar = ayarlari_oku(proje)
    katalog = urunleri_oku(proje, ayar)
    urun = next((u for u in katalog if u["urun_id"] == urun_id), None)
    if urun is None:
        raise GirisHatasi(f"Katalogda böyle bir ürün yok: {urun_id}")
    if not aktif_mi(urun):
        raise GirisHatasi(f"{urun_id} pasif bir ürün; önce 'Ürünler' ekranından aktif yapın.")
    if not (giren_kisi or "").strip():
        raise GirisHatasi("Giren kişinin adı/rumuzu zorunlu.")
    if not (belge or "").strip():
        raise GirisHatasi("Kanıt zorunlu: fotoğraf/PDF yükleyin ya da kaynağın bağlantısını yazın.")
    if gozlem_tarihi > date.today():
        raise GirisHatasi("Gözlem tarihi ileri bir tarih olamaz.")

    raf = tl(sayi(raf_fiyati, "Ödenen fiyat"))
    if raf <= 0:
        raise GirisHatasi("Ödenen fiyat sıfırdan büyük olmalı.")
    normal = tl(sayi(normal_fiyat, "Liste fiyatı")) if str(normal_fiyat or "").strip() else raf
    if normal < raf:
        raise GirisHatasi("Liste (üstü çizili) fiyat, ödenen fiyattan küçük olamaz.")
    indirimli = normal > raf

    katalog_miktar = Decimal(urun["birim_miktar"])
    m = sayi(miktar, "Miktar") if str(miktar or "").strip() else katalog_miktar
    mesajlar, durum = [], "gecerli"
    if m != katalog_miktar:
        durum = "urun_degisti"
        mesajlar.append(f"Girilen miktar ({m}) katalogdakinden ({katalog_miktar}) farklı: ürün değişmiş "
                        "sayıldı, fiyat değişimi olarak hesaba katılmayacak.")

    motor = _motor(proje, ayar)
    vt.katalogu_esitle(motor, katalog)
    vt.baz_fiyatlari_yukle(motor, katalog)
    g = vt.fiyat_gozlemleri
    with motor.begin() as bag:
        ayni_gun = bag.execute(select(g.c.gozlem_id).where(and_(
            g.c.urun_id == urun_id, g.c.gozlem_tarihi == gozlem_tarihi.isoformat(),
            g.c.veri_kaynagi == "manuel", g.c.gecersiz == 0))).first()
        if ayni_gun and not uzerine_yaz:
            raise GirisHatasi("Bu ürün için bu tarihte zaten bir manuel giriş var. "
                              "Düzeltmek istiyorsanız 'üzerine yaz' seçeneğini işaretleyin.")
        if ayni_gun:
            bag.execute(update(g).where(g.c.gozlem_id == ayni_gun[0])
                        .values(gecersiz=1, notlar="aynı gün için yeni manuel giriş yapıldı (düzeltme)"))

        alan = (ayar.get("endeks") or {}).get("endekste_kullanilan_fiyat", "raf_fiyati")
        onceki = vt.son_gecerli_gozlem(bag, urun_id)
        degerler = {"raf_fiyati": raf, "normal_fiyat": normal}
        if onceki and onceki[alan] and durum == "gecerli":
            degisim = (degerler[alan] / Decimal(str(onceki[alan])) - 1) * 100
            esik = Decimal(str((ayar.get("uyari") or {}).get("buyuk_fiyat_degisimi_yuzde", 40)))
            if abs(degisim) > esik:
                durum = "kontrol_edilmeli"
                mesajlar.append(f"Önceki geçerli fiyata göre %{degisim:.1f} değişim var; yazım hatası "
                                "olabilir. Kaydedildi ama endekse girmeden önce kontrol edilecek.")

        bf, etiket = birim_fiyat(normal, m, urun["birim_turu"])
        ibf = birim_fiyat(raf, m, urun["birim_turu"])[0] if indirimli else None
        gid = bag.execute(insert(g).values(
            urun_id=urun_id, cekim_id=None, gozlem_tarihi=gozlem_tarihi.isoformat(),
            donem=vt.donem(gozlem_tarihi, urun["cekim_sikligi"]), veri_kaynagi="manuel", durum=durum,
            raf_fiyati=raf, normal_fiyat=normal, indirimli=1 if indirimli else 0, miktar=m,
            birim=urun["birim_turu"], miktar_kaynagi="manuel", birim_fiyat=bf, birim_fiyat_birimi=etiket,
            indirimli_birim_fiyat=ibf, kaynak_url=urun.get("kaynak_url") or None,
            giren_kisi=giren_kisi.strip(), belge=belge.strip(), notlar=(notlar or "").strip() or None,
            kayit_zamani=vt.simdi())).inserted_primary_key[0]
        if durum != "gecerli":
            bag.execute(insert(vt.uyarilar).values(
                urun_id=urun_id, gozlem_id=gid, tur="manuel_giris_kontrol", mesaj=" ".join(mesajlar),
                olusturma=vt.simdi(), cozuldu=0))
    return {"gozlem_id": gid, "durum": durum, "mesajlar": mesajlar}


def manuel_csv_yukle(proje: Path, icerik: bytes | str) -> list[dict]:
    """manuel_giris/sablon.csv biçimindeki dosyayı satır satır işler.
    Hatalı satırlar atlanır ve raporlanır; diğerleri kaydedilir."""
    metin = icerik.decode("utf-8-sig") if isinstance(icerik, bytes) else icerik
    ayirici = ";" if metin.splitlines()[0].count(";") > metin.splitlines()[0].count(",") else ","  # Türkçe Excel
    sonuclar = []
    for no, s in enumerate(csv.DictReader(io.StringIO(metin), delimiter=ayirici), start=2):
        s = {k.strip(): (v or "").strip() for k, v in s.items() if k}
        try:
            tarih = date.fromisoformat(s.get("gozlem_tarihi", ""))
        except ValueError:
            sonuclar.append({"satir": no, "urun_id": s.get("urun_id"), "sonuc": "HATA",
                             "mesaj": "gozlem_tarihi YYYY-AA-GG biçiminde olmalı (ör. 2026-11-24)"})
            continue
        try:
            r = manuel_gozlem_ekle(proje, s.get("urun_id", ""), tarih, s.get("raf_fiyati"),
                                   s.get("normal_fiyat"), s.get("miktar"), s.get("giren_kisi", ""),
                                   s.get("belge", ""), s.get("notlar", ""))
            sonuclar.append({"satir": no, "urun_id": s.get("urun_id"), "sonuc": r["durum"],
                             "mesaj": " ".join(r["mesajlar"]) or "kaydedildi"})
        except GirisHatasi as e:
            sonuclar.append({"satir": no, "urun_id": s.get("urun_id"), "sonuc": "HATA", "mesaj": str(e)})
    return sonuclar


# Toplu fiyat girişi Excel'i: sütun başlıkları (Türkçe) -> alan
FIYAT_BASLIKLARI = {
    "ürün kodu": "urun_id", "urun_id": "urun_id", "urun kodu": "urun_id",
    "tarih": "gozlem_tarihi", "gözlem tarihi": "gozlem_tarihi", "gozlem_tarihi": "gozlem_tarihi",
    "ödenen fiyat": "raf_fiyati", "ödenen fiyat (tl)": "raf_fiyati", "raf_fiyati": "raf_fiyati", "fiyat": "raf_fiyati",
    "liste fiyatı": "normal_fiyat", "liste fiyatı (üstü çizili)": "normal_fiyat", "normal_fiyat": "normal_fiyat",
    "miktar": "miktar", "giren kişi": "giren_kisi", "giren_kisi": "giren_kisi",
    "kanıt": "belge", "kanıt (bağlantı ya da açıklama)": "belge", "belge": "belge", "not": "notlar", "notlar": "notlar",
}
FIYAT_SABLON_SUTUNLARI = ["ürün kodu", "il", "grup", "işletme / market", "ürün", "miktar", "tarih", "ödenen fiyat",
                          "liste fiyatı (üstü çizili)", "giren kişi", "kanıt (bağlantı ya da açıklama)", "not"]


def manuel_excel_sablonu(proje: Path, il: str | None = None) -> bytes:
    """Toplu fiyat girişi şablonu: seçilen ilin bütün aktif ürünleri hazır yazılıdır; kullanıcı yalnızca
    tarih ve fiyat sütunlarını doldurur. Son sütun ürünün normalde elle mi otomatik mi toplandığını söyler."""
    import pandas as pd
    from openpyxl.styles import Font, PatternFill

    from .katalog import il_adi, ilde_mi, urun_ili
    ayar = ayarlari_oku(proje)
    urunler = sorted((u for u in fiyat_girilebilecek_urunler(proje) if il in (None, "", TUM_ILLER) or ilde_mi(u, il)),
                     key=lambda u: (urun_ili(u), u["grup"], u["marka_isletme"], u["urun"]))
    df = pd.DataFrame([[u["urun_id"], il_adi(ayar, urun_ili(u)), u["grup"], u["marka_isletme"], u["urun"],
                        f"{u['birim_miktar']} {u['birim_turu']}", "", None, None, "", "", "",
                        "elle" if u["elle"] else "otomatik"] for u in urunler],
                      columns=[*FIYAT_SABLON_SUTUNLARI, "toplama"])
    aciklama = pd.DataFrame([
        ("Ne yapılır?", "Fiyatını gördüğünüz ürünlerin satırına tarih ve ödenen fiyatı yazın. Fiyatı boş "
                        "satırlar atlanır; silmenize gerek yok. Başlıklardaki oklarla il, işletme ya da ürüne göre "
                        "süzebilirsiniz."),
        ("toplama", "'otomatik' ürünleri sistem kendisi çeker; yalnız Eksik veri sayfasında eksik görünüyorlarsa girin."),
        ("tarih", "Fiyatı gördüğünüz gün (ör. 24.11.2026). Boşsa yükleme formundaki tarih kullanılır."),
        ("ödenen fiyat", "Öğrencinin ödeyeceği fiyat, TL (ör. 42,50). İndirim varsa indirimli fiyat."),
        ("liste fiyatı", "Yalnız indirim varsa üstü çizili fiyat; yoksa boş."),
        ("miktar", "Paket katalogdakinden farklıysa (ör. 500 g yerine 450 g) yeni miktarı yazın; "
                   "o zaman fiyat 'ürün değişti' sayılır. Aynıysa dokunmayın."),
        ("giren kişi / kanıt", "Boşsa yükleme formunda yazdığınız ad ve yüklediğiniz fotoğraf kullanılır."),
        ("ürün kodu", "Değiştirmeyin: ürünü tanımlar."),
    ], columns=["", "açıklama"])
    tampon = io.BytesIO()
    with pd.ExcelWriter(tampon, engine="openpyxl") as yaz:
        df.to_excel(yaz, sheet_name="Fiyatlar", index=False)
        aciklama.to_excel(yaz, sheet_name="Nasıl doldurulur", index=False)
        sayfa = yaz.book["Fiyatlar"]
        sayfa.freeze_panes = "B2"
        sayfa.auto_filter.ref = sayfa.dimensions
        sari = PatternFill("solid", fgColor="FFF4CC")
        for sutun in sayfa.columns:
            baslik = sutun[0].value
            genislik = max((len(str(h.value)) for h in sutun if h.value is not None), default=8)
            sayfa.column_dimensions[sutun[0].column_letter].width = min(max(12, genislik + 2), 55)
            if baslik in ("tarih", "ödenen fiyat", "liste fiyatı (üstü çizili)", "giren kişi",
                          "kanıt (bağlantı ya da açıklama)", "not"):
                for h in sutun:
                    h.fill = sari
            sutun[0].font = Font(bold=True)
        sayfa.column_dimensions["A"].hidden = False
        yaz.book["Nasıl doldurulur"].column_dimensions["B"].width = 100
    return tampon.getvalue()


def _tarih_coz(deger) -> date | None:
    """Excel tarihi, '24.11.2026', '24/11/2026' ya da '2026-11-24' -> date."""
    from datetime import datetime
    if deger is None or (isinstance(deger, float) and deger != deger) or str(deger).strip() in ("", "NaT", "nan"):
        return None
    if hasattr(deger, "date") and not isinstance(deger, str):
        return deger.date() if hasattr(deger, "hour") else deger
    metin = str(deger).strip().split(" ")[0]
    for bicim in ("%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%y"):
        try:
            return datetime.strptime(metin, bicim).date()
        except ValueError:
            pass
    raise GirisHatasi(f"tarih anlaşılamadı: '{deger}' (ör. 24.11.2026)")


def manuel_tablo_yukle(proje: Path, icerik: bytes, dosya_adi: str = "", varsayilan_tarih: date | None = None,
                       varsayilan_kisi: str = "", varsayilan_belge: str = "") -> list[dict]:
    """Toplu fiyat girişi: Excel (.xlsx) ya da eski CSV şablonu. Ödenen fiyatı boş satırlar atlanır;
    her satır ayrı kaydedilir, hatalı satırlar nedeniyle raporlanır."""
    import pandas as pd
    if not (dosya_adi or "").lower().endswith((".xlsx", ".xlsm", ".xls")):
        return manuel_csv_yukle(proje, icerik)
    try:
        df = pd.read_excel(io.BytesIO(icerik), sheet_name=0, dtype=object)
    except Exception as e:
        raise GirisHatasi(f"Excel dosyası okunamadı ({type(e).__name__}). Sayfadaki şablonu kullanın.") from None
    sutunlar = {c: FIYAT_BASLIKLARI[str(c).strip().lower()] for c in df.columns
                if str(c).strip().lower() in FIYAT_BASLIKLARI}
    if not {"urun_id", "raf_fiyati"} <= set(sutunlar.values()):
        raise GirisHatasi("Tabloda 'ürün kodu' ve 'ödenen fiyat' sütunları yok. Sayfadaki şablonu indirip kullanın.")
    df = df.rename(columns=sutunlar)
    sonuclar = []
    for no, (_, r) in enumerate(df.iterrows(), start=2):
        def al(k):
            v = r.get(k)
            return "" if v is None or (isinstance(v, float) and v != v) else str(v).strip()
        if not al("raf_fiyati"):
            continue                       # fiyatı girilmemiş satır: atlanır
        uid = al("urun_id")
        try:
            tarih = _tarih_coz(r.get("gozlem_tarihi")) or varsayilan_tarih
            if tarih is None:
                raise GirisHatasi("tarih boş (satıra ya da yükleme formuna tarih yazın)")
            miktar = al("miktar").split(" ")[0] if "miktar" in df else ""
            # şablondaki "1000 ml" gibi değer katalogdakiyle aynıysa miktar girilmemiş sayılır
            r_ = manuel_gozlem_ekle(proje, uid, tarih, al("raf_fiyati"), al("normal_fiyat"), miktar,
                                    al("giren_kisi") or varsayilan_kisi, al("belge") or varsayilan_belge,
                                    al("notlar"))
            sonuclar.append({"satir": no, "urun_id": uid, "sonuc": r_["durum"],
                             "mesaj": " ".join(r_["mesajlar"]) or "kaydedildi"})
        except GirisHatasi as e:
            sonuclar.append({"satir": no, "urun_id": uid, "sonuc": "HATA", "mesaj": str(e)})
    if not sonuclar:
        raise GirisHatasi("Tabloda fiyatı yazılmış satır yok.")
    return sonuclar


def son_manuel_girisler(proje: Path, adet: int = 50) -> list[dict]:
    ayar = ayarlari_oku(proje)
    g = vt.fiyat_gozlemleri
    with _motor(proje, ayar).connect() as bag:
        return [dict(r) for r in bag.execute(
            select(g.c.gozlem_id, g.c.urun_id, g.c.gozlem_tarihi, g.c.raf_fiyati, g.c.normal_fiyat,
                   g.c.durum, g.c.giren_kisi, g.c.belge, g.c.notlar, g.c.gecersiz)
            .where(g.c.veri_kaynagi == "manuel").order_by(g.c.gozlem_id.desc()).limit(adet)).mappings()]


def gozlemi_gecersiz_yap(proje: Path, gozlem_id: int, neden: str) -> None:
    if not (neden or "").strip():
        raise GirisHatasi("Geçersiz yapma nedeni zorunlu.")
    ayar = ayarlari_oku(proje)
    g = vt.fiyat_gozlemleri
    with _motor(proje, ayar).begin() as bag:
        bag.execute(update(g).where(g.c.gozlem_id == gozlem_id).values(gecersiz=1, notlar=f"geçersiz: {neden}"))


# ---------------------------------------------------------------------------
# 2) MAĞAZA / ÜRÜN AĞIRLIKLARI (Kural 3)
# ---------------------------------------------------------------------------
def gruplar(proje: Path) -> list[dict]:
    ayar = ayarlari_oku(proje)
    return katalog_oku(proje / ayar["gruplar_dosyasi"])


def grup_agirliklari(proje: Path, grup: str) -> list[dict]:
    ayar = ayarlari_oku(proje)
    return [u for u in urunleri_oku(proje, ayar) if u["grup"] == grup]


def market_gruplari(proje: Path) -> set[str]:
    from .katalog import magaza_tablosu_oku, market_gruplari_bul
    ayar = ayarlari_oku(proje)
    return market_gruplari_bul(urunleri_oku(proje, ayar), magaza_tablosu_oku(proje, ayar)[0])


def magaza_tablosu(proje: Path) -> list[dict]:
    """config/magaza_agirliklari.csv satırları (paylar 0-1 arası ondalık)."""
    from .katalog import MAGAZALAR, magaza_tablosu_oku
    ayar = ayarlari_oku(proje)
    yol = proje / ayar.get("magaza_agirliklari_dosyasi", "config/magaza_agirliklari.csv")
    if not yol.exists():
        return []
    tablo, _ = magaza_tablosu_oku(proje, ayar)
    kaynaklar = {s["grup"]: s.get("kaynak", "") for s in katalog_oku(yol)}
    return [{"grup": g, **{m: p[m] for m in MAGAZALAR}, "kaynak": kaynaklar.get(g, "")} for g, p in tablo.items()]


def magaza_tablosunu_kaydet(proje: Path, satirlar: list[dict]) -> None:
    """Mağaza payları tablosunu kaydeder. Paylar 0,25 ya da 25 (yüzde) olarak girilebilir.
    Her satırın toplamı %100 olmalı; grup adı gruplar.csv'de bulunmalı."""
    _dosya_degisikligi_izni(proje)
    from .katalog import MAGAZALAR, VARSAYILAN_GRUP
    ayar = ayarlari_oku(proje)
    gecerli_gruplar = {g["grup"] for g in gruplar(proje)} | {VARSAYILAN_GRUP}
    yazilacak, gorulen = [], set()
    for s in satirlar:
        grup = str(s.get("grup") or "").strip()
        if not grup:
            continue
        if grup not in gecerli_gruplar:
            raise GirisHatasi(f"'{grup}' diye bir grup yok. Önce 'Ürünler' ya da gruplar listesine eklenmeli.")
        if grup in gorulen:
            raise GirisHatasi(f"'{grup}' tabloda iki kez var.")
        gorulen.add(grup)
        paylar = {m: sayi(s.get(m) if s.get(m) not in (None, "") else 0, f"{grup}/{m}") for m in MAGAZALAR}
        if any(p > 1 for p in paylar.values()):          # yüzde girilmiş: 25 -> 0.25
            paylar = {m: p / 100 for m, p in paylar.items()}
        toplam = sum(paylar.values())
        if any(p < 0 for p in paylar.values()) or abs(toplam - 1) > TOLERANS:
            raise GirisHatasi(f"'{grup}' satırının toplamı %{toplam * 100:.1f}; %100 olmalı.")
        yazilacak.append({"grup": grup, **{m: f"{p.normalize():f}" for m, p in paylar.items()},
                          "kaynak": s.get("kaynak") or f"{date.today().isoformat()} yönetim ekranı"})
    if VARSAYILAN_GRUP not in gorulen:
        raise GirisHatasi(f"'{VARSAYILAN_GRUP}' satırı silinemez (tabloda olmayan gruplar onu kullanır).")
    yol = proje / ayar.get("magaza_agirliklari_dosyasi", "config/magaza_agirliklari.csv")
    _guvenli_yaz(proje, {yol: (["grup", *MAGAZALAR, "kaynak"], yazilacak)})


def grup_agirliklarini_kaydet(proje: Path, grup: str, agirliklar: dict[str, object]) -> None:
    """{urun_id: ağırlık} — gruptaki aktif ürünlerin toplamı 1 olmalı (ya da hepsi eşit).
    Market gruplarında kullanılmaz: orada ağırlık mağaza tablosundan hesaplanır."""
    _dosya_degisikligi_izni(proje)
    if grup in market_gruplari(proje):
        raise GirisHatasi(f"'{grup}' bir market grubu; ağırlıkları mağaza payları tablosundan düzenlenir.")
    ayar = ayarlari_oku(proje)
    satirlar = grup_agirliklari(proje, grup)
    aktif = {u["urun_id"] for u in satirlar if aktif_mi(u)}
    yeni = {uid: sayi(a, f"{uid} ağırlığı") for uid, a in agirliklar.items()}
    if any(v <= 0 for uid, v in yeni.items() if uid in aktif):
        raise GirisHatasi("Aktif ürünlerin ağırlığı sıfırdan büyük olmalı (ürünü çıkarmak için pasif yapın).")
    aktif_deger = [yeni.get(uid) for uid in aktif]
    if None in aktif_deger:
        raise GirisHatasi("Gruptaki her aktif ürün için ağırlık girilmeli.")
    toplam = sum(aktif_deger)
    if len(set(aktif_deger)) > 1 and abs(toplam - 1) > TOLERANS:
        raise GirisHatasi(f"Aktif ürünlerin ağırlık toplamı {toplam:.3f}; 1 olmalı (ör. 0.5 + 0.3 + 0.2).")
    yazilacak = {}
    for dosya in {u["_dosya"] for u in satirlar}:
        yol = proje / dosya
        alanlar, tum = _dosya_oku(yol)
        for s in tum:
            if s["urun_id"] in yeni:
                s["agirlik"] = f"{yeni[s['urun_id']].normalize():f}"
        yazilacak[yol] = (alanlar, tum)
    _guvenli_yaz(proje, yazilacak)


# ---------------------------------------------------------------------------
# 3) KATEGORİ AĞIRLIKLARI (ayarlar.yaml — açıklama satırları korunur)
# ---------------------------------------------------------------------------
def kategori_agirliklari(proje: Path) -> tuple[dict, dict]:
    ayar = ayarlari_oku(proje)
    return dict(ayar["anket_kategorisi_agirliklari"]), {k: dict(v) for k, v in ayar["alt_kategori_agirliklari"].items()}


def kategori_agirliklarini_kaydet(proje: Path, anket: dict, alt: dict) -> None:
    _dosya_degisikligi_izni(proje)
    from ruamel.yaml import YAML
    anket = {k: sayi(v, f"{k} ağırlığı") for k, v in anket.items()}
    if set(anket) != ANKET_KATEGORILERI:
        raise GirisHatasi(f"Anket kategorileri değiştirilemez: {sorted(ANKET_KATEGORILERI)}")
    if any(v < 0 for v in anket.values()) or abs(sum(anket.values()) - 1) > TOLERANS:
        raise GirisHatasi(f"Anket kategorisi ağırlıklarının toplamı {sum(anket.values()):.3f}; 1 olmalı.")
    for kat, altlar in alt.items():
        degerler = {k: sayi(v, f"{kat}/{k}") for k, v in altlar.items()}
        if any(v < 0 for v in degerler.values()) or abs(sum(degerler.values()) - 1) > TOLERANS:
            raise GirisHatasi(f"'{kat}' alt kategori ağırlıklarının toplamı {sum(degerler.values()):.3f}; 1 olmalı.")
        alt[kat] = degerler
    yaml = YAML()
    yaml.preserve_quotes = True
    yol = proje / "config/ayarlar.yaml"
    veri = yaml.load(yol.read_text(encoding="utf-8"))
    for k, v in anket.items():
        veri["anket_kategorisi_agirliklari"][k] = float(v)
    for kat, altlar in alt.items():
        for k, v in altlar.items():
            veri["alt_kategori_agirliklari"][kat][k] = float(v)
    with yol.open("w", encoding="utf-8") as f:
        yaml.dump(veri, f)


# ---------------------------------------------------------------------------
# 4) ONAY BEKLEYEN EŞLEŞMELER
# ---------------------------------------------------------------------------
def _ham_dosyadaki_kod(proje: Path, ham_dosya: str | None, ad: str | None, bolum: str | None) -> str | None:
    """Ham çekim dosyasında bu ad ve bölümdeki ürünün site kodu; dosya yoksa (internetteki kopya) None."""
    ham = proje / ham_dosya if ham_dosya else None
    if not (ham and ad and ham.exists()):
        return None
    try:
        veri = json.loads(ham.read_text(encoding="utf-8"))
        return next((o.get("site_urun_kodu") for o in veri.get("ogeler", [])
                     if o["ad"] == ad and o.get("bolum") == bolum), None)
    except (OSError, ValueError):
        return None


def onay_bekleyenler(proje: Path) -> list[dict]:
    """Aktif ürünlerden EN SON gözlemi 'kontrol_edilmeli' olanlar: otomatik çekimde eşleşmesi belirsiz
    kalanlar ve tarayıcıdan okunurken önerilen muadiller (veri_kaynagi 'manuel'). Fiyatı bulunan satırlar
    onaylanabilir; onaylanınca o gözlem endekse girer."""
    from .katalog import urun_ili
    ayar = ayarlari_oku(proje)
    katalog = {u["urun_id"]: u for u in urunleri_oku(proje, ayar) if aktif_mi(u)}
    g, c, u = vt.fiyat_gozlemleri, vt.sayfa_cekimleri, vt.urunler
    with _motor(proje, ayar).connect() as bag:
        son = (select(g.c.urun_id, func.max(g.c.gozlem_id).label("gid"))
               .where(g.c.veri_kaynagi.in_(["otomatik", "manuel"]) & (g.c.gecersiz == 0))
               .group_by(g.c.urun_id).subquery())
        satirlar = bag.execute(
            select(g, c.c.ham_dosya, u.c.menu_adi)
            .join(son, g.c.gozlem_id == son.c.gid).join(c, g.c.cekim_id == c.c.cekim_id, isouter=True)
            .join(u, g.c.urun_id == u.c.urun_id, isouter=True)
            .where(g.c.durum == "kontrol_edilmeli")).mappings().all()
        sonuc = []
        for s in satirlar:
            k = katalog.get(s["urun_id"])
            if k is None:
                continue
            kod = _ham_dosyadaki_kod(proje, s["ham_dosya"], s["bulunan_ad"], s["bulunan_bolum"])
            onceki = vt.son_gecerli_gozlem(bag, s["urun_id"])
            aranan = k.get("menu_adi") or s["menu_adi"] or k.get("urun")
            # Elle girilen fiyatta menü eşleşmesi yoktur: ürünün kendisi girilmiştir. Bulunan ad yoksa
            # katalogdaki ad kullanılır; böylece onay kataloğu değiştirmez, yalnız fiyatı geçerli yapar.
            bulunan = s["bulunan_ad"] or (aranan if s["veri_kaynagi"] == "manuel" else None)
            sonuc.append({"gozlem_id": s["gozlem_id"], "urun_id": s["urun_id"], "il": urun_ili(k),
                          "isletme": k.get("marka_isletme"), "urun": k.get("urun"),
                          "aranan": aranan,
                          "bulunan_ad": bulunan, "katalog_adi_kullanildi": bulunan != s["bulunan_ad"], "bolum": s["bulunan_bolum"], "site_urun_kodu": kod,
                          "odenen": s["raf_fiyati"], "liste": s["normal_fiyat"],
                          "onceki": onceki["raf_fiyati"] if onceki else None,
                          "skor": s["eslesme_skoru"], "neden": (s["notlar"] or "").strip(),
                          "ham_dosya": s["ham_dosya"], "tarih": s["gozlem_tarihi"],
                          "onaylanabilir": bool(bulunan) and s["raf_fiyati"] is not None})
    return sorted(sonuc, key=lambda r: (r["il"], r["isletme"] or "", r["urun"] or ""))


def eslesmeleri_onayla(proje: Path, gozlem_idler: list[int], onaylayan: str = "") -> list[str]:
    """Seçilen bekleyen eşleşmeleri onaylar. Her yerde (internetteki kopyada da) çalışır:
    1) gözlem 'gecerli' olur, o haftanın fiyatı endekse girer;
    2) menüdeki ad veritabanına onay olarak yazılır; sitede eklenmiş (veritabanındaki) ürünlerde
       kataloğa hemen, katalog DOSYASINDAKİ ürünlerde bilgisayarda (şimdi ya da haftalık çekimin
       başında) işlenir. Böylece sonraki haftalarda ürün yeniden onaya düşmez."""
    if not gozlem_idler:
        raise GirisHatasi("Onaylanacak satır seçilmedi.")
    bekleyen = {r["gozlem_id"]: r for r in onay_bekleyenler(proje)}
    secilen = [bekleyen[i] for i in gozlem_idler if i in bekleyen]
    if not secilen:
        raise GirisHatasi("Seçilen satırlar artık onay beklemiyor (sayfayı yenileyin).")
    olmaz = [r["urun_id"] for r in secilen if not r["onaylanabilir"]]
    if olmaz:
        raise GirisHatasi("Menüde ad ya da fiyat bulunamayan satır onaylanamaz: " + ", ".join(olmaz))
    ayar = ayarlari_oku(proje)
    zaman, g, o = vt.simdi(), vt.fiyat_gozlemleri, vt.eslesme_onaylari
    kisi = (onaylayan or "").strip() or "yönetim ekranı"
    mesajlar = []
    with _motor(proje, ayar).begin() as bag:
        for r in secilen:
            bag.execute(update(g).where((g.c.gozlem_id == r["gozlem_id"]) & (g.c.durum == "kontrol_edilmeli"))
                        .values(durum="gecerli", notlar=((r["neden"] + " ") if r["neden"] else "")
                                + f"[eşleşme onaylandı: {kisi}, {zaman[:10]}]"))
            if not r.get("katalog_adi_kullanildi"):     # elle girişte katalogda değişecek ad yok
                bag.execute(insert(o).values(urun_id=r["urun_id"], gozlem_id=r["gozlem_id"], bulunan_ad=r["bulunan_ad"],
                                             site_urun_kodu=r["site_urun_kodu"], onaylayan=kisi, zaman=zaman,
                                             kataloga_islendi=0))
            mesajlar.append(f"{r['isletme']} – {r['urun']}: “{r['bulunan_ad']}” onaylandı ({r['odenen']} TL endekse girer)")
    mesajlar += bekleyen_onaylari_kataloga_isle(proje)
    return mesajlar


def bekleyen_onaylari_kataloga_isle(proje: Path) -> list[str]:
    """Henüz kataloğa yazılmamış onayları işler: menu_adi ve site_urun_kodu güncellenir.
    Veritabanındaki (sitede eklenmiş) ürünler her yerde, katalog dosyasındaki ürünler yalnız
    bilgisayarda işlenir; internetteki kopyada bunlar bekler (haftalık çekim başında işlenir)."""
    from .katalog import onbellek_temizle
    from .onay import islenecek_kod, kataloga_isle
    ayar = ayarlari_oku(proje)
    o, k = vt.eslesme_onaylari, vt.katalog_ekleri
    mesajlar, bulut = [], bulut_modu(proje)
    with _motor(proje, ayar).begin() as bag:
        bekleyen = bag.execute(select(o).where(o.c.kataloga_islendi == 0).order_by(o.c.onay_id)).mappings().all()
        if not bekleyen:
            return []
        son = {r["urun_id"]: dict(r) for r in bekleyen}   # aynı ürün birden çok kez onaylandıysa sonuncusu
        # İnternetten verilen onayda ürün kodu boştur (orada ham çekim dosyası yok); buradaki dosyadan bul.
        g, c = vt.fiyat_gozlemleri, vt.sayfa_cekimleri
        kodsuz = {r["gozlem_id"]: r for r in son.values() if not r["site_urun_kodu"] and r["gozlem_id"]}
        for h in bag.execute(select(g.c.gozlem_id, g.c.bulunan_bolum, c.c.ham_dosya)
                             .join(c, g.c.cekim_id == c.c.cekim_id)
                             .where(g.c.gozlem_id.in_(list(kodsuz)))).mappings():
            r = kodsuz[h["gozlem_id"]]
            r["site_urun_kodu"] = _ham_dosyadaki_kod(proje, h["ham_dosya"], r["bulunan_ad"], h["bulunan_bolum"])
        islenen_urunler = set()
        db_satirlari = {r["urun_id"]: r for r in bag.execute(select(k).where(k.c.urun_id.in_(list(son)))).mappings()}
        for uid, r in son.items():
            if uid in db_satirlari:
                s = json.loads(db_satirlari[uid]["satir"])
                s["site_urun_kodu"] = islenecek_kod(s, r["bulunan_ad"], r["site_urun_kodu"])
                s["menu_adi"] = r["bulunan_ad"]
                bag.execute(update(k).where(k.c.urun_id == uid)
                            .values(satir=json.dumps(s, ensure_ascii=False), guncellenme_zamani=vt.simdi()))
                islenen_urunler.add(uid)
                mesajlar.append(f"{uid}: katalogdaki menü adı “{r['bulunan_ad']}” oldu")
        dosyadakiler = {uid: r for uid, r in son.items() if uid not in islenen_urunler}
        if dosyadakiler and not bulut:
            degisen = kataloga_isle(proje, {uid: {"onerilen_menu_adi": r["bulunan_ad"],
                                                 "site_urun_kodu": r["site_urun_kodu"] or ""}
                                           for uid, r in dosyadakiler.items()})
            mesajlar += degisen
            islenen_urunler |= set(dosyadakiler)  # katalogda artık olmayan ürünün onayı da kapanır
        elif dosyadakiler:
            mesajlar.append(f"{len(dosyadakiler)} ürünün menü adı katalog dosyasında; bilgisayardaki haftalık "
                            "çekimin başında kataloğa işlenecek.")
        if islenen_urunler:
            bag.execute(update(o).where((o.c.kataloga_islendi == 0) & o.c.urun_id.in_(list(islenen_urunler)))
                        .values(kataloga_islendi=1, islendi_zamani=vt.simdi()))
    onbellek_temizle()
    return mesajlar


# ---------------------------------------------------------------------------
# 5) KATALOG: ÜRÜN EKLE / AKTİF-PASİF
# ---------------------------------------------------------------------------
def _slug(metin: str) -> str:
    from .eslestirme import normalize
    return normalize(metin).replace(" ", "_")


def urun_kimligi_oner(marka: str, urun: str, il: str | None = None) -> str:
    """marka__urun; İstanbul dışındaki ürünlerde sonuna il eklenir (aynı zincirin aynı ürünü
    Ankara'da da izlenince kimlikler çakışmasın): migros__sut_1_l_ankara."""
    ek = f"_{il}" if il and il not in ("istanbul", TUM_ILLER) else ""
    return f"{_slug(marka)}__{_slug(urun)}{ek}"


# Ürün tablosu (Excel/CSV) başlıkları: Türkçe başlıklar da kabul edilir
URUN_BASLIKLARI = {
    "il": "il", "sehir": "il", "şehir": "il",
    "isletme": "marka_isletme", "işletme": "marka_isletme", "marka_isletme": "marka_isletme", "marka": "marka_isletme",
    "market": "marka_isletme", "isletme / market": "marka_isletme", "işletme / market": "marka_isletme",
    "urun": "urun", "ürün": "urun", "grup": "grup",
    "birim": "birim_turu", "birim_turu": "birim_turu", "birim türü": "birim_turu",
    "miktar": "birim_miktar", "birim_miktar": "birim_miktar", "birim miktar": "birim_miktar",
    "siklik": "cekim_sikligi", "sıklık": "cekim_sikligi", "cekim_sikligi": "cekim_sikligi",
    "magaza": "magaza", "mağaza": "magaza", "agirlik": "agirlik", "ağırlık": "agirlik",
    "baz fiyat": "baz_fiyat_tl", "baz_fiyat_tl": "baz_fiyat_tl", "baz fiyat (tl)": "baz_fiyat_tl",
    "baz tarih": "baz_tarih", "baz_tarih": "baz_tarih", "not": "not", "aciklama": "not", "açıklama": "not",
    "baglanti": "kaynak_url", "bağlantı": "kaynak_url", "kaynak_url": "kaynak_url", "urun_id": "urun_id",
    "aktif": "aktif",
    "menü adı": "menu_adi", "menu adi": "menu_adi", "menu_adi": "menu_adi", "menüdeki ad": "menu_adi",
    "boy": "boy", "sıcaklık": "sicaklik", "sicaklik": "sicaklik",
}


def _otomatik_kaynak(url: str) -> dict:
    """Bağlantı bir yemek sitesinin ŞUBE sayfasıysa ürün otomatik çekilir:
    yemeksepeti.com/restaurant/<kod>/... ya da tgoyemek.com/restoranlar/<no>."""
    m = re.search(r"yemeksepeti\.com/restaurant/([a-z0-9]+)(?:/|$)", url or "")
    if m:
        return {"platform": "yemeksepeti", "sube_kodu": m.group(1), "veri_girisi": "otomatik"}
    m = re.search(r"tgoyemek\.com/restoranlar/(\d+)", url or "")
    if m:
        return {"platform": "trendyol_go", "sube_kodu": m.group(1), "veri_girisi": "otomatik"}
    return {}
SABLON_SUTUNLARI = ["il", "işletme / market", "ürün", "grup", "birim", "miktar", "sıklık", "mağaza",
                    "baz fiyat", "not"]
_SIKLIK_ADLARI = {"haftalık": "haftalik", "haftalik": "haftalik", "aylık": "aylik", "aylik": "aylik"}
# Ürünün yazılacağı katalog dosyası (sitede eklenince yalnız bilgi amaçlıdır)
_KATEGORI_DOSYASI = {"yemek": "config/katalog/yeme_icme_manuel.csv", "barinma": "config/katalog/barinma.csv",
                     "ulasim": "config/katalog/ulasim.csv", "sosyal_yasam": "config/katalog/egitim_dijital_sosyal.csv",
                     "kirtasiye": "config/katalog/kirtasiye.csv", "saglik": "config/katalog/market.csv"}


def _il_kodu(ayar: dict, deger: str) -> str:
    """'İstanbul', 'ankara', 'Tüm iller' -> istanbul / ankara / tum"""
    from .eslestirme import normalize
    d = normalize(deger or "").replace(" ", "")
    for kod, bilgi in iller(ayar).items():
        if d in (normalize(kod).replace(" ", ""), normalize(bilgi["ad"]).replace(" ", "")):
            return kod
    if d in ("tum", "tumiller", "hepsi", "hepsiiller"):
        return TUM_ILLER
    return (deger or "").strip().lower()


def _katalog_dosyasi_sec(ayar: dict, satir: dict, market: set[str]) -> str:
    istenen = (satir.get("katalog_dosyasi") or "").strip()
    if istenen:
        if istenen not in ayar["katalog_dosyalari"]:
            raise GirisHatasi(f"Bilinmeyen katalog dosyası: {istenen}")
        return istenen
    if (satir.get("magaza") or "").strip() or satir["grup"] in market:
        aday = "config/katalog/market.csv"
    else:
        aday = _KATEGORI_DOSYASI.get(satir["anket_kategorisi"], "")
    return aday if aday in ayar["katalog_dosyalari"] else ayar["katalog_dosyalari"][0]


def _urun_satiri_hazirla(ayar: dict, satir: dict, gruplar_: dict[str, dict], market: set[str]) -> tuple[str, dict]:
    """Kullanıcının girdiği satırı denetleyip katalog satırına çevirir. Döndürür: (katalog dosyası, satır)."""
    satir = {k: ("" if v is None else str(v).strip()) for k, v in satir.items()}
    satir["il"] = _il_kodu(ayar, satir.get("il", ""))
    if satir.get("grup") and not satir.get("anket_kategorisi"):
        g = gruplar_.get(satir["grup"])
        if g is None:
            raise GirisHatasi(f"'{satir['grup']}' grubu tanımlı değil (gruplar: config/gruplar.csv).")
        satir["anket_kategorisi"] = g["anket_kategorisi"]
    satir["birim_turu"] = satir.get("birim_turu", "").lower()
    satir["cekim_sikligi"] = _SIKLIK_ADLARI.get(satir.get("cekim_sikligi", "").lower(),
                                                 satir.get("cekim_sikligi", "").lower())
    satir["magaza"] = satir.get("magaza", "").lower().replace("ş", "s").replace("ı", "i").replace("i̇", "i")
    otomatik = {} if satir.get("platform") else _otomatik_kaynak(satir.get("kaynak_url", ""))
    if otomatik:                     # yemek sitesi şubesi: haftalık çekimde otomatik okunur
        satir.update(otomatik)
        satir["menu_adi"] = satir.get("menu_adi") or satir.get("urun", "")
        satir["sicaklik"] = satir.get("sicaklik", "").lower().replace("ı", "i").replace("ğ", "g")
    for alan, ad in (("marka_isletme", "işletme / market"), ("urun", "ürün"), ("il", "il"), ("grup", "grup"),
                     ("anket_kategorisi", "kategori"), ("birim_turu", "birim"), ("birim_miktar", "miktar"),
                     ("cekim_sikligi", "sıklık")):
        if not satir.get(alan):
            raise GirisHatasi(f"'{ad}' alanı boş bırakılamaz ({alan}).")
    if satir["il"] not in [*iller(ayar), TUM_ILLER]:
        raise GirisHatasi(f"Geçersiz il: {satir['il']} (İstanbul, Ankara, İzmir ya da 'Tüm iller').")
    if satir["anket_kategorisi"] not in ANKET_KATEGORILERI:
        raise GirisHatasi("Geçersiz anket kategorisi.")
    if satir["birim_turu"] not in BIRIM_TURLERI:
        raise GirisHatasi(f"Geçersiz birim '{satir['birim_turu']}': {', '.join(sorted(BIRIM_TURLERI))}.")
    if satir["cekim_sikligi"] not in SIKLIKLAR:
        raise GirisHatasi("Sıklık 'haftalık' ya da 'aylık' olmalı.")
    miktar = sayi(satir["birim_miktar"], "Miktar")
    baz = sayi(satir["baz_fiyat_tl"], "Baz fiyat") if satir.get("baz_fiyat_tl") else None
    uid = satir.get("urun_id") or urun_kimligi_oner(satir["marka_isletme"], satir["urun"], satir["il"])
    if not re.fullmatch(r"[a-z0-9_]+__[a-z0-9_]+", uid):
        raise GirisHatasi(f"Ürün kimliği biçimi hatalı: {uid}")
    dosya = _katalog_dosyasi_sec(ayar, satir, market)
    yeni = {k: v for k, v in satir.items() if k not in ("katalog_dosyasi",) and not k.startswith("_")}
    yeni.update({"urun_id": uid, "aktif": satir.get("aktif") or "evet",
                 "platform": satir.get("platform") or "manuel",
                 "veri_girisi": satir.get("veri_girisi") or "manuel",
                 "agirlik": satir.get("agirlik") or "1", "kaynak_url": satir.get("kaynak_url", ""),
                 "birim_miktar": f"{miktar.normalize():f}",
                 "baz_fiyat_tl": f"{baz:.2f}" if baz is not None else "",
                 "baz_tarih": (satir.get("baz_tarih") or date.today().isoformat()) if baz is not None else ""})
    return dosya, yeni


def urunleri_ekle(proje: Path, satirlar: list[dict], ekleyen: str = "") -> list[str]:
    """Kataloğa bir ya da birçok yeni ürün ekler ; ya hepsi eklenir ya hiçbiri.

    Bilgisayarda katalog CSV'lerine yazılır. İnternetteki kopyada (ENFLASYON_BULUT=1) disk kalıcı
    olmadığı için veritabanına (katalog_ekleri) yazılır; katalog okunurken CSV'lerle birleşir.
    Bir satırda hata varsa hiçbiri kaydedilmez; bütün hatalar satır numarasıyla bildirilir."""
    import json

    from .katalog import market_gruplari_bul, magaza_tablosu_oku, onbellek_temizle
    if not satirlar:
        raise GirisHatasi("Eklenecek ürün yok.")
    ayar = ayarlari_oku(proje)
    mevcut = urunleri_oku(proje, ayar)
    gruplar_ = {g["grup"]: g for g in katalog_oku(proje / ayar["gruplar_dosyasi"])}
    market = market_gruplari_bul(mevcut, magaza_tablosu_oku(proje, ayar)[0])
    var = {u["urun_id"] for u in mevcut}
    hazir, hatalar = [], []
    for i, satir in enumerate(satirlar, start=1):
        on = f"Satır {i}: " if len(satirlar) > 1 else ""
        try:
            dosya, yeni = _urun_satiri_hazirla(ayar, satir, gruplar_, market)
        except GirisHatasi as e:
            hatalar.append(on + str(e))
            continue
        if yeni["urun_id"] in var:
            hatalar.append(on + f"'{yeni['urun_id']}' kimliği zaten var. Ürün adını farklılaştırın "
                                "(ör. gramaj, şube adı).")
            continue
        var.add(yeni["urun_id"])
        hazir.append((dosya, yeni))
    if hatalar:
        raise GirisHatasi("Hiçbir ürün eklenmedi:\n" + "\n".join(hatalar))

    if bulut_modu(proje):
        ek = [{**y_, "_dosya": d, "_yer": f"yeni ürün ({y_['urun_id']})"} for d, y_ in hazir]
        kontrol = [str(b) for b in kontrol_et(proje, sessiz=True, ek_urunler=ek) if b.seviye == "HATA"]
        if kontrol:
            raise GirisHatasi("Değişiklik kaydedilmedi, katalog kontrolü hata verdi:\n" + "\n".join(kontrol))
        zaman = vt.simdi()
        with _motor(proje, ayar).begin() as bag:
            bag.execute(insert(vt.katalog_ekleri), [
                {"urun_id": y_["urun_id"], "katalog_dosyasi": d, "satir": json.dumps(y_, ensure_ascii=False),
                 "ekleyen": (ekleyen or "").strip() or None, "eklenme_zamani": zaman, "guncellenme_zamani": zaman}
                for d, y_ in hazir])
        onbellek_temizle()
    else:
        yazilacak: dict[Path, tuple[list[str], list[dict]]] = {}
        for dosya, yeni in hazir:
            yol = proje / dosya
            if yol not in yazilacak:
                yazilacak[yol] = _dosya_oku(yol)
            alanlar, tum = yazilacak[yol]
            for a in yeni:
                if a not in alanlar:
                    alanlar.append(a)
            tum.append({a: yeni.get(a, "") for a in alanlar})
        _guvenli_yaz(proje, yazilacak)
    return [y_["urun_id"] for _, y_ in hazir]


def urun_ekle(proje: Path, katalog_dosyasi: str | None, satir: dict, ekleyen: str = "") -> str:
    """Kataloğa tek ürün ekler (bkz. urunleri_ekle). katalog_dosyasi boşsa gruba göre seçilir."""
    return urunleri_ekle(proje, [{**satir, "katalog_dosyasi": katalog_dosyasi or ""}], ekleyen)[0]


def urun_tablosu_oku(icerik: bytes, dosya_adi: str) -> list[dict]:
    """Excel (.xlsx) ya da CSV ürün tablosunu satırlara çevirir. Türkçe başlıklar kabul edilir
    (il, işletme / market, ürün, grup, birim, miktar, sıklık, mağaza, baz fiyat, not); boş satırlar atlanır."""
    import pandas as pd
    ad = (dosya_adi or "").lower()
    try:
        if ad.endswith((".xlsx", ".xlsm", ".xls")):
            df = pd.read_excel(io.BytesIO(icerik), dtype=str, sheet_name=0)
        else:
            metin = icerik.decode("utf-8-sig") if isinstance(icerik, bytes) else icerik
            ayirici = ";" if metin.split("\n", 1)[0].count(";") > metin.split("\n", 1)[0].count(",") else ","
            df = pd.read_csv(io.StringIO(metin), dtype=str, sep=ayirici)
    except Exception as e:  # bozuk dosya
        raise GirisHatasi(f"Dosya okunamadı ({type(e).__name__}). Şablondaki gibi .xlsx ya da .csv yükleyin.") from None
    sutunlar = {}
    for c in df.columns:
        anahtar = URUN_BASLIKLARI.get(str(c).strip().lower())
        if anahtar:
            sutunlar[c] = anahtar
    eksik = {"il", "marka_isletme", "urun", "grup", "birim_turu", "birim_miktar"} - set(sutunlar.values())
    if eksik:
        raise GirisHatasi("Tabloda şu sütunlar yok: " + ", ".join(sorted(eksik)) + ". Şablonu kullanın.")
    satirlar = []
    for _, r in df.rename(columns=sutunlar)[list(dict.fromkeys(sutunlar.values()))].iterrows():
        satir = {k: ("" if pd.isna(v) else str(v).strip()) for k, v in r.items()}
        if not any(satir.values()):
            continue
        satir.setdefault("cekim_sikligi", "")
        satir["cekim_sikligi"] = satir["cekim_sikligi"] or "haftalik"
        satirlar.append(satir)
    if not satirlar:
        raise GirisHatasi("Tabloda ürün satırı yok.")
    return satirlar


def urun_sablonu_xlsx(proje: Path) -> bytes:
    """Toplu ürün ekleme şablonu: örnek satırlar + açıklama sayfası (gruplar, birimler, iller)."""
    import pandas as pd
    ayar = ayarlari_oku(proje)
    ornek = pd.DataFrame([
        ["Ankara", "Migros", "Pınar Süt 1 L", "Süt", "ml", "1000", "haftalık", "migros", "", "Çankaya şubesi"],
        ["İzmir", "Kampüs Kantini (Ege Ü.)", "Çay (ince belli)", "Çay ve soğuk içecek", "porsiyon", "1", "haftalık",
         "", "15", ""],
        ["Ankara", "ODTÜ çevresi · Bahçelievler Mah.", "Kiralık konut ilan m² fiyatı", "Kira – şehir geneli", "m2",
         "1", "aylık", "", "", "emlak sitesindeki ilanların medyanı"],
    ], columns=SABLON_SUTUNLARI)
    gruplar_ = pd.DataFrame(katalog_oku(proje / ayar["gruplar_dosyasi"]))[["grup", "anket_kategorisi", "alt_kategori",
                                                                            "birim_fiyat_birimi"]]
    aciklama = pd.DataFrame([
        ("il", ", ".join(v["ad"] for v in iller(ayar).values()) + " ya da 'Tüm iller' (her ilde aynı fiyat)"),
        ("işletme / market", "Fiyatın gözlendiği yer; şube/kampüs adını yazın"),
        ("ürün", "Marka, boy, gramaj dahil; değişmeyecek biçimde"),
        ("grup", "'Gruplar' sayfasındaki adlardan biri, aynen"),
        ("birim", ", ".join(sorted(BIRIM_TURLERI)) + " (g/ml: paket büyüklüğü)"),
        ("miktar", "Paket büyüklüğü (ör. 500 g için 500; tek porsiyon için 1)"),
        ("sıklık", "haftalık ya da aylık"),
        ("mağaza", "Yalnız market ürünlerinde: bim, a101, sok, migros, carrefoursa"),
        ("baz fiyat", "İsteğe bağlı (TL)"),
        ("not", "İsteğe bağlı"),
    ], columns=["sütun", "ne yazılır"])
    tampon = io.BytesIO()
    with pd.ExcelWriter(tampon, engine="openpyxl") as yaz:
        ornek.to_excel(yaz, sheet_name="Ürünler", index=False)
        aciklama.to_excel(yaz, sheet_name="Açıklama", index=False)
        gruplar_.to_excel(yaz, sheet_name="Gruplar", index=False)
        for sayfa in yaz.book.worksheets:
            for sutun in sayfa.columns:
                uzunluk = max((len(str(h.value)) for h in sutun if h.value is not None), default=8)
                sayfa.column_dimensions[sutun[0].column_letter].width = min(max(10, uzunluk + 2), 70)
    return tampon.getvalue()


def aktiflik_degistir(proje: Path, urun_id: str, aktif: bool, neden: str) -> None:
    import json

    from .katalog import onbellek_temizle
    if not (neden or "").strip():
        raise GirisHatasi("Neden zorunlu (ör. 'menüden kalktı', 'şube değişti').")
    ayar = ayarlari_oku(proje)
    not_ = f"{date.today().isoformat()}: {'aktif' if aktif else 'pasif'} — {neden.strip()}"
    if not bulut_modu(proje):
        for dosya in ayar["katalog_dosyalari"]:
            yol = proje / dosya
            if not yol.exists():
                continue
            alanlar, tum = _dosya_oku(yol)
            for s in tum:
                if s["urun_id"] == urun_id:
                    s["aktif"] = "evet" if aktif else "hayır"
                    s["not"] = f"{s['not']}; {not_}" if s.get("not") else not_
                    _guvenli_yaz(proje, {yol: (alanlar, tum)})
                    return
    # Sitede eklenmiş (veritabanındaki) ürün: her yerde değiştirilebilir
    k = vt.katalog_ekleri
    with _motor(proje, ayar).begin() as bag:
        r = bag.execute(select(k).where(k.c.urun_id == urun_id)).mappings().first()
        if r is not None:
            s = json.loads(r["satir"])
            s["aktif"] = "evet" if aktif else "hayır"
            s["not"] = f"{s['not']}; {not_}" if s.get("not") else not_
            bag.execute(update(k).where(k.c.urun_id == urun_id)
                        .values(satir=json.dumps(s, ensure_ascii=False), guncellenme_zamani=vt.simdi()))
            onbellek_temizle()
            return
    if bulut_modu(proje) and any(u["urun_id"] == urun_id for u in urunleri_oku(proje, ayar)):
        _dosya_degisikligi_izni(proje)      # katalog dosyasındaki ürün: internette değiştirilemez
    raise GirisHatasi(f"Katalogda böyle bir ürün yok: {urun_id}")


def veritabanindaki_urunleri_dosyalara_tasi(proje: Path) -> list[str]:
    """Sitede eklenip veritabanında duran ürünleri katalog CSV'lerine yazar ve veritabanından siler
    (`python -m enflasyon urunleri-dosyaya-tasi`; sonra değişiklik GitHub'a gönderilir). Döndürür: taşınan kimlikler."""
    from sqlalchemy import delete

    from .katalog import _dosyalardaki_urunler, onbellek_temizle, veritabanindaki_urunler
    _dosya_degisikligi_izni(proje)
    ayar = ayarlari_oku(proje)
    dosyada = {u["urun_id"] for u in _dosyalardaki_urunler(proje, ayar)}
    tasinacak = veritabanindaki_urunler(proje, ayar)
    if not tasinacak:
        return []
    yazilacak: dict[Path, tuple[list[str], list[dict]]] = {}
    for u in tasinacak:
        if u["urun_id"] in dosyada:
            continue
        yol = proje / (u["_dosya"] if u["_dosya"] in ayar["katalog_dosyalari"] else ayar["katalog_dosyalari"][0])
        if yol not in yazilacak:
            yazilacak[yol] = _dosya_oku(yol)
        alanlar, tum = yazilacak[yol]
        temiz = {k: v for k, v in u.items() if not k.startswith("_")}
        for a in temiz:
            if a not in alanlar:
                alanlar.append(a)
        tum.append({a: temiz.get(a, "") for a in alanlar})
    if yazilacak:
        _guvenli_yaz(proje, yazilacak)
    with _motor(proje, ayar).begin() as bag:
        bag.execute(delete(vt.katalog_ekleri).where(vt.katalog_ekleri.c.urun_id.in_([u["urun_id"] for u in tasinacak])))
    onbellek_temizle()
    return [u["urun_id"] for u in tasinacak]


def belge_getir(proje: Path, belge: str) -> tuple[str, bytes] | None:
    """'db:belgeler/<no>' biçimindeki kanıtı (dosya adı, içerik) olarak döndürür."""
    if not (belge or "").startswith(DB_BELGE_ONEKI):
        return None
    try:
        bid = int(belge.removeprefix(DB_BELGE_ONEKI))
    except ValueError:
        return None
    b = vt.belgeler
    with _motor(proje, ayarlari_oku(proje)).connect() as bag:
        s = bag.execute(select(b.c.dosya_adi, b.c.icerik).where(b.c.belge_id == bid)).first()
    return (s.dosya_adi, bytes(s.icerik)) if s else None
