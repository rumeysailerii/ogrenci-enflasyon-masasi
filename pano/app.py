"""
Öğrenci Enflasyon Masası — yönetim ekranı (Streamlit).

Çalıştırmak için proje klasöründe:
    .venv/bin/streamlit run pano/app.py
Tarayıcıda http://localhost:8501 açılır.

Bu ekran yalnızca enflasyon/yonetim.py'deki fonksiyonları çağırır; asıl
kontroller oradadır. Ekrandan yanlış bir şey girilirse kayıt yapılmaz ve
nedeni kırmızı kutuda gösterilir.
"Sonuçlar" bölümü endeks, grafik ve raporları; "Yönetim" bölümü veri girişini içerir.
"""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import pandas as pd
import streamlit as st

PROJE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJE))

from enflasyon import yonetim as y  # noqa: E402
from enflasyon.katalog import aktif_mi, ayarlari_oku, kontrol_et, urunleri_oku  # noqa: E402

st.set_page_config(page_title="Öğrenci Enflasyon Masası", page_icon="📊", layout="wide")


def _etiket(u: dict) -> str:
    return f"{u['marka_isletme']} – {u['urun']}  ({u['birim_miktar']} {u['birim_turu']}, {u['platform']})"


def _hata_goster(e: Exception) -> None:
    st.error(str(e))


# ---------------------------------------------------------------------------
# Kenar çubuğu: katalog sağlığı
# ---------------------------------------------------------------------------
def kenar_cubugu():
    from enflasyon import veritabani as vtm
    with st.sidebar:
        adres = vtm.veritabani_adresi(PROJE, ayarlari_oku(PROJE))
        st.caption("Veritabanı: " + ("☁️ Supabase (PostgreSQL)" if adres.startswith("postgresql")
                                     else "💻 yerel SQLite (veri/enflasyon.db)"))
        st.caption("Katalog durumu")
        bulgular = kontrol_et(PROJE, sessiz=True)
        hata = [b for b in bulgular if b.seviye == "HATA"]
        if hata:
            st.error(f"{len(hata)} hata var")
            for b in hata[:10]:
                st.caption(str(b))
        else:
            st.success("Katalog sağlıklı")
        uyari = [b for b in bulgular if b.seviye == "UYARI"]
        if uyari:
            with st.expander(f"{len(uyari)} uyarı"):
                for b in uyari:
                    st.caption(str(b))


# ---------------------------------------------------------------------------
# 1) Manuel fiyat girişi
# ---------------------------------------------------------------------------
def sayfa_manuel():
    st.header("Manuel fiyat girişi")
    st.write("Otomatik çekilemeyen fiyatlar (KYK, İstanbulkart, kantin, A101/BİM rafı, tarifeler…) buradan girilir. "
             "Girilen fiyat, otomatik çekilenlerle **aynı tabloya, aynı biçimde** kaydedilir.")
    tek, toplu, son = st.tabs(["Tek giriş", "CSV ile toplu giriş", "Son girişler"])

    with tek:
        urunler = y.manuel_girilecek_urunler(PROJE)
        if not urunler:
            st.info("Manuel girilecek aktif ürün yok. 'Ürünler' sayfasından ürün ekleyin ya da aktif yapın.")
        else:
            secenek = {_etiket(u): u for u in sorted(urunler, key=_etiket)}
            with st.form("manuel_form", clear_on_submit=False):
                secilen = st.selectbox("Ürün", list(secenek))
                u = secenek[secilen]
                c1, c2, c3 = st.columns(3)
                tarih = c1.date_input("Gözlem tarihi", value=date.today(), max_value=date.today(), format="DD.MM.YYYY")
                raf = c2.text_input("Ödenen fiyat (TL)", placeholder="ör. 15,50")
                normal = c3.text_input("Liste (üstü çizili) fiyat — indirim yoksa boş", placeholder="boş = indirim yok")
                c4, c5 = st.columns(2)
                miktar = c4.text_input(f"Miktar ({u['birim_turu']}) — katalogdakiyle aynıysa boş",
                                       placeholder=str(u["birim_miktar"]))
                kisi = c5.text_input("Giren kişi (ad / rumuz)")
                dosya = st.file_uploader("Kanıt: fiyatın fotoğrafı veya PDF", type=["jpg", "jpeg", "png", "webp", "heic", "pdf"])
                baglanti = st.text_input("…ya da kaynağın bağlantısı (ör. tarife sayfası)")
                notlar = st.text_area("Not (isteğe bağlı)", height=70)
                uzerine = st.checkbox("Bu ürün için bu tarihte giriş varsa üzerine yaz (düzeltme)")
                gonder = st.form_submit_button("Kaydet", type="primary")
            if gonder:
                try:
                    belge = baglanti.strip()
                    if dosya is not None:
                        belge = y.belge_kaydet(PROJE, dosya.name, dosya.getvalue(), u["urun_id"], tarih)
                    r = y.manuel_gozlem_ekle(PROJE, u["urun_id"], tarih, raf, normal, miktar, kisi, belge,
                                             notlar, uzerine_yaz=uzerine)
                    if r["durum"] == "gecerli":
                        st.success(f"Kaydedildi (gözlem no {r['gozlem_id']}).")
                    else:
                        st.warning(f"Kaydedildi ama durum: **{r['durum']}**. " + " ".join(r["mesajlar"]))
                except y.GirisHatasi as e:
                    _hata_goster(e)

    with toplu:
        st.write("Ekipler şablonu doldurup buradan yükleyebilir. Türkçe Excel'in **;** ayırıcısı ve **virgüllü** "
                 "fiyatlar (15,50) kabul edilir. Tarih biçimi: **YYYY-AA-GG** (ör. 2026-11-24).")
        sablon = (PROJE / "manuel_giris/sablon.csv").read_bytes()
        st.download_button("Boş şablonu indir", sablon, file_name="manuel_giris_sablon.csv", mime="text/csv")
        yukle = st.file_uploader("Doldurulmuş CSV", type=["csv"], key="csv")
        if yukle is not None and st.button("Dosyayı işle", type="primary"):
            sonuc = y.manuel_csv_yukle(PROJE, yukle.getvalue())
            df = pd.DataFrame(sonuc)
            basarili = (df["sonuc"] != "HATA").sum() if len(df) else 0
            (st.success if basarili == len(df) else st.warning)(f"{basarili}/{len(df)} satır kaydedildi.")
            st.dataframe(df, hide_index=True, width="stretch")

    with son:
        kayitlar = y.son_manuel_girisler(PROJE)
        if not kayitlar:
            st.info("Henüz manuel giriş yok.")
        else:
            st.dataframe(pd.DataFrame(kayitlar), hide_index=True, width="stretch")
            with st.form("gecersiz_form"):
                st.write("Yanlış bir girişi **silmeden** geçersiz yapın (kayıt saklanır, endekse girmez).")
                gid = st.selectbox("Gözlem no", [k["gozlem_id"] for k in kayitlar if not k["gecersiz"]])
                neden = st.text_input("Neden")
                if st.form_submit_button("Geçersiz yap"):
                    try:
                        y.gozlemi_gecersiz_yap(PROJE, gid, neden)
                        st.success(f"{gid} geçersiz yapıldı.")
                    except y.GirisHatasi as e:
                        _hata_goster(e)


