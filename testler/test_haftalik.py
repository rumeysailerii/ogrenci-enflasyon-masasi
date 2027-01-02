"""
Haftalık iş testleri: site bazlı kibar bekleme, eksik veri raporu, Excel, haftalık iş.
Hepsi projenin geçici bir kopyasında çalışır; siteye istek atılmaz.
"""
import shutil
from datetime import date
from pathlib import Path

import openpyxl
import pytest
from sqlalchemy import insert

from enflasyon import veritabani as vt
from enflasyon.endeks import hafta_kodu
from enflasyon.katalog import aktif_mi, ayarlari_oku, kaynak_kimligi, urunleri_oku
from enflasyon.kaynaklar.temel import KaynakAdapter, SayfaDurumu, SayfaSonucu

PROJE = Path(__file__).resolve().parent.parent


@pytest.fixture
def proje(tmp_path):
    shutil.copytree(PROJE / "config", tmp_path / "config")
    shutil.copytree(PROJE / "manuel_giris", tmp_path / "manuel_giris")
    (tmp_path / "veri").mkdir()
    return tmp_path


class SahteSaat:
    """time modülünün yerine: sleep saati ileri sarar, gerçek bekleme yapmaz."""
    def __init__(self):
        self.t = 1000.0

    def monotonic(self):
        return self.t

    def sleep(self, s):
        self.t += max(0, s)


def test_site_bazli_bekleme(proje, monkeypatch):
    from enflasyon import cekim
    saat, istekler = SahteSaat(), []

    def sahte_adaptor(platform_adi):
        class A(KaynakAdapter):
            platform = platform_adi

            def sayfa_cek(self, sayfa):
                istekler.append((self.platform, saat.t))
                return SayfaSonucu(SayfaDurumu.BASARILI, "sahte", [], 200)
        return A

    monkeypatch.setattr(cekim, "time", saat)
    monkeypatch.setattr(cekim, "adaptorleri_bul",
                        lambda: {"yemeksepeti": sahte_adaptor("yemeksepeti"), "migros": sahte_adaptor("migros")})
    katalog = [u for u in urunleri_oku(proje, ayarlari_oku(proje)) if aktif_mi(u)]
    ys = sorted({u["sube_kodu"] for u in katalog if u["platform"] == "yemeksepeti"})[:3]
    mg = sorted({kaynak_kimligi(u) for u in katalog if u["platform"] == "migros"})[:3]
    cekim.calistir(proje, sadece=ys + mg, tur="test")

    assert len(istekler) == 6
    for p in ("yemeksepeti", "migros"):
        zamanlar = [t for q, t in istekler if q == p]
        assert all(b - a >= 45 for a, b in zip(zamanlar, zamanlar[1:])), f"{p}: istekler arası < 45 sn"
    # iki site paralel ilerlediği için toplam süre, sırayla çekmenin (5 bekleme) altında kalır
    assert istekler[-1][1] - istekler[0][1] <= 2 * 90 + 1
    # platformlar sırayla karışık çekilir (önce bütün Yemeksepeti değil)
    assert [p for p, _ in istekler[:2]] in (["yemeksepeti", "migros"], ["migros", "yemeksepeti"])


def _gozlem(bag, uid, durum, tarih, fiyat=100):
    bag.execute(insert(vt.fiyat_gozlemleri).values(
        urun_id=uid, gozlem_tarihi=tarih, donem="x", veri_kaynagi="otomatik", durum=durum,
        raf_fiyati=fiyat, normal_fiyat=fiyat, indirimli=0, miktar=1, birim="porsiyon",
        kayit_zamani=f"{tarih}T12:00:00+03:00", notlar="test"))


