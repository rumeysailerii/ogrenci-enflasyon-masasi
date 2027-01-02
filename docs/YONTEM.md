# Yöntem notu (taslak)

Bu belge, Öğrenci Enflasyon Masası'nın fiyatları nasıl ölçtüğünü ve endeksi
nasıl hesapladığını kamuya açık biçimde anlatır. Endeks hesaplama bölümü
Adım 4'te tamamlanacak.

## 1. Hangi fiyatı ölçüyoruz? — Öğrencinin ödediği fiyat

*Karar tarihi: 2026-11-23*

Amacımız öğrencilerin **cebinden çıkan** paradaki değişimi ölçmek. Bu yüzden
endekse, bir ürün için o gün **herkesin ödediği fiyat** girer. Menüde bir
ürünün üstü çizili "eski fiyatı" ve altında indirimli fiyatı görünüyorsa ve bu
indirim herkese koşulsuz açıksa, endekse **indirimli fiyat** girer.

Bu yaklaşım, Avrupa Birliği'nin uyumlaştırılmış tüketici fiyat endeksinin
(HICP) ilkesiyle aynıdır: tüm tüketicilerin özel bir koşul olmadan
yararlanabildiği fiyat indirimleri fiyata dahil edilir.

| Endekse girer (ödenen fiyat) | Girmez (liste fiyatı kullanılır) |
|---|---|
| Menüde herkese gösterilen indirimli fiyat | Kupon kodları |
| Kalıcı "fırsat menüsü" fiyatları | Platform üyeliği (ör. Yemeksepeti Club) indirimleri |
| | İlk siparişe özel indirimler |
| | Minimum sepet tutarına bağlı indirimler |
| | Belirli banka kartı / ödeme yöntemiyle geçerli indirimler |

**Neden liste (üstü çizili) fiyatı değil?** Bazı işletmeler indirimi sürekli
gösterir; üstü çizili fiyatı kimse ödemez. Bu fiyat yükseldiğinde endeks,
öğrencilerin hiç ödemediği bir rakamdaki artışı enflasyon gibi gösterirdi.
Pilot çekimde bir üründe liste fiyatıyla %40,5, ödenen fiyatla %10,8 artış
görüldü.

**Kısa süreli kampanyalar:** Bir haftalık indirim endeksi o hafta düşürüp
sonraki hafta yükseltebilir. Bu gerçek bir fiyat hareketidir ve endekste
kalır. Şeffaflık için her dönem:

- kaç ürünün indirimli gözlendiği raporlanır,
- aynı endeks **liste fiyatlarıyla** da hesaplanıp yan seri olarak yayımlanır.
  İki seri arasındaki fark, indirimlerin öğrenci harcamasına etkisini gösterir.

**Veride nasıl tutuluyor?** Her gözlemde hem `raf_fiyati` (ödenen) hem
`normal_fiyat` (liste) saklanır, indirimli gözlemler `indirimli = 1` ile
işaretlenir. Birim fiyat ikisi için de ayrı tutulur (`indirimli_birim_fiyat`,
`birim_fiyat`). Hangi fiyatın endekse gireceği `config/ayarlar.yaml` içindeki
`endekste_kullanilan_fiyat` ayarıyla belirlenir (şu an: `raf_fiyati`).

## 2. Kahve boyu

Yemeksepeti menüsü kahvelerde yalnızca "başlangıç" fiyatını (varsayılan, en
küçük boy) gösterir. Her dönem bu fiyat alınır; gözlemde
"başlangıç fiyatı (varsayılan boy)" olarak kaydedilir. Böylece her hafta aynı
boy karşılaştırılır.

## 3. Ürün değişiklikleri

Gramaj, boy veya marka değiştiğinde bu fiyat değişimi sayılmaz; gözlem
`urun_degisti` olarak işaretlenir ve elle incelenir (bkz. Kural 1-2).

## 4. Şube seçimi ve şube değişikliği

