# Adım 1 — Klasör yapısı, veritabanı şeması, yapılandırma biçimi

Bu belge onayınıza sunulan tasarımı anlatır. Onaydan sonra Adım 2'ye
(Yemeksepeti çekicisi) geçilecek.

## 1. Klasör yapısı

```
enflasyon_masasi/
├── config/                      ← Ekibin düzenlediği her şey burada
│   ├── ayarlar.yaml             ← genel ayarlar, kategori ağırlıkları, eşikler
│   ├── gruplar.csv              ← grup → alt kategori → anket kategorisi + grup ağırlıkları
│   └── katalog/                 ← ürün kataloğu (hepsi aynı sütun yapısında)
│       ├── yeme_icme.csv        ← sizin dosyanız, DEĞİŞTİRİLMEDEN kopyalandı (107 ürün)
│       ├── yeme_icme_manuel.csv ← simit, çay, su, ayran, yemekhane (örnek, pasif)
│       ├── market.csv           ← örnek: makarna ve yumurta, 4 mağaza ağırlıklı
│       ├── ulasim.csv           ← örnek: İstanbulkart, YHT
│       ├── barinma.csv          ← örnek: KYK yurt, elektrik
│       └── egitim_dijital_sosyal.csv
├── manuel_giris/
│   └── sablon.csv               ← ekiplerin elle fiyat gireceği şablon
├── enflasyon/                   ← Python kodu
│   ├── katalog.py               ← katalog okuma + kontrol (YAZILDI)
│   ├── veritabani.py            ← tablolar (SQLAlchemy), katalog→DB eşitleme   [Adım 2]
│   ├── birimler.py              ← TL/kg, TL/L, TL/adet dönüşümü                 [Adım 2]
│   ├── eslestirme.py            ← bulanık eşleştirme, sıcak/soğuk, gramaj, boy  [Adım 2]
│   ├── cekim.py                 ← çalıştırıcı: sayfaları grupla, adaptörü çağır  [Adım 2]
│   ├── kaynaklar/
│   │   ├── temel.py             ← ORTAK ARAYÜZ (YAZILDI)
│   │   ├── yemeksepeti.py       [Adım 2]
│   │   ├── trendyol_go.py, kofteci_yusuf.py, a101.py, migros.py, sok.py,
│   │   │   carrefoursa.py, manuel.py                                       [Adım 3]
│   ├── endeks.py                [Adım 4]
│   ├── raporlar.py              ← eksik veri raporu, uyarılar                 [Adım 3-5]
│   └── disa_aktar.py            ← CSV/Excel                                    [Adım 5]
├── pano/app.py                  ← Streamlit panosu                             [Adım 5]
├── db/schema.sql                ← şemanın okunabilir hali (YAZILDI)
├── veri/                        ← programın ürettiği her şey (git'e girmez)
│   ├── enflasyon.db
│   ├── ham/2026-11-23/yemeksepeti__mdh3.json
│   └── raporlar/
├── docs/YONTEM.md               ← endeks yönteminin kamuya açık anlatımı       [Adım 4]
├── testler/
└── requirements.txt
```

İlke: **`config/` ve `manuel_giris/` ekibin, `enflasyon/` kodun, `veri/` programın.**
Teknik olmayan biri yalnızca ilk ikisine dokunur.

## 2. Ürün hiyerarşisi (endeksin iskeleti)

```
GENEL
 └─ anket kategorisi (5)          ağırlık: ayarlar.yaml  ← anketten
     └─ alt kategori              ağırlık: ayarlar.yaml  (ör. yemek = dışarıda yeme + market)
         └─ grup                  ağırlık: gruplar.csv   (ör. Burger, Kahve, Makarna)
             └─ ürün (urun_id)    ağırlık: katalog 'agirlik' sütunu
```

- **Mağaza ağırlıkları (Kural 3)** en alttaki "ürün" düzeyindedir. Market
  için grup = "Makarna", ürünler = "A101'deki Marka X 500 g", "Migros'taki
  Marka X 500 g" … Her birinin `agirlik`'ı o mağazanın payıdır (0.4, 0.3, …).
  `katalog.py` her grubun aktif ürün ağırlık toplamının 1 olduğunu kontrol eder.
- **Tek istisna:** Gruptaki tüm ağırlıklar birbirine eşitse (sizin yeme-içme
  kataloğunuzdaki gibi hepsi `1`) bu "eşit ağırlık" anlamına gelir, hata verilmez.
  Böylece dosyanızı değiştirmek gerekmedi.
- Bir ürünün anket kategorisi hem katalogda hem `gruplar.csv`'de yazar; ikisi
  çelişirse kontrol hata verir. Sağlık için henüz grup yok; ürün eklendiğinde
  `gruplar.csv`'ye bir satır, kataloğa satırlar eklemek yeter.

## 3. Yapılandırma biçimi — neden CSV + YAML?

