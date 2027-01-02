"""
Veritabanı katmanı (SQLAlchemy Core).

Tablolar db/schema.sql ile aynıdır. SQLAlchemy kullandığımız için
SQLite -> PostgreSQL geçişi yalnızca ayarlar.yaml'daki `veritabani.adres`
satırını değiştirmekle olur.
"""
from __future__ import annotations

import os
import warnings
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import (Column, ForeignKey, Integer, LargeBinary, MetaData, Numeric, Table, Text,
                        create_engine, insert, select, update)
from sqlalchemy.engine import Engine

from .katalog import aktif_mi, kaynak_kimligi, sayfa_adresi

# SQLite Decimal'i yerel olarak desteklemediği için SQLAlchemy uyarı veriyor;
# değerleri zaten 2-4 basamağa yuvarladığımız için bu uyarı bizim için önemsiz.
warnings.filterwarnings("ignore", message=".*does \\*not\\* support Decimal.*")

ISTANBUL = ZoneInfo("Europe/Istanbul")
meta = MetaData()


def simdi() -> str:
    return datetime.now(ISTANBUL).isoformat(timespec="seconds")


def donem(tarih: date, siklik: str) -> str:
    """Haftalık: ISO hafta '2026-W48'; aylık: '2026-11'."""
    if siklik == "aylik":
        return f"{tarih.year}-{tarih.month:02d}"
    yil, hafta, _ = tarih.isocalendar()
    return f"{yil}-W{hafta:02d}"


kaynaklar = Table(
    "kaynaklar", meta,
    Column("kaynak_id", Text, primary_key=True),
    Column("platform", Text, nullable=False),
    Column("sube_kodu", Text),
    Column("ad", Text),
    Column("sayfa_url", Text),
    Column("aktif", Integer, nullable=False, default=1),
)

urunler = Table(
    "urunler", meta,
    Column("urun_id", Text, primary_key=True),
    Column("kaynak_id", Text, ForeignKey("kaynaklar.kaynak_id"), nullable=False),
    Column("anket_kategorisi", Text, nullable=False),
    Column("grup", Text, nullable=False),
    Column("marka_isletme", Text, nullable=False),
    Column("urun", Text, nullable=False),
    Column("menu_adi", Text),
    Column("site_urun_kodu", Text),
    Column("birim_turu", Text, nullable=False),
    Column("birim_miktar", Numeric, nullable=False),
    Column("sicaklik", Text),
    Column("boy", Text),
    Column("agirlik", Numeric, nullable=False, default=1),
    Column("cekim_sikligi", Text, nullable=False),
    Column("veri_girisi", Text, nullable=False, default="otomatik"),
    Column("aktif", Integer, nullable=False, default=1),
    Column("katalog_dosyasi", Text),
    Column("not_", Text),
    Column("eklenme_zamani", Text, nullable=False),
    Column("guncellenme_zamani", Text, nullable=False),
)

urun_tanim_degisiklikleri = Table(
    "urun_tanim_degisiklikleri", meta,
    Column("degisiklik_id", Integer, primary_key=True),
    Column("urun_id", Text, ForeignKey("urunler.urun_id"), nullable=False),
    Column("alan", Text, nullable=False),
    Column("eski_deger", Text),
    Column("yeni_deger", Text),
    Column("zaman", Text, nullable=False),
)

calismalar = Table(
    "calismalar", meta,
    Column("calisma_id", Integer, primary_key=True),
    Column("baslangic", Text, nullable=False),
    Column("bitis", Text),
    Column("tur", Text, nullable=False),
    Column("kod_surumu", Text),
    Column("ayarlar_ozeti", Text),
    Column("notlar", Text),
)

sayfa_cekimleri = Table(
    "sayfa_cekimleri", meta,
    Column("cekim_id", Integer, primary_key=True),
    Column("calisma_id", Integer, ForeignKey("calismalar.calisma_id"), nullable=False),
    Column("kaynak_id", Text, ForeignKey("kaynaklar.kaynak_id"), nullable=False),
    Column("zaman", Text, nullable=False),
    Column("durum", Text, nullable=False),
    Column("yontem", Text),
    Column("http_kodu", Integer),
    Column("menu_oge_sayisi", Integer),
    Column("ham_dosya", Text),
    Column("hata_mesaji", Text),
)