# ---------------------------------------------------------------------------
# 2) Onay bekleyen eşleşmeler
# ---------------------------------------------------------------------------
def sayfa_onay():
    st.header("Onay bekleyen eşleşmeler")
    st.write("Otomatik çekimde menüde bulunan ad katalogdakinden farklı ya da belirsizse ürün **kontrol edilmeli** "
             "olur ve endekse girmez. Doğruysa onaylayın: menüdeki ad ve ürün kodu kataloğa yazılır, sonraki "
             "haftalarda ürün kodla birebir eşleşir.")
    try:
        bekleyen = y.onay_bekleyenler(PROJE)
    except Exception as e:  # veritabanı henüz yoksa
        st.info(f"Henüz çekim verisi yok ({e}).")
        return
    if not bekleyen:
        st.success("Onay bekleyen eşleşme yok.")
        return
    df = pd.DataFrame(bekleyen)
    df.insert(0, "onayla", False)
    duzen = st.data_editor(
        df[["onayla", "urun_id", "aranan", "bulunan_ad", "bolum", "odenen", "liste", "onceki", "skor", "neden"]],
        hide_index=True, width="stretch", disabled=[c for c in df.columns if c != "onayla"],
        column_config={"onayla": st.column_config.CheckboxColumn("Onayla"),
                       "aranan": "Katalogdaki ad", "bulunan_ad": "Menüde bulunan", "odenen": "Ödenen",
                       "liste": "Liste", "onceki": "Önceki/baz"})
    secili = [bekleyen[i] for i in duzen.index[duzen["onayla"]]]
    if st.button(f"Seçilen {len(secili)} eşleşmeyi onayla", type="primary", disabled=not secili):
        try:
            for d in y.eslesmeleri_onayla(PROJE, secili):
                st.write("✓ " + d)
            st.success("Onaylandı ve ilgili sayfalar yeniden işlendi.")
        except y.GirisHatasi as e:
            _hata_goster(e)


