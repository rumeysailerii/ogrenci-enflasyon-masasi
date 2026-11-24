"""
Tüm veri kaynaklarının (Yemeksepeti, Trendyol Go, A101, Migros, manuel ...)
uyguladığı ORTAK ARAYÜZ.

Fikir şu: Her adaptör yalnızca bir işi yapar — bir sayfayı ziyaret edip
"o sayfada ne gördüm" listesini (ham menü) döndürür. Hangi menü öğesinin
bizim katalogdaki hangi ürün olduğuna adaptör KARAR VERMEZ; bunu ortak
eşleştirme modülü (eslestirme.py) yapar.

Bunun iki faydası var:
  1. Ham sayfa verisi JSON olarak saklanır; eşleştirme sonradan yanlış
     çıkarsa siteye tekrar gitmeden yeniden işleyebiliriz.
  2. Yeni bir kaynak eklemek = bu sınıfı uygulayan tek bir dosya yazmak.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from enum import Enum


class SayfaDurumu(str, Enum):
    """Bir sayfa ziyaretinin sonucu (veritabanında sayfa_cekimleri.durum)."""
    BASARILI = "basarili"      # sayfa açıldı, menü okundu
    KAPALI = "kapali"          # restoran siparişe kapalı / menü gizli
    ENGELLENDI = "engellendi"  # captcha, 403, "erişim engellendi" sayfası
    SAYFA_YOK = "sayfa_yok"    # 404, restoran kaldırılmış
    HATA = "hata"              # beklenmeyen durum (zaman aşımı, yapı değişti ...)


@dataclass
class MenuOgesi:
    """Sayfada görülen TEK bir ürün — henüz katalogla eşleştirilmemiş haliyle."""
    ad: str                              # sitede yazan ad, ör. "Iced Caffè Latte"
    fiyat: Decimal | None                # ödenecek fiyat (indirimliyse indirimli)
    eski_fiyat: Decimal | None = None    # üstü çizili fiyat (varsa)
    bolum: str | None = None             # menü bölüm başlığı, ör. "Soğuk Kahveler"
    aciklama: str | None = None          # ürün açıklaması (gramaj burada yazabilir)
    secenekler: list[dict] = field(default_factory=list)  # boy seçenekleri: [{"ad": "Tall", "fiyat": 200}, ...]
    stokta: bool = True                  # "tükendi" yazıyorsa False
    site_urun_kodu: str | None = None    # sitenin kendi ürün kimliği (varsa)
    fiyat_baslangic: bool = False        # True: gösterilen fiyat "başlangıç" fiyatı (boy/seçenek seçilince artabilir)
    ham: dict | None = None              # sitenin döndürdüğü orijinal kayıt (yeniden işleme için)

    def sozluk(self) -> dict:
        """JSON'a yazılabilir hali (Decimal -> metin)."""
        d = asdict(self)
        for k in ("fiyat", "eski_fiyat"):
            d[k] = str(d[k]) if d[k] is not None else None
        return d

    @classmethod
    def sozlukten(cls, d: dict) -> "MenuOgesi":
        """Ham JSON dosyasından geri yükleme (yeniden işleme için)."""
        d = dict(d)
        for k in ("fiyat", "eski_fiyat"):
            d[k] = Decimal(d[k]) if d.get(k) is not None else None
        return cls(**d)


@dataclass
class SayfaSonucu:
    """Bir sayfa ziyaretinin tam çıktısı."""
    durum: SayfaDurumu
    yontem: str                          # "api_json" | "sayfa_metni" | "statik_html" | "manuel"
    ogeler: list[MenuOgesi] = field(default_factory=list)
    http_kodu: int | None = None
    hata_mesaji: str | None = None
    notlar: str | None = None            # ör. "restoran şu an kapalı ama menü ve fiyatlar görünüyor"
    sayfa_bilgisi: dict = field(default_factory=dict)  # işletme adı, açık/kapalı bilgisi vb.


@dataclass
class Sayfa:
    """Çekilecek bir sayfa = katalogdaki bir kaynak (aynı URL'yi paylaşan ürünler)."""
    kaynak_id: str        # ör. "yemeksepeti__mdh3"
    platform: str         # ör. "yemeksepeti"
    url: str              # '#' kısmı atılmış adres
    sube_kodu: str | None


class KaynakAdapter(ABC):
    """Her veri kaynağı bu sınıftan türetilir.

    Yeni kaynak eklemek için:
      1. enflasyon/kaynaklar/ altına yeni bir dosya açın (ör. sok.py).
      2. Bu sınıftan türeyen bir sınıf yazın, `platform` adını verin,
         `sayfa_cek` metodunu doldurun.
      3. Katalogda `platform` sütununa aynı adı yazın. Başka hiçbir yere
         dokunmanız gerekmez: adaptörler otomatik bulunur.
    """

    platform: str = ""           # katalogdaki 'platform' değeriyle aynı olmalı
    javascript_gerekli: bool = False  # True ise Playwright tarayıcısı açılır

    def __init__(self, ayarlar: dict):
        # ayarlar.yaml'ın tamamı; adaptör kendi bölümünü buradan okur
        self.ayarlar = ayarlar
        self.cekim_ayari = ayarlar.get("cekim", {})

    @abstractmethod
    def sayfa_cek(self, sayfa: Sayfa) -> SayfaSonucu:
        """Sayfayı BİR KEZ ziyaret et, gördüğün tüm ürünleri döndür.

        Bu metot asla hata fırlatıp programı durdurmamalı: her türlü sorunu
        uygun SayfaDurumu ile döndürmeli. Bot koruması görürse ENGELLENDI
        döndürmeli ve tekrar denememeli.
        """
        raise NotImplementedError

    def kapat(self) -> None:
        """Tarayıcı vb. açık kaynakları kapat (gerekiyorsa)."""
