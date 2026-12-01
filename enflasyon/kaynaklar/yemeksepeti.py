"""
Yemeksepeti adaptörü.

Nasıl çalışıyor? (2026-11-23 itibarıyla incelendi)
Yemeksepeti restoran sayfası, menünün tamamını sayfanın HTML'inin içine
gömülü JSON olarak gönderiyor (sunucu tarafında hazırlanmış "Apollo" verisi):

    window.__PRELOADED_STATE__ = {"vendor": {"data": {... restoran bilgisi, açık/kapalı ...}}}
    window.__PROVIDER_PROPS__ = Object.assign(..., {apollo: {"initialState": {
        "RestaurantMenuCategory:7329707": {"title": "1-2 Kişilik Fırsatlar", "products": [{"__ref": ...}]},
        "RestaurantProductData:83814296": {"title": "Benim İkilim",
             "priceAttributes": {"originalPrice": 330, "discountedPrice": null, "displayFromTag": true}, ...},
        ...
    }}})

Yani menü için ayrı bir arka plan API çağrısı YOK; menü verisi zaten sayfanın
içinde. Bu yüzden:
  1. Önce sayfayı düz bir HTTP isteğiyle (requests) alıp bu JSON'u okuyoruz.
     Tarayıcı açmaya gerek kalmıyor; hem hızlı hem siteye daha az yük.
  2. JSON bulunamazsa (site yapısı değişmişse) Playwright ile gerçek tarayıcı
     açıp aynı veriyi sayfanın JavaScript ortamından okuyoruz; o da olmazsa
     sayfada görünen metinden "ad + fiyat" çiftlerini çıkarıyoruz.

BOT KORUMASI: Yemeksepeti "HUMAN/PerimeterX" kullanıyor. Engellenince 403 ve
"Access to this page has been denied" / "robot olmadığınızı onaylayın" sayfası
gelir. Bunu ENGELLENDI olarak kaydediyoruz; captcha'yı çözmeye ya da tekrar
tekrar denemeye ÇALIŞMIYORUZ.
"""
from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import replace

import requests

from ..birimler import tl
from .temel import KaynakAdapter, MenuOgesi, Sayfa, SayfaDurumu, SayfaSonucu

log = logging.getLogger(__name__)

# Engelleme sayfasında görülen işaretler
ENGEL_ISARETLERI = (
    "Access to this page has been denied",
    "px-captcha",
    "robot olmadığınızı",
    "_pxCaptcha",
)

_STATE_ISARETI = "window.__PRELOADED_STATE__="
_APOLLO_ISARETI = 'apollo:{"initialState":'


def engel_mi(http_kodu: int | None, metin: str) -> bool:
    if http_kodu in (403, 429):
        return True
    # Engel sayfası küçüktür; büyük menü sayfasının tamamını taramaya gerek yok
    bas = metin[:30000]
    return any(i in bas for i in ENGEL_ISARETLERI)


def _gomulu_json(html: str, isaret: str) -> dict | None:
    """HTML içinde `isaret`ten hemen sonra başlayan JSON nesnesini okur."""
    i = html.find(isaret)
    if i < 0:
        return None
    kuyruk = html[i + len(isaret):]
    # JavaScript'te geçerli ama JSON'da geçersiz olan `undefined` değerlerini null yap
    kuyruk = re.sub(r":undefined(?=[,}\]])", ":null", kuyruk)
    try:
        nesne, _ = json.JSONDecoder().raw_decode(kuyruk)
        return nesne
    except json.JSONDecodeError as e:
        log.warning("Gömülü JSON okunamadı (%s): %s", isaret, e)
        return None


