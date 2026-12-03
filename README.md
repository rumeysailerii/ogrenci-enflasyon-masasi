# Öğrenci Enflasyon Masası

Üniversite öğrencilerinin sık aldığı ürünlerin fiyatlarını her hafta topluyor ve
bunlardan öğrenciye özel bir fiyat endeksi hesaplıyoruz.

- Restoran/kafe menüleri (Yemeksepeti, Trendyol Go, işletmelerin kendi siteleri) ve
  Migros, ŞOK ürünleri otomatik çekiliyor.
- Otomatik çekilemeyenler (BİM, A101, CarrefourSA, kantin, KYK, ulaşım kartları,
  kira…) sitedeki yönetici panelinden elle giriliyor.
- Endeks İstanbul, Ankara ve İzmir için ayrı hesaplanıyor, ayrıca üç ilin ortak
  serisi var.
- Sonuçlar Vercel'deki sitede yayımlanıyor; aynı sitede şifreli bir yönetici
  paneli var. Kurulum: [docs/VERCEL.md](docs/VERCEL.md).
- Yöntemin uzun anlatımı: [docs/YONTEM.md](docs/YONTEM.md).

## Klasörler

```
config/        ayarlar.yaml, gruplar.csv, magaza_agirliklari.csv, katalog/*.csv (izlenen ürünler)
enflasyon/     fiyat çekme, eşleştirme, endeks, raporlar, veritabanı
  kaynaklar/   her site için bir okuyucu (yemeksepeti.py, migros.py, …)
web/           site: sonuç sayfaları ve yönetici paneli (FastAPI + Jinja)
api/index.py   Vercel giriş noktası
zamanlama/     haftalık işi otomatik çalıştıran betikler
testler/       testler (internete çıkmaz, kayıtlı sayfalarla çalışır)
docs/          yöntem notu, Vercel kurulumu, marketfiyati izin yazısı taslağı
db/            şemanın okunabilir hali, salt okunur kullanıcı betiği
veri/          programın ürettikleri: enflasyon.db, ham/, belgeler/, raporlar/, loglar/
```

`config/` ekibin, `veri/` programındır. `veri/` klasörünü silmeyin, düzenli yedekleyin
(en azından `enflasyon.db` ve `belgeler/`).

## Kurulum

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

```bash
uv venv --python 3.12 .venv
```

```bash
uv pip install --python .venv/bin/python -r requirements-yerel.txt
```

Kontrol ve testler:

```bash
.venv/bin/python -m enflasyon kontrol
```

```bash
.venv/bin/python -m pytest testler -q
```

Klasörü taşırsanız `.venv`'i silip yeniden kurun. Bir site yapısını değiştirip gömülü
veri bulunamazsa program Playwright ile dener; bunun için bir kez
`.venv/bin/playwright install chromium` çalıştırın.

## Haftalık iş

```bash
.venv/bin/python -m enflasyon haftalik
```

Sırasıyla: otomatik kaynaklardan çekim (her siteye 45–90 sn arayla istek, toplam ~40 dk;
bot korumasına takılan sitenin kalanı o hafta atlanır), varsa aylık çekim, endeks
hesabı, eksik veri raporu (`veri/raporlar/eksik_veri_<hafta>.csv`) ve Excel çıktısı.
Bir adım hata verirse diğerleri yine çalışır. Kayıtlar `veri/loglar/` altında.

Gündüz çalıştırın (ör. salı 11:00). Gece marketlerde çok ürün "stokta yok",
restoranlar "kapalı" görünür. Denemeler için `--test` kullanın; test çekimleri
yayımlanan endekse girmez.

### Zamanlama

Ekipten birinin sürekli açık bilgisayarında launchd (macOS) ya da cron ile.
Mac'te her şeyi (kurulum, `.env`, bağlantı denemesi, isteğe bağlı Vercel, launchd) tek
seferde yapmak için `bash zamanlama/mac_kurulum.sh`; Supabase şifresi değişince de bunu çalıştırın.
GitHub Actions'ı denemedik çünkü bulut IP'leri Yemeksepeti'nin bot korumasına takılıyor.

```bash
bash zamanlama/kur_macos.sh
```

Gün/saat değiştirmek için (0=Pazar … 6=Cumartesi):