# ---------------------------------------------------------------------------
# 3) Mağaza / ürün ağırlıkları
# ---------------------------------------------------------------------------
def sayfa_magaza():
    from enflasyon.agirliklar import kapsama_orani
    from enflasyon.katalog import MAGAZA_ADLARI, MAGAZALAR
    st.header("Mağaza ağırlıkları")
    pazar, diger = st.tabs(["Market payları (tablo)", "Diğer gruplar (ürün bazında)"])

    with pazar:
        st.write("Her satır bir ürün grubu; öğrencilerin o ürüne harcadığı paranın **yüzde kaçı hangi markete** "
                 "gidiyor. Her satırın toplamı **%100** olmalı. Ürün ağırlıkları bu tablodan otomatik hesaplanır: "
                 "*marketin payı ÷ o marketteki ürün sayısı*. **(varsayılan)** satırı, tabloda olmayan yeni market "
                 "gruplarında kullanılır.")
        satirlar = y.magaza_tablosu(PROJE)
        df = pd.DataFrame([{"grup": s["grup"], **{MAGAZA_ADLARI[m]: round(s[m] * 100, 2) for m in MAGAZALAR},
                            "kaynak": s["kaynak"]} for s in satirlar])
        yuzde = {MAGAZA_ADLARI[m]: st.column_config.NumberColumn(MAGAZA_ADLARI[m] + " %", min_value=0.0,
                                                                  max_value=100.0, step=1.0, format="%.1f")
                 for m in MAGAZALAR}
        duzen = st.data_editor(df, hide_index=True, width="stretch", num_rows="dynamic",
                               column_config={"grup": st.column_config.TextColumn("Grup", required=True), **yuzde})
        toplamlar = duzen[[MAGAZA_ADLARI[m] for m in MAGAZALAR]].fillna(0).sum(axis=1)
        hatali = duzen.loc[(toplamlar - 100).abs() > 0.1, "grup"].tolist()
        if hatali:
            st.warning("Toplamı %100 olmayan satırlar: " + ", ".join(map(str, hatali)))
        else:
            st.success("Bütün satırların toplamı %100 ✓")
        if st.button("Market paylarını kaydet", type="primary"):
            try:
                y.magaza_tablosunu_kaydet(PROJE, [
                    {"grup": r["grup"], **{m: r[MAGAZA_ADLARI[m]] for m in MAGAZALAR}, "kaynak": r.get("kaynak")}
                    for r in duzen.to_dict("records")])
                st.success("Kaydedildi.")
            except y.GirisHatasi as e:
                _hata_goster(e)

        st.subheader("Kapsama: ağırlığın ne kadarı gerçekten izleniyor?")
        st.caption("Katalogda aktif ürünü olan marketlerin payları toplamı. Eksik kalan pay, endekste izlenen "
                   "marketlere oransal dağıtılır (yöntem notunda yazılı). Düşük kapsama = manuel giriş gerekli.")
        kap = kapsama_orani(PROJE)
        oto = kapsama_orani(PROJE, sadece_otomatik=True)
        cubuk = st.column_config.ProgressColumn(min_value=0, max_value=100, format="%.0f%%")
        st.dataframe(pd.DataFrame([{"grup": g, "katalogda (otomatik + manuel) %": float(v) * 100,
                                    "otomatik çekilen %": float(oto.get(g, 0)) * 100} for g, v in kap.items()]),
                     hide_index=True, width="stretch",
                     column_config={"katalogda (otomatik + manuel) %": cubuk, "otomatik çekilen %": cubuk})

    with diger:
        st.write("Market dışı gruplarda (restoranlar, kahve zincirleri, ulaşım…) gruptaki her ürünün payı. "
                 "**Aktif ürünlerin toplamı 1 olmalı**; hepsini eşit yazarsanız (ör. hepsi 1) eşit ağırlık sayılır.")
        market = y.market_gruplari(PROJE)
        gruplar = [g["grup"] for g in y.gruplar(PROJE) if g["grup"] not in market]
        grup = st.selectbox("Grup", gruplar)
        satirlar = y.grup_agirliklari(PROJE, grup)
        if not satirlar:
            st.info("Bu grupta ürün yok.")
            return
        df = pd.DataFrame([{"urun_id": u["urun_id"], "işletme": u["marka_isletme"], "ürün": u["urun"],
                            "aktif": aktif_mi(u), "ağırlık": float(u["agirlik"])} for u in satirlar])
        duzen = st.data_editor(df, hide_index=True, width="stretch",
                               disabled=["urun_id", "işletme", "ürün", "aktif"],
                               column_config={"ağırlık": st.column_config.NumberColumn(min_value=0.0, step=0.05, format="%.3f")})
        aktifler = duzen.loc[duzen["aktif"], "ağırlık"]
        if aktifler.nunique() <= 1:
            st.info("Aktif ürünlerin hepsi eşit: eşit ağırlık uygulanır.")
        elif abs(aktifler.sum() - 1) <= 0.001:
            st.success(f"Aktif toplam: {aktifler.sum():.3f} ✓")
        else:
            st.warning(f"Aktif toplam: {aktifler.sum():.3f} — 1 olmalı")
        if st.button("Ağırlıkları kaydet", type="primary", key="diger_kaydet"):
            try:
                y.grup_agirliklarini_kaydet(PROJE, grup, dict(zip(duzen["urun_id"], duzen["ağırlık"])))
                st.success("Kaydedildi.")
            except y.GirisHatasi as e:
                _hata_goster(e)


