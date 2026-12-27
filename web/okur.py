"""Herkese açık sonuç sayfalarının verisi. Yalnızca yayımlanan son hesaplama, salt okunur
bağlantıyla okunur; grafik ve kartlar web/grafik.py'de."""
from __future__ import annotations

import json
import time
from pathlib import Path

import pandas as pd

from enflasyon.endeks import hafta_ayi as okur_hafta_ayi
from enflasyon.endeks import hafta_baslangici
from enflasyon.katalog import TUM_ILLER, ayarlari_oku, il_adi, iller, katalog_oku
from enflasyon.veritabani import salt_okunur_motor
from web.grafik import (ALANLAR, AYLIK_KARTLAR, BAZ_ETIKETI, baz_metni, SERI_RENKLERI, degisim_html, SEVIYE_ADLARI, ad, alan_grafigi, alan_ozeti, aylik_tablo, bulten_cumlesi, cizgi,
                        cizgi_rengi, il_rengi, kart_html, kartlar_html, liste_html, stil, tr_sayi,
                        yayimlanan_hesaplama)

PROJE = Path(__file__).resolve().parent.parent
AYLAR_KISA = ["Oca", "Şub", "Mar", "Nis", "May", "Haz", "Tem", "Ağu", "Eyl", "Eki", "Kas", "Ara"]
AYLAR = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"]

# Yayımlanan hesaplama kısa süre saklanır (her sayfa açılışında veritabanına gidilmesin)
_ONBELLEK: dict[str, tuple[float, tuple]] = {}
ONBELLEK_SN = 60


class VeriYok(Exception):
    """Henüz yayımlanmış hesaplama yok."""


def _yayimlanan() -> tuple[int, pd.DataFrame, pd.DataFrame]:
    kayit = _ONBELLEK.get("son")
    if kayit and time.monotonic() - kayit[0] < ONBELLEK_SN:
        return kayit[1]
    hid, df = yayimlanan_hesaplama(salt_okunur_motor(PROJE, ayarlari_oku(PROJE)))
    if hid is None or df.empty:
        raise VeriYok()
    # Aynı hesaplamada iki endeks: haftalık (dönem '2026-W50') ve aylık (dönem '2026-12')
    haftalik = df["donem"].str.contains("-W")
    sonuc = (hid, df[haftalik].reset_index(drop=True), df[~haftalik].reset_index(drop=True))
    _ONBELLEK["son"] = (time.monotonic(), sonuc)
    return sonuc


def yayimlanan() -> tuple[int, pd.DataFrame]:
    """Yayımlanan hesaplamanın HAFTALIK endeksi (yalnız her hafta fiyatı toplanan ürünler)."""
    hid, h, _ = _yayimlanan()
    return hid, h


def yayimlanan_aylik() -> pd.DataFrame:
    """Yayımlanan hesaplamanın AYLIK endeksi (kira, kırtasiye … ayda bir fiyatı toplanan ürünler)."""
    return _yayimlanan()[2]


def onbellegi_temizle() -> None:
    _ONBELLEK.clear()


# ---------------------------------------------------------------------------
# Biçim yardımcıları
# ---------------------------------------------------------------------------
def baz_listesi(endeks) -> str:
    """Listelerde: 'bazdan +%3,20' (baz dönemden beri değişim)."""
    return f"<span class='em-sabit'>bazdan</span> {baz_metni(endeks)}"


def hafta_tarihi(kod: str) -> str:
    b = hafta_baslangici(kod)
    s = b + pd.Timedelta(days=6)
    return f"{b.day} {AYLAR_KISA[b.month - 1]} – {s.day} {AYLAR_KISA[s.month - 1]} {s.year}"


def ay_adi(ay: str) -> str:
    return f"{AYLAR[int(ay[5:7]) - 1]} {ay[:4]}"


def ay_adi_kisa(ay: str) -> str:
    return AYLAR[int(ay[5:7]) - 1]


def buyuk_degisim(x: float) -> str:
    isaret = "▲ " if x > 0.005 else "▼ " if x < -0.005 else ""
    return f"{isaret}%{tr_sayi(abs(x))}"


def donem_etiketi(kod: str, yil_ekle: bool = False) -> str:
    """Grafik ekseni için kısa ad: hafta '2026-W49' -> '30 Kas' (hafta başı); ay '2026-11' -> 'Kas 2026'."""
    if "-W" in kod:
        b = hafta_baslangici(kod)
        return f"{b.day} {AYLAR_KISA[b.month - 1]}" + (f" {b.year % 100:02d}" if yil_ekle else "")
    return f"{AYLAR_KISA[int(kod[5:7]) - 1]} {kod[:4]}"


