"""
Katalog CSV'lerini ve ayarlar.yaml'ı okuyup KONTROL eden modül.

Çalıştırmak için (proje klasöründeyken):
    python -m enflasyon.katalog

Ekip arkadaşları katalogda değişiklik yaptıktan sonra bunu çalıştırmalı.
"HATA" satırları düzeltilmeden çekim başlamaz; "UYARI" satırları bilgi amaçlıdır.
"""
from __future__ import annotations

import csv
import json
import re
import sys
import time
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

import yaml  # pip install pyyaml

# Katalogda olması zorunlu sütunlar. Diğerleri (site_urun_kodu, veri_girisi,
# boy ...) isteğe bağlıdır; yoksa boş kabul edilir.
ZORUNLU_SUTUNLAR = [
    "urun_id", "aktif", "il", "anket_kategorisi", "grup", "marka_isletme", "urun",
    "birim_turu", "birim_miktar", "platform", "kaynak_url", "agirlik", "cekim_sikligi",
]
ANKET_KATEGORILERI = {"yemek", "barinma", "saglik", "ulasim", "kirtasiye", "sosyal_yasam"}
BIRIM_TURLERI = {"porsiyon", "adet", "g", "ml", "kwh", "m3", "m2"}
SIKLIKLAR = {"haftalik", "aylik"}
EVET_HAYIR = {"evet": True, "hayır": False, "hayir": False}
# Katalogdaki 'il' sütununda: ayarlar.yaml -> iller altındaki kodlardan biri ya da
# TUM_ILLER ('tum'): her ilde aynı fiyatla satılan ürün (her ilin endeksine girer).
# Endeks sonuçlarında aynı kod "illerin birlikte" serisini gösterir.
TUM_ILLER = "tum"
# Ağırlık toplamı 1'den en fazla bu kadar sapabilir (yuvarlama payı)
TOLERANS = 0.001


@dataclass
class Bulgu:
    seviye: str   # "HATA" veya "UYARI"
    yer: str      # dosya:satır ya da grup adı
    mesaj: str

    def __str__(self) -> str:
        return f"[{self.seviye}] {self.yer}: {self.mesaj}"


def sayfa_adresi(url: str) -> str:
    """URL'deki '#bolum' kısmını atar: aynı sayfa tek ziyarette çekilsin diye."""
    return url.split("#", 1)[0].rstrip("/")


def kaynak_kimligi(satir: dict) -> str:
    """Bir ürünün hangi 'sayfa/kaynak'a ait olduğunu belirler.
    Ör. yemeksepeti + mdh3 -> 'yemeksepeti__mdh3'."""
    platform = satir["platform"].strip()
    if satir.get("sube_kodu"):
        return f"{platform}__{satir['sube_kodu'].strip()}"
    if satir.get("kaynak_url"):
        # ör. https://www.kofteciyusuf.com.tr/menu/ -> resmi_site__kofteciyusuf_com_tr_menu
        adres = re.sub(r"^https?://(www\.)?", "", sayfa_adresi(satir["kaynak_url"]).lower())
        return f"{platform}__{re.sub(r'[^a-z0-9]+', '_', adres).strip('_')}"
    # manuel ürünler: işletme adına göre grupla
    return f"{platform}__{re.sub(r'[^a-z0-9]+', '_', satir['marka_isletme'].lower())}"


def katalog_oku(yol: Path) -> list[dict]:
    # 'utf-8-sig': Excel'in dosya başına eklediği görünmez işareti (BOM) temizler
    with yol.open(encoding="utf-8-sig", newline="") as f:
        okuyucu = csv.DictReader(f)
        satirlar = []
        for i, s in enumerate(okuyucu, start=2):  # 1. satır başlık
            s = {k.strip(): (v or "").strip() for k, v in s.items() if k}
            s["_yer"] = f"{yol.name}:{i}"
            satirlar.append(s)
        return satirlar