fiyat_gozlemleri = Table(
    "fiyat_gozlemleri", meta,
    Column("gozlem_id", Integer, primary_key=True),
    Column("urun_id", Text, ForeignKey("urunler.urun_id"), nullable=False),
    Column("cekim_id", Integer, ForeignKey("sayfa_cekimleri.cekim_id")),
    Column("gozlem_tarihi", Text, nullable=False),
    Column("donem", Text, nullable=False),
    Column("veri_kaynagi", Text, nullable=False),
    Column("durum", Text, nullable=False),
    Column("raf_fiyati", Numeric(12, 2)),
    Column("normal_fiyat", Numeric(12, 2)),
    Column("indirimli", Integer, nullable=False, default=0),
    Column("miktar", Numeric),
    Column("birim", Text),
    Column("miktar_kaynagi", Text),
    Column("birim_fiyat", Numeric(14, 4)),
    Column("birim_fiyat_birimi", Text),
    Column("indirimli_birim_fiyat", Numeric(14, 4)),
    Column("bulunan_ad", Text),
    Column("bulunan_bolum", Text),
    Column("eslesme_skoru", Numeric),
    Column("secilen_secenek", Text),
    Column("kaynak_url", Text),
    Column("tasinan_gozlem_id", Integer, ForeignKey("fiyat_gozlemleri.gozlem_id")),
    Column("giren_kisi", Text),
    Column("belge", Text),
    Column("gecersiz", Integer, nullable=False, default=0),
    Column("notlar", Text),
    Column("kayit_zamani", Text, nullable=False),
)

uyarilar = Table(
    "uyarilar", meta,
    Column("uyari_id", Integer, primary_key=True),
    Column("urun_id", Text, ForeignKey("urunler.urun_id")),
    Column("gozlem_id", Integer, ForeignKey("fiyat_gozlemleri.gozlem_id")),
    Column("cekim_id", Integer, ForeignKey("sayfa_cekimleri.cekim_id")),
    Column("tur", Text, nullable=False),
    Column("mesaj", Text, nullable=False),
    Column("olusturma", Text, nullable=False),
    Column("cozuldu", Integer, nullable=False, default=0),
    Column("cozum_notu", Text),
    Column("cozen_kisi", Text),
)

endeks_degerleri = Table(
    "endeks_degerleri", meta,
    Column("hesaplama_id", Integer, primary_key=True, autoincrement=False),
    # il: istanbul | ankara | izmir | tum (= illerin birlikte serisi). İl ayrımından önceki
    # hesaplamalar (yöntem v1) yalnız İstanbul verisiyle yapıldığı için 'istanbul' sayılır.
    Column("il", Text, primary_key=True),
    Column("seviye", Text, primary_key=True),
    Column("kod", Text, primary_key=True),
    Column("donem", Text, primary_key=True),
    Column("endeks", Numeric(12, 4)),
    Column("gozlem_sayisi", Integer),
    Column("tasinan_sayisi", Integer),
    Column("hesaplama_zamani", Text, nullable=False),
    Column("yontem_surumu", Text),
    Column("durum", Text),            # baz | hesaplandi | yerine_konan | yeni (bkz. endeks.py)
)


# Kanıt dosyaları (fiyat fotoğrafı / PDF) — yalnızca İNTERNETTEKİ yönetici kopyası kullanır.
# Bilgisayarda kanıtlar veri/belgeler/ klasörüne yazılır; Vercel.in diski kalıcı
# olmadığı için orada dosyanın kendisi bu tabloya kaydedilir. Gözlemin 'belge' alanına
# "db:belgeler/<belge_id>" yazılır. Tablo RLS ile kapalıdır; okur kullanıcısı göremez.
belgeler = Table(
    "belgeler", meta,
    Column("belge_id", Integer, primary_key=True),
    Column("urun_id", Text),
    Column("gozlem_tarihi", Text),
    Column("dosya_adi", Text, nullable=False),
    Column("icerik", LargeBinary, nullable=False),
    Column("boyut", Integer, nullable=False),
    Column("kayit_zamani", Text, nullable=False),
)