def okunur(*tablolar: pd.DataFrame | None) -> tuple[list, list[str]]:
    """Grafik tablolarındaki 'donem' kodlarını okunur kısa adlarla değiştirir.
    Döndürür: (yeni tablolar, eksen sırası). Birden çok yıl varsa haftalara yılın son iki hanesi eklenir."""
    kodlar = sorted({k for t in tablolar if t is not None and not t.empty for k in t["donem"]})
    yil_ekle = len({k[:4] for k in kodlar}) > 1
    esle = {k: donem_etiketi(k, yil_ekle) for k in kodlar}
    return ([None if t is None else t.assign(donem=t["donem"].map(esle)) for t in tablolar],
            [esle[k] for k in kodlar])


def _cizgi(df: pd.DataFrame, *args, **kw):
    (df,), sira = okunur(df)
    return cizgi(df, *args, sira=sira, **kw)


def _alan(df: pd.DataFrame, renk: str, karsilastirma: pd.DataFrame | None = None, **kw):
    (df, karsilastirma), sira = okunur(df, karsilastirma)
    return alan_grafigi(df, renk, karsilastirma=karsilastirma, sira=sira, **kw)


def grafik(chart) -> str:
    """Altair grafiğini sayfaya gömülecek Vega-Lite JSON'una çevirir (kapsayıcı genişliğinde)."""
    spec = chart.properties(width="container").to_dict()
    spec["background"] = "transparent"
    return json.dumps(spec, ensure_ascii=False)


def kunye(hid: int, df: pd.DataFrame) -> str:
    zaman = str(df["hesaplama_zamani"].iloc[0])[:16].replace("T", " ")
    return f"Yayımlanan hesaplama no {hid} · hesaplama zamanı {zaman} · baz: 23–29 Kasım 2026 haftası = 100"


# ---------------------------------------------------------------------------
# İller
# ---------------------------------------------------------------------------
def veri_olan_iller(df: pd.DataFrame) -> list[str]:
    var = set(df["il"])
    sira = [*iller(ayarlari_oku(PROJE)), *sorted(var)]
    return [il for il in dict.fromkeys(sira) if il in var and il != TUM_ILLER]


def il_etiketi(il: str, sayi: int) -> str:
    if il == TUM_ILLER:
        return f"{sayi} il birlikte" if sayi > 1 else "Tüm iller"
    return il_adi(ayarlari_oku(PROJE), il)


def il_secimi(df: pd.DataFrame, istenen: str | None) -> dict:
    """İl seçici: 'Tüm iller' (illerin birlikte serisi) ve ayarlardaki her il HER ZAMAN seçilebilir;
    verisi henüz olmayan il seçilirse sayfa bunu söyler. Varsayılan: tüm iller."""
    il_veri = veri_olan_iller(df)
    tum_var = TUM_ILLER in set(df["il"])
    secenekler = ([TUM_ILLER] if tum_var else []) + list(dict.fromkeys([*iller(ayarlari_oku(PROJE)), *il_veri]))
    secili = istenen if istenen in secenekler else secenekler[0]
    aciklama = ""
    if secili == TUM_ILLER and len(il_veri) > 1:
        ayar = ayarlari_oku(PROJE)
        w = iller(ayar)
        toplam = sum(w[i]["agirlik"] for i in il_veri if i in w) or 1
        paylar = ", ".join(f"{il_adi(ayar, i)} %{tr_sayi(w[i]['agirlik'] / toplam * 100, 0)}" for i in il_veri if i in w)
        aciklama = (f"İllerin endekslerinin ağırlıklı ortalaması ({paylar}). Bir il sonradan katıldıysa katıldığı "
                    "haftadan sonraki değişimleriyle hesaba girer.")
    return {"secili": secili, "df": df[df["il"] == secili], "secili_ad": il_etiketi(secili, 0),
            "secenekler": [(il, il_etiketi(il, 0)) for il in secenekler],
            "aciklama": aciklama, "il_sayisi": len(il_veri)}


def iller_karsilastirma(df: pd.DataFrame, seviye: str, kod: str, aylik: bool = False) -> dict | None:
    """Aynı serinin illere göre grafiği ve son değer listesi (en az iki ilin verisi varsa)."""
    secim = df[(df["seviye"] == seviye) & (df["kod"] == kod)]
    il_veri = veri_olan_iller(secim)
    if len(il_veri) < 2:
        return None
    secim = secim[secim["il"].isin(il_veri)]
    adlar = {il: il_etiketi(il, len(il_veri)) for il in il_veri}
    ay = aylik_tablo(secim)
    if aylik:
        c = ay.rename(columns={"ay": "donem"}).assign(seri=lambda d: d["il"].map(adlar), deger=lambda d: d["endeks"] - 100)
    else:
        c = secim.assign(seri=secim["il"].map(adlar), deger=secim["endeks"] - 100)
    renkler = {adlar[il]: il_rengi(il, i) for i, il in enumerate(il_veri)}
    satirlar = []
    for il in il_veri:
        o = alan_ozeti(secim[secim["il"] == il], ay[ay["il"] == il], seviye, kod, aylik)
        if o:
            satirlar.append((f"<span class='n' style='background:{il_rengi(il)}'></span>{adlar[il]}",
                             baz_listesi(o["endeks"]), o["degisim"], o["donem"], None))
    return {"grafik": grafik(_cizgi(c, "seri", BAZ_ETIKETI, renkler, yukseklik=280,
                                   x_baslik="Ay" if aylik else "Hafta")),
            "liste": liste_html(satirlar)}


