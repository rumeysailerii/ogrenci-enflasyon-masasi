"""
İşletmelerin KENDİ web sitelerinden menü çeken adaptör (katalogda platform = resmi_site).

Her işletmenin sitesi farklı olduğu için bu dosyada site başına küçük bir
"okuyucu" fonksiyon var. Hangi okuyucunun kullanılacağı URL'deki alan
adından (ör. kofteciyusuf.com.tr) seçilir.

Yeni bir resmi site eklemek için:
  1. Aşağıya `def _yeni_site(oturum, sayfa, zaman_asimi) -> SayfaSonucu` yazın.
  2. OKUYUCULAR sözlüğüne  "alanadi.com.tr": _yeni_site  satırını ekleyin.
  3. Katalogda platform = resmi_site, kaynak_url = o sitenin menü adresi.
"""
from __future__ import annotations

import logging
from urllib.parse import urlparse

import requests

from ..birimler import tl
from .temel import KaynakAdapter, MenuOgesi, Sayfa, SayfaDurumu, SayfaSonucu

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Köfteci Yusuf (2026-11-23 itibarıyla incelendi)
# /menu/ sayfası menüyü tarayıcıda JavaScript ile şu API'den yüklüyor:
#     GET https://www.kofteciyusuf.com.tr/api/menu
#     {"success": true, "data": {"sections": [{"name": "IZGARA ÜRÜNLER",
#         "items": [{"id": 29104, "name": "Tek Köfte Burger Menü", "price": "250",
#                    "is_active": true, "short_description": "... Çiğ (100 Gr.) ..."}]}]}}
# Bu API düz bir HTTP isteğiyle JSON döndürüyor; tarayıcı gerekmiyor.
# Not: Fiyatlar sitenin varsayılan (genel) menüsüdür; şubeye göre değişip
# değişmediği bilinmiyor.
# ---------------------------------------------------------------------------
def _kofteci_yusuf(oturum: requests.Session, sayfa: Sayfa, zaman_asimi: int) -> SayfaSonucu:
    api = "https://www.kofteciyusuf.com.tr/api/menu"
    try:
        yanit = oturum.get(api, timeout=zaman_asimi,
                           headers={"Accept": "application/json", "Referer": sayfa.url})
    except requests.RequestException as e:
        return SayfaSonucu(SayfaDurumu.HATA, "api_json", hata_mesaji=f"bağlantı hatası: {e}")
    if yanit.status_code in (403, 429, 503):
        return SayfaSonucu(SayfaDurumu.ENGELLENDI, "api_json", http_kodu=yanit.status_code,
                           hata_mesaji="erişim engellendi (Cloudflare olabilir) — tekrar denenmedi")
    if yanit.status_code != 200:
        return SayfaSonucu(SayfaDurumu.HATA, "api_json", http_kodu=yanit.status_code,
                           hata_mesaji=f"beklenmeyen HTTP kodu {yanit.status_code}")
    try:
        veri = yanit.json()
    except ValueError:
        return SayfaSonucu(SayfaDurumu.HATA, "api_json", http_kodu=200,
                           hata_mesaji="API JSON yerine başka bir şey döndürdü (engel ya da yapı değişikliği)")
    return kofteci_yusuf_coz(veri)


def kofteci_yusuf_coz(veri: dict) -> SayfaSonucu:
    ogeler = []
    for bolum in ((veri or {}).get("data") or {}).get("sections") or []:
        for u in bolum.get("items") or []:
            ogeler.append(MenuOgesi(
                ad=(u.get("name") or "").strip(),
                fiyat=tl(u.get("price")),
                bolum=(bolum.get("name") or "").strip(),
                aciklama=u.get("short_description"),
                stokta=bool(u.get("is_active", True)),
                site_urun_kodu=str(u["id"]) if u.get("id") is not None else None,
                ham={"price": u.get("price"), "is_active": u.get("is_active")},
            ))
    if not ogeler:
        return SayfaSonucu(SayfaDurumu.HATA, "api_json", http_kodu=200,
                           hata_mesaji="API'de ürün yok (yapı değişmiş olabilir)")
    return SayfaSonucu(SayfaDurumu.BASARILI, "api_json", ogeler, 200)


# alan adı -> okuyucu fonksiyon
OKUYUCULAR = {
    "kofteciyusuf.com.tr": _kofteci_yusuf,
}


class ResmiSiteAdapter(KaynakAdapter):
    platform = "resmi_site"

    def __init__(self, ayarlar: dict):
        super().__init__(ayarlar)
        self.oturum = requests.Session()
        self.oturum.headers.update({
            "User-Agent": self.cekim_ayari.get("user_agent", "OgrenciEnflasyonMasasi/0.1"),
            "Accept-Language": "tr-TR,tr;q=0.9",
        })
        self.zaman_asimi = self.cekim_ayari.get("zaman_asimi_sn", 45)

    def sayfa_cek(self, sayfa: Sayfa) -> SayfaSonucu:
        alan = urlparse(sayfa.url).netloc.lower().removeprefix("www.")
        okuyucu = OKUYUCULAR.get(alan)
        if okuyucu is None:
            return SayfaSonucu(SayfaDurumu.HATA, "yok",
                               hata_mesaji=f"'{alan}' için resmi site okuyucusu yazılmadı (resmi_site.py)")
        return okuyucu(self.oturum, sayfa, self.zaman_asimi)