# Yönetici sayfalarındaki "Sorun bildir" düğmesiyle yazılan bildirimler (enflasyon/bildirim.py).
# Çözülen kayıt silinmez, cozuldu=1 olur. RLS açık; okur kullanıcısı göremez.
bildirimler = Table(
    "bildirimler", meta,
    Column("bildirim_id", Integer, primary_key=True),
    Column("mesaj", Text, nullable=False),
    Column("bildiren", Text, nullable=False),
    Column("adres", Text),                              # bildirimin yazıldığı sayfa (ör. /yonetici/eksik?il=ankara)
    Column("zaman", Text, nullable=False),
    Column("cozuldu", Integer, nullable=False, default=0),
    Column("cozum_zamani", Text),
)

ESKI_HESAPLAMA_ILI = "istanbul"


# Sitede (Vercel) eklenen ürünler. Oradaki disk kalıcı olmadığı için katalog CSV'lerine
# yazılamaz; ürün satırı burada saklanır ve katalog okunurken CSV satırlarına eklenir
# (enflasyon/katalog.py -> urunleri_oku). `python -m enflasyon urunleri-dosyaya-tasi`
# ile CSV'lere aktarılıp buradan silinebilir. RLS açık; okur kullanıcısı göremez.
# Yönetim ekranında onaylanan eşleşmeler ("menüde bulunan ad doğru"). Onay anında ilgili
# gözlem 'gecerli' yapılır; menüdeki ad katalog dosyasına bilgisayardaki haftalık çekimin
# başında işlenir (internetteki kopyada dosyalar yazılamaz). kataloga_islendi: 0 bekliyor, 1 işlendi.
eslesme_onaylari = Table(
    "eslesme_onaylari", meta,
    Column("onay_id", Integer, primary_key=True),
    Column("urun_id", Text, nullable=False),
    Column("gozlem_id", Integer),
    Column("bulunan_ad", Text, nullable=False),
    Column("site_urun_kodu", Text),
    Column("onaylayan", Text),
    Column("zaman", Text, nullable=False),
    Column("kataloga_islendi", Integer, nullable=False, default=0),
    Column("islendi_zamani", Text),
)

katalog_ekleri = Table(
    "katalog_ekleri", meta,
    Column("urun_id", Text, primary_key=True),
    Column("katalog_dosyasi", Text, nullable=False),   # hangi katalog dosyasına ait (ör. config/katalog/market.csv)
    Column("satir", Text, nullable=False),             # katalog satırı, JSON
    Column("ekleyen", Text),
    Column("eklenme_zamani", Text, nullable=False),
    Column("guncellenme_zamani", Text),
)


def _endeks_il_gecisi(motor: Engine) -> None:
    """İl ayrımından ÖNCE oluşturulmuş endeks_degerleri tablosuna 'il' sütununu ekler ve
    birincil anahtara katar (aynı hesaplamada her il ayrı satırdır). Eski satırlar
    'istanbul' olur. Bir kez çalışır; sütun varsa hiçbir şey yapmaz. Veri silinmez."""
    from sqlalchemy import inspect, text
    denetci = inspect(motor)
    if not denetci.has_table("endeks_degerleri"):
        return
    eski_sutunlar = [c["name"] for c in denetci.get_columns("endeks_degerleri")]
    if "il" in eski_sutunlar:
        return
    anahtar = "hesaplama_id, il, seviye, kod, donem"
    with motor.begin() as bag:
        if motor.dialect.name == "postgresql":
            pk = denetci.get_pk_constraint("endeks_degerleri").get("name") or "endeks_degerleri_pkey"
            bag.execute(text(f"ALTER TABLE endeks_degerleri ADD COLUMN il TEXT NOT NULL DEFAULT '{ESKI_HESAPLAMA_ILI}'"))
            bag.execute(text("ALTER TABLE endeks_degerleri ALTER COLUMN il DROP DEFAULT"))
            bag.execute(text(f'ALTER TABLE endeks_degerleri DROP CONSTRAINT "{pk}"'))
            bag.execute(text(f"ALTER TABLE endeks_degerleri ADD PRIMARY KEY ({anahtar})"))
        else:
            # SQLite birincil anahtarı değiştirmeye izin vermez: tablo yeniden kurulup veri kopyalanır
            bag.execute(text("ALTER TABLE endeks_degerleri RENAME TO endeks_degerleri_il_oncesi"))
            endeks_degerleri.create(bag)
            ortak = [c for c in eski_sutunlar if c in endeks_degerleri.c]
            liste = ", ".join(f'"{c}"' for c in ortak)
            bag.execute(text(f'INSERT INTO endeks_degerleri ({liste}, il) '
                             f"SELECT {liste}, '{ESKI_HESAPLAMA_ILI}' FROM endeks_degerleri_il_oncesi"))
            bag.execute(text("DROP TABLE endeks_degerleri_il_oncesi"))


