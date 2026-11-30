> **Not:** İnternet sitesi artık **Vercel**'de yayımlanıyor: [VERCEL.md](VERCEL.md). Bu belge eski Streamlit
> Community Cloud kurulumunu anlatır ve artık güncellenmiyor.

# Okur ekranını internete açmak (Streamlit Community Cloud)

Amaç: Ekip dışındaki herkes **yayımlanan son endeksi** `https://<ad>.streamlit.app` adresinden
görsün. İnternetteki kopya:

* yalnızca **Sonuçlar** sayfalarını gösterir (Genel bakış, Kira, Dışarıda yeme-içme, Market,
  Kategoriler, Aylık değişim, Yöntem, Veriyi indir);
* **yönetici bölümü hiç görünmez** (`ENFLASYON_YONETICI_KAPALI=1`);
* veritabanına **yalnızca okuyabilen** ayrı bir kullanıcıyla bağlanır; bu kullanıcı fiyat
  gözlemlerini, giren kişi adlarını ve kanıtları göremez, hiçbir şeyi değiştiremez.

Veri girişi ve yayımlama yine yerelde (`.venv/bin/streamlit run pano/app.py`, yönetici
şifresiyle) yapılır. Yerelde **“Hesapla ve yayımla”** yapıldıktan en geç 5 dakika sonra
internetteki ekran da yeni hesaplamayı gösterir.

---

## 1. Salt okunur veritabanı kullanıcısını oluşturun (bir kez)

1. Supabase'de projeyi açın → **SQL Editor** → **New query**.
2. [`db/okur_kullanici.sql`](../db/okur_kullanici.sql) dosyasının içeriğini yapıştırın.
3. `BURAYA_GUCLU_BIR_SIFRE_YAZIN` yerine **kendi belirlediğiniz** şifreyi yazın
   (yalnızca harf ve rakam, en az 24 karakter). Şifreyi kimseyle paylaşmayın.
4. **Run**.

## 2. Bağlantı adresini hazırlayın

Supabase'de **Connect** → **Session pooler** adresindeki sunucu bilgilerini kullanın; yalnızca
kullanıcı adını ve şifreyi değiştirin:

```
postgresql://enflasyon_okur.<proje-kodu>:<ŞİFRE>@<sunucu>.pooler.supabase.com:5432/postgres
```

* `<proje-kodu>`: Supabase proje kodu (proje adresindeki `xxxx.supabase.co` içindeki `xxxx`).
* Kullanıcı adındaki `.<proje-kodu>` eki Supabase'in bağlantı havuzu için zorunludur.

## 3. Streamlit Community Cloud'da uygulamayı açın

1. <https://share.streamlit.io> → GitHub hesabıyla giriş → **Create app** →
   **Deploy a public app from GitHub**.
2. Depo: `ogrenci-enflasyon-masasi`, dal: `main`, ana dosya: **`pano/app.py`**.
   (Depo özel olabilir; Streamlit'e depoya erişim izni vermeniz istenir.)
3. **Advanced settings**:
   * Python sürümü: **3.12**
   * **Secrets** kutusuna (şifreyi kendiniz yazın):

     ```toml
     ENFLASYON_YONETICI_KAPALI = "1"
     ENFLASYON_OKUR_DB_ADRES = "postgresql://enflasyon_okur.<proje-kodu>:<ŞİFRE>@<sunucu>.pooler.supabase.com:5432/postgres"
     ```
4. İsterseniz adresi seçin (ör. `ogrenci-enflasyon`) → **Deploy**.

Bağımlılıklar kökteki `requirements.txt` dosyasından kurulur; Streamlit için ayrıca `streamlit` eklenmelidir.
Ekran ayarları `.streamlit/config.toml` dosyasındadır.

## 4. Kontrol

* Adres açılınca **Genel bakış** gelmeli; sol menüde **“Yönetici” bölümü olmamalı**.
* `…/yonetici` ya da `…/y-manuel` adresleri **“Page not found”** vermeli.
* “Veriye şu an ulaşılamıyor” yazıyorsa: Secrets'taki adresi (kullanıcı adındaki
  `.<proje-kodu>` eki, şifre, sunucu) ve 1. adımın çalıştığını kontrol edin.

## Güncelleme ve kapatma

* GitHub'a gönderilen (push) her kod değişikliği internetteki ekrana birkaç dakika içinde
  kendiliğinden yansır.
* Yeni veriler için kod göndermeye gerek yoktur; yerelde yayımlamak yeter.
* Şifre sızdıysa: Supabase'de `alter role enflasyon_okur with password '…'` ile değiştirip
  Streamlit Secrets'ı güncelleyin.
* Ekranı kapatmak: share.streamlit.io → uygulama → **Delete**.

## İsteğe bağlı: yönetici bölümünü de internete açmak

Ekip, fiyat girişini bilgisayardaki pano yerine internetteki siteden de yapabilir. Bunun bedeli,
Streamlit'e **tam yetkili** veritabanı adresinin verilmesidir: Streamlit ya da GitHub hesabı ele
geçirilirse veritabanının tamamı açığa çıkar. İki hesapta da iki adımlı doğrulamayı açın.

Streamlit > uygulama > ⋮ > Settings > Secrets içeriği şöyle olur (`ENFLASYON_YONETICI_KAPALI` satırı **silinir**):

```toml
ENFLASYON_BULUT = "1"
ENFLASYON_OKUR_DB_ADRES = "postgresql://enflasyon_okur.<proje kodu>:<okur şifresi>@<pooler adresi>:5432/postgres"
ENFLASYON_DB_ADRES = "postgresql://postgres.<proje kodu>:<veritabanı şifresi>@<pooler adresi>:5432/postgres"
ENFLASYON_YONETICI_SIFRE_OZETI = "<.env dosyasındaki aynı adlı satırın değeri>"
```

* `ENFLASYON_DB_ADRES` ve `ENFLASYON_YONETICI_SIFRE_OZETI` değerlerini bilgisayardaki `.env` dosyasından
  kopyalayın. Şifrenin kendisi değil yalnızca **özeti** girilir; giriş şifresi bilgisayardakiyle aynıdır.
* Okur sayfaları yine yalnızca okur kullanıcısıyla bağlanır.
* Arka arkaya 5 yanlış şifreden sonra giriş 15 dakika kapanır.

İnternetteki yönetici kopyasında (`ENFLASYON_BULUT=1`):

| Çalışır | Yalnızca görüntülenir (bilgisayardan yapın, GitHub'a gönderin) |
|---|---|
| Manuel fiyat girişi (tek / CSV), geçersiz yapma | Onay bekleyen eşleşmeler |
| Kanıt fotoğrafı / PDF — Supabase'deki kapalı `belgeler` tablosuna kaydedilir | Mağaza ve kategori ağırlıkları |
| Canlı endeks, gruplar, en çok artanlar, eksik veri | Ürün ekleme, aktif / pasif yapma |
| Hesapla ve yayımla, Excel indir | |

İnternetteki kopya **GitHub'daki** katalog ve ağırlık dosyalarıyla hesaplar. Bilgisayarda ürün ya da
ağırlık değiştirdiyseniz, internetten yayımlamadan önce o değişikliği GitHub'a gönderin.
