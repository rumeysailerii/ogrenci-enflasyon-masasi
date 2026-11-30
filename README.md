# Öğrenci Enflasyon Masası

Üniversite öğrencilerinin yaşadığı fiyat artışını ölçmek için öğrencilerin sık
aldığı ürünlerin fiyatlarını her hafta toplayan, saklayan ve bir **fiyat
endeksi** hesaplayan yazılım.

- Restoran ve kafe menüleri (Yemeksepeti, Trendyol Go, işletmelerin kendi siteleri)
  ile market ürünleri (Migros, ŞOK) **otomatik** çekilir.
- Otomatik çekilemeyenler (BİM, A101, CarrefourSA, kantin, KYK, İstanbulkart,
  tarifeler…) ekip tarafından **yönetim ekranından** girilir.
- Endeks **İstanbul, Ankara ve İzmir için ayrı ayrı** hesaplanır; ayrıca illerin
  birlikte serisi yayımlanır. Ekrandaki her sayfada il seçilebilir.
- **İnternet sitesi** (Vercel, ücretsiz): herkese açık sonuçlar ve şifreli yönetici paneli (fiyat ve ürün
  girişi tek tek ya da Excel ile, yayımlama). Kurulum: [docs/VERCEL.md](docs/VERCEL.md).
- Endeks yöntemi, kamuya açıklanabilecek biçimde [docs/YONTEM.md](docs/YONTEM.md)
  dosyasında anlatılır.

---