def _eksik_sutunlari_ekle(motor: Engine) -> None:
    """Kod güncellenip tabloya yeni sütun eklendiğinde ESKİ veritabanına da ekler
    (mevcut veriler korunur; yeni sütun boş başlar). Basit bir şema güncellemesi.
    Bütün tabloların sütunları tek seferde okunur; eksik yoksa hiçbir tabloya dokunulmaz."""
    from sqlalchemy import inspect, text
    var = {ad: {c["name"] for c in sutunlar}
           for (_, ad), sutunlar in inspect(motor).get_multi_columns(filter_names=list(meta.tables)).items()}
    eksikler = [(tablo, sutun) for tablo in meta.sorted_tables if tablo.name in var
                for sutun in tablo.columns if sutun.name not in var[tablo.name] and sutun.nullable]
    if not eksikler:
        return
    with motor.begin() as bag:
        for tablo, sutun in eksikler:
            tip = sutun.type.compile(dialect=motor.dialect)
            bag.execute(text(f'ALTER TABLE {tablo.name} ADD COLUMN "{sutun.name}" {tip}'))


# ---------------------------------------------------------------------------
# Bağlantı: yerel SQLite ya da Supabase (PostgreSQL)
# ---------------------------------------------------------------------------
# Adres şu sırayla aranır:
#   1) ENFLASYON_DB_ADRES ortam değişkeni
#   2) proje klasöründeki .env dosyasında ENFLASYON_DB_ADRES=...   (git'e GİRMEZ)
#   3) config/ayarlar.yaml -> veritabani.adres  (varsayılan: yerel SQLite)
# Supabase şifresi asla ayarlar.yaml'a ya da koda yazılmaz.
ORTAM_DEGISKENI = "ENFLASYON_DB_ADRES"
_MOTORLAR: dict[str, Engine] = {}


def env_dosyasi_oku(proje) -> dict[str, str]:
    """Basit .env okuyucu: ANAHTAR=DEĞER satırları ('#' ile başlayanlar açıklama)."""
    yol = Path(proje) / ".env"
    sonuc = {}
    if yol.exists():
        for satir in yol.read_text(encoding="utf-8").splitlines():
            satir = satir.strip()
            if satir and not satir.startswith("#") and "=" in satir:
                k, v = satir.split("=", 1)
                sonuc[k.strip()] = v.strip().strip('"').strip("'")
    return sonuc


def veritabani_adresi(proje, ayar: dict) -> str:
    adres = (os.environ.get(ORTAM_DEGISKENI) or env_dosyasi_oku(proje).get(ORTAM_DEGISKENI)
             or ayar["veritabani"]["adres"])
    return _adres_duzelt(proje, adres)


