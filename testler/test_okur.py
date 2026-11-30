"""
Okur (salt okunur) ve yönetici ekranı ayrımının testleri.
Geçici bir SQLite veritabanı kullanılır; Supabase'e ve sitelere istek atılmaz.
"""
from pathlib import Path

import pytest
from sqlalchemy import insert, text
from sqlalchemy.exc import OperationalError

from enflasyon import veritabani as vt
from enflasyon import yetki

PROJE = Path(__file__).resolve().parent.parent


# --- Şifre özeti --------------------------------------------------------------
def test_sifre_ozeti_ve_dogrulama():
    oz = yetki.ozet_uret("dogru-sifre-123")
    assert oz.startswith("scrypt$") and "dogru-sifre-123" not in oz
    assert yetki.dogrula("dogru-sifre-123", oz)
    assert not yetki.dogrula("yanlis-sifre-123", oz)
    assert not yetki.dogrula("dogru-sifre-123", None)
    assert not yetki.dogrula("dogru-sifre-123", "bozuk")
    with pytest.raises(ValueError):
        yetki.ozet_uret("kisa")


def test_ozet_env_dosyasina_yazilir_diger_satirlar_korunur(tmp_path):
    (tmp_path / ".env").write_text("# açıklama\nENFLASYON_DB_ADRES=sqlite:///x.db\n", encoding="utf-8")
    yetki.ozeti_kaydet(tmp_path, "scrypt$aa$bb")
    yetki.ozeti_kaydet(tmp_path, "scrypt$cc$dd")          # ikinci kez: satır değişir, çoğalmaz
    icerik = (tmp_path / ".env").read_text(encoding="utf-8")
    assert "ENFLASYON_DB_ADRES=sqlite:///x.db" in icerik
    assert icerik.count(yetki.ORTAM_DEGISKENI + "=") == 1 and "scrypt$cc$dd" in icerik


# --- Salt okunur bağlantı ve yayımlanan hesaplama -----------------------------
def _veritabani(tmp_path) -> str:
    adres = f"sqlite:///{tmp_path / 'okur.db'}"
    m = vt.baglan(adres)
    with m.begin() as b:
        for hid, surum, deger in [(1, "v1|raf_fiyati|test_dahil=0", 100.0),
                                  (2, "v1|raf_fiyati|test_dahil=1", 999.0),       # test dahil: yayımlanmaz
                                  (3, "v1|normal_fiyat|test_dahil=0", 888.0)]:    # liste fiyatı yan serisi
            for donem, carpan in [("2026-W48", 1.0), ("2026-W49", 1.02)]:
                for seviye, kod in [("genel", "GENEL"), ("anket_kategorisi", "yemek"),
                                    ("alt_kategori", "market_gida"), ("grup", "Süt")]:
                    b.execute(insert(vt.endeks_degerleri).values(
                        hesaplama_id=hid, il="istanbul", seviye=seviye, kod=kod, donem=donem, endeks=deger * carpan,
                        gozlem_sayisi=3, tasinan_sayisi=0, hesaplama_zamani="2026-12-01T10:00:00+03:00",
                        yontem_surumu=surum, durum="baz" if donem == "2026-W48" else "hesaplandi"))
    return adres


def test_salt_okunur_baglanti_yazamaz(tmp_path, monkeypatch):
    adres = _veritabani(tmp_path)
    monkeypatch.setenv(vt.OKUR_ORTAM_DEGISKENI, adres)
    motor = vt.salt_okunur_motor(tmp_path, {"veritabani": {"adres": "sqlite:///yok.db"}})
    with motor.connect() as b:
        assert b.execute(text("select count(*) from endeks_degerleri")).scalar() == 24
    with pytest.raises(OperationalError):
        with motor.begin() as b:
            b.execute(text("delete from endeks_degerleri"))


def test_okur_yalniz_yayimlanani_gorur(tmp_path, monkeypatch):
    from pano.ortak import aylik_tablo, yayimlanan_hesaplama
    adres = _veritabani(tmp_path)
    monkeypatch.setenv(vt.OKUR_ORTAM_DEGISKENI, adres)
    hid, df = yayimlanan_hesaplama(vt.salt_okunur_motor(tmp_path, {"veritabani": {"adres": "x"}}))
    assert hid == 1 and df["endeks"].max() == pytest.approx(102.0)
    ay = aylik_tablo(df)
    genel = ay[ay["seviye"] == "genel"].set_index("ay")["endeks"]
    assert genel["2026-11"] == pytest.approx(100) and genel["2026-12"] == pytest.approx(102)