def ayarlari_oku(proje: Path) -> dict:
    return yaml.safe_load((proje / "config/ayarlar.yaml").read_text(encoding="utf-8"))


def aktif_mi(satir: dict) -> bool:
    return EVET_HAYIR.get((satir.get("aktif") or "").lower(), False)


def iller(ayar: dict) -> dict[str, dict]:
    """ayarlar.yaml -> iller: {kod: {"ad": ..., "agirlik": ...}} (yazıldığı sırada).
    Eski ayar dosyalarında bölüm yoksa yalnız İstanbul vardır."""
    tablo = ayar.get("iller") or {"istanbul": {"ad": "İstanbul", "agirlik": 1}}
    return {k: {"ad": (v or {}).get("ad") or k, "agirlik": float((v or {}).get("agirlik", 1))}
            for k, v in tablo.items()}


def il_adi(ayar: dict, kod: str | None) -> str:
    if kod == TUM_ILLER:
        return "Tüm iller"
    return iller(ayar).get(kod or "", {}).get("ad") or (kod or "—")


def urun_ili(satir: dict) -> str:
    """Ürünün ili (katalogdaki 'il' sütunu). Sütun eski katalogda yoksa İstanbul sayılır:
    il ayrımından önceki bütün ürünler İstanbul'daydı."""
    return (satir.get("il") or "").strip().lower() or "istanbul"


def ilde_mi(satir: dict, il: str | None) -> bool:
    """Ürün bu ilin endeksine girer mi? (kendi ili ya da 'tum'). il=None: her ürün."""
    return il is None or urun_ili(satir) in (il, TUM_ILLER)


def _dosyalardaki_urunler(proje: Path, ayar: dict) -> list[dict]:
    urunler = []
    for dosya in ayar["katalog_dosyalari"]:
        yol = proje / dosya
        if yol.exists():
            for s in katalog_oku(yol):
                s["_dosya"] = dosya
                urunler.append(s)
    return urunler


def urunleri_oku(proje: Path, ayar: dict) -> list[dict]:
    """Tüm katalog satırlarını tek listede döndürür (kontrol yapmadan): katalog CSV'leri +
    sitede eklenip veritabanına kaydedilmiş ürünler (aynı kimlik CSV'de varsa CSV geçerlidir)."""
    urunler = _dosyalardaki_urunler(proje, ayar)
    dosyada = {u["urun_id"] for u in urunler}
    return urunler + [u for u in veritabanindaki_urunler(proje, ayar) if u["urun_id"] not in dosyada]


# Sitede eklenen ürünler veritabanından okunur. Katalog bir sayfa açılışında defalarca okunduğu
# için sonuç kısa süre saklanır; ürün eklenince/değişince önbellek_temizle() çağrılır.
_DB_ONBELLEK: dict[str, tuple[float, list[dict]]] = {}
_DB_ONBELLEK_SURESI = 20


def onbellek_temizle() -> None:
    _DB_ONBELLEK.clear()


def veritabanindaki_urunler(proje: Path, ayar: dict) -> list[dict]:
    """Sitede eklenen ürünlerin katalog satırları (veritabanı -> katalog_ekleri).
    Yerel SQLite dosyası henüz yoksa boş liste (salt okumak için veritabanı oluşturulmaz)."""
    from sqlalchemy import select

    from . import veritabani as vt
    adres = vt.veritabani_adresi(proje, ayar)
    if adres.startswith("sqlite:///") and not Path(adres.removeprefix("sqlite:///")).exists():
        return []
    onceki = _DB_ONBELLEK.get(adres)
    if onceki and time.monotonic() - onceki[0] < _DB_ONBELLEK_SURESI:
        return [dict(u) for u in onceki[1]]
    with vt.baglan(adres).connect() as bag:
        kayitlar = bag.execute(select(vt.katalog_ekleri).order_by(vt.katalog_ekleri.c.eklenme_zamani)).mappings().all()
    urunler = []
    for r in kayitlar:
        s = {k: "" if v is None else str(v) for k, v in json.loads(r["satir"]).items()}
        s.update(urun_id=r["urun_id"], _dosya=r["katalog_dosyasi"], _yer=f"veritabanı ({r['urun_id']})",
                 _veritabaninda="1")
        urunler.append(s)
    _DB_ONBELLEK[adres] = (time.monotonic(), urunler)
    return [dict(u) for u in urunler]