# ---------------------------------------------------------------------------
# Sayfalar
# ---------------------------------------------------------------------------
def aylik_kart(mdf: pd.DataFrame, kod: str, seviye: str, baslik: str, ton: str, notu: str) -> str | None:
    """Aylık endeksten bir kart: son ayın değeri ve bir önceki aya göre değişimi (yalnız aylık)."""
    s = mdf[(mdf["seviye"] == seviye) & (mdf["kod"] == kod)].sort_values("donem")
    if s.empty:
        return None
    son = s.iloc[-1]
    ay = ay_adi_kisa(son["donem"])
    if son["durum"] == "yerine_konan":       # bu ayın verisi henüz yok / tamamlanmadı
        # Kardeşlerinden yürütülen değer gösterilmez: kendi verisiyle hesaplanan son değer yazılır
        kendi = s[s["durum"] != "yerine_konan"]
        e = kendi.iloc[-1]["endeks"] if not kendi.empty else None
        return kart_html(baslik, "—", None, "", ton, satirlar=[f"<span>— {ay} verisi bekleniyor</span>"], notu=notu,
                         endeks=e)
    elif son["durum"] in ("baz", "yeni") or len(s) < 2:
        satir = f"<span>— {ay}: ilk ay</span>"
    else:
        satir = degisim_html((son["endeks"] / s.iloc[-2]["endeks"] - 1) * 100, f"bu ay ({ay})", ton)
    return kart_html(baslik, "", None, "", ton, satirlar=[satir], notu=notu, endeks=son["endeks"])


def genel(il: str | None) -> dict:
    hid, tum_df = yayimlanan()
    s = il_secimi(tum_df, il)
    df = s["df"]
    sonuc = {"kunye": kunye(hid, tum_df), "il": s, "stil": stil()}
    if df.empty:
        return sonuc
    mdf = yayimlanan_aylik()
    mdf = mdf[mdf["il"] == s["secili"]] if not mdf.empty else mdf
    haftalar = sorted(df["donem"].unique())
    son = haftalar[-1]
    ay = aylik_tablo(df)
    haftalik_alanlar = {k: a for k, a in ALANLAR.items() if not a["aylik"]}
    ozet = {k: alan_ozeti(df, ay, a["seviye"], k, False) for k, a in haftalik_alanlar.items()}
    g = ozet["GENEL"]
    if g["degisim"] is None:
        ust, buyuk = f"Başlangıç haftası · {hafta_tarihi(son)}", baz_metni(g["endeks"])
    else:
        ust, buyuk = f"Bu hafta · {hafta_tarihi(son)}", buyuk_degisim(g["degisim"])
    bu_ay = ay_adi_kisa(okur_hafta_ayi(son))
    ay_satiri = (f"{bu_ay} ayında toplam (ay başından bu yana): {degisim_html(g['ikinci'])}"
                 if g["ikinci"] is not None else "")
    gs = df[df["seviye"] == "genel"].sort_values("donem")
    c = pd.concat([df[(df["seviye"] == a["seviye"]) & (df["kod"] == k)].assign(seri=a["ad"])
                   for k, a in haftalik_alanlar.items()])
    c["deger"] = c["endeks"] - 100
    renkler = {a["ad"]: cizgi_rengi(a["ton"]) for a in haftalik_alanlar.values() if a["ad"] in set(c["seri"])}
    tahmini = [a["ad"] for k, a in haftalik_alanlar.items() if ozet[k] and ozet[k]["durum"] == "yerine_konan"]

    def haftalik_kart(k, a):
        o = ozet[k]
        ad_ = "Haftalık endeks" if k == "GENEL" else a["ad"]
        return kart_html(ad_, "", None, "", a["ton"], endeks=o["endeks"], satirlar=[
            degisim_html(o["degisim"], "bu hafta", a["ton"]),
            degisim_html(o["ikinci"], f"bu ay ({bu_ay})", a["ton"])])
    kartlar = [haftalik_kart(k, a) for k, a in haftalik_alanlar.items() if ozet[k]]
    if not mdf.empty:
        kartlar += [k for k in (aylik_kart(mdf, *x) for x in AYLIK_KARTLAR) if k]
    sonuc.update({
        "bulten": {"ust": ust, "buyuk": buyuk, "ay": ay_satiri, "cumle": bulten_cumlesi(ozet),
                   "grafik": grafik(_alan(gs.assign(deger=gs["endeks"] - 100), cizgi_rengi("mavi"), y_baslik=None,
                                                 yukseklik=230))},
        "kartlar": kartlar_html(kartlar),
        "alanlar_grafik": grafik(_cizgi(c, "seri", BAZ_ETIKETI, renkler, yukseklik=300)),
        "alanlar_liste": liste_html([(a["ad"], baz_listesi(ozet[k]["endeks"]), ozet[k]["degisim"], ozet[k]["donem"], a["ton"])
                                     for k, a in haftalik_alanlar.items() if ozet[k]]),
        "tahmini": tahmini, "tek_hafta": len(haftalar) == 1,
        "iller": iller_karsilastirma(tum_df, "genel", "GENEL"),
    })
    return sonuc