def _adres_duzelt(proje, adres: str) -> str:
    if adres.startswith("sqlite:///") and not adres.startswith("sqlite:////"):
        # göreli SQLite yolu PROJE KLASÖRÜNE göre çözülür
        adres = "sqlite:///" + str(Path(proje) / adres.removeprefix("sqlite:///"))
    for onek in ("postgres://", "postgresql://"):      # Supabase'in verdiği adres biçimi
        if adres.startswith(onek):
            adres = "postgresql+psycopg://" + adres[len(onek):]
    return adres


def adres_gizli(adres: str) -> str:
    """Ekranda/logda göstermek için şifresi gizlenmiş adres."""
    from sqlalchemy.engine import make_url
    try:
        return make_url(adres).render_as_string(hide_password=True)
    except Exception:
        return "(okunamayan adres)"


def proje_motoru(proje, ayar: dict) -> Engine:
    """Projenin veritabanına bağlanır (bkz. veritabani_adresi)."""
    return baglan(veritabani_adresi(proje, ayar))


def baglan(adres: str) -> Engine:
    """Bağlantıyı kurar; tablolar yoksa oluşturur, eksik sütunları ekler.
    Aynı adres için bağlantı bir kez kurulur ve saklanır (Supabase'e her
    seferinde yeniden bağlanmamak için)."""
    from sqlalchemy import inspect
    if adres in _MOTORLAR:
        return _MOTORLAR[adres]
    postgres = adres.startswith("postgresql")
    secenek = {}
    if postgres:
        # pool_pre_ping: kopmuş bağlantıyı fark et; prepare_threshold=None: Supabase'in
        # bağlantı havuzuyla (pooler) uyumlu olmak için sunucu tarafı hazır sorgu kullanma
        secenek = {"pool_pre_ping": True, "connect_args": {"prepare_threshold": None}, **_havuz_secenegi()}
    motor = create_engine(adres, **secenek)
    if set(meta.tables) - set(inspect(motor).get_table_names()):
        meta.create_all(motor)  # eksik tabloları oluşturur, var olanlara dokunmaz
    _endeks_il_gecisi(motor)
    _eksik_sutunlari_ekle(motor)
    if postgres:
        _satir_guvenligi_ac(motor)
    _MOTORLAR[adres] = motor
    return motor


def _havuz_secenegi() -> dict:
    """Vercel gibi sunucusuz ortamlarda bağlantı açık tutulmaz (her istek sonunda kapanır);
    yoksa uykudaki kopyaların açık bağlantıları Supabase'in bağlantı sınırını doldurur."""
    if os.environ.get("VERCEL"):
        from sqlalchemy.pool import NullPool
        return {"poolclass": NullPool}
    return {}


OKUR_ORTAM_DEGISKENI = "ENFLASYON_OKUR_DB_ADRES"
_OKUR_MOTORLARI: dict[str, Engine] = {}


def salt_okunur_motor(proje, ayar: dict) -> Engine:
    """Ekranın Sonuçlar (okur) sayfaları için yalnızca okuyabilen bağlantı.

    * Adres: ENFLASYON_OKUR_DB_ADRES (ortam değişkeni ya da .env) varsa o; siteyi
      internete açarken buraya yalnızca SELECT yetkisi olan bir veritabanı kullanıcısı
      yazılmalı —, yoksa projenin normal adresi.
    * Her bağlantı salt okunur açılır: PostgreSQL'de oturum "READ ONLY" yapılır,
      SQLite dosyası "mode=ro" ile açılır. Yazma denemesi veritabanı tarafından reddedilir.
    * Tablo oluşturma / sütun ekleme gibi kurulum adımları YAPILMAZ.
    """
    from sqlalchemy import event
    adres = (os.environ.get(OKUR_ORTAM_DEGISKENI) or env_dosyasi_oku(proje).get(OKUR_ORTAM_DEGISKENI)
             or veritabani_adresi(proje, ayar))
    adres = _adres_duzelt(proje, adres)
    if adres in _OKUR_MOTORLARI:
        return _OKUR_MOTORLARI[adres]
    if adres.startswith("postgresql"):
        motor = create_engine(adres, pool_pre_ping=True, connect_args={"prepare_threshold": None}, **_havuz_secenegi())

        @event.listens_for(motor, "connect")
        def _salt_okunur(dbapi_baglanti, _kayit):
            imlec = dbapi_baglanti.cursor()
            imlec.execute("SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY")
            imlec.close()
            dbapi_baglanti.commit()
    elif adres.startswith("sqlite:///"):
        dosya = adres.removeprefix("sqlite:///")
        motor = create_engine(f"sqlite:///file:{dosya}?mode=ro&uri=true")
    else:
        raise ValueError(f"Desteklenmeyen veritabanı adresi: {adres_gizli(adres)}")
    _OKUR_MOTORLARI[adres] = motor
    return motor


