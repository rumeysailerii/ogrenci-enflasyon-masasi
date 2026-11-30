"""
Yönetici panosu (pano/app.py) ile okur panosunun (pano/okur.py) ortak parçaları:
renkler, adlar, grafik ve yayımlanan hesaplamanın okunması.

Bu dosya veritabanına YAZMAZ; okur panosu yalnızca bunu ve salt okunur bağlantıyı kullanır.
"""
from __future__ import annotations

import altair as alt
import pandas as pd

# Kategori renkleri SABİT sırada (filtre değişse de bir kategorinin rengi değişmez).
# Doğrulanmış kategorik palet (renk körlüğüne uygun sıra); 1. renk genel endeks.
SERI_ADLARI = {"GENEL": "Genel", "yemek": "Yemek", "barinma": "Barınma", "ulasim": "Ulaşım",
               "sosyal_yasam": "Sosyal yaşam", "kirtasiye": "Kırtasiye",
               "saglik": "Sağlık (2026-12-02 öncesi)"}
SERI_RENKLERI = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#6250d6"]
DURUM_ADLARI = {"baz": "baz", "hesaplandi": "kendi verisiyle", "yerine_konan": "kardeşlerinden yürütüldü",
                "yeni": "yeni katıldı"}
SEVIYE_ADLARI = {"genel": "Genel", "anket_kategorisi": "Kategori", "alt_kategori": "Alt kategori",
                 "grup": "Grup"}
ALT_KATEGORI_ADLARI = {"disarida_yeme_icme": "Dışarıda yeme-içme", "market_gida": "Market gıda",
                       "sehir_ici": "Şehir içi ulaşım", "sehirlerarasi": "Şehirlerarası ulaşım",
                       "yurt": "Yurt", "kira": "Kira", "enerji": "Enerji",
                       "egitim_kirtasiye": "Eğitim / kırtasiye", "dijital_abonelik": "Dijital abonelik",
                       "kultur_eglence": "Kültür / eğlence", "kisisel_bakim": "Kişisel bakım / temizlik",
                       "kirtasiye": "Kırtasiye"}


# İllerin grafik renkleri (sabit sıra; tüm iller serisi koyu gri)
IL_RENKLERI = {"istanbul": "#2a78d6", "ankara": "#eb6834", "izmir": "#1baf7a"}
TUM_ILLER_RENGI = "#6b6862"


def il_rengi(il: str, sira: int = 0) -> str:
    return IL_RENKLERI.get(il) or (TUM_ILLER_RENGI if il == "tum" else SERI_RENKLERI[(sira + 3) % len(SERI_RENKLERI)])


def ad(kod: str) -> str:
    """Kodun okunur adı (yemek -> Yemek, market_gida -> Market gıda; gruplar zaten okunur)."""
    return SERI_ADLARI.get(kod) or ALT_KATEGORI_ADLARI.get(kod) or kod


def tr_sayi(x: float | None, basamak: int = 2, isaret: bool = False) -> str:
    """Türkçe sayı yazımı: 1234.5 -> 1.234,50"""
    if x is None or pd.isna(x):
        return "—"
    s = f"{x:+,.{basamak}f}" if isaret else f"{x:,.{basamak}f}"
    return s.replace(",", "§").replace(".", ",").replace("§", ".")