# ---------------------------------------------------------------------------
# 4) Kategori ağırlıkları
# ---------------------------------------------------------------------------
def sayfa_kategori():
    st.header("Kategori ağırlıkları")
    st.write("Anketten gelen harcama payları. Her tabloda **toplam 1** olmalı.")
    anket, alt = y.kategori_agirliklari(PROJE)
    st.subheader("Anket kategorileri")
    a_df = st.data_editor(pd.DataFrame({"kategori": list(anket), "ağırlık": list(anket.values())}),
                          hide_index=True, disabled=["kategori"], key="anket",
                          column_config={"ağırlık": st.column_config.NumberColumn(min_value=0.0, step=0.01, format="%.3f")})
    st.caption(f"Toplam: {a_df['ağırlık'].sum():.3f}")
    yeni_alt = {}
    st.subheader("Alt kategoriler (her anket kategorisinin içinde)")
    kolonlar = st.columns(min(3, len(alt)) or 1)
    for i, (kat, altlar) in enumerate(alt.items()):
        with kolonlar[i % len(kolonlar)]:
            st.markdown(f"**{kat}**")
            d = st.data_editor(pd.DataFrame({"alt kategori": list(altlar), "ağırlık": list(altlar.values())}),
                               hide_index=True, disabled=["alt kategori"], key=f"alt_{kat}",
                               column_config={"ağırlık": st.column_config.NumberColumn(min_value=0.0, step=0.05, format="%.3f")})
            st.caption(f"Toplam: {d['ağırlık'].sum():.3f}")
            yeni_alt[kat] = dict(zip(d["alt kategori"], d["ağırlık"]))
    if st.button("Kategori ağırlıklarını kaydet", type="primary"):
        try:
            y.kategori_agirliklarini_kaydet(PROJE, dict(zip(a_df["kategori"], a_df["ağırlık"])), yeni_alt)
            st.success("Kaydedildi (config/ayarlar.yaml güncellendi, açıklama satırları korundu).")
        except y.GirisHatasi as e:
            _hata_goster(e)


# ---------------------------------------------------------------------------
# 5) Ürünler: liste, ekle, aktif/pasif
# ---------------------------------------------------------------------------
def sayfa_urunler():
    st.header("Ürünler")
    ayar = ayarlari_oku(PROJE)
    katalog = urunleri_oku(PROJE, ayar)
    c1, c2 = st.columns(2)
    sadece_aktif = c1.toggle("Yalnızca aktif ürünler", value=True)
    arama = c2.text_input("Ara (ürün, marka, grup)")
    df = pd.DataFrame([{k: u.get(k, "") for k in ("urun_id", "aktif", "anket_kategorisi", "grup", "marka_isletme",
                                                   "urun", "birim_miktar", "birim_turu", "platform", "agirlik",
                                                   "baz_fiyat_tl", "not")} for u in katalog])
    if sadece_aktif:
        df = df[df["aktif"] == "evet"]
    if arama:
        maske = df.apply(lambda r: arama.lower() in " ".join(map(str, r.values)).lower(), axis=1)
        df = df[maske]
    st.dataframe(df, hide_index=True, width="stretch", height=320)

    ekle, durum = st.tabs(["Yeni ürün ekle", "Aktif / pasif yap"])
    with ekle:
        st.write("Çoğunlukla elle girilecek ürünler için (simit, çay, KYK yemek ücreti…). "
                 "Ürün kimliği marka ve ürün adından otomatik üretilir ve **bir daha değişmez**.")
        gruplar = y.gruplar(PROJE)
        with st.form("urun_ekle"):
            c1, c2 = st.columns(2)
            marka = c1.text_input("Marka / işletme (satış noktası)", placeholder="ör. Kampüs Simitçisi (Beyazıt)")
            urun = c2.text_input("Ürün (marka, boy, gramaj dahil)", placeholder="ör. Susamlı Simit")
            c3, c4, c5 = st.columns(3)
            grup = c3.selectbox("Grup", [g["grup"] for g in gruplar])
            birim = c4.selectbox("Birim türü", ["adet", "porsiyon", "g", "ml", "kwh", "m3", "m2"])
            miktar = c5.text_input("Birim miktar", value="1")
            c6, c7 = st.columns(2)
            siklik = c6.selectbox("Sıklık", ["haftalik", "aylik"])
            dosya = c7.selectbox("Katalog dosyası", ayar["katalog_dosyalari"],
                                 index=ayar["katalog_dosyalari"].index("config/katalog/yeme_icme_manuel.csv")
                                 if "config/katalog/yeme_icme_manuel.csv" in ayar["katalog_dosyalari"] else 0)
            baz = st.text_input("Baz fiyat (TL, isteğe bağlı)")
            not_ = st.text_input("Not (nereden, hangi şube…)")
            if st.form_submit_button("Ürünü ekle", type="primary"):
                g = next(x for x in gruplar if x["grup"] == grup)
                try:
                    uid = y.urun_ekle(PROJE, dosya, {
                        "marka_isletme": marka, "urun": urun, "anket_kategorisi": g["anket_kategorisi"],
                        "grup": grup, "birim_turu": birim, "birim_miktar": miktar, "cekim_sikligi": siklik,
                        "baz_fiyat_tl": f"{y.sayi(baz, 'Baz fiyat'):.2f}" if baz.strip() else "",
                        "baz_tarih": date.today().isoformat() if baz.strip() else "", "not": not_})
                    st.success(f"Eklendi: {uid}")
                except y.GirisHatasi as e:
                    _hata_goster(e)
    with durum:
        with st.form("aktiflik"):
            secenek = {f"{'✅' if aktif_mi(u) else '⏸️'} {u['urun_id']}": u for u in katalog}
            sec = st.selectbox("Ürün", list(secenek))
            hedef = st.radio("Yeni durum", ["aktif", "pasif"], horizontal=True)
            neden = st.text_input("Neden (zorunlu)", placeholder="ör. menüden kalktı / şube değişti")
            if st.form_submit_button("Uygula", type="primary"):
                try:
                    y.aktiflik_degistir(PROJE, secenek[sec]["urun_id"], hedef == "aktif", neden)
                    st.success("Güncellendi. Ürün silinmez; geçmiş verisi korunur.")
                except y.GirisHatasi as e:
                    _hata_goster(e)


