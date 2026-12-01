"""
Trendyol Go (Uber Eats Trendyol Go, tgoyemek.com) adaptörü.

Nasıl çalışıyor? (2026-11-23 itibarıyla incelendi)
Site Next.js ile yapılmış. Restoran sayfası (/restoranlar/<id>) menünün
tamamını sayfanın içinde, Next.js'in "RSC" veri parçaları olarak gönderiyor:

    <script>self.__next_f.push([1,"...metin parçası..."])</script>   (onlarca kez)

Bu parçalar birleştirilince içinde şu yapı var:

    "sections":[{"name":"Fırsat Menüleri","slug":"...","products":[
        {"id":312969,"name":"Ekonomix Menü","price":{"salePrice":330},"active":true, ...},
        {"id":..., "name":"Tavukburger® Menü","price":{"marketPrice":320,"salePrice":310}, ...}
    ]}, ...]

  * salePrice   : ödenen fiyat
  * marketPrice : (varsa) üstü çizili liste fiyatı
Restoran durumu da aynı veride: "closed", "tempClosed", "status", "location".

Yani ayrı bir menü API'si çağırmaya gerek yok; düz bir HTTP isteği yeterli.
"Sepette X TL indirim" gibi kampanyalar sepet koşuluna bağlı olduğundan
(minimum sepet tutarı) fiyata KATILMAZ (bkz. docs/YONTEM.md).
"""
from __future__ import annotations

import json
import logging
import re

import requests

from ..birimler import tl
from .temel import KaynakAdapter, MenuOgesi, Sayfa, SayfaDurumu, SayfaSonucu

log = logging.getLogger(__name__)

_RSC_PARCA = re.compile(r'self\.__next_f\.push\(\[1,"(.*?)"\]\)</script>', re.S)
# Cloudflare engel/doğrulama sayfası işaretleri
ENGEL_ISARETLERI = ("cf-chl", "Just a moment", "Attention Required", "challenge-platform/h/g/orchestrate")


def engel_mi(http_kodu: int | None, metin: str) -> bool:
    if http_kodu in (403, 429, 503):
        return True
    bas = metin[:20000]
    # Normal sayfalarda da Cloudflare betikleri olabilir; engel sayfası küçük ve menüsüzdür
    return "self.__next_f" not in metin and any(i in bas for i in ENGEL_ISARETLERI)


def rsc_metni(html: str) -> str:
    """Sayfadaki tüm Next.js veri parçalarını tek metinde birleştirir."""
    parcalar = []
    for p in _RSC_PARCA.findall(html):
        try:
            parcalar.append(json.loads(f'"{p}"'))  # JavaScript metin kaçışlarını çöz
        except json.JSONDecodeError:
            continue
    return "".join(parcalar)


def _json_al(metin: str, anahtar: str):
    """'"anahtar":' ifadesinden sonra gelen JSON değerini okur (ilk geçtiği yer)."""
    i = metin.find(f'"{anahtar}":')
    if i < 0:
        return None
    try:
        deger, _ = json.JSONDecoder().raw_decode(metin, i + len(anahtar) + 3)
        return deger
    except json.JSONDecodeError:
        return None


def restoran_bilgisi(metin: str) -> dict:
    konum = _json_al(metin, "location") or {}
    durum = re.search(r'"closed":(true|false),"tempClosed":(true|false)', metin)
    return {
        "kapali": durum.group(1) == "true" if durum else None,
        "gecici_kapali": durum.group(2) == "true" if durum else None,
        "durum": (re.search(r'"status":"([A-Z_]+)"', metin) or [None, None])[1],
        "calisma_saatleri": (re.search(r'"workingHours":"([^"]*)"', metin) or [None, None])[1],
        "semt": konum.get("neighborhoodName") if isinstance(konum, dict) else None,
        "adres": konum.get("address") if isinstance(konum, dict) else None,
        "koordinat": konum.get("point") if isinstance(konum, dict) else None,
    }


