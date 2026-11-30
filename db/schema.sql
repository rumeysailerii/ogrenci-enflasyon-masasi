-- =====================================================================
-- Öğrenci Enflasyon Masası — veritabanı şeması (taslak, Adım 1)
-- =====================================================================
-- SQLite ile çalışır; PostgreSQL'e geçişte değişmeden (ya da çok az
-- değişiklikle) çalışsın diye yalnızca iki veritabanında da ortak olan
-- tipler kullanıldı:
--   * Tarih/saat alanları ISO 8601 metni ('2026-11-23T14:05:00+03:00').
--   * Para alanları NUMERIC(12,2) (SQLite bunu sayı olarak saklar).
--   * Evet/hayır alanları INTEGER 0/1 (PostgreSQL'de BOOLEAN'a çevrilebilir).
-- Kodda tablolar SQLAlchemy Core ile tanımlanacak; bu dosya okunabilir
-- referanstır. Veritabanını değiştirmek = ayarlar.yaml'daki adresi değiştirmek.
-- =====================================================================


-- ---------------------------------------------------------------------
-- 1) KAYNAKLAR: Fiyatın çekildiği tek bir sayfa / şube / mağaza.
--    "Sayfa başına bir istek" kuralı bu tablo üzerinden uygulanır:
--    aynı kaynaktaki tüm ürünler tek ziyarette çekilir.
--    Örnek: yemeksepeti + mdh3 (Burger King şubesi), a101 (A101 online).
-- ---------------------------------------------------------------------
CREATE TABLE kaynaklar (
    kaynak_id      TEXT PRIMARY KEY,   -- ör. 'yemeksepeti__mdh3', 'trendyol_go__430662', 'manuel'
    platform       TEXT NOT NULL,      -- adaptör adı: yemeksepeti, trendyol_go, resmi_site, a101, migros, manuel ...
    sube_kodu      TEXT,               -- URL'deki şube kodu (varsa)
    ad             TEXT,               -- ör. 'Burger King (mdh3)'
    sayfa_url      TEXT,               -- '#...' kısmı atılmış, normalize edilmiş adres
    aktif          INTEGER NOT NULL DEFAULT 1
);


-- ---------------------------------------------------------------------
-- 2) ÜRÜNLER: Katalogdaki her satır = sabit tanımlı tek bir ürün.
--    Katalog CSV dosyaları "asıl kaynaktır"; her çalıştırmada bu tabloya
--    eşitlenir. urun_id ASLA değişmez ve ASLA silinmez (pasif yapılır).
-- ---------------------------------------------------------------------
CREATE TABLE urunler (
    urun_id          TEXT PRIMARY KEY,    -- 'marka__urun' (ör. burger_king__benim_ikilim)
    kaynak_id        TEXT NOT NULL REFERENCES kaynaklar(kaynak_id),
    anket_kategorisi TEXT NOT NULL,       -- kirtasiye | ulasim | barinma | yemek | sosyal_yasam (saglik 2026-12-02 kaldırıldı)
    grup             TEXT NOT NULL,       -- endeksin en alt toplama düzeyi (gruplar.csv'de tanımlı)
    marka_isletme    TEXT NOT NULL,
    urun             TEXT NOT NULL,       -- bizim listemizdeki ad
    menu_adi         TEXT,                -- sitede aranacak ad(lar), ' | ' ile ayrılmış
    site_urun_kodu   TEXT,                -- marketlerde sitedeki ürün kodu/SKU (eşleştirme bununla yapılır)
    birim_turu       TEXT NOT NULL,       -- porsiyon | adet | g | ml
    birim_miktar     NUMERIC NOT NULL,    -- paket büyüklüğü (ör. 500 g, 1000 ml, 30 adet)
    sicaklik         TEXT,                -- sicak | soguk | NULL
    boy              TEXT,                -- kahve boyu (ör. 'Tall'); sabit tutulur
    agirlik          NUMERIC NOT NULL DEFAULT 1,  -- grup içi ağırlık (mağaza ağırlığı burada)
    cekim_sikligi    TEXT NOT NULL,       -- haftalik | aylik
    veri_girisi      TEXT NOT NULL DEFAULT 'otomatik',  -- otomatik | manuel
    aktif            INTEGER NOT NULL DEFAULT 1,
    katalog_dosyasi  TEXT,                -- hangi CSV'den geldiği
    not_             TEXT,
    eklenme_zamani   TEXT NOT NULL,
    guncellenme_zamani TEXT NOT NULL
);

-- Katalogda bir ürünün tanımı değiştiğinde (ör. birim_miktar 100 -> 90)
-- eski ve yeni değer burada saklanır. Yöntemi savunurken "ne zaman neyi
-- değiştirdik" sorusunun cevabı bu tablodur.
CREATE TABLE urun_tanim_degisiklikleri (
    degisiklik_id  INTEGER PRIMARY KEY,
    urun_id        TEXT NOT NULL REFERENCES urunler(urun_id),
    alan           TEXT NOT NULL,       -- değişen sütun adı
    eski_deger     TEXT,
    yeni_deger     TEXT,
    zaman          TEXT NOT NULL
);


-- ---------------------------------------------------------------------
-- 3) ÇEKİM ÇALIŞMALARI: Her "python -m enflasyon cek ..." çağrısı bir satır.
-- ---------------------------------------------------------------------
CREATE TABLE calismalar (
    calisma_id     INTEGER PRIMARY KEY,
    baslangic      TEXT NOT NULL,
    bitis          TEXT,
    tur            TEXT NOT NULL,       -- haftalik | aylik | test | yeniden_isleme | manuel_yukleme | baz_yukleme
    kod_surumu     TEXT,                -- git commit kısaltması (hangi kodla üretildi?)
    ayarlar_ozeti  TEXT,                -- eşik değerleri vb. JSON olarak
    notlar         TEXT
);