# Mağaza ağırlık tablosundaki sütunlar (katalogda 'magaza' sütununa bunlardan biri yazılır)
MAGAZALAR = ("bim", "a101", "sok", "migros", "carrefoursa")
MAGAZA_ADLARI = {"bim": "BİM", "a101": "A101", "sok": "ŞOK", "migros": "Migros", "carrefoursa": "CarrefourSA"}
VARSAYILAN_GRUP = "(varsayılan)"


def _pay(deger: str) -> float:
    """'0.25', '0,25', '25', '%25' -> 0.25"""
    metin = (deger or "0").strip().replace("%", "").replace(",", ".")
    sayi_ = float(metin) if metin else 0.0
    return sayi_ / 100 if ("%" in (deger or "") or sayi_ > 1) else sayi_


def magaza_tablosu_oku(proje: Path, ayar: dict) -> tuple[dict[str, dict[str, float]], list[Bulgu]]:
    """config/magaza_agirliklari.csv -> {grup: {magaza: pay}}; satır toplamları kontrol edilir."""
    yol = proje / ayar.get("magaza_agirliklari_dosyasi", "config/magaza_agirliklari.csv")
    tablo, bulgular = {}, []
    if not yol.exists():
        return tablo, bulgular
    for s in katalog_oku(yol):
        try:
            paylar = {m: _pay(s.get(m, "")) for m in MAGAZALAR}
        except ValueError:
            bulgular.append(Bulgu("HATA", s["_yer"], "mağaza payları sayı olmalı (ör. 0.25 ya da %25)"))
            continue
        if any(p < 0 for p in paylar.values()) or abs(sum(paylar.values()) - 1) > TOLERANS:
            bulgular.append(Bulgu("HATA", s["_yer"], f"'{s['grup']}' satırının toplamı "
                                  f"%{sum(paylar.values()) * 100:.1f}; %100 olmalı"))
        tablo[s["grup"]] = paylar
    return tablo, bulgular


def market_gruplari_bul(urunler: list[dict], tablo: dict) -> set[str]:
    """Ağırlığı mağaza tablosundan gelen gruplar: tabloda adı geçen ya da
    katalogda 'magaza' sütunu dolu satırı olan gruplar."""
    return ({g for g in tablo if g != VARSAYILAN_GRUP}
            | {s["grup"] for s in urunler if (s.get("magaza") or "").strip()})


