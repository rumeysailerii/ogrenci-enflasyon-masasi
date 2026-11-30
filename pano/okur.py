"""
OKUR sayfaları (salt okunur). pano/app.py'den çağrılır; herkes görür.

Yalnızca YAYIMLANAN (kaydedilmiş) son endeks hesaplamasını gösterir:
  * veri girişi, ağırlık değiştirme, yeniden hesaplama YOKTUR;
  * veritabanına salt okunur bağlanır (yazma denemesi veritabanınca reddedilir);
  * henüz yayımlanmamış (kaydedilmemiş) fiyatlar ve gönüllü adları gösterilmez.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import streamlit as st

PROJE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJE))

from enflasyon.endeks import hafta_baslangici  # noqa: E402
from enflasyon.katalog import TUM_ILLER, ayarlari_oku, il_adi, iller  # noqa: E402
from enflasyon.veritabani import baglanti_hatasi_nedeni, salt_okunur_motor  # noqa: E402
from pano.ortak import (ALANLAR, SEVIYE_ADLARI, ad, alan_grafigi, alan_ozeti, aylik_tablo,  # noqa: E402
                        bulten_cumlesi, cizgi, cizgi_rengi, il_rengi, kart_html, kartlar_html, liste_html,
                        stil, tr_sayi, yayimlanan_hesaplama)


@st.cache_data(ttl=300, show_spinner="Yayımlanan endeks yükleniyor…")
def veri() -> tuple[int | None, pd.DataFrame]:
    return yayimlanan_hesaplama(salt_okunur_motor(PROJE, ayarlari_oku(PROJE)))


AYLAR_KISA = ["Oca", "Şub", "Mar", "Nis", "May", "Haz", "Tem", "Ağu", "Eyl", "Eki", "Kas", "Ara"]
AYLAR = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"]


def hafta_tarihi(kod: str) -> str:
    """2026-W49 -> 30 Kas – 6 Ara 2026"""
    b = hafta_baslangici(kod)
    s = b + pd.Timedelta(days=6)
    return f"{b.day} {AYLAR_KISA[b.month - 1]} – {s.day} {AYLAR_KISA[s.month - 1]} {s.year}"


def hafta_metni(kod: str) -> str:
    """2026-W49 -> 2026-W49 (30 Kas – 6 Ara 2026)"""
    return f"{kod} ({hafta_tarihi(kod)})"


def ay_adi(ay: str) -> str:
    """2026-11 -> Kasım 2026"""
    return f"{AYLAR[int(ay[5:7]) - 1]} {ay[:4]}"


def buyuk_degisim(x: float) -> str:
    """Bültendeki büyük rakam: ▲ %1,10 / ▼ %0,40 / %0,00"""
    isaret = "▲ " if x > 0.005 else "▼ " if x < -0.005 else ""
    return f"{isaret}%{tr_sayi(abs(x))}"


def yukle_ya_da_dur() -> tuple[int, pd.DataFrame]:
    try:
        hid, df = veri()
    except Exception as hata:
        neden = baglanti_hatasi_nedeni(hata)
        st.error(f"Veriye şu an ulaşılamıyor. Biraz sonra yeniden deneyin.\n\nNeden: {neden}")
        st.stop()
    if hid is None or df.empty:
        st.info("Henüz yayımlanmış bir endeks yok.")
        st.stop()
    return hid, df


def kunye(hid: int, df: pd.DataFrame) -> None:
    st.caption(f"Yayımlanan hesaplama no {hid} · hesaplama zamanı {str(df['hesaplama_zamani'].iloc[0])[:16].replace('T', ' ')}"
               " · baz: 2026-W48 = 100")


# ---------------------------------------------------------------------------
# İl seçimi: her sayfa seçilen ilin endeksini gösterir; seçim sayfalar arasında korunur.
# ---------------------------------------------------------------------------
IL_TERCIHI = "il_tercihi"


def veri_olan_iller(df: pd.DataFrame) -> list[str]:
    """Yayımlanan hesaplamada değeri olan iller (ayarlardaki sırayla; 'tum' hariç)."""
    var = set(df["il"])
    sira = [*iller(ayarlari_oku(PROJE)), *sorted(var)]
    return [il for il in dict.fromkeys(sira) if il in var and il != TUM_ILLER]


def il_etiketi(il: str, sayi: int) -> str:
    if il == TUM_ILLER:
        return f"{sayi} il birlikte" if sayi > 1 else "Tüm iller"
    return il_adi(ayarlari_oku(PROJE), il)


def il_secimi(df: pd.DataFrame) -> tuple[str, pd.DataFrame]:
    """Sayfanın başındaki il seçici. Döndürür: (seçilen il, o ilin satırları).
    Birden çok ilin verisi varsa ilk seçenek "N il birlikte" serisidir."""
    il_veri = veri_olan_iller(df)
    secenekler = ([TUM_ILLER] if len(il_veri) > 1 and TUM_ILLER in set(df["il"]) else []) + il_veri
    if not secenekler:
        return TUM_ILLER, df.iloc[0:0]
    if len(secenekler) == 1:
        secili = secenekler[0]
        st.caption(f"📍 {il_etiketi(secili, 1)} — şimdilik yalnız bu ilin verisi yayımlandı.")
    else:
        onceki = st.session_state.get(IL_TERCIHI)
        secili = st.segmented_control(
            "İl", secenekler, format_func=lambda i: il_etiketi(i, len(il_veri)),
            default=onceki if onceki in secenekler else secenekler[0], key="il_secici")
        secili = secili or (onceki if onceki in secenekler else secenekler[0])
        st.session_state[IL_TERCIHI] = secili
        if secili == TUM_ILLER:
            ayar = ayarlari_oku(PROJE)
            w = iller(ayar)
            toplam = sum(w[i]["agirlik"] for i in il_veri if i in w) or 1
            paylar = ", ".join(f"{il_adi(ayar, i)} %{tr_sayi(w[i]['agirlik'] / toplam * 100, 0)}"
                               for i in il_veri if i in w)
            st.caption(f"İllerin endekslerinin ağırlıklı ortalaması ({paylar}). Bir il sonradan katıldıysa "
                       "katıldığı haftadan sonraki değişimleriyle hesaba girer.")
    return secili, df[df["il"] == secili]


def iller_grafigi(df: pd.DataFrame, seviye: str, kod: str, aylik: bool = False) -> None:
    """Aynı serinin (ör. genel endeks, kira) illere göre çizgileri ve son değer listesi."""
    il_veri = veri_olan_iller(df)
    if len(il_veri) < 2:
        return
    secim = df[(df["seviye"] == seviye) & (df["kod"] == kod) & df["il"].isin(il_veri)]
    if secim.empty:
        return
    ay = aylik_tablo(secim) if aylik else None
    sol, sag = st.columns([1.7, 1], gap="large")
    adlar = {il: il_etiketi(il, len(il_veri)) for il in il_veri}
    with sol:
        if aylik:
            c = ay.rename(columns={"ay": "donem"}).assign(seri=lambda d: d["il"].map(adlar), deger=lambda d: d["endeks"])
        else:
            c = secim.assign(seri=secim["il"].map(adlar), deger=secim["endeks"])
        renkler = {adlar[il]: il_rengi(il, i) for i, il in enumerate(il_veri) if adlar[il] in set(c["seri"])}
        st.altair_chart(cizgi(c, "seri", "Endeks (baz = 100)", renkler, yukseklik=280,
                              x_baslik="Ay" if aylik else "Hafta"), width="stretch")
    with sag:
        satirlar = []
        tam_ay = aylik_tablo(secim)
        for il in il_veri:
            o = alan_ozeti(secim[secim["il"] == il], tam_ay[tam_ay["il"] == il], seviye, kod, aylik)
            if o:
                satirlar.append((f"<span class='n' style='background:{il_rengi(il)}'></span>{adlar[il]}",
                                 tr_sayi(o["endeks"]), o["degisim"], o["donem"], None))
        st.markdown(liste_html(satirlar), unsafe_allow_html=True)
        st.caption("Her ilin endeksi kendi fiyatlarıyla hesaplanır; baz haftasında hepsi 100'dür. "
                   "Değerler illerin fiyat DÜZEYİNİ değil, bazdan bu yana DEĞİŞİMİNİ karşılaştırır.")


# ---------------------------------------------------------------------------
def sayfa_genel():
    hid, tum_df = yukle_ya_da_dur()
    st.markdown(stil(), unsafe_allow_html=True)
    st.title("Öğrenci Enflasyon Masası")
    st.write("Üniversite öğrencilerinin her hafta ödediği fiyatları izleyen bağımsız endeks.")
    kunye(hid, tum_df)
    il, df = il_secimi(tum_df)
    if df.empty:
        st.info("Bu il için henüz yayımlanmış bir değer yok.")
        return

    haftalar = sorted(df["donem"].unique())
    son = haftalar[-1]
    ay = aylik_tablo(df)
    ozet = {k: alan_ozeti(df, ay, a["seviye"], k, a["aylik"]) for k, a in ALANLAR.items()}
    g = ozet["GENEL"]

    # 1) Bülten: büyük rakam, veriden yazılan yorum, genel endeks grafiği
    with st.container(border=True):
        sol, sag = st.columns([1, 1.35], gap="large", vertical_alignment="center")
        with sol:
            if g["degisim"] is None:
                ust, buyuk = f"Başlangıç haftası · {hafta_tarihi(son)}", tr_sayi(g["endeks"])
            else:
                ust, buyuk = f"Bu hafta · {hafta_tarihi(son)}", buyuk_degisim(g["degisim"])
            st.markdown(f"<div class='em-bulten'><p class='em-ust'>{ust}</p><p class='em-buyuk'>{buyuk}</p>"
                        f"<p class='em-cumle'>{bulten_cumlesi(ozet)}</p></div>", unsafe_allow_html=True)
        with sag:
            s = df[df["seviye"] == "genel"].sort_values("donem")
            st.altair_chart(alan_grafigi(s.assign(deger=s["endeks"]), cizgi_rengi("mavi"), y_baslik=None, yukseklik=230),
                            width="stretch")

    # 2) Alan kartları
    st.markdown(kartlar_html([kart_html(a["ad"], tr_sayi(ozet[k]["endeks"]), ozet[k]["degisim"], ozet[k]["donem"],
                                        a["ton"]) for k, a in ALANLAR.items() if ozet[k]]), unsafe_allow_html=True)

    # 3) Alanlar birlikte: grafik + değer listesi (renge bakmadan da okunur)
    st.subheader("Alanlar birlikte")
    sol, sag = st.columns([1.7, 1], gap="large")
    with sol:
        c = pd.concat([df[(df["seviye"] == a["seviye"]) & (df["kod"] == k)].assign(seri=a["ad"])
                       for k, a in ALANLAR.items()])
        c["deger"] = c["endeks"]
        renkler = {a["ad"]: cizgi_rengi(a["ton"]) for a in ALANLAR.values() if a["ad"] in set(c["seri"])}
        st.altair_chart(cizgi(c, "seri", "Endeks (baz = 100)", renkler, yukseklik=300), width="stretch")
    with sag:
        st.markdown(liste_html([(a["ad"], tr_sayi(ozet[k]["endeks"]), ozet[k]["degisim"], ozet[k]["donem"], a["ton"])
                                for k, a in ALANLAR.items() if ozet[k]]), unsafe_allow_html=True)
        st.caption("Kira ayda bir güncellenir, değişimi aylıktır; diğerleri haftalıktır.")
    tahmini = [a["ad"] for k, a in ALANLAR.items() if ozet[k] and ozet[k]["durum"] == "yerine_konan"]
    if tahmini:
        st.caption(f"Tahmini: {', '.join(tahmini)} — bu dönem yeni fiyat yoktu; veri gelince düzeltilir.")
    if len(haftalar) == 1:
        st.caption("Şu an yalnızca baz haftası var; çizgiler ikinci haftadan itibaren oluşacak.")

    # 4) İllere göre genel endeks
    if len(veri_olan_iller(tum_df)) > 1:
        st.subheader("İllere göre genel endeks")
        iller_grafigi(tum_df, "genel", "GENEL")


def sayfa_kategoriler():
    hid, df = yukle_ya_da_dur()
    st.header("Kategoriler ve gruplar")
    kunye(hid, df)
    _, df = il_secimi(df)
    if df.empty:
        st.info("Bu il için henüz yayımlanmış bir değer yok.")
        return
    kategoriler = sorted(df.loc[df["seviye"] == "anket_kategorisi", "kod"].unique(), key=ad)
    kat = st.segmented_control("Kategori", kategoriler, format_func=ad, default=kategoriler[0] if kategoriler else None)
    if not kat:
        return
    # Ağaç: kategori -> alt kategori -> grup (endeks_degerleri'nde üst bilgisi yok; adlardan kurulur)
    from enflasyon.katalog import katalog_oku
    gruplar_csv = {g["grup"]: g for g in katalog_oku(PROJE / ayarlari_oku(PROJE)["gruplar_dosyasi"])}
    altlar = sorted({g["alt_kategori"] for g in gruplar_csv.values() if g["anket_kategorisi"] == kat}
                    & set(df.loc[df["seviye"] == "alt_kategori", "kod"]), key=ad)
    gruplar = sorted({k for k in df.loc[df["seviye"] == "grup", "kod"]
                      if k in gruplar_csv and gruplar_csv[k]["anket_kategorisi"] == kat})
    secim = df[((df["seviye"] == "anket_kategorisi") & (df["kod"] == kat))
               | ((df["seviye"] == "alt_kategori") & df["kod"].isin(altlar))].copy()
    secim["seri"], secim["deger"] = secim["kod"].map(ad), secim["endeks"]
    st.markdown(f"**{ad(kat)} ve alt kategorileri**")
    st.altair_chart(cizgi(secim, "seri", "Endeks (baz = 100)"), width="stretch")

    if gruplar:
        st.markdown("**Gruplar**")
        g_sec = st.multiselect("Grafikte gösterilecek gruplar", gruplar, default=gruplar[:5],
                               help="En fazla birkaç grubu birlikte seçmek grafiği okunur tutar.")
        if g_sec:
            gg = df[(df["seviye"] == "grup") & df["kod"].isin(g_sec)].copy()
            gg["seri"], gg["deger"] = gg["kod"], gg["endeks"]
            st.altair_chart(cizgi(gg, "seri", "Endeks (baz = 100)", yukseklik=300), width="stretch")
        son = max(df["donem"])
        tablo = df[(df["seviye"] == "grup") & df["kod"].isin(gruplar) & (df["donem"] == son)].copy()
        tablo["alt kategori"] = tablo["kod"].map(lambda k: ad(gruplar_csv[k]["alt_kategori"]))
        tablo = tablo.rename(columns={"kod": "grup", "gozlem_sayisi": "fiyatı izlenen ürün"})
        tablo = tablo.sort_values(["alt kategori", "grup"])
        tablo["endeks"] = tablo["endeks"].map(tr_sayi)
        tablo["fiyatı izlenen ürün"] = tablo["fiyatı izlenen ürün"].fillna(0).astype(int)
        st.table(tablo[["alt kategori", "grup", "endeks", "fiyatı izlenen ürün"]], hide_index=True)


# ---------------------------------------------------------------------------
# Alan sayfaları: market, dışarıda yeme-içme ve kira kendi endeksleriyle ayrı sekmelerde.
# Her biri kendi içinde hesaplanır: alt kategori endeksi yalnızca o alanın gruplarından
# (Jevons + Laspeyres) oluşur, baz 2026-W48 = 100. Diğer alanların fiyatı karışmaz.
# ---------------------------------------------------------------------------
def _gruplar_csv() -> list[dict]:
    from enflasyon.katalog import katalog_oku
    return katalog_oku(PROJE / ayarlari_oku(PROJE)["gruplar_dosyasi"])


def alan_sayfasi(alt: str, baslik: str, aciklama: str, aylik: bool = False) -> None:
    """Bir alanın (alt kategorinin) kendi endeksi: bülten, kartlar ve gruplar.
    aylik=True (kira): veri ayda bir geldiği için değişimler ve grafik aylıktır."""
    hid, tum_df = yukle_ya_da_dur()
    st.markdown(stil(), unsafe_allow_html=True)
    st.header(baslik)
    st.write(aciklama)
    kunye(hid, tum_df)
    il, df = il_secimi(tum_df)
    bilgi = ALANLAR[alt]
    ton, renk = bilgi["ton"], cizgi_rengi(bilgi["ton"])
    ay = aylik_tablo(df)
    o = alan_ozeti(df, ay, "alt_kategori", alt, aylik) if not df.empty else None
    if not o:
        st.info("Bu alan için " + ("" if il == TUM_ILLER else f"{il_adi(ayarlari_oku(PROJE), il)} ilinde ")
                + "henüz yayımlanmış bir değer yok; ilk fiyatlar girilip endeks yayımlanınca burada görünür.")
        return

    gruplar_bilgi = [g for g in _gruplar_csv() if g["alt_kategori"] == alt]
    var = set(df.loc[df["seviye"] == "grup", "kod"])
    gruplar = [g["grup"] for g in gruplar_bilgi if g["grup"] in var]
    agirlik = {g["grup"]: float(g["agirlik"]) for g in gruplar_bilgi}
    g_ozet = {g: alan_ozeti(df, ay, "grup", g, aylik) for g in gruplar}
    son = max(df["donem"])

    def seri(seviye, kod):
        if aylik:
            s = ay[(ay["seviye"] == seviye) & (ay["kod"] == kod)].rename(columns={"ay": "donem"})
        else:
            s = df[(df["seviye"] == seviye) & (df["kod"] == kod)]
        return s.sort_values("donem").assign(deger=lambda d: d["endeks"])[["donem", "deger"]]
    x_baslik = "Ay" if aylik else "Hafta"

    # 1) Bülten
    with st.container(border=True):
        sol, sag = st.columns([1, 1.35], gap="large", vertical_alignment="center")
        donem_adi = ay_adi(ay[(ay["seviye"] == "alt_kategori") & (ay["kod"] == alt)]["ay"].max()) if aylik \
            else hafta_tarihi(son)
        with sol:
            if o["degisim"] is None:
                ust, buyuk = f"Başlangıç {'ayı' if aylik else 'haftası'} · {donem_adi}", tr_sayi(o["endeks"])
                cumle = (f"{baslik} endeksi bu dönemde 100 ile başladı. Değişimler ikinci "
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
            st.markdown(f"<div class='em-bulten'><p class='em-ust'>{ust}</p><p class='em-buyuk'>{buyuk}</p>"
                        f"<p class='em-cumle'>{cumle}</p></div>", unsafe_allow_html=True)
        with sag:
            st.altair_chart(alan_grafigi(seri("alt_kategori", alt), renk, x_baslik=x_baslik,
                                         karsilastirma=seri("genel", "GENEL"), karsilastirma_adi="Genel endeks",
                                         y_baslik=None, yukseklik=230), width="stretch")
            st.caption("Gri kesikli çizgi: genel endeks (karşılaştırma için).")

    # 2) Kartlar (alanın kendi tonunda)
    izlenen = int(df[(df["seviye"] == "grup") & df["kod"].isin(gruplar) & (df["donem"] == son)]["gozlem_sayisi"]
                  .fillna(0).sum())
    ikinci = "—" if o["ikinci"] is None else ("▲ " if o["ikinci"] > 0.005 else "▼ " if o["ikinci"] < -0.005 else "") \
        + "%" + tr_sayi(abs(o["ikinci"]))
    st.markdown(kartlar_html([
        kart_html(f"{baslik} endeksi", tr_sayi(o["endeks"]), o["degisim"], o["donem"], ton),
        kart_html(f"{o['ikinci_donem'].capitalize()} değişim", ikinci, None, "", ton,
                  alt_metin="geçen yılın aynı ayına göre" if o["ikinci_donem"] == "yıllık" else "önceki aya göre"),
        kart_html("İzlenen fiyat serisi", str(izlenen), None, "", ton,
                  alt_metin=f"{len(gruplar)} grupta, {'mahalle × kaynak' if aylik else 'ürün × mağaza'}"),
    ]), unsafe_allow_html=True)
    if o["durum"] == "yerine_konan":
        st.warning("Son dönemde bu alanda yeni fiyat yok; değer tahminidir ve veri gelince düzeltilir.")

    # 3) İllere göre bu alan
    if len(veri_olan_iller(tum_df[(tum_df["seviye"] == "alt_kategori") & (tum_df["kod"] == alt)])) > 1:
        st.subheader(f"İllere göre {baslik.lower()}")
        iller_grafigi(tum_df[(tum_df["seviye"] == "alt_kategori") & (tum_df["kod"] == alt)],
                      "alt_kategori", alt, aylik)

    if not gruplar:
        return
    # 4) Gruplar: liste + seçilen grubun grafiği
    st.subheader("Gruplar")
    sol, sag = st.columns([1, 1.5], gap="large")
    with sol:
        sira = sorted(gruplar, key=lambda g: -(g_ozet[g]["degisim"] if g_ozet[g] and g_ozet[g]["degisim"] is not None
                                              else -1e9))
        st.markdown(liste_html([
            (g + (" · tahmini" if g_ozet[g]["durum"] == "yerine_konan" else ""), tr_sayi(g_ozet[g]["endeks"]),
             g_ozet[g]["degisim"], "", None) for g in sira if g_ozet[g]]), unsafe_allow_html=True)
        st.caption(f"Değişim: {o['donem']}. “Tahmini”: o dönem grupta yeni fiyat yoktu; alanın diğer gruplarının "
                   "değişimiyle yürütüldü.")
    with sag:
        varsayilan = max(gruplar, key=lambda g: agirlik.get(g, 0))
        secili = st.selectbox("Grafikte gösterilecek grup", gruplar, index=gruplar.index(varsayilan),
                              key=f"grup_{alt}")
        st.altair_chart(alan_grafigi(seri("grup", secili), renk, x_baslik=x_baslik,
                                     karsilastirma=seri("alt_kategori", alt), karsilastirma_adi=f"{baslik} endeksi",
                                     yukseklik=260), width="stretch")
        st.caption(f"Gri kesikli çizgi: {baslik.lower()} endeksinin tamamı.")


def sayfa_kira():
    alan_sayfasi("kira", "Kira",
                 "Üniversite kampüsleri çevresindeki mahallelerde kiralık ilanların m² fiyatı (TL/m²). Her kampüs "
                 "bir gruptur; mahalleler kendi geçmişiyle karşılaştırılır. Veri ayda bir gelir. Bunlar *istenen* "
                 "ilan fiyatlarıdır, imzalanan sözleşme kirası değildir.", aylik=True)


def sayfa_disarida():
    alan_sayfasi("disarida_yeme_icme", "Dışarıda yeme-içme",
                 "Restoran, kafe, fırın ve yemekhanede öğrencinin ödediği porsiyon fiyatları (TL/porsiyon): burger, "
                 "döner, pizza, kahve, çay, yemekhane…")


def sayfa_market():
    alan_sayfasi("market_gida", "Market alışverişi",
                 "Migros, ŞOK, BİM, A101 ve CarrefourSA'da aynı temel ürünlerin birim fiyatları (TL/kg, TL/L, TL/adet): "
                 "ekmek, süt, yumurta, makarna, pirinç, yağ, sebze…")


def sayfa_aylik():
    hid, df = yukle_ya_da_dur()
    st.header("Aylık değişim")
    kunye(hid, df)
    st.write("Aylık endeks, ayın haftalık endekslerinin ortalamasıdır. Değişimler bir önceki aya ve "
             "geçen yılın aynı ayına göredir.")
    _, df = il_secimi(df)
    if df.empty:
        st.info("Bu il için henüz yayımlanmış bir değer yok.")
        return
    ay = aylik_tablo(df)
    ay = ay[ay["seviye"].isin(["genel", "anket_kategorisi", "alt_kategori"])].copy()
    ay["düzey"], ay["ad"] = ay["seviye"].map(SEVIYE_ADLARI), ay["kod"].map(ad)
    ay = ay.rename(columns={"endeks": "aylık ort. endeks", "aylik_degisim": "aylık %", "yillik_degisim": "yıllık %"})
    sira = {"genel": 0, "anket_kategorisi": 1, "alt_kategori": 2}
    ay = ay.sort_values(["ay", "seviye"], key=lambda s: s.map(sira) if s.name == "seviye" else s, ascending=[False, True])
    bos = ay["aylık %"].isna().all()
    ay["aylık ort. endeks"] = ay["aylık ort. endeks"].map(tr_sayi)
    for s in ("aylık %", "yıllık %"):
        ay[s] = pd.to_numeric(ay[s], errors="coerce").map(lambda x: tr_sayi(x, isaret=True))
    st.table(ay[["ay", "düzey", "ad", "aylık ort. endeks", "aylık %", "yıllık %"]], hide_index=True)
    if bos:
        st.caption("Aylık değişim ikinci aydan, yıllık değişim on üçüncü aydan itibaren hesaplanır.")


def sayfa_yontem():
    st.header("Yöntem")
    st.markdown("""
