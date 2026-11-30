"""
Yönetim işlemleri: ekibin kod ya da dosya düzenlemeden yaptığı her şey.

Bu modüldeki fonksiyonları hem yönetim ekranı (pano/app.py) hem de testler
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
    """İnternetteki (Streamlit Cloud) kopya mı? Orada disk kalıcı değildir: katalog ve
    ağırlık dosyalarına yazılmaz, kanıt dosyaları veritabanına kaydedilir."""
    import os
    deger = os.environ.get(BULUT_DEGISKENI) or (vt.env_dosyasi_oku(proje).get(BULUT_DEGISKENI, "") if proje else "")
    return deger.strip().lower() in ("1", "evet", "true", "yes")


def _dosya_degisikligi_izni(proje: Path) -> None:
    """İnternetteki kopyada katalog/ağırlık DOSYALARINI değiştiren işlemleri durdurur."""
    if bulut_modu(proje):
        raise GirisHatasi("Bu değişiklik internetteki kopyada yapılamaz: katalog ve ağırlık dosyaları "
                          "orada kalıcı değildir. Bilgisayardaki panodan yapıp GitHub'a gönderin.")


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
    """{urun_id: ağırlık} — gruptaki AKTİF ürünlerin toplamı 1 olmalı (ya da hepsi eşit).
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
def onay_bekleyenler(proje: Path) -> list[dict]:
    """Her ürünün EN SON otomatik gözlemi 'kontrol_edilmeli' ise listeler."""
    ayar = ayarlari_oku(proje)
    g, c, u = vt.fiyat_gozlemleri, vt.sayfa_cekimleri, vt.urunler
    with _motor(proje, ayar).connect() as bag:
        son = (select(g.c.urun_id, func.max(g.c.gozlem_id).label("gid"))
               .where((g.c.veri_kaynagi == "otomatik") & (g.c.gecersiz == 0)).group_by(g.c.urun_id).subquery())
        satirlar = bag.execute(
            select(g, c.c.ham_dosya, u.c.menu_adi, u.c.aktif)
            .join(son, g.c.gozlem_id == son.c.gid).join(c, g.c.cekim_id == c.c.cekim_id, isouter=True)
            .join(u, g.c.urun_id == u.c.urun_id)
            .where((g.c.durum == "kontrol_edilmeli") & (u.c.aktif == 1))).mappings().all()
        sonuc = []
        for s in satirlar:
            kod = None
            if s["ham_dosya"] and s["bulunan_ad"] and (proje / s["ham_dosya"]).exists():
                ham = json.loads((proje / s["ham_dosya"]).read_text(encoding="utf-8"))
                kod = next((o["site_urun_kodu"] for o in ham["ogeler"]
                            if o["ad"] == s["bulunan_ad"] and o.get("bolum") == s["bulunan_bolum"]), None)
            onceki = vt.son_gecerli_gozlem(bag, s["urun_id"])
            sonuc.append({"urun_id": s["urun_id"], "aranan": s["menu_adi"], "bulunan_ad": s["bulunan_ad"],
                          "bolum": s["bulunan_bolum"], "site_urun_kodu": kod, "odenen": s["raf_fiyati"],
                          "liste": s["normal_fiyat"], "onceki": onceki["raf_fiyati"] if onceki else None,
                          "skor": s["eslesme_skoru"], "neden": (s["notlar"] or "").strip(),
                          "ham_dosya": s["ham_dosya"], "tarih": s["gozlem_tarihi"]})
    return sonuc


def eslesmeleri_onayla(proje: Path, secilenler: list[dict]) -> list[str]:
    """Seçilen eşleşmeleri kataloğa işler ve ilgili ham sayfaları yeniden eşleştirir."""
    _dosya_degisikligi_izni(proje)
    from .cekim import yeniden_isle
    from .onay import kataloga_isle
    if not secilenler:
        raise GirisHatasi("Onaylanacak satır seçilmedi.")
    eksik = [s["urun_id"] for s in secilenler if not s.get("bulunan_ad")]
    if eksik:
        raise GirisHatasi(f"Bulunan adı olmayan satır onaylanamaz: {', '.join(eksik)}")
    degisiklikler = kataloga_isle(proje, {s["urun_id"]: {"onerilen_menu_adi": s["bulunan_ad"],
                                                         "site_urun_kodu": s.get("site_urun_kodu") or ""}
                                          for s in secilenler})
    hatalar = [str(b) for b in kontrol_et(proje, sessiz=True) if b.seviye == "HATA"]
    if hatalar:
        raise GirisHatasi("Onay işlendi ama katalog kontrolü hata verdi:\n" + "\n".join(hatalar))
    dosyalar = sorted({proje / s["ham_dosya"] for s in secilenler if s.get("ham_dosya")})
    if dosyalar:
        yeniden_isle(proje, dosyalar)
    return degisiklikler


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