def cizgi(df: pd.DataFrame, seri_sutunu: str | None, y_baslik: str, renkler: dict | None = None,
          yukseklik: int = 320, x_baslik: str = "Hafta", sira: list | None = None) -> alt.Chart:
    """Tek eksenli çizgi grafiği; üzerine gelince haftayı ve değerleri gösterir.
    sira: 'donem' değerleri okunur etiketse (ör. '30 Kas') eksendeki sırası."""
    x = alt.X("donem:O", title=x_baslik, axis=alt.Axis(labelAngle=0), sort=sira if sira else "ascending")
    y = alt.Y("deger:Q", title=y_baslik, scale=alt.Scale(zero=False), axis=alt.Axis(format=",.1f"))
    renk = (alt.Color(f"{seri_sutunu}:N", title=None, legend=alt.Legend(orient="top", columns=2, labelLimit=0, symbolType="circle"),
                      scale=alt.Scale(domain=list(renkler), range=list(renkler.values())) if renkler else alt.Undefined)
            if seri_sutunu else alt.value(SERI_RENKLERI[0]))
    taban = alt.Chart(df).encode(x=x, y=y, color=renk)
    yakin = alt.selection_point(nearest=True, on="pointerover", fields=["donem"], empty=False)
    ipucu = [alt.Tooltip("donem:O", title=x_baslik), alt.Tooltip("deger:Q", title=y_baslik, format=",.2f")]
    if seri_sutunu:
        ipucu.insert(1, alt.Tooltip(f"{seri_sutunu}:N", title="Seri"))
    cizgi_ = taban.mark_line(strokeWidth=2)
    nokta = taban.mark_point(filled=True, size=70).encode(tooltip=ipucu)
    dikey = (alt.Chart(df).mark_rule(color="#8a8a85", strokeWidth=1).encode(x=x)
             .transform_filter(yakin).add_params(yakin))
    return grafik_ayari((cizgi_ + nokta + dikey).properties(height=yukseklik))


def yayimlanan_hesaplama(motor) -> tuple[int | None, pd.DataFrame]:
    """Son kayıtlı (yayımlanan) hesaplama: test çekimleri hariç, liste fiyatı yan serisi hariç,
    ödenen fiyatla yapılmış en büyük numaralı hesaplama."""
    from sqlalchemy import func, inspect, select

    from enflasyon import veritabani as vt
    e = vt.endeks_degerleri
    with motor.connect() as bag:
        # Okur bağlantısı tabloyu güncelleyemez: il sütunu henüz eklenmemiş (eski) bir
        # veritabanında da çalışsın diye yalnız var olan sütunlar okunur.
        mevcut = {c["name"] for c in inspect(bag).get_columns("endeks_degerleri")}
        hid = bag.execute(select(func.max(e.c.hesaplama_id))
                          .where(e.c.yontem_surumu.like("%test_dahil=0%"))
                          .where(e.c.yontem_surumu.not_like("%normal_fiyat%"))).scalar()
        if hid is None:
            return None, pd.DataFrame()
        df = pd.DataFrame(bag.execute(select(*[c for c in e.c if c.name in mevcut])
                                      .where(e.c.hesaplama_id == hid)).mappings().all())
    if "il" not in df:
        df["il"] = vt.ESKI_HESAPLAMA_ILI
    df["endeks"] = df["endeks"].astype(float)
    return hid, df


def aylik_tablo(df: pd.DataFrame) -> pd.DataFrame:
    """Haftalık endeksten aylık ortalama endeks ve aylık / yıllık değişim (%)."""
    from enflasyon.endeks import hafta_ayi
    if df.empty:
        return pd.DataFrame()
    anahtar = ["il", "seviye", "kod"] if "il" in df else ["seviye", "kod"]
    d = df.assign(ay=df["donem"].map(hafta_ayi))
    ay = d.groupby([*anahtar, "ay"], as_index=False)["endeks"].mean()
    ay = ay.sort_values([*anahtar, "ay"])
    ay["aylik_degisim"] = ay.groupby(anahtar)["endeks"].pct_change() * 100
    onceki_yil = ay.assign(ay=ay["ay"].map(lambda a: f"{int(a[:4]) + 1}{a[4:]}"))[[*anahtar, "ay", "endeks"]]
    ay = ay.merge(onceki_yil.rename(columns={"endeks": "gecen_yil"}), on=[*anahtar, "ay"], how="left")
    ay["yillik_degisim"] = (ay["endeks"] / ay["gecen_yil"] - 1) * 100
    return ay.drop(columns="gecen_yil")