def baglanti_hatasi_nedeni(hata: BaseException) -> str:
    """Bağlantı hatasını okura gösterilebilecek SABİT bir açıklamaya çevirir.

    Hata metninin kendisi gösterilmez (adres/şifre parçası içerebilir); yalnızca
    bilinen kalıplardan biri seçilir."""
    metin = f"{type(hata).__name__} {hata}".lower()
    kaliplar = [
        (("password authentication failed", "sasl", "authentication failed"),
         "Veritabanı şifre yanlış (okur kullanıcısının şifresi Secrets'takiyle aynı değil)."),
        (("tenant or user not found",),
         "Kullanıcı adı ya da proje kodu yanlış (kullanıcı adı 'enflasyon_okur.<proje kodu>' olmalı)."),
        (("could not translate host name", "failed to resolve host", "nodename nor servname", "name or service not known",
          "temporary failure in name resolution"),
         "Sunucu adı bulunamadı (adresteki @'ten sonraki kısım yanlış)."),
        (("permission denied",),
         "Okur kullanıcısının tabloyu okuma izni yok."),
        (("timeout", "timed out", "connection refused"),
         "Veritabanı sunucusuna ulaşılamadı (adres ya da port yanlış olabilir)."),
        (("unable to open database file", "no such table", "sqlite"),
         "Veritabanı adresi tanımlı değil (ENFLASYON_OKUR_DB_ADRES Secrets'ta bulunamadı)."),
        (("desteklenmeyen veritabanı adresi", "could not parse", "invalid", "argumenterror"),
         "Veritabanı adresinin biçimi bozuk (tırnaklar ve şifredeki özel karakterlere bakın)."),
    ]
    for anahtarlar, aciklama in kaliplar:
        if any(a in metin for a in anahtarlar):
            return aciklama
    return f"Bilinmeyen bağlantı hatası ({type(hata).__name__})."


def _satir_guvenligi_ac(motor: Engine) -> None:
    """Supabase'de tabloları dışarıya kapatır: Row Level Security açılır ve hiçbir
    kural tanımlanmaz. Böylece Supabase'in herkese açık 'anon' anahtarıyla REST API
    üzerinden tablolar OKUNAMAZ/YAZILAMAZ. Bu program tabloların sahibi olan
    kullanıcıyla doğrudan bağlandığı için etkilenmez.

    ALTER TABLE tabloyu kilitler; site aynı anda kullanılırken çakışıp bağlantı hatası verebilir.
    Bu yüzden yalnız güvenliği KAPALI olan tabloya, her biri ayrı işlemde uygulanır."""
    from sqlalchemy import text
    with motor.connect() as bag:
        kapali = set(bag.execute(text(
            "SELECT relname FROM pg_class WHERE relkind = 'r' AND NOT relrowsecurity "
            "AND pg_table_is_visible(oid)")).scalars())
    for tablo in meta.sorted_tables:
        if tablo.name in kapali:
            with motor.begin() as bag:
                bag.execute(text(f'ALTER TABLE "{tablo.name}" ENABLE ROW LEVEL SECURITY'))


# Katalogdan veritabanına kopyalanan ürün alanları (değişiklikleri izlenir)
_IZLENEN_ALANLAR = ["kaynak_id", "anket_kategorisi", "grup", "marka_isletme", "urun", "menu_adi",
                    "site_urun_kodu", "birim_turu", "birim_miktar", "sicaklik", "boy", "agirlik",
                    "cekim_sikligi", "veri_girisi", "aktif"]