-- ---------------------------------------------------------------------
-- 4) SAYFA ÇEKİMLERİ: Bir çalışmada bir kaynağa yapılan tek ziyaret.
--    Restoran kapalıysa / bot koruması devreye girdiyse bu, ürün düzeyinden
--    önce burada kaydedilir.
-- ---------------------------------------------------------------------
CREATE TABLE sayfa_cekimleri (
    cekim_id       INTEGER PRIMARY KEY,
    calisma_id     INTEGER NOT NULL REFERENCES calismalar(calisma_id),
    kaynak_id      TEXT NOT NULL REFERENCES kaynaklar(kaynak_id),
    zaman          TEXT NOT NULL,
    durum          TEXT NOT NULL,       -- basarili | kapali | engellendi | sayfa_yok | hata
    yontem         TEXT,                -- api_json | sayfa_metni | statik_html
    http_kodu      INTEGER,
    menu_oge_sayisi INTEGER,            -- sayfada bulunan toplam ürün sayısı
    ham_dosya      TEXT,                -- veri/ham/2026-11-23/yemeksepeti__mdh3.json
    hata_mesaji    TEXT
);


-- ---------------------------------------------------------------------
-- 5) FİYAT GÖZLEMLERİ: Sistemin kalbi. Bir ürünün bir tarihteki fiyatı.
--    Otomatik çekim, manuel giriş, baz fiyat ve "taşınmış" fiyat aynı
--    tabloya aynı biçimde girer; veri_kaynagi sütunu farkı gösterir.
-- ---------------------------------------------------------------------
CREATE TABLE fiyat_gozlemleri (
    gozlem_id        INTEGER PRIMARY KEY,
    urun_id          TEXT NOT NULL REFERENCES urunler(urun_id),
    cekim_id         INTEGER REFERENCES sayfa_cekimleri(cekim_id),  -- manuel/baz için boş
    gozlem_tarihi    TEXT NOT NULL,     -- fiyatın geçerli olduğu gün (YYYY-MM-DD)
    donem            TEXT NOT NULL,     -- haftalık: '2026-W48', aylık: '2026-11'
    veri_kaynagi     TEXT NOT NULL,     -- otomatik | manuel | baz | tasinmis
    durum            TEXT NOT NULL,
        -- gecerli          : fiyat bulundu, endekse girebilir
        -- kontrol_edilmeli : eşleşme skoru düşük / büyük fiyat sıçraması
        -- urun_degisti     : gramaj/boy/ad değişti -> fiyat değişimi SAYILMAZ
        -- bulunamadi       : sayfa açıldı ama ürün menüde yok
        -- stokta_yok       : ürün var ama satışta değil
        -- kapali           : restoran siparişe kapalı / menü gizli
        -- engellendi       : bot koruması, captcha, 403
        -- hata             : beklenmeyen hata (ayrıntı loglarda)

    -- Fiyatlar (TL)
    raf_fiyati       NUMERIC(12,2),     -- ekranda ödenecek fiyat (indirimliyse indirimli fiyat)
    normal_fiyat     NUMERIC(12,2),     -- indirimsiz fiyat (üstü çizili fiyat varsa o)
    indirimli        INTEGER NOT NULL DEFAULT 0,

    -- Miktar ve birim fiyat (Kural 1: birim fiyat esas)
    miktar           NUMERIC,           -- gözlenen paket miktarı (sayfadan okunabildiyse)
    birim            TEXT,              -- g | ml | adet | porsiyon
    miktar_kaynagi   TEXT,              -- sayfa | katalog  (sayfadan okunamadıysa katalogdaki değer)
    birim_fiyat      NUMERIC(14,4),     -- normal_fiyat'tan hesaplanır
    birim_fiyat_birimi TEXT,            -- TL/kg | TL/L | TL/adet | TL/porsiyon
    indirimli_birim_fiyat NUMERIC(14,4),-- raf_fiyati'ndan; kampanya raporu için

    -- Eşleştirme kanıtı (sonradan yeniden işlenebilsin diye)
    bulunan_ad       TEXT,              -- menüde/sitede eşleşen ad
    bulunan_bolum    TEXT,              -- menü bölüm başlığı (ör. 'Soğuk Kahveler')
    eslesme_skoru    NUMERIC,           -- 0-100
    secilen_secenek  TEXT,              -- ör. 'Tall', 'Orta'
    kaynak_url       TEXT,

    -- Taşıma (eksik veri) ve manuel giriş bilgisi
    tasinan_gozlem_id INTEGER REFERENCES fiyat_gozlemleri(gozlem_id),
    giren_kisi       TEXT,              -- manuel girişte ekip üyesinin adı/rumuzu
    belge            TEXT,              -- manuel girişte kanıt: PDF/fotoğraf dosya adı ya da bağlantı
    gecersiz         INTEGER NOT NULL DEFAULT 0,  -- yanlış çıkarsa silinmez, geçersiz işaretlenir
    notlar           TEXT,
    kayit_zamani     TEXT NOT NULL
);
CREATE INDEX ix_gozlem_urun_donem ON fiyat_gozlemleri(urun_id, donem);
CREATE INDEX ix_gozlem_durum ON fiyat_gozlemleri(durum);