# ===========================================================================
# SONUÇ SAYFALARI (Adım 5): genel bakış, gruplar, en çok artanlar, eksik veri, dışa aktar
# ===========================================================================
import altair as alt  # noqa: E402

from enflasyon import veritabani as vt  # noqa: E402
from enflasyon.birimler import BIRIM_DONUSUM  # noqa: E402
from enflasyon.endeks import calistir as endeks_calistir, grup_ortalama_fiyatlari, hafta_ayi, hafta_kodu  # noqa: E402

# Kategori renkleri SABİT sırada (filtre değişse de bir kategorinin rengi değişmez).
# Doğrulanmış kategorik palet (renk körlüğüne uygun sıra); 1. renk genel endeks.
SERI_ADLARI = {"GENEL": "Genel", "yemek": "Yemek", "barinma": "Barınma", "ulasim": "Ulaşım",
               "sosyal_yasam": "Sosyal yaşam", "saglik": "Sağlık"}
SERI_RENKLERI = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#6250d6"]
DURUM_ADLARI = {"baz": "baz", "hesaplandi": "kendi verisiyle", "yerine_konan": "kardeşlerinden yürütüldü",
                "yeni": "yeni katıldı"}


@st.cache_data(ttl=60, show_spinner="Endeks hesaplanıyor…")
def _canli(test_dahil: bool) -> dict:
    s = endeks_calistir(PROJE, test_dahil=test_dahil, kaydet=False)
    return {"haftalik": pd.DataFrame(s["satirlar"]), "aylik": pd.DataFrame(s["aylik"]),
            "grup_fiyat": pd.DataFrame(grup_ortalama_fiyatlari(PROJE, s["kok"], s["seriler"], s["urunler"], s["haftalar"])),
            "seriler": s["seriler"], "urunler": s["urunler"], "haftalar": s["haftalar"], "surum": s["surum"],
            "uyarilar": s["uyarilar"]}


@st.cache_data(ttl=60, show_spinner=False)
def _kayitli_son() -> tuple[int | None, pd.DataFrame]:
    from sqlalchemy import func, select
    e = vt.endeks_degerleri
    with vt.proje_motoru(PROJE, ayarlari_oku(PROJE)).connect() as bag:
        hid = bag.execute(select(func.max(e.c.hesaplama_id))
                          .where(e.c.yontem_surumu.like("%test_dahil=0%"))).scalar()
        if hid is None:
            return None, pd.DataFrame()
        df = pd.DataFrame(bag.execute(select(e).where(e.c.hesaplama_id == hid)).mappings().all())
    return hid, df


def _cizgi(df: pd.DataFrame, seri_sutunu: str | None, y_baslik: str, renkler: dict | None = None,
           yukseklik: int = 320) -> alt.Chart:
    """Tek eksenli çizgi grafiği; üzerine gelince haftayı ve değerleri gösterir."""
    x = alt.X("donem:O", title="Hafta", axis=alt.Axis(labelAngle=0))
    y = alt.Y("deger:Q", title=y_baslik, scale=alt.Scale(zero=False))
    renk = (alt.Color(f"{seri_sutunu}:N", title=None, legend=alt.Legend(orient="top"),
                      scale=alt.Scale(domain=list(renkler), range=list(renkler.values())) if renkler else alt.Undefined)
            if seri_sutunu else alt.value(SERI_RENKLERI[0]))
    taban = alt.Chart(df).encode(x=x, y=y, color=renk)
    yakin = alt.selection_point(nearest=True, on="pointerover", fields=["donem"], empty=False)
    ipucu = [alt.Tooltip("donem:O", title="Hafta"), alt.Tooltip("deger:Q", title=y_baslik, format=",.2f")]
    if seri_sutunu:
        ipucu.insert(1, alt.Tooltip(f"{seri_sutunu}:N", title="Seri"))
    cizgi = taban.mark_line(strokeWidth=2)
    nokta = taban.mark_point(filled=True, size=70).encode(tooltip=ipucu)
    dikey = (alt.Chart(df).mark_rule(color="#8a8a85", strokeWidth=1).encode(x=x)
             .transform_filter(yakin).add_params(yakin))
    return (cizgi + nokta + dikey).properties(height=yukseklik)