# =============================================================================
# Okur ekranı görünümü: renkli alan kartları + bülten düzeni
# (renkler doğrulandı: kategorik palet, açıkta değer listesiyle birlikte kullanılır)
# =============================================================================
TEMA = {
    "acik": {"kart": "#ffffff", "kenar": "#e8e6e0", "yazi": "#1d1c1a", "yazi2": "#6b6862",
             "artis": "#b4461c", "azalis": "#2f7d32", "ayrac": "#f1f0ec"},
    "koyu": {"kart": "#232322", "kenar": "#383835", "yazi": "#f0efec", "yazi2": "#c3c2b7",
             "artis": "#f0997b", "azalis": "#7cc47f", "ayrac": "#2e2e2c"},
}
# Her alanın sabit tonu: kart zemini / etiket / değer ve grafik çizgisi (açık, koyu)
TONLAR = {
    "mavi":    {"acik": ("#e6f1fb", "#185fa5", "#0c447c"), "koyu": ("#0c447c", "#b5d4f4", "#e6f1fb"),
                "cizgi": ("#2a78d6", "#3987e5")},
    "turkuaz": {"acik": ("#e1f5ee", "#0f6e56", "#085041"), "koyu": ("#085041", "#9fe1cb", "#e1f5ee"),
                "cizgi": ("#1baf7a", "#199e70")},
    "mercan":  {"acik": ("#faece7", "#993c1d", "#712b13"), "koyu": ("#712b13", "#f5c4b3", "#faece7"),
                "cizgi": ("#eb6834", "#d95926")},
    "amber":   {"acik": ("#faeeda", "#854f0b", "#633806"), "koyu": ("#633806", "#fac775", "#faeeda"),
                "cizgi": ("#eda100", "#c98500")},
}
# Okur ekranındaki alanlar (sıra = kartların ve grafikteki serilerin sabit sırası)
ALANLAR = {
    "GENEL":              {"ad": "Genel endeks", "seviye": "genel", "ton": "mavi", "aylik": False},
    "kira":               {"ad": "Kira", "seviye": "alt_kategori", "ton": "turkuaz", "aylik": True},
    "disarida_yeme_icme": {"ad": "Dışarıda yeme-içme", "seviye": "alt_kategori", "ton": "mercan", "aylik": False},
    "market_gida":        {"ad": "Market alışverişi", "seviye": "alt_kategori", "ton": "amber", "aylik": False},
}


# Karanlık modda uyarı kutuları: (tür, zemin, yazı). Yazı/zemin karşıtlığı 7:1'in üstünde.
KOYU_UYARI = [
    ("Info", "#1b2a40", "#b5d2f7"),
    ("Success", "#16302a", "#9fdcc4"),
    ("Warning", "#352a12", "#f2d58f"),
    ("Error", "#3a1d1d", "#f5b3ad"),
]


def koyu_mu() -> bool:
    """Karanlık mod açık mı? Kenar çubuğundaki "Karanlık mod" anahtarı (session_state["koyu"]).
    Not: st.context.theme tarayıcının/sistemin ayarını bildirir; ona bakılmaz, çünkü uygulamanın
    zemini o ayarla değil bu anahtarla değişir."""
    try:
        import streamlit as st
        from streamlit import runtime
        if not runtime.exists():        # Streamlit dışında (ör. internet sitesi): açık tema
            return False
        return bool(st.session_state.get("koyu", False))
    except Exception:
        return False


KOYU = {"zemin": "#1a1a19", "zemin2": "#232322", "kenar_cubugu": "#141413", "kenar": "#383835",
        "yazi": "#f0efec", "yazi2": "#c3c2b7", "soluk": "#a3a19a", "secili": "#2c2c2a", "izgara": "#2e2e2c"}


