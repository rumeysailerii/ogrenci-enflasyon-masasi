"""
Migros Sanal Market adaptörü (katalogda platform = migros).

NASIL ÇALIŞIYOR? (2026-11-23 itibarıyla incelendi)
Market ürünlerinde "sayfa" = tek bir ürün sayfası. Katalogdaki kaynak_url
ör. https://www.migros.com.tr/filiz-spaghetti-makarna-500-g-p-4cc1d4

  * Adresin sonundaki "p-4cc1d4" 16'lık tabanda ürün numarasıdır: 0x4cc1d4 = 5030356
  * Sitenin ürün sayfası fiyatı şu JSON adresinden yüklüyor:
        GET https://www.migros.com.tr/rest/products/screens/5030356
        {"data": {"storeProductInfoDTO": {
            "name": "Filiz Spagetti (Çubuk) Makarna 500 G",
            "regularPrice": 2825,   <- normal fiyat (KURUŞ)
            "salePrice": 2825,      <- herkese açık indirimli fiyat (kuruş)
            "loyaltyPrice": 2825,   <- Money kart fiyatı: ÜYELİK KOŞULLU -> endekse girmez
            "status": "IN_SALE", "storeId": ..., "description": "...Net Miktar (g/ml)<br>500..."}}}

  * Fiyatlar teslimatı yapan mağazaya göre değişebiliyor ("generalInformation").
    Konum seçmeden istek atıldığında site varsayılan bir mağaza (storeId)
    kullanıyor; storeId her çekimde ham veriye (sayfa_bilgisi) kaydedilir.
    (Mağaza değişince otomatik uyarı: TODO — Adım 5 raporlarında.)
  * "Net Miktar" açıklamaya yazılır; katalogdaki gramajdan farklıysa eşleştirme
    ürünü "urun_degisti" işaretler (küçülen paket / shrinkflation kontrolü).
  * API'ye ulaşılamazsa yedek: ürün sayfasındaki schema.org (ld+json) "price".

MAĞAZA SEÇİMİ (2026-12-02 itibarıyla incelendi)
İstanbul dışındaki iller için fiyat belirli bir Migros mağazasından alınır. Katalogdaki
kaynak_url'nin sonuna mağaza ("Tıkla Gel Al" teslim noktası) numarası eklenir:
    https://www.migros.com.tr/filiz-spaghetti-makarna-500-g-p-4cc1d4?magaza=4214
Site, mağazayı şu istekle oturuma kaydediyor (giriş gerekmiyor):
    POST /rest/delivery-bff/preferences/select
    {"addressId": null, "serviceAreaObjectId": 4214, "serviceAreaObjectType": "PICK_POINT"}  -> 204
Sonraki /rest/products/screens/<no> yanıtındaki storeId o mağazanınki olur.
Her mağaza için ayrı oturum açılır; böylece mağazasız (İstanbul varsayılanı) ürünler
başka bir ilin mağazasıyla karışmaz. Bilinen teslim noktaları:
    4214 = KARANFİL SK KIZILAY ANKARA M (Meşrutiyet Mh. Karanfil Sk, Çankaya)
    4255 = EGE ÜNİVERSİTESİ KAMPÜS M (Erzene Mh., Bornova/İzmir)

robots.txt: /arama ve /*espv dışındaki adresler serbest (2026-11-23).
"""
from __future__ import annotations

import json
import logging
import re
from decimal import Decimal

import requests

from ..birimler import tl
from .temel import KaynakAdapter, MenuOgesi, Sayfa, SayfaDurumu, SayfaSonucu

log = logging.getLogger(__name__)

_URUN_KODU = re.compile(r"-p-([0-9a-f]+)(?:[/?#]|$)", re.I)
_NET_MIKTAR = re.compile(r"Net Miktar[^<]*</strong>\s*<br\s*/?>\s*([\d.,]+)", re.I)


_MAGAZA = re.compile(r"[?&]magaza=(\d+)")


def urun_numarasi(url: str) -> int | None:
    m = _URUN_KODU.search(url)
    return int(m.group(1), 16) if m else None