**Ne ölçüyoruz?** Bir üniversite öğrencisinin düzenli harcadığı ürün ve hizmetlerin fiyatlarındaki
değişimi: yemek (restoran, kafe, market), barınma (kira), ulaşım, sosyal yaşam ve kişisel bakım.

**Hangi fiyat?** Öğrencinin **ödediği** fiyat. Herkese açık indirimler dahildir; kupon, üyelik kartı,
“sepette X TL indirim” gibi koşullu indirimler dahil değildir. Fiyatlar birim fiyata çevrilir
(TL/kg, TL/L, TL/adet, TL/porsiyon, kirada TL/m²); paket küçülürse bu da fiyat artışı olarak görünür.

**Nasıl hesaplıyoruz?**
1. Her hafta her ürünün fiyatı bir önceki haftayla karşılaştırılır.
2. Aynı gruptaki ürünlerin (ör. bütün marketlerdeki süt) değişimlerinin ağırlıklı **geometrik
   ortalaması** grubun haftalık değişimidir (*Jevons*). Her mağazanın ürünü kendi geçmişiyle
   karşılaştırılır; farklı markalar birbiriyle karşılaştırılmaz.
3. Gruplar, alt kategoriler ve kategoriler sabit ağırlıklarla birleştirilir (*Laspeyres*).
   Ağırlıklar öğrencilerin harcama payını yansıtır.
