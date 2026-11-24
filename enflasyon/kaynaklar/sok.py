"""
ŞOK (Cepte Şok, sokmarket.com.tr) adaptörü (katalogda platform = sok).

NASIL ÇALIŞIYOR? (2026-11-23 itibarıyla incelendi)
Ürün sayfası (ör. https://www.sokmarket.com.tr/filiz-makarna-spaghetti-500-g-p-4845)
Next.js ile yapılmış; ürün verisi sayfaya gömülü "RSC" parçalarında:

    "initialVariant":{"hasStock":true,"id":"4845.1.1.13412",
        "prices":{"discounted":{"value":36.5,...},"original":{"value":36.5,...}}, ...}
    ... "product":{"id":"4845","name":"Filiz Makarna Spaghetti 500 g", ...}

  * original   : normal fiyat
  * discounted : herkese açık indirimli fiyat (indirim yoksa original ile aynı)
Düz bir HTTP isteği yeterli. robots.txt yalnızca /arama'yı yasaklıyor.
"""
from __future__ import annotations

import logging
import re

import requests

from ..birimler import tl
from .temel import KaynakAdapter, MenuOgesi, Sayfa, SayfaDurumu, SayfaSonucu
from .trendyol_go import _json_al, rsc_metni  # aynı Next.js veri okuyucusu

log = logging.getLogger(__name__)


def html_coz(html: str) -> SayfaSonucu:
    metin = rsc_metni(html)
    varyant = _json_al(metin, "initialVariant") if metin else None
    if not isinstance(varyant, dict) or "prices" not in varyant:
        return SayfaSonucu(SayfaDurumu.HATA, "rsc_json",
                           hata_mesaji="ŞOK sayfasında fiyat verisi bulunamadı (yapı değişmiş olabilir)")
    urun = _json_al(metin, "product") or {}
    fiyat = varyant.get("prices") or {}
    normal = tl((fiyat.get("original") or {}).get("value"))
    satis = tl((fiyat.get("discounted") or {}).get("value"))
    if satis is None:
        satis = normal
    indirimli = normal is not None and satis is not None and satis < normal
    ad = urun.get("name") if isinstance(urun, dict) else None
    if not ad:
        m = re.search(r"<title>([^<]*?)\s*-\s*Cepte Şok", html)
        ad = m.group(1) if m else ""
    oge = MenuOgesi(
        ad=ad.strip(), fiyat=satis, eski_fiyat=normal if indirimli else None,
        stokta=bool(varyant.get("hasStock", True)),
        site_urun_kodu=str(urun.get("id")) if isinstance(urun, dict) and urun.get("id") else None,
        ham={"prices": fiyat, "variant_id": varyant.get("id"), "hasStock": varyant.get("hasStock")},
    )
    return SayfaSonucu(SayfaDurumu.BASARILI, "rsc_json", [oge], 200)


class SokAdapter(KaynakAdapter):
    platform = "sok"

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
            y = self.oturum.get(sayfa.url, timeout=self.zaman_asimi)
        except requests.RequestException as e:
            return SayfaSonucu(SayfaDurumu.HATA, "statik_html", hata_mesaji=f"bağlantı hatası: {e}")
        y.encoding = "utf-8"
        if y.status_code in (403, 429, 503) or ("self.__next_f" not in y.text and "Just a moment" in y.text):
            return SayfaSonucu(SayfaDurumu.ENGELLENDI, "statik_html", http_kodu=y.status_code,
                               hata_mesaji="erişim engellendi — tekrar denenmedi")
        if y.status_code == 404:
            return SayfaSonucu(SayfaDurumu.SAYFA_YOK, "statik_html", http_kodu=404,
                               hata_mesaji="ürün ŞOK'ta artık yok")
        if y.status_code != 200:
            return SayfaSonucu(SayfaDurumu.HATA, "statik_html", http_kodu=y.status_code,
                               hata_mesaji=f"beklenmeyen HTTP kodu {y.status_code}")
        sonuc = html_coz(y.text)
        sonuc.http_kodu = 200
        return sonuc