```bash
GUN=3 SAAT=12 bash zamanlama/kur_macos.sh
```

Kaldırmak:

```bash
bash zamanlama/kur_macos.sh kaldir
```

Linux'ta `crontab -e`:

```
0 11 * * 2 /bin/bash "/yol/ogrenci-enflasyon-masasi/zamanlama/haftalik_calistir.sh"
```

## Veritabanı (Supabase)

Varsayılan olarak veri `veri/enflasyon.db` (SQLite) dosyasında durur. Ekip ortak
çalıştığı için Supabase'teki PostgreSQL'i kullanıyoruz; kod aynı, sadece adres değişiyor.

1. Supabase'de proje açın. Project → Connect → Session pooler adresini alın.
2. `.env.ornek`'i `.env` olarak kopyalayıp adresi yazın:
   ```
   ENFLASYON_DB_ADRES=postgresql://postgres.PROJE_KODU:SIFRE@aws-0-BOLGE.pooler.supabase.com:5432/postgres
   ```
   `.env` git'e girmez; şifreyi başka bir yere yazmayın.
3. Bağlantıyı deneyin (tablolar ilk bağlantıda oluşur):
   ```bash
   .venv/bin/python -m enflasyon veritabani-durum
   ```
4. Eski yerel veriyi bir kez taşıyın:
   ```bash
   .venv/bin/python -m enflasyon veritabani-tasi
   ```

Program bütün tablolarda Row Level Security'yi açar ve kural tanımlamaz; yani
Supabase'in `anon` anahtarıyla REST üzerinden tablolara erişilemez. Ham sayfalar
(`veri/ham/`) ve kanıtlar (`veri/belgeler/`) çekimi yapan bilgisayarda kalır. Ücretsiz
Supabase projesi bir hafta kullanılmazsa durur; panelden "Restore" ile açılır.

## Site

Yerelde:

```bash
.venv/bin/uvicorn web.uygulama:app --reload
```

Sonuç sayfaları (genel bakış, kira, dışarıda yeme-içme, market, kategoriler, aylık
değişim, yöntem, veriyi indir) herkese açık ve salt okunur: veritabanına "READ ONLY"
bağlanır ve sadece yayımlanan son hesaplamayı gösterir. Gönüllü adları, kanıtlar ve
yayımlanmamış fiyatlar görünmez.

Yönetici paneli (`/yonetici`) şifreli: fiyat girişi (tek tek ya da Excel), ürün ekleme,
eksik veri ve "hesapla ve yayımla". Şifreyi belirlemek/değiştirmek için:

```bash
.venv/bin/python -m enflasyon yonetici-sifresi
```

`.env`'e sadece şifrenin özeti yazılır. Paneli tamamen kapatmak için
`ENFLASYON_YONETICI_KAPALI=1`.

Ağırlıklar (kategori, grup, mağaza payları) `config/` altındaki dosyalardan
düzenlenir; düzenledikten sonra `kontrol` çalıştırın.

## Ekipte kim ne yapıyor

Gönüllüler, her hafta:
1. Panelde Eksik veri sayfasındaki "yalnız manuel girilecekler" listesine bakar.
2. BİM, A101, CarrefourSA ve diğer manuel ürünlerin fiyatını rafta ya da sitesinde
   görüp Fiyat girişi sayfasından girer. Kanıt olarak fotoğraf ya da bağlantı ekler.
3. Rafta üstü çizili fiyat varsa ikisini de girer (indirimli = ödenen, üstü çizili = liste).
4. Ürün katalogdakinden farklıysa (marka, gramaj) girmez, ürünü tanımlayan kişiye söyler.
   Başka bir araçla toplanmış fiyatlar manuel giriş olarak kullanılmaz.

Sorumlu, her hafta:
1. Belirsiz eşleşmeleri kontrol eder: `onay-listesi` ile CSV üretir, "evet" yazıp `onayla` ile işler.
2. Panelden "Hesapla ve yayımla".

Katalogdaki her ürünün `il` sütunu dolu olmalı: `istanbul`, `ankara`, `izmir` ya da her
yerde aynı fiyatlı ürünler (Spotify, Netflix…) için `tum`. Aynı ürün başka ilde de
izlenecekse ayrı satır açılır (ör. `migros__pinar_sut_1_l_ankara`). İl payları
`ayarlar.yaml → iller` altında.