def koyu_css() -> str:
    """Karanlık mod: Streamlit'in açık temasını sayfa düzeyinde koyu tonlara çevirir.
    (Streamlit temayı çalışırken değiştirmeye izin vermediği için CSS ile yapılır.)"""
    k = KOYU
    # Bilgi / başarı / uyarı / hata kutuları: açık temanın açık zeminleri koyu sayfada yazıyı
    # okunmaz yapıyordu; her tür kendi renginin koyu zeminli tonunu alır.
    uyari_kutulari = "\n".join(
        f'.stApp .stAlertContainer:has([data-testid="stAlertContent{tur}"]) {{background:{zemin} !important}}\n'
        f'.stApp .stAlertContainer:has([data-testid="stAlertContent{tur}"]) * {{color:{yazi} !important}}'
        for tur, zemin, yazi in KOYU_UYARI)
    return f"""<style>
.stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"], [data-testid="stHeader"],
[data-testid="stBottomBlockContainer"] {{background:{k['zemin']} !important; color:{k['yazi']}}}
[data-testid="stSidebar"], [data-testid="stSidebar"] > div {{background:{k['kenar_cubugu']} !important}}
[data-testid="stSidebar"] * {{color:{k['yazi2']}}}
[data-testid="stSidebarNavLink"][aria-current="page"], [data-testid="stSidebarNavLink"]:hover {{background:{k['secili']} !important}}
[data-testid="stSidebarNavLink"][aria-current="page"] span {{color:{k['yazi']} !important}}
.stApp h1, .stApp h2, .stApp h3, .stApp h4, .stApp h5, .stApp li, .stApp label,
.stApp [data-testid="stMarkdownContainer"] {{color:{k['yazi']}}}
.stApp [data-testid="stMarkdownContainer"] > p, .stApp [data-testid="stWidgetLabel"] p {{color:{k['yazi']}}}
.stApp .em-artis {{color:{TEMA['koyu']['artis']} !important}}
.stApp .em-azalis {{color:{TEMA['koyu']['azalis']} !important}}
.stApp .em-sabit {{color:{TEMA['koyu']['yazi2']} !important}}
.stApp [data-testid="stCaptionContainer"], .stApp [data-testid="stCaptionContainer"] * {{color:{k['soluk']} !important}}
.stApp [data-testid="stVerticalBlock"][data-test-border="true"], .stApp div[class*="BorderWrapper"],
.stApp [data-testid="stVerticalBlockBorderWrapper"] {{border-color:{k['kenar']} !important}}
.stApp [data-baseweb="select"] > div, .stApp [data-baseweb="input"], .stApp input, .stApp textarea,
.stApp [data-baseweb="base-input"] {{background:{k['zemin2']} !important; color:{k['yazi']} !important;
  border-color:{k['kenar']} !important}}
[data-baseweb="popover"] ul, [data-baseweb="popover"] li, [data-baseweb="menu"] {{background:{k['zemin2']} !important;
  color:{k['yazi']} !important}}
[data-baseweb="popover"] li:hover, [data-baseweb="popover"] li[aria-selected="true"] {{background:{k['secili']} !important}}
.stApp [data-baseweb="tag"] {{background:{k['secili']} !important}}
.stApp button[kind], .stApp [data-testid="stBaseButton-secondary"], .stApp [data-testid="stDownloadButton"] button
  {{background:{k['zemin2']} !important; color:{k['yazi']} !important; border-color:{k['kenar']} !important}}
.stApp [data-testid="stBaseButton-primary"] {{color:#fff !important}}
.stApp [data-testid="stTable"] table, .stApp [data-testid="stTable"] th, .stApp [data-testid="stTable"] td
  {{background:{k['zemin']} !important; color:{k['yazi']} !important; border-color:{k['kenar']} !important}}
.stApp [data-testid="stTable"] th {{background:{k['zemin2']} !important; color:{k['yazi2']} !important}}
.stApp code, .stApp pre {{background:{k['zemin2']} !important; color:{k['yazi']} !important}}
.stApp [data-testid="stExpander"] details {{border-color:{k['kenar']} !important}}
.stApp [data-testid="stSegmentedControl"] button {{background:{k['zemin2']} !important; color:{k['yazi2']} !important}}
{uyari_kutulari}
</style>"""