def sayfa_genel():
    st.header("Genel bakış")
    hid, kayitli = _kayitli_son()
    secenekler = (["Son kayıtlı hesaplama (yayımlanan)"] if hid else []) + ["Canlı hesap (kaydedilmemiş)"]
    c1, c2 = st.columns([3, 2])
    kaynak = c1.radio("Kaynak", secenekler, horizontal=True, label_visibility="collapsed")
    test_dahil = c2.toggle("Deneme (test) çekimlerini dahil et", value=False, disabled=kaynak != secenekler[-1],
                           help="Yalnız denemek için. Yayımlanan endekse test çekimleri girmez.")
    if kaynak.startswith("Son kayıtlı"):
        df = kayitli
        st.caption(f"Hesaplama no {hid} · {df['yontem_surumu'].iloc[0]} · {df['hesaplama_zamani'].iloc[0][:16]}")
    else:
        veri = _canli(test_dahil)
        df = veri["haftalik"]
        st.caption(f"Kaydedilmemiş canlı hesap · {veri['surum']}")
        for u in veri["uyarilar"]:
            st.warning(u)
    if df.empty:
        st.info("Henüz hesaplanacak veri yok. İlk haftalık çekimden sonra burada endeks görünecek.")
        return

    haftalar = sorted(df["donem"].unique())
    son, onceki = haftalar[-1], (haftalar[-2] if len(haftalar) > 1 else None)
    genel = df[df["seviye"] == "genel"].set_index("donem")["endeks"].astype(float)
    hafta_deg = (genel[son] / genel[onceki] - 1) * 100 if onceki else None
    aylik = genel.groupby(genel.index.map(hafta_ayi)).mean()
    ay_deg = (aylik.iloc[-1] / aylik.iloc[-2] - 1) * 100 if len(aylik) > 1 else None
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Genel endeks", f"{genel[son]:.2f}".replace(".", ","), help=f"{son} · baz = 100")
    m2.metric("Haftalık değişim", "—" if hafta_deg is None else f"%{hafta_deg:+.2f}".replace(".", ","),
              delta=None)
    m3.metric("Aylık değişim", "—" if ay_deg is None else f"%{ay_deg:+.2f}".replace(".", ","),
              help="Ayın haftalık endeks ortalaması, bir önceki aya göre")
    gruplar = df[(df["seviye"] == "grup") & (df["donem"] == son)]
    kendi = int((gruplar["durum"].isin(["hesaplandi", "baz"])).sum()) if "durum" in gruplar else len(gruplar)
    m4.metric("Kendi verisiyle hesaplanan grup", f"{kendi} / {len(gruplar)}",
              help="Geri kalanlar o hafta veri olmadığı için kardeş gruplarının değişimiyle yürütüldü")

    st.subheader("Genel ve anket kategorileri")
    cizim = df[df["seviye"].isin(["genel", "anket_kategorisi"])].copy()
    cizim["seri"] = cizim["kod"].map(SERI_ADLARI).fillna(cizim["kod"])
    cizim["deger"] = cizim["endeks"].astype(float)
    renkler = {SERI_ADLARI[k]: r for k, r in zip(SERI_ADLARI, SERI_RENKLERI) if SERI_ADLARI[k] in set(cizim["seri"])}
    st.altair_chart(_cizgi(cizim, "seri", "Endeks (baz = 100)", renkler), width="stretch")
    if len(haftalar) == 1:
        st.caption("Şu an yalnızca baz haftası var; çizgiler ikinci haftadan itibaren oluşacak.")
    with st.expander("Tablo görünümü"):
        tablo = cizim.pivot_table(index="donem", columns="seri", values="deger").round(2)
        st.dataframe(tablo, width="stretch")

    st.subheader(f"{son} — kategori ayrıntısı")
    detay = df[(df["donem"] == son) & df["seviye"].isin(["anket_kategorisi", "alt_kategori", "grup"])].copy()
    detay["durum"] = detay.get("durum", pd.Series(dtype=str)).map(DURUM_ADLARI).fillna(detay.get("durum"))
    st.dataframe(detay[[c for c in ["seviye", "kod", "endeks", "haftalik_degisim_yuzde", "durum",
                                    "kullanilan_urun", "gozlem_sayisi", "tasinan_urun"] if c in detay]],
                 hide_index=True, width="stretch")