def magaza_numarasi(url: str) -> int | None:
    """kaynak_url'deki '?magaza=<teslim noktası>' değeri; yoksa None (sitenin varsayılan mağazası)."""
    m = _MAGAZA.search(url or "")
    return int(m.group(1)) if m else None


def _kurus(deger) -> Decimal | None:
    return tl(Decimal(deger) / 100) if deger is not None else None


def api_coz(veri: dict) -> SayfaSonucu:
    d = ((veri or {}).get("data") or {}).get("storeProductInfoDTO") or {}
    if not d.get("name"):
        return SayfaSonucu(SayfaDurumu.HATA, "api_json", hata_mesaji="Migros API yanıtında ürün yok")
    normal = _kurus(d.get("regularPrice"))
    satis = _kurus(d.get("salePrice"))
    if satis is None:
        satis = _kurus(d.get("shownPrice"))
    indirimli = normal is not None and satis is not None and satis < normal
    net = _NET_MIKTAR.search(d.get("description") or "")
    oge = MenuOgesi(
        ad=d["name"].strip(),
        fiyat=satis,
        eski_fiyat=normal if indirimli else None,
        bolum=(d.get("category") or {}).get("name"),
        aciklama=f"Net Miktar: {net.group(1)}" if net else None,
        stokta=d.get("status") == "IN_SALE" and bool(d.get("saleable", True)),
        site_urun_kodu=d.get("sku"),
        ham={k: d.get(k) for k in ("regularPrice", "salePrice", "loyaltyPrice", "shownPrice", "unitPrice",
                                    "discountRate", "status", "storeId", "warehouseId", "crmDiscountTags")},
    )
    bilgi = {"magaza_id": d.get("storeId"), "depo_id": d.get("warehouseId"),
             "net_miktar": net.group(1) if net else None,
             "money_fiyati": str(_kurus(d.get("loyaltyPrice"))) if d.get("loyaltyPrice") is not None else None}
    return SayfaSonucu(SayfaDurumu.BASARILI, "api_json", [oge], 200, sayfa_bilgisi=bilgi)


