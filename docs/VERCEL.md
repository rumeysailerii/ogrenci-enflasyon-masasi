# İnternet sitesi: Vercel'de yayımlamak (ücretsiz)

Site (`web/` klasörü) iki bölümden oluşur:

* **Sonuçlar** (herkese açık): genel bakış, kira, dışarıda yeme-içme, market, kategoriler, aylık değişim,
  yöntem, veriyi indir. Her sayfada il seçilir (Tüm iller / İstanbul / Ankara / İzmir).
* **Yönetici** (şifreli, `/yonetici`): kısa kılavuz, fiyat girişi (tek tek ya da Excel), ürün ekleme
  (tek tek ya da Excel), eksik veri, hesapla ve yayımla.

Veriler Supabase'de kalır. Haftalık otomatik fiyat çekimi (Yemeksepeti, Migros, ŞOK…) yine ekipteki
bilgisayarda çalışır; Vercel yalnızca siteyi yayımlar.

---

## 1. Projeyi Vercel'e bağlayın (bir kez)

1. <https://vercel.com> → GitHub hesabıyla giriş → **Add New… → Project**.
2. `ogrenci-enflasyon-masasi` deposunu seçip **Import**.
3. Root Directory, Build Command ve Output Directory'ye **dokunmayın** (çerçeve ayarı `vercel.json`'da sabit: Other).
4. **Environment Variables** bölümüne aşağıdaki 4 ayarı ekleyin (2. adım), sonra **Deploy**.

Ayarlar `vercel.json` dosyasındadır: bütün adresler `api/index.py`'deki FastAPI uygulamasına gider, sunucu Singapur'dadır
(`sin1`, Supabase projesiyle aynı bölge).

## 2. Ortam değişkenleri (Settings → Environment Variables)

| Ad | Değer | Nereden? |
|---|---|---|
| `ENFLASYON_BULUT` | `1` | Sabit. Sitenin internette çalıştığını söyler (eklenen ürünler ve kanıt fotoğrafları veritabanına yazılır). |
| `ENFLASYON_DB_ADRES` | `postgresql://postgres.<proje kodu>:<veritabanı şifresi>@<sunucu>.pooler.supabase.com:5432/postgres` | Bilgisayardaki `.env` dosyası ya da Streamlit → Settings → Secrets. |
| `ENFLASYON_OKUR_DB_ADRES` | `postgresql://enflasyon_okur.<proje kodu>:<okur şifresi>@<sunucu>.pooler.supabase.com:5432/postgres` | Streamlit Secrets'taki aynı adlı satır (salt okunur kullanıcı; bkz. `db/okur_kullanici.sql`). |
| `ENFLASYON_YONETICI_SIFRE_OZETI` | `scrypt$…` | `.env` dosyasındaki aynı adlı satır. Yoksa bilgisayarda `.venv/bin/python -m enflasyon yonetici-sifresi` çalıştırın. |

* Değerleri tırnaksız yapıştırın. Şifreleri sohbete, koda ya da GitHub'a yazmayın.
* Yönetici girişinin şifresi, özeti alınan şifredir (bilgisayardaki panonunkiyle aynı).
* Yönetici bölümünü tamamen kapatmak için `ENFLASYON_YONETICI_KAPALI` = `1` ekleyin.
* Değişkeni değiştirdikten sonra **Deployments → ⋯ → Redeploy**.

**Güvenlik:** `ENFLASYON_DB_ADRES` veritabanının tam yetkili adresidir. Vercel ve GitHub hesaplarında
iki adımlı doğrulamayı açın. Okur sayfaları bu adresi kullanmaz; yalnızca okur kullanıcısıyla bağlanır.
Yönetici oturumu 12 saat sürer; şifre değişince bütün oturumlar kapanır.

## 3. Kontrol

* `https://<proje>.vercel.app` → Genel bakış açılmalı.
* `/yonetici` → şifre sorulmalı; giriş yapınca **Kullanma kılavuzu** açılır.
* “Veriye şu an ulaşılamıyor” yazıyorsa: `ENFLASYON_OKUR_DB_ADRES` değerini kontrol edin.

## Güncelleme

GitHub'da `main` dalına gönderilen her değişiklik siteye birkaç dakika içinde kendiliğinden yansır.
Yeni veri için kod göndermeye gerek yoktur: fiyat girip **Hesapla ve yayımla** yeter.

## Sitede eklenen ürünler

İnternette dosyalar kalıcı olmadığı için sitede eklenen ürünler Supabase'deki `katalog_ekleri`
tablosuna yazılır ve katalog okunurken `config/katalog/*.csv` dosyalarıyla birleşir; bilgisayardaki
haftalık iş de onları görür. İsterseniz bilgisayardaki panodan bu ürünler katalog dosyalarına
taşınıp GitHub'a gönderilebilir (`yonetim.veritabanindaki_urunleri_dosyalara_tasi`).

## Yerelde denemek

```bash
.venv/bin/uvicorn web.uygulama:app --reload
```

Tarayıcıda <http://localhost:8000>. `.env` dosyasındaki adresler kullanılır.

## Sınırlar

* Vercel'e yüklenen bir dosya en çok **4,5 MB** olabilir (kanıt fotoğrafını küçültün).
* Ücretsiz (Hobby) planda bir istek en çok 60 saniye sürer; “Hesapla ve yayımla” birkaç saniyede biter.