def kontrol_et(proje: Path, sessiz: bool = False, ek_urunler: list[dict] | None = None) -> list[Bulgu]:
    """Katalog + ayarlar kontrolü. ek_urunler: henüz kaydedilmemiş yeni satırlar (kaydetmeden
    önce bunlarla birlikte kontrol etmek için)."""
    bulgular: list[Bulgu] = []
    ayar = ayarlari_oku(proje)

    # --- 1) Grup tanımları -------------------------------------------------
    gruplar = {}
    for g in katalog_oku(proje / ayar["gruplar_dosyasi"]):
        gruplar[g["grup"]] = g

    # --- 2) Tüm katalog satırları -------------------------------------------
    urunler: list[dict] = []
    for dosya in ayar["katalog_dosyalari"]:
        yol = proje / dosya
        if not yol.exists():
            bulgular.append(Bulgu("UYARI", dosya, "dosya bulunamadı, atlandı"))
            continue
        satirlar = katalog_oku(yol)
        if satirlar:
            eksik = [s for s in ZORUNLU_SUTUNLAR if s not in satirlar[0]]
            if eksik:
                bulgular.append(Bulgu("HATA", dosya, f"eksik sütun(lar): {', '.join(eksik)}"))
                continue
        urunler.extend(satirlar)
    # Sitede eklenip veritabanına kaydedilmiş ürünler ve kaydedilmek istenen yeni satırlar
    dosyada = {s["urun_id"] for s in urunler}
    urunler.extend(u for u in veritabanindaki_urunler(proje, ayar) if u["urun_id"] not in dosyada)
    urunler.extend(ek_urunler or [])

    il_tablosu = iller(ayar)
    gecerli_iller = [*il_tablosu, TUM_ILLER]
    t = sum(v["agirlik"] for v in il_tablosu.values())
    if abs(t - 1) > TOLERANS:
        bulgular.append(Bulgu("HATA", "ayarlar.yaml/iller", f"il ağırlıkları toplamı {t:.3f}, 1 olmalı"))

    gorulen_id: dict[str, str] = {}
    for s in urunler:
        yer = s["_yer"]
        uid = s["urun_id"]
        # urun_id: küçük harf, rakam, alt çizgi; ve tekil olmalı
        if not re.fullmatch(r"[a-z0-9_]+__[a-z0-9_]+", uid):
            bulgular.append(Bulgu("HATA", yer, f"urun_id biçimi hatalı: '{uid}' (marka__urun, Türkçe karakter yok)"))
        if uid in gorulen_id:
            bulgular.append(Bulgu("HATA", yer, f"urun_id tekrar ediyor (ilk: {gorulen_id[uid]})"))
        gorulen_id[uid] = yer

        # 'il' boş bırakılırsa ürün yanlışlıkla İstanbul'a sayılmasın diye hata verilir
        if "il" in s and (not s["il"] or urun_ili(s) not in gecerli_iller):
            bulgular.append(Bulgu("HATA", yer, f"il boş ya da bilinmiyor ('{s['il']}'); şunlardan biri olmalı: "
                                  f"{', '.join(gecerli_iller)}"))
        if s["aktif"].lower() not in EVET_HAYIR:
            bulgular.append(Bulgu("HATA", yer, f"aktif 'evet' ya da 'hayır' olmalı, '{s['aktif']}' yazılmış"))
        if s["anket_kategorisi"] not in ANKET_KATEGORILERI:
            bulgular.append(Bulgu("HATA", yer, f"bilinmeyen anket_kategorisi '{s['anket_kategorisi']}'"))
        if s["birim_turu"] not in BIRIM_TURLERI:
            bulgular.append(Bulgu("HATA", yer, f"bilinmeyen birim_turu '{s['birim_turu']}'"))
        if s["cekim_sikligi"] not in SIKLIKLAR:
            bulgular.append(Bulgu("HATA", yer, f"cekim_sikligi 'haftalik' ya da 'aylik' olmalı"))
        for alan in ("birim_miktar", "agirlik"):
            try:
                if float(s[alan]) <= 0:
                    raise ValueError
            except ValueError:
                bulgular.append(Bulgu("HATA", yer, f"{alan} pozitif bir sayı olmalı (ondalık ayırıcı nokta): '{s[alan]}'"))
        if s.get("baz_fiyat_tl"):
            try:
                float(s["baz_fiyat_tl"])
            except ValueError:
                bulgular.append(Bulgu("HATA", yer, f"baz_fiyat_tl sayı değil: '{s['baz_fiyat_tl']}'"))

        g = gruplar.get(s["grup"])
        if g is None:
            bulgular.append(Bulgu("HATA", yer, f"grup '{s['grup']}' config/gruplar.csv'de tanımlı değil"))
        elif g["anket_kategorisi"] != s["anket_kategorisi"]:
            bulgular.append(Bulgu("HATA", yer, f"grup '{s['grup']}' gruplar.csv'de '{g['anket_kategorisi']}' kategorisinde"))

        # Gramajlı ürün: adda geçen gramaj katalogdaki miktarla tutarlı mı?
        m = re.search(r"(\d+(?:[.,]\d+)?)\s*(g|gr|ml)\b", s["urun"], re.I)
        if m and s["birim_turu"] in {"g", "ml"}:
            if float(m.group(1).replace(",", ".")) != float(s["birim_miktar"] or 0):
                bulgular.append(Bulgu("UYARI", yer, f"adda '{m.group(0)}' geçiyor ama birim_miktar={s['birim_miktar']}"))
        if s["platform"] != "manuel" and EVET_HAYIR.get(s["aktif"].lower()) and not s["kaynak_url"]:
            bulgular.append(Bulgu("HATA", yer, "aktif otomatik üründe kaynak_url boş"))
        # Yemeksepeti adresi normalde '/restaurant/<kod>/<ad>-<kod>' biçiminde
        ys = re.search(r"/restaurant/([a-z0-9]+)/([^/#?]+)", s["kaynak_url"])
        if ys:
            if s.get("sube_kodu") and ys.group(1) != s["sube_kodu"]:
                bulgular.append(Bulgu("HATA", yer, f"URL'deki şube kodu ({ys.group(1)}) sube_kodu ile aynı değil"))
            if not ys.group(2).endswith(ys.group(1)):
                bulgular.append(Bulgu("UYARI", yer, "Yemeksepeti adresi alışılmış biçimde değil (sonunda şube kodu yok); tarayıcıda açılıp kontrol edilmeli"))

    # --- 3a) Mağaza ağırlık tablosu (config/magaza_agirliklari.csv) ---------
    # Market gruplarında ürün ağırlıkları bu tablodan HESAPLANIR (katalogdaki
    # 'agirlik' sütunu bu gruplarda kullanılmaz). Bkz. enflasyon/agirliklar.py
    tablo, tablo_bulgulari = magaza_tablosu_oku(proje, ayar)
    bulgular.extend(tablo_bulgulari)
    for grup in tablo:
        if grup != VARSAYILAN_GRUP and grup not in gruplar:
            bulgular.append(Bulgu("HATA", "magaza_agirliklari.csv",
                                  f"grup '{grup}' config/gruplar.csv'de tanımlı değil"))
    market_gruplari = market_gruplari_bul(urunler, tablo)
    for s in urunler:
        if s["grup"] in market_gruplari and EVET_HAYIR.get(s["aktif"].lower()):
            if (s.get("magaza") or "") not in MAGAZALAR:
                bulgular.append(Bulgu("HATA", s["_yer"], f"market ürününde 'magaza' sütunu boş ya da geçersiz "
                                      f"('{s.get('magaza', '')}'); şunlardan biri olmalı: {', '.join(MAGAZALAR)}"))
    for grup in sorted(market_gruplari):
        paylar = tablo.get(grup) or tablo.get(VARSAYILAN_GRUP)
        if not paylar:
            bulgular.append(Bulgu("HATA", f"grup '{grup}'", "mağaza ağırlık tablosunda bu grup da varsayılan satır da yok"))
            continue
        for il in il_tablosu:      # her ilin endeksi kendi ürünleriyle hesaplanır
            gozlenen = {s.get("magaza") for s in urunler if s["grup"] == grup and ilde_mi(s, il)
                        and EVET_HAYIR.get(s["aktif"].lower())}
            eksik = [f"{m} %{paylar[m] * 100:g}" for m in MAGAZALAR if paylar.get(m, 0) > 0 and m not in gozlenen]
            if eksik and gozlenen:
                bulgular.append(Bulgu("UYARI", f"{il_adi(ayar, il)} · grup '{grup}'", "şu marketlerin payı için "
                                      "aktif ürün yok (manuel giriş ya da 'kapsam dışı'): " + ", ".join(eksik)))

    # --- 3b) Grup içi ağırlıklar (market dışı gruplar) -----------------------
    # Sadece aktif ürünler sayılır, her il ayrı (bir ilin grubu = o ilin ürünleri +
    # 'tum' ürünleri). Toplam 1 olmalı; tek istisna: gruptaki tüm ağırlıklar
    # birbirine eşitse (ör. hepsi 1) "eşit ağırlık" kabul edilir.
    grup_agirlik: dict[tuple[str, str], list[float]] = defaultdict(list)
    for s in urunler:
        if EVET_HAYIR.get(s["aktif"].lower()) and s["grup"] not in market_gruplari:
            for il in il_tablosu:
                if not ilde_mi(s, il):
                    continue
                try:
                    grup_agirlik[(il, s["grup"])].append(float(s["agirlik"]))
                except ValueError:
                    pass
    for (il, grup), ag in grup_agirlik.items():
        toplam = sum(ag)
        if len(set(ag)) == 1:
            continue  # hepsi eşit -> eşit ağırlık
        if abs(toplam - 1) > TOLERANS:
            bulgular.append(Bulgu("HATA", f"{il_adi(ayar, il)} · grup '{grup}'",
                                  f"aktif ürün ağırlıklarının toplamı {toplam:.3f}, 1 olmalı"))

    # --- 4) Grup -> alt kategori -> anket kategorisi ağırlıkları ------------
    # Bir alt kategorideki grupların hepsi aynı ağırlıktaysa (ör. hepsi 1) eşit ağırlık sayılır.
    alt_degerler: dict[str, list[float]] = defaultdict(list)
    for g in gruplar.values():
        alt_degerler[g["alt_kategori"]].append(float(g["agirlik"]))
    for alt, degerler in alt_degerler.items():
        t = sum(degerler)
        if len(set(degerler)) > 1 and abs(t - 1) > TOLERANS:
            bulgular.append(Bulgu("HATA", f"alt kategori '{alt}'", f"gruplar.csv'deki grup ağırlıklarının toplamı {t:.3f}, 1 olmalı"))
    for kat, altlar in ayar["alt_kategori_agirliklari"].items():
        t = sum(altlar.values())
        if abs(t - 1) > TOLERANS:
            bulgular.append(Bulgu("HATA", f"ayarlar.yaml/{kat}", f"alt kategori ağırlıkları toplamı {t:.3f}, 1 olmalı"))
    t = sum(ayar["anket_kategorisi_agirliklari"].values())
    if abs(t - 1) > TOLERANS:
        bulgular.append(Bulgu("HATA", "ayarlar.yaml", f"anket kategorisi ağırlıkları toplamı {t:.3f}, 1 olmalı"))

    # --- 5) Özet ---------------------------------------------------------------
    aktif = [s for s in urunler if EVET_HAYIR.get(s["aktif"].lower())]
    sayfalar = {kaynak_kimligi(s) for s in aktif if s["platform"] != "manuel"}
    if not sessiz:
        print(f"Toplam {len(urunler)} ürün, {len(aktif)} aktif, {len(sayfalar)} farklı sayfa çekilecek.")
        dagilim = ", ".join(f"{il_adi(ayar, il)} {sum(urun_ili(s) == il for s in aktif)}" for il in gecerli_iller)
        print(f"İllere göre aktif ürün: {dagilim}.")
    return bulgular


def ana() -> int:
    proje = Path(__file__).resolve().parent.parent
    bulgular = kontrol_et(proje)
    for b in bulgular:
        print(b)
    hata = sum(b.seviye == "HATA" for b in bulgular)
    print(f"\n{hata} hata, {len(bulgular) - hata} uyarı.")
    return 1 if hata else 0


if __name__ == "__main__":
    sys.exit(ana())