def grafik_ayari(grafik):
    """Karanlık modda grafiğin eksen, yazı ve ızgara renkleri (açık modda Streamlit teması kullanılır)."""
    if not koyu_mu():
        return grafik
    k = KOYU
    return (grafik.configure(background="transparent")
            .configure_axis(labelColor=k["yazi2"], titleColor=k["yazi2"], gridColor=k["izgara"],
                            domainColor=k["kenar"], tickColor=k["kenar"])
            .configure_legend(labelColor=k["yazi"], titleColor=k["yazi2"])
            .configure_view(stroke=None))


def _mod() -> str:
    return "koyu" if koyu_mu() else "acik"


def cizgi_rengi(ton: str) -> str:
    return TONLAR[ton]["cizgi"][1 if koyu_mu() else 0]


def stil() -> str:
    """Okur sayfalarının kart / bülten / liste biçimleri (sayfanın başında bir kez basılır)."""
    t = TEMA[_mod()]
    return f"""<style>
.em-izgara{{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin:.25rem 0 1rem}}
.em-kart{{border-radius:14px;padding:14px 16px}}
.em-kart .e{{font-size:.82rem;margin:0}}
.em-kart .d{{font-size:1.75rem;font-weight:600;line-height:1.15;margin:.15rem 0;font-variant-numeric:tabular-nums}}
.em-kart .c{{font-size:.82rem;margin:0}}
.em-bulten .em-ust{{font-size:.82rem;color:{t['yazi2']};margin:0}}
.em-bulten .em-buyuk{{font-size:3.1rem;font-weight:600;line-height:1.05;margin:.25rem 0 .5rem;color:{t['yazi']};
  font-variant-numeric:tabular-nums;letter-spacing:-.01em}}
.em-bulten .em-cumle{{font-size:1.02rem;line-height:1.6;color:{t['yazi']};margin:0}}
.em-liste{{margin:.25rem 0 0}}
.em-liste .s{{display:flex;justify-content:space-between;align-items:center;gap:12px;padding:.55rem 0;
  border-bottom:1px solid {t['ayrac']};font-size:.92rem;color:{t['yazi']}}}
.em-liste .s:last-child{{border-bottom:none}}
.em-liste .n{{display:inline-block;width:.6rem;height:.6rem;border-radius:50%;margin-right:.5rem}}
.em-liste .v{{font-variant-numeric:tabular-nums;white-space:nowrap}}
.em-artis{{color:{t['artis']}}}.em-azalis{{color:{t['azalis']}}}.em-sabit{{color:{t['yazi2']}}}
</style>"""


def degisim_html(x: float | None, donem: str = "", ton: str | None = None) -> str:
    """▲ %1,10 bu hafta — yön işareti rengin yanında anlamı taşır (yalnız renge dayanmaz)."""
    if x is None or pd.isna(x):
        return f"<span class='em-sabit'>— {donem}</span>".strip()
    isaret = "▲" if x > 0.005 else "▼" if x < -0.005 else "■"
    metin = f"{isaret} %{tr_sayi(abs(x))} {donem}".strip()
    if ton:      # renkli kartın içinde: kartın kendi yazı tonu
        return f"<span>{metin}</span>"
    sinif = "em-artis" if isaret == "▲" else "em-azalis" if isaret == "▼" else "em-sabit"
    return f"<span class='{sinif}'>{metin}</span>"