# --- Tek ekran: okur sayfaları herkese açık, yönetici bölümü şifreli ---------
# (Streamlit'in test aracıyla; tarayıcı gerekmez)
def test_okur_sayfasi_varsayilan_ve_salt_okunur(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest
    monkeypatch.setenv(vt.OKUR_ORTAM_DEGISKENI, _veritabani(tmp_path))
    at = AppTest.from_file(str(PROJE / "pano/app.py"), default_timeout=60).run()
    assert not at.exception, at.exception
    assert at.title[0].value == "Öğrenci Enflasyon Masası"
    md = _metin(at)
    assert "Genel endeks" in md and "102,00" in md and "▲ %2,00" in md        # kart ve bülten
    assert "pahalandı" in md                                                    # veriden yazılan yorum
    assert not at.text_input and not at.number_input          # veri giriş alanı yok
    assert not any(b.label == "Çıkış yap" for b in at.sidebar.button)


def _giris_betigi(proje: str):
    import sys
    sys.path.insert(0, proje)
    from pano import app
    app.sayfa_giris()


def test_yonetici_girisi_sifre_ister(monkeypatch):
    from streamlit.testing.v1 import AppTest
    monkeypatch.setattr(yetki, "kayitli_ozet", lambda proje: yetki.ozet_uret("test-sifresi-123"))
    at = AppTest.from_function(_giris_betigi, args=(str(PROJE),), default_timeout=60).run()
    assert not at.exception, at.exception
    assert len(at.text_input) == 1 and at.text_input[0].label == "Şifre"
    at.text_input[0].input("yanlis-sifre-000")
    at.button[0].click().run()
    assert any("Şifre yanlış" in e.value for e in at.error)
    assert not at.session_state["yonetici"] if "yonetici" in at.session_state else True
    at.text_input[0].input("test-sifresi-123")
    at.button[0].click().run()
    assert at.session_state["yonetici"] is True


def test_sifre_belirlenmemisse_talimat_gosterir(monkeypatch):
    from streamlit.testing.v1 import AppTest
    monkeypatch.setattr(yetki, "kayitli_ozet", lambda proje: None)
    at = AppTest.from_function(_giris_betigi, args=(str(PROJE),), default_timeout=60).run()
    assert not at.text_input and "yonetici-sifresi" in at.code[0].value


def test_giris_yapinca_menuye_yonetici_eklenir(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest
    monkeypatch.setenv(vt.OKUR_ORTAM_DEGISKENI, _veritabani(tmp_path))
    at = AppTest.from_file(str(PROJE / "pano/app.py"), default_timeout=60)
    at.session_state["yonetici"] = True
    at.run()
    assert not at.exception, at.exception
    assert any(b.label == "Çıkış yap" for b in at.sidebar.button)


def test_yonetici_kapaliysa_bolum_yok(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest
    monkeypatch.setenv(vt.OKUR_ORTAM_DEGISKENI, _veritabani(tmp_path))
    monkeypatch.setenv("ENFLASYON_YONETICI_KAPALI", "1")
    at = AppTest.from_file(str(PROJE / "pano/app.py"), default_timeout=60)
    at.session_state["yonetici"] = True                     # oturum açık olsa bile
    at.run()
    assert not at.exception, at.exception
    assert not any(b.label == "Çıkış yap" for b in at.sidebar.button)


def _yonetici_sayfa_betigi(proje: str, sayfa: str):
    import sys
    sys.path.insert(0, proje)
    from pano import app
    app._yonetici_sayfasi(sayfa)()


@pytest.mark.parametrize("sayfa", ["sayfa_genel", "sayfa_gruplar", "sayfa_artanlar", "sayfa_eksik",
                                   "sayfa_disa_aktar", "sayfa_manuel", "sayfa_onay", "sayfa_magaza",
                                   "sayfa_kategori", "sayfa_urunler"])
def test_yonetici_sayfalari_acilir(tmp_path, monkeypatch, sayfa):
    from streamlit.testing.v1 import AppTest
    monkeypatch.setenv(vt.ORTAM_DEGISKENI, _veritabani(tmp_path))
    at = AppTest.from_function(_yonetici_sayfa_betigi, args=(str(PROJE), sayfa), default_timeout=120).run()
    assert not at.exception, at.exception
    assert "Yönetici paneli" in at.markdown[0].value


# --- Alan sekmeleri: kira, dışarıda yeme-içme, market ayrı ayrı -----------------
def _metin(at) -> str:
    return " ".join(m.value for m in at.markdown)


def _alan_betigi(proje: str, sayfa: str):
    import sys
    sys.path.insert(0, proje)
    from pano import okur
    okur.veri.clear()          # her test kendi geçici veritabanını okusun (önbellek testler arasında paylaşılır)
    getattr(okur, sayfa)()


def _kira_ekle(adres: str) -> None:
    m = vt.baglan(adres)
    with m.begin() as b:
        for donem, deger in [("2026-W48", 100.0), ("2026-W49", 101.0), ("2026-W50", 101.0)]:
            for seviye, kod in [("alt_kategori", "kira"), ("grup", "Kira – Marmara Göztepe")]:
                b.execute(insert(vt.endeks_degerleri).values(
                    hesaplama_id=1, il="istanbul", seviye=seviye, kod=kod, donem=donem, endeks=deger, gozlem_sayisi=5,
                    tasinan_sayisi=0, hesaplama_zamani="2026-12-01T10:00:00+03:00",
                    yontem_surumu="v1|raf_fiyati|test_dahil=0", durum="baz" if donem == "2026-W48" else "hesaplandi"))


def test_market_sekmesi_kendi_endeksini_gosterir(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest
    monkeypatch.setenv(vt.OKUR_ORTAM_DEGISKENI, _veritabani(tmp_path))
    at = AppTest.from_function(_alan_betigi, args=(str(PROJE), "sayfa_market"), default_timeout=60).run()
    assert not at.exception, at.exception
    md = _metin(at)
    assert "Market alışverişi endeksi" in md and "102,00" in md and "▲ %2,00 bu hafta" in md
    assert not at.text_input and not at.number_input


def test_kira_sekmesi_aylik_gosterir(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest
    adres = _veritabani(tmp_path)
    _kira_ekle(adres)
    monkeypatch.setenv(vt.OKUR_ORTAM_DEGISKENI, adres)
    at = AppTest.from_function(_alan_betigi, args=(str(PROJE), "sayfa_kira"), default_timeout=60).run()
    assert not at.exception, at.exception
    md = _metin(at)
    assert "Kira endeksi" in md and "101,00" in md        # Aralık ortalaması (W49, W50)
    assert "▲ %1,00 bu ay" in md and "Aralık 2026" in md  # Kasım (100) -> Aralık (101)
    assert "Yıllık değişim" in md


def test_veri_yoksa_alan_sekmesi_bilgi_verir(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest
    monkeypatch.setenv(vt.OKUR_ORTAM_DEGISKENI, _veritabani(tmp_path))
    at = AppTest.from_function(_alan_betigi, args=(str(PROJE), "sayfa_disarida"), default_timeout=60).run()
    assert not at.exception, at.exception
    assert any("henüz yayımlanmış" in i.value for i in at.info)


# --- Karanlık mod -------------------------------------------------------------
def test_karanlik_mod(tmp_path, monkeypatch):
    """Kenar çubuğundaki anahtar açıkken sayfalar hatasız açılır, koyu CSS basılır ve kartlar koyu tona geçer."""
    from streamlit.testing.v1 import AppTest
    adres = _veritabani(tmp_path)
    _kira_ekle(adres)
    monkeypatch.setenv(vt.OKUR_ORTAM_DEGISKENI, adres)
    at = AppTest.from_file(str(PROJE / "pano/app.py"), default_timeout=60)
    at.session_state["koyu"] = True
    at.run()
    assert not at.exception, at.exception
    assert any(t.label == "🌙 Karanlık mod" and t.value for t in at.sidebar.toggle)
    md = _metin(at)
    assert "#1a1a19" in md                     # koyu zemin CSS'i
    assert "#0c447c" in md                     # genel endeks kartı koyu tonda


def test_karanlik_mod_kapaliyken_acik_ton(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest
    monkeypatch.setenv(vt.OKUR_ORTAM_DEGISKENI, _veritabani(tmp_path))
    at = AppTest.from_file(str(PROJE / "pano/app.py"), default_timeout=60).run()
    assert not at.exception, at.exception
    md = _metin(at)
    assert "#1a1a19" not in md and "#e6f1fb" in md   # açık kart tonu


@pytest.mark.parametrize("sayfa", ["sayfa_kira", "sayfa_disarida", "sayfa_market", "sayfa_kategoriler", "sayfa_aylik"])
def test_karanlik_modda_okur_sayfalari(tmp_path, monkeypatch, sayfa):
    from streamlit.testing.v1 import AppTest
    adres = _veritabani(tmp_path)
    _kira_ekle(adres)
    monkeypatch.setenv(vt.OKUR_ORTAM_DEGISKENI, adres)
    at = AppTest.from_function(_alan_betigi, args=(str(PROJE), sayfa), default_timeout=60)
    at.session_state["koyu"] = True
    at.run()
    assert not at.exception, at.exception


# ---------------------------------------------------------------------------
# İnternetteki kopya: Secrets okunması ve bağlantı hatasının nedeni
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("mesaj, beklenen", [
    ('connection failed: FATAL:  password authentication failed for user "enflasyon_okur"', "şifre"),
    ("FATAL: Tenant or user not found", "Kullanıcı adı"),
    ("failed to resolve host 'yanlis.example': [Errno -2] Name or service not known", "Sunucu adı"),
    ("(sqlite3.OperationalError) unable to open database file", "adresi tanımlı değil"),
    ("permission denied for table endeks_degerleri", "izni yok"),
    ("connection timeout expired", "ulaşılamadı"),
    ("bambaşka bir şey", "Bilinmeyen"),
])
def test_baglanti_hatasi_nedeni(mesaj, beklenen):
    assert beklenen in vt.baglanti_hatasi_nedeni(RuntimeError(mesaj))


def test_baglanti_hatasi_sifreyi_gostermez():
    hata = RuntimeError("could not parse postgresql://u:GIZLI_SIFRE_123@h:5432/db")
    assert "GIZLI_SIFRE_123" not in vt.baglanti_hatasi_nedeni(hata)
    assert "GIZLI_SIFRE_123" not in vt.baglanti_hatasi_nedeni(RuntimeError("GIZLI_SIFRE_123"))


def test_gercek_sqlite_hatasi_adres_yok_der(tmp_path):
    from sqlalchemy import create_engine
    m = create_engine(f"sqlite:///file:{tmp_path / 'yok.db'}?mode=ro&uri=true")
    with pytest.raises(Exception) as bilgi:
        with m.connect() as bag:
            bag.execute(text("select 1"))
    assert "tanımlı değil" in vt.baglanti_hatasi_nedeni(bilgi.value)


def test_sirlar_baslik_altinda_da_bulunur(monkeypatch):
    from pano import app
    for k in app.AKTARILAN_SIRLAR:
        monkeypatch.delenv(k, raising=False)
    app.sirlari_ortama_aktar({"genel": {"ENFLASYON_OKUR_DB_ADRES": "postgresql://a:b@c/d"},
                              "ENFLASYON_YONETICI_KAPALI": "1", "BASKA": "dokunma"})
    import os
    assert os.environ["ENFLASYON_OKUR_DB_ADRES"] == "postgresql://a:b@c/d"
    assert os.environ["ENFLASYON_YONETICI_KAPALI"] == "1"
    assert "BASKA" not in os.environ


def test_sirlar_ortamdakini_ezmez(monkeypatch):
    from pano import app
    monkeypatch.setenv("ENFLASYON_OKUR_DB_ADRES", "sqlite:///mevcut.db")
    app.sirlari_ortama_aktar({"ENFLASYON_OKUR_DB_ADRES": "postgresql://baska"})
    import os
    assert os.environ["ENFLASYON_OKUR_DB_ADRES"] == "sqlite:///mevcut.db"


def test_okur_ekrani_hata_nedenini_gosterir(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest
    monkeypatch.setenv("ENFLASYON_OKUR_DB_ADRES", f"sqlite:///{tmp_path / 'olmayan.db'}")
    monkeypatch.setenv("ENFLASYON_YONETICI_KAPALI", "1")
    proje = str(Path(__file__).resolve().parent.parent)
    at = AppTest.from_function(_alan_betigi, args=(proje, "sayfa_genel"), default_timeout=30).run()
    hatalar = " ".join(e.value for e in at.error)
    assert "Veriye şu an ulaşılamıyor" in hatalar
    assert "Neden:" in hatalar and "tanımlı değil" in hatalar


def test_giris_kilidi_bes_yanlis_denemeden_sonra(monkeypatch):
    from pano import app
    app._yanlis_denemeler().clear()
    assert not app.giris_kilitli_mi(simdi=1000.0)
    app._yanlis_denemeler().extend([1000.0] * app.GIRIS_DENEME_SINIRI)
    assert app.giris_kilitli_mi(simdi=1001.0)
    assert not app.giris_kilitli_mi(simdi=1000.0 + app.GIRIS_KILIT_SURESI + 1)
    app._yanlis_denemeler().clear()


def test_karanlik_modda_uyari_kutulari_koyu():
    from pano.ortak import KOYU_UYARI, koyu_css
    css = koyu_css()
    assert "{{" not in css and "}}" not in css            # f-string kaçışı bozulmamış
    for tur, zemin, yazi in KOYU_UYARI:
        assert f'stAlertContent{tur}"]) {{background:{zemin} !important}}' in css
        assert f'stAlertContent{tur}"]) * {{color:{yazi} !important}}' in css


# --- İller: il seçici ve illere göre karşılaştırma ----------------------------
def _iller_veritabani(tmp_path) -> str:
    """İstanbul +%2, Ankara +%5, tüm iller +%3,5 (yayımlanan hesaplama no 1)."""
    adres = f"sqlite:///{tmp_path / 'iller.db'}"
    m = vt.baglan(adres)
    with m.begin() as b:
        for il, artis in [("istanbul", 1.02), ("ankara", 1.05), ("tum", 1.035)]:
            for donem, carpan in [("2026-W48", 1.0), ("2026-W49", artis)]:
                for seviye, kod in [("genel", "GENEL"), ("anket_kategorisi", "yemek"),
                                    ("alt_kategori", "market_gida"), ("grup", "Süt")]:
                    b.execute(insert(vt.endeks_degerleri).values(
                        hesaplama_id=1, il=il, seviye=seviye, kod=kod, donem=donem, endeks=100 * carpan,
                        gozlem_sayisi=3, tasinan_sayisi=0, hesaplama_zamani="2026-12-01T10:00:00+03:00",
                        yontem_surumu="v2|raf_fiyati|test_dahil=0",
                        durum="baz" if donem == "2026-W48" else "hesaplandi"))
    return adres


def test_genel_bakis_il_secimi_ve_karsilastirma(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest
    monkeypatch.setenv(vt.OKUR_ORTAM_DEGISKENI, _iller_veritabani(tmp_path))
    at = AppTest.from_function(_alan_betigi, args=(str(PROJE), "sayfa_genel"), default_timeout=60).run()
    assert not at.exception, at.exception
    secici = at.segmented_control(key="il_secici")
    assert secici.options == ["2 il birlikte", "İstanbul", "Ankara"] and secici.value == "tum"
    md = _metin(at)
    assert "103,50" in md and "▲ %3,50" in md                      # varsayılan: iller birlikte
    assert any("İllere göre genel endeks" in s.value for s in at.subheader)
    assert "İstanbul %51" in " ".join(c.value for c in at.caption)  # 0,34 / (0,34 + 0,33)
    secici.set_value("ankara").run()
    assert not at.exception, at.exception
    md = _metin(at)
    assert "105,00" in md and "▲ %5,00" in md
    assert at.session_state["il_tercihi"] == "ankara"


def test_alan_sayfasi_secilen_ilin_endeksini_gosterir(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest
    monkeypatch.setenv(vt.OKUR_ORTAM_DEGISKENI, _iller_veritabani(tmp_path))
    at = AppTest.from_function(_alan_betigi, args=(str(PROJE), "sayfa_market"), default_timeout=60)
    at.session_state["il_tercihi"] = "istanbul"          # başka sayfada seçilen il korunur
    at.run()
    assert not at.exception, at.exception
    assert at.segmented_control(key="il_secici").value == "istanbul"
    md = _metin(at)
    assert "Market alışverişi endeksi" in md and "102,00" in md
    assert any("İllere göre market alışverişi" in s.value for s in at.subheader)


def test_tek_il_varsa_secici_yok(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest
    monkeypatch.setenv(vt.OKUR_ORTAM_DEGISKENI, _veritabani(tmp_path))
    at = AppTest.from_function(_alan_betigi, args=(str(PROJE), "sayfa_genel"), default_timeout=60).run()
    assert not at.exception, at.exception
    assert not at.segmented_control
    assert any("yalnız bu ilin verisi" in c.value for c in at.caption)


def test_indirilen_veride_il_sutunu(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest
    monkeypatch.setenv(vt.OKUR_ORTAM_DEGISKENI, _iller_veritabani(tmp_path))
    at = AppTest.from_function(_alan_betigi, args=(str(PROJE), "sayfa_indir"), default_timeout=60).run()
    assert not at.exception, at.exception
    assert any("il" in m.value and "tum" in m.value for m in at.markdown)