def apollo_menusunu_coz(apollo: dict) -> list[MenuOgesi]:
    """Apollo verisinden tüm menü öğelerini çıkarır (bölüm başlığıyla birlikte)."""
    ogeler: list[MenuOgesi] = []
    for anahtar, kategori in apollo.items():
        if not anahtar.startswith("RestaurantMenuCategory:"):
            continue
        bolum = (kategori.get("title") or "").strip()
        for ref in kategori.get("products") or []:
            urun = apollo.get(ref.get("__ref", ""))
            if not urun:
                continue
            fiyat_bilgisi = urun.get("priceAttributes") or {}
            normal = tl(fiyat_bilgisi.get("originalPrice"))
            indirimli = tl(fiyat_bilgisi.get("discountedPrice"))
            # Varyasyonlar (bazı ürünlerde birden fazla olabilir)
            secenekler = []
            for vref in urun.get("variations") or []:
                v = apollo.get(vref.get("__ref", "")) or {}
                indirim_anahtari = next((k for k in v if k.startswith("discountedPrice")), None)
                secenekler.append({
                    "ad": v.get("name") or v.get("title"),
                    "fiyat": str(tl(v.get("price"))) if v.get("price") is not None else None,
                    "indirimli_fiyat": str(tl(v[indirim_anahtari])) if indirim_anahtari and v.get(indirim_anahtari) is not None else None,
                    "kod": v.get("code"),
                })
            ogeler.append(MenuOgesi(
                ad=(urun.get("title") or "").strip(),
                fiyat=indirimli if indirimli is not None else normal,
                eski_fiyat=normal if indirimli is not None else None,
                bolum=bolum,
                aciklama=urun.get("description"),
                secenekler=secenekler,
                stokta=not urun.get("isSoldOut", False),
                site_urun_kodu=urun.get("code"),
                fiyat_baslangic=bool(fiyat_bilgisi.get("displayFromTag")),
                ham={"id": urun.get("id"), "priceAttributes": fiyat_bilgisi,
                     "isCustomizable": urun.get("isCustomizable")},
            ))
    return ogeler


def restoran_bilgisi(state: dict | None) -> dict:
    """__PRELOADED_STATE__ içinden restoranın açık/kapalı bilgisini çıkarır."""
    if not state:
        return {}
    v = (state.get("vendor") or {}).get("data") or {}
    meta = v.get("metadata") or {}
    return {
        "ad": v.get("name"),
        "kod": v.get("code"),
        "aktif": v.get("is_active"),
        "gecici_kapali": meta.get("is_temporary_closed"),
        "kapanma_nedenleri": meta.get("close_reasons"),
        "teslimat_var": meta.get("is_delivery_available"),
        # Şubenin yeri (şube sabit mi, doğru şehirde mi kontrolü için)
        "sehir": (v.get("city") or {}).get("name") if isinstance(v.get("city"), dict) else v.get("city"),
        "adres": v.get("address"),
        "koordinat": f"{v.get('latitude')},{v.get('longitude')}" if v.get("latitude") else None,
        "restoran_indirimleri": v.get("discounts"),
    }


def kapali_mi(bilgi: dict) -> str | None:
    """Restoran siparişe kapalıysa nedenini döndürür, açıksa None."""
    if bilgi.get("aktif") is False:
        return "restoran aktif değil"
    if bilgi.get("gecici_kapali"):
        return "geçici olarak kapalı"
    if bilgi.get("kapanma_nedenleri"):
        return f"kapalı: {bilgi['kapanma_nedenleri']}"
    if bilgi.get("teslimat_var") is False:
        return "şu an teslimat yok"
    return None


def html_coz(html: str) -> SayfaSonucu | None:
    """Sayfanın HTML'inden sonucu üretir. Menü verisi yoksa None."""
    apollo_dis = _gomulu_json(html, _APOLLO_ISARETI)
    if apollo_dis is None:
        return None
    ogeler = apollo_menusunu_coz(apollo_dis)
    bilgi = restoran_bilgisi(_gomulu_json(html, _STATE_ISARETI))
    return _sonuc_olustur(ogeler, bilgi, "api_json")


def _sonuc_olustur(ogeler: list[MenuOgesi], bilgi: dict, yontem: str) -> SayfaSonucu:
    if not ogeler and not bilgi.get("kod"):
        # Ne menü ne restoran bilgisi var: şube kapanmış, kaldırılmış ya da adres
        # değişmiş olabilir (ör. 2026-11-23'te Little Caesars h2dd).
        return SayfaSonucu(SayfaDurumu.SAYFA_YOK, yontem, [], 200, sayfa_bilgisi=bilgi,
                           hata_mesaji="sayfada restoran bilgisi ve menü yok; şube kapanmış ya da adresi "
                                       "değişmiş olabilir — tarayıcıda açıp kontrol edin")
    kapali = kapali_mi(bilgi)
    if kapali and not ogeler:
        # Menü gizli: fiyat yok -> KAPALI
        return SayfaSonucu(SayfaDurumu.KAPALI, yontem, [], 200, notlar=kapali, sayfa_bilgisi=bilgi)
    sonuc = SayfaSonucu(SayfaDurumu.BASARILI, yontem, ogeler, 200, sayfa_bilgisi=bilgi)
    if kapali:
        # Restoran o an sipariş almıyor ama menü ve fiyatlar görünüyor: fiyatı alıyoruz, not düşüyoruz
        sonuc.notlar = f"{kapali} (menü ve fiyatlar görünür durumda)"
    if not ogeler:
        sonuc.durum = SayfaDurumu.HATA
        sonuc.hata_mesaji = "sayfa açıldı ama menüde hiç ürün yok (site yapısı değişmiş olabilir)"
    return sonuc