def urun_ekle(proje: Path, katalog_dosyasi: str, satir: dict) -> str:
    """Kataloğa yeni ürün ekler (çoğunlukla manuel ürünler: simit, çay, KYK ...)."""
    _dosya_degisikligi_izni(proje)
    ayar = ayarlari_oku(proje)
    if katalog_dosyasi not in ayar["katalog_dosyalari"]:
        raise GirisHatasi(f"Bilinmeyen katalog dosyası: {katalog_dosyasi}")
    for alan in ("marka_isletme", "urun", "il", "anket_kategorisi", "grup", "birim_turu", "birim_miktar",
                 "cekim_sikligi"):
        if not str(satir.get(alan) or "").strip():
            raise GirisHatasi(f"'{alan}' alanı boş bırakılamaz.")
    if satir["il"] not in [*iller(ayar), TUM_ILLER]:
        raise GirisHatasi(f"Geçersiz il: {satir['il']}")
    if satir["anket_kategorisi"] not in ANKET_KATEGORILERI:
        raise GirisHatasi("Geçersiz anket kategorisi.")
    if satir["birim_turu"] not in BIRIM_TURLERI or satir["cekim_sikligi"] not in SIKLIKLAR:
        raise GirisHatasi("Geçersiz birim türü ya da çekim sıklığı.")
    uid = satir.get("urun_id") or urun_kimligi_oner(satir["marka_isletme"], satir["urun"], satir["il"])
    if not re.fullmatch(r"[a-z0-9_]+__[a-z0-9_]+", uid):
        raise GirisHatasi(f"Ürün kimliği biçimi hatalı: {uid}")
    if any(u["urun_id"] == uid for u in urunleri_oku(proje, ayar)):
        raise GirisHatasi(f"'{uid}' kimliği zaten var. Ürün adını ya da kimliği farklılaştırın.")
    yol = proje / katalog_dosyasi
    alanlar, tum = _dosya_oku(yol)
    for ek in ("il", "site_urun_kodu", "veri_girisi"):
        if ek not in alanlar:
            alanlar.append(ek)
    yeni = {a: "" for a in alanlar}
    yeni.update({k: str(v) for k, v in satir.items() if k in alanlar and v is not None})
    yeni.update({"urun_id": uid, "aktif": satir.get("aktif") or "evet",
                 "platform": satir.get("platform") or "manuel",
                 "veri_girisi": satir.get("veri_girisi") or "manuel",
                 "agirlik": str(satir.get("agirlik") or 1),
                 "birim_miktar": f"{sayi(satir['birim_miktar'], 'Birim miktar').normalize():f}"})
    tum.append(yeni)
    _guvenli_yaz(proje, {yol: (alanlar, tum)})
    return uid


def aktiflik_degistir(proje: Path, urun_id: str, aktif: bool, neden: str) -> None:
    _dosya_degisikligi_izni(proje)
    if not (neden or "").strip():
        raise GirisHatasi("Neden zorunlu (ör. 'menüden kalktı', 'şube değişti').")
    ayar = ayarlari_oku(proje)
    for dosya in ayar["katalog_dosyalari"]:
        yol = proje / dosya
        if not yol.exists():
            continue
        alanlar, tum = _dosya_oku(yol)
        for s in tum:
            if s["urun_id"] == urun_id:
                s["aktif"] = "evet" if aktif else "hayır"
                not_ = f"{date.today().isoformat()}: {'aktif' if aktif else 'pasif'} — {neden.strip()}"
                s["not"] = f"{s['not']}; {not_}" if s.get("not") else not_
                _guvenli_yaz(proje, {yol: (alanlar, tum)})
                return
    raise GirisHatasi(f"Katalogda böyle bir ürün yok: {urun_id}")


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