def kart_html(etiket: str, deger: str, degisim: float | None, donem: str, ton: str,
              alt_metin: str | None = None) -> str:
    """Alanın tonunda kart. alt_metin verilirse değişim yerine o yazılır."""
    zemin, etiket_r, deger_r = TONLAR[ton][_mod()]
    alt_satir = alt_metin if alt_metin is not None else degisim_html(degisim, donem, ton)
    return (f"<div class='em-kart' style='background:{zemin}'>"
            f"<p class='e' style='color:{etiket_r}'>{etiket}</p>"
            f"<p class='d' style='color:{deger_r}'>{deger}</p>"
            f"<p class='c' style='color:{etiket_r}'>{alt_satir}</p></div>")


def kartlar_html(kartlar: list[str]) -> str:
    return "<div class='em-izgara'>" + "".join(kartlar) + "</div>"


def liste_html(satirlar: list[tuple]) -> str:
    """satirlar: (ad, deger_metni, degisim, donem, ton|None)"""
    parca = []
    for ad_, deger, degisim, donem, ton in satirlar:
        nokta = f"<span class='n' style='background:{cizgi_rengi(ton)}'></span>" if ton else ""
        parca.append(f"<div class='s'><span>{nokta}{ad_}</span>"
                     f"<span class='v'>{deger}&nbsp;&nbsp;{degisim_html(degisim, donem)}</span></div>")
    return "<div class='em-liste'>" + "".join(parca) + "</div>"


def alan_grafigi(df: pd.DataFrame, renk: str, y_baslik: str | None = "Endeks (baz = 100)", x_baslik: str = "Hafta",
                 karsilastirma: pd.DataFrame | None = None, karsilastirma_adi: str = "",
                 yukseklik: int = 260, sira: list | None = None) -> alt.Chart:
    """Tek serilik dolgulu çizgi (son değer etiketli). İsteğe bağlı gri karşılaştırma çizgisi.
    df: donem, deger sütunları. sira: 'donem' okunur etiketse eksendeki sırası (son değer = sıranın sonu)."""
    r, g, b = (int(renk[i:i + 2], 16) for i in (1, 3, 5))
    x = alt.X("donem:O", title=x_baslik, axis=alt.Axis(labelAngle=0, grid=False),
              sort=sira if sira else "ascending")
    tum = pd.concat([df["deger"], karsilastirma["deger"]]) if karsilastirma is not None and not karsilastirma.empty \
        else df["deger"]
    alt_s, ust_s = float(tum.min()), float(tum.max())
    pay = max((ust_s - alt_s) * 0.15, 1.5)
    y = alt.Y("deger:Q", title=y_baslik, scale=alt.Scale(domain=[alt_s - pay, ust_s + pay], nice=False),
              axis=alt.Axis(format=",.1f", tickCount=4))
    ipucu = [alt.Tooltip("donem:O", title=x_baslik), alt.Tooltip("deger:Q", title="Endeks", format=",.2f")]
    taban = alt.Chart(df).encode(x=x, y=y)
    # Dolgu eksenin alt sınırında biter (0'a inip eksenin altına taşmasın)
    dolgu = taban.mark_area(line=False, clip=True, color=alt.Gradient(
        gradient="linear", x1=1, x2=1, y1=1, y2=0,
        stops=[alt.GradientStop(color=f"rgba({r},{g},{b},0.02)", offset=0),
               alt.GradientStop(color=f"rgba({r},{g},{b},0.22)", offset=1)])).encode(y2=alt.datum(alt_s - pay))
    cizgi_ = taban.mark_line(color=renk, strokeWidth=2.5)
    nokta = taban.mark_point(color=renk, filled=True, size=60, opacity=0.001).encode(tooltip=ipucu)
    son = (df.assign(_s=df["donem"].map({d: i for i, d in enumerate(sira)})).sort_values("_s").drop(columns="_s")
           if sira else df.sort_values("donem")).tail(1)
    son_nokta = alt.Chart(son).mark_point(color=renk, filled=True, size=70).encode(x=x, y=y)
    son_yazi = alt.Chart(son.assign(etiket=son["deger"].map(tr_sayi))).mark_text(
        align="right", dx=-8, dy=-12, fontSize=13, fontWeight=600, color=renk).encode(x=x, y=y, text="etiket:N")
    katman = [dolgu, cizgi_, nokta, son_nokta, son_yazi]
    if karsilastirma is not None and not karsilastirma.empty:
        gri = "#8a8984" if koyu_mu() else "#a3a19a"
        katman.insert(0, alt.Chart(karsilastirma).mark_line(color=gri, strokeWidth=1.5, strokeDash=[4, 3])
                      .encode(x=x, y=y, tooltip=[alt.Tooltip("donem:O", title=x_baslik),
                                                 alt.Tooltip("deger:Q", title=karsilastirma_adi, format=",.2f")]))
    return grafik_ayari(alt.layer(*katman).properties(height=yukseklik))