def sayfa_gruplar():
    st.header("Grup ve ürün fiyatları")
    test_dahil = st.toggle("Deneme (test) çekimlerini dahil et", value=False)
    veri = _canli(test_dahil)
    df = veri["haftalik"]
    if df.empty:
        st.info("Henüz veri yok.")
        return
    gruplar = sorted(df.loc[df["seviye"] == "grup", "kod"].unique())
    grup = st.selectbox("Grup", gruplar)
    g = df[(df["seviye"] == "grup") & (df["kod"] == grup)].copy()
    g["deger"] = g["endeks"].astype(float)
    sol, sag = st.columns(2)
    with sol:
        st.markdown(f"**{grup} — endeks (baz = 100)**")
        st.altair_chart(_cizgi(g, None, "Endeks", yukseklik=260), width="stretch")
    gf = veri["grup_fiyat"]
    gf = gf[gf["grup"] == grup].rename(columns={"ortalama_birim_fiyat": "deger"}) if not gf.empty else gf
    with sag:
        if not gf.empty:
            birim = gf["birim"].iloc[0]
            st.markdown(f"**Mağaza ağırlıklı ortalama birim fiyat ({birim})**")
            st.altair_chart(_cizgi(gf, None, birim, yukseklik=260), width="stretch")
            st.caption("Bilgi amaçlıdır; endeks ortalama fiyattan değil, her ürünün kendi fiyat değişiminden hesaplanır.")

    st.markdown("**Ürünler**")
    haftalar, seriler, urunler = veri["haftalar"], veri["seriler"], veri["urunler"]
    son, baz = haftalar[-1], haftalar[0]
    satirlar = []
    for uid, u in urunler.items():
        if u["grup"] != grup:
            continue
        carpan, etiket = BIRIM_DONUSUM[u["birim_turu"]]
        s = seriler.get(uid, {})
        son_h = max(s) if s else None
        p_son = s[son_h][0] * float(carpan) if son_h else None
        p_baz = s[baz][0] * float(carpan) if baz in s else None
        satirlar.append({"işletme/mağaza": u["marka_isletme"], "ürün": u["urun"], "birim": etiket,
                         "son fiyat": round(p_son, 2) if p_son else None, "son gözlem haftası": son_h,
                         "baz fiyat": round(p_baz, 2) if p_baz else None,
                         "bazdan değişim %": round((p_son / p_baz - 1) * 100, 1) if p_son and p_baz else None,
                         "veri": "manuel" if u["platform"] == "manuel" else u["platform"]})
    st.dataframe(pd.DataFrame(satirlar), hide_index=True, width="stretch")


def sayfa_artanlar():
    st.header("En çok artan ve düşen ürünler")
    c1, c2 = st.columns([3, 2])
    donem = c1.radio("Karşılaştırma", ["Son hafta", "Son 4 hafta", "Bazdan beri"], horizontal=True)
    test_dahil = c2.toggle("Deneme (test) çekimlerini dahil et", value=False)
    veri = _canli(test_dahil)
    haftalar, seriler, urunler = veri["haftalar"], veri["seriler"], veri["urunler"]
    if len(haftalar) < 2:
        st.info("Karşılaştırma için en az iki haftalık veri gerekiyor. İkinci haftalık çekimden sonra dolacak.")
        return
    son = haftalar[-1]
    bas = {"Son hafta": haftalar[-2], "Son 4 hafta": haftalar[max(0, len(haftalar) - 5)], "Bazdan beri": haftalar[0]}[donem]
    satirlar = []
    for uid, s in seriler.items():
        if son in s and bas in s:
            u = urunler[uid]
            satirlar.append({"ürün": f"{u['marka_isletme']} – {u['urun']}", "grup": u["grup"],
                             "değişim %": round((s[son][0] / s[bas][0] - 1) * 100, 1)})
    if not satirlar:
        st.info(f"{bas} ile {son} arasında iki haftada da fiyatı olan ürün yok.")
        return
    df = pd.DataFrame(satirlar).sort_values("değişim %", ascending=False)
    ust = df[df["değişim %"] > 0].head(15)
    st.caption(f"{bas} → {son} · iki haftada da fiyatı olan {len(df)} ürün")
    if not ust.empty:
        st.markdown("**En çok artan 15 ürün**")
        cubuk = alt.Chart(ust).encode(
            y=alt.Y("ürün:N", sort="-x", title=None, axis=alt.Axis(labelLimit=320)),
            x=alt.X("değişim %:Q", title="Değişim (%)"),
            tooltip=["ürün", "grup", alt.Tooltip("değişim %:Q", format=".1f")])
        st.altair_chart((cubuk.mark_bar(color=SERI_RENKLERI[0], cornerRadiusEnd=4, size=14)
                         + cubuk.mark_text(align="left", dx=4).encode(text=alt.Text("değişim %:Q", format="+.1f")))
                        .properties(height=max(120, 26 * len(ust))), width="stretch")
    a, b = st.columns(2)
    a.markdown("**Artanlar**")
    a.dataframe(df[df["değişim %"] > 0], hide_index=True, width="stretch")
    b.markdown("**Düşenler**")
    b.dataframe(df[df["değişim %"] < 0].sort_values("değişim %"), hide_index=True, width="stretch")