-- ---------------------------------------------------------------------
-- 6) UYARILAR: İnsan gözüyle bakılması gerekenler (Kural 2: "bana bildir").
--    Haftalık rapor ve panodaki "kontrol listesi" buradan beslenir.
-- ---------------------------------------------------------------------
CREATE TABLE uyarilar (
    uyari_id       INTEGER PRIMARY KEY,
    urun_id        TEXT REFERENCES urunler(urun_id),
    gozlem_id      INTEGER REFERENCES fiyat_gozlemleri(gozlem_id),
    cekim_id       INTEGER REFERENCES sayfa_cekimleri(cekim_id),
    tur            TEXT NOT NULL,
        -- dusuk_eslesme | gramaj_degisti | urun_degisti | buyuk_fiyat_degisimi
        -- bulunamadi | kapali | engellendi | secenek_belirsiz | katalog_hatasi
    mesaj          TEXT NOT NULL,
    olusturma      TEXT NOT NULL,
    cozuldu        INTEGER NOT NULL DEFAULT 0,
    cozum_notu     TEXT,
    cozen_kisi     TEXT
);


-- ---------------------------------------------------------------------
-- 7) ENDEKS DEĞERLERİ: Adım 4'te kesinleşecek. Hesaplanan endeksler
--    burada saklanır ki yayımlanan rakam sonradan değişmesin.
-- ---------------------------------------------------------------------
CREATE TABLE endeks_degerleri (
    hesaplama_id   INTEGER NOT NULL,    -- aynı anda hesaplanan bir set
    il             TEXT NOT NULL,       -- istanbul | ankara | izmir | tum (= illerin birlikte serisi)
    seviye         TEXT NOT NULL,       -- urun | grup | alt_kategori | anket_kategorisi | genel
    kod            TEXT NOT NULL,       -- ör. 'Kahve', 'yemek', 'GENEL'
    donem          TEXT NOT NULL,
    endeks         NUMERIC(12,4),       -- baz dönem = 100
    gozlem_sayisi  INTEGER,             -- hesaba giren ürün sayısı
    tasinan_sayisi INTEGER,             -- bunlardan kaçı taşınmış fiyat
    hesaplama_zamani TEXT NOT NULL,
    yontem_surumu  TEXT,
    durum          TEXT,                -- baz | hesaplandi | yerine_konan | yeni
    PRIMARY KEY (hesaplama_id, il, seviye, kod, donem)
);