4. **Baz:** 2026'nın 48. haftası (23–29 Kasım) = 100. Endeks 104 ise fiyatlar bazdan bu yana
   ortalama %4 artmıştır.

**Bir fiyat eksikse?** O hafta fiyatı alınamayan ürünün fiyatı, aynı gruptaki diğer ürünlerin
değişimiyle en fazla 3 hafta tahmin edilir; ürün geri gelince gerçek fiyatıyla düzeltilir. Bir
kategoride o hafta hiç veri yoksa “tahmini” olarak işaretlenir. Geç gelen veriler (ör. aylık kira)
sonraki hesaplamada son haftaları düzeltebilir; bu yüzden her yayımın bir **hesaplama numarası** vardır.

**Aylık ve yıllık değişim:** Ayın haftalık endekslerinin ortalaması alınır ve önceki aya / geçen yılın
aynı ayına göre karşılaştırılır.

**İller:** Endeks **İstanbul, Ankara ve İzmir** için ayrı ayrı hesaplanır. Her ilin endeksi o ildeki
restoranların, marketlerin ve kampüs çevresi kiraların fiyatlarıyla hesaplanır; her ilde aynı fiyatla
satılan ürünler (ör. dijital abonelikler) her ilin endeksine girer. **İllerin birlikte** serisi, illerin
endekslerinin sabit il ağırlıklarıyla ortalamasıdır. Bir ilin ölçümü sonradan başladıysa o il, katıldığı
haftadan sonraki değişimleriyle hesaba girer; seride yapay sıçrama olmaz. İllerin endeksleri fiyat
*düzeyini* değil, bazdan bu yana *değişimi* gösterir: Ankara'nın endeksinin İstanbul'unkinden yüksek
olması Ankara'nın daha pahalı olduğu anlamına gelmez, fiyatların orada daha çok arttığı anlamına gelir.
""")
    st.subheader("Veri kaynakları")
    st.markdown("- **Restoran ve kafe menüleri:** Yemeksepeti, Trendyol Go ve işletmelerin kendi siteleri\n"
                "- **Market:** Migros ve ŞOK siteleri; BİM, A101 ve CarrefourSA için gönüllülerin kanıtlı "
                "(ekran görüntüsü/fotoğraf) girişi\n"
                "- **Kira:** üniversite kampüsleri çevresindeki mahallelerin kiralık ilan m² fiyatı (aylık). "
                "Bunlar *istenen* ilan fiyatlarıdır, gerçekleşen sözleşme kirası değildir.\n"
                "- Siteler kibarca (istekler arasında 45–90 saniye) ve robots.txt kurallarına uyularak okunur; "
                "bot korumaları aşılmaz.")


def sayfa_indir():
    hid, df = yukle_ya_da_dur()
    st.header("Veriyi indir")
    kunye(hid, df)
    st.write("Yayımlanan hesaplamanın bütün haftalık değerleri (genel, kategori, alt kategori, grup), "
             "her il için ayrı. **il** sütunu: istanbul, ankara, izmir; **tum** = illerin birlikte serisi.")
    cikti = df[["il", "donem", "seviye", "kod", "endeks", "durum", "gozlem_sayisi"]].rename(
        columns={"donem": "hafta", "gozlem_sayisi": "fiyati_izlenen_urun"}).sort_values(["il", "hafta", "seviye", "kod"])
    st.download_button("Haftalık endeks (CSV)", cikti.to_csv(index=False).encode("utf-8-sig"),
                       file_name=f"ogrenci_enflasyon_endeksi_hesaplama_{hid}_haftalik.csv", mime="text/csv",
                       type="primary")
    ay = aylik_tablo(df)
    st.download_button("Aylık endeks ve değişimler (CSV)", ay.round(4).to_csv(index=False).encode("utf-8-sig"),
                       file_name=f"ogrenci_enflasyon_endeksi_hesaplama_{hid}_aylik.csv", mime="text/csv")
    st.caption("Kullanırken kaynak gösterin: “Öğrenci Enflasyon Masası, hesaplama no "
               f"{hid}”. Sonraki hesaplamalarda geç gelen verilerle son haftalar düzeltilebilir.")