Ürünler silinmez, pasif yapılır. Şube ya da marka değişirse eski satır pasif, yeni ürün
yeni kimlikle eklenir (YONTEM.md bölüm 4).

CSV'leri Google Sheets ya da LibreOffice ile düzenleyin; Türkçe Excel ayırıcıyı `;`
yapıp ondalıkları bozabiliyor.

## Komutlar

`.venv/bin/python -m enflasyon <komut>`

| Komut | Ne yapar |
|---|---|
| `kontrol` | Katalog ve ayarları kontrol eder (ağırlık toplamları, eksik alanlar). |
| `haftalik [--test]` | Haftalık işin tamamı. |
| `cek --platform yemeksepeti [--sadece mdh3 aqfc] [--tur test]` | Sadece belirli kaynakları çeker. |
| `endeks [--liste-fiyati] [--test-dahil] [--kaydetme]` | Endeksi hesaplar ve kaydeder. |
| `eksik-veri [--hafta 2026-W49]` | Eksik veri raporu. |
| `disa-aktar` | Excel çıktısı. |
| `yeniden-isle veri/ham/<tarih>/*.json` | Kayıtlı ham sayfaları siteye gitmeden yeniden eşleştirir. |
| `onay-listesi` / `onayla <dosya>` | Belirsiz eşleşmeler için onay CSV'si üretir / işler. |
| `urunleri-dosyaya-tasi` | Sitede eklenen ürünleri katalog CSV'lerine yazar. |
| `veritabani-durum` | Bağlı veritabanı ve tablo satır sayıları. |
| `veritabani-tasi [--uzerine]` | Yerel SQLite verisini Supabase'e kopyalar. |
| `yonetici-sifresi` | Panel şifresini belirler. |

## Yeni kaynak eklemek

1. `enflasyon/kaynaklar/` altına bir dosya açın (`trendyol_go.py` ya da `sok.py` iyi örnek).
2. `KaynakAdapter`'dan türeyen, `platform = "yeni_kaynak"` olan bir sınıf yazın;
   `sayfa_cek` sayfadaki bütün ürünleri (`MenuOgesi`) döndürsün. Hangisinin katalogdaki
   hangi ürün olduğuna ortak eşleştirme karar veriyor.
3. Katalogda ilgili ürünlerin `platform` sütununa aynı adı yazın.
4. Bir sayfayı kaydedip `testler/` altına çevrimdışı test ekleyin.

Adaptörler otomatik bulunur. Bir işletmenin kendi sitesi için `resmi_site.py`'ye küçük
bir okuyucu eklemek yeterli.

Her yeni kaynakta robots.txt ve kullanım koşullarına bakın, varsa sitenin kendi veri
adresini kullanın, arama yerine doğrudan ürün sayfalarına gidin. Bot korumasını aşmaya
çalışmayın; engellenirse `ENGELLENDI` döndürün.

## Endeks (özet)

Ayrıntı: [docs/YONTEM.md](docs/YONTEM.md), kod: `enflasyon/endeks.py`.

```
ürün fiyatları → grup (Süt) → alt kategori (market gıda) → kategori (yemek) → GENEL
                Jevons       Laspeyres                    Laspeyres          Laspeyres
```

- Öğrencinin ödediği fiyat kullanılır (herkese açık indirimler dahil; kupon, üyelik,
  "sepette indirim" hariç), birim fiyata çevrilir (TL/kg, TL/L, TL/adet, kira için TL/m²).
  Haftada birden çok gözlem varsa sonuncusu alınır.
- Dönem ISO hafta, baz 2026-W48 = 100. Aylık izlenen ürünlerin fiyatı ayın bütün haftalarına yazılır.
- Grup endeksi zincirleme, ağırlıklı Jevons: iki haftada da fiyatı olan ürünlerin fiyat
  oranlarının ağırlıklı geometrik ortalaması. Örnek: biri %10 artmış, biri sabit iki ürün
  → √(1,10 × 1,00) = 1,0488.