def menuyu_coz(metin: str) -> list[MenuOgesi]:
    bolumler = _json_al(metin, "sections") or []
    ogeler = []
    for b in bolumler:
        if not isinstance(b, dict):
            continue
        for u in b.get("products") or []:
            fiyat = u.get("price") or {}
            satis = tl(fiyat.get("salePrice"))
            liste = tl(fiyat.get("marketPrice"))
            indirimli = liste is not None and satis is not None and liste > satis
            ogeler.append(MenuOgesi(
                ad=(u.get("name") or "").strip(),
                fiyat=satis,
                eski_fiyat=liste if indirimli else None,
                bolum=(b.get("name") or "").strip(),
                aciklama=u.get("description"),
                stokta=bool(u.get("active", True)),
                site_urun_kodu=str(u["id"]) if u.get("id") is not None else None,
                ham={"price": fiyat, "active": u.get("active")},
            ))
    return ogeler


def html_coz(html: str) -> SayfaSonucu:
    metin = rsc_metni(html)
    if not metin:
        return SayfaSonucu(SayfaDurumu.HATA, "rsc_json",
                           hata_mesaji="sayfada Next.js veri parçası yok (site yapısı değişmiş olabilir)")
    ogeler = menuyu_coz(metin)
    bilgi = restoran_bilgisi(metin)
    kapali = bilgi.get("kapali") or bilgi.get("gecici_kapali")
    if not ogeler:
        durum = SayfaDurumu.KAPALI if kapali else SayfaDurumu.HATA
        return SayfaSonucu(durum, "rsc_json", [], 200, sayfa_bilgisi=bilgi,
                           hata_mesaji=None if kapali else "menüde hiç ürün bulunamadı (site yapısı değişmiş olabilir)",
                           notlar="restoran kapalı, menü görünmüyor" if kapali else None)
    sonuc = SayfaSonucu(SayfaDurumu.BASARILI, "rsc_json", ogeler, 200, sayfa_bilgisi=bilgi)
    if kapali or (bilgi.get("durum") and bilgi["durum"] != "OPEN"):
        sonuc.notlar = f"restoran şu an kapalı/sipariş almıyor ({bilgi.get('durum')}), menü ve fiyatlar görünür durumda"
    return sonuc


class TrendyolGoAdapter(KaynakAdapter):
    platform = "trendyol_go"

    def __init__(self, ayarlar: dict):
        super().__init__(ayarlar)
        self.oturum = requests.Session()
        self.oturum.headers.update({
            "User-Agent": self.cekim_ayari.get("user_agent", "OgrenciEnflasyonMasasi/0.1"),
            "Accept-Language": "tr-TR,tr;q=0.9",
            "Accept": "text/html,application/xhtml+xml",
        })
        self.zaman_asimi = self.cekim_ayari.get("zaman_asimi_sn", 45)

    def sayfa_cek(self, sayfa: Sayfa) -> SayfaSonucu:
        try:
            yanit = self.oturum.get(sayfa.url, timeout=self.zaman_asimi)
        except requests.RequestException as e:
            return SayfaSonucu(SayfaDurumu.HATA, "statik_html", hata_mesaji=f"bağlantı hatası: {e}")
        yanit.encoding = "utf-8"
        if engel_mi(yanit.status_code, yanit.text):
            return SayfaSonucu(SayfaDurumu.ENGELLENDI, "statik_html", http_kodu=yanit.status_code,
                               hata_mesaji="bot koruması (Cloudflare) — tekrar denenmedi")
        if yanit.status_code == 404:
            return SayfaSonucu(SayfaDurumu.SAYFA_YOK, "statik_html", http_kodu=404)
        if yanit.status_code != 200:
            return SayfaSonucu(SayfaDurumu.HATA, "statik_html", http_kodu=yanit.status_code,
                               hata_mesaji=f"beklenmeyen HTTP kodu {yanit.status_code}")
        sonuc = html_coz(yanit.text)
        sonuc.http_kodu = yanit.status_code
        return sonuc