ALAN_SAYFALARI = {
    "kira": ("kira", "Kira", "Üniversite kampüsleri çevresindeki mahallelerde kiralık ilanların m² fiyatı (TL/m²). Her "
             "kampüs bir gruptur; mahalleler kendi geçmişiyle karşılaştırılır. Veri ayda bir gelir. Bunlar <i>istenen</i> "
             "ilan fiyatlarıdır, imzalanan sözleşme kirası değildir.", True),
    "disarida": ("disarida_yeme_icme", "Dışarıda yeme-içme", "Restoran, kafe, fırın ve yemekhanede öğrencinin ödediği "
                 "porsiyon fiyatları (TL/porsiyon): burger, döner, pizza, kahve, çay, yemekhane…", False),
    "market": ("market_gida", "Market alışverişi", "Migros, ŞOK, BİM, A101 ve CarrefourSA'da aynı temel ürünlerin birim "
               "fiyatları (TL/kg, TL/L, TL/adet): ekmek, süt, yumurta, makarna, pirinç, yağ, sebze…", False),
}


def _gruplar_csv() -> list[dict]:
    return katalog_oku(PROJE / ayarlari_oku(PROJE)["gruplar_dosyasi"])


def alan(sayfa: str, il: str | None, grup: str | None) -> dict:
    alt, baslik, aciklama, aylik = ALAN_SAYFALARI[sayfa]
    hid, tum_df = yayimlanan()
    s = il_secimi(tum_df, il)
    df = s["df"]
    kunye_ = kunye(hid, tum_df)
    if aylik:        # aylık alanlar (kira) aylık endekste: dönem = ay
        tum_df = yayimlanan_aylik()
        df = tum_df[tum_df["il"] == s["secili"]] if not tum_df.empty else tum_df
    bilgi = ALANLAR[alt]
    ton, renk = bilgi["ton"], cizgi_rengi(bilgi["ton"])
    sonuc = {"kunye": kunye_, "il": s, "stil": stil(), "baslik": baslik, "aciklama": aciklama,
             "sayfa": sayfa}
    ay = aylik_tablo(df) if not df.empty else pd.DataFrame()
    o = alan_ozeti(df, ay, "alt_kategori", alt, aylik) if not df.empty else None
    if not o:
        return sonuc

    gruplar_bilgi = [g for g in _gruplar_csv() if g["alt_kategori"] == alt]
    var = set(df.loc[df["seviye"] == "grup", "kod"])
    gruplar = [g["grup"] for g in gruplar_bilgi if g["grup"] in var]
    agirlik = {g["grup"]: float(g["agirlik"]) for g in gruplar_bilgi}
    g_ozet = {g: alan_ozeti(df, ay, "grup", g, aylik) for g in gruplar}
    son = max(df["donem"])

    def seri(seviye, kod):
        if aylik:
            x = ay[(ay["seviye"] == seviye) & (ay["kod"] == kod)].rename(columns={"ay": "donem"})
        else:
            x = df[(df["seviye"] == seviye) & (df["kod"] == kod)]
        return x.sort_values("donem").assign(deger=lambda d: d["endeks"] - 100)[["donem", "deger"]]
    x_baslik = "Ay" if aylik else "Hafta"

    donem_adi = ay_adi(ay[(ay["seviye"] == "alt_kategori") & (ay["kod"] == alt)]["ay"].max()) if aylik else hafta_tarihi(son)
    if o["degisim"] is None:
        ust, buyuk = f"Başlangıç {'ayı' if aylik else 'haftası'} · {donem_adi}", baz_metni(o["endeks"])
        cumle = (f"{baslik} endeksi bu dönemde başladı (baz dönem = %0). Değişimler ikinci "
                 f"{'aydan' if aylik else 'haftadan'} itibaren burada görünecek.")
    else:
        ust, buyuk = f"{'Bu ay' if aylik else 'Bu hafta'} · {donem_adi}", buyuk_degisim(o["degisim"])
        d = o["degisim"]
        yon = "değişmedi" if abs(d) < 0.005 else ("arttı" if d > 0 else "düştü")
        cumle = f"{baslik} fiyatları {o['donem']} {'' if yon == 'değişmedi' else '%' + tr_sayi(abs(d)) + ' '}{yon}."
        artan = [(g, x) for g, x in g_ozet.items() if x and x["degisim"] is not None]
        if artan:
            g_en, x_en = max(artan, key=lambda t: t[1]["degisim"])
            if x_en["degisim"] > 0.005:
                cumle += f" En çok artan grup: <b>{g_en}</b> (%{tr_sayi(x_en['degisim'])})."

    izlenen = int(df[(df["seviye"] == "grup") & df["kod"].isin(gruplar) & (df["donem"] == son)]["gozlem_sayisi"]
                  .fillna(0).sum())
    ikinci = "—" if o["ikinci"] is None else ("▲ " if o["ikinci"] > 0.005 else "▼ " if o["ikinci"] < -0.005 else "") \
        + "%" + tr_sayi(abs(o["ikinci"]))
    secili_grup = grup if grup in gruplar else (max(gruplar, key=lambda g: agirlik.get(g, 0)) if gruplar else None)
    sira = sorted(gruplar, key=lambda g: -(g_ozet[g]["degisim"] if g_ozet[g] and g_ozet[g]["degisim"] is not None
                                          else -1e9))
    il_df = tum_df[(tum_df["seviye"] == "alt_kategori") & (tum_df["kod"] == alt)]
    sonuc.update({
        "bulten": {"ust": ust, "buyuk": buyuk, "cumle": cumle,
                   "grafik": grafik(_alan(seri("alt_kategori", alt), renk, x_baslik=x_baslik,
                                                 karsilastirma=seri("genel", "GENEL"), karsilastirma_adi="Genel endeks",
                                                 y_baslik=None, yukseklik=230))},
        "kartlar": kartlar_html([
            kart_html(f"{baslik} endeksi", "", o["degisim"], o["donem"], ton, endeks=o["endeks"],
                      notu="Veriler aylık çekilir" if aylik else None),
            kart_html(f"{o['ikinci_donem'].capitalize()} değişim", ikinci, None, "", ton,
                      alt_metin="geçen yılın aynı ayına göre" if o["ikinci_donem"] == "yıllık" else "önceki aya göre"),
            kart_html("İzlenen fiyat serisi", str(izlenen), None, "", ton,
                      alt_metin=f"{len(gruplar)} grupta, {'mahalle × kaynak' if aylik else 'ürün × mağaza'}")]),
        "tahmini": o["durum"] == "yerine_konan",
        "iller": iller_karsilastirma(il_df, "alt_kategori", alt, aylik),
        "gruplar": gruplar, "secili_grup": secili_grup, "donem_adi_kisa": o["donem"],
        "grup_liste": liste_html([(g + (" · tahmini" if g_ozet[g]["durum"] == "yerine_konan" else ""),
                                   baz_listesi(g_ozet[g]["endeks"]), g_ozet[g]["degisim"], "", None)
                                  for g in sira if g_ozet[g]]),
        "grup_grafik": grafik(_alan(seri("grup", secili_grup), renk, x_baslik=x_baslik,
                                           karsilastirma=seri("alt_kategori", alt), karsilastirma_adi=f"{baslik} endeksi",
                                           yukseklik=260)) if secili_grup else None,
    })
    return sonuc