- Grup içi ağırlık: restoranlarda katalogdaki `agirlik`; marketlerde mağaza payı ÷ o
  mağazadaki ürün sayısı. Her mağaza kendi ürününü kendi geçmişiyle karşılaştırır.
- Üst düzeyler sabit ağırlıklı Laspeyres (`gruplar.csv`, `ayarlar.yaml`).
- Fiyatı gelmeyen (ya da 0 TL / hatalı) ürün, grubunun değişimiyle en fazla 3 hafta
  yürütülür; ürün dönünce aradaki değişim kaybolmaz. Başka mağazanın fiyatı kopyalanmaz.
  Bütün grup eksikse kardeş grupların ortalamasıyla yürütülür (`yerine_konan`); sonradan
  katılan grup üst düğümün değeriyle başlar (`yeni`).
- Gramaj/boy değişirse fiyat değişimi sayılmaz, ürün yeni kimlikle izlenir.
- Hesap her il için ayrı yapılır; "tüm iller" serisi il ağırlıklarıyla zincirleme ortalama.
- Çıktılar: haftalık endeks, aylık ortalama ve aylık/yıllık değişim, grup ortalama birim
  fiyatları; yan seri olarak liste (indirimsiz) fiyatlarla endeks.
- Her hesaplama numaralı saklanır (`endeks_degerleri`); yayımlanan rakamı verirken
  hesaplama numarasını belirtin.

## Kaynaklar

| Kaynak | Durum |
|---|---|
| Yemeksepeti | Otomatik. Restoran sayfaları robots.txt'te serbest; bot koruması yüzünden 45–90 sn tempo. |
| Trendyol Go | Otomatik. Restoran sayfaları robots.txt'te izinli. |
| Köfteci Yusuf | Otomatik (sitenin menü API'si). |
| Migros, ŞOK | Otomatik (ürün sayfaları; site içi arama kullanılmıyor). |
| A101, CarrefourSA | Manuel. Siteler botu engelliyor, engeli aşmıyoruz. |
| BİM | Manuel (online satış yok). |
| marketfiyati.org.tr | Kullanılmıyor, TÜBİTAK'ın yazılı izni bekleniyor ([taslak](docs/marketfiyati_izin_talebi.md)). İzin gelince `ayarlar.yaml → marketfiyati.yazili_izin: true`. |
| Kira | Manuel, aylık. İstanbul'da 6 kampüs çevresindeki mahallelerin ilan m² fiyatı. Ölçülen, istenen ilan fiyatı; gerçekleşen kira değil. |

Program kendini tanıtan bir User-Agent ile istek atar ve kişisel veri toplamaz.

## Sık görülen durumlar

| Durum | Ne yapmalı |
|---|---|
| `engellendi` | Bot korumasına takıldı. Aynı gün tekrar denemeyin. Sürekli oluyorsa `istekler_arasi_bekleme_sn`'yi artırın. |
| `kontrol_edilmeli` | Menüdeki ad değişmiş ya da belirsiz; `onay-listesi` / `onayla`. |
| `urun_degisti` | Gramaj/boy değişmiş; ürünü yeni kimlikle ekleyin. |
| `kapali` | Restoran o an sipariş almıyor; gündüz çekin. |
| `stokta_yok` | Endekse girmez, fiyat tahminle yürütülür. |
| Endeks hep 100 | Sadece baz haftası ya da sadece test çekimi var. |

## Yapılacaklar

- [ ] Ankara ve İzmir ürünlerini tamamlamak, il ağırlıklarını belirlemek.
- [ ] Anket sonuçlarıyla kategori ağırlıkları ve market payları (şimdikiler geçici).
- [ ] TÜBİTAK BİLGEM'e izin yazısını göndermek.
- [ ] Kira: kampüs/mahalle ağırlıkları, kaynağın kullanım koşulları, ilk aylık değerler.
- [ ] Ulaşım, barınma, dijital abonelik manuel ürünlerini netleştirip aktif yapmak.
- [ ] Indomie Tavuk 70 g, Elidor 400 ml, Omo Express Fresh 1480 ml ürünlerini doğrulamak.
- [ ] Little Caesars (h2dd) sayfasına bakmak.
- [ ] Haftalık zamanlamayı bir bilgisayara kurmak.