Ürünler İstanbul'daki **sabit şubelerden** izlenir; şubeler kampüslerin
(Yıldız, Boğaziçi, İTÜ, Marmara, İstanbul Üniversitesi) çevresinden ya da
şehrin merkezî noktalarından seçilmiştir.

Bir şube değiştirildiğinde (ör. 2026-11-24'te Gloria Jean's Beylikdüzü →
Beşiktaş, Kahve Dünyası Pendik → Şişli/Cevahir):

- Eski şubenin satırları silinmez, **pasif** yapılır; yeni şube **yeni bir
  ürün kimliğiyle** eklenir. Böylece iki şube arasındaki fiyat farkı
  (Gloria Jean's'ta %7–14) yanlışlıkla enflasyon sayılmaz.
- Yeni şubenin baz fiyatı, **o şubenin baz haftasında gözlenen ödenen
  fiyatıdır.** Kahve Dünyası Şişli'de baz haftasında bütün kahvelerde %15
  herkese açık indirim vardı; indirim kalktığında bu ürünlerde yaklaşık
  %17,6'lık bir artış görülecektir. Bu, öğrencinin ödediği fiyattaki gerçek
  bir değişimdir ve indirimli gözlem sayısı ayrıca raporlanır.

## 5. Mağaza ağırlıkları (market ürünleri)

*Geçici tablo: 2026-11-24, ekip tahmini; anket sonuçlarıyla güncellenecek.*

Market ürünlerinde her ürün grubu için öğrenci harcamasının marketlere
dağılımı `config/magaza_agirliklari.csv` tablosunda tutulur (BİM, A101, ŞOK,
Migros, CarrefourSA; her satır %100). Bir ürünün grup içindeki ağırlığı:

> **ürün ağırlığı = marketin gruptaki payı ÷ o marketteki izlenen ürün sayısı**

Her haftanın hesabında yalnız önceki haftadan fiyatı olan (gözlenen ya da tahmin
edilen) ürünler sayılır. Yeni eklenen ürün ilk haftasında marketin payından yer
kaplamaz; böylece ürün eklemek endeksi değiştirmez (2026-12-27, yöntem sürümü v4).

Tabloda yer almayan yeni market grupları tablodaki ortalama satırını
("(varsayılan)") kullanır. Ağırlıklar bir yıl sabit tutulur; yenilendiğinde
endeks o noktada zincirlenir.

**Kapsama.** Bazı marketlerin fiyatı her hafta gözlenemeyebilir (BİM'in
online satışı yok; A101 ve CarrefourSA otomatik erişimi engelliyor). Bir
marketin fiyatı yoksa onun payı, o hafta fiyatı gözlenen marketlere
**oransal olarak dağıtılır** — yani gözlenemeyen marketteki fiyatın,
gözlenenlerle aynı oranda değiştiği varsayılır. Bu varsayımın ne kadar
ağırlığı etkilediği her dönem **kapsama oranı** olarak (gözlenen marketlerin
payları toplamı) yayımlanır. Kapsamayı artırmak için BİM ve A101 fiyatları
gönüllülerce mağazada (raf fotoğrafıyla) manuel girilir.

## 6. Endeks hesaplama

*Yöntem sürümü v1 — 2026-11-24. Kod: `enflasyon/endeks.py`; testler: `testler/test_endeks.py`.*

### 6.1 Yapı ve dönem

Endeks dört düzeyde hesaplanır:

> **GENEL → anket kategorisi → alt kategori → grup → ürün**

Hesap dönemi ISO haftasıdır (ör. 2026-W48). Baz dönem **2026-W48 = 100**.
Aylık izlenen ürünlerin (ör. yurt ücreti, tarifeler) fiyatı o ayın bütün
haftalarında geçerli sayılır.

### 6.2 Ürün fiyatı

Her ürün için öğrencinin **ödediği birim fiyat** kullanılır (fiyat ÷ miktar;
bkz. bölüm 1). Yalnızca kontrolden geçmiş ("geçerli") gözlemler hesaba girer;
eşleşmesi şüpheli, ürünü değişmiş (gramaj, boy) ya da elle geçersiz yapılmış
gözlemler girmez. Bir haftada birden fazla gözlem varsa en sonuncusu alınır;
baz haftasında katalogdaki baz fiyat önceliklidir.

