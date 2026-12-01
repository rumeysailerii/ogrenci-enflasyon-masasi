"""
Yönetici şifresi, salt okunur bağlantı ve yayımlanan hesaplamanın testleri.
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
    from web.grafik import aylik_tablo, yayimlanan_hesaplama
    adres = _veritabani(tmp_path)
    monkeypatch.setenv(vt.OKUR_ORTAM_DEGISKENI, adres)
    hid, df = yayimlanan_hesaplama(vt.salt_okunur_motor(tmp_path, {"veritabani": {"adres": "x"}}))
    assert hid == 1 and df["endeks"].max() == pytest.approx(102.0)
    ay = aylik_tablo(df)
    genel = ay[ay["seviye"] == "genel"].set_index("ay")["endeks"]
    assert genel["2026-11"] == pytest.approx(100) and genel["2026-12"] == pytest.approx(102)


# --- Bağlantı hatasının nedeni ------------------------------------------------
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