def ld_json_coz(html: str) -> SayfaSonucu | None:
    """Yedek yol: ürün sayfasındaki schema.org verisi (yalnızca tek fiyat verir)."""
    for m in re.finditer(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', html, re.S):
        try:
            d = json.loads(m.group(1))
        except json.JSONDecodeError:
            continue
        teklif = ((d.get("mainEntity") or {}).get("offers") or {}) if isinstance(d, dict) else {}
        for urun in teklif.get("itemOffered") or []:
            o = urun.get("offers") or {}
            if o.get("price"):
                return SayfaSonucu(SayfaDurumu.BASARILI, "statik_html", [MenuOgesi(
                    ad=urun.get("name", "").strip(), fiyat=tl(o["price"]),
                    stokta="InStock" in (o.get("availability") or ""))], 200,
                    notlar="API'ye ulaşılamadı; sayfadaki tek fiyat kullanıldı (indirim bilgisi yok)")
    return None


class MigrosAdapter(KaynakAdapter):
    platform = "migros"

    def __init__(self, ayarlar: dict):
        super().__init__(ayarlar)
        self.zaman_asimi = self.cekim_ayari.get("zaman_asimi_sn", 45)
        self._oturumlar: dict[int | None, requests.Session] = {}
        self.oturum = self._yeni_oturum()
        self._oturumlar[None] = self.oturum

    def _yeni_oturum(self) -> requests.Session:
        s = requests.Session()
        s.headers.update({
            "User-Agent": self.cekim_ayari.get("user_agent", "OgrenciEnflasyonMasasi/0.1"),
            "Accept-Language": "tr-TR,tr;q=0.9",
        })
        return s

    def _magaza_oturumu(self, magaza: int | None) -> requests.Session | SayfaSonucu:
        """Mağazaya ait oturumu döndürür; ilk kullanımda mağazayı sitede seçer."""
        if magaza in self._oturumlar:
            return self._oturumlar[magaza]
        s = self._yeni_oturum()
        try:
            y = s.post("https://www.migros.com.tr/rest/delivery-bff/preferences/select",
                       json={"addressId": None, "serviceAreaObjectId": magaza,
                             "serviceAreaObjectType": "PICK_POINT"},
                       headers={"Accept": "application/json"}, timeout=self.zaman_asimi)
        except requests.RequestException as e:
            return SayfaSonucu(SayfaDurumu.HATA, "api_json", hata_mesaji=f"mağaza seçilemedi (bağlantı): {e}")
        if y.status_code in (403, 429):
            return SayfaSonucu(SayfaDurumu.ENGELLENDI, "api_json", http_kodu=y.status_code,
                               hata_mesaji="mağaza seçimi engellendi — tekrar denenmedi")
        if y.status_code not in (200, 204):
            return SayfaSonucu(SayfaDurumu.HATA, "api_json", http_kodu=y.status_code,
                               hata_mesaji=f"Migros mağazası {magaza} seçilemedi (HTTP {y.status_code})")
        self._oturumlar[magaza] = s
        return s

    def sayfa_cek(self, sayfa: Sayfa) -> SayfaSonucu:
        no = urun_numarasi(sayfa.url)
        if no is None:
            return SayfaSonucu(SayfaDurumu.HATA, "yok",
                               hata_mesaji="kaynak_url'de Migros ürün kodu ('-p-xxxx') bulunamadı")
        magaza = magaza_numarasi(sayfa.url)
        oturum = self._magaza_oturumu(magaza)
        if isinstance(oturum, SayfaSonucu):
            return oturum
        sonuc = self._cek(oturum, no, sayfa, magaza)
        if magaza is not None:
            sonuc.sayfa_bilgisi = {**(sonuc.sayfa_bilgisi or {}), "secilen_teslim_noktasi": magaza}
        return sonuc

    def _cek(self, oturum: requests.Session, no: int, sayfa: Sayfa, magaza: int | None = None) -> SayfaSonucu:
        urun_adresi = sayfa.url.split("?", 1)[0]
        try:
            y = oturum.get(f"https://www.migros.com.tr/rest/products/screens/{no}",
                           headers={"Accept": "application/json", "Referer": urun_adresi},
                           timeout=self.zaman_asimi)
        except requests.RequestException as e:
            return SayfaSonucu(SayfaDurumu.HATA, "api_json", hata_mesaji=f"bağlantı hatası: {e}")
        if y.status_code in (403, 429):
            return SayfaSonucu(SayfaDurumu.ENGELLENDI, "api_json", http_kodu=y.status_code,
                               hata_mesaji="erişim engellendi — tekrar denenmedi")
        if y.status_code == 404:
            return SayfaSonucu(SayfaDurumu.SAYFA_YOK, "api_json", http_kodu=404,
                               hata_mesaji="ürün Migros'ta artık yok (listeden kalkmış olabilir)")
        if y.status_code == 200:
            try:
                sonuc = api_coz(y.json())
                sonuc.http_kodu = 200
                if sonuc.durum == SayfaDurumu.BASARILI:
                    return sonuc
            except ValueError:
                pass
            if magaza is not None:
                # Seçili mağazada ürün yok ("Product not found"). Sayfa yedeği mağazadan bağımsız
                # genel fiyatı verebileceği için KULLANILMAZ: o ilin fiyatı diye kaydedilmesin.
                return SayfaSonucu(SayfaDurumu.SAYFA_YOK, "api_json", http_kodu=200,
                                   hata_mesaji=f"ürün seçili Migros mağazasında ({magaza}) satılmıyor")
        # Yedek: ürün sayfasının kendisi
        try:
            s = oturum.get(urun_adresi, timeout=self.zaman_asimi)
            s.encoding = "utf-8"
        except requests.RequestException as e:
            return SayfaSonucu(SayfaDurumu.HATA, "statik_html", hata_mesaji=f"bağlantı hatası: {e}")
        sonuc = ld_json_coz(s.text) if s.status_code == 200 else None
        return sonuc or SayfaSonucu(SayfaDurumu.HATA, "statik_html", http_kodu=s.status_code,
                                    hata_mesaji="Migros fiyatı okunamadı (API ve sayfa)")