### 6.3 Grup endeksi: zincirleme ağırlıklı Jevons

Bir gruptaki ürünlerin (ör. Makarna grubunda dört marketteki Filiz spagetti)
haftalık fiyat değişimleri **ağırlıklı geometrik ortalama** ile birleştirilir:

> bağ(t) = exp( Σ wᵢ · ln(pᵢ,t ÷ pᵢ,t−1) ÷ Σ wᵢ )  
> I(t) = I(t−1) × bağ(t)

Yalnızca **hem önceki hem bu hafta fiyatı olan** ürünler kullanılır. wᵢ ürünün
grup içindeki ağırlığıdır; market gruplarında "marketin payı ÷ o markette
önceki haftadan fiyatı olan ürün sayısı"dır (bölüm 5).

**Neden Jevons?** Avrupa (HICP) ve TÜİK de en alt düzeyde geometrik ortalama
kullanır. Fiyat düzeyleri farklı ürünleri (ör. 28 TL'lik Migros makarnası ile
36 TL'lik ŞOK makarnası) adil biçimde birleştirir: her ürünün yüzde değişimi
eşit önemde sayılır, pahalı ürün sonucu domine etmez. Ürün listesi değişmediği
sürece zincirleme hesap, baz haftayla doğrudan karşılaştırmayla matematiksel
olarak aynı sonucu verir. Ürün listesi değiştiğinde ise (ürün kalkar, şube
değişir) endeks kırılmaz.

**Neden ortalama fiyatın değişimi değil?** "Ortalama makarna fiyatı TL/kg"
bilgi amaçlı ayrıca raporlanır (`grup_ortalama_fiyat` dosyası), ama endeks
fiyat düzeylerinden değil fiyat **oranlarından** hesaplanır. Aksi halde ucuz bir
ürün bir hafta bulunamadığında ortalama fiyat yükselir ve bu, gerçekte olmayan
bir enflasyon gibi görünür.

### 6.4 Üst düzeyler: sabit ağırlıklı Laspeyres

Gruplar alt kategorilerde, alt kategoriler anket kategorilerinde, anket
kategorileri genel endekste **sabit ağırlıklarla aritmetik ortalama** ile
birleşir:

> I_üst(t) = Σ w_c · I_c(t) ÷ Σ w_c

**Kategori payları (2026-12-29, geçici):** yemek %59 (yarısı dışarıda yeme içme,
yarısı market), barınma %29, sağlık ve temizlik %7, kırtasiye %5. Paylar üç ilden 59
öğrencinin 16 Ekim 2026'dan başlayan dört haftalık harcamalarından hesaplanmıştır;
illerin payları eşit ağırlıkla ortalanır. Panelde harcamanın %40'ı beslenme, %20'si
barınma, %5'i sağlık, %26'sı sosyal yaşam, %10'u ulaşımdır. Son ikisinin fiyatları
henüz ölçülmediği için payları %0'dır; kalan üç kategori kendi oranlarıyla %95'e
tamamlanır. Kırtasiye panelde sorulmadığı için payı varsayımdır. Panel küçük olduğu
ve bazı kayıtlar doğrulanmayı beklediği için paylar değişebilir. Haftalık
genel endekse yemek ile sağlık ve temizlik, aylık endekse barınma ve kırtasiye ile
ayda bir toplanan yemek ürünleri girer.

Anket kategorisi ağırlıkları öğrenci harcama anketinden gelir; alt kategori ve
grup ağırlıkları `config/ayarlar.yaml` ve `config/gruplar.csv` dosyalarındadır
(yönetim ekranından düzenlenebilir). Ağırlıklar bir yıl sabit tutulur;
güncellendiğinde endeks o haftada zincirlenir.

### 6.5 Eksik veri

- **Bir ürünün fiyatı yoksa**, o haftaki fiyatı grubundaki diğer ürünlerin o
  haftaki ortalama değişimiyle **tahmin edilir** (en fazla 3 hafta; ayar:
  `eksik_fiyat_tahmini_en_fazla_hafta`). Tahmin, grubun o haftaki değişimini
  etkilemez; yalnızca ürün geri geldiğinde karşılaştırma noktası olarak
  kullanılır. Örnek: iki ürünlü bir grupta A %10 artarken B'nin fiyatı bir hafta
  eksikse, B'nin fiyatı 10 TL'den 11 TL'ye çıkmış sayılır. Ertesi hafta B gerçekte
  30 TL gelirse 30 ÷ 11 ile karşılaştırılır. Böylece eksik haftadaki gerçek
  değişim kaybolmaz ve sonuç baz haftayla doğrudan karşılaştırmayla aynı çıkar.
  Bu, Avrupa (HICP) uygulamasındaki "grup ortalamasıyla tahmin" yöntemidir.
  3 haftadan uzun eksik kalan ürün hesaptan çıkar; geri geldiğinde yeniden başlar.
  Her hafta kaç ürünün fiyatının tahmin edildiği raporlanır.
- **Sıfır / hatalı fiyat:** 0 TL (ya da negatif) görünen fiyat eksik sayılır ve
  yukarıdaki gibi tahmin edilir; uyarı olarak raporlanır. Başka mağazadaki aynı ya
  da benzer ürünün fiyatı kopyalanmaz: mağazalar arası fiyat *düzeyi* farkı (ör.
  BİM'de 179 TL, A101'de 210 TL) seriye karışırsa sahte bir %17 artış gibi görünür.
  Tahmin ise ürünün kendi son fiyatına diğer ürünlerin *değişimini* uygular.
- **Taşıma (isteğe bağlı, varsayılan kapalı):** Ayarlarda açılırsa eksik fiyat
  yerine son fiyat en fazla 3 hafta "taşınmış" olarak kullanılır ve sayısı
  raporlanır. Varsayılan olarak kapalıdır, çünkü taşınan fiyat "değişmedi"
  sayılır ve endeksi aşağı çeker: iki üründen biri %10 artıp diğerinin fiyatı
  eksikken, taşıma kapalıysa grup %10, açıksa %4,9 artmış görünür.
- **Bir grubun o hafta hiç fiyatı yoksa**, grup kardeş gruplarının (aynı alt
  kategorideki grupların) o haftaki ortalama değişimiyle yürütülür ve
  "yerine_konan" olarak işaretlenir.
- **Sonradan eklenen grup** (ör. markette yeni izlenmeye başlanan bir ürün),
  eklendiği haftada bağlı olduğu üst kategorinin o haftaki endeks değeriyle
  başlar ("yeni"); böylece üst endekste yapay bir sıçrama olmaz. Sonraki
  haftalarda kendi fiyat değişimleriyle ilerler.

Her yayımda, kaç grubun kendi verisiyle hesaplandığı, kaçının yerine konduğu ve
market gruplarında ağırlığın ne kadarının gerçekten gözlendiği (kapsama)
birlikte açıklanır.

### 6.6 Değişim oranları

- **Ay ortasından sonra eklenen ürün:** Ayın ilk iki haftasından sonra izlenmeye
  başlanan ürün o ayın hesabına girmez. Ayın son haftasındaki fiyatı başlangıç
  sayılır, değişimi sonraki aydan itibaren ölçülür. Böylece geçici bir indirim
  haftasında eklenen ürünler ayın sonucunu aşağı çekmez.
- **Haftalık:** I(t) ÷ I(t−1) − 1
- **Aylık:** ayın haftalık endekslerinin ortalaması, bir önceki ayın ortalamasıyla
  karşılaştırılır (bir hafta, perşembesi hangi aydaysa o aya sayılır).
- **Yıllık:** aylık ortalama, 12 ay önceki aylık ortalamayla karşılaştırılır.

### 6.7 İller (İstanbul, Ankara, İzmir)

Endeks **her il için ayrı** hesaplanır (yöntem sürümü `v2`). Katalogdaki her ürünün
`il` sütunu vardır: `istanbul`, `ankara`, `izmir` ya da `tum`. `tum`, her ilde aynı
fiyatla satılan ürünler içindir (ör. dijital abonelikler); bu ürünler her ilin
endeksine girer.

- Bir ilin endeksi yalnızca o ilin ürünleriyle (ve `tum` ürünleriyle) hesaplanır;
  6.3–6.5'teki kurallar il içinde aynen uygulanır. Grup, alt kategori ve kategori
  ağırlıkları her ilde aynıdır; bir ilde ürünü olmayan grubun ağırlığı o ilde
  diğer gruplara oransal dağılır.
- Market gruplarında ürün ağırlığı *mağaza payı ÷ o İLDEKİ o mağazadaki ürün sayısı*
  ile hesaplanır. Mağaza payları (`magaza_agirliklari.csv`) şimdilik her ilde aynıdır.
- **Tüm iller** serisi (sonuçlarda il kodu `tum`) her düzeyde illerin endekslerinin
  il ağırlıklarıyla (`ayarlar.yaml → iller`) zincirleme ortalamasıdır:

      bağ(t) = Σ w_il · I_il(t) ÷ Σ w_il · I_il(t−1)    [t−1 ve t'de değeri olan iller]
      I_tüm(t) = I_tüm(t−1) · bağ(t)

  Ölçümü sonradan başlayan bir il, katıldığı haftadan sonraki değişimleriyle seriye
  girer; seride yapay sıçrama olmaz. Ürünü olmayan il hesaba girmez.
- İllerin endeksleri fiyat **düzeyini** değil, bazdan bu yana **değişimi** karşılaştırır.
  Fiyat düzeyi karşılaştırması için yönetici ekranındaki grup ortalama birim fiyatlarına
  (TL/kg, TL/porsiyon …) bakılır.
- İl ayrımından önceki hesaplamalar (`v1`) yalnızca İstanbul verisiyle yapıldığı için
  veritabanında `istanbul` olarak işaretlenir.

### 6.8 Birleşik aylık enflasyon

*2026-12-27. Kod: `enflasyon/aylik_enflasyon.py`; sitede "Aylık enflasyon" sekmesi.*

Haftalık endeks (yemek, sağlık) ile aylık endeks (kira, kırtasiye) tek aylık rakamda birleşir:

> aylık değişim = Σ w_k · I_k(bu ay) ÷ Σ w_k · I_k(önceki ay) − 1

- w_k kategori payıdır (bölüm 6.4). Her hafta izlenen kategoride ay değeri ayın **son
  haftasıdır**; ayda bir izlenende o ayın endeksidir. Yemekte ayda bir toplanan kafe
  ürünleri bu rakama girmez.
- Ölçümü ayın ilk haftasında başlayan seri (Ankara ve İzmir, 30 Kasım 2026) o ilk haftayla
  karşılaştırılır.
- Bu ay kendi verisi olmayan kategori ortalama kadar değişmiş sayılır; verisi gelince gerçek
  düzeyine döner. Verisi olan kategorilerin toplam payı **kapsama** olarak yayımlanır.
  Kapsama %100 değilse ya da ayın son haftası yayımlanmadıysa rakam **geçicidir**.
- TÜİK ay içindeki fiyatların ortalamasını karşılaştırır; iki rakam bu yüzden de farklı çıkabilir.

### 6.9 Yan seri ve kayıt

Aynı endeks **liste (üstü çizili) fiyatlarla** da hesaplanır
(`python -m enflasyon endeks --liste-fiyati`). İki seri arasındaki fark,
indirimlerin öğrenci harcamasına etkisini gösterir (bölüm 1).

Her hesaplama numaralanarak veritabanına kaydedilir. Böylece yayımlanan bir
rakam, sonradan veri düzeltilse bile hangi verilerle ve hangi yöntem sürümüyle
üretildiğiyle birlikte geri bulunabilir. Deneme amaçlı ("test") çekimler
yayımlanan endekse girmez.
