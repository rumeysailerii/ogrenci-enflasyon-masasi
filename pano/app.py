"""
Öğrenci Enflasyon Masası — TEK EKRAN (Streamlit).

    .venv/bin/streamlit run pano/app.py
Tarayıcıda http://localhost:8501 açılır.

* Okur sayfaları (pano/okur.py) herkese açıktır ve SALT OKUNURDUR: yalnızca yayımlanan
  (kaydedilmiş) son hesaplamayı gösterir, veritabanına salt okunur bağlanır.
* "Yönetici" bölümü ŞİFRE ister. Giriş yapılınca menüye yönetici sayfaları (pano/yonetici.py)
  eklenir; bu sayfalar turuncu şeritle okur sayfalarından ayrılır. Giriş yapılmadan bu
  sayfalar menüde de adres çubuğunda da yoktur.
* Şifre: `.venv/bin/python -m enflasyon yonetici-sifresi` (.env'e yalnızca özeti yazılır).
* İnternete açılan kopyada ENFLASYON_YONETICI_KAPALI=1 yapılırsa yönetici bölümü hiç görünmez.
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import streamlit as st

PROJE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJE))

from enflasyon.veritabani import env_dosyasi_oku  # noqa: E402
from enflasyon import yetki  # noqa: E402
from pano import okur  # noqa: E402

if __name__ == "__main__":
    st.set_page_config(page_title="Öğrenci Enflasyon Masası", page_icon="📊", layout="wide")

YONETICI_KAPALI_DEGISKENI = "ENFLASYON_YONETICI_KAPALI"


def yonetici_kapali() -> bool:
    deger = os.environ.get(YONETICI_KAPALI_DEGISKENI) or env_dosyasi_oku(PROJE).get(YONETICI_KAPALI_DEGISKENI, "")
    return deger.strip().lower() in ("1", "evet", "true", "yes")


AKTARILAN_SIRLAR = (YONETICI_KAPALI_DEGISKENI, "ENFLASYON_OKUR_DB_ADRES", "ENFLASYON_DB_ADRES",
                    "ENFLASYON_YONETICI_SIFRE_OZETI", "ENFLASYON_BULUT")
GIRIS_DENEME_SINIRI = 5          # bu kadar yanlış denemeden sonra…
GIRIS_KILIT_SURESI = 15 * 60     # …giriş bu kadar saniye kapanır (tüm ziyaretçiler için)


@st.cache_resource
def _yanlis_denemeler() -> list[float]:
    """Sunucu genelinde son yanlış şifre denemelerinin zamanları (sayfa yenilense de silinmez)."""
    return []


def giris_kilitli_mi(simdi: float | None = None) -> bool:
    simdi = time.time() if simdi is None else simdi
    denemeler = _yanlis_denemeler()
    denemeler[:] = [t for t in denemeler if simdi - t < GIRIS_KILIT_SURESI]
    return len(denemeler) >= GIRIS_DENEME_SINIRI


def sirlari_ortama_aktar(sirlar=None) -> None:
    """Streamlit Cloud 'Secrets' kutusundaki ayarları ortam değişkenine kopyalar.

    Streamlit en üst düzeydeki sırları zaten ortama koyar; bu fonksiyon ayrıca bir
    [başlık] altına yazılmış olanları da bulur. Ortamda zaten varsa dokunmaz."""
    try:
        if sirlar is None:
            sirlar = st.secrets.to_dict()
    except Exception:               # secrets dosyası yoksa (yerelde) sessizce geç
        return
    bulunan: dict[str, str] = {}

    def gez(d):
        for k, v in d.items():
            if isinstance(v, dict):
                gez(v)
            elif k in AKTARILAN_SIRLAR and k not in bulunan:
                bulunan[k] = str(v).strip()

    gez(sirlar)
    for k, v in bulunan.items():
        if v and not os.environ.get(k):
            os.environ[k] = v


def giris_yapildi() -> bool:
    return bool(st.session_state.get("yonetici"))


# ---------------------------------------------------------------------------
# Yönetici girişi
# ---------------------------------------------------------------------------
def sayfa_giris():
    st.header("🔒 Yönetici girişi")
    st.write("Veri girişi, onay, ağırlıklar ve endeksi yayımlama bu bölümdedir. Sonuçları görmek için "
             "giriş gerekmez.")
    ozet = yetki.kayitli_ozet(PROJE)
    if not ozet:
        st.warning("Yönetici şifresi henüz belirlenmemiş. Proje klasöründe bir terminalde şunu çalıştırın "
                   "(şifre ekranda görünmez, .env dosyasına yalnızca özeti yazılır), sonra sayfayı yenileyin:")
        st.code(".venv/bin/python -m enflasyon yonetici-sifresi", language="bash")
        return
    if giris_kilitli_mi():
        st.error(f"Çok sayıda yanlış şifre denendi; giriş {GIRIS_KILIT_SURESI // 60} dakikalığına kapatıldı. "
                 "Sonra yeniden deneyin.")
        return
    with st.form("giris"):
        sifre = st.text_input("Şifre", type="password")
        if st.form_submit_button("Giriş yap", type="primary"):
            if yetki.dogrula(sifre, ozet):
                st.session_state["yonetici"] = True
                st.rerun()
            _yanlis_denemeler().append(time.time())
            time.sleep(1.5)   # art arda tahmin denemesini yavaşlatır
            st.error("Şifre yanlış.")


# ---------------------------------------------------------------------------
# Yönetici sayfalarını görünür biçimde ayıran şerit
# ---------------------------------------------------------------------------
def _yonetici_sayfasi(fonksiyon: str):
    """Sayfayı turuncu 'yönetici paneli' şeridiyle sarar ve kenar çubuğuna katalog durumunu ekler."""
    def sarili():
        from pano import yonetici
        st.markdown(
            "<div style='background:#eb6834;color:#fff;padding:.45rem .9rem;border-radius:.5rem;"
            "font-weight:600;margin-bottom:.8rem'>🛠️ Yönetici paneli — buradaki değişiklikler veriyi etkiler. "
            "Okurlar yalnızca <i>yayımlanan</i> hesaplamayı görür.</div>", unsafe_allow_html=True)
        yonetici.kenar_cubugu()
        getattr(yonetici, fonksiyon)()
    sarili.__name__ = f"y_{fonksiyon}"
    return sarili


def menu() -> None:
    sirlari_ortama_aktar()
    sayfalar: dict[str, list] = {"Sonuçlar": [
        st.Page(okur.sayfa_genel, title="Genel bakış", icon="📈", url_path="genel", default=True),
        st.Page(okur.sayfa_kira, title="Kira", icon="🏠", url_path="kira"),
        st.Page(okur.sayfa_disarida, title="Dışarıda yeme-içme", icon="🍽️", url_path="disarida"),
        st.Page(okur.sayfa_market, title="Market alışverişi", icon="🛒", url_path="market"),
        st.Page(okur.sayfa_kategoriler, title="Kategoriler ve gruplar", icon="📊", url_path="kategoriler"),
        st.Page(okur.sayfa_aylik, title="Aylık değişim", icon="🗓️", url_path="aylik"),
        st.Page(okur.sayfa_yontem, title="Yöntem", icon="📐", url_path="yontem"),
        st.Page(okur.sayfa_indir, title="Veriyi indir", icon="⬇️", url_path="indir"),
    ]}
    if yonetici_kapali():
        pass
    elif not giris_yapildi():
        sayfalar["Yönetici"] = [st.Page(sayfa_giris, title="Yönetici girişi", icon="🔒", url_path="yonetici")]
    else:
        Y = _yonetici_sayfasi
        sayfalar["Yönetici · Sonuçlar"] = [
            st.Page(Y("sayfa_genel"), title="Canlı endeks", icon="🧮", url_path="y-canli"),
            st.Page(Y("sayfa_gruplar"), title="Gruplar ve ürün fiyatları", icon="🏷️", url_path="y-gruplar"),
            st.Page(Y("sayfa_artanlar"), title="En çok artanlar", icon="🔥", url_path="y-artanlar"),
            st.Page(Y("sayfa_eksik"), title="Eksik veri", icon="🧩", url_path="y-eksik"),
            st.Page(Y("sayfa_disa_aktar"), title="Hesapla ve yayımla", icon="📤", url_path="y-hesapla"),
        ]
        sayfalar["Yönetici · Veri"] = [
            st.Page(Y("sayfa_manuel"), title="Manuel fiyat girişi", icon="✍️", url_path="y-manuel"),
            st.Page(Y("sayfa_onay"), title="Onay bekleyenler", icon="🔍", url_path="y-onay"),
            st.Page(Y("sayfa_magaza"), title="Mağaza ağırlıkları", icon="🏪", url_path="y-magaza"),
            st.Page(Y("sayfa_kategori"), title="Kategori ağırlıkları", icon="⚖️", url_path="y-kategori"),
            st.Page(Y("sayfa_urunler"), title="Ürünler", icon="📦", url_path="y-urunler"),
        ]
    secili = st.navigation(sayfalar)
    with st.sidebar:
        st.toggle("🌙 Karanlık mod", key="koyu", persist_state="session")
    if st.session_state.get("koyu"):
        from pano.ortak import koyu_css
        st.markdown(koyu_css(), unsafe_allow_html=True)
    if giris_yapildi() and not yonetici_kapali():
        with st.sidebar:
            st.success("Yönetici olarak giriş yapıldı", icon="🛠️")
            if st.button("Çıkış yap", icon=":material/logout:"):
                st.session_state.pop("yonetici", None)
                st.rerun()
    secili.run()


if __name__ == "__main__":      # streamlit run pano/app.py (testler modülü içe aktarabilsin diye)
    menu()