# Ayda bir veri gelen alt kategoriler: haftalık grafik ve tablolarda gösterilmez (hafta hafta düz
# çizgi, ay başında sıçrama gibi görünür); aylık seyirleri kendi sayfalarında. {alt_kategori: sayfa yolu}
AYLIK_ALT_SAYFALARI = {alt: f"/{sayfa}" for sayfa, (alt, _b, _a, aylik) in ALAN_SAYFALARI.items() if aylik}


# Kenar menüsündeki kategori sayfaları (sıra = menü ve sekme sırası). Her biri /<kod> adresinde.
KATEGORI_SAYFALARI = ["barinma", "kirtasiye", "saglik", "yemek"]


def aylik_kategoriler() -> set[str]:
    """Bütün aktif ürünleri ayda bir toplanan kategoriler (barınma, kırtasiye): sayfaları aylık endeksten."""
    from enflasyon.katalog import aktif_mi, urunleri_oku
    siklik: dict[str, set] = {}
    for u in urunleri_oku(PROJE, ayarlari_oku(PROJE)):
        if aktif_mi(u):
            siklik.setdefault(u["anket_kategorisi"], set()).add(u["cekim_sikligi"])
    return {k for k, v in siklik.items() if v == {"aylik"}}


def kategoriler(il: str | None, kategori: str | None, secili_gruplar: list[str]) -> dict:
    hid, tum_df = yayimlanan()
    s = il_secimi(tum_df, il)
    df = s["df"]
    kat = kategori if kategori in KATEGORI_SAYFALARI else KATEGORI_SAYFALARI[0]
    aylik_kat = kat in aylik_kategoriler()
    if aylik_kat:
        m = yayimlanan_aylik()
        # Verisi henüz gelmemiş ay (kardeşlerinden yürütülen değer) kategori sayfasında çizilmez
        df = m[(m["il"] == s["secili"]) & (m["durum"] != "yerine_konan")] if not m.empty else m
    sonuc = {"kunye": kunye(hid, tum_df), "il": s, "kategoriler": [(k, ad(k)) for k in KATEGORI_SAYFALARI],
             "kategori": kat, "kategori_adi": ad(kat), "aylik_kat": aylik_kat,
             "ay_ici": kat in set((ayarlari_oku(PROJE).get("endeks") or {}).get("ay_ici_kategoriler") or [])}
    gruplar_csv = {g["grup"]: g for g in _gruplar_csv()}
    tum_altlar = {g["alt_kategori"] for g in gruplar_csv.values() if g["anket_kategorisi"] == kat}
    veri_altlar = set(df.loc[df["seviye"] == "alt_kategori", "kod"]) if not df.empty else set()
    # Ayda bir güncellenen alt kategoriler (kira) bu haftalık sayfada çizilmez; kendi sayfasında aylık gösterilir
    gizli = set() if aylik_kat else set(AYLIK_ALT_SAYFALARI)
    sonuc["aylik_altlar"] = [(a, ad(a), AYLIK_ALT_SAYFALARI[a]) for a in sorted(tum_altlar & gizli, key=ad)]
    if aylik_kat:     # yalnız verisi olan alt kategoriler (barınmada yurt / enerji henüz izlenmiyor)
        tum_altlar &= set(df.loc[df["seviye"] == "alt_kategori", "kod"]) if not df.empty else set()
    # Her ilde AYNI alt kategori listesi ve aynı renkler: o ilde verisi olmayanlar grafikte yoktur, altta yazılır
    altlar = sorted(tum_altlar - gizli, key=ad)
    renkler = {ad(kat): SERI_RENKLERI[0], **{ad(a): SERI_RENKLERI[(i + 1) % len(SERI_RENKLERI)] for i, a in enumerate(altlar)}}
    sonuc["veri_yok_altlar"] = [ad(a) for a in altlar if a not in veri_altlar]
    if df.empty or not ((df["seviye"] == "anket_kategorisi") & (df["kod"] == kat)).any():
        sonuc["veri_yok"] = True
        return sonuc
    gruplar = sorted({k for k in df.loc[df["seviye"] == "grup", "kod"]
                      if k in gruplar_csv and gruplar_csv[k]["anket_kategorisi"] == kat
                      and gruplar_csv[k]["alt_kategori"] not in gizli})
    secim = df[((df["seviye"] == "anket_kategorisi") & (df["kod"] == kat))
               | ((df["seviye"] == "alt_kategori") & df["kod"].isin(altlar))].copy()
    secim["seri"], secim["deger"] = secim["kod"].map(ad), secim["endeks"] - 100
    x_baslik = "Ay" if aylik_kat else "Hafta"
    sonuc["kategori_grafik"] = grafik(_cizgi(secim, "seri", BAZ_ETIKETI, renkler=renkler, x_baslik=x_baslik))
    g_sec = [g for g in secili_gruplar if g in gruplar] or gruplar[:5]
    sonuc.update({"gruplar": gruplar, "g_sec": g_sec})
    if g_sec:
        gg = df[(df["seviye"] == "grup") & df["kod"].isin(g_sec)].copy()
        gg["seri"], gg["deger"] = gg["kod"], gg["endeks"] - 100
        sonuc["grup_grafik"] = grafik(_cizgi(gg, "seri", BAZ_ETIKETI, yukseklik=300, x_baslik=x_baslik))
    son = max(df["donem"])
    sonuc["son_donem"] = ay_adi(son) if aylik_kat else hafta_tarihi(son)
    tablo = df[(df["seviye"] == "grup") & df["kod"].isin(gruplar) & (df["donem"] == son)].copy()
    sonuc["tablo"] = sorted(({"alt": ad(gruplar_csv[r["kod"]]["alt_kategori"]), "grup": r["kod"],
                              "endeks": tr_sayi(r["endeks"]), "baz": baz_metni(r["endeks"]), "izlenen": int(r["gozlem_sayisi"] or 0)}
                             for _, r in tablo.iterrows()), key=lambda r: (r["alt"], r["grup"]))
    return sonuc