def test_eksik_veri_raporu(proje):
    from enflasyon.raporlar import eksik_veri_raporu
    ayar = ayarlari_oku(proje)
    m = vt.proje_motoru(proje, ayar)
    vt.katalogu_esitle(m, urunleri_oku(proje, ayar))
    bugun = date.today().isoformat()
    with m.begin() as bag:
        _gozlem(bag, "burger_king__benim_ikilim", "gecerli", bugun)
        _gozlem(bag, "burger_king__super_ekonomik_menu", "bulunamadi", bugun)
    rapor = {r["urun_id"]: r for r in eksik_veri_raporu(proje)}
    assert "burger_king__benim_ikilim" not in rapor
    assert rapor["burger_king__super_ekonomik_menu"]["neden"] == "Sitede/menüde bulunamadı"
    # BİM otomatik çekilen zincirlerden (ayarlar: otomatik_cekilen_magazalar): elle giriş beklemez
    assert rapor["bim__filiz_spagetti_500_g"]["neden"] == "Bu dönem çekilmedi (çekim çalışmadı ya da atlandı)"
    assert rapor["mcdonalds__citir_tavuk_burger_menu"]["durum"] == "gozlem_yok"


def test_eksik_veri_aylik_ve_ay_ici(proje):
    """Aylık ürünler ayın ilk ve son haftasında aranır; kırtasiyede sondan bir önceki hafta ay sonu sayılır."""
    from enflasyon.raporlar import eksik_veri_haftalari
    ayar = ayarlari_oku(proje)
    urunler = [u for u in urunleri_oku(proje, ayar) if aktif_mi(u)]
    m = vt.proje_motoru(proje, ayar)
    vt.katalogu_esitle(m, urunler)
    kira, girilen_kira = [u["urun_id"] for u in urunler if u["anket_kategorisi"] == "barinma"][:2]
    erken, gec = [u["urun_id"] for u in urunler if u["anket_kategorisi"] == "kirtasiye"][:2]
    with m.begin() as bag:
        for uid in (kira, girilen_kira, erken, gec):
            _gozlem(bag, uid, "gecerli", "2026-11-25")
        _gozlem(bag, girilen_kira, "gecerli", "2026-12-16")
        _gozlem(bag, erken, "gecerli", "2026-12-16")    # W51: ay sonu sayılmaz
        _gozlem(bag, gec, "gecerli", "2026-12-24")      # W52: ay sonu sayılır
    haftalar = [f"2026-W{n}" for n in range(49, 54)]
    _, raporlar = eksik_veri_haftalari(proje, haftalar)
    eksik = {h: {r["urun_id"] for r in raporlar[h]} for h in haftalar}
    assert [h for h in haftalar if kira in eksik[h]] == ["2026-W49", "2026-W53"]
    assert not any(girilen_kira in eksik[h] for h in haftalar)
    assert [h for h in haftalar if erken in eksik[h]] == ["2026-W49", "2026-W53"]
    assert [h for h in haftalar if gec in eksik[h]] == ["2026-W49"]


def test_excel_ve_haftalik_is(proje, monkeypatch):
    from enflasyon import cekim, haftalik
    cagrilar = []
    monkeypatch.setattr(cekim, "calistir", lambda p, **k: cagrilar.append(k) or [])
    sonuc = haftalik.calistir(proje, test=True)
    assert cagrilar and cagrilar[0]["siklik"] == "haftalik" and cagrilar[0]["tur"] == "test"
    assert all(d != "HATA" for d, _ in sonuc["adimlar"].values()), sonuc["adimlar"]
    excel = Path(sonuc["adimlar"]["5. Excel"][1])
    sayfalar = openpyxl.load_workbook(excel).sheetnames
    assert sayfalar == ["Özet", "Haftalık endeks", "Aylık değişim", "Grup ort. fiyat", "Ham fiyatlar",
                        "Eksik veri", "Uyarılar"]
    assert (proje / "veri/raporlar" / f"eksik_veri_{hafta_kodu(date.today())}.csv").exists()


