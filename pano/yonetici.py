"""
YÖNETİCİ sayfaları (veri girişi, onay, ağırlıklar, ürünler, canlı sonuçlar, hesapla/yayımla).
Yalnızca pano/app.py'den, şifreyle giriş yapıldıktan sonra çağrılır; tek başına çalışmaz.

Bu sayfalar yalnızca enflasyon/yonetim.py'deki fonksiyonları çağırır; asıl kontroller
oradadır. Ekrandan yanlış bir şey girilirse kayıt yapılmaz ve nedeni kırmızı kutuda gösterilir.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd
import streamlit as st

from enflasyon import yonetim as y
from enflasyon.katalog import (TUM_ILLER, aktif_mi, ayarlari_oku, il_adi, ilde_mi, iller, kontrol_et,
                               urun_ili, urunleri_oku)

PROJE = Path(__file__).resolve().parent.parent


def _il_adi(il: str) -> str:
    return il_adi(ayarlari_oku(PROJE), il)


def _etiket(u: dict) -> str:
    return (f"[{_il_adi(urun_ili(u))}] {u['marka_isletme']} – {u['urun']}  "
            f"({u['birim_miktar']} {u['birim_turu']}, {u['platform']})")


def _il_secici(key: str, tum_dahil: bool = True, etiket: str = "İl") -> str:
    """Yönetici sayfalarının il seçicisi. 'tum': sonuç sayfalarında illerin birlikte serisi,
    ürün listelerinde bütün iller."""
    secenekler = ([TUM_ILLER] if tum_dahil else []) + list(iller(ayarlari_oku(PROJE)))
    secili = st.segmented_control(etiket, secenekler, format_func=_il_adi, default=secenekler[0], key=key)
    return secili or secenekler[0]


def _hata_goster(e: Exception) -> None:
    st.error(str(e))


def _yalniz_goruntule() -> None:
    """İnternetteki kopyada dosyaya yazan sayfaların başına konur."""
    if y.bulut_modu(PROJE):
        st.info("🔒 **İnternetteki kopyada bu sayfa yalnızca görüntülenir.** Buradaki değişiklikler katalog ve "
                "ağırlık dosyalarına yazılır; o dosyalar internette kalıcı değildir. Değişikliği bilgisayardaki "
                "panodan yapıp GitHub'a gönderin.")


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
        il = _il_secici("manuel_il")
        urunler = [u for u in y.manuel_girilecek_urunler(PROJE) if il == TUM_ILLER or ilde_mi(u, il)]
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
        st.write("**Excel şablonunu indirin**: seçili ilin elle girilecek ürünleri hazır gelir. Fiyatını gördüğünüz "
                 "satırlara *ödenen fiyatı* yazın (fiyatı boş satırlar atlanır) ve dosyayı yükleyin.")
        st.download_button("Excel şablonunu indir", y.manuel_excel_sablonu(PROJE, il),
                           file_name=f"fiyat_girisi_{il}.xlsx",
                           mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        yukle = st.file_uploader("Doldurulmuş Excel", type=["xlsx"], key="toplu_excel")
        c1, c2, c3 = st.columns(3)
        t_tarih = c1.date_input("Tarih (tabloda boşsa)", value=date.today(), max_value=date.today(), format="DD.MM.YYYY")
        t_kisi = c2.text_input("Giren kişi (tabloda boşsa)")
        t_kanit = c3.text_input("Kanıt bağlantısı (tabloda boşsa)")
        if yukle is not None and st.button("Dosyayı işle", type="primary"):
            try:
                sonuc = y.manuel_tablo_yukle(PROJE, yukle.getvalue(), yukle.name, t_tarih, t_kisi, t_kanit)
                df = pd.DataFrame(sonuc)
                basarili = (df["sonuc"] != "HATA").sum()
                (st.success if basarili == len(df) else st.warning)(f"{basarili}/{len(df)} satır kaydedildi.")
                st.dataframe(df, hide_index=True, width="stretch")
            except y.GirisHatasi as e:
                _hata_goster(e)

    with son:
        kayitlar = y.son_manuel_girisler(PROJE)
        if not kayitlar:
            st.info("Henüz manuel giriş yok.")
        else:
            st.dataframe(pd.DataFrame(kayitlar), hide_index=True, width="stretch")
            db_belgeler = [k for k in kayitlar if (k["belge"] or "").startswith(y.DB_BELGE_ONEKI)]
            if db_belgeler:
                with st.expander("İnternetten yüklenen kanıtları indir"):
                    sec = st.selectbox("Gözlem", db_belgeler, key="belge_sec",
                                       format_func=lambda k: f"{k['gozlem_id']} · {k['urun_id']} · {k['gozlem_tarihi']}")
                    b = y.belge_getir(PROJE, sec["belge"])
                    if b:
                        st.download_button("Kanıtı indir", b[1], file_name=b[0])
                    else:
                        st.warning("Kanıt bulunamadı.")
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
    _yalniz_goruntule()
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
    _yalniz_goruntule()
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
        k_il = _il_secici("kapsama_il", tum_dahil=False)
        kap = kapsama_orani(PROJE, il=k_il)
        oto = kapsama_orani(PROJE, sadece_otomatik=True, il=k_il)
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
        df = pd.DataFrame([{"urun_id": u["urun_id"], "il": _il_adi(urun_ili(u)), "işletme": u["marka_isletme"],
                            "ürün": u["urun"], "aktif": aktif_mi(u), "ağırlık": float(u["agirlik"]),
                            "_il": urun_ili(u)} for u in satirlar])
        duzen = st.data_editor(df, hide_index=True, width="stretch",
                               disabled=["urun_id", "il", "işletme", "ürün", "aktif"],
                               column_order=["urun_id", "il", "işletme", "ürün", "aktif", "ağırlık"],
                               column_config={"ağırlık": st.column_config.NumberColumn(min_value=0.0, step=0.05, format="%.3f")})
        st.caption("Toplam her il için ayrı kontrol edilir (bir ilin grubu = o ilin ürünleri + 'Tüm iller' ürünleri).")
        for il in iller(ayarlari_oku(PROJE)):
            aktifler = duzen.loc[duzen["aktif"] & duzen["_il"].isin([il, TUM_ILLER]), "ağırlık"]
            if aktifler.empty:
                continue
            if aktifler.nunique() <= 1:
                st.info(f"{_il_adi(il)}: aktif ürünlerin hepsi eşit, eşit ağırlık uygulanır.")
            elif abs(aktifler.sum() - 1) <= 0.001:
                st.success(f"{_il_adi(il)}: aktif toplam {aktifler.sum():.3f} ✓")
            else:
                st.warning(f"{_il_adi(il)}: aktif toplam {aktifler.sum():.3f} — 1 olmalı")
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
    _yalniz_goruntule()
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
    _yalniz_goruntule()
    ayar = ayarlari_oku(PROJE)
    katalog = urunleri_oku(PROJE, ayar)
    il_filtre = _il_secici("urunler_il")
    c1, c2 = st.columns(2)
    sadece_aktif = c1.toggle("Yalnızca aktif ürünler", value=True)
    arama = c2.text_input("Ara (ürün, marka, grup)")
    df = pd.DataFrame([{"urun_id": u["urun_id"], "aktif": u.get("aktif", ""), "il": _il_adi(urun_ili(u)),
                        **{k: u.get(k, "") for k in ("anket_kategorisi", "grup", "marka_isletme", "urun",
                                                      "birim_miktar", "birim_turu", "platform", "agirlik",
                                                      "baz_fiyat_tl", "not")}}
                       for u in katalog if il_filtre == TUM_ILLER or ilde_mi(u, il_filtre)])
    if sadece_aktif and not df.empty:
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
            il_kodlari = [*iller(ayarlari_oku(PROJE)), TUM_ILLER]
            yeni_il = st.selectbox("İl", il_kodlari, format_func=_il_adi,
                                   help="Ürünün fiyatının gözlendiği il. Her ilde aynı fiyatla satılan ürün "
                                        "(ör. Spotify) için 'Tüm iller'.")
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
                        "marka_isletme": marka, "urun": urun, "il": yeni_il, "anket_kategorisi": g["anket_kategorisi"],
                        "grup": grup, "birim_turu": birim, "birim_miktar": miktar, "cekim_sikligi": siklik,
                        "baz_fiyat_tl": f"{y.sayi(baz, 'Baz fiyat'):.2f}" if baz.strip() else "",
                        "baz_tarih": date.today().isoformat() if baz.strip() else "", "not": not_})
                    st.success(f"Eklendi: {uid}")
                except y.GirisHatasi as e:
                    _hata_goster(e)
    with durum:
        with st.form("aktiflik"):
            secenek = {f"{'✅' if aktif_mi(u) else '⏸️'} [{_il_adi(urun_ili(u))}] {u['urun_id']}": u for u in katalog}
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

from pano.ortak import DURUM_ADLARI, SERI_ADLARI, SERI_RENKLERI  # noqa: E402
from pano.ortak import cizgi as _cizgi  # noqa: E402


@st.cache_data(ttl=60, show_spinner="Endeks hesaplanıyor…")
def _canli(test_dahil: bool) -> dict:
    s = endeks_calistir(PROJE, test_dahil=test_dahil, kaydet=False)
    return {"haftalik": pd.DataFrame(s["satirlar"]), "aylik": pd.DataFrame(s["aylik"]),
            "grup_fiyat": pd.DataFrame(grup_ortalama_fiyatlari(PROJE, s["koklar"], s["seriler"], s["urunler"],
                                                               s["haftalar"])),
            "seriler": s["seriler"], "urunler": s["urunler"], "haftalar": s["haftalar"], "surum": s["surum"],
            "uyarilar": s["uyarilar"]}


@st.cache_data(ttl=60, show_spinner=False)
def _kayitli_son() -> tuple[int | None, pd.DataFrame]:
    from pano.ortak import yayimlanan_hesaplama
    return yayimlanan_hesaplama(vt.proje_motoru(PROJE, ayarlari_oku(PROJE)))


def sayfa_genel():
    st.header("Canlı endeks")
    st.caption("Kaydedilmemiş fiyatlarla anlık hesap; okurlar bunu görmez. Yayımlanan hesaplamayla da karşılaştırabilirsiniz.")
    hid, kayitli = _kayitli_son()
    secenekler = ["Canlı hesap (kaydedilmemiş)"] + (["Son kayıtlı hesaplama (yayımlanan)"] if hid else [])
    c1, c2 = st.columns([3, 2])
    kaynak = c1.radio("Kaynak", secenekler, horizontal=True, label_visibility="collapsed")
    test_dahil = c2.toggle("Deneme (test) çekimlerini dahil et", value=False, disabled=kaynak != secenekler[0],
                           help="Yalnız denemek için. Yayımlanan endekse test çekimleri girmez.")
    il = _il_secici("canli_il")
    if kaynak.startswith("Son kayıtlı"):
        df = kayitli
        st.caption(f"Hesaplama no {hid} · {df['yontem_surumu'].iloc[0]} · {df['hesaplama_zamani'].iloc[0][:16]}")
    else:
        veri = _canli(test_dahil)
        df = veri["haftalik"]
        st.caption(f"Kaydedilmemiş canlı hesap · {veri['surum']}")
        for u in veri["uyarilar"]:
            if il == TUM_ILLER or u.startswith(_il_adi(il) + ":"):
                st.warning(u)
    tum_df = df
    df = df[df["il"] == il] if not df.empty and "il" in df else df.iloc[0:0]
    if df.empty:
        st.info("Henüz hesaplanacak veri yok. İlk haftalık çekimden sonra burada endeks görünecek."
                if tum_df.empty else f"{_il_adi(il)} için henüz veri yok.")
        return
    if il == TUM_ILLER:
        st.caption("Tüm iller: illerin endekslerinin il ağırlıklarıyla (ayarlar.yaml → iller) zincirleme ortalaması.")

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

    il_genel = tum_df[(tum_df["seviye"] == "genel")].copy()
    if il_genel["il"].nunique() > 2:          # en az iki il + tüm iller
        st.subheader("İllere göre genel endeks")
        il_genel["seri"], il_genel["deger"] = il_genel["il"].map(_il_adi), il_genel["endeks"].astype(float)
        from pano.ortak import il_rengi
        st.altair_chart(_cizgi(il_genel, "seri", "Endeks (baz = 100)",
                               {_il_adi(k): il_rengi(k) for k in dict.fromkeys(il_genel["il"])}), width="stretch")

    st.subheader(f"{son} — kategori ayrıntısı")
    detay = df[(df["donem"] == son) & df["seviye"].isin(["anket_kategorisi", "alt_kategori", "grup"])].copy()
    detay["durum"] = detay.get("durum", pd.Series(dtype=str)).map(DURUM_ADLARI).fillna(detay.get("durum"))
    st.dataframe(detay[[c for c in ["seviye", "kod", "endeks", "haftalik_degisim_yuzde", "durum",
                                    "kullanilan_urun", "gozlem_sayisi", "tasinan_urun"] if c in detay]],
                 hide_index=True, width="stretch")


def sayfa_gruplar():
    st.header("Grup ve ürün fiyatları")
    il = _il_secici("gruplar_il")
    test_dahil = st.toggle("Deneme (test) çekimlerini dahil et", value=False)
    veri = _canli(test_dahil)
    df = veri["haftalik"]
    df = df[df["il"] == il] if not df.empty else df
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
    gf = gf[(gf["grup"] == grup) & ((gf["il"] == il) | (il == TUM_ILLER))].rename(
        columns={"ortalama_birim_fiyat": "deger"}) if not gf.empty else gf
    with sag:
        if not gf.empty:
            birim = gf["birim"].iloc[0]
            st.markdown(f"**Mağaza ağırlıklı ortalama birim fiyat ({birim})**")
            if il == TUM_ILLER:     # tüm illerde: her ilin ortalama fiyatı ayrı çizgi (fiyat düzeyi karşılaştırması)
                gf = gf.assign(seri=gf["il"].map(_il_adi))
                st.altair_chart(_cizgi(gf, "seri", birim, yukseklik=260), width="stretch")
            else:
                st.altair_chart(_cizgi(gf, None, birim, yukseklik=260), width="stretch")
            st.caption("Bilgi amaçlıdır; endeks ortalama fiyattan değil, her ürünün kendi fiyat değişiminden hesaplanır.")

    st.markdown("**Ürünler**")
    haftalar, seriler, urunler = veri["haftalar"], veri["seriler"], veri["urunler"]
    son, baz = haftalar[-1], haftalar[0]
    satirlar = []
    for uid, u in urunler.items():
        if u["grup"] != grup or not (il == TUM_ILLER or ilde_mi(u, il)):
            continue
        carpan, etiket = BIRIM_DONUSUM[u["birim_turu"]]
        s = seriler.get(uid, {})
        son_h = max(s) if s else None
        p_son = s[son_h][0] * float(carpan) if son_h else None
        p_baz = s[baz][0] * float(carpan) if baz in s else None
        satirlar.append({"il": _il_adi(urun_ili(u)), "işletme/mağaza": u["marka_isletme"], "ürün": u["urun"],
                         "birim": etiket,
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
    il = _il_secici("artanlar_il")
    veri = _canli(test_dahil)
    haftalar, seriler, urunler = veri["haftalar"], veri["seriler"], veri["urunler"]
    if len(haftalar) < 2:
        st.info("Karşılaştırma için en az iki haftalık veri gerekiyor. İkinci haftalık çekimden sonra dolacak.")
        return
    son = haftalar[-1]
    bas = {"Son hafta": haftalar[-2], "Son 4 hafta": haftalar[max(0, len(haftalar) - 5)], "Bazdan beri": haftalar[0]}[donem]
    satirlar = []
    for uid, s in seriler.items():
        if son in s and bas in s and (il == TUM_ILLER or ilde_mi(urunler[uid], il)):
            u = urunler[uid]
            satirlar.append({"ürün": f"{u['marka_isletme']} – {u['urun']}", "il": _il_adi(urun_ili(u)),
                             "grup": u["grup"],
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
            tooltip=["ürün", "il", "grup", alt.Tooltip("değişim %:Q", format=".1f")])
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
    il = _il_secici("eksik_il")
    try:
        rapor = eksik_veri_raporu(PROJE, hafta.strip(), test_dahil, il=None if il == TUM_ILLER else il)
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
    df["il"] = df["il"].map(_il_adi)
    st.dataframe(df[["il", "grup", "isletme_magaza", "urun", "veri_girisi", "neden", "son_gecerli_fiyat_tarihi",
                     "kac_haftadir_eksik", "ayrinti"]], hide_index=True, width="stretch")
    st.download_button("CSV olarak indir", df.to_csv(index=False).encode("utf-8-sig"),
                       file_name=f"eksik_veri_{hafta}{'' if il == TUM_ILLER else '_' + il}.csv", mime="text/csv")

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
    st.header("Hesapla ve yayımla")
    st.write("Haftalık otomatik iş bunları kendisi yapar. Elle bir düzeltme (manuel giriş, onay) yaptıktan "
             "sonra endeksi yeniden hesaplamak için burayı kullanın.")
    st.info("**Hesapla ve kaydet = yayımla.** Kaydedilen son hesaplama okur sayfalarında görünür.")
    if y.bulut_modu(PROJE):
        st.warning("İnternetteki kopya **GitHub'daki** katalog ve ağırlık dosyalarıyla hesaplar. Bilgisayarda ürün "
                   "ya da ağırlık değiştirdiyseniz, yayımlamadan önce o değişikliği GitHub'a gönderin.")
    if st.button("Endeksi hesapla ve kaydet (yayımla)", type="primary"):
        s = endeks_calistir(PROJE)
        st.cache_data.clear()
        son_genel = {r["il"]: r for r in s["satirlar"] if r["seviye"] == "genel"}
        if son_genel:
            ozet = " · ".join(f"{_il_adi(il)} {r['endeks']:.2f}".replace(".", ",") for il, r in son_genel.items())
            st.success(f"Kaydedildi: hesaplama no {s['hesaplama_id']} · genel endeks "
                       f"({next(iter(son_genel.values()))['donem']}): {ozet}")
        else:
            st.success("Kaydedildi (veri yok).")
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