def aylik(il: str | None) -> dict:
    hid, tum_df = yayimlanan()
    s = il_secimi(tum_df, il)
    df = s["df"]
    sonuc = {"kunye": kunye(hid, tum_df), "il": s, "satirlar": []}
    if df.empty:
        return sonuc
    m = yayimlanan_aylik()
    m = m[m["il"] == s["secili"]] if not m.empty else m
    am = aylik_tablo(m)
    if not am.empty:      # bu ayın verisi henüz gelmemiş (kardeşlerinden yürütülen) aylık seriler işaretlenir
        bekleyen = set(map(tuple, m.loc[m["durum"] == "yerine_konan", ["seviye", "kod", "donem"]].values))
        am["_bekliyor"] = [(r.seviye, r.kod, r.ay) in bekleyen for r in am.itertuples()]
    ay = pd.concat([aylik_tablo(df).assign(endeks_turu="Haftalık", _e=0, _bekliyor=False),
                    am.assign(endeks_turu="Aylık", _e=1)], ignore_index=True)
    ay = ay[ay["seviye"].isin(["genel", "anket_kategorisi", "alt_kategori"])].copy()
    sira = {"genel": 0, "anket_kategorisi": 1, "alt_kategori": 2}
    ay["_s"] = ay["seviye"].map(sira)
    ay = ay.sort_values(["ay", "_e", "_s"], ascending=[False, True, True])
    sonuc["satirlar"] = [{"ay": ay_adi(r["ay"]), "tur": r["endeks_turu"], "duzey": SEVIYE_ADLARI[r["seviye"]],
                          "ad": ad(r["kod"]),
                          "endeks": "—" if r["_bekliyor"] is True else tr_sayi(r["endeks"]),
                          "baz": "—" if r["_bekliyor"] is True else baz_metni(r["endeks"]),
                          "aylik": "veri bekleniyor" if r["_bekliyor"] is True else
                          tr_sayi(r["aylik_degisim"] if pd.notna(r["aylik_degisim"]) else None, isaret=True),
                          "yillik": tr_sayi(r["yillik_degisim"] if pd.notna(r["yillik_degisim"]) else None, isaret=True)}
                         for _, r in ay.iterrows()]
    sonuc["bos"] = ay["aylik_degisim"].isna().all()
    return sonuc