def test_eski_veritabanina_sutun_eklenir(tmp_path):
    """Kod yeni sütun eklediğinde eski veritabanı bozulmadan güncellenir."""
    from sqlalchemy import create_engine, inspect, text
    adres = f"sqlite:///{tmp_path / 'eski.db'}"
    with create_engine(adres).begin() as b:
        b.execute(text("CREATE TABLE endeks_degerleri (hesaplama_id INTEGER, seviye TEXT, kod TEXT, donem TEXT, "
                       "endeks NUMERIC, hesaplama_zamani TEXT, PRIMARY KEY (hesaplama_id, seviye, kod, donem))"))
        b.execute(text("INSERT INTO endeks_degerleri VALUES (1,'genel','GENEL','2026-W48',100,'x')"))
    motor = vt.baglan(adres)
    sutunlar = {c["name"] for c in inspect(motor).get_columns("endeks_degerleri")}
    assert {"durum", "yontem_surumu"} <= sutunlar
    with motor.connect() as b:
        assert b.execute(text("SELECT endeks FROM endeks_degerleri")).scalar() == 100


@pytest.mark.parametrize("kapali, beklenen", [([], 0), (["belgeler", "baska_tablo"], 1)])
def test_satir_guvenligi_yalniz_kapaliysa_acilir(kapali, beklenen):
    """ALTER TABLE tabloyu kilitler: güvenliği zaten açık tabloya her bağlantıda yeniden uygulanmaz."""
    from unittest.mock import MagicMock
    motor = MagicMock()
    motor.connect.return_value.__enter__.return_value.execute.return_value.scalars.return_value = kapali
    vt._satir_guvenligi_ac(motor)
    komutlar = [str(c.args[0]) for c in motor.begin.return_value.__enter__.return_value.execute.call_args_list]
    assert komutlar == ['ALTER TABLE "belgeler" ENABLE ROW LEVEL SECURITY'] * beklenen


def test_veritabani_adresi_ve_tasima(tmp_path, monkeypatch):
    """Adres önceliği (.env > ayarlar) ve SQLite -> başka bir veritabanına taşıma.
    (Supabase yerine ikinci bir SQLite dosyası hedef alınır; mantık aynıdır.)"""
    import shutil
    from enflasyon import veritabani as vt
    from enflasyon.katalog import ayarlari_oku, urunleri_oku
    from enflasyon.tasima import tasi
    proje = tmp_path
    shutil.copytree(PROJE / "config", proje / "config")
    (proje / "veri").mkdir()
    monkeypatch.delenv(vt.ORTAM_DEGISKENI, raising=False)
    ayar = ayarlari_oku(proje)
    assert vt.veritabani_adresi(proje, ayar).endswith("veri/enflasyon.db")
    with pytest.raises(SystemExit, match="Hedef veritabanı tanımlı değil"):
        tasi(proje)
    # yerel veritabanını doldur
    m = vt.proje_motoru(proje, ayar)
    katalog = urunleri_oku(proje, ayar)
    vt.katalogu_esitle(m, katalog)
    vt.baz_fiyatlari_yukle(m, katalog)
    # hedef .env dosyasından okunur
    hedef = tmp_path / "hedef.db"
    (proje / ".env").write_text(f"# açıklama\nENFLASYON_DB_ADRES=sqlite:///{hedef}\n", encoding="utf-8")
    assert vt.veritabani_adresi(proje, ayar) == f"sqlite:///{hedef}"
    sonuc = tasi(proje)
    assert sonuc["urunler"][0] > 100 and all(k == h for k, h in sonuc.values())
    with pytest.raises(SystemExit, match="boş değil"):
        tasi(proje)
    assert all(k == h for k, h in tasi(proje, uzerine=True).values())
    # Supabase'in verdiği adres biçimi psycopg sürücüsüne çevrilir; şifre gizlenir
    monkeypatch.setenv(vt.ORTAM_DEGISKENI, "postgresql://postgres.abc:GIZLI@aws-0-eu.pooler.supabase.com:5432/postgres")
    adres = vt.veritabani_adresi(proje, ayar)
    assert adres.startswith("postgresql+psycopg://") and "GIZLI" not in vt.adres_gizli(adres)