def alan_ozeti(df: pd.DataFrame, ay: pd.DataFrame, seviye: str, kod: str, aylik: bool) -> dict | None:
    """Bir serinin son değeri ve manşet değişimi.
    Haftalık seriler: son hafta ve haftalık değişim; aylık seriler (kira): son ay ortalaması ve aylık değişim."""
    s = df[(df["seviye"] == seviye) & (df["kod"] == kod)].sort_values("donem")
    if s.empty:
        return None
    a = ay[(ay["seviye"] == seviye) & (ay["kod"] == kod)].sort_values("ay") if not ay.empty else ay
    aylik_degisim = a["aylik_degisim"].iloc[-1] if len(a) > 1 else None
    yillik = a["yillik_degisim"].iloc[-1] if len(a) and pd.notna(a["yillik_degisim"].iloc[-1]) else None
    if aylik:
        return {"endeks": a["endeks"].iloc[-1], "degisim": aylik_degisim, "donem": "bu ay",
                "ikinci": yillik, "ikinci_donem": "yıllık", "durum": s["durum"].iloc[-1]}
    haftalik = (s["endeks"].iloc[-1] / s["endeks"].iloc[-2] - 1) * 100 if len(s) > 1 else None
    return {"endeks": s["endeks"].iloc[-1], "degisim": haftalik, "donem": "bu hafta",
            "ikinci": aylik_degisim, "ikinci_donem": "aylık", "durum": s["durum"].iloc[-1]}


def bulten_cumlesi(ozetler: dict) -> str:
    """Veriden kendiliğinden yazılan bir-iki cümlelik yorum (genel bakış)."""
    g = ozetler.get("GENEL")
    if not g or g["degisim"] is None:
        return ("Bu, endeksin başlangıç (baz) haftası: bütün değerler 100. Fiyat değişimleri ikinci "
                "haftadan itibaren burada görünecek.")
    d = g["degisim"]
    if abs(d) < 0.005:
        ilk = "Öğrenci sepetinin fiyatı geçen haftaya göre değişmedi."
    else:
        ilk = f"Öğrenci sepeti geçen haftaya göre %{tr_sayi(abs(d))} {'pahalandı' if d > 0 else 'ucuzladı'}."
    alanlar = [(ALANLAR[k]["ad"], o) for k, o in ozetler.items() if k != "GENEL" and o and o["degisim"] is not None]
    if not alanlar:
        return ilk
    en = max(alanlar, key=lambda t: t[1]["degisim"])
    if en[1]["degisim"] > 0.005:
        ikinci = f" En çok artan: <b>{en[0].lower()}</b> (%{tr_sayi(en[1]['degisim'])}, {en[1]['donem']})."
    else:
        ikinci = " Hiçbir alanda artış yok."
    dusen = [a.lower() for a, o in alanlar if o["degisim"] < -0.005]
    if dusen:
        ikinci += f" Düşen: {', '.join(dusen)}."
    return ilk + ikinci