def _aylik_enflasyon_serileri() -> tuple[dict[str, list], dict[str, float], str]:
    """Yayımlanan değerlerden her il ve 'tüm iller' için birleşik aylık seri. Döndürür: (seriler, paylar, son hafta)."""
    from enflasyon.aylik_enflasyon import ay_degerleri, il_hesapla, illeri_birlestir
    ayar = ayarlari_oku(PROJE)
    paylar = {k: float(v) for k, v in ayar["anket_kategorisi_agirliklari"].items()}
    _, h = yayimlanan()
    m = yayimlanan_aylik()
    baz_ay, son_hafta = okur_hafta_ayi((ayar.get("endeks") or {}).get("baz_donem", "2026-W48")), max(h["donem"])

    def degerler(df, il):
        sonuc: dict[str, dict] = {}
        if not df.empty:
            for r in df[(df["il"] == il) & (df["seviye"] == "anket_kategorisi")].itertuples():
                sonuc.setdefault(r.kod, {})[r.donem] = (float(r.endeks), r.durum != "yerine_konan")
        return sonuc
    seriler = {}
    for il in iller(ayar):
        hd, md = degerler(h, il), degerler(m, il)
        seriler[il] = il_hesapla({k: ay_degerleri(hd.get(k, {}), md.get(k, {}), baz_ay) for k in paylar},
                                 paylar, baz_ay, okur_hafta_ayi(son_hafta))
    seriler[TUM_ILLER] = illeri_birlestir(seriler, {k: v["agirlik"] for k, v in iller(ayar).items()}, paylar)
    return seriler, paylar, son_hafta