def sayfa_eksik():
    from enflasyon.raporlar import eksik_veri_raporu, ozet
    st.header("Eksik veri")
    c1, c2, c3 = st.columns([2, 2, 2])
    hafta = c1.text_input("Hafta", value=hafta_kodu(date.today()), help="ör. 2026-W49")
    test_dahil = c2.toggle("Deneme çekimleri dahil", value=False)
    sadece_manuel = c3.toggle("Yalnız manuel girilecekler", value=False,
                              help="Gönüllüler için bu haftanın elle girilecek fiyat listesi")
    try:
        rapor = eksik_veri_raporu(PROJE, hafta.strip(), test_dahil)
    except ValueError:
        st.error("Hafta biçimi YYYY-Www olmalı (ör. 2026-W49).")
        return
    if sadece_manuel:
        rapor = [r for r in rapor if r["veri_girisi"] == "manuel"]
    if not rapor:
        st.success("Bu hafta eksik veri yok.")
        return
    st.write(f"**{len(rapor)}** ürünün bu dönem geçerli fiyatı yok.")
    st.dataframe(pd.DataFrame([{"neden": k, "ürün sayısı": v} for k, v in ozet(rapor).items()]),
                 hide_index=True, width="stretch")
    df = pd.DataFrame(rapor)
    st.dataframe(df[["grup", "isletme_magaza", "urun", "veri_girisi", "neden", "son_gecerli_fiyat_tarihi",
                     "kac_haftadir_eksik", "ayrinti"]], hide_index=True, width="stretch")
    st.download_button("CSV olarak indir", df.to_csv(index=False).encode("utf-8-sig"),
                       file_name=f"eksik_veri_{hafta}.csv", mime="text/csv")

    st.subheader("Son çekimler")
    from sqlalchemy import func, select
    k, c = vt.calismalar, vt.sayfa_cekimleri
    with vt.proje_motoru(PROJE, ayarlari_oku(PROJE)).connect() as bag:
        cek = pd.DataFrame(bag.execute(
            select(k.c.calisma_id, k.c.baslangic, k.c.bitis, k.c.tur, c.c.durum, func.count().label("sayfa"))
            .join(c, c.c.calisma_id == k.c.calisma_id).group_by(k.c.calisma_id, c.c.durum)
            .order_by(k.c.calisma_id.desc()).limit(60)).mappings().all())
    if not cek.empty:
        tablo = cek.pivot_table(index=["calisma_id", "baslangic", "tur"], columns="durum", values="sayfa",
                                fill_value=0).reset_index().sort_values("calisma_id", ascending=False)
        st.dataframe(tablo, hide_index=True, width="stretch")


def sayfa_disa_aktar():
    from enflasyon.disa_aktar import excel_olustur
    st.header("Hesapla ve dışa aktar")
    st.write("Haftalık otomatik iş bunları kendisi yapar. Elle bir düzeltme (manuel giriş, onay) yaptıktan "
             "sonra endeksi yeniden hesaplamak için burayı kullanın.")
    if st.button("Endeksi hesapla ve kaydet", type="primary"):
        s = endeks_calistir(PROJE)
        st.cache_data.clear()
        genel = [r for r in s["satirlar"] if r["seviye"] == "genel"]
        st.success(f"Kaydedildi: hesaplama no {s['hesaplama_id']} · genel endeks "
                   f"{genel[-1]['endeks']:.2f} ({genel[-1]['donem']})" if genel else "Kaydedildi (veri yok).")
    if st.button("Excel dosyası oluştur"):
        yol = excel_olustur(PROJE)
        st.download_button("Excel'i indir", yol.read_bytes(), file_name=yol.name,
                           mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        st.caption(f"Ayrıca kaydedildi: {yol.relative_to(PROJE)}")
    from sqlalchemy import func, select
    e = vt.endeks_degerleri
    with vt.proje_motoru(PROJE, ayarlari_oku(PROJE)).connect() as bag:
        gecmis = pd.DataFrame(bag.execute(
            select(e.c.hesaplama_id, func.min(e.c.hesaplama_zamani).label("zaman"), e.c.yontem_surumu,
                   func.max(e.c.donem).label("son_hafta"))
            .group_by(e.c.hesaplama_id, e.c.yontem_surumu).order_by(e.c.hesaplama_id.desc())).mappings().all())
    st.subheader("Önceki hesaplamalar")
    st.dataframe(gecmis, hide_index=True, width="stretch")


# ---------------------------------------------------------------------------
kenar_cubugu()
st.navigation({
    "Sonuçlar": [
        st.Page(sayfa_genel, title="Genel bakış", icon="📈", url_path="genel", default=True),
        st.Page(sayfa_gruplar, title="Gruplar ve ürünler", icon="📊", url_path="gruplar"),
        st.Page(sayfa_artanlar, title="En çok artanlar", icon="🔥", url_path="artanlar"),
        st.Page(sayfa_eksik, title="Eksik veri", icon="🧩", url_path="eksik"),
        st.Page(sayfa_disa_aktar, title="Hesapla ve dışa aktar", icon="📤", url_path="disa-aktar"),
    ],
    "Yönetim": [
        st.Page(sayfa_manuel, title="Manuel fiyat girişi", icon="✍️", url_path="manuel"),
        st.Page(sayfa_onay, title="Onay bekleyenler", icon="🔍", url_path="onay"),
        st.Page(sayfa_magaza, title="Mağaza ağırlıkları", icon="🏪", url_path="magaza"),
        st.Page(sayfa_kategori, title="Kategori ağırlıkları", icon="⚖️", url_path="kategori"),
        st.Page(sayfa_urunler, title="Ürünler", icon="📦", url_path="urunler"),
    ],
}).run()