| Dosya | Biçim | Neden |
|---|---|---|
| Katalog, gruplar | **CSV** | 107+ satırlık tablo; Google Sheets / LibreOffice ile rahat düzenlenir. Sizin dosyanız zaten bu biçimde. |
| Ayarlar, kategori ağırlıkları | **YAML** | Az sayıda, iç içe ayar; açıklama satırı (`#`) yazılabiliyor. |

Katalog sütunları sizin dosyanızla aynıdır; yalnızca **isteğe bağlı** iki sütun ekledim:

- `site_urun_kodu`: marketlerde sitenin ürün kodu. Marketlerde ad ile arama
  yerine bununla eşleştireceğiz (aşağıda robots.txt bulgusuna bakın).
- `veri_girisi`: `otomatik` / `manuel`.

Ayrıca `birim_turu` değerleri: `porsiyon, adet, g, ml, kwh, m3`. Birim fiyat:
g → TL/kg, ml → TL/L, diğerleri olduğu gibi (TL/porsiyon, TL/adet, TL/kWh).

> ⚠️ **Excel uyarısı:** Türkçe Excel CSV'yi açarken ayırıcı olarak `;`
> bekler ve ondalık `,`'yi bozar. Katalogları **Google Sheets veya
> LibreOffice** ile düzenleyin, ya da Excel'de "Veri → Metinden" ile
> içe aktarın. Kaydettikten sonra `python -m enflasyon.katalog` çalıştırın.

## 4. Veritabanı şeması (özet — tamamı `db/schema.sql`)

| Tablo | Ne tutar |
|---|---|
| `kaynaklar` | Ziyaret edilecek her sayfa/şube (yeme-içmede 38 tane). "Sayfa başına bir istek" bu tablo üzerinden. |
| `urunler` | Katalogun veritabanı kopyası. urun_id asla silinmez. |
| `urun_tanim_degisiklikleri` | Katalogda bir alan değişirse eski/yeni değer + tarih. |
| `calismalar` | Her çekim çalıştırması (tür, kod sürümü). |
| `sayfa_cekimleri` | Her sayfa ziyareti: durum (`basarili/kapali/engellendi/sayfa_yok/hata`), yöntem (`api_json/sayfa_metni`), ham JSON dosyasının yolu. |
| `fiyat_gozlemleri` | Raf fiyatı, normal fiyat, indirimli mi, miktar, birim fiyat, **eşleşen ad, bölüm, eşleşme skoru, seçilen boy**, durum, veri kaynağı (`otomatik/manuel/baz/tasinmis`). |
| `uyarilar` | İnsanın bakması gerekenler: düşük skor, gramaj değişti, ürün değişti, büyük sıçrama… "Çözüldü" işaretlenebilir. |
| `endeks_degerleri` | Hesaplanan endeksler (yayımlanan rakam sonradan değişmesin diye saklanır). Adım 4'te kesinleşecek. |

Önemli kararlar:
- **Baz fiyatlar** (`baz_fiyat_tl`) `fiyat_gozlemleri`'ne `veri_kaynagi='baz'` ile girer.
- **Manuel girişler** de aynı tabloya, aynı sütunlarla girer; ek olarak `giren_kisi` ve `belge` (fotoğraf/PDF/bağlantı) zorunlu olacak.
- **Taşınmış fiyat** ayrı bir satırdır (`veri_kaynagi='tasinmis'`, `tasinan_gozlem_id` dolu); asıl eksik gözlem de `bulunamadi` durumuyla kayıtta kalır. Sessiz doldurma yok.
- Yanlış çıkan gözlem **silinmez**, `gecersiz=1` yapılır.
- Ürün düzeyi durumlar: `gecerli, kontrol_edilmeli, urun_degisti, bulunamadi, stokta_yok, kapali, engellendi, hata`. Endekse yalnızca `gecerli` (ve izin verilirse `tasinmis`) girer.

## 5. Adaptör arayüzü (`enflasyon/kaynaklar/temel.py`)

Her adaptör tek bir metot uygular: `sayfa_cek(sayfa) -> SayfaSonucu`. Sayfadaki
**tüm** ürünleri (ad, fiyat, üstü çizili fiyat, bölüm, boy seçenekleri)
döndürür; hangi öğenin katalogdaki hangi ürün olduğuna **ortak eşleştirme
modülü** karar verir. Bu sayede ham veri saklanır ve eşleştirme sonradan
siteye gitmeden yeniden çalıştırılabilir. Yeni kaynak = `kaynaklar/` altına
bir dosya + katalogda `platform` sütununa o ad.

## 6. Kataloğunuzda bulduklarım

Kontrol ettim: **107 ürün, 38 sayfa, tekrar eden urun_id yok** (yemeksepeti 98,
trendyol_go 7, resmi_site 2 — yazdığınızla aynı).

1. **Helvacı Ali** iki ürünün URL'sinde `#irmik-helvalari` var. Bu aynı sayfa;
   kod `#` kısmını atıp tek ziyarette çekecek. Sorun değil.