def aylik_enflasyon(il: str | None) -> dict:
    """Aylık enflasyon sayfası: haftalık ve aylık endeksin birleştiği tek aylık rakam."""
    from enflasyon.endeks import ayin_haftalari
    hid, tum_df = yayimlanan()
    s = il_secimi(tum_df, il)
    sonuc = {"kunye": kunye(hid, tum_df), "il": s, "stil": stil()}
    seriler, paylar, son_hafta = _aylik_enflasyon_serileri()
    aylar = seriler.get(s["secili"]) or []
    if not aylar or aylar[-1].degisim is None:
        return sonuc
    a, ay = aylar[-1], ay_adi(aylar[-1].ay)
    yuzde = lambda x: "—" if x is None else tr_sayi(x, isaret=True)
    satirlar, eksik = [], []
    olculen = [k for k, v in sorted(paylar.items(), key=lambda x: -x[1]) if v > 0]
    il_kodlari = [i for i in iller(ayarlari_oku(PROJE)) if seriler.get(i)]
    for k in olculen:
        c, veri = a.kategoriler.get(k), "var"
        if c is None:
            veri = "bekleniyor"
            eksik.append(ad(k).lower())
        elif len(c.get("iller", il_kodlari)) < len(il_kodlari):
            var = ", ".join(il_etiketi(i, 0) for i in c["iller"])
            veri = f"yalnız {var}"
            eksik.append(f"{ad(k).lower()} (yalnız {var} var)")
        satirlar.append({"ad": ad(k), "pay": tr_sayi(paylar[k] * 100, 1), "veri": veri,
                         "degisim": yuzde((c["yeni"] / c["eski"] - 1) * 100 if c else None),
                         "katki": yuzde(c["katki"] if c else None)})
    gecici = []
    if son_hafta != ayin_haftalari(a.ay)[-1]:
        gecici.append(f"Ayın son haftası henüz yayımlanmadı (son veri: {hafta_tarihi(son_hafta)}).")
    if eksik:
        gecici.append(f"Eksik veri: {', '.join(eksik)}.")
    endeksler = {x.ay: x.endeks for x in aylar}
    en_cok = max(a.kategoriler, key=lambda k: abs(a.kategoriler[k]["katki"]))
    g = pd.DataFrame([{"donem": x.ay, "deger": x.endeks - 100} for x in aylar])
    sonuc.update({
        "ay": ay, "gecici": gecici, "kategoriler": satirlar, "toplam": yuzde(a.degisim), "toplam_puan": yuzde(a.degisim),
        "kapsama": tr_sayi(a.kapsama * 100, 0), "olculmeyen": [ad(k).lower() for k, v in paylar.items() if v <= 0],
        "bulten": {"ust": f"{ay} · önceki aya göre", "buyuk": buyuk_degisim(a.degisim), "ay": "",
                   "cumle": f"En büyük etki: <b>{ad(en_cok)}</b> ({yuzde(a.kategoriler[en_cok]['katki'])} puan). "
                            f"Kasım 2026'dan beri toplam {baz_metni(a.endeks)}.",
                   "grafik": grafik(_alan(g, cizgi_rengi("mavi"), y_baslik=None, x_baslik="Ay", yukseklik=230))},
        "aylar": [{"ay": ay_adi(x.ay), "aylik": yuzde(x.degisim), "endeks": tr_sayi(x.endeks),
                   "yillik": yuzde((x.endeks / endeksler[y] - 1) * 100 if (y := f"{int(x.ay[:4]) - 1}{x.ay[4:]}") in endeksler else None),
                   "kapsama": tr_sayi(x.kapsama * 100, 0)} for x in reversed(aylar)]})
    if s["secili"] == TUM_ILLER:
        sonuc["iller_liste"] = liste_html([
            (f"<span class='n' style='background:{il_rengi(i)}'></span>{il_etiketi(i, 0)}",
             f"<span class='em-sabit'>ölçülen pay %{tr_sayi(seriler[i][-1].kapsama * 100, 0)}</span>", seriler[i][-1].degisim, "bu ay", None)
            for i in il_kodlari])
    return sonuc


def indir_csv(tur: str) -> tuple[str, bytes]:
    hid, df = yayimlanan()
    if tur == "haftalik":
        cikti = df[["il", "donem", "seviye", "kod", "endeks", "durum", "gozlem_sayisi"]].rename(
            columns={"donem": "hafta", "gozlem_sayisi": "fiyati_izlenen_urun"}).sort_values(["il", "hafta", "seviye", "kod"])
    else:
        # Haftalık endeksin ay değeri ayın son haftasıdır; aylık endeks (kira, kırtasiye …) ayrı seridir
        cikti = pd.concat([aylik_tablo(df).assign(seri="haftalik_endeks"),
                           aylik_tablo(yayimlanan_aylik()).assign(seri="aylik_endeks")], ignore_index=True).round(4)
    return f"ogrenci_enflasyon_endeksi_hesaplama_{hid}_{tur}.csv", cikti.to_csv(index=False).encode("utf-8-sig")