# Görünen metinden fiyat yakalama: "330 TL", "₺330,00", "1.299,60 TL"
_FIYAT_DESENI = re.compile(r"(?:₺\s*)?(\d{1,3}(?:\.\d{3})*(?:,\d{1,2})?|\d+(?:,\d{1,2})?)\s*(?:TL|₺)?$")


def metinden_menu(metin: str) -> list[MenuOgesi]:
    """SON ÇARE: sayfada görünen metinden ad + fiyat çiftleri çıkarır.
    Her fiyat satırını, üstündeki en yakın 'fiyat olmayan' satırla eşleştirir.
    Kaba bir yöntemdir; skorlar düşük çıkarsa ürün 'kontrol_edilmeli' olur."""
    ogeler = []
    son_ad = None
    for satir in (s.strip() for s in metin.splitlines()):
        if not satir:
            continue
        m = _FIYAT_DESENI.fullmatch(satir) if ("TL" in satir or "₺" in satir) else None
        if m and son_ad:
            sayi = m.group(1).replace(".", "").replace(",", ".")
            ogeler.append(MenuOgesi(ad=son_ad, fiyat=tl(sayi)))
            son_ad = None
        elif len(satir) <= 120:
            son_ad = satir
    return ogeler


class YemeksepetiAdapter(KaynakAdapter):
    platform = "yemeksepeti"

    def __init__(self, ayarlar: dict):
        super().__init__(ayarlar)
        self.oturum = requests.Session()
        self.oturum.headers.update({
            "User-Agent": self.cekim_ayari.get("user_agent", "OgrenciEnflasyonMasasi/0.1"),
            "Accept-Language": "tr-TR,tr;q=0.9",
            "Accept": "text/html,application/xhtml+xml",
        })
        self.zaman_asimi = self.cekim_ayari.get("zaman_asimi_sn", 45)
        self.playwright_yedek = self.cekim_ayari.get("playwright_yedek", True)
        self.gorunur = self.cekim_ayari.get("tarayici_gorunur", False)
        self.yedek_bekleme = float(self.cekim_ayari.get("yemeksepeti_yedek_bekleme_sn", 45))

    def sayfa_cek(self, sayfa: Sayfa) -> SayfaSonucu:
        """Şube sayfası kapanmış/kalkmışsa (menü ve restoran bilgisi yok) ayarlar.yaml ->
        cekim.yemeksepeti_yedek_subeler listesindeki yakın şubeler sırayla denenir."""
        sonuc = self._sayfa_cek(sayfa)
        if sonuc.durum != SayfaDurumu.SAYFA_YOK:
            return sonuc
        for yedek_url in self.yedek_subeler(sayfa):
            time.sleep(self.yedek_bekleme)  # aynı siteye art arda istek atma
            y = self._sayfa_cek(replace(sayfa, url=yedek_url))
            if y.durum == SayfaDurumu.ENGELLENDI:
                return y  # platform durdurulsun; zorlanmaz
            if y.durum == SayfaDurumu.BASARILI:
                y.sayfa_bilgisi = {**(y.sayfa_bilgisi or {}), "yedek_sube_url": yedek_url,
                                   "ilk_sube_url": sayfa.url}
                y.notlar = "; ".join(filter(None, [y.notlar, f"asıl şube sayfası boş; yedek şube kullanıldı: {yedek_url}"]))
                log.info("   Yemeksepeti: %s yerine yedek şube %s", sayfa.url, yedek_url)
                return y
        return sonuc

    def yedek_subeler(self, sayfa: Sayfa) -> list[str]:
        tablo = self.cekim_ayari.get("yemeksepeti_yedek_subeler") or {}
        kod = sayfa.sube_kodu or (re.search(r"/restaurant/([^/]+)/", sayfa.url) or [None, None])[1]
        return [u for u in (tablo.get(kod) or []) if u != sayfa.url]

    def _sayfa_cek(self, sayfa: Sayfa) -> SayfaSonucu:
        try:
            yanit = self.oturum.get(sayfa.url, timeout=self.zaman_asimi)
        except requests.RequestException as e:
            return SayfaSonucu(SayfaDurumu.HATA, "statik_html", hata_mesaji=f"bağlantı hatası: {e}")

        # Site yanıt başlığında karakter kodlamasını belirtmiyor; requests bu durumda
        # ISO-8859-1 varsayıyor ve "İ" harfi "Ä°" olup çıkıyor. Sayfa UTF-8 (<meta charSet="UTF-8">).
        yanit.encoding = "utf-8"

        if engel_mi(yanit.status_code, yanit.text):
            return SayfaSonucu(SayfaDurumu.ENGELLENDI, "statik_html", http_kodu=yanit.status_code,
                               hata_mesaji="bot koruması (captcha/erişim engeli) — tekrar denenmedi")
        if yanit.status_code == 404:
            return SayfaSonucu(SayfaDurumu.SAYFA_YOK, "statik_html", http_kodu=404)
        if yanit.status_code != 200:
            return SayfaSonucu(SayfaDurumu.HATA, "statik_html", http_kodu=yanit.status_code,
                               hata_mesaji=f"beklenmeyen HTTP kodu {yanit.status_code}")

        sonuc = html_coz(yanit.text)
        if sonuc is not None:
            sonuc.http_kodu = yanit.status_code
            return sonuc

        log.warning("%s: gömülü menü verisi bulunamadı, tarayıcı yedeği deneniyor", sayfa.kaynak_id)
        if self.playwright_yedek:
            return self._tarayici_ile(sayfa)
        return SayfaSonucu(SayfaDurumu.HATA, "statik_html", http_kodu=200,
                           hata_mesaji="gömülü menü verisi bulunamadı (site yapısı değişmiş olabilir)")

    # ---- Yedek yol: gerçek tarayıcı (Playwright) ----------------------------
    def _tarayici_ile(self, sayfa: Sayfa) -> SayfaSonucu:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            return SayfaSonucu(SayfaDurumu.HATA, "tarayici",
                               hata_mesaji="Playwright kurulu değil: pip install playwright && playwright install chromium")
        yakalanan_json: list[str] = []
        try:
            with sync_playwright() as p:
                tarayici = p.chromium.launch(headless=not self.gorunur)
                try:
                    sekme = tarayici.new_page(locale="tr-TR")

                    # Arka planda gelen JSON yanıtlarını dinle (ileride site menüyü
                    # ayrı bir API'den yüklemeye başlarsa adresini loglarda görelim)
                    def yanit_dinle(y):
                        if "json" in (y.headers.get("content-type") or "") and "menu" in y.url.lower():
                            yakalanan_json.append(y.url)
                    sekme.on("response", yanit_dinle)

                    yanit = sekme.goto(sayfa.url, wait_until="domcontentloaded",
                                       timeout=self.zaman_asimi * 1000)
                    sekme.wait_for_timeout(4000)  # JavaScript'in menüyü yerleştirmesi için
                    kod = yanit.status if yanit else None
                    html = sekme.content()
                    if engel_mi(kod, html):
                        return SayfaSonucu(SayfaDurumu.ENGELLENDI, "tarayici", http_kodu=kod,
                                           hata_mesaji="bot koruması (tarayıcıda) — tekrar denenmedi")
                    # 1) Sayfanın JavaScript ortamındaki Apollo verisi
                    apollo = sekme.evaluate(
                        "() => (window.__PROVIDER_PROPS__ && window.__PROVIDER_PROPS__.apollo"
                        " && window.__PROVIDER_PROPS__.apollo.initialState) || null")
                    state = sekme.evaluate("() => window.__PRELOADED_STATE__ || null")
                    bilgi = restoran_bilgisi(state)
                    if apollo:
                        sonuc = _sonuc_olustur(apollo_menusunu_coz(apollo), bilgi, "api_json")
                    else:
                        # 2) Görünen metin
                        sonuc = _sonuc_olustur(metinden_menu(sekme.inner_text("body")), bilgi, "sayfa_metni")
                    sonuc.http_kodu = kod
                    if yakalanan_json:
                        sonuc.notlar = (sonuc.notlar or "") + f" | yakalanan JSON adresleri: {yakalanan_json[:5]}"
                    return sonuc
                finally:
                    tarayici.close()
        except Exception as e:  # tarayıcı hiçbir durumda programı çökertmesin
            return SayfaSonucu(SayfaDurumu.HATA, "tarayici", hata_mesaji=f"tarayıcı hatası: {e}")