def _katalog_satiri_to_db(s: dict) -> dict:
    return {
        "kaynak_id": kaynak_kimligi(s),
        "anket_kategorisi": s["anket_kategorisi"],
        "grup": s["grup"],
        "marka_isletme": s["marka_isletme"],
        "urun": s["urun"],
        "menu_adi": s.get("menu_adi") or None,
        "site_urun_kodu": s.get("site_urun_kodu") or None,
        "birim_turu": s["birim_turu"],
        "birim_miktar": Decimal(s["birim_miktar"]),
        "sicaklik": s.get("sicaklik") or None,
        "boy": s.get("boy") or None,
        "agirlik": Decimal(s["agirlik"]),
        "cekim_sikligi": s["cekim_sikligi"],
        "veri_girisi": s.get("veri_girisi") or ("manuel" if s["platform"] == "manuel" else "otomatik"),
        "aktif": 1 if aktif_mi(s) else 0,
        "katalog_dosyasi": s.get("_dosya"),
        "not_": s.get("not") or None,
    }


def katalogu_esitle(motor: Engine, katalog: list[dict]) -> list[str]:
    """Katalog CSV'lerini veritabanına yansıtır. Değişen alanları kaydeder.
    Katalogdan SİLİNMİŞ ürünler veritabanında kalır (geçmiş korunur) ve
    uyarı olarak döndürülür."""
    mesajlar = []
    zaman = simdi()
    with motor.begin() as bag:
        # Uzak veritabanında her ürün için ayrı sorgu yavaş: mevcut kayıtlar bir kerede okunur
        kaynak_var = {k for (k,) in bag.execute(select(kaynaklar.c.kaynak_id))}
        db_urunler = {r["urun_id"]: r for r in bag.execute(select(urunler)).mappings()}
        for s in katalog:
            kid = kaynak_kimligi(s)
            if kid not in kaynak_var:
                kaynak_var.add(kid)
                bag.execute(insert(kaynaklar).values(
                    kaynak_id=kid, platform=s["platform"], sube_kodu=s.get("sube_kodu") or None,
                    ad=f"{s['marka_isletme']} ({s.get('sube_kodu') or s['platform']})",
                    sayfa_url=sayfa_adresi(s["kaynak_url"]) if s.get("kaynak_url") else None, aktif=1))

            yeni = _katalog_satiri_to_db(s)
            eski = db_urunler.get(s["urun_id"])
            if eski is None:
                bag.execute(insert(urunler).values(urun_id=s["urun_id"], eklenme_zamani=zaman,
                                                   guncellenme_zamani=zaman, **yeni))
                continue
            degisen = [a for a in _IZLENEN_ALANLAR if str(eski[a] if eski[a] is not None else "")
                       != str(yeni[a] if yeni[a] is not None else "")]
            # Sayısal alanlarda 1 ile 1.0 farkını değişiklik sayma
            degisen = [a for a in degisen if not (a in ("birim_miktar", "agirlik")
                                                  and Decimal(str(eski[a])) == yeni[a])]
            if degisen:
                for a in degisen:
                    bag.execute(insert(urun_tanim_degisiklikleri).values(
                        urun_id=s["urun_id"], alan=a, eski_deger=str(eski[a]), yeni_deger=str(yeni[a]), zaman=zaman))
                    if a == "birim_miktar":
                        mesajlar.append(f"{s['urun_id']}: birim_miktar {eski[a]} -> {yeni[a]} değişti. "
                                        "Bu bir ürün değişikliği; endeks bu noktada zincirlenmeli.")
                bag.execute(update(urunler).where(urunler.c.urun_id == s["urun_id"])
                            .values(guncellenme_zamani=zaman, **yeni))
            elif any((eski[a] or None) != (yeni[a] or None) for a in ("not_", "katalog_dosyasi")):
                # Yalnız not / dosya adı değişti: ürün tanımı değişikliği sayılmaz, sessizce güncellenir
                bag.execute(update(urunler).where(urunler.c.urun_id == s["urun_id"])
                            .values(not_=yeni["not_"], katalog_dosyasi=yeni["katalog_dosyasi"]))
        katalogdaki = {s["urun_id"] for s in katalog}
        for uid, r in db_urunler.items():
            if r["aktif"] == 1 and uid not in katalogdaki:
                mesajlar.append(f"{uid}: veritabanında var ama katalogda yok. Silmeyin; 'aktif=hayır' yapın.")
    return mesajlar