## İçindekiler
1. [Klasör yapısı](#1-klasör-yapısı)
2. [Kurulum](#2-kurulum)
3. [Her hafta ne olur?](#3-her-hafta-ne-olur)
4. [Otomatik zamanlama](#4-otomatik-zamanlama) · [Supabase](#4b-supabase-ortak-veritabanı)
5. [Ekran: sonuçlar ve yönetici bölümü](#5-ekran-sonuçlar-herkese-açık-yönetici-bölümü-şifreli)
6. [Ekibin yaptığı işler](#6-ekibin-yaptığı-işler)
7. [Komutlar](#7-komutlar)
8. [Yeni bir veri kaynağı eklemek](#8-yeni-bir-veri-kaynağı-eklemek)
9. [Endeksi nasıl hesaplıyoruz?](#9-endeksi-nasıl-hesaplıyoruz-özet)
10. [Veri kaynakları ve hukuki notlar](#10-veri-kaynakları-ve-hukuki-notlar)
11. [Sık karşılaşılan durumlar](#11-sık-karşılaşılan-durumlar)
12. [Açık işler](#12-açık-işler)

---

## 1. Klasör yapısı

```
enflasyon_masasi/
├── config/                 ← EKİBİN DÜZENLEDİĞİ dosyalar (yönetim ekranından da düzenlenir)
│   ├── ayarlar.yaml        genel ayarlar, iller ve il ağırlıkları, kategori ağırlıkları, endeks ve çekim ayarları
│   ├── gruplar.csv         ürün grupları → alt kategori → anket kategorisi, grup ağırlıkları
│   ├── magaza_agirliklari.csv   market gruplarında BİM/A101/ŞOK/Migros/CarrefourSA payları
│   └── katalog/            izlenen ürünler (her satır sabit tanımlı tek bir ürün)
├── manuel_giris/sablon.csv toplu manuel giriş şablonu
├── enflasyon/              PROGRAM KODU
│   ├── kaynaklar/          her veri kaynağı için bir "adaptör" (yemeksepeti.py, migros.py …)
│   ├── cekim.py            çekim akışı (kibar tempo, ham veri kaydı, eşleştirme)
│   ├── eslestirme.py       menüdeki adı katalogla eşleştirme, gramaj ve sıcak/soğuk kontrolü
│   ├── endeks.py           endeks hesabı (Jevons + Laspeyres)
│   ├── agirliklar.py       ürün ağırlıkları ve kapsama
│   ├── raporlar.py         eksik veri raporu
│   ├── disa_aktar.py       Excel dışa aktarımı
│   ├── haftalik.py         haftalık iş (çekim → endeks → rapor → Excel)
│   ├── yonetim.py          yönetim ekranının arkasındaki işlemler
│   ├── yetki.py            yönetici şifresi (yalnızca özeti saklanır)
│   └── veritabani.py       tablolar (SQLite; PostgreSQL'e geçmeye hazır)
├── web/                    İNTERNET SİTESİ (Vercel): sonuçlar + şifreli yönetici paneli (docs/VERCEL.md)
├── api/index.py            Vercel giriş noktası (vercel.json bütün adresleri buraya yönlendirir)
├── pano/                   bilgisayardaki Streamlit panosu
│   ├── app.py              ekran: menü ve yönetici girişi (buradan çalıştırılır)
│   ├── okur.py             Sonuçlar sayfaları (salt okunur, yayımlanan endeks)
│   ├── yonetici.py         Yönetici sayfaları (yalnız şifreyle giriş yapılınca)
│   └── ortak.py            ortak grafik/okuma kodu
├── zamanlama/              haftalık işi otomatik çalıştırma betikleri
├── testler/                otomatik testler (siteye gitmeden çalışır)
├── docs/                   yöntem notu, tasarım, TÜBİTAK izin talebi taslağı
├── db/schema.sql           veritabanı şemasının okunabilir hali
└── veri/                   PROGRAMIN ÜRETTİĞİ her şey
    ├── enflasyon.db        veritabanı
    ├── ham/<tarih>/        her çekimde sayfada bulunan bütün ürünler (JSON)
    ├── belgeler/<tarih>/   manuel girişlerin kanıt fotoğrafları/PDF'leri
    ├── raporlar/           endeks CSV'leri, eksik veri raporları, Excel dosyaları
    └── loglar/             çalışma kayıtları
```

**Kural:** `config/` ekibin, `enflasyon/` kodun, `veri/` programın. `veri/`
klasörünü silmeyin ve düzenli yedekleyin (en azından `enflasyon.db` ve `belgeler/`).

---

## 2. Kurulum

macOS için anlatılmıştır; Windows ve Linux'ta komutlar benzerdir.

**1) Python araç kutusu (uv).** Bilgisayarda Python yoksa en kolay yol `uv`:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

**2) Proje ortamı.** Proje klasöründe (`enflasyon_masasi/`):

```bash
uv venv --python 3.12 .venv
```

```bash
uv pip install --python .venv/bin/python -r requirements-yerel.txt
```

**3) Kontrol.** Katalog ve ayarlar tutarlı mı, testler geçiyor mu?

```bash
.venv/bin/python -m enflasyon kontrol
```

```bash
.venv/bin/python -m pytest testler -q
```

> Proje klasörünü başka bir yere taşırsanız `.venv` klasörünü silip 2. adımı
> yeniden yapın (sanal ortam eski klasörün yolunu içerir).

**İsteğe bağlı:** Bir site yapısını değiştirir de gömülü veri bulunamazsa program
gerçek tarayıcıyla (Playwright) dener. Bunun için bir kez:

```bash
.venv/bin/playwright install chromium
```

---

## 3. Her hafta ne olur?

Tek komut her şeyi sırayla yapar:

```bash
.venv/bin/python -m enflasyon haftalik
```

1. **Haftalık çekim** — bütün otomatik kaynaklardan fiyatlar çekilir. Her siteye
   45–90 saniyede bir istek gider; siteler paralel ilerler. Toplam ~40 dakika.
   Bir site bot korumasıyla engellerse o sitenin kalanı o hafta atlanır (zorlanmaz).
2. **Aylık çekim** — aylık izlenen otomatik ürün varsa ve bu ay yapılmadıysa.
3. **Endeks** hesaplanır ve numaralanarak kaydedilir.
4. **Eksik veri raporu** yazılır (`veri/raporlar/eksik_veri_<hafta>.csv`):
   fiyatı gelmeyen ürünler ve nedenleri, gönüllülerin girmesi gereken fiyatlar.
5. **Excel** dosyası oluşturulur (`veri/raporlar/enflasyon_masasi_<hafta>.xlsx`).

Çıktı ayrıca `veri/loglar/` altına yazılır. Bir adım hata verirse diğerleri yine
çalışır; sonda özet basılır.

**Ne zaman çalıştırmalı?** Hafta içi **gündüz** (ör. salı 11:00). Gece
çalıştırılırsa marketlerde birçok ürün "stokta yok", restoranlar "kapalı" görünür
ve bu ürünler o hafta endekse giremez.

**Deneme için:** `--test` ile çalıştırılan çekimler "test" olarak işaretlenir ve
yayımlanan endekse girmez.

---

## 4. Otomatik zamanlama

**Önerimiz: ekipten birinin sürekli açık duran bilgisayarında macOS `launchd`.**

| Seçenek | Uygun mu? | Neden |
|---|---|---|
| **launchd (macOS) / cron (Linux)** | ✅ Önerilen | Ev/okul internetinden çalışır; bilgisayar o saatte uykudaysa launchd uyanınca çalıştırır. |
| GitHub Actions | ❌ | Bulut sunucularının IP adresleri Yemeksepeti'nin bot koruması tarafından büyük olasılıkla engellenir. |
| APScheduler | ➖ | Programın sürekli açık kalmasını gerektirir; launchd/cron daha basit ve dayanıklı. |

**Kurmak (macOS):** her salı 11:00 için:

```bash
bash zamanlama/kur_macos.sh
```

Gün ve saati değiştirmek için (0=Pazar … 2=Salı … 6=Cumartesi):

```bash
GUN=3 SAAT=12 bash zamanlama/kur_macos.sh
```

Kaldırmak için:

```bash
bash zamanlama/kur_macos.sh kaldir
```

**Linux / cron** (her salı 11:00), `crontab -e` ile şu satırı ekleyin
(yolu kendi klasörünüze göre düzeltin):

```
0 11 * * 2 /bin/bash "/yol/enflasyon_masasi/zamanlama/haftalik_calistir.sh"
```

---

## 4b. Supabase (ortak veritabanı)

Varsayılan olarak veriler bilgisayardaki `veri/enflasyon.db` (SQLite) dosyasında
tutulur. Ekipte birden fazla kişi aynı veriye bağlanacaksa veritabanı
**Supabase**'teki PostgreSQL'e taşınır. Kod değişmez; yalnızca adres değişir.

**1) Supabase projesi.** supabase.com'da proje oluşturun (bölge: Frankfurt/eu-central
önerilir). Veritabanı şifresini bir şifre yöneticisinde saklayın.

**2) Bağlantı adresi.** Project → **Connect** → **Session pooler** adresini kopyalayın.
Proje klasöründe `.env.ornek` dosyasının kopyasını `.env` adıyla oluşturun ve adresi
yazın (`[YOUR-PASSWORD]` yerine şifreniz):

```
ENFLASYON_DB_ADRES=postgresql://postgres.PROJE_KODU:SIFRE@aws-0-BOLGE.pooler.supabase.com:5432/postgres
```

`.env` dosyası git'e **girmez**. Şifreyi koda, `ayarlar.yaml`'a, sohbete ya da
mesajlara yazmayın.

**3) Bağlantıyı deneyin.** Tablolar ilk bağlantıda otomatik oluşturulur:

```bash
.venv/bin/python -m enflasyon veritabani-durum
```

**4) Mevcut verileri taşıyın** (yerel SQLite → Supabase, bir kez):

```bash
.venv/bin/python -m enflasyon veritabani-tasi
```

Bundan sonra çekim, endeks ve ekran Supabase'i kullanır. Ekranın sol üstünde hangi
veritabanına bağlı olduğu yazar. `.env` satırının başına `#` koyarsanız yeniden yerel
SQLite'a dönülür.

**Güvenlik:** Program Supabase'de bütün tablolarda **Row Level Security**'yi açar ve
hiçbir erişim kuralı tanımlamaz. Böylece Supabase'in herkese açık `anon` anahtarıyla
REST API üzerinden tablolara erişilemez. Program, tabloların sahibi olan veritabanı
kullanıcısıyla doğrudan bağlandığı için etkilenmez.

**Bilinmesi gerekenler:**
- Ham sayfa kayıtları (`veri/ham/`) ve manuel giriş kanıtları (`veri/belgeler/`)
  hâlâ çekimi yapan bilgisayarda durur; düzenli yedekleyin.
- Ücretsiz Supabase projeleri bir hafta hiç kullanılmazsa duraklatılır; haftalık
  çekim düzenli çalıştığı sürece sorun olmaz. Duraklarsa Supabase panelinden
  "Restore" ile açılır.

---

## 5. Ekran: sonuçlar herkese açık, yönetici bölümü şifreli

Tek ekran, tek adres:

```bash
.venv/bin/streamlit run pano/app.py --server.port 8501 --client.toolbarMode viewer
```

Tarayıcıda **http://localhost:8501** açılır. Menüde iki bölüm vardır:

| Bölüm | Kim | Ne yapar |
|---|---|---|
| **Sonuçlar** | herkes | **Salt okunur.** Yalnızca yayımlanan (kaydedilmiş) son hesaplamayı gösterir. Veri girişi, ayar, yeniden hesaplama yoktur. |
| **Yönetici** | ekip | **Şifre ister.** Giriş yapılınca menüye yönetici sayfaları eklenir; her yönetici sayfasının üstünde turuncu **"Yönetici paneli"** şeridi vardır. Giriş yapılmadan bu sayfalar menüde de adres çubuğunda da yoktur. Sol üstte **Çıkış yap**. |

### Yönetici şifresi

İlk kez (ve değiştirmek için) proje klasöründe çalıştırın. Şifre ekranda görünmez;
`.env` dosyasına yalnızca **özeti** yazılır (şifrenin kendisi hiçbir yerde saklanmaz):

```bash
.venv/bin/python -m enflasyon yonetici-sifresi
```

Şifreyi ekipte güvenli bir yoldan paylaşın (mesajlaşma grubuna düz metin yazmayın).

### Sonuçlar bölümü neden güvenli?

- Veritabanına **salt okunur** bağlanır: PostgreSQL oturumu "READ ONLY" açılır, SQLite
  dosyası salt okunur açılır. Kodda bir hata olsa bile yazma denemesini veritabanı reddeder.
- Yalnızca **yayımlanan** hesaplamayı okur (test çekimleri ve liste fiyatı yan serisi hariç).
  Gönüllü adları, kanıt fotoğrafları, kaydedilmemiş fiyatlar görünmez.
- **İnternete açarken** (ör. Streamlit Community Cloud) o kopyada `ENFLASYON_YONETICI_KAPALI=1`
  yapın: yönetici bölümü hiç görünmez. `ENFLASYON_OKUR_DB_ADRES` ile yalnızca SELECT yetkisi olan
  ayrı bir veritabanı kullanıcısı verin. Şifre kilidi, ekranın yanlışlıkla açılmasına karşı basit
  bir korumadır; yönetici bölümünü internete açmak için yeterli değildir.
  Adım adım kurulum: [docs/YAYIN.md](docs/YAYIN.md) (salt okunur kullanıcı: `db/okur_kullanici.sql`).

### Sonuçlar sayfaları (herkes)

| Sayfa | İçerik |
|---|---|
| 📈 Genel bakış | Genel endeks, haftalık ve aylık değişim, kategori grafiği, bu haftanın kategori tablosu. |
| 📊 Kategoriler ve gruplar | Seçilen kategorinin alt kategorileri ve grupları (grafik + tablo). |
| 🗓️ Aylık değişim | Aylık ortalama endeks, aylık ve yıllık değişim. |
| 📐 Yöntem | Endeksin sade dille anlatımı ve veri kaynakları. |
| ⬇️ Veriyi indir | Yayımlanan hesaplamanın haftalık ve aylık CSV'si (hesaplama numarasıyla). |

### Yönetici sayfaları (şifreyle)

**Yönetici · Sonuçlar**

| Sayfa | İçerik |
|---|---|
| 🧮 Canlı endeks | Kaydedilmemiş fiyatlarla anlık hesap; yayımlananla karşılaştırma. |
| 🏷️ Gruplar ve ürün fiyatları | Seçilen grubun endeksi, mağaza ağırlıklı ortalama birim fiyatı (TL/kg …) ve ürün tablosu. |
| 🔥 En çok artanlar | Son hafta / son 4 hafta / bazdan beri en çok artan ve düşen ürünler. |
| 🧩 Eksik veri | Haftanın eksik fiyatları ve nedenleri; "yalnız manuel girilecekler" listesi; son çekimler. |
| 📤 Hesapla ve yayımla | Endeksi hesaplayıp kaydetme (= **yayımlama**: Sonuçlar bölümü bunu gösterir), Excel, önceki hesaplamalar. |

**Yönetici · Veri**

| Sayfa | İçerik |
|---|---|
| ✍️ Manuel fiyat girişi | Tek tek ya da CSV ile fiyat girişi. **Giren kişi ve kanıt (fotoğraf/PDF/bağlantı) zorunlu.** |
| 🔍 Onay bekleyenler | Menüde adı değişen ya da belirsiz eşleşmeler; tek tıkla onay. |
| 🏪 Mağaza ağırlıkları | Market payları tablosu (%) ve kapsama; market dışı gruplarda ürün ağırlıkları. |
| ⚖️ Kategori ağırlıkları | Anket kategorileri ve alt kategoriler. |
| 📦 Ürünler | Katalogda arama, yeni ürün ekleme, aktif/pasif yapma. |

Ekrandan yapılan her değişiklik kaydedilmeden önce kontrol edilir; katalog
kontrolü hata verirse değişiklik geri alınır.

---

## 6. Ekibin yaptığı işler

**Her hafta (gönüllüler):**
1. Ekranda **🧩 Eksik veri → "Yalnız manuel girilecekler"** listesine bakın.
2. BİM, A101, CarrefourSA ve diğer manuel ürünlerin fiyatını rafta ya da
   sitesinde görün; **✍️ Manuel fiyat girişi** sayfasından girin. Kanıt olarak
   fotoğraf ya da sayfa bağlantısı ekleyin.
3. Raf etiketinde üstü çizili fiyat varsa ikisini de girin (indirimli fiyat
   "ödenen", üstü çizili "liste" fiyatı).
4. **Ürün katalogdakinden farklıysa (marka, gramaj) fiyatı girmeyin**; ürünü
   tanımlayan kişiye bildirin. Yapay zekâ ya da başka bir araçla toplanan
   fiyatlar manuel giriş olarak kullanılmaz.

**Her hafta (sorumlu):**
1. **🔍 Onay bekleyenler** sayfasındaki eşleşmeleri kontrol edip onaylayın.
2. Gerekirse **📤 Hesapla ve dışa aktar → Endeksi hesapla ve kaydet**.

**İller:** Katalogdaki her ürünün `il` sütunu doldurulmalıdır: `istanbul`, `ankara`,
`izmir` ya da her ilde aynı fiyatla satılan ürünler (Spotify, Netflix …) için `tum`.
Boş bırakılırsa `kontrol` hata verir. Aynı zincirin aynı ürünü başka ilde de izlenecekse
ayrı satır (ayrı `urun_id`, ör. `migros__pinar_sut_1_l_ankara`) açılır; ekrandan eklenen
ürünlerde kimliğin sonuna il kendiliğinden eklenir. "Tüm iller" serisindeki il payları
`ayarlar.yaml → iller` altındadır (şimdilik eşit, yer tutucu).

**Ürün listesi değişince:** Ürünler **silinmez, pasif yapılır** (geçmişi korunur).
Şube ya da marka değiştiyse eski satır pasif yapılır, yeni ürün yeni bir kimlikle
eklenir (bkz. YONTEM.md bölüm 4).

**CSV'leri elle düzenlerken:** Google Sheets ya da LibreOffice kullanın (Türkçe
Excel ayırıcıyı `;` yapıp ondalıkları bozabilir). Düzenledikten sonra
`.venv/bin/python -m enflasyon kontrol` çalıştırın.

---

## 7. Komutlar

Hepsi proje klasöründe `.venv/bin/python -m enflasyon <komut>` biçimindedir.

| Komut | Ne yapar |
|---|---|
| `kontrol` | Katalog ve ayarları kontrol eder (ağırlık toplamları, eksik alanlar…). |
| `haftalik [--test]` | Haftalık işin tamamı (bkz. bölüm 3). |
| `cek --platform yemeksepeti [--sadece mdh3 aqfc] [--tur test]` | Yalnız belirli kaynakları çeker. |
| `endeks [--liste-fiyati] [--test-dahil] [--kaydetme]` | Endeksi hesaplar (ve kaydeder). |
| `eksik-veri [--hafta 2026-W49]` | Eksik veri raporunu yazar. |
| `disa-aktar` | Excel dosyası oluşturur. |
| `yeniden-isle veri/ham/<tarih>/*.json` | Kaydedilmiş ham sayfaları siteye gitmeden yeniden eşleştirir. |
| `onay-listesi` / `onayla <dosya>` | Onay listesini CSV olarak üretir / işler (ekrandaki sayfanın komut hali). |
| `veritabani-durum` | Bağlı veritabanını (şifresi gizli) ve tablo satır sayılarını gösterir. |
| `veritabani-tasi [--uzerine]` | Yerel SQLite verisini Supabase'e kopyalar. |

---

## 8. Yeni bir veri kaynağı eklemek

1. `enflasyon/kaynaklar/` altına yeni bir dosya açın (örnek olarak
   `trendyol_go.py` ya da `sok.py` dosyasına bakın).
2. `KaynakAdapter` sınıfından türeyen bir sınıf yazın; `platform = "yeni_kaynak"`
   adını verin ve `sayfa_cek` metodunda sayfadaki **bütün ürünleri**
   (`MenuOgesi`) döndürün. Hangi ürünün katalogdaki hangi ürün olduğuna
   adaptör değil ortak eşleştirme modülü karar verir.
3. Katalogda o ürünlerin `platform` sütununa aynı adı yazın.
4. Bir sayfayı kaydedip `testler/` altına çevrimdışı bir test ekleyin.

Başka hiçbir dosyaya dokunmanız gerekmez; adaptörler otomatik bulunur.
Bir işletmenin kendi sitesi için `resmi_site.py` dosyasına küçük bir okuyucu
fonksiyon eklemek yeterlidir.

**Kibar çekim kuralları (her yeni kaynakta):** robots.txt'e ve kullanım
koşullarına bakın; sitenin kendi veri adresini (API) tercih edin; arama
sayfalarını değil doğrudan ürün sayfalarını kullanın; bot korumasını aşmaya
çalışmayın, engellenirse `ENGELLENDI` döndürün.

---

## 9. Endeksi nasıl hesaplıyoruz? (özet)

Ayrıntı ve gerekçeler: **[docs/YONTEM.md](docs/YONTEM.md)**. Kod: `enflasyon/endeks.py`.

**Basamaklar (alttan üste):**

```
ürün fiyatları ─► grup (ör. Süt) ─► alt kategori (ör. market gıda) ─► anket kategorisi (ör. yemek) ─► GENEL
                 Jevons            Laspeyres                       Laspeyres                       Laspeyres
```

1. **Hangi fiyat?** Öğrencinin **ödediği** fiyat (herkese açık indirimler dahil;
   kupon, üyelik kartı, "sepette X TL indirim" gibi koşullu indirimler hariç).
   Fiyat birim fiyata çevrilir: TL/kg, TL/L, TL/adet, TL/porsiyon, kira için TL/m².
   Haftada birden çok gözlem varsa en sonuncusu kullanılır.
2. **Dönem:** ISO hafta. **Baz: 2026-W48 = 100.** Aylık izlenen ürünlerin (kira,
   abonelik …) fiyatı o ayın bütün haftalarına yazılır.
3. **Grup endeksi — zincirleme, ağırlıklı Jevons (geometrik ortalama):**
   her hafta, hem bu hafta hem geçen hafta fiyatı olan ürünlerin fiyat oranları
   alınır, ağırlıklı geometrik ortalamaları "haftalık bağ" olur; endeks geçen
   haftanın değeri × bağ'dır.
   *Örnek:* iki ürün, eşit ağırlık; biri %10 artmış, biri sabit →
   bağ = √(1,10 × 1,00) = 1,0488 → endeks 100 → 104,88.
4. **Grup içi ağırlıklar:** restoran/kafe ürünlerinde katalogdaki `agirlik`;
   market gruplarında *mağaza payı ÷ o mağazadaki ürün sayısı*
   (`config/magaza_agirliklari.csv`). Her mağaza kendi ürününü izler; BİM'in
   kendi markası ile A101'deki Pınar birbiriyle değil, kendi geçmişiyle karşılaştırılır.
5. **Üst düzeyler — sabit ağırlıklı Laspeyres:** grup endekslerinin ağırlıklı
   aritmetik ortalaması (grup ağırlıkları `config/gruplar.csv`, kategori
   ağırlıkları `config/ayarlar.yaml`).
6. **Eksik fiyat:** o hafta fiyatı gelmeyen ürünün fiyatı, grubunun o haftaki
   değişimiyle **en fazla 3 hafta tahmin edilir**; ürün dönünce gerçek fiyatı
   tahminle karşılaştırılır (aradaki değişim kaybolmaz). **0 TL ya da hatalı fiyat da
   eksik sayılır** ve aynı yolla tahmin edilir; başka mağazanın fiyatı kopyalanmaz,
   çünkü mağazalar arası fiyat farkı sahte artış/düşüş gibi görünür. Bütün grup eksikse grup,
   kardeş gruplarının ortalama değişimiyle yürütülür (`yerine_konan`). Sonradan
   katılan grup, katıldığı hafta üst düğümün değeriyle başlar (`yeni`), yani
   endekste yapay sıçrama olmaz.
7. **Ürün değişikliği:** gramaj/boy değişirse fiyat değişimi sayılmaz;
   ürün yeni kimlikle izlenir (küçülen paket = birim fiyat artışı olarak yakalanır).
8. **İller:** Yukarıdaki hesap her il için ayrı yapılır; "tüm iller" serisi illerin
   endekslerinin il ağırlıklarıyla zincirleme ortalamasıdır (sonradan katılan il sıçrama
   yaratmaz). Ayrıntı: YONTEM.md bölüm 6.7.
9. **Çıktılar:** haftalık endeks ve değişim; aylık ortalama endeks ile aylık ve
   yıllık değişim; grup ortalama birim fiyatları. **Yan seri:** liste
   (indirimsiz) fiyatlarla aynı endeks.
10. **Kayıt:** her hesaplama (her il ayrı satır, `il` sütunu) numaralanarak saklanır (`endeks_degerleri`);
   yayımlanan rakam sonradan geri bulunabilir. Geç gelen veriyle (ör. kira)
   sonraki hesaplamada önceki haftalar düzeltilebilir; yayımlanan rakam için
   hesaplama numarası belirtilmelidir.

---

## 10. Veri kaynakları ve hukuki notlar

| Kaynak | Durum |
|---|---|
| Yemeksepeti | Otomatik. Restoran sayfaları robots.txt'te serbest. Bot koruması var: 45–90 sn tempo şart. |
| Trendyol Go | Otomatik. Restoran sayfaları robots.txt'te açıkça izinli. |
| Köfteci Yusuf (resmi site) | Otomatik (sitenin menü API'si). |
| Migros, ŞOK | Otomatik (ürün sayfaları serbest; site içi arama kullanılmaz). |
| A101, CarrefourSA | **Manuel.** Siteler botu engelliyor; engel aşılmaz. Fiyatlar sitelerinde insan gözüyle görülebilir. |
| BİM | **Manuel** (online satış yok). |
| marketfiyati.org.tr (TÜBİTAK) | **Kullanılmıyor — yazılı izin bekleniyor.** Kullanım koşulları izinsiz kullanımı yasaklıyor. Taslak: [docs/marketfiyati_izin_talebi.md](docs/marketfiyati_izin_talebi.md). İzin gelince `config/ayarlar.yaml → marketfiyati.yazili_izin: true`. |
| Kira (İstanbul, mahalle bazında) | **Manuel, aylık.** 6 kampüs çevresi (Marmara Göztepe, YTÜ Davutpaşa, YTÜ Yıldız, Boğaziçi, İTÜ Ayazağa, İstanbul Ü. Beyazıt) için seçilmiş mahallelerin kiralık ilan m² fiyatı (TL/m²). İlan sitelerinden otomatik çekim yapılmaz; değeri bir kişi girer, kanıt ekler. Gözlem tarihi = verinin ait olduğu ay. Ölçü *istenen ilan fiyatıdır*, gerçekleşen kira değildir. Ankara/İzmir için mahalle seçimi bekleniyor. |

Program kendini tanıtan bir kullanıcı adıyla (User-Agent) istek atar, siteleri
yormaz ve kişisel veri toplamaz.

---

## 11. Sık karşılaşılan durumlar

| Görülen | Anlamı / yapılacak |
|---|---|
| `engellendi` | Site bot korumasıyla durdurdu. Aynı gün tekrar denemeyin; ertesi gün ya da sonraki hafta kendiliğinden çekilir. Sürekli oluyorsa `istekler_arasi_bekleme_sn` değerini artırın. |
| `kontrol_edilmeli` | Menüdeki ad değişmiş ya da belirsiz. **🔍 Onay bekleyenler** sayfasından onaylayın. |
| `urun_degisti` | Gramaj/boy değişmiş. Fiyat değişimi sayılmaz. Katalogda ürünü güncelleyin (yeni kimlikle). |
| `kapali` | Restoran o an sipariş almıyor ve menüyü gizlemiş; çekimi gündüz yapın. |
| `stokta_yok` | Market o an satmıyor; endekse girmez (fiyatı tahminle yürütülür). |
| Endeks hep 100 | Yalnız baz haftası verisi var ya da yalnız test çekimleri var. |

---

## 12. Açık işler

- [ ] **Ankara ve İzmir** için ürünlerin (restoran şubeleri, market, kampüs çevresi kira mahalleleri,
  Ankarakart / İzmirim Kart) kataloğa eklenmesi ve il ağırlıklarının belirlenmesi.
- [ ] Anket sonuçlarıyla **kategori ağırlıkları** ve market payları (şu anki değerler geçici).
- [ ] TÜBİTAK BİLGEM'e **izin talebi** gönderilmesi.
- [ ] **Kira**: kampüs/mahalle ağırlıklarının anketten girilmesi (şimdilik eşit), mahalle fiyatlarının okunacağı kaynağın kullanım koşullarının kontrolü ve ilk aylık değerler.
- [ ] Ulaşım, barınma, dijital abonelik **manuel ürünlerinin** netleştirilip aktif yapılması.
- [ ] **Kırtasiye** kategorisi için ürünler (2026-12-02: Sağlık kaldırıldı, yerine Kırtasiye geldi; kişisel bakım/temizlik grupları Barınma'ya taşındı).
- [ ] Yapay zekâ listesindeki ürün önerilerinin botla doğrulanması: Indomie Tavuk 70 g, Elidor 400 ml, Omo Express Fresh 1480 ml.
- [ ] Little Caesars (h2dd) sayfasının kontrolü.
- [ ] Haftalık zamanlamanın bir bilgisayara kurulması ve ekranın ekiple paylaşılması.