2. **Wafflela** adresi (`/restaurant/g61o/wafflela`) diğerleri gibi `-g61o` ile
   bitmiyor. Çalışıyor olabilir; tarayıcıda bir kez açıp bakmanızı öneririm.
3. **Aynı markanın farklı şubeleri:** Tchibo Cold Brew `jwcw`, diğer Tchibo
   ürünleri `d98q`; Caribou Iced Caramel High Rise `tsfp`, diğerleri `bf8r`;
   Komagene `o523` ve `sym3`; Popeyes `483205` ve `135940`. Muhtemelen ürün
   ana şubede yoktu; bilerek yapıldıysa sorun yok, sadece fazladan sayfa demek.
4. **`menu_adi` içinde menüde büyük ihtimalle geçmeyecek notlar var:**
   "Çiğ Köfte Dürüm (tek, ayransız)", "Çiğ Köfte (200 g, ayransız)",
   "Tek Köfte Burger Menü", "Burger Menü (Tek Köfte)". Bulanık eşleştirme
   bunları büyük ölçüde tolere eder, ama ilk test çekiminde gerçek menü
   adlarını görüp `menu_adi`'yi düzeltmenizi önereceğim.
5. **Baz fiyat uygulama fiyatı, çekim web fiyatı olacak.** Yemeksepeti'nde
   uygulama ile web fiyatı her zaman aynı olmayabilir. İlk çekimde iki fiyatı
   karşılaştırıp sistematik fark var mı raporlayacağım; varsa baz dönemi
   ilk web çekimi yapmayı öneririm (aksi halde ilk haftada sahte bir değişim görünür).
6. **Gramajlı ürünler** (6 tane): birim fiyatları TL/kg olarak hesaplanacak;
   menüdeki adda farklı bir gramaj görülürse `urun_degisti` işaretlenecek.

## 7. Siteler teknik/hukuki olarak çekilebilir mi? (robots.txt ön kontrolü)

| Site | robots.txt | Yorum |
|---|---|---|
| yemeksepeti.com | Restoran sayfaları serbest (`/restaurant/new` hariç) | Bot koruması olabilir → Adım 2'de 2-3 sayfayla deneyeceğiz. |
| tgoyemek.com | Genel `Disallow: /` ama `Allow: /restoranlar/:id*` açıkça var | Restoran sayfaları izinli kabul edilebilir. |
| kofteciyusuf.com.tr | robots.txt yok (404) | Kısıtlama yok. |
| migros.com.tr | `/arama` yasak, ürün sayfaları serbest | **Arama yapmayacağız**, katalogda doğrudan ürün sayfası URL'si olacak. |
| a101.com.tr | `/arama?` yasak | Aynı şekilde doğrudan ürün URL'si. |
| sokmarket.com.tr | `/arama` yasak | Aynı şekilde. |
| carrefoursa.com | robots.txt'nin kendisi bile **403** döndü | Güçlü bot koruması var. Otomatik çekim zor; manuel yedek planlamalıyız. |

Bu sadece robots.txt'dir; kullanım koşulları ve fiilî bot koruması
Adım 2-3'te her site için ayrıca değerlendirilecek. Kira ilanları için
seçenekleri Adım 3'te ayrıca sunacağım.

## 8. Endeks yöntemi hakkında ilk görüş (ayrıntısı Adım 4'te)

Grup içinde **Jevons (ağırlıklı geometrik ortalama)** önerinize katılıyorum;
TÜİK ve Eurostat da temel toplama düzeyinde bunu kullanır. İki ekleme öneriyorum:

- **Endeksi fiyat düzeyleri üzerinden değil, fiyat oranları (p_t / p_0)
  üzerinden kurmak.** Farklı markaların/restoranların birim fiyatlarının
  ortalaması (ör. "ortalama makarna TL/kg") bilgi amaçlı raporlanır, ama
  endeks her ürünün kendi fiyat değişiminden hesaplanır. Böylece ucuz/pahalı
  ürün karışımı değişince sahte enflasyon oluşmaz.
- **Ürün düşerse/eklenirse:** Pasif yapılan veya uzun süre bulunamayan ürünler
  için "eşleşmiş örneklem + zincirleme" (her dönem yalnızca iki dönemde de
  fiyatı olan ürünlerle değişim hesaplanıp zincirlenir). Jevons'un geometrik
  yapısı nedeniyle bu, sabit örneklemde doğrudan karşılaştırmayla aynı sonucu
  verir; ürün listesi değişince ise endeksi kırmaz.

Gruplar ve kategoriler arası: sabit ağırlıklı aritmetik (Laspeyres tipi).

## 9. Şu an çalıştırılamadı

Bu bilgisayarda Python yüklü değil (yalnızca macOS'in "geliştirici araçlarını
yükle" yönlendirmesi var). `enflasyon/katalog.py` yazıldı ama çalıştırılmadı;
yukarıdaki katalog kontrolleri komut satırı araçlarıyla yapıldı.