def baz_fiyatlari_yukle(motor: Engine, katalog: list[dict]) -> int:
    """Katalogdaki baz_fiyat_tl değerlerini 'baz' gözlemi olarak yükler.
    Her ürün için bir kez yüklenir; baz fiyat katalogda değiştirilirse
    eski baz 'gecersiz' yapılıp yenisi eklenir."""
    from .birimler import birim_fiyat, tl
    eklenen = 0
    with motor.begin() as bag:
        # Geçerli bütün baz gözlemleri bir kerede okunur (ürün başına sorgu yerine)
        bazlar = {}
        for r in bag.execute(select(fiyat_gozlemleri).where(
                (fiyat_gozlemleri.c.veri_kaynagi == "baz") & (fiyat_gozlemleri.c.gecersiz == 0))
                .order_by(fiyat_gozlemleri.c.gozlem_id)).mappings():
            bazlar.setdefault(r["urun_id"], r)
        for s in katalog:
            if not s.get("baz_fiyat_tl") or not s.get("baz_tarih"):
                continue
            fiyat = tl(s["baz_fiyat_tl"])
            mevcut = bazlar.get(s["urun_id"])
            ayni = (mevcut is not None and Decimal(str(mevcut["normal_fiyat"])) == fiyat
                    and mevcut["gozlem_tarihi"] == s["baz_tarih"] and mevcut["birim"] == s["birim_turu"]
                    and Decimal(str(mevcut["miktar"])) == Decimal(s["birim_miktar"]))
            if ayni:
                continue
            if mevcut:
                # Baz fiyat, tarih ya da ürünün birimi/miktarı katalogda düzeltildi:
                # eski baz silinmez, geçersiz yapılır; yenisi eklenir.
                bag.execute(update(fiyat_gozlemleri).where(fiyat_gozlemleri.c.gozlem_id == mevcut["gozlem_id"])
                            .values(gecersiz=1, notlar="katalogdaki baz fiyat/tarih/birim değişti"))
            bf, etiket = birim_fiyat(fiyat, s["birim_miktar"], s["birim_turu"])
            t = date.fromisoformat(s["baz_tarih"])
            bag.execute(insert(fiyat_gozlemleri).values(
                urun_id=s["urun_id"], gozlem_tarihi=s["baz_tarih"], donem=donem(t, s["cekim_sikligi"]),
                veri_kaynagi="baz", durum="gecerli", raf_fiyati=fiyat, normal_fiyat=fiyat, indirimli=0,
                miktar=Decimal(s["birim_miktar"]), birim=s["birim_turu"], miktar_kaynagi="katalog",
                birim_fiyat=bf, birim_fiyat_birimi=etiket, kaynak_url=s.get("kaynak_url") or None,
                notlar="katalogdaki baz fiyat (elle toplanan uygulama fiyatı)", kayit_zamani=simdi()))
            eklenen += 1
    return eklenen


def son_gecerli_gozlem(bag, urun_id: str):
    """Ürünün en son geçerli (endekse girebilir) gözlemi. Büyük fiyat değişimi
    kontrolü ve 'taşıma' için kullanılır."""
    sorgu = (select(fiyat_gozlemleri).where(
        (fiyat_gozlemleri.c.urun_id == urun_id) & (fiyat_gozlemleri.c.durum == "gecerli")
        & (fiyat_gozlemleri.c.gecersiz == 0) & (fiyat_gozlemleri.c.veri_kaynagi != "tasinmis"))
        .order_by(fiyat_gozlemleri.c.gozlem_tarihi.desc(), fiyat_gozlemleri.c.gozlem_id.desc()))
    return bag.execute(sorgu).mappings().first()
